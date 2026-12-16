"""Fixed-source public reset API, shared with ai-resets.com (not independent votes).

No account data, cookies, model calls or arbitrary URL fetching. Missing current
status never implies completion. Cache failures preserve original event expiry.
"""
import hashlib
import json
import re
import ssl
from datetime import datetime
from urllib import request
from .codex_announcement_network import failure_reason, retry_seconds

BASE='https://codex-resets.com/api/v1/'
ATTRIBUTION='https://ai-resets.com/'
MAX_BYTES=512*1024

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def fetch(path, timeout=8):
    if path not in {'status','resets'}:raise ValueError('unsupported_reset_endpoint')
    import certifi
    opener=request.build_opener(NoRedirect(),request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
    with opener.open(request.Request(BASE+path,headers={'Accept':'application/json','User-Agent':'InkSight-reset-reader/1'}),timeout=timeout) as response:
        raw=response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('reset_response_too_large')
    return json.loads(raw)


def stamp(value):
    if not isinstance(value,str) or len(value)>64:raise ValueError('reset_time_missing')
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:raise ValueError('reset_timezone_missing')
    return int(dt.timestamp())


def entry(item, role):
    if not isinstance(item,dict):raise ValueError('reset_item_shape')
    ident=item.get('id');source=item.get('source') or {}
    if (not isinstance(ident,str) or not re.fullmatch(r'\d{5,24}',ident)
            or source.get('type')!='x_post' or source.get('author')!='thsottiaux'
            or source.get('url')!=f'https://x.com/thsottiaux/status/{ident}'
            or item.get('reset_type') not in {'regular','banked'}):
        raise ValueError('reset_origin_not_verified')
    published=stamp(item.get('announced_at'))
    text=item.get('text')
    if not isinstance(text,str) or not 0<len(text)<=12000:raise ValueError('reset_text_shape')
    return dict(id=ident,source_url=source['url'],published_at=published,text=text,
                reset_type=item['reset_type'],role=role,
                scheduled_at=stamp(item['scheduled_for']) if item.get('scheduled_for') else None)


def collect(previous,now,*,requester=None):
    out=dict(previous or {});out['last_attempt_at']=now
    try:
        body=(requester or fetch)('status')
        if body.get('meta',{}).get('api_version')!='v1':raise ValueError('reset_api_version')
        data=body['data']
        if not isinstance(data,dict) or not all(k in data for k in ('latest_reset','scheduled_reset','active_watch')):raise ValueError('reset_status_shape')
        items=[]
        for name,role in [('latest_reset','completed'),('scheduled_reset','scheduled')]:
            if data[name] is not None:
                row=entry(data[name],role)
                if role=='scheduled' and data[name].get('status')!='scheduled':raise ValueError('reset_schedule_status')
                items.append(row)
        # Active watch is deliberately retained as prediction metadata, not an
        # exact schedule derived from observed_at or the historical average.
        watch=data['active_watch']
        if watch is not None:
            if not isinstance(watch,dict) or watch.get('level') not in {'elevated','strong'}:raise ValueError('reset_watch_shape')
            stamp(watch.get('observed_at'));stamp(watch.get('expires_at'))
            watch={k:watch.get(k) for k in ('level','forecast_window','observed_at','expires_at','source')}
            if not isinstance(watch.get('forecast_window'),str) or len(watch['forecast_window'])>400:raise ValueError('reset_watch_window_shape')
        old={r['id']+':'+r['role']:r for r in out.get('items',[])}
        for row in items:
            key=row['id']+':'+row['role']
            if key in old:row['published_at']=min(old[key]['published_at'],row['published_at'])
            old[key]=row
        out.update(items=sorted(old.values(),key=lambda r:r['published_at'])[-30:],watch=watch,
            last_success_at=now,last_result='current',last_error=None,failures=0,next_allowed_at=now+60,
            shared_upstream=True,attribution=ATTRIBUTION)
    except Exception as exc:
        failures=min(8,int(out.get('failures',0))+1)
        status=getattr(exc,'code',None)
        delay=min(10800,300*2**(failures-1))
        if status in {401,403}:delay=86400
        if status==429:delay=max(delay,retry_seconds(getattr(exc,'headers',{}).get('Retry-After'),now))
        out.update(last_result='failed',last_error=('http_'+str(status)) if status else str(exc) if isinstance(exc,ValueError) else failure_reason(exc),
                   failures=failures,next_allowed_at=now+delay)
    return out


def revisions(cache, now):
    rows=[]
    for item in cache.get('items',[]):
        published=item['published_at'];target=item['scheduled_at']
        if not 0<published<=now:continue
        expiry=min(published+48*3600,target+6*3600) if target else published+48*3600
        kind='reset_grant' if item['reset_type']=='banked' else 'reset_unspecified'
        fulfilled=item['role']=='completed'
        if fulfilled and re.search(r'\btomorrow\b|\breset again\b',item['text'],re.I):continue
        row=dict(kind=kind,status='fulfilled' if fulfilled else 'pending' if expiry>now else 'expired',
            target_at=target,expires_at=expiry,post_id=item['id'],published_at=published,
            original_published_at=published,expiry_origin_at=published,source_url=item['source_url'],
            source_author='thsottiaux',confidence='explicit',delivery_state='completed' if fulfilled else 'expected',
            source_type='x',adopted_source='ai_resets_shared_api',event_schema=4,
            event_id='reset-site:'+item['id']+':'+kind,root_id=item['id'],plans=[],excluded_plans=[],
            time_type='exact' if target else 'unknown',time_relation='at',source_time_zone='UTC' if target else None,
            time_basis='upstream_scheduled_for' if target else 'upstream_no_execution_time',plan_scope='unspecified',
            event_phase='fulfilled' if fulfilled else 'future',retention_version=1,display_until=expiry,
            completion_state='official_fulfilled' if fulfilled else 'not_confirmed',
            field_sources={k:dict(post_id=item['id'],quote=item['text'],checked_by='shared-reset-api-v1') for k in ('kind','status','time')},
            evidence={'post_ids':[item['id']],'text':item['text']})
        row['revision']=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:24]
        rows.append(row)
    return rows


def merge(rows,cache,now):
    from . import codex_announcement_parser as parser
    result=list(rows)
    for adopted in revisions(cache,now):
        matching=[r for r in result if r['post_id']==adopted['post_id'] and
                  (r['kind']==adopted['kind'] or r['kind']=='quota_reset' and adopted['kind']=='reset_unspecified')
                  and (adopted['status']=='fulfilled' or r.get('status') in {'pending','expired'})]
        identities={r['event_id'] for r in matching}
        if len(identities)>1:
            # Mixed/multi-round statements need explicit round binding; API
            # category alone cannot erase a separate completion or future plan.
            continue
        if matching:
            old=max(matching,key=lambda r:r['published_at'])
            for key in ('event_id','root_id','semantic_id','budget_event_id','plans','excluded_plans','plan_scope'):
                if key in old:adopted[key]=old[key]
            adopted['kind']=old['kind']
            origin=min(old.get('original_published_at',old['published_at']),adopted['published_at'])
            adopted.update(original_published_at=origin,expiry_origin_at=origin)
            adopted['expires_at']=min(adopted['expires_at'],origin+48*3600,old.get('expires_at',origin+48*3600))
            if adopted['status']=='pending' and adopted['expires_at']<=now:adopted['status']='expired'
            adopted['display_until']=adopted['expires_at']
            result=[r for r in result if r not in matching]
        else:
            text=adopted['evidence']['text']
            excluded=sorted({parser.normalize_plan(m[1]) for m in re.finditer(r'\b(?:except|excluding|not for)\s+(free|plus|pro|business|team|enterprise|edu)\b',text,re.I)})
            adopted['plans']=[p for p in parser._plans(text) if p not in excluded]
            adopted['excluded_plans']=excluded
        adopted['revision']=hashlib.sha256(json.dumps(adopted,sort_keys=True).encode()).hexdigest()[:24]
        result.append(adopted)
    return merge_prediction(result,cache.get('watch'),now)


def merge_prediction(rows,watch,now):
    if not isinstance(watch,dict):return rows
    try:
        if stamp(watch['expires_at'])<=now:return rows
        source=watch.get('source') or {}
        match=re.fullmatch(r'https://x\.com/thsottiaux/status/(\d{5,24})',str(source.get('url','')))
        if source.get('type')!='x_post' or source.get('author')!='thsottiaux' or not match:return rows
        originals=[r for r in rows if r['post_id']==match[1] and r.get('status')=='pending']
        unique={r['event_id']:r for r in originals}
        if len(unique)!=1:return rows  # observed_at is NEVER original publication
        old=next(iter(unique.values()))
        if old.get('adopted_source')=='ai_resets_shared_api':return rows
        origin=old.get('original_published_at',old['published_at'])
        expiry=min(old['expires_at'],origin+48*3600,stamp(watch['expires_at']))
        if expiry<=now:return rows
        raw=watch['forecast_window'].strip();target=None
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})',raw):target=stamp(raw)
        if target is not None and not origin<=target<=origin+14*86400:return rows
        row=dict(old,confidence='tentative',delivery_state='possible',event_schema=4,
            retention_version=1,expiry_origin_at=origin,completion_state='not_confirmed',
            target_at=target,time_type='exact' if target is not None else 'unknown',time_relation='at',
            expires_at=expiry,display_until=expiry,adopted_source='ai_resets_shared_api_prediction',
            time_basis='site_prediction_explicit_offset' if target else 'site_prediction_time_unconfirmed')
        if target is not None:
            row['expires_at']=min(row['expires_at'],target+6*3600);row['display_until']=row['expires_at']
        row['revision']=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:24]
        return [row if r in originals else r for r in rows]
    except (ValueError,KeyError,TypeError):return rows


def public_posts(cache):
    """Original texts supplied by the shared API, never separate corroboration."""
    return [dict(id=r['id'],text=r['text'],published_at=r['published_at'],parent_id=None,
        text_complete=True,author='thsottiaux',author_id='1953337039510003712',url=r['source_url'],
        source_type='x',via='ai_resets_shared_api') for r in cache.get('items',[])]
