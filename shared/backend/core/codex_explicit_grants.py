"""Narrow, public-only banked-grant templates. Unknown grammar stays model work.

No account facts or third-party timing are inputs. Mixed promotional dates and
prices cannot become a reset deadline/count. This is not a permissive keyword
classifier; each accepted positive commitment is an explicit allowlisted form.
"""
import hashlib
import json
import re
from .codex_announcement_time import parse_time
from . import codex_announcement_parser as parser

VERSION='explicit-grant-v1'


def classify(post, chain, cfg, now):
    from .codex_public_events import trusted
    if not trusted(post,cfg) or any(not trusted(p,cfg) for p in chain):return None
    text=post['text'];plain=text.replace('\\n','\n')
    if (post.get('truncated') or post.get('is_truncated') or post.get('text_complete') is False
        or plain.rstrip().endswith(('…','...'))
        or re.search(r'\b(?:please|could you|can you|when will|I demand|jok\w*|haha|rumou?r|he said|she said|they said|according to)\b|[“”\"]',plain,re.I)):
        return None
    if re.match(r'^Sign up\b',plain,re.I):return None
    # This sentence is deliberately specific. Usage percentages, a second
    # product benefit and a sale end date elsewhere are not grant evidence.
    match=re.search(r"\bwe(?:['’]ll| will) be adding (one|two|three|[1-3]) banked resets? for everyone on (Go|Plus|Pro|Business)(?:\s*(?:,\s*(?:and\s+)?|and\s+|/|&)\s*(?:Go|Plus|Pro|Business))*[.!]?(?=\s|$)",plain,re.I)
    business=re.search(r'\bTo all the ChatGPT Business teams out there\.\s*We have two small things for you, a banked reset and fast mode at no extra charge through [A-Za-z]+ \d{1,2}\.\s*Have fun!',plain,re.I)
    if not match and not business:return None
    quote=match.group(0) if match else business.group(0)
    start=match.start() if match else business.start()
    if re.search(r"\b(?:not|never|if|historical|last week|last year|previously|already|delivered|completed)\b",plain[max(0,start-45):start]+quote,re.I):return None
    plans=parser._plans(quote)
    if not plans:return None
    # No time is asserted in these allowlisted grant clauses. In particular,
    # "through Dec31" modifies fast mode, not the banked opportunity.
    timing=parse_time('',post['published_at'],original_at=post['published_at'])
    timing.update(time_basis='explicit_grant_time_not_stated',expiry_origin_at=post['published_at'])
    count={'one':1,'two':2,'three':3,'1':1,'2':2,'3':3}.get(match[1].lower(),1) if match else 1
    evidence={k:{'post_id':post['id'],'quote':quote,'checked_by':VERSION} for k in ('kind','status','plans','count')}
    row=dict(kind='reset_grant',status='pending' if timing['expires_at']>now else 'expired',post_id=post['id'],root_id=post['id'],
        event_id=f"{post['author_id']}:{post['id']}",source_url=post['url'],source_author=post['author'],published_at=post['published_at'],
        original_published_at=post['published_at'],plans=plans,excluded_plans=[],plan_scope='explicit',confidence='explicit',
        parser_version=VERSION,field_sources=evidence,evidence={'post_ids':[post['id']],'text':text},grant_count=count,stages=[],
        event_phase='future',delivery_state='expected',event_schema=3,source_type='x',related_event_ids=[],first_seen_at=post.get('first_seen_at'),**timing)
    row['revision']=hashlib.sha256(json.dumps({k:v for k,v in row.items() if k not in {'status','first_seen_at'}},sort_keys=True).encode()).hexdigest()[:24]
    return row
