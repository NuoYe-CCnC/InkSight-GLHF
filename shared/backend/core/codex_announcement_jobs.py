"""Persisted per-event analysis jobs. Actual sends never reset with queue hashes.

One independent chain per call avoids cross-event transactional failure. Local
rules are versioned and free; legacy paid usage and dispositions are retained.
"""
import hashlib
import json
import re
import time
import uuid
import urllib.error
from . import state_store, automation_schedule
from .codex_public_events import trusted
from . import codex_explicit_grants as explicit

VERSION='independent-events-v2'
MAX_SENDS=3


def _root(chain):
    return next((p for p in chain if re.search(r'bank|reset|quota|credit',p['text'],re.I)),chain[0])


def _public(p):
    return {k:p.get(k) for k in ('id','text','published_at','url','author','author_id','parent_id')}|{'text_complete':p.get('text_complete',True)}


def _chain(post,by):
    rows=[];seen=set();p=post
    while p and p['id'] not in seen and len(rows)<5:
        if p['author']!=post['author'] or p['author_id']!=post['author_id']:break
        rows.insert(0,_public(p));seen.add(p['id']);parent=by.get(p.get('parent_id'))
        if parent and not 0<=post['published_at']-parent['published_at']<=14*86400:break
        p=parent
    return rows


def _budget(s,key,root):
    return s.setdefault('budgets',{}).setdefault(key,dict(event_id=key,post_id=root['id'],published_at=root['published_at'],
        send_ids=[],paid_send_count=0,http_failures=0,validation_failures=0,revisions={},max_sends=MAX_SENDS))


def migrate(s,posts,now):
    if s.get('analysis_jobs_version')==2:return
    s.setdefault('budgets',{})
    usage=s.get('usage',[]);allocations=[]
    # Preserve every previous usage entry. Old raw responses were not saved.
    # A legacy disposition supplies only the known attempt bound, not its rule.
    evidence=[];resolved={}
    for d in s.get('dispositions',{}).values():
        p=posts.get(d.get('post_id'))
        if p and d.get('status')=='processed':
            root=_root(_chain(p,posts));calls=[u for u in usage if abs(u.get('at',0)-d.get('at',-1))<0.001]
            evidence.append((root,calls,'legacy_success_timestamp'))
            resolved[p['id']]=max(resolved.get(p['id'],0),d.get('at',0))
        if p and d.get('invalid_attempts',0):
            chain=_chain(p,posts);root=_root(chain);count=d['invalid_attempts']
            calls=[u for u in usage if p['published_at']<=u.get('call_started_at',0)<=d.get('at',0)][-count:]
            evidence.append((root,calls,'legacy_disposition_attempts'))
    for q in s.get('queue',[]):
        p=posts.get(q.get('post_id'))
        if not p or not q.get('invalid_attempts'):continue
        # Legacy unions include every queued context within the input envelope.
        # Charge each involved substantive root conservatively, deduped by call_id.
        calls=[u for u in usage if u.get('call_started_at',0)>=q.get('queued_at',now)][:q['invalid_attempts']]
        for candidate in q.get('posts',[]):
            root=_root(_chain(candidate,posts));evidence.append((root,calls,'legacy_queued_union_bound'))
    for root,calls,basis in evidence:
        key=root['author_id']+':'+root['id'];b=_budget(s,key,root)
        for u in calls:
            if u.get('call_id') and u['call_id'] not in b['send_ids']:b['send_ids'].append(u['call_id'])
        b['paid_send_count']=len(b['send_ids']);b['legacy_allocation_basis']=basis
        allocations.append(dict(event_id=key,known_send_ids=list(b['send_ids']),basis=basis))
    s['job_migration']=dict(version=VERSION,at=now,legacy_last_result=s.get('last_result'),legacy_failures=s.get('failures',0),
        legacy_next_allowed_at=s.get('next_allowed_at',0),raw_responses_preserved=False,allocations=allocations[-60:])
    s['legacy_resolved_posts']=resolved
    s['legacy_queue']=(s.get('legacy_queue',[])+[dict(q,migrated_at=now) for q in s['queue']])[-64:]
    # Only true authorization/rate-limit conditions are account-shared. A
    # legacy generic rule failure must not delay an unrelated new event.
    if s.get('auth_blocked') or str(s.get('last_result','')).endswith('_429'):
        s['shared_backoff_until']=s.get('next_allowed_at',0)
    s['queue']=[];s['analysis_jobs_version']=2


def enqueue(s,posts,cfg,now):
    migrate(s,posts,now)
    values=sorted((p for p in posts.values() if trusted(p,cfg) and 0<=now-p['published_at']<=14*86400),key=lambda p:(p['published_at'],int(p['id'])))
    by={p['id']:p for p in values}
    for post in values:
        chain=_chain(post,by)
        if not any(re.search(r'bank|reset|credit|quota|rate.limit|limit|window',p['text'],re.I) for p in chain):continue
        if s.get('legacy_resolved_posts',{}).get(post['id'],0)>=post.get('edited_observed_at',0) and post['id'] in s.get('legacy_resolved_posts',{}):continue
        if re.match(r'^Sign up\b',post['text'],re.I):
            continue  # A promotion never acquires a paid job, even under a grant.
        root=_root(chain);event_key=root['author_id']+':'+root['id'];b=_budget(s,event_key,root)
        raw=json.dumps(chain,ensure_ascii=False,sort_keys=True)
        digest=hashlib.sha256((VERSION+post['id']+raw).encode()).hexdigest()
        if digest in s['processed'] or any(q['hash']==digest for q in s['queue']):continue
        s['queue'].append(dict(hash=digest,context_version=digest,posts=chain,queued_at=now,post_id=post['id'],
            event_key=event_key,root_post_id=root['id'],next_allowed_at=0,invalid_attempts=0))
        b['revisions'].setdefault(digest,dict(queued_at=now,send_ids=[],local_rule_version=explicit.VERSION))
        b['revisions']=dict(list(b['revisions'].items())[-32:])
    # Capacity does not discard a live event budget. Old source events are
    # ineligible after the public horizon and their send audit stays in usage.
    if len(s['budgets'])>400:
        old=[k for k,b in s['budgets'].items() if now-b.get('published_at',now)>30*86400]
        for key in old:s['budgets'].pop(key)
    if len(s['queue'])>32:
        for q in s['queue'][:-32]:
            s.setdefault('dispositions',{})[q['hash']]=dict(status='superseded',reason='bounded_queue_capacity',at=now,post_id=q['post_id'])
            s['processed'][q['hash']]=now
        s['queue']=s['queue'][-32:]
    s['processed']=dict(list(s['processed'].items())[-400:])


def _save(s,api):
    pending=[q.get('next_allowed_at',0) for q in s['queue'] if s.get('budgets',{}).get(q.get('event_key'),{}).get('paid_send_count',0)<MAX_SENDS]
    s['next_allowed_at']=max(s.get('shared_backoff_until',0),min(pending,default=0))
    state_store.write_json(api.STATE_FILE,s)


def _accept(s,rows,now):
    combined={r['event_id']:r for r in s.get('revisions',[]) if r.get('expires_at',0)>now or now-r['published_at']<14*86400}
    for row in rows:
        old=combined.get(row['event_id'])
        if not old or row['published_at']>=old['published_at']:combined[row['event_id']]=row
    s['revisions']=list(combined.values())[-100:]
    s['publication']=dict(state='pending',revision_hash=hashlib.sha256(json.dumps(list(combined.values()),sort_keys=True).encode()).hexdigest())


def _excerpt(value):
    text=str(value or '')[:1600]
    text=re.sub(r'(?i)(bearer\s+|(?:api[_-]?key|access_token|authorization)[\s\":=]+)[^\s\",}]+',r'\1[redacted]',text)
    text=re.sub(r'\bsk-[A-Za-z0-9_-]{8,}\b','[redacted]',text)
    return text[:800]


def _detail(error,stage):
    rule=str(error) if isinstance(error,(ValueError,TypeError,KeyError)) else type(error).__name__
    if isinstance(error,json.JSONDecodeError):rule='invalid_json'
    if getattr(error,'code',None):rule='model_http_'+str(error.code)
    elif isinstance(error,(urllib.error.URLError,TimeoutError,OSError)):
        from .codex_announcement_network import failure_reason
        rule='model_network_'+failure_reason(error)
    field=next((f for word,f in [('scope','plans'),('count','count'),('time','time'),('evidence','evidence'),('root','root_post_id'),('stage','stages'),('usage','usage'),('truncated','finish_reason'),('blank','content'),('json','content')] if word in rule),'response' if stage!='event_validation' else 'event')
    return dict(rule=_excerpt(rule),stage=stage,field=field)


def process(s,cfg,now,live_clock,caller,api):
    # Local, bounded, versioned re-evaluation is not subject to a paid retry
    # backoff and never creates a new paid allowance for an exhausted event.
    if s.get('analysis_jobs_version')!=2:
        legacy_posts={p['id']:p for q in s['queue'] for p in q.get('posts',[])}
        enqueue(s,legacy_posts,cfg,now)
    covered=set(cfg.get('_verified_source_post_ids',[]))
    retired=[]
    for job in list(s['queue']):
        if job.get('post_id') in covered:
            api._disposition(s,job,'processed','verified_source_complete',now)
            s['queue'].remove(job);retired.append(job['post_id'])
    if retired:
        s['last_source_coverage_at']=now
        s['source_coverage']=(s.get('source_coverage',[])+[dict(at=now,post_ids=retired,paid_sends=0)])[-40:]
    local=[]
    for q in list(s['queue']):
        if not all(trusted(p,cfg) for p in q.get('posts',[])):continue
        post=next((p for p in q['posts'] if p['id']==q['post_id']),None)
        from .codex_event_lifecycle import literal_rounds
        rows=literal_rounds(post,now) if post else []
        row=explicit.classify(post,q['posts'],cfg,now) if post and not rows else None
        if row:rows=[row]
        if rows:
            _accept(s,rows,now);api._disposition(s,q,'processed','bounded_literal_rounds' if not row else 'bounded_explicit_grant',now)
            s['queue'].remove(q);local.extend(r['event_id'] for r in rows)
    if local:
        s.update(last_local_reevaluation_at=now,last_success_at=now,last_result='local_rules_success')
        s['local_reevaluations']=(s.get('local_reevaluations',[])+[dict(at=now,version=explicit.VERSION,event_ids=local,paid_sends=0)])[-40:]
    if not cfg.get('analysis_enabled',False) or not s['queue'] or now<s.get('shared_backoff_until',0):
        _save(s,api);return dict(analyzed=bool(local),ok=True,local_events=len(local)) if local else dict(analyzed=False)
    key=api._key()
    if not key:_save(s,api);return dict(analyzed=bool(local),ok=True,reason='missing_news_key')
    fingerprint=hashlib.sha256(key.encode()).hexdigest()
    if s.get('auth_blocked') and s.get('key_fingerprint')==fingerprint:
        _save(s,api);return dict(analyzed=False,reason='model_authorization_required')
    if s.get('key_fingerprint')!=fingerprint:s['auth_blocked']=False
    s['key_fingerprint']=fingerprint
    q=None
    for candidate in list(s['queue']):
        b=s['budgets'].get(candidate.get('event_key'),{})
        if b.get('paid_send_count',0)>=MAX_SENDS:
            api._disposition(s,candidate,'needs_review','event_paid_send_budget_exhausted',now);s['queue'].remove(candidate);continue
        if now>=candidate.get('next_allowed_at',0):q=candidate;break
    if q is None:_save(s,api);return dict(analyzed=bool(local),ok=True,local_events=len(local)) if local else dict(analyzed=False)
    public=q['posts'];user=json.dumps({'focus_post_id':q['post_id'],'public_posts':public},ensure_ascii=False,separators=(',',':'))
    if len(api.SYSTEM.encode())+len(user.encode())>api.MAX_INPUT_BYTES:
        api._disposition(s,q,'needs_review','context_exceeds_input_budget',now);s['queue'].remove(q);_save(s,api);return dict(analyzed=False,reason='context_exceeds_input_budget')
    messages=[dict(role='system',content=api.SYSTEM),dict(role='user',content=user)]
    call_id=uuid.uuid4().hex;b=s['budgets'][q['event_key']];b['send_ids'].append(call_id);b['paid_send_count']=len(b['send_ids']);b['revisions'][q['hash']]['send_ids'].append(call_id)
    q['next_allowed_at']=now+900;s['last_attempt_at']=now
    attempt=dict(call_id=call_id,event_id=q['event_key'],post_id=q['post_id'],context_version=q['hash'],started_at=now,
        paid_send_index=b['paid_send_count'],state='send_started',input_sha256=hashlib.sha256(json.dumps(messages,sort_keys=True).encode()).hexdigest(),input_message_bytes=len(json.dumps(messages,ensure_ascii=False).encode()))
    s['attempts']=(s.get('attempts',[])+[attempt])[-120:]
    from .deepseek_activity import reserve_automatic_call,settle_automatic_call,cancel_automatic_call
    reserve_automatic_call('announcements|'+q['event_key'],call_id,0.03,now=int(now));_save(s,api)
    from .deepseek_token_tracker import start_call
    start_call(source='announcements',call_id=call_id,at=now)
    stage='transport';started=time.monotonic();content=None
    try:
        response=(caller or api._call)(messages,key);finished=time.time() if live_clock else now
        stage='response_usage'
        if not isinstance(response,dict):raise ValueError('invalid_model_response')
        usage=response.get('usage') or {}
        if not isinstance(usage,dict) or any(type(usage.get(k)) is not int or usage[k]<0 for k in ('prompt_tokens','completion_tokens')):raise ValueError('missing_actual_usage')
        bill=api._cost(usage,now)
        from .deepseek_token_tracker import record_usage
        record_usage(usage,source='announcements',at=finished,call_id=call_id);settle_automatic_call(call_id,bill['cost_cny'],now=int(finished))
        s['usage']=(s.get('usage',[])+[dict(at=finished,call_started_at=now,call_id=call_id,event_id=q['event_key'],focus_post_id=q['post_id'],context_version=q['hash'],model_requested='deepseek-flash',model_returned=str(response.get('model') or '')[:80],thinking_requested='disabled',input_message_bytes=attempt['input_message_bytes'],usage=usage,**bill)])[-120:]
        stage='response_choices';choices=response.get('choices')
        if not isinstance(choices,list) or not choices or not isinstance(choices[0],dict):raise ValueError('invalid_model_choices')
        choice=choices[0];attempt['finish_reason']=str(choice.get('finish_reason') or '')[:40]
        if usage['prompt_tokens']>6000 or usage['completion_tokens']>api.MAX_OUTPUT_TOKENS:raise ValueError('provider_usage_exceeded_limit')
        stage='response_finish'
        message=choice.get('message');content=message.get('content') if isinstance(message,dict) else None
        if isinstance(content,str):attempt['response_excerpt']=_excerpt(content)
        if choice.get('finish_reason')!='stop':raise ValueError('model_truncated_or_incomplete')
        if not isinstance(content,str) or not content.strip():raise ValueError('model_blank')
        attempt['response_excerpt']=_excerpt(content);attempt['response_sha256']=hashlib.sha256(content.encode()).hexdigest()
        stage='response_json';body=json.loads(content);stage='event_validation'
        if not isinstance(body,dict) or set(body)!={'events'} or not isinstance(body['events'],list) or len(body['events'])>4:raise ValueError('invalid_analysis_schema')
        revisions=[];invalid=[]
        for event in body['events']:
            try:revisions+=api.validate_output({'events':[event]},public,now)
            except (ValueError,TypeError,KeyError) as error:invalid.append(dict(post_id=(event or {}).get('post_id') if isinstance(event,dict) else None,**_detail(error,stage)))
        if revisions:
            _accept(s,revisions,finished);s['last_success_at']=finished;attempt['accepted_events']=len(revisions)
        if invalid:
            attempt['item_failures']=invalid[:4]
            raise ValueError(invalid[0]['rule'])
        api._disposition(s,q,'processed','validated_model_result',finished);s['queue'].remove(q)
        attempt.update(state='accepted',accepted_events=len(revisions),elapsed_ms=round((time.monotonic()-started)*1000,1))
        s.update(last_success_at=finished,last_result='success',failures=0);_save(s,api)
        return dict(analyzed=True,ok=True,usage=usage,bill=bill,events=len(revisions),local_events=len(local))
    except (urllib.error.URLError,TimeoutError,OSError,ValueError,TypeError,KeyError) as error:
        finished=time.time() if live_clock else now;status=getattr(error,'code',None);detail=_detail(error,stage)
        attempt.update(state='failed',finished_at=finished,elapsed_ms=round((time.monotonic()-started)*1000,1),http_status=status,**detail)
        if content:attempt['response_excerpt']=_excerpt(content)
        if status in {400,401,403,404,413,422,429}:
            try:cancel_automatic_call(call_id,now=int(finished))
            except (state_store.StateStoreError,OSError,ValueError,TypeError):s['accounting_warning']='no_charge_reservation_release_pending'
        kind='http_failures' if stage=='transport' else 'validation_failures';b[kind]=b.get(kind,0)+1
        q['invalid_attempts']=q.get('invalid_attempts',0)+(kind=='validation_failures')
        failures=b.get('http_failures',0)+b.get('validation_failures',0);wait=automation_schedule.retry_wait(failures)
        q['next_allowed_at']=finished+wait
        if status in {401,403}:s['auth_blocked']=True;s['shared_backoff_until']=finished+wait
        if status==429:
            from .codex_announcement_network import retry_seconds
            s['shared_backoff_until']=finished+max(wait,retry_seconds(error.headers.get('Retry-After'),now))
        if b['paid_send_count']>=MAX_SENDS:
            api._disposition(s,q,'needs_review','event_paid_send_budget_exhausted',finished);s['queue'].remove(q)
        s.update(failures=s.get('failures',0)+1,last_result='model_http_'+str(status) if status else 'analysis_'+detail['rule'])
        _save(s,api);return dict(analyzed=True,ok=False,reason=s['last_result'],**detail)
