"""Tier identity through actual jobs, projection, and unchanged device renderer."""
import copy
import time
import pytest
from core import subscription_product as p, membership as m, data_cache as dc
from core import apple_subscription as a, state_store, activity_signals as signals
from test_pro_renewal37 import setup
from test_apple_subscription import result
from test_membership_sync import state
from test_automation_schedule import at
from test_news_forecast_footer import graphics, paint
from news_footer_fixtures import document, NOW


@pytest.mark.parametrize('raw,tier',[('prolite',100),('pro',200),('promax',500),('pro_700',700),('pro1000',1000)])
def test_official_wire_identity_and_raw_cache_unchanged(setup,raw,tier):
    t=time.time();original={'plan':raw};dc.record_success('ai.codex',original,now=t)
    info=p.current_identity(now=t+1)
    assert info['family']=='PRO' and info['tier']==tier and info['label']==f'PRO {tier}'
    assert info['key']==f'pro:{tier}' and p.product(info['label'])==f'ChatGPT Pro {tier}'
    assert dc.get_group('ai.codex')['value']==original


def test_generic_label_does_not_inherit_wire_pro_200_semantics():
    assert p.describe('PRO')['tier'] is None
    assert p.describe('ChatGPT Pro')['tier'] is None
    assert p.describe('pro',origin='codex_rpc')['tier']==200


@pytest.mark.parametrize('value',['pro_ultra','PRO Ultra'])
def test_unknown_future_variant_is_not_assigned_existing_price(value):
    info=p.describe(value,origin='codex_rpc')
    assert info['family']=='PRO' and info['tier'] is None and info['basis']=='unrecognized_variant_no_tier'
    assert p.product(value) is None


@pytest.mark.parametrize('value',['PRO 0','PRO 000100','PRO -100','PRO 1000000','PRO 100.5','Program','PRO\n100'])
def test_invalid_tier_never_becomes_known_price(value):
    assert p.describe(value) is None


@pytest.mark.parametrize('tier',[100,200,500,700,999999])
def test_typed_date_projection_is_bound_to_exact_tier(tier):
    s=state();s['record']['product']=f'ChatGPT Pro {tier}'
    member=m.effective_member({'plan':f'PRO {tier}'},enabled=True,state=s,now=NOW)
    assert member['pro_tier']==tier and member['plan_family']=='PRO'
    assert member['subscription']['product_key']==f'pro:{tier}'
    assert m.line({'plan':member['plan'],'membership':member['subscription']})==f'PRO {tier} · 续期 11-30'
    other=m.effective_member({'plan':f'PRO {100 if tier!=100 else 500}'},enabled=True,state=s,now=NOW)
    assert other['subscription']['date'] is None and other['subscription']['read_status']=='product_mismatch'


def test_tier_change_before_callback_rejects_previous_tier_date(setup,monkeypatch):
    t=at('2026-12-17T17:00');monkeypatch.setattr(a,'_target',lambda now:'ChatGPT Pro 100')
    a.request(manual=True,now=t);job=a.claim(now=t+1)
    assert job['target_product']=='ChatGPT Pro 100'
    monkeypatch.setattr(a,'_target',lambda now:'ChatGPT Pro 500')
    row=result()['extracted'];row['product']='ChatGPT Pro 100'
    assert not a.complete(job['id'],result(extracted=row),now=t+10)['ok']
    assert a._load()['record'] is None


def test_unknown_wire_variant_cannot_reuse_last_known_date(setup,monkeypatch):
    from core import reliable_sources as rs
    dc.record_success('ai.codex',{'plan':'pro_ultra'},now=time.time())
    monkeypatch.setattr(rs,'_member_cache',{'plan':'PRO 100'})
    monkeypatch.setattr('core.operator_config.load_effective',lambda:type('C',(),{'config':{'apple_subscription':{'enabled':True}}})())
    s=state();s['record']['product']='ChatGPT Pro 100';monkeypatch.setattr(a,'_load',lambda:s)
    value=rs.member_config()
    assert value['plan_current'] is False and value['pro_tier'] is None
    assert value['subscription']['date'] is None


@pytest.mark.parametrize('tier',[100,200,500,700,1000,999999])
def test_real_unchanged_cpp_and_python_keep_tier_date_and_approved_geometry(graphics,tier):
    doc=document();ai=doc['screen']['pages']['ai'];s=state();s['record']['product']=f'ChatGPT Pro {tier}'
    member=m.effective_member({'plan':f'PRO {tier}'},enabled=True,state=s,now=NOW)
    ai.update(plan=member['plan'],membership=member['subscription'],member=member,valid_until_date=None)
    panel=paint(graphics,doc,NOW,page=0)
    row=next(o for o in panel.ops if o.get('baseline')==93 and ' · ' in o['text'])
    assert row['text']==f'PRO {tier} · 续期 11-30'
    codex=next(o for o in panel.ops if o['text']=='CODEX')
    assert row['ink'][1]==461 and row['ink'][0]>=codex['ink'][1]+16
    assert row['font'] in {'reg21','reg16'}
    # Other page is intentionally not given a new membership row.
    baseline=paint(graphics,document(),NOW,page=1)
    after=paint(graphics,doc,NOW,page=1)
    assert baseline.fb==after.fb


def test_plan_label_refinement_changes_visual_not_usage_activity():
    ai=document()['screen']['pages']['ai'];ai['plan']='PRO';ai['member']['plan']='PRO'
    refined=copy.deepcopy(ai);refined['plan']='PRO 100';refined['member']['plan']='PRO 100'
    assert signals.activity_key(ai)==signals.activity_key(refined)
    assert signals.ai_visual_key(ai)!=signals.ai_visual_key(refined)


@pytest.mark.parametrize('tier',[100,200,500,700,999999])
def test_manual_config_accepts_future_bounded_numeric_tiers(tier):
    from core import operator_config as c
    value=copy.deepcopy(c.DEFAULT_CONFIG)
    value['codex_member']=dict(plan=f'PRO {tier}',renewal_status='active',valid_until_date=None,precision='date',source='manual')
    assert c.validate_config(value)==[]


@pytest.mark.parametrize('raw',['prolite','pro','promax','PRO 700'])
def test_generic_pro_announcements_still_apply_to_all_tiers(raw):
    from core.codex_announcement_parser import normalize_plan
    assert normalize_plan(raw)=='pro'


def test_backend_status_explicitly_names_current_tier(setup,monkeypatch):
    monkeypatch.setattr(a,'_plan',lambda now:'PRO 100')
    monkeypatch.setattr(a,'_target',lambda now:'ChatGPT Pro 100')
    s=state();s['schema']=1;s['record']['product']='ChatGPT Pro 100'
    state_store.write_json(a.STATE_FILE,s)
    status=a.status(now=NOW)
    assert status['label']=='PRO 100 · 续订日 11月30日'
    assert status['target_identity']['key']=='pro:100'
