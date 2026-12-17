"""Actual job/projection paths; no Apple UI, remote calls, or live state."""
import copy
import pytest
from core import apple_subscription as a, state_store, membership as m
from core import subscription_product as p, data_cache as dc
from test_apple_subscription import result
from test_membership_sync import state
from test_automation_schedule import at

@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(a, 'STATE_FILE', tmp_path/'apple.json')
    monkeypatch.setattr(a, '_config', lambda: {'enabled': True})
    monkeypatch.setattr(a, '_target', lambda now: 'ChatGPT Pro')
    dc.configure_cache_file(tmp_path/'cache.json')
    yield
    dc.configure_cache_file(dc.DEFAULT_CACHE_FILE)


def test_pro_formal_result_and_product_bound_job(setup):
    t=at('2026-12-17T15:00')
    assert a.request(manual=True, now=t)['accepted']
    job=a.claim(now=t+1)
    assert job['target_product']=='ChatGPT Pro'
    row=result()['extracted'];row.update(product='ChatGPT Pro',display_date='1月17日')
    assert a.complete(job['id'], result(extracted=row), now=t+10)['ok']
    v=m.effective_member({'plan':'PRO'}, enabled=True, state=a._load(), now=t+11)
    assert m.line({'plan':v['plan'],'membership':v['subscription']})=='PRO · 续期 01-17'
    assert v['subscription']['precision']=='month_day' and v['valid_until_date'] is None


def test_plus_record_cannot_seed_pro_and_failed_read_preserves_history(setup):
    t=at('2026-12-17T15:00');s=dict(state(),schema=1);state_store.write_json(a.STATE_FILE,s)
    a.request(manual=True,now=t);job=a.claim(now=t+1)
    assert not a.complete(job['id'],result(),now=t+10)['ok']
    assert a._load()['record']==s['record']
    v=m.effective_member({'plan':'PRO'},enabled=True,state=a._load(),now=t+11)
    assert m.line({'plan':'PRO','membership':v['subscription']})=='PRO · 待确认'
    assert v['subscription']['date'] is None
    assert '不匹配' in a.status(now=t+11)['label']


def test_account_plan_change_before_callback_rejects_date(setup,monkeypatch):
    t=at('2026-12-17T15:00');a.request(manual=True,now=t);job=a.claim(now=t+1)
    monkeypatch.setattr(a,'_target',lambda now:'ChatGPT Plus')
    row=result()['extracted'];row['product']='ChatGPT Pro'
    assert not a.complete(job['id'],result(extracted=row),now=t+10)['ok']


def test_manual_backoff_is_retained_and_visible_not_new_reader_failure(setup):
    t=at('2026-12-17T14:25');s=dict(state(),schema=1);s.update(last_result='failed',last_attempt_at=t,
        next_allowed_at=t+21600,last_error='foreground_changed_preserved_no_cleanup')
    state_store.write_json(a.STATE_FILE,s)
    reply=a.request(manual=True,now=t+3600)
    assert reply==dict(accepted=False,reason='backoff',next_check_at=t+21600)
    now=a._load();assert now['last_attempt_at']==t and now['last_error']==s['last_error']
    assert now['last_manual_request']==dict(at=t+3600,accepted=False,reason='backoff')
    assert '20:25' in a.status(now=t+3601)['summary']
    assert a.claim(now=t+3602) is None
    assert a.request(manual=True,now=t+21600)['accepted']


@pytest.mark.parametrize('outcome', ['target_product_not_found','ambiguous_target_product',
    'skipped_permission_missing_no_prompt','authentication_or_transaction_prompt_preserved'])
def test_unavailable_source_never_overwrites_old_history(setup,outcome):
    t=at('2026-12-17T15:00');s=dict(state(),schema=1);state_store.write_json(a.STATE_FILE,s)
    a.request(manual=True,now=t);j=a.claim(now=t+1)
    a.complete(j['id'],result(outcome=outcome),now=t+10)
    assert a._load()['record']==s['record']


@pytest.mark.parametrize('raw,expected',[('plus','PLUS'),('prolite','PRO'),('pro','PRO'),('Pro 100','PRO'),
    ('ChatGPT Pro Lite','PRO'),('ChatGPT Program',None),('unknown',None)])
def test_exact_product_family(raw,expected):
    assert p.family(raw)==expected


def test_fresh_plan_is_not_a_date_or_billing_channel_and_stale_no_override(setup):
    t=at('2026-12-17T15:00')
    dc.record_success('ai.codex',{'plan':'prolite'},now=t)
    assert p.current_plan({'plan':'PLUS'},now=t+30)=='PRO'
    assert p.current_plan({'plan':'PLUS'},now=t-1)==''
    assert p.current_plan({'plan':'PLUS'},now=t+86400)==''
    assert p.current_plan({'plan':'PLUS'},now=t+86400,allow_last_known=True)=='PRO'
    assert m.effective_member({'plan':'PRO'},enabled=True,state=state(),now=t)['subscription']['date'] is None


def test_plus_and_pro_same_date_does_not_inherit_schedule_nodes(setup):
    from core import automation_schedule as schedule
    t=at('2026-12-17T15:00');s=dict(state(),schema=1);s['checked_nodes']={'2026-11-30:after':True}
    pro=copy.deepcopy(s['record']);pro['product']='ChatGPT Pro'
    schedule.accept_apple(s,pro,t)
    assert s['checked_nodes'].get('2026-11-30:after') == t
    assert s['record_history'][0]['product']=='ChatGPT Plus'


def test_fresh_runtime_plan_projection_does_not_reuse_manual_plus_date(setup,monkeypatch):
    from core import reliable_sources as rs
    import time
    t=time.time();dc.record_success('ai.codex',{'plan':'prolite'},now=t)
    monkeypatch.setattr(rs,'_member_cache',{'plan':'PLUS','valid_until_date':'2026-12-31'})
    monkeypatch.setattr('core.operator_config.load_effective',lambda:type('C',(),{'config':{'apple_subscription':{'enabled':True}}})())
    monkeypatch.setattr(a,'_load',lambda:state())
    value=rs.member_config()
    assert value['plan']=='PRO' and value['subscription']['date'] is None
    assert m.line({'plan':value['plan'],'membership':value['subscription']})=='PRO · 待确认'


@pytest.mark.parametrize('plan,product',[('GO','ChatGPT Go'),('PLUS','ChatGPT Plus'),('PRO','ChatGPT Pro')])
def test_personal_tiers_bind_only_their_apple_product(setup,monkeypatch,plan,product):
    t=at('2026-12-17T15:00');monkeypatch.setattr(a,'_target',lambda now:product)
    j=a.claim(now=t);row=result()['extracted'];row['product']=product
    assert a.complete(j['id'],result(extracted=row),now=t+10)['ok']
    v=m.effective_member({'plan':plan},enabled=True,state=a._load(),now=t+11)
    assert v['subscription']['product']==product
    assert m.line({'plan':plan,'membership':v['subscription']})==plan+' · 续期 11-30'


@pytest.mark.parametrize('plan',['BUSINESS','TEAM','ENTERPRISE','EDU','FREE'])
def test_non_personal_tiers_do_not_launch_apple_or_reuse_personal_dates(setup,monkeypatch,plan):
    t=at('2026-12-17T15:00')
    monkeypatch.setattr(a,'_plan',lambda now:plan)
    monkeypatch.setattr(a,'_target',lambda now:None)
    reply=a.request(manual=True,now=t)
    assert not reply['accepted'] and a.claim(now=t+1) is None
    assert not a._load().get('job')
    v=m.effective_member({'plan':plan},enabled=True,state=state(),now=t+2)
    assert v['subscription']['date'] is None
    if plan!='FREE':assert '工作区' in a.status(now=t+3)['summary']


def test_go_public_configuration_and_selector():
    from core import operator_config as c
    from pathlib import Path
    value=copy.deepcopy(c.DEFAULT_CONFIG)
    value['codex_member']=dict(plan='GO',renewal_status='active',valid_until_date=None,precision='date',source='manual')
    assert c.validate_config(value)==[]
    html=(Path(__file__).resolve().parents[1]/'static/manager/index.html').read_text()
    assert '<option>GO</option>' in html and '<option>BUSINESS</option>' in html


def test_stale_account_sample_cannot_resurrect_manual_plus_date(setup,monkeypatch):
    from core import reliable_sources as rs
    import time
    t=time.time();dc.record_success('ai.codex',{'plan':'prolite'},now=t-86400)
    monkeypatch.setattr(rs,'_member_cache',{'plan':'PLUS','valid_until_date':'2026-12-31'})
    monkeypatch.setattr('core.operator_config.load_effective',lambda:type('C',(),{'config':{'apple_subscription':{'enabled':True}}})())
    pro=state();pro['record']['product']='ChatGPT Pro';monkeypatch.setattr(a,'_load',lambda:pro)
    value=rs.member_config()
    assert value['plan']=='PRO' and value['plan_current'] is False
    assert value['subscription']['date'] is None and value['subscription']['needs_confirmation']
