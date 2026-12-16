"""Experimental FxEmbed forecasts, isolated from usage/credits and paid work.

Every GET uses the fixed public HTTPS host without Key/Cookie. Polling has its
own persisted cadence, night slots, limits, backoff and process/thread barrier.
Snapshots are local-only reads, filter expiry every time, and never advance the
source/usage success timestamps. No account change is treated as fulfillment.
"""
from __future__ import annotations

from datetime import datetime
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import codex_announcement_parser as parser
from . import codex_announcement_schedule as policy
from . import codex_announcement_sources as sources
from . import desktop_service, state_store
from . import codex_announcement_analysis as analysis_pipeline
from . import codex_banked_rules, automation_schedule
from . import codex_announcement_view as view
from . import codex_public_events as public_events, codex_event_followup as followup
from . import codex_reset_observations as observations
from . import gmail_service
from .codex_announcement_network import failure_reason, summary

STATE_FILE = state_store.state_path("codex_announcements.json")
HOST = "api.fxtwitter.com"
MAX_BYTES = 1024 * 1024
MAX_POSTS = 200
MAX_REQUESTS = 4
TICK_SECONDS = 30
_poll_lock = threading.Lock()
_stop = threading.Event()
_thread = None


def configure_state_file(path):
    global STATE_FILE
    STATE_FILE = Path(path)


def _config() -> dict:
    from .operator_config import load_effective
    return load_effective().config


def _default(cfg):
    return {"schema": 1, "target": cfg["target_handle"].lower(), "author_id": cfg["target_user_id"],
            "posts": {}, "tombstones": {}, "slot_success": {}, "pending_slots": [], "last_success_at": 0,
            "last_attempt_at": 0, "next_allowed_at": 0, "failures": 0, "inflight_until": 0,
            "last_overlap_at": 0, "watermark": 0, "diagnostics": [], "series_records": [], "event_history": {}}


def _state(cfg):
    value, error = state_store.read_json(STATE_FILE)
    if error == "missing":
        return _default(cfg)
    if error or not isinstance(value, dict) or value.get("schema") != 1:
        raise state_store.StateStoreError("announcement state unavailable")
    for key in ("posts", "tombstones", "slot_success"):
        if not isinstance(value.get(key), dict):
            raise state_store.StateStoreError("announcement state shape unavailable")
    if not isinstance(value.get("pending_slots", []), list):
        raise state_store.StateStoreError("announcement pending slots unavailable")
    for key in ("last_success_at", "last_attempt_at", "next_allowed_at", "inflight_until", "last_overlap_at", "watermark", "failures"):
        if not parser.finite(value.get(key)) or value[key] < 0:
            raise state_store.StateStoreError("announcement state timestamp unavailable")
    if value.get("target") != cfg["target_handle"].lower() or value.get("author_id") != cfg["target_user_id"]:
        fresh = _default(cfg)
        # Changing a public target cannot bypass host-level failures/rate limits.
        for key in ("last_attempt_at", "next_allowed_at", "failures", "inflight_until"):
            fresh[key] = value.get(key, fresh[key])
        return fresh
    if value.get('history_schema_version')!=1:
        value['_legacy_recognized_post_ids']=list(dict.fromkeys(row.get('post_id') for row in value.get('analysis',[])
            if isinstance(row,dict) and row.get('status') in {'pending','expired','fulfilled','retracted'}))[-MAX_POSTS:]
        value['history_schema_version']=1
    return value


def account_context(cfg: dict, now: float) -> dict:
    from . import data_cache, desktop_quota
    identity = desktop_quota.account_key()
    group = data_cache.get_group("ai.codex") or {}
    value = group.get("value") if isinstance(group.get("value"), dict) else {}
    stamp = group.get("last_success")
    plan, valid_until = None, None
    if (identity and identity == value.get("account_key") and value.get("source") == "mac"
            and parser.finite(stamp) and 0 <= now - stamp < cfg["plan_max_age_seconds"]):
        plan = parser.normalize_plan(value.get("plan"))
        valid_until = stamp + cfg["plan_max_age_seconds"] if plan else None
    quota = desktop_quota.quota_snapshot_base(now=now)
    return {"account_present": bool(identity), "plan": plan, "plan_valid_until": valid_until,
            "remaining": quota["remaining_percent"]}


def _retirements(state, revisions, now, cfg):
    rows={}
    for row in list(state.get('terminal_revisions') or [])+revisions:
        if (isinstance(row,dict) and row.get('status') in {'retracted','fulfilled','uncertain'}
                and parser.finite(row.get('published_at'))
                and 0<=now-row['published_at']<=cfg['max_post_age_days']*86400):
            rows[(row['post_id'],row['kind'])]=row
    return sorted(rows.values(),key=lambda row:row['published_at'])[-MAX_POSTS*2:]


def _revisions(state, cfg, now, context):
    posts = [p for p in (state.get("posts") or {}).values()
             if isinstance(p, dict) and parser.finite(p.get("published_at"))
             and 0 <= now - p["published_at"] <= max(14,cfg["max_post_age_days"]) * 86400
             and (public_events.trusted(p,cfg) or cfg.get('official_changelog_enabled') and p.get('source_type')=='official_changelog' and p.get('verified_origin')=='https://learn.chatgpt.com/docs/changelog')]
    from . import codex_reset_site
    known={p['id'] for p in posts}
    posts.extend(p for p in codex_reset_site.public_posts(state.get('reset_site',{})) if p['id'] not in known)
    revisions, rejected = parser.parse_posts(posts, now=now,
        max_horizon_seconds=cfg["max_forecast_days"] * 86400, series_records=state.get("series_records"))
    deterministic={r['post_id'] for r in revisions if r.get('event_schema') in {3,4}}
    revisions.extend(r for r in analysis_pipeline.snapshot().get('revisions',[]) if r['post_id'] not in deterministic and analysis_pipeline.current_revision(r,state.get('posts') or {},cfg))
    revisions.extend(codex_banked_rules.revisions(posts,now,state.get('series_records') or []))
    revisions.extend(_retirements(state,revisions,now,cfg))
    # An explicit tombstone or unavailable active source cannot revive from a
    # later cached/overlap timeline. A successful targeted recheck can recover it.
    tombstones = state.get("tombstones") or {}
    for row in revisions:
        if any(ident in tombstones for ident in row["evidence"]["post_ids"]):
            row["status"] = "unavailable"
        if row.get("status") == "pending" and row['plans'] and "all" not in row["plans"] and context.get("plan") not in row["plans"]:
            rejected.append({"post_id": row["post_id"], "reason": "current_plan_unknown" if not context.get("plan") else "plan_not_applicable"})
    from . import codex_reset_site
    revisions=codex_reset_site.merge(revisions,state.get("reset_site",{}),now)
    from . import gmail_service
    revisions=gmail_service.adopt(revisions,now) if cfg.get("gmail_enabled",False) else revisions
    from .codex_event_lifecycle import bound_rows
    return bound_rows(revisions,cfg.get("max_display_hours",48)),rejected


def _prepare_followups(state,revisions,cfg,now):
    local=[dict(row,personal_received=bool(observations.user_confirmed(row))) for row in revisions]
    followup.prepare(state,local,cfg,now)


def _events(state,cfg,now,context):
    revisions,rejected=_revisions(state,cfg,now,context)
    return parser.select_events([r for r in revisions if not observations.user_confirmed(r)],now=now,plan=context.get('plan')),rejected


def _snapshot(state, cfg, now, context, *, show_reset=True):
    context=dict(context,plan=None,plan_valid_until=None) if not context.get("account_present") else context
    events,rejected=_events(state,cfg,now,context)
    result=dict(schema_version=2,enabled=True,quota_reset=None,reset_grant=None,reset_unspecified=None,
                selected_event=None,canonical_source_url=None,target_author=cfg['target_handle'].lower(),capabilities=['exact','date_range','unknown','canonical_source_v1'])
    for kind,row in events.items():
        if observations.user_confirmed(row):continue
        valid_until=row['expires_at']
        if row['plans'] and 'all' not in row['plans'] and context.get('plan'):
            if not parser.finite(context.get('plan_valid_until')):continue
            valid_until=min(valid_until,context['plan_valid_until'])
        if valid_until<=now:continue
        keys=('kind','status','target_at','expires_at','post_id','published_at','source_url','source_author','confidence','delivery_state','source_type','event_schema',
              'event_id','revision','time_type','range_start_at','range_end_at','display_date','time_relation','source_time_zone','time_basis','plan_scope','grant_count','stages','related_post_ids','related_event_ids','event_phase','retention_version','retention_basis','display_until','timezone_basis','time_precision','completion_state','semantic_id','adopted_source')
        event={k:row.get(k) for k in keys}
        if row.get('event_schema') in {3,4} or cfg.get('authors') is not None:
            event.update(event_schema=row.get('event_schema') if row.get('event_schema') in {3,4} else 3,delivery_state=row.get('delivery_state') or 'expected',source_type=row.get('source_type') or 'x')
        event.update(valid_until=valid_until,account_plan_known=bool(context.get("plan")),expiry_origin_at=row.get('expiry_origin_at',row['original_published_at']),
                     canonical_source_url=row['source_url'] if row.get('source_type')=='official_changelog' else parser.canonical_source_url(row['source_url'],row['source_author'],row['post_id']),
                     field_sources={key:(f"https://x.com/{row['source_author']}/status/{value['post_id']}" if isinstance(value,dict) and value.get('post_id') in (state.get('posts') or {}) else value) for key,value in row.get('field_sources',{}).items()},evidence_post_ids=row['evidence']['post_ids'])
        if view.valid_event(event,kind,event.get('event_schema') or 2,now):result[kind]=event
    selected=min((e for k,e in result.items() if k in view.KINDS and e and (show_reset or k!='reset_grant')),
        key=parser.event_sort_key,default=None)
    result.update(selected_event=selected,canonical_source_url=selected['canonical_source_url'] if selected else None,
                  target_author=selected['source_author'] if selected else cfg['target_handle'].lower())
    if selected and selected.get('event_schema') in {3,4}:result['schema_version']=selected['event_schema']
    return result,rejected


def snapshot(*, now=None, config=None, context=None) -> dict:
    now = time.time() if now is None else now
    cfg = (config or _config()).get("codex_announcements") or policy.DEFAULTS
    empty = {"schema_version": 2, "enabled": False, "quota_reset": None, "reset_grant": None, "selected_event": None, "canonical_source_url": None}
    if not cfg.get("enabled"):
        return empty
    try:
        result, _ = _snapshot(_state(cfg), cfg, now, context if context is not None else account_context(cfg, now),
            show_reset=(config or _config()).get("panel_display",{}).get("show_reset_opportunities",True))
        return result
    except (state_store.StateStoreError, ValueError, TypeError, KeyError):
        return dict(empty, enabled=True)


def processing_explanation(state,cfg,now,context):
    """Bounded public evidence, independent of last transport error or UI cache."""
    rows,_=_revisions(state,cfg,now,context)
    latest={r['event_id']:r for r in rows}
    out=[]
    for r in sorted(latest.values(),key=lambda r:(r['published_at'],r.get('semantic_id')=='next_reset',r['event_id']),reverse=True)[:8]:
        status=r.get('status')
        reason=('user_confirmed' if observations.user_confirmed(r) else
                'official_completed' if status=='fulfilled' else 'official_retracted' if status=='retracted' else
                'display_ended_unconfirmed' if r.get('expires_at',0)<=now else
                'source_unavailable' if status=='unavailable' else 'needs_confirmation' if status=='uncertain' else 'active')
        quotes=[]
        for value in r.get('field_sources',{}).values():
            if isinstance(value,dict) and isinstance(value.get('quote'),str):quotes.append(value['quote'][:500])
        out.append(dict(event_id=r['event_id'],status=status,outcome=reason,kind=r['kind'],
            source_url=parser.canonical_source_url(r.get('source_url'),r.get('source_author'),r.get('post_id')),
            published_at=r['published_at'],target_at=r.get('target_at'),display_until=r.get('expires_at'),
            timezone=r.get('source_time_zone'),timezone_basis=r.get('timezone_basis') or ('explicit_or_verified_context' if r.get('source_time_zone') else 'not_stated'),
            retention_basis=r.get('retention_basis') or r.get('time_basis'),evidence=list(dict.fromkeys(quotes))[:2]))
    return out


def diagnostics(*, now=None) -> dict:
    now = time.time() if now is None else now
    config = _config()
    cfg = config.get("codex_announcements") or policy.DEFAULTS
    if not cfg.get("enabled"):
        return {"enabled": False, "state": "disabled", "experimental": True, "provider": "FxEmbed"}
    try:
        state = _state(cfg)
        context = account_context(cfg, now)
        active, rejected = _snapshot(state, cfg, now, context,show_reset=config.get("panel_display",{}).get("show_reset_opportunities",True))
        due = policy.decision(state, cfg, now=now, mode=policy.mode_at(config, now),
                              remaining=context["remaining"], events={k: v for k, v in active.items() if k in {"quota_reset", "reset_grant",'reset_unspecified'} and v})
        model_status=analysis_pipeline.snapshot()
        busy=bool(_poll_lock.locked() or state.get('inflight_until',0)>now or state.get('manual_pending'))
        processing=processing_explanation(state,cfg,now,context)
        user_closed=bool(not active.get('selected_event') and processing and processing[0]['outcome']=='user_confirmed')
        summary_text=('正在查询' if busy else '此账户已确认本轮，已收起提醒' if user_closed else '来源待人工处理' if state.get('auth_blocked') else
                      '简报模型密钥待核对，规则识别继续' if model_status.get('auth_blocked') else
                      '已抓到原文，分析失败；请查看失败字段' if str(model_status.get('last_result','')).startswith(('analysis_','model_http_','model_invalid')) else
                      '原文已采集，分析待处理' if model_status.get('pending') else
                      '此账户已确认收到本次机会' if any(now-r.get('public_published_at',0)<86400 for r in observations.confirmations()) and not active.get('selected_event') else
                      view.display_lines(active['selected_event'])[0]+'；请核对原文' if active.get('selected_event') else
                      '来源待核，暂不能判断有无新预告' if any(r.get('state')=='pending_verification' for r in state.get('source_statuses',{}).values()) else
                      '本轮未发现有效公开提醒' if state.get('last_result')=='current' else '等待查询或重试')
        return {"enabled": True, "experimental": True, "provider": "FxEmbed","summary":summary_text,
                "busy":bool(_poll_lock.locked() or state.get("inflight_until",0)>now or state.get("manual_pending")),
                "analysis":analysis_pipeline.snapshot(),
                "state": state.get("last_result", "not_checked"),"target_handle":cfg["target_handle"],
                "last_success_at": state.get("last_success_at"), "last_attempt_at": state.get("last_attempt_at"),
                "next_allowed_at": state.get("next_allowed_at"), "schedule": due,
                'gmail': gmail_service.diagnostics(),
                'reset_site': {k:v for k,v in state.get('reset_site',{}).items() if k!='items'},
                'auxiliary_sources': sources.diagnostics(state.get('auxiliary_sources',{}),cfg),
                'field_evidence': {k:v.get('field_sources') for k,v in active.items() if isinstance(v,dict)},
                'source_conflicts': _source_conflicts(state,active),
                "selected_event": active.get('selected_event'),
                'series_records':state.get('series_records',[]),
                'event_history':list((state.get('event_history') or {}).values())[-50:],
                'recent_candidates':_candidate_diagnostics(state,active,now,cfg),
                'processing':processing,
                'next_query_at':_next_query_time(config,state,cfg,now,context,active),
                'last_error':state.get('last_error'),'request_trace':state.get('request_trace',[]),
                'publication':_publication_diagnostics(active),'account_observation':observations.snapshot(now),
                'personal_confirmations':observations.confirmations(),
                'confirmable_events':_confirmable_events(state,cfg,now,context),
                'daily_runs':state.get('daily_runs',{}),
                'retired_originals':state.get('retired_originals',[]),
                'source_authors':public_events.authors(cfg),'source_statuses':state.get('source_statuses',{}),
                'event_checks':list(state.get('event_check_plans',{}).values()),
                'pending_originals':list(state.get('pending_originals',{}).values()),
                "snapshot": active, "rejections": (state.get("diagnostics", []) + rejected)[-50:],
                "note": "公开原文第三方采集；每日06:00；仅新增上下文使用简报密钥分析；预告不代表账户已到账。"}
    except (state_store.StateStoreError, ValueError, TypeError, KeyError):
        return {"enabled": True, "state": "state_unavailable", "experimental": True}


def _update_event_history(state,cfg,now,context,config):
    history=state.setdefault('event_history',{})
    recognized,_=_revisions(state,cfg,now,context)
    recognized.extend(r for r in analysis_pipeline.snapshot().get('revisions',[]) if analysis_pipeline.current_revision(r,state.get('posts') or {},cfg))
    for event in recognized:
        key=event.get('event_id',event.get('root_id',''))+':'+event.get('revision',event['post_id'])
        entry=history.setdefault(key,dict(event_id=event.get('event_id'),revision=event.get('revision'),
            original_published_at=event.get('original_published_at'),published_at=event['published_at'],
            first_recognized_at=None if event['post_id'] in state.get('_legacy_recognized_post_ids',[]) else now,first_selected_at=None,first_seen_at=None))
        post=state.get('posts',{}).get(event['post_id'],{})
        entry.update(first_seen_at=post.get('first_seen_at'),last_seen_at=post.get('last_seen_at'),
                     status=event.get('status'),time_type=event.get('time_type'),source_url=event.get('source_url'),
                     first_discovered_via=post.get('first_discovered_via'),discovery_sources=post.get('discovery_sources',[]),
                     lead_seconds=(event.get('target_at')-post['first_seen_at']) if event.get('target_at') and post.get('first_seen_at') else None,
                     lead_reason=None if event.get('target_at') and post.get('first_seen_at') else 'no_verified_deadline_or_first_seen')
        root=(state.get('posts') or {}).get(event.get('root_id'),{})
        entry['lead_to_rollout_seconds']=(event['published_at']-root['first_seen_at']) if event.get('delivery_state')=='rolling' and root.get('first_seen_at') is not None else None
        if event.get('status')=='expired':entry['outcome']='expired_not_confirmed'
    active,_=_snapshot(state,cfg,now,context,show_reset=config.get('panel_display',{}).get('show_reset_opportunities',True))
    selected=active.get('selected_event')
    if selected:
        key=selected['event_id']+':'+selected['revision']
        if key in history and history[key]['first_selected_at'] is None:history[key]['first_selected_at']=now
    state['event_history']=dict(list(history.items())[-200:])


def _candidate_diagnostics(state,snapshot,now,cfg=None):
    selected=snapshot.get('selected_event') or {}
    cfg=cfg or policy.DEFAULTS
    current,decisions=parser.parse_posts(list(state.get('posts',{}).values()),now=now,
        max_horizon_seconds=cfg['max_forecast_days']*86400,series_records=state.get('series_records'))
    reasons={row.get('post_id'):row.get('reason') for row in decisions}
    current.extend(r for r in analysis_pipeline.snapshot().get('revisions',[]) if analysis_pipeline.current_revision(r,state.get('posts') or {},cfg))
    analyses={row['post_id']:row for row in current}
    rows=[]
    for post in sorted(state.get('posts',{}).values(),key=lambda p:p['published_at'],reverse=True)[:30]:
        event=analyses.get(post['id']);reason=reasons.get(post['id'],'not_an_event')
        is_selected=bool(event and selected.get('event_id')==event.get('event_id') and selected.get('revision')==event.get('revision'))
        outcome='user_confirmed' if event and observations.user_confirmed(event) else 'candidate_not_trusted' if not public_events.trusted(post,cfg) and post.get('source_type')!='official_changelog' else 'selected' if is_selected else ('expired' if event and event.get('expires_at',0)<=now else event.get('status') if event else reason)
        rows.append(dict(source_author=post['author'],identity_trust='trusted' if public_events.trusted(post,cfg) else 'candidate',post_id=post['id'],source_url=post['url'],text=post['text'][:1000],published_at=post['published_at'],
            first_seen_at=post.get('first_seen_at'),last_seen_at=post.get('last_seen_at'),selected=is_selected,
            first_recognized_at=next((h.get('first_recognized_at') for h in (state.get('event_history') or {}).values() if event and h.get('event_id')==event.get('event_id') and h.get('revision')==event.get('revision')),None),
            outcome=outcome,reason=reason,time_basis=event.get('time_basis') if event else None,
            display_label=' / '.join(view.display_lines(event)) if event and event.get('time_type') else None,
            timing_evidence='first_seen_unknown' if post.get('first_seen_at') is None else
                'collected_after_deadline' if event and event.get('target_at') and post['first_seen_at']>=event['target_at'] else 'collection_recorded'))
    return rows


def _next_query_time(config,state,cfg,now,context,snapshot):
    """Read-only estimate under current settings; re-evaluated after changes."""
    due=policy.decision(state,cfg,now=now)
    pending=analysis_pipeline.snapshot()
    model_next=pending.get('next_allowed_at') if pending.get('pending') else None
    options=[due['next_query_at']] if due['next_query_at'] is not None else []
    if pending.get('pending') and cfg.get('analysis_enabled') and not pending.get('auth_blocked') and pending.get('last_result')!='rules_only_missing_news_key':options.append(max(now,model_next or 0))
    return min(options) if options else None


def _publication_diagnostics(snapshot):
    # GET readback is publication evidence, never device ACK. This read has no
    # side effects and cannot trigger publication or an upstream refresh.
    selected=snapshot.get('selected_event') or {}
    try:
        path=Path(__file__).resolve().parents[2]/'tools/.cloud_publish_state.json'
        value=json.loads(path.read_text())
        rows=list((value.get('_desktop_publications') or {}).values())
        found=[]
        for row in rows:
            doc=row.get('document',{})
            ann=(((doc.get('screen') or {}).get('pages') or {}).get('ai') or {}).get('announcements') or {}
            event=ann.get('selected_event') or {}
            if event.get('event_id')==selected.get('event_id') and event.get('revision')==selected.get('revision') and selected:
                found.append(dict(at=row.get('last_success_at'),event_id=event['event_id'],revision=event['revision'],upload_completed_at=row.get('upload_completed_at'),readback_verified_at=row.get('readback_verified_at'),legacy_times_unknown=row.get('readback_verified_at') is None))
        from .codex_event_receipts import diagnostics as device_diagnostics
        receipts=device_diagnostics(selected,value.get('_desktop_publications'))
        return dict(publication_attempts=list((value.get('_announcement_publish_attempts') or {}).values())[-50:],event_history=list((value.get('_announcement_history') or {}).values())[-50:],device_projections=list(value.get('_announcement_projection',{}).values()),matching_verified_publications=found,device_receipts=receipts,device_ack=receipts['state']=='matched',physical_confirmed=False,note='云端回读与设备网络回执均不代表实屏验收')
    except (OSError,ValueError,TypeError,AttributeError):return dict(matching_verified_publications=[],device_ack=False)


class SourceFailure(Exception):
    def __init__(self, reason, *, status=None, headers=None, detail=None, stage="primary", elapsed_ms=None):
        self.reason, self.status, self.headers = reason, status, headers or {}
        self.partial = None
        self.detail, self.stage, self.elapsed_ms = detail, stage, elapsed_ms
        super().__init__(reason)


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname != HOST or parsed.port not in (None, 443) or parsed.username or parsed.password:
            raise SourceFailure("redirect_rejected")
        # Even same-host redirects would hide extra HTTP requests from the
        # four-request budget. Fail closed rather than following a chain.
        raise SourceFailure("redirect_rejected")


def _request(path, query, timeout):
    if not re.fullmatch(r"/2/(?:profile/[A-Za-z0-9_]{1,15}/statuses|status/[0-9]{5,24})", path):
        raise SourceFailure("invalid_fixed_host_path")
    url = "https://" + HOST + path + ("?" + urllib.parse.urlencode(query) if query else "")
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "InkSight-experimental-announcements/1"}, method="GET")
    started=time.monotonic()
    stage="connect"
    try:
        with urllib.request.build_opener(_SameHostRedirect()).open(request, timeout=timeout) as response:
            if response.status == 204:
                return 204, None
            if response.status != 200:
                raise SourceFailure("unexpected_http_status", status=response.status)
            headers = dict(response.headers)
            stage="read"
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise SourceFailure("response_too_large")
            if response.headers.get_content_type() != "application/json":
                raise SourceFailure("non_json_response")
            try:
                body = json.loads(data.decode("utf-8",errors="strict"))
            except UnicodeDecodeError:
                raise SourceFailure("decode",stage="decode") from None
            except ValueError:
                raise SourceFailure("invalid_json",stage="parse")
            code = body.get("code") if isinstance(body, dict) else None
            if type(code) is not int or code != 200:
                raise SourceFailure("provider_error", status=code, headers=headers)
            return 200, body
    except urllib.error.HTTPError as exc:
        raise SourceFailure("http_error", status=exc.code, headers=dict(exc.headers or {}),detail=summary(exc),stage=stage,elapsed_ms=round((time.monotonic()-started)*1000,1)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason=failure_reason(exc)
        if reason=="timeout":reason="read_timeout" if stage=="read" else "connect_timeout"
        raise SourceFailure(reason,detail=summary(exc),stage=stage,elapsed_ms=round((time.monotonic()-started)*1000,1)) from None


def _retry_at(error, now, cfg, failures):
    headers = {k.lower(): v for k, v in error.headers.items()}
    waits = [now + automation_schedule.retry_wait(failures)]
    if error.status in (401, 403):
        waits.append(now + cfg["forbidden_backoff_seconds"])
    retry = headers.get("retry-after")
    if retry:
        try:
            waits.append(now + max(0, float(retry)))
        except ValueError:
            try:
                waits.append(parsedate_to_datetime(retry).timestamp())
            except (ValueError, TypeError, OverflowError):
                pass
    for key in ("x-ratelimit-reset", "ratelimit-reset"):
        try:
            value = float(headers.get(key, ""))
            if parser.finite(value):
                waits.append(value if value > 1e9 else now + max(0, value))
        except ValueError:
            pass
    return max(w for w in waits if parser.finite(w))


def _collect_one(state, cfg, now, requester, context=None, auxiliary_requester=None, auxiliary_checkpoint=None):
    posts = dict(state.get("posts") or {})
    tombstones = dict(state.get("tombstones") or {})
    diagnostics, calls, seen_ids = [], 0, set()
    request_trace=[]
    watermark = state.get("watermark") or 0
    overlap_due = not state.get("last_overlap_at") or now - state["last_overlap_at"] >= cfg["overlap_recheck_minutes"] * 60
    auxiliary = sources.collect(state.get('auxiliary_sources'),cfg,now,requester=auxiliary_requester,checkpoint=auxiliary_checkpoint)

    def checkpoint(error):
        # A later network failure must not discard an already verified own
        # cancellation/correction. Keep partial evidence, never success slots,
        # watermark or source-success timestamps from an incomplete operation.
        keep = sorted((p for p in posts.values() if parser.finite(p.get("published_at"))
                       and 0 <= now - p["published_at"] <= max(14,cfg["max_post_age_days"]) * 86400),
                      key=lambda p: (p["published_at"], int(p["id"])), reverse=True)[:MAX_POSTS]
        analysis, rejected = parser.parse_posts(keep, now=now,
            max_horizon_seconds=cfg["max_forecast_days"] * 86400, series_records=state.get("series_records"))
        error.partial = {"posts": {p["id"]: p for p in keep},
                         'terminal_revisions':_retirements(state,analysis,now,cfg),
                         'auxiliary_sources': auxiliary,
                         "tombstones": {k: v for k, v in tombstones.items() if k in ({p["id"] for p in keep}|{r["anchor_post_id"] for r in state.get("series_records",[])})},
                         "request_trace":request_trace,"analysis": analysis[-MAX_POSTS * 2:], "diagnostics": (diagnostics + rejected)[-50:]}
        return error

    def get(path, query):
        nonlocal calls
        if calls >= MAX_REQUESTS:
            raise checkpoint(SourceFailure("request_budget_exhausted"))
        calls += 1
        started=time.monotonic()
        operation='timeline' if '/profile/' in path else 'status'
        try:
            result=requester(path, query, cfg['timeout_seconds'])
            request_trace.append(dict(stage='primary',operation=operation,status=result[0],elapsed_ms=round((time.monotonic()-started)*1000,1)))
            return result
        except SourceFailure as error:
            if error.elapsed_ms is None:error.elapsed_ms=round((time.monotonic()-started)*1000,1)
            request_trace.append(dict(stage=error.stage,operation=operation,status=error.status,reason=error.reason,elapsed_ms=error.elapsed_ms,summary=error.detail))
            raise checkpoint(error)

    def merge(body, *, checked=False, via="fxembed_timeline"):
        try:
            fresh, rejected = parser.normalize_posts(body, cfg["target_handle"], now,
                max_posts=MAX_POSTS, max_age_seconds=max(14,cfg["max_post_age_days"]) * 86400,
                author_id=cfg["target_user_id"])
        except ValueError:
            raise checkpoint(SourceFailure("invalid_timeline_schema")) from None
        diagnostics.extend(rejected)
        for row in fresh:
            seen_ids.add(row["id"])
            row["collected_at"] = now  # Legacy last-collection field, never first-seen evidence.
            previous = posts.get(row["id"])
            row['first_seen_at']=previous.get('first_seen_at') if previous else now
            row['last_seen_at']=now
            row['first_discovered_via']=previous.get('first_discovered_via','unknown_legacy') if previous else via
            hints=[(source.get('link_first_seen',{}).get(row['id']),name) for name,source in auxiliary.items()
                   if parser.finite(source.get('link_first_seen',{}).get(row['id']))]
            if not previous and hints:
                discovered,origin=min(hints)
                if discovered<=now:row.update(first_seen_at=discovered,first_discovered_via=origin)
            row['first_verified_at']=previous.get('first_verified_at') if previous else now
            row['discovery_sources']=list(dict.fromkeys((previous or {}).get('discovery_sources',[])+[via]))
            import hashlib
            row['content_version']=hashlib.sha256((row['author_id']+row['id']+row['text']).encode()).hexdigest()[:24]
            if previous and previous.get('verified_at') and not checked and previous.get('text')!=row['text']:
                diagnostics.append({'post_id':row['id'],'reason':'timeline_targeted_conflict_kept_verified'})
                continue
            if previous and previous.get("text") != row["text"]:
                row["previous_text"] = previous.get("text", "")[:4000]
                row["edited_observed_at"] = now
            elif previous:
                for key in ("previous_text", "edited_observed_at"):
                    if key in previous:
                        row[key] = previous[key]
            posts[row["id"]] = row
            if checked:
                row['verified_at']=now
                tombstones.pop(row["id"], None)
            elif previous and previous.get('verified_at'):
                row['verified_at']=previous['verified_at']
        return fresh

    path = "/2/profile/" + cfg["target_handle"] + "/statuses"
    query = {"count": cfg["page_size"], "with_replies": "1"}
    if not state.get("series_records") and not watermark:query["since"]=int(now-14*86400)
    if watermark:
        query["since"] = max(0, int(watermark) - 1)
    status, body = get(path, query)
    newest = []
    if status == 200:
        newest = merge(body)
    elif status != 204:
        raise checkpoint(SourceFailure("timeline_failed", status=status))
    # Revisit a bounded overlap independently of the incremental 204 result.
    # A single page is enough for overlap; no unbounded cursor traversal.
    if overlap_due and watermark and calls < MAX_REQUESTS:
        status, overlap = get(path, {**query, "since": max(0, int(watermark) - cfg["overlap_hours"] * 3600)})
        if status == 200:
            merge(overlap)
        elif status != 204:
            raise checkpoint(SourceFailure("overlap_failed", status=status))
    elif status == 200:
        cursor = (body.get("cursor") or {}).get("bottom") if isinstance(body.get("cursor"), dict) else None
        pages, used = 1, set()
        while cursor and pages < cfg["max_pages"] and calls < 2:
            if not isinstance(cursor, str) or len(cursor) > 512 or cursor in used or any(ord(c) < 32 for c in cursor):
                diagnostics.append({"reason": "invalid_or_repeated_cursor"}); break
            used.add(cursor)
            status, page = get(path, {"count": cfg["page_size"], "with_replies": "1", "cursor": cursor})
            if status != 200:
                raise checkpoint(SourceFailure("page_failed", status=status))
            merge(page); pages += 1
            cursor = (page.get("cursor") or {}).get("bottom") if isinstance(page.get("cursor"), dict) else None
    # Verify up to two active forecast sources even when incremental has no
    # newer posts; timeline absence itself is never treated as deletion.
    revisions, _ = parser.parse_posts(list(posts.values()), now=now,
        max_horizon_seconds=cfg["max_forecast_days"] * 86400, series_records=state.get("series_records"))
    revisions.extend(_retirements(state,revisions,now,cfg))
    selected = parser.select_events(revisions, now=now, plan=None)  # Collection never depends on private account scope.
    active_sources = list(dict.fromkeys(r["post_id"] for r in selected.values()))[:2]
    for ident in active_sources:
        if ident in seen_ids or calls >= MAX_REQUESTS:
            continue
        try:
            code, checked = get("/2/status/" + ident, {})
        except SourceFailure as error:
            if error.status == 404:
                tombstones[ident] = {"at": now, "reason": "source_unavailable"}
                diagnostics.append({"post_id": ident, "reason": "source_unavailable"})
                continue
            raise
        row = checked.get("status") if isinstance(checked, dict) else None
        if code == 200 and isinstance(row, dict) and row.get("type") == "tombstone":
            tombstones[ident] = {"at": now, "reason": str(row.get("reason") or "unavailable")[:32]}
        elif code == 200 and isinstance(row, dict) and str(row.get("id")) == ident:
            merge({"code": 200, "results": [row]},checked=True)
        else:
            raise checkpoint(SourceFailure("invalid_post_check_schema"))
    # Auxiliary links are hints only. Reuse the same four primary GET budget;
    # verify own author + stable ID + timestamp, then at most one missing own
    # parent. Historic/foreign/guessed third-party dates cannot create events.
    candidates=list(dict.fromkeys(p['parent_id'] for p in sorted(posts.values(),key=lambda p:p['published_at'],reverse=True)
                                 if p.get('parent_id') and p['parent_id'] not in posts))[:2]
    for name,row in auxiliary.items():
        if row.get('state')=='current' and now-row.get('last_success_at',0)<cfg['max_post_age_days']*86400:
            for ident in row.get('post_ids',[]):
                if ident not in candidates and ident not in posts: candidates.append(ident)
    for ident in candidates[:2]:
        if calls>=MAX_REQUESTS: break
        try:
            code,body=get('/2/status/'+ident,{})
            row=body.get('status') if isinstance(body,dict) else None
            if code!=200 or not isinstance(row,dict) or str(row.get('id'))!=ident:
                diagnostics.append({'post_id':ident,'reason':'auxiliary_primary_unverified'});continue
            hint_source=next((name for name,source in auxiliary.items() if ident in source.get('post_ids',[])),'own_reply_chain')
            fresh=merge({'code':200,'results':[row]},checked=True,via=hint_source)
            for post in fresh:
                parent=post.get('parent_id')
                if parent and parent not in posts and calls<MAX_REQUESTS:
                    parent_code,parent_body=get('/2/status/'+parent,{})
                    parent_row=parent_body.get('status') if isinstance(parent_body,dict) else None
                    if parent_code==200 and isinstance(parent_row,dict) and str(parent_row.get('id'))==parent:
                        merge({'code':200,'results':[parent_row]},checked=True)
        except SourceFailure as error:
            diagnostics.append({'post_id':ident,'reason':'auxiliary_primary_unverified','http_status':error.status})
            # A failed hint lookup is not deletion and does not erase verified
            # evidence or turn a successful main timeline into an empty result.
            if error.status==429: raise
    keep = sorted((p for p in posts.values() if 0 <= now - p["published_at"] <= max(14,cfg["max_post_age_days"]) * 86400),
                  key=lambda p: (p["published_at"], int(p["id"])), reverse=True)[:MAX_POSTS]
    series_records,_=parser.series_state(keep,state.get("series_records"))
    revisions, parse_diagnostics = parser.parse_posts(keep, now=now,
        max_horizon_seconds=cfg["max_forecast_days"] * 86400, series_records=state.get("series_records"))
    return {"request_trace":request_trace,"series_records":series_records,"posts": {p["id"]: p for p in keep}, "analysis": revisions[-MAX_POSTS * 2:],
            'terminal_revisions':_retirements(state,revisions,now,cfg),
            'auxiliary_sources':auxiliary,
            "tombstones": {k: v for k, v in tombstones.items() if k in ({p["id"] for p in keep}|{r["anchor_post_id"] for r in state.get("series_records",[])})},
            "diagnostics": (diagnostics + parse_diagnostics)[-50:], "requests": calls,
            "watermark": max([watermark] + [p["published_at"] for p in newest]),
            "last_overlap_at": now if overlap_due else state.get("last_overlap_at", 0)}


def _collect(state,cfg,now,requester,context=None,auxiliary_requester=None,auxiliary_checkpoint=None):
    """One shared bounded budget across authors, discovery and supplements."""
    if cfg.get('authors') is None and not cfg.get('official_changelog_enabled') and not cfg.get('original_fallback_enabled'):
        return _collect_one(state,cfg,now,requester,context,auxiliary_requester,auxiliary_checkpoint)
    posts=dict(state.get('posts') or {});statuses=dict(state.get('source_statuses') or {})
    merged=dict(state);calls=0;success=0;failures=[];traces=[];tombs=dict(state.get('tombstones') or {})
    budget=cfg.get('source_request_budget',12);aux_cache={}
    primary_budget=budget-2 if cfg.get('official_changelog_enabled') and budget>=6 else budget
    def request(path,query,timeout):
        nonlocal calls
        if calls>=primary_budget:raise SourceFailure('request_budget_exhausted')
        calls+=1;return requester(path,query,timeout)
    def aux(name,path,timeout):
        nonlocal calls
        if (name,path) in aux_cache:return aux_cache[(name,path)]
        if calls>=primary_budget:raise sources.DiscoveryError('request_budget_exhausted')
        calls+=1;aux_cache[(name,path)]=(auxiliary_requester or sources.request)(name,path,timeout)
        return aux_cache[(name,path)]
    author_states=dict(state.get('author_states') or {})
    ordered=sorted(public_events.authors(cfg),key=lambda a:author_states.get(a['user_id'],{}).get('last_attempt_at',0))
    for author in ordered:
        if calls>=primary_budget:break
        key=author['user_id'];old=author_states.get(key,{})
        if now<old.get('next_allowed_at',0):continue
        own=public_events.author_config(cfg,author)
        local=dict(state,posts={k:v for k,v in posts.items() if v.get('author_id')==key},
                   watermark=old.get('watermark',0),last_overlap_at=old.get('last_overlap_at',0),
                   auxiliary_sources=old.get('auxiliary_sources',{}))
        try:
            result=_collect_one(local,own,now,request,context,aux,None)
            public_events.verify_samples(author,list(result['posts'].values()),now)
            posts.update(result['posts']);tombs.update(result['tombstones']);success+=1
            author_states[key]=dict(watermark=result['watermark'],last_overlap_at=result['last_overlap_at'],
                                    auxiliary_sources=result['auxiliary_sources'],next_allowed_at=0,last_attempt_at=now)
            statuses[author['handle']]=dict(state='current',at=now,trust=author['trust'],identity_ready=public_events.identity_ready(author),new_links=len(set(result['posts'])-set(local['posts'])),
                duplicate_links=len(set(result['posts'])&set(local['posts'])))
            traces.extend(dict(row,author=author['handle']) for row in result['request_trace'])
            if key==cfg['target_user_id']:merged.update({k:v for k,v in result.items() if k not in {'posts','tombstones','requests','request_trace'}})
        except SourceFailure as e:
            failures.append(e)
            if e.partial:
                posts.update(e.partial.get('posts',{}));tombs.update(e.partial.get('tombstones',{}))
                if key==cfg['target_user_id']:merged.update({k:v for k,v in e.partial.items() if k not in {'posts','tombstones'}})
                pending=merged.setdefault('pending_originals',{})
                for name,row in e.partial.get('auxiliary_sources',{}).items():
                    for ident in row.get('post_ids',[]):
                        if ident not in posts:pending.setdefault(ident,dict(id=ident,author=author['handle'],author_id=key,
                            url=f"https://x.com/{author['handle']}/status/{ident}",first_discovered_via=name,first_seen_at=now,
                            state='pending_verification'))
                merged['pending_originals']=dict(list(pending.items())[-100:])
            statuses[author['handle']]=dict(state='pending_verification',reason=e.reason,http_status=e.status,at=now,trust=author['trust'])
            author_states[key]=dict(old,next_allowed_at=_retry_at(e,now,cfg,1),last_attempt_at=now)
    from . import codex_public_source_io as io
    def public_get(url,timeout):
        nonlocal calls
        if calls>=budget:raise ValueError('request_budget_exhausted')
        calls+=1;return io.get(url,timeout)
    sources.retire_originals(merged,posts,cfg,now)
    if cfg.get('original_fallback_enabled') and failures:
        candidates=sorted(merged.get('pending_originals',{}).values(),key=lambda p:int(p['id']),reverse=True)+sorted(posts.values(),key=lambda p:p['published_at'],reverse=True)
        for post in candidates[:1]:
            if post.get('source_type')=='official_changelog':continue
            try:
                row=io.original(post,cfg['timeout_seconds'],requester=public_get)
                if not 0<=now-row['published_at']<=14*86400:raise ValueError('original_time_out_of_range')
                posts[row['id']]=dict(row,first_seen_at=post.get('first_seen_at'),last_seen_at=now,verified_at=now)
                merged.get('pending_originals',{}).pop(row['id'],None)
                tombs.pop(row['id'],None);success+=1
                statuses['public_original']=dict(state='verified',at=now,post_id=row['id'])
            except Exception as e:
                statuses['public_original']=dict(state='pending_verification',reason=str(e) if isinstance(e,ValueError) else type(e).__name__,at=now,post_id=post['id'])
    if cfg.get('official_changelog_enabled'):
        try:
            official=io.official(now,cfg['timeout_seconds'],requester=public_get)
            for row in official:
                prior=posts.get(row['id'],{});row.update(first_seen_at=prior.get('first_seen_at',now),last_seen_at=now,verified_at=now);posts[row['id']]=row
            success+=1;statuses['official_changelog']=dict(state='current',at=now,new_links=len(official))
        except Exception as e:statuses['official_changelog']=dict(state='pending_verification',reason=str(e) if isinstance(e,ValueError) else type(e).__name__,at=now)
    keep=sorted((p for p in posts.values() if 0<=now-p['published_at']<=14*86400),key=lambda p:p['published_at'],reverse=True)[:MAX_POSTS]
    merged.update(posts={p['id']:p for p in keep},tombstones=tombs,source_statuses=statuses,
                  author_states=author_states,requests=calls,request_trace=traces[-30:])
    if not success:
        error=failures[0] if failures else SourceFailure('sources_pending_verification')
        error.partial=merged;raise error
    return merged


def _source_conflicts(state,active):
    result=[]
    for event in active.values():
        if not isinstance(event,dict) or event.get('kind') not in view.KINDS:continue
        for name,source in (state.get('auxiliary_sources') or {}).items():
            for ident,hint in (source.get('field_hints') or {}).items():
                if ident not in event.get('evidence_post_ids',[]):continue
                result.append({'source':name,'post_id':ident,'primary_time_zone':event.get('source_time_zone'),
                    'primary_target_at':event.get('target_at'),'auxiliary_clocks_unverified':hint.get('clocks',[]),
                    'auxiliary_zones_unverified':hint.get('zones',[]),'policy':'primary_literal_time_wins',
                    'needs_manual_comparison':True,'event_fields_overridden':False})
    return result


def _analysis_config(state,cfg,now):
    """Only complete, verified primary-priority facts suppress paid analysis."""
    from . import codex_reset_site
    covered={r['post_id'] for r in codex_reset_site.revisions(state.get('reset_site',{}),now)
             if r['status'] in {'fulfilled','pending'}}
    return dict(cfg,_verified_source_post_ids=sorted(covered))


def tick(*, now=None, config=None, context=None, requester=None, auxiliary_requester=None, manual=False, model_caller=None) -> dict:
    """One bounded operation; safe on startup, wake, tick and concurrent triggers."""
    from . import host_network
    if host_network.snapshot(now=now).get("offline"):
        return {"queried": False, "reason": "offline_deferred"}
    if not _poll_lock.acquire(blocking=False):
        return {"queried": False, "reason": "concurrent_coalesced"}
    try:
        with desktop_service.gate.work() as admitted:
            if not admitted:
                return {"queried": False, "reason": "paused"}
            config = config or _config()
            cfg = config.get("codex_announcements") or policy.DEFAULTS
            if not cfg.get("enabled"):
                return {"queried": False, "reason": "disabled"}
            from . import gmail_service
            mail_result=gmail_service.tick(config,time.time() if now is None else now)
            if mail_result.get('new_notices'):
                manual=True
            with state_store.file_lock(STATE_FILE, operation="announcement-poll"):
                current = time.time() if now is None else now
                state = _state(cfg)
                context = context if context is not None else account_context(cfg, current)
                sources.retire_originals(state,state.get('posts',{}),cfg,current)
                if state.get('analysis_enqueue_pending'):
                    try:
                        analysis_pipeline.enqueue(state.get('posts') or {},cfg,current)
                        state['analysis_enqueue_pending']=False
                        state_store.write_json(STATE_FILE,state)
                    except state_store.StateStoreError:
                        pass
                # One 5/15-minute site-lag pair per ORIGINAL statement, not
                # per message, sender, restart or revised receipt timestamp.
                mail_plans=state.setdefault('mail_site_followups',{})
                if mail_result.get('new_notices'):
                    for notice in mail_result.get('notices',[]):
                        ident=notice['post_id']
                        mail_plans.setdefault(ident,{'first_seen_at':current,'points':[current+300,current+900],'attempted':[]})
                    state['mail_site_followups']=dict(list(mail_plans.items())[-50:])
                mail_due=[]
                for ident,plan in state['mail_site_followups'].items():
                    for point in plan['points']:
                        if point<=current and point not in plan['attempted']:
                            mail_due.append((ident,point))
                if mail_due and current>=state.get('next_allowed_at',0) and not state.get('auth_blocked'):
                    manual=True
                    for ident,point in mail_due:state['mail_site_followups'][ident]['attempted'].append(point)
                manual=manual or bool(state.get("manual_pending"))
                events, _ = _events(state, cfg, current, context)
                revisions,_=_revisions(state,cfg,current,context)
                _prepare_followups(state,revisions,cfg,current)
                _update_event_history(state,cfg,current,context,config)
                # Local account data is consumed only by this private module.
                observations.observe([e for e in events.values() if not observations.user_confirmed(e)],observations.sample(current),current)
                due = policy.decision(state, cfg, now=current, mode=policy.mode_at(config, current),
                                      remaining=context.get("remaining"), events=events, manual=manual)
                # Site/API own daily slot and backoff are independent of X's
                # auth/transport failures. Gmail missing consent never blocks it.
                from . import codex_reset_site
                site_state=state.get('reset_site',{})
                site_slot,_=automation_schedule.daily_slot(current)
                site_needed=(manual or bool(mail_due) or due.get('reason')=='event_followup' or site_state.get('daily_success_slot')!=site_slot)
                if cfg.get('reset_site_enabled',False) and site_needed and current>=site_state.get('next_allowed_at',0):
                    checked=codex_reset_site.collect(site_state,current)
                    if checked.get('last_result')=='current':checked['daily_success_slot']=site_slot
                    state['reset_site']=checked
                    for ident,point in mail_due:
                        if point not in state['mail_site_followups'][ident]['attempted']:state['mail_site_followups'][ident]['attempted'].append(point)
                    state_store.write_json(STATE_FILE,state)
                if due["coalesce"] and state.get("last_attempt_at", 0) <= state.get("last_success_at", 0):
                    for slot in due["slots"]:
                        state["slot_success"][slot] = state["last_success_at"]
                    state_store.write_json(STATE_FILE, state)
                    return {"queried": False, "reason": "successful_boundary_coalesced"}
                had_manual_pending=bool(state.get('manual_pending'))
                state['manual_pending']=False
                if not due['due']:
                    # Analyze pending public context without repeating source HTTP.
                    analyzed=analysis_pipeline.process_one(_analysis_config(state,cfg,current),None if now is None else current,caller=model_caller)
                    if analyzed.get('analyzed'):
                        _update_event_history(state,cfg,current,context,config)
                        state_store.write_json(STATE_FILE,state)
                        return dict(queried=False,reason='pending_analysis_only',analysis=analyzed)
                    active,_=_snapshot(state,cfg,current,context,show_reset=config.get('panel_display',{}).get('show_reset_opportunities',True))
                    analysis_pipeline.record_publication(active.get('selected_event'),_publication_diagnostics(active))
                    state_store.write_json(STATE_FILE,state)
                    return {"queried": False, "reason": due["reason"]}
                run_reason='manual' if manual else due['reason']
                automation_schedule.record_announcement_run(state,current,run_reason,'started')
                covered_checks=followup.reserve(state,current,extra=due['reason']=='event_followup')
                state.update(last_attempt_at=current, inflight_until=current + cfg.get('source_request_budget',MAX_REQUESTS) * cfg["timeout_seconds"] +
                             4*cfg.get('auxiliary_timeout_seconds',6) + 15)
                state_store.write_json(STATE_FILE, state)
                try:
                    def primary_auxiliary_checkpoint(result):
                        state['auxiliary_sources']=result
                        state_store.write_json(STATE_FILE,state)
                    collected = _collect(state, cfg, current, requester or _request, context,auxiliary_requester,primary_auxiliary_checkpoint)
                    finished = time.time() if now is None else now
                    automation_schedule.record_announcement_run(state,finished,run_reason,'success',posts=collected.get('posts',{}))
                    state.update(collected, last_success_at=finished, next_allowed_at=finished + 60, pending_slots=[],
                                 failures=0, inflight_until=0, last_result="current")
                    all_revisions,_=_revisions(state,cfg,finished,context)
                    _prepare_followups(state,all_revisions,cfg,finished)
                    live_events,_=_events(state,cfg,finished,context)
                    observations.observe([e for e in live_events.values() if not observations.user_confirmed(e)],observations.sample(finished),finished)
                    for key in covered_checks:state['event_check_plans'][key].update(result='source_checked',finished_at=finished)
                    _update_event_history(state,cfg,finished,context,config)
                    for slot in set(due["slots"] + policy.relevant_slots(cfg, finished)):
                        state["slot_success"][slot] = finished
                    # Keep 14 days of success slots, keyed by Beijing date.
                    cutoff = datetime.fromtimestamp(finished - 14 * 86400, policy.BJ).strftime("%Y-%m-%d")
                    state["slot_success"] = {k: v for k, v in state["slot_success"].items() if k[:10] >= cutoff}
                    state['daily_success_slot']=automation_schedule.daily_slot(finished)[0]
                    state['auth_blocked']=False
                    state['analysis_enqueue_pending']=True
                    # Durable source checkpoint precedes model work. A failed
                    # analysis never turns successful collection into a retry GET.
                    state_store.write_json(STATE_FILE,state)
                    try:
                        analysis_pipeline.enqueue(state['posts'],cfg,finished)
                        state['analysis_enqueue_pending']=False
                        state_store.write_json(STATE_FILE,state)
                        analyzed=analysis_pipeline.process_one(_analysis_config(state,cfg,finished),None if now is None else finished,caller=model_caller)
                    except state_store.StateStoreError:
                        analyzed=dict(analyzed=False,ok=False,reason='analysis_state_unavailable')
                    _update_event_history(state,cfg,time.time() if now is None else finished,context,config)
                    state_store.write_json(STATE_FILE, state)
                    return {"queried": True, "ok": True, "requests": collected["requests"], "analysis":analyzed}
                except (SourceFailure, ValueError, TypeError, KeyError) as error:
                    automation_schedule.record_announcement_run(state,time.time() if now is None else current,run_reason,'failed',failure=getattr(error,'reason',type(error).__name__))
                    failure = error if isinstance(error, SourceFailure) else SourceFailure("invalid_provider_schema")
                    for key in covered_checks:state['event_check_plans'][key].update(result='source_failed',reason=failure.reason)
                    if failure.partial:
                        state.update(failure.partial)
                        state['analysis_enqueue_pending']=True
                    state["failures"] = min(1000, state.get("failures", 0) + 1)
                    if failure.status in {401,403}:state["auth_blocked"]=True
                    state.update(last_error=dict(at=current,reason=failure.reason,stage=failure.stage,status=failure.status,summary=failure.detail,elapsed_ms=failure.elapsed_ms),inflight_until=0, last_result=failure.reason,
                                 last_http_status=failure.status,
                                 pending_slots=due["slots"],
                                 next_allowed_at=_retry_at(failure, current, cfg, state["failures"]))
                    _update_event_history(state,cfg,current,context,config)
                    state_store.write_json(STATE_FILE, state)
                    return {"queried": True, "ok": False, "reason": failure.reason, "status": failure.status}
    except (state_store.StateStoreError, ValueError, TypeError, KeyError):
        return {"queried": False, "reason": "state_or_configuration_unavailable"}
    finally:
        _poll_lock.release()


def request_manual():
    if desktop_service.gate.paused:return dict(accepted=False,reason='paused')
    if _poll_lock.locked():return dict(accepted=False,reason='in_progress')
    cfg=_config().get('codex_announcements') or policy.DEFAULTS
    if not cfg.get('enabled'):return dict(accepted=False,reason='disabled')
    with state_store.file_lock(STATE_FILE,operation='announcement-poll'):
        state=_state(cfg);now=time.time()
        if now<max(state.get('next_allowed_at',0),state.get('inflight_until',0)):
            return dict(accepted=False,reason='backoff')
        if state.get('manual_pending'):return dict(accepted=False,reason='in_progress')
        state['auth_blocked']=False
        state['manual_pending']=True
        state_store.write_json(STATE_FILE,state)
    threading.Thread(target=lambda:tick(manual=True),name='announcement-manual',daemon=True).start()
    return dict(accepted=True)


def _loop():
    while not _stop.is_set():
        try:
            tick()
        except Exception:
            # Never break unrelated source collectors or emit public-post text.
            pass
        _stop.wait(TICK_SECONDS)


def start_poller():
    global _thread
    if _thread is None or not _thread.is_alive():
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="codex-announcement-poller", daemon=True)
        _thread.start()
    return _thread


def stop_poller():
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=1)


def _confirmable_events(state,cfg,now,context):
    if not context.get('account_present') or not context.get('plan'):return []
    rows,_=_revisions(state,cfg,now,context);latest={}
    for r in sorted(rows,key=lambda r:(r['published_at'],r['post_id'])):latest[r['event_id']]=r
    return [r for r in latest.values() if r.get('kind') in view.KINDS and r.get('status') in {'pending','expired'}
            and (not r.get('plans') or 'all' in r['plans'] or context['plan'] in r['plans']) and not observations.user_confirmed(r)]


def confirm_received(event_id,now=None,*,via='local_console',expected_revision=None):
    """Resolve a trusted local public event before persisting a user receipt."""
    now=time.time() if now is None else now
    cfg=(_config().get('codex_announcements') or policy.DEFAULTS);state=_state(cfg)
    revisions,_=_revisions(state,cfg,now,dict(plan=None))
    rows=[r for r in revisions if r.get('event_id')==event_id and r.get('kind') in view.KINDS]
    if not rows:raise ValueError('verified_reset_event_not_found')
    event=max(rows,key=lambda r:(r['published_at'],r['post_id']))
    if event.get('status') not in {'pending','expired'}:raise ValueError('event_already_closed_or_unavailable')
    if expected_revision is not None and expected_revision!=event.get('revision'):raise ValueError('event_changed_refresh_first')
    return observations.confirm_user(event,now,via=via)
