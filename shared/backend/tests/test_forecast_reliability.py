"""Recorded Nov25/26 posts and failure-path regressions, entirely offline."""
import copy
import json
import urllib.error
from pathlib import Path
import pytest
from core import codex_announcement_analysis as a,codex_announcements as c,codex_announcement_jobs as jobs
from core import codex_explicit_grants as rules,codex_announcement_parser as parser
from core import codex_reset_observations as obs,codex_announcement_schedule as policy,state_store
from core import codex_announcement_sources as sources,automation_schedule as schedule

POSTS=json.loads(Path(__file__).with_name('forecast_reliability_posts.json').read_text())
BUSINESS,PROMO,NEW=POSTS
NOW=NEW['published_at']+18000

@pytest.fixture
def env(tmp_path,monkeypatch):
    cfg=dict(copy.deepcopy(policy.DEFAULTS),enabled=True,analysis_enabled=True)
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'analysis.json')
    monkeypatch.setattr(obs,'STATE_FILE',tmp_path/'private.json')
    monkeypatch.setattr(c,'STATE_FILE',tmp_path/'public.json')
    monkeypatch.setattr(a,'_key',lambda:'synthetic-key')
    return cfg

def sample(ident='2125800000000000001',text='Codex will get a reset tomorrow',parent=None):
    return dict(NEW,id=ident,text=text,parent_id=parent,published_at=NOW-60)

def response(content='{"events":[]}',finish='stop'):
    return {'usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110},'choices':[{'finish_reason':finish,'message':{'content':content}}]}

def test_recorded_posts_independent_free_scope_and_unknown_time(env):
    a.enqueue({p['id']:p for p in POSTS},env,NOW)
    q=a._state()['queue'];assert len(q)==2
    assert all(len(x['posts'])==1 for x in q)
    result=a.process_one(env,NOW,caller=lambda *_:pytest.fail('explicit posts never need paid validation'))
    assert result['ok'] and result['local_events']==2
    rows=a.snapshot()['revisions'];assert len(rows)==2
    b=next(r for r in rows if r['post_id']==BUSINESS['id']);n=next(r for r in rows if r['post_id']==NEW['id'])
    assert b['plans']==['business'] and b['grant_count']==1
    assert n['plans']==['business','go','plus','pro'] and n['grant_count']==1
    for row in rows:
        assert row['target_at'] is None and row['time_type']=='unknown'
        assert row['expires_at']==row['published_at']+86400
        assert all(e['quote'] in next(p for p in POSTS if p['id']==e['post_id'])['text'] for e in row['field_sources'].values())
    before=rules.classify(BUSINESS,[BUSINESS],env,BUSINESS['published_at']+60)
    assert not parser.select_events([before],now=BUSINESS['published_at']+60,plan='plus')
    assert parser.select_events([n],now=NOW,plan='plus')['reset_grant']['post_id']==NEW['id']
    assert parser.select_events([n],now=NOW,plan='go')['reset_grant']['post_id']==NEW['id']
    assert a.snapshot()['pending']==0 and not a._state()['usage']

@pytest.mark.parametrize('text',[
    "We won't be adding one banked reset for everyone on Go, Plus, Pro, and Business.",
    "If we'll be adding one banked reset for everyone on Go, Plus, Pro, and Business.",
    "He said we'll be adding one banked reset for everyone on Go, Plus, Pro, and Business.",
    "Haha we'll be adding one banked reset for everyone on Go, Plus, Pro, and Business.",
    "Last week we'll be adding one banked reset for everyone on Go, Plus, Pro, and Business.",
    'Sign up for ChatGPT Business: https://chatgpt.com/pricing/?type=team',
    'We have already delivered one banked reset to Plus users.',
    'Codex usage automatically resets in five hours.',
    'Perhaps a good time for a Codex banked reset tomorrow.',
    'Everyone on Go, Plus, Pro, and Business pays $20 for 40 credits.',
])
def test_narrow_fallback_rejects_noncommitments(env,text):
    p=sample(text=text);assert rules.classify(p,[p],env,NOW) is None

def test_truncated_and_foreign_author_not_free_promoted(env):
    for changes in [dict(truncated=True),dict(text_complete=False),dict(author='ajambrosino',author_id='58865213')]:
        p=dict(NEW,**changes);assert rules.classify(p,[p],env,NOW) is None


def test_persistent_three_send_budget_and_unrelated_context(env):
    p=sample();a.enqueue({p['id']:p},env,NOW)
    for i,t in enumerate((NOW,NOW+900,NOW+2700),1):
        result=a.process_one(env,t,caller=lambda *_:response('bad json'))
        assert not result['ok'];assert next(iter(a._state()['budgets'].values()))['paid_send_count']==i
        # Same source reread, independent source addition and module recreation
        # cannot reset this event's budget or paid retry boundary.
        a.enqueue({p['id']:p,NEW['id']:NEW},env,t+1)
    assert a._state()['attempts'][-1]['rule']=='invalid_json'
    b=next(b for b in a._state()['budgets'].values() if b['post_id']==p['id']);assert b['paid_send_count']==3
    a.enqueue({p['id']:dict(p,text=p['text']+' Update: unknown timing.')},env,NOW+4000)
    a.process_one(env,NOW+4000,caller=lambda *_:pytest.fail('same event exhausted across revisions'))
    assert b['paid_send_count']==3
    assert any(v['reason']=='event_paid_send_budget_exhausted' for v in a._state()['dispositions'].values())


def test_bad_event_no_long_global_backoff(env):
    old=sample();new=sample('2125800000000000002','Codex reset credits timing is under review')
    a.enqueue({old['id']:old},env,NOW)
    a.process_one(env,NOW,caller=lambda *_:response('bad'))
    a.enqueue({old['id']:old,new['id']:new},env,NOW+1)
    seen=[]
    a.process_one(env,NOW+1,caller=lambda messages,key:(seen.append(json.loads(messages[1]['content'])['focus_post_id']) or response()))
    assert seen==[new['id']]

@pytest.mark.parametrize('status',[403,429])
def test_auth_and_rate_limit_are_shared_not_reset_by_new_posts(env,status):
    p=sample();a.enqueue({p['id']:p},env,NOW)
    def fail(*_):raise urllib.error.HTTPError('https://api.deepseek.com/chat/completions',status,'blocked',{'Retry-After':'7200'},None)
    a.process_one(env,NOW,caller=fail)
    newer=sample('2125800000000000002');a.enqueue({p['id']:p,newer['id']:newer},env,NOW+1)
    a.process_one(env,NOW+1,caller=lambda *_:pytest.fail('shared provider block'))
    s=a._state();assert s['attempts'][-1]['http_status']==status
    if status==429:assert s['shared_backoff_until']>=NOW+7200

@pytest.mark.parametrize('content,finish,stage,rule',[
    ('{}','length','response_finish','model_truncated_or_incomplete'),
    ('oops','stop','response_json','invalid_json'),
    ('{"events":[{}]}','stop','event_validation','unverified_event_source'),
])
def test_diagnostics_specific_and_bounded(env,content,finish,stage,rule):
    p=sample();a.enqueue({p['id']:p},env,NOW);a.process_one(env,NOW,caller=lambda *_:response(content,finish))
    d=a.snapshot()['attempts'][-1]
    assert (d['stage'],d['rule'])==(stage,rule)
    assert d['call_id'] and d['post_id']==p['id'] and d['context_version']
    assert len(d.get('response_excerpt',''))<=800
    assert 'synthetic-key' not in json.dumps(d)


def test_user_receipt_bound_to_account_and_event_without_attribution(env,monkeypatch):
    row=rules.classify(NEW,[NEW],env,NOW)
    receipt=obs.confirm_user(row,NOW,identity='isolated-account')
    assert receipt['source']=='user' and receipt['recorded_at']==NOW
    assert receipt['actual_arrival_at'] is None and receipt['actual_count'] is None
    assert obs.user_confirmed(row,'isolated-account')
    assert not obs.user_confirmed(row,'other-account')
    assert not obs.user_confirmed(dict(row,event_id='other-event'),'isolated-account')
    assert not obs.user_confirmed(dict(row,published_at=NOW+60),'isolated-account')
    monkeypatch.setattr(obs,'user_confirmed',lambda event: event['event_id']==row['event_id'])
    monkeypatch.setattr(a,'snapshot',lambda:{'revisions':[row]})
    state=c._default(env);state['posts']={NEW['id']:NEW}
    snapshot,_=c._snapshot(state,env,NOW,dict(account_present=True,plan='plus',plan_valid_until=NOW+1800))
    assert snapshot['selected_event'] is None
    assert row['status']=='pending'  # Public truth not rewritten by private receipt.


def test_new_schedule_facts_do_not_invent_legacy_first_or_missing_day():
    t=NEW['published_at'];slot=schedule.daily_slot(t)[0];state={'slot_success':{slot:t-3600}}
    schedule.record_announcement_run(state,t,'manual','started')
    schedule.record_announcement_run(state,t+1,'manual','success')
    schedule.record_announcement_run(state,t+30,'event_followup','started')
    schedule.record_announcement_run(state,t+31,'event_followup','success')
    row=state['daily_runs'][slot]
    assert row['first_started_at']==t and row['first_success_at']==t+1 and row['last_success_at']==t+31
    assert row['legacy_last_success_at']==t-3600 and row['attempts']==2
    assert '2026-11-22@06:00' not in state['daily_runs']


def test_old_auxiliary_links_retired_with_labeled_hint_and_recent_kept(env):
    old='2117035794678546764';recent='2125800000000000003'
    s={'pending_originals':{i:{'id':i,'first_seen_at':NOW-100,'state':'pending_verification'} for i in [old,recent]}}
    sources.retire_originals(s,{p['id']:p for p in POSTS},env,NOW)
    assert old not in s['pending_originals'] and recent in s['pending_originals']
    assert s['retired_originals'][0]['basis']=='validated_id_time_hint_not_primary_publication'
    assert 'published_at' not in s['retired_originals'][0]


def test_legacy_migration_keeps_paid_history_and_no_new_budget_for_old_failure(env):
    s=a._state();root=copy.deepcopy(BUSINESS);reply=copy.deepcopy(PROMO)
    calls=[dict(call_id=f'legacy-{i}',call_started_at=BUSINESS['published_at']+100+i,at=BUSINESS['published_at']+101+i) for i in range(3)]
    calls.append(dict(call_id='legacy-union',call_started_at=NOW-20,at=NOW-19))
    s.update(usage=calls,dispositions={'old':dict(post_id=BUSINESS['id'],invalid_attempts=3,at=BUSINESS['published_at']+200)},
        queue=[dict(hash='union',post_id=NEW['id'],posts=[BUSINESS,NEW],queued_at=NOW-21,invalid_attempts=1)],failures=4,next_allowed_at=NOW+10800)
    a.state_store.write_json(a.STATE_FILE,s)
    a.enqueue({p['id']:p for p in POSTS},env,NOW)
    current=a._state();b=current['budgets'][BUSINESS['author_id']+':'+BUSINESS['id']];n=current['budgets'][NEW['author_id']+':'+NEW['id']]
    assert b['paid_send_count']==4 and n['paid_send_count']==1
    assert current['usage']==calls and current['dispositions']['old']['invalid_attempts']==3
    assert current.get('shared_backoff_until',0)==0
    a.process_one(env,NOW,caller=lambda *_:pytest.fail('bounded local reevaluation'))
    assert a._state()['usage']==calls


def test_one_invalid_item_does_not_revoke_accepted_item(env):
    p=sample(text='Codex will get two banked resets tomorrow')
    event=dict(post_id=p['id'],root_post_id=p['id'],kind='reset_grant',status='future',count=2,plans=[],related_post_ids=[],stages=[],time_text='',
        evidence={k:{'post_id':p['id'],'quote':p['text']} for k in ('kind','status','count')})
    a.enqueue({p['id']:p},env,NOW)
    out=a.process_one(env,NOW,caller=lambda *_:response(json.dumps({'events':[event,{}]})))
    assert not out['ok'] and len(a._state()['revisions'])==1
    assert a._state()['revisions'][0]['grant_count']==2
    assert a._state()['attempts'][-1]['item_failures'][0]['rule']=='unverified_event_source'


def test_count_cannot_come_from_usage_percent_or_price(env):
    p=sample(text='Codex will get a banked reset. Usage is 40% faster and price is 20 dollars.')
    event=dict(post_id=p['id'],root_post_id=p['id'],kind='reset_grant',status='future',count=40,plans=[],related_post_ids=[],stages=[],time_text='',
        evidence={k:{'post_id':p['id'],'quote':p['text']} for k in ('kind','status','count')})
    with pytest.raises(ValueError,match='count_not_literal'):a.validate_output({'events':[event]},[p],NOW)


def test_model_cannot_turn_negated_grant_into_future(env):
    p=sample(text="Codex will not issue a banked reset tomorrow.")
    event=dict(post_id=p['id'],root_post_id=p['id'],kind='reset_grant',status='future',count=None,plans=[],related_post_ids=[],stages=[],time_text='',
        evidence={k:{'post_id':p['id'],'quote':p['text']} for k in ('kind','status')})
    with pytest.raises(ValueError,match='negative_grant_not_future'):a.validate_output({'events':[event]},[p],NOW)


def test_publication_retries_separate_from_paid_analysis():
    import importlib.util
    path=Path(__file__).resolve().parents[2]/'tools/cloud_publish.py'
    spec=importlib.util.spec_from_file_location('_forecast_cloud',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    event={'event_id':'public:12345','revision':'a'*24}
    document={'screen':{'pages':{'ai':{'announcements':{'selected_event':event}}}}};state={}
    for t,outcome in [(1,'started'),(2,'transport_failed'),(3,'started'),(4,'readback_verified')]:
        mod.record_announcement_attempt(state,document,now=t,outcome=outcome)
    row=next(iter(state['_announcement_publish_attempts'].values()))
    assert (row['upload_attempts'],row['retry_attempts'],row['failures'],row['verified_readbacks'])==(2,1,1,1)
    assert 'usage' not in state and not row['outstanding_failure']


def test_user_receipt_does_not_create_or_reopen_future_followup(env,monkeypatch):
    row=rules.classify(NEW,[NEW],env,NOW)
    monkeypatch.setattr(obs,'user_confirmed',lambda event:True)
    s={};c._prepare_followups(s,[row],env,NOW)
    assert not s['event_check_plans']
    s['event_check_plans']['existing']={'event_id':row['event_id'],'phase':'future','at':NOW+3600}
    c._prepare_followups(s,[row],env,NOW+1)
    assert s['event_check_plans']['existing']['closed_reason']=='user_confirmed'


def test_model_cannot_turn_historical_delivery_into_future(env):
    p=sample(text='Codex already delivered one banked reset yesterday.')
    event=dict(post_id=p['id'],root_post_id=p['id'],kind='reset_grant',status='future',count=1,plans=[],related_post_ids=[],stages=[],time_text='',evidence={k:{'post_id':p['id'],'quote':p['text']} for k in ('kind','status','count')})
    with pytest.raises(ValueError,match='historical_completion_not_future'):a.validate_output({'events':[event]},[p],NOW)
    a.enqueue({p['id']:p},env,NOW)
    assert not a._state()['queue']
    assert any(d['reason']=='historical_completion_not_future' for d in a._state()['dispositions'].values())
    assert not a.current_revision(dict(event,status='pending'),{p['id']:p},env)
