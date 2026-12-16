"""Persisted bounded Gmail polling, called by existing announcement worker.

Disabled defaults, single in-flight read, no additional daemon or paid work.
"""
import threading
import time
from . import state_store,gmail_reset_notices as notices,gmail_oauth
STATE_FILE=state_store.state_path('gmail_reset_notifications.json')
_lock=threading.Lock()


def tick(config,now=None,*,manual=False,reader=None):
    now=time.time() if now is None else now
    cfg=config.get('codex_announcements',{})
    if not cfg.get('gmail_enabled'):return {'state':'disabled','new_notices':0}
    if not _lock.acquire(False):return {'state':'checking','new_notices':0}
    try:
        with state_store.file_lock(STATE_FILE,operation='gmail-reset-notices'):
            value,error=state_store.read_json(STATE_FILE)
            if error not in (None,'missing'):return {'state':'state_unavailable','new_notices':0}
            state=value if isinstance(value,dict) else {}
            # Manual checks cannot bypass transport/auth backoff.
            from .codex_announcement_schedule import mode_at
            state['mode']=mode_at(config,now)
            from . import codex_announcements,codex_announcement_view
            try:state['active_event']=bool(codex_announcement_view.nearest_event(codex_announcements.snapshot(now=now,config=config),now))
            except Exception:state['active_event']=False
            result=(reader or notices.check)(state,now)
            state_store.write_json(STATE_FILE,result)
            return result
    except Exception:return {'state':'gmail_unavailable','new_notices':0}
    finally:_lock.release()


def cached():
    value,error=state_store.read_json(STATE_FILE)
    return value if not error and isinstance(value,dict) else {}


def diagnostics():
    state=cached()
    return {k:state.get(k) for k in ('state','last_attempt_at','last_success_at','last_error','next_allowed_at')}


def adopt(rows,now):
    """Email may supply missing execution time, not override current site time.

    Original source publication and round identity are mandatory. Receipt dates
    never supply either. Multiple pending rounds in one post stay unresolved.
    """
    import hashlib,json
    result=list(rows)
    for notice in cached().get('notices',[]):
        if notice.get('target_at') is None:continue
        matching=[r for r in result if r['post_id']==notice.get('post_id') and r.get('status')=='pending']
        unique={r['event_id']:r for r in matching}
        if len(unique)!=1:continue
        prior=next(iter(unique.values()))
        if prior.get('adopted_source')=='ai_resets_shared_api' or prior.get('target_at') is not None:continue
        origin=prior.get('original_published_at',prior['published_at']);target=notice['target_at']
        expiry=min(origin+48*3600,target+6*3600,prior['expires_at'])
        if not origin<=target<=origin+14*86400 or expiry<=now:continue
        adopted=dict(prior,target_at=target,expires_at=expiry,display_until=expiry,
            event_schema=4,retention_version=1,expiry_origin_at=origin,completion_state='not_confirmed',
            time_type='exact',time_relation='at',time_basis='verified_subscription_explicit_execution_line',
            source_time_zone='Asia/Shanghai',adopted_source='verified_subscription_email')
        adopted['revision']=hashlib.sha256(json.dumps(adopted,sort_keys=True).encode()).hexdigest()[:24]
        result=[adopted if r['event_id']==prior['event_id'] and r.get('status')=='pending' else r for r in result]
    return result


def recovery_hint(now):
    """Coalesce wake/restore, preserve actual failure backoff; no remote I/O."""
    with state_store.file_lock(STATE_FILE,operation='gmail-recovery-hint'):
        value,error=state_store.read_json(STATE_FILE)
        if error or not isinstance(value,dict):return
        if value.get('state')!='current' or now-value.get('last_recovery_hint',0)<60:return
        value.update(next_allowed_at=min(now,value.get('next_allowed_at',now)),last_recovery_hint=now)
        state_store.write_json(STATE_FILE,value)
