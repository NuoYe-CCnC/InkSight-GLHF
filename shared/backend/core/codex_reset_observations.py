"""Private availableCount observations, separate from public announcement truth.

Only the local cache is read. This file is never a source/model input and must
not be included in public archives. An increase is an observation, not causality.
"""
from . import state_store
from .codex_announcement_parser import finite

STATE_FILE=state_store.state_path('codex_reset_observations.json')


def sample(now,max_age=1800):
    from . import desktop_quota,data_cache
    group=data_cache.get_group('ai.codex') or {};v=group.get('value') or {}
    identity=desktop_quota.account_key();stamp=group.get('last_success');count=v.get('reset_credits_available')
    valid=bool(identity and identity==v.get('account_key') and v.get('source')=='mac'
               and group.get('status') in {'fresh','stale'} and finite(stamp) and 0<=now-stamp<max_age
               and type(count) is int and 0<=count<=10000)
    # Quota recovery is a separate local observation, never public delivery.
    used=v.get('used_percent');reset=v.get('resets_at')
    quota_valid=bool(v.get('duration_minutes')==10080 and group.get('status') in {'fresh','stale'} and identity and identity==v.get('account_key') and v.get('source')=='mac'
        and finite(stamp) and 0<=now-stamp<max_age and finite(used) and 0<=used<=100)
    return dict(identity=identity,stamp=stamp,count=count,valid=valid,quota_valid=quota_valid,
                remaining=100-used if quota_valid else None,window=reset,plan=v.get('plan'))


def _observe(events,local,now,max_age=1800):
    grants=[r for r in events if r.get('status')=='pending' and r.get('expires_at',0)>now]
    with state_store.file_lock(STATE_FILE,operation='reset-observation'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data=dict(schema=1,identity=None,baseline=None,observations=[],events={})
        elif (error or not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('observations'),list) or not isinstance(data.get('events'),dict) or data.get('baseline') is not None and not isinstance(data['baseline'],dict)):return False
        identity=local.get('identity')
        if not identity or data.get('identity')!=identity:
            data.update(identity=identity,baseline=None,observations=[],events={},quota_baseline=None,quota_observations=[])
        stamp=local.get('stamp');count=local.get('count');old=data.get('baseline')
        valid=bool(local.get('valid') and finite(stamp) and 0<=now-stamp<max_age and type(count) is int and 0<=count<=10000)
        if not grants or not valid:
            # Closing an interval or losing freshness must not connect two
            # unrelated samples into an apparent grant on later recovery.
            data['baseline']=None
        elif old and stamp<=old['stamp']:
            pass  # Exact repeats/out-of-order never lower the high-water mark.
        else:
            if old and now-old['stamp']<max_age and count>old['count']:
                data['observations']=(data['observations']+[dict(at=stamp,before=old['count'],after=count,
                    text=f"可用重置次数 {old['count']}→{count}",causality='not_attributed',
                    public_events=sorted({r['event_id'] for r in grants}))])[-50:]
            data['baseline']=dict(count=count,stamp=stamp)
            for event in grants:
                data['events'].setdefault(event['event_id'],dict(baseline_count=count,baseline_at=stamp,first_observed_at=now))
            data['events']=dict(list(data['events'].items())[-100:])
        qold=data.get('quota_baseline');remaining=local.get('remaining')
        active=any(r.get('status')=='pending' and r.get('expires_at',0)>now for r in events)
        qvalid=active and local.get('quota_valid') and finite(stamp) and 0<=now-stamp<max_age and finite(remaining) and 0<=remaining<=100
        if not qvalid:data['quota_baseline']=None
        elif qold and stamp<=qold['stamp']:pass
        else:
            if qold and now-qold['stamp']<max_age and remaining>qold['remaining']:
                same_window=finite(local.get('window')) and finite(qold.get('window')) and abs(local['window']-qold['window'])<=60
                data['quota_observations']=(data.get('quota_observations',[])+[dict(at=stamp,before=qold['remaining'],after=remaining,
                    text=f"额度回升 {qold['remaining']:g}%→{remaining:g}%",causality='not_attributed',
                    context='same_window' if same_window and local.get('plan')==qold.get('plan') else 'window_or_plan_changed',
                    note='可能包含自然重置、手动重置、续费等原因；不关闭公开预告')])[-50:]
            data['quota_baseline']=dict(remaining=remaining,stamp=stamp,window=local.get('window'),plan=local.get('plan'))
        state_store.write_json(STATE_FILE,data)


def observe(events,local,now,max_age=1800):
    try:return _observe(events,local,now,max_age)
    except (state_store.StateStoreError,OSError,ValueError,TypeError,KeyError,AttributeError):return False


def snapshot(now,*,identity=None):
    data,error=state_store.read_json(STATE_FILE)
    if error or not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('observations'),list):return dict(status='unavailable',observations=[])
    from .desktop_quota import account_key
    identity=identity or account_key()
    if not identity or identity!=data.get('identity'):return dict(status='not_confirmed',observations=[],quota_observations=[])
    # No identity or private account sample is returned to the public/model API.
    values=data.get('observations',[])
    if not isinstance(values,list):return dict(status='unavailable',observations=[])
    rows=[row for row in values if isinstance(row,dict) and finite(row.get('at')) and 0<=now-row['at']<86400]
    baseline=data.get('baseline') if isinstance(data.get('baseline'),dict) else {}
    return dict(status='observed' if rows else 'not_confirmed',observations=rows[-10:],
                quota_observations=[r for r in data.get('quota_observations',[]) if isinstance(r,dict) and finite(r.get('at')) and 0<=now-r['at']<86400][-10:],
                baseline_at=baseline.get('stamp'),note='仅观察次数变化，不归因于特定公开预告')


def confirm_user(event,now,*,identity=None,via='local_console'):
    """User report only. Does not claim a timestamp/count from account history."""
    from .desktop_quota import account_key
    identity=identity or account_key()
    if not identity:raise ValueError('account_not_confirmed')
    if not isinstance(event,dict) or event.get('kind') not in {'reset_grant','quota_reset','reset_unspecified'} or not isinstance(event.get('event_id'),str):raise ValueError('reset_event_required')
    with state_store.file_lock(STATE_FILE,operation='reset-observation'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data=dict(schema=1,identity=identity,baseline=None,observations=[],events={})
        elif error or not isinstance(data,dict):raise ValueError('confirmation_state_unavailable')
        rows=data.setdefault('confirmations',{})
        key=identity+'|'+event['event_id']+'|'+str(event['published_at'])+'|'+str(event.get('revision') or '')
        if key not in rows:
            rows[key]=dict(identity=identity,event_id=event['event_id'],post_id=event['post_id'],revision=event.get('revision'),
                public_published_at=event['published_at'],source='user',recorded_at=now,via=via,
                actual_arrival_at=None,actual_count=None,claim='received',kind=event['kind'],phase=event.get('event_phase'))
        data['confirmations']=dict(list(rows.items())[-100:]);state_store.write_json(STATE_FILE,data)
    return {k:v for k,v in rows[key].items() if k!='identity'}


def confirmations(identity=None):
    from .desktop_quota import account_key
    identity=identity or account_key()
    if not identity:return []
    data,error=state_store.read_json(STATE_FILE)
    rows=(data or {}).get('confirmations',{}) if not error else {}
    if not isinstance(rows,dict):return []
    return [{k:v for k,v in row.items() if k!='identity'} for row in rows.values() if isinstance(row,dict) and row.get('identity')==identity]


def user_confirmed(event,identity=None):
    # A later public batch or genuinely new announcement cannot be closed by an
    # earlier receipt. No public status or official account sample is rewritten.
    return any(row['event_id']==event.get('event_id') and (not row.get('revision') or row['revision']==event.get('revision')) and event.get('published_at',0)==row.get('public_published_at') and event.get('published_at',0)<=row['recorded_at']
               for row in confirmations(identity))
