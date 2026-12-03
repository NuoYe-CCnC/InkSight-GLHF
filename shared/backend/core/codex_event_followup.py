"""One bounded extra automatic source check per Beijing day and event phase.

The persisted plan survives display expiry. Reserving before I/O prevents
manual/restart/concurrent work from duplicating a due phase.
"""
from datetime import datetime
from .automation_schedule import BJ,next_daily
from .codex_announcement_parser import finite


def prepare(state,events,cfg,now):
    plans=state.setdefault('event_check_plans',{})
    latest={}
    for e in sorted(events,key=lambda row:(row['published_at'],int(row['post_id']))):latest[e['event_id']]=e
    for row in plans.values():
        if row['event_id'] not in latest and not row.get('attempted_at'):row['closed_reason']='source_or_author_no_longer_verifiable'
    for e in latest.values():
        if e.get('personal_received'):
            for row in plans.values():
                if row['event_id']==e['event_id'] and not row.get('attempted_at'):row['closed_reason']='user_confirmed'
            continue
        if e.get('status') in {'retracted','fulfilled','unavailable','uncertain'}:
            for row in plans.values():
                if row['event_id']==e['event_id'] and not row.get('attempted_at'):row['closed_reason']=e['status']
            continue
        if e.get('status') not in {'pending','expired'}:continue
        phase=e.get('event_phase') or e.get('delivery_state') or 'expected'
        if phase=='delayed':phase+=':'+e['post_id']
        key=f"{e['event_id']}:{phase}"
        previous=plans.get(key,{})
        first=e.get('first_seen_at')
        # Migrated sources have unknown discovery time: start a new local plan,
        # never pretend an old observation was made at source publication.
        if not finite(first):first=previous.get('discovered_at',now)
        for old_key,row in plans.items():
            if row['event_id']==e['event_id'] and old_key!=key and row.get('phase')!='display_end' and not row.get('attempted_at'):row['closed_reason']='superseded_phase'
        point=e.get('target_at') if e.get('time_type')=='exact' else None
        start=e.get('range_start_at') if e.get('time_type')=='window' else None
        if finite(start):
            at=start+cfg.get('followup_start_delay_minutes',15)*60;reason='window_start_plus_delay'
        elif e.get('delivery_state')=='rolling':
            at=e.get('expiry_origin_at',e['published_at'])+cfg.get('followup_start_delay_minutes',15)*60;reason='rollout_start_plus_delay'
        elif finite(point):
            at=point if e.get('time_relation')=='before' else point+cfg.get('followup_start_delay_minutes',15)*60
            reason='deadline' if e.get('time_relation')=='before' else 'start_plus_delay'
        else:
            at=first+cfg.get('followup_unknown_hours',6)*3600;reason='unknown_or_date_only'
            if next_daily(first)<at:at=next_daily(first);reason='daily_06_carries_unknown'
        # Only a genuinely bounded start interval gets the +15 minute rule.
        # A date-only interval never fabricates an author-local start time.
        if key not in plans and e.get('expires_at',0)<=now:continue
        plans.setdefault(key,dict(event_id=e['event_id'],phase=phase,at=at,reason=reason,
            discovered_at=first,revision=e['revision'],display_expires_at=e['expires_at']))
        row=plans[key]
        if not row.get('attempted_at'):
            row.update(at=at,reason=reason,revision=e['revision'],display_expires_at=e['expires_at'])
            row.pop('closed_reason',None)
    # One initial check and one display-end check per v4 semantic event.
    # IDs and times are anchored to source evidence, never last_seen/restart.
    # Existing per-day extra limit still applies, and reserve covers both.
    for e in latest.values():
        if e.get('event_schema')!=4 or e.get('personal_received') or e.get('status') not in {'pending','expired'}:continue
        key=f"{e['event_id']}:display_end"
        if key not in plans and e['expires_at']>now:
            plans[key]=dict(event_id=e['event_id'],phase='display_end',at=e['expires_at'],reason='display_end_not_official_completion',
                discovered_at=e.get('first_seen_at') or now,revision=e['revision'],display_expires_at=e['expires_at'])
    state['event_check_plans']=dict(list(plans.items())[-200:])
    state['extra_days']={k:v for k,v in state.get('extra_days',{}).items() if k>=datetime.fromtimestamp(now-14*86400,BJ).strftime('%Y-%m-%d')}


def due(state,cfg,now):
    if not cfg.get('followup_enabled',True):return None
    day=datetime.fromtimestamp(now,BJ).strftime('%Y-%m-%d')
    if day in state.get('extra_days',{}):return None
    choices=[(k,row) for k,row in state.get('event_check_plans',{}).items()
             if not row.get('attempted_at') and not row.get('closed_reason')]
    if not choices:return None
    key,row=min(choices,key=lambda pair:pair[1]['at'])
    return dict(key=key,**row)


def reserve(state,now,*,extra=False):
    covered=[]
    for key,row in state.get('event_check_plans',{}).items():
        if not row.get('attempted_at') and not row.get('closed_reason') and row['at']<=now:
            row['attempted_at']=now;covered.append(key)
    if extra or covered:state.setdefault('extra_days',{})[datetime.fromtimestamp(now,BJ).strftime('%Y-%m-%d')]=now
    return covered
