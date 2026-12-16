"""Literal multi-round plans and bounded local retention, never account receipt.

No source I/O or model calls. Semantic IDs do not participate in paid budgets.
Unknown civil dates use a conservative UTC-12..+14 envelope for LOCAL retention
only; this is not a source timezone or an official deadline.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from .codex_announcement_time import parse_time

VERSION = "literal-rounds-v2"
MAX_RETENTION = 48 * 3600
GRACE = 6 * 3600


def retention(text, published_at, timing):
    result = dict(timing)
    future_day = bool(re.search(r"\btomorrow\b|明天", text, re.I))
    approximate = bool(re.search(r"\b(?:around|approximately|about)\s+\d", text, re.I))
    if result['time_type'] == 'unknown' and future_day:
        # Enumerate both possible civil publication dates, without assigning
        # one of these zones to the author. Recollection never changes origin.
        # Keep each civil publication date paired with ITS offset. Combining
        # a +14 date with a -12 midnight would invent an extra day.
        ends=[]
        for minutes in range(-12*60,14*60+1,15):
            zone=timezone(timedelta(minutes=minutes))
            day=datetime.fromtimestamp(published_at,zone).date()+timedelta(days=2)
            ends.append(datetime.combine(day,datetime.min.time(),zone).timestamp())
        envelope=max(ends)
        expiry = min(published_at + MAX_RETENTION, envelope + GRACE)
        result.update(expires_at=int(expiry), retention_basis='unknown_tomorrow_civil_envelope',
                      semantic_date='tomorrow', timezone_basis='not_stated')
    elif approximate and result['time_type'] == 'exact':
        result.update(expires_at=int(min(published_at + MAX_RETENTION, result['target_at'] + GRACE)),
                      retention_basis='approximate_target_plus_6h', time_precision='approximate',
                      timezone_basis='explicit' if result.get('source_time_zone') else 'not_stated')
    else:
        return result
    result.update(retention_version=1, display_until=result['expires_at'], expiry_origin_at=published_at,
                  completion_state='not_confirmed')
    return result


def literal_rounds(post, now, parents=()):
    """Two tightly allowlisted first-party sentences; no adjacency inference.

    A known Codex announcement author can state a global reset without naming
    the product again. Unknown authors, quotations, requests and negations do
    not acquire that exception. Parents here must be actual same-author replies.
    """
    if (post.get('author') != 'thsottiaux' or post.get('author_id') != '1953337039510003712'
            or post.get('text_complete') is False):
        return []
    text = re.sub(r'\s+https://t\.co/[A-Za-z0-9]+$', '', post['text'].strip())
    first = re.fullmatch(r"Global reset tomorrow around (\d{1,2}(?::[0-5]\d)?\s*(?:am|pm)) (PST|PDT|PT|UTC|GMT)\. (?:We['’]re so back)[.!]?", text, re.I)
    mixed = re.fullmatch(r"(Took a while longer to propagate, but all done\.)\s*(Tomorrow, we reset again\. Will just say that it will (?:by by|be by|be) (?:EOD|end of (?:the )?day) and not a specific time to give a little more flexibility\.)", text, re.I)
    if not first and not mixed:
        return []
    clauses = [('previous_completed', mixed[1], 'fulfilled'), ('next_reset', mixed[2], 'pending')] if mixed else [('next_reset', text, 'pending')]
    rows = []
    for semantic, clause, status in clauses:
        # New-round identity starts at this post even if it replies to an old
        # round. A parent may supply a timezone only via explicit same-event
        # linkage, never merely because both mention resets or share an author.
        linked = [r for r in parents if r.get('same_event_verified') is True]
        timing = parse_time(clause, post['published_at'], parents=linked)
        timing = retention(clause, post['published_at'], timing)
        timing.setdefault('expiry_origin_at', post['published_at'])
        timing.setdefault('completion_state','official_fulfilled' if status=='fulfilled' else 'not_confirmed')
        timing.setdefault('timezone_basis', 'verified_same_event_context' if linked and not re.search(r'\b(?:PST|PDT|PT|UTC|GMT)\b', clause) else 'explicit' if timing.get('source_time_zone') else 'not_stated')
        if status == 'pending' and timing['expires_at'] <= now:
            status = 'expired'
        row = dict(kind='reset_unspecified', status=status, event_phase='fulfilled' if status=='fulfilled' else 'future',
                   delivery_state='completed' if status=='fulfilled' else 'expected', event_schema=4 if timing.get('retention_version') else 3,
                   confidence='explicit', source_type='x', post_id=post['id'], root_id=post['id'],
                   event_id=f"{post['author_id']}:{post['id']}:{semantic}", semantic_id=semantic,
                   budget_event_id=f"{post['author_id']}:{post['id']}",
                   source_url=post['url'], source_author=post['author'], published_at=post['published_at'],
                   original_published_at=post['published_at'], plans=[], excluded_plans=[], plan_scope='unspecified',
                   parser_version=VERSION, grant_count=None, stages=[], related_event_ids=[],
                   first_seen_at=post.get('first_seen_at'),
                   field_sources={k:dict(post_id=post['id'], quote=clause, checked_by=VERSION) for k in ('kind','status','time')},
                   evidence=dict(post_ids=[post['id']], text=clause), **timing)
        row['revision'] = hashlib.sha256(json.dumps({k:v for k,v in row.items() if k not in {'status','first_seen_at'}}, sort_keys=True).encode()).hexdigest()[:24]
        rows.append(row)
    return rows


def enrich(posts, rows, now):
    new = [r for post in posts for r in literal_rounds(post, now)]
    by={p['id']:p for p in posts}
    for post in sorted(posts,key=lambda p:p['published_at']):
        parent=by.get(post.get('parent_id'))
        if not parent or post.get('author_id')!=parent.get('author_id') or post.get('author')!=parent.get('author'):continue
        match=re.fullmatch(r"(?:(previous|next|tomorrow['’]s) reset(?: is| was)?\s+)?(cancelled|canceled|withdrawn|done|completed|all done)[.!]?",post['text'].strip(),re.I)
        if not match or not 0<post['published_at']-parent['published_at']<=MAX_RETENTION:continue
        siblings=[r for r in new if r['post_id']==parent['id']]
        # A mixed post has two rounds; an unqualified completion may refer
        # to the earlier round. Require a literal qualifier rather than guess.
        if len({r.get('semantic_id') for r in siblings})>1 and not match[1]:
            prior=next(r for r in siblings if r.get('semantic_id')=='next_reset')
            unresolved=dict(prior,post_id=post['id'],source_url=post['url'],published_at=post['published_at'],
                event_id=f"{post['author_id']}:{post['id']}:unresolved",semantic_id='unresolved_completion',
                status='uncertain',event_phase='uncertain',completion_state='not_confirmed',
                time_basis='round_reference_ambiguous',retention_basis='round_reference_ambiguous',
                field_sources={'status':dict(post_id=post['id'],quote=post['text'],checked_by=VERSION)},
                evidence={'post_ids':[parent['id'],post['id']],'text':post['text']})
            unresolved['revision']=hashlib.sha256(json.dumps(unresolved,sort_keys=True).encode()).hexdigest()[:24]
            new.append(unresolved)
            continue
        semantic='previous_completed' if (match[1] or '').lower()=='previous' else 'next_reset'
        prior=next((r for r in siblings if r.get('semantic_id')==semantic),None)
        if not prior:continue
        status='retracted' if match[2].lower() in {'cancelled','canceled','withdrawn'} else 'fulfilled'
        terminal=dict(prior,post_id=post['id'],published_at=post['published_at'],source_url=post['url'],
            status=status,event_phase=status,delivery_state='completed' if status=='fulfilled' else 'retracted',completion_state='official_'+status,
            field_sources={'status':dict(post_id=post['id'],quote=post['text'],checked_by=VERSION)},
            evidence={'post_ids':[parent['id'],post['id']],'text':post['text']})
        terminal['revision']=hashlib.sha256(json.dumps(terminal,sort_keys=True).encode()).hexdigest()[:24]
        new.append(terminal)
    combined = [r for r in rows if r['post_id'] not in {x['post_id'] for x in new}] + new
    # No-parent first-party completion: all strict predicates must hold. A prior
    # approximate window which has ended cannot compete with the next live round.
    for post in sorted(posts, key=lambda p:p['published_at']):
        if (post.get('author') != 'thsottiaux' or post.get('author_id') != '1953337039510003712'
                or post.get('text_complete') is False or post.get('parent_id')):
            continue
        text = re.sub(r'\s+https://t\.co/[A-Za-z0-9]+$', '', post['text'].strip())
        if not re.fullmatch(r'My dot just confirmed that the reset is done[.!]?', text, re.I):
            continue
        latest = {}
        for row in sorted(combined, key=lambda r:r['published_at']):
            latest[row.get('event_id',row.get('root_id'))] = row
        candidates = [r for r in latest.values() if r.get('status')=='pending'
            and r.get('kind')=='reset_unspecified' and not r.get('plans')
            and r.get('source_author')==post['author']
            and r['published_at'] < post['published_at'] < r['expires_at']]
        if len(candidates) != 1:
            continue
        prior = candidates[0]
        terminal = dict(prior, post_id=post['id'], published_at=post['published_at'],
            source_url=post['url'], status='fulfilled', event_phase='fulfilled',
            delivery_state='completed', completion_state='official_fulfilled',
            closure_basis='unique_live_same_author_same_scope',
            field_sources={'status':dict(post_id=post['id'],quote=text,checked_by=VERSION)},
            evidence={'post_ids':[prior['post_id'],post['id']],'text':text})
        terminal['revision']=hashlib.sha256(json.dumps(terminal,sort_keys=True).encode()).hexdigest()[:24]
        new.append(terminal)
        combined.append(terminal)
    replaced = {r['post_id'] for r in new}
    return [r for r in rows if r['post_id'] not in replaced] + new


def bound_rows(rows, hours=48):
    """Apply the publisher's ceiling to cached and new rows, never extend life.

    Retention originates at the first public statement, not receipt/revision.
    Terminal revisions retain their historical evidence unmodified.
    """
    limit = min(48, max(1, hours)) * 3600
    result=[]
    for original in rows:
        row=dict(original)
        if row.get('status') in {'pending','expired'}:
            origin=row.get('original_published_at') or row.get('expiry_origin_at') or row['published_at']
            ceiling=origin+limit
            if row.get('target_at') is not None:
                ceiling=min(ceiling,row['target_at']+GRACE)
            row['expires_at']=min(row['expires_at'],ceiling)
            if row.get('display_until') is not None:row['display_until']=row['expires_at']
            # Range endpoints remain source facts; an earlier local cutoff
            # cannot be represented by v2/v3's endpoint-equals-expiry contract.
            if row.get('time_type') in {'window','date_range'} and row['expires_at']!=row.get('range_end_at'):
                row.update(time_type='unknown',target_at=None,range_start_at=None,range_end_at=None)
            if row.get('event_schema',2)>=3 and (row.get('event_schema')==4 or (row['expires_at']!=original['expires_at'] and row.get('time_type')=='exact')):
                row.update(event_schema=4,retention_version=1,display_until=row['expires_at'],
                           expiry_origin_at=origin,completion_state='not_confirmed')
        result.append(row)
    return result
