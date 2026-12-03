"""Public-only event revisions. Never receives an account identifier or balance.

Rules supplement the legacy parser. Different authors, disconnected ambiguous
plans and third-party dates cannot supply missing facts for one another.
"""
import copy
import hashlib
import json
import re
from .codex_announcement_time import parse_time

DEFAULT_AUTHORS = [
    dict(handle='thsottiaux', user_id='1953337039510003712', trust='trusted', enabled=True,
         identity_evidence=['https://x.com/thsottiaux'], reset_samples=[]),
    dict(handle='ajambrosino', user_id='58865213', trust='candidate', enabled=True,
         identity_evidence=['https://ambrosino.io/'], reset_samples=[]),
]


def authors(cfg):
    rows=cfg.get('authors')
    if rows is None:
        return [dict(handle=cfg['target_handle'].lower(),user_id=cfg['target_user_id'],trust='trusted',enabled=True)]
    return [dict(row,handle=row['handle'].lower()) for row in rows if row.get('enabled',True)]


def trusted(post,cfg):
    return any(row['trust']=='trusted' and identity_ready(row) and row['handle']==post.get('author')
               and row['user_id']==post.get('author_id') for row in authors(cfg))


def identity_ready(author):
    if author['handle']!='ajambrosino':return True
    from . import state_store
    proof,error=state_store.read_json(state_store.state_path('codex_source_identities.json'))
    row=proof.get(author['user_id'],{}) if not error and isinstance(proof,dict) else {}
    if not isinstance(row,dict):return False
    return bool(author['user_id']=='58865213' and row.get('identity_verified')
                and set(row.get('verified_samples',[]))&set(author.get('reset_samples',[])))


def verify_samples(author,posts,now):
    """No automatic trust promotion. Configured samples need primary capture.

    Andrew's own site links the handle and states his OpenAI role (checked
    2026-11-17); the stable ID was independently read from the public profile.
    An unrelated post or self-declared flag cannot replace a reset sample.
    """
    if author['handle']!='ajambrosino' or author['user_id']!='58865213':return
    from . import codex_announcement_parser as parser,state_store
    if 'https://ambrosino.io/' not in author.get('identity_evidence',[]):return
    own=[p for p in posts if p.get('author')==author['handle'] and p.get('author_id')==author['user_id']]
    revisions,_=parser.parse_posts(own,now=now)
    ids={r['post_id'] for r in revisions if r.get('status') in {'pending','expired','fulfilled'}}
    samples=[p['url'] for p in own if p['id'] in ids and p['url'] in author.get('reset_samples',[])
             and parser.canonical_source_url(p['url'],author['handle'],p['id'])]
    if not samples:return
    path=state_store.state_path('codex_source_identities.json')
    with state_store.file_lock(path,operation='author-identity'):
        value,error=state_store.read_json(path)
        if error=='missing':value={}
        elif error or not isinstance(value,dict):return
        value[author['user_id']]=dict(identity_verified=True,identity_evidence=author['identity_evidence'],
            verified_samples=samples[:12],verified_at=now,proof='first-party-site-and-primary-stable-id-reset-sample')
        state_store.write_json(path,value)


def author_config(cfg,row):
    return dict(cfg,target_handle=row['handle'],target_user_id=row['user_id'])


def _subject(text):
    if re.search(r'\bbanked\s+resets?\b|\b(?:reset|manual reset) (?:credits?|cards?)\b|手动重置|重置卡',text,re.I):return 'reset_grant'
    if re.search(r'\b(?:reset|refill|replenish)\w*.{0,50}(?:usage|limits?|quota)|(?:usage|quota|limits?).{0,50}\breset',text,re.I):return 'quota_reset'
    return None


def _window(text,published_at,parents,horizon):
    clock=r'(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)|\d{1,2}:\d{2})'
    day=r'(?:today|tomorrow|\d{4}-\d{2}-\d{2})'
    match=re.search(r'\bfrom\s+('+day+r')\s+('+clock+r')\s+(?:to|until)\s+(?:('+day+r')\s+)?('+clock+r')\s+(PST|PDT|PT|UTC|GMT|北京时间)\b',text,re.I)
    if not match:return None
    first=parse_time(f'{match[1]} {match[2]} {match[5]}',published_at,parents=parents,horizon=horizon)
    last=parse_time(f'{match[3] or match[1]} {match[4]} {match[5]}',published_at,parents=parents,horizon=horizon)
    lo,hi=first.get('target_at'),last.get('target_at')
    if lo is None or hi is None or not published_at<=lo<hi<=published_at+horizon:return None
    return dict(first,time_type='window',target_at=None,range_start_at=lo,range_end_at=hi,
                expires_at=hi,time_basis='explicit_window',time_relation='at',display_date=None)


def enrich(posts,legacy,now,horizon):
    """Interpret own words only; hedges need type + intent + future cue.

    A standalone rollout may update a unique prior banked plan from this author
    within seven days. Multiple plausible roots stay separate rather than guess.
    """
    from . import codex_announcement_parser as p
    by={row['id']:row for row in posts};out=[];roots=[];rolling={};enhanced_roots=set();rolling_roots=[];deadlines={}
    for row in legacy:
        root=by.get(row.get('root_id'))
        if root and row.get('status') in {'pending','expired'} and not any(r['post']['id']==root['id'] and r['kind']==row['kind'] for r in roots):
            roots.append({'post':root,'kind':row['kind']})
    for post in sorted(posts,key=lambda r:(r['published_at'],int(r['id']))):
        chain=[];cursor=post;seen=set()
        while cursor and cursor['id'] not in seen and len(chain)<5:
            if cursor['author_id']!=post['author_id'] or cursor['author']!=post['author']:break
            if not 0<=post['published_at']-cursor['published_at']<=horizon:break
            seen.add(cursor['id']);chain.insert(0,cursor);cursor=by.get(cursor.get('parent_id'))
        text=p._semantic(post['text']);context='\n'.join(row['text'] for row in chain)
        kind=_subject(text) or next((_subject(row['text']) for row in reversed(chain[:-1]) if _subject(row['text'])),None)
        if not kind:continue
        if re.search(r'\b(?:please|can you|could you|when will|I demand|jok(?:e|ing)|haha|rumou?r|he said|she said|Tibo says|average|median|if)\b|求发|玩笑|转述|平均',text,re.I):continue
        phase='rolling' if re.search(r'\b(?:has been activated|is activated|rolling out|rollout (?:has )?started|started (?:issuing|distributing)|is being distributed)\b|正在发放|开始分批',text,re.I) else 'expected'
        weak=bool(re.search(r'\b(?:perhaps|maybe|might|may|possibly)\b|可能',text,re.I))
        future=bool(re.search(r'\b(?:today|tomorrow|tonight|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|within|in \d+|before|by|next|delayed|postponed)\b|明天|今天|今晚|延期',text,re.I))
        intent=bool(re.search(r'\b(?:will|going to|plan|planning|scheduled|expect|good time for|land|arriv|issue|grant|give|receive|get|reset|distribut)\w*|预计|计划|发放|重置',text,re.I))
        terminal='retracted' if re.search(r"\b(?:cancelled|canceled|withdrawn|won['’]t|no longer|not happening)\b|取消|撤回",text,re.I) else None
        if not terminal and len(chain)>1 and p._completed(text) and not p._FUTURE.search(text.lower()):terminal='fulfilled'
        if not terminal and phase!='rolling' and not (future and intent):continue
        if weak:
            if not future or not intent:continue
            phase='possible'
        root=next((row for row in chain if _subject(row['text'])),post)
        window=_window(text,post['published_at'],chain[:-1],horizon)
        if phase=='expected' and root['id'] not in enhanced_roots and post.get('source_type')!='official_changelog' and not window:continue
        if terminal and len(chain)==1:continue
        related=[row['id'] for row in chain]
        # No cross-event adjacency borrowing for timing/scope. Only a unique,
        # explicitly definite same-kind rollout can update a prior own plan.
        if len(chain)==1 and phase=='rolling' and re.search(r'\bthe banked reset\b',text,re.I):
            eligible=[r for r in roots if r['kind']==kind and r['post']['author_id']==post['author_id']
                      and r['post']['author']==post['author'] and 0<post['published_at']-r['post']['published_at']<=horizon]
            if len(eligible)==1:root=eligible[0]['post'];related=[root['id'],post['id']]
        if len(chain)==1 and phase=='rolling' and root['id']==post['id'] and re.search(r'\b(?:still|continu\w*|the banked reset|this banked reset)\b',text,re.I) and not re.search(r'\b(?:new|another|second)\b',text,re.I):
            candidates=[r for r in rolling_roots if r['kind']==kind and r['post']['author_id']==post['author_id'] and r['post']['author']==post['author']
                        and 0<post['published_at']-r['post']['published_at']<=horizon]
            unique={r['post']['id']:r for r in candidates}
            if len(unique)==1:root=next(iter(unique.values()))['post'];related=[root['id'],post['id']]
            elif len(unique)>1:continue
        product=bool(re.search(r'\bcodex(?:y)?\b',context,re.I) or root['id']!=post['id'] and re.search(r'\bcodex(?:y)?\b',root['text'],re.I))
        if not product:continue
        if post.get('source_type')=='official_changelog' and not re.search(r'\b(?:we|openai|codex)\s+(?:will|are going to|is going to)\s+(?:issue|grant|distribute|reset|refill|replenish)\b|\b(?:banked reset|usage quotas?|rate limits?).{0,30}(?:has been activated|will be (?:reset|granted|distributed))',text,re.I):continue
        origin=post['published_at']
        timing=parse_time(text,post['published_at'],parents=chain[:-1],original_at=origin,horizon=horizon)
        if window:timing=window
        if post.get('publication_precision')=='date' and timing['time_basis'] in {'publication_relative_duration','explicit_zone_and_publication_date','explicit_source_date_range'}:
            timing=parse_time('',post['published_at'],original_at=origin,horizon=horizon)
            timing['time_basis']='publication_time_not_verified'
        event_id=f"{post['author_id']}:{root['id']}"
        if phase=='rolling':
            # Further partial replies never extend the first explicit rollout.
            origin=rolling.setdefault(event_id,post['published_at'])
            if timing['time_type']=='exact' and timing.get('time_relation')=='before':deadlines[event_id]=dict(timing)
            if event_id not in deadlines:
                earlier=[r for r in legacy if r.get('root_id')==root['id'] and r.get('kind')==kind and r.get('confidence')=='explicit'
                         and r.get('time_type')=='exact' and r.get('time_relation')=='before' and r['published_at']<=post['published_at']]
                if earlier:deadlines[event_id]={k:v for k,v in max(earlier,key=lambda r:r['published_at']).items() if k in timing}
            if timing['time_type']!='window' and event_id in deadlines:timing=dict(deadlines[event_id])
            if timing['time_type']=='window':expiry=timing['range_end_at']
            elif timing['time_type']=='exact' and timing.get('time_relation')=='before':expiry=timing['target_at']
            else:
                expiry=origin+86400
                timing.update(time_type='unknown',target_at=None,range_start_at=None,range_end_at=None,display_date=None,time_basis='rollout_first_start_24h')
            timing['expires_at']=expiry
        timing['expiry_origin_at']=origin
        plans=next((p._plans(row['text']) for row in reversed(chain) if p._plans(row['text'])),[])
        excluded=sorted({p.normalize_plan(m[1]) for m in re.finditer(r'\b(?:except|excluding|not for)\s+(free|plus|pro|business|team|enterprise|edu)\b',context,re.I)})
        plans=[v for v in plans if v not in excluded]
        status=terminal or ('pending' if timing['expires_at']>now else 'expired')
        row=dict(kind=kind,status=status,delivery_state=phase,confidence='tentative' if phase=='possible' else 'explicit',
                 event_schema=3,event_phase='delayed' if re.search('delay|postpon|instead|reschedul',text,re.I) else phase,
                 source_type=post.get('source_type','x'),post_id=post['id'],root_id=root['id'],event_id=event_id,source_author=post['author'],source_url=post['url'],
                 published_at=post['published_at'],original_published_at=root['published_at'],plans=plans,excluded_plans=excluded,
                 plan_scope='explicit' if plans else 'unspecified',first_seen_at=post.get('first_seen_at'),
                 parser_version='public-events-v3',field_sources={'kind':post['url'],'time':post['url'],'scope':[r['url'] for r in chain]},
                 evidence={'post_ids':related,'text':text[:4000]},**timing)
        row['revision']=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:24]
        # first_seen and local collection observations must not create revisions.
        stable={k:v for k,v in row.items() if k not in {'revision','first_seen_at','status'}}
        row['revision']=hashlib.sha256(json.dumps(stable,sort_keys=True).encode()).hexdigest()[:24]
        out.append(row)
        enhanced_roots.add(root['id'])
        if root['id']==post['id'] and not terminal and phase!='rolling':roots.append({'post':post,'kind':kind})
        if phase=='rolling' and not any(r['post']['id']==root['id'] for r in rolling_roots):rolling_roots.append({'post':root,'kind':kind})
    enhanced_ids={(r['post_id'],r['kind']) for r in out}
    official_ids={r['id'] for r in posts if r.get('source_type')=='official_changelog'}
    return [r for r in legacy if (r['post_id'],r['kind']) not in enhanced_ids and r['post_id'] not in official_ids]+out


def for_capability(snapshot,max_schema):
    """Never relabel a possible/rolling event as certain for old firmware."""
    value=copy.deepcopy(snapshot)
    if value.get('schema_version',0)<=max_schema:return value
    event=value.get('selected_event') or {}
    if value.get('schema_version')==4:
        # Old displays can show the original bounded semantics, then expire.
        event=dict(event)
        if event.get('time_type')=='unknown':event['expires_at']=event.get('expiry_origin_at',event['published_at'])+86400
        elif event.get('time_type')=='exact':event['expires_at']=event['target_at']
        event['valid_until']=min(event['valid_until'],event['expires_at'])
        event['event_schema']=3
        value.update(schema_version=3,selected_event=event)
        value[event['kind']]=copy.deepcopy(event)
        if max_schema>=3:return value
    if max_schema>=2 and event.get('delivery_state')=='expected' and event.get('source_type','x')=='x' and event.get('time_type') in {'exact','date_range','unknown'}:
        value['schema_version']=2
        for key in ['selected_event','quota_reset','reset_grant','reset_unspecified']:
            if isinstance(value.get(key),dict):value[key]['event_schema']=2
        return value
    return dict(schema_version=min(max(1,max_schema),2),enabled=value.get('enabled',False),
                selected_event=None,quota_reset=None,reset_grant=None,reset_unspecified=None,
                canonical_source_url=None,compatibility_reason='unsupported_uncertainty_or_source')
