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
    return dict(identity=identity,stamp=stamp,count=count,valid=valid)


def _observe(events,local,now,max_age=1800):
    grants=[r for r in events if r.get('kind')=='reset_grant' and r.get('status')=='pending' and r.get('expires_at',0)>now]
    with state_store.file_lock(STATE_FILE,operation='reset-observation'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data=dict(schema=1,identity=None,baseline=None,observations=[],events={})
        elif (error or not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('observations'),list) or not isinstance(data.get('events'),dict) or data.get('baseline') is not None and not isinstance(data['baseline'],dict)):return False
        identity=local.get('identity')
        if not identity or data.get('identity')!=identity:
            data.update(identity=identity,baseline=None,observations=[],events={})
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
        state_store.write_json(STATE_FILE,data)


def observe(events,local,now,max_age=1800):
    try:return _observe(events,local,now,max_age)
    except (state_store.StateStoreError,OSError,ValueError,TypeError,KeyError,AttributeError):return False


def snapshot(now):
    data,error=state_store.read_json(STATE_FILE)
    if error or not isinstance(data,dict):return dict(status='unavailable',observations=[])
    # No identity or private account sample is returned to the public/model API.
    values=data.get('observations',[])
    if not isinstance(values,list):return dict(status='unavailable',observations=[])
    rows=[row for row in values if isinstance(row,dict) and finite(row.get('at')) and 0<=now-row['at']<86400]
    baseline=data.get('baseline') if isinstance(data.get('baseline'),dict) else {}
    return dict(status='observed' if rows else 'not_confirmed',observations=rows[-10:],
                baseline_at=baseline.get('stamp'),note='仅观察次数变化，不归因于特定公开预告')


def confirm_user(event,now,*,identity=None,via='local_console'):
    """User report only. Does not claim a timestamp/count from account history."""
    from .desktop_quota import account_key
    identity=identity or account_key()
    if not identity:raise ValueError('account_not_confirmed')
    if not isinstance(event,dict) or event.get('kind')!='reset_grant' or not isinstance(event.get('event_id'),str):raise ValueError('grant_event_required')
    with state_store.file_lock(STATE_FILE,operation='reset-observation'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data=dict(schema=1,identity=identity,baseline=None,observations=[],events={})
        elif error or not isinstance(data,dict):raise ValueError('confirmation_state_unavailable')
        rows=data.setdefault('confirmations',{})
        key=identity+'|'+event['event_id']
        if key not in rows:
            rows[key]=dict(identity=identity,event_id=event['event_id'],post_id=event['post_id'],revision=event.get('revision'),
                public_published_at=event['published_at'],source='user',recorded_at=now,via=via,
                actual_arrival_at=None,actual_count=None,claim='received',phase=event.get('event_phase'))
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
    return any(row['event_id']==event.get('event_id') and event.get('published_at',0)<=row['recorded_at']
               for row in confirmations(identity))
