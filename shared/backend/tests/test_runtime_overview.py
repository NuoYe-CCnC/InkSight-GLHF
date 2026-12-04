import asyncio
import math
from core import runtime_overview as r, desktop_service, codex_announcements, gold_feed, news_schedule, news_brief
from test_firmware_setup_api import app, run, enter


def test_native_report_is_bounded_fresh_and_never_package_guess(monkeypatch):
    monkeypatch.setattr(r,'_native',{})
    assert r.native_snapshot(100)['state']=='unknown'
    assert not r.report_native({'app_version':'/private/token','app_build':'1'},now=100)
    assert r.report_native({'app_version':'0.1.0-test.28','app_build':'28'},now=100)
    assert r.native_snapshot(160)['state']=='current'
    assert r.native_snapshot(161)['state']=='unknown'
    assert r.native_snapshot(99)['state']=='unknown'


def test_cloud_success_never_claims_device_and_identifiers_are_removed():
    cloud={'_desktop_publications':{'private-device':{'last_success_at':100}}}
    unknown=r.device_snapshot(cloud,{})
    assert not unknown['devices'] and unknown['readback_at'] is None and not unknown['physical_confirmed']
    receipts={'devices':{'private-device':{'capability':3,'build_id':'build-28','observed_at':123,'account':'secret'}}}
    out=r.device_snapshot(cloud,receipts)
    assert out['devices'][0]['capability']==3
    assert 'private-device' not in str(out) and 'secret' not in str(out)


def test_announcement_pipeline_keeps_failure_and_device_gates_separate():
    data={'enabled':True,'state':'current','selected_event':{'published_at':123},'analysis':{'last_result':'analysis_invalid_json','attempts':[{'stage':'response_json','rule':'invalid_json','field':'content','response_excerpt':'secret'}]},'publication':{'matching_verified_publications':[{'at':125}]}}
    out=r.announcement_projection(data)
    assert out['result']=='selected' and out['publication']=='cloud_verified'
    assert out['failure_stage']=='response_json' and out['failure_field']=='content'
    assert 'secret' not in str(out)
    data['analysis']={};data['selected_event']=None;data['personal_confirmations']=[{'at':130}];data['summary']='此账户已确认收到本次机会'
    assert r.announcement_projection(data)['result']=='received'
    data['personal_confirmations']=[];data['summary']='本轮未发现有效公开提醒'
    assert r.announcement_projection(data)['result']=='no_active_event'
    data['source_statuses']={'a':{'state':'pending_verification'}}
    assert r.announcement_projection(data)['result']=='original_pending'


def test_local_snapshot_does_not_start_remote_work(tmp_path,monkeypatch):
    monkeypatch.setattr(r,'CLOUD_FILE',tmp_path/'missing')
    monkeypatch.setattr(news_schedule,'news_publication_snapshot',lambda:{'events':[],'issue_status':{'state':'published'}})
    monkeypatch.setattr(news_schedule,'_load',lambda:{})
    monkeypatch.setattr(news_brief,'_load_state',lambda:{'log':[{'reason':'collect','at':150}]})
    monkeypatch.setattr(gold_feed,'status',lambda:{'cache_status':'stale','last_request_at':160,'item':{'updated_at':120}})
    monkeypatch.setattr(gold_feed,'_load_state',lambda:{})
    monkeypatch.setattr(codex_announcements,'diagnostics',lambda:{'enabled':False})
    monkeypatch.setattr(gold_feed,'refresh',lambda **kw:(_ for _ in ()).throw(AssertionError('remote request')))
    monkeypatch.setattr(codex_announcements,'request_manual',lambda:(_ for _ in ()).throw(AssertionError('remote request')))
    out=r.snapshot()
    assert out['feeds']['news']['checked_at']==150 and out['feeds']['news']['source_at'] is None
    assert out['feeds']['gold']['source_at']==120
    assert out['feeds']['announcements']['result']=='disabled'


def test_refresh_requires_local_session_csrf_and_unpaused_service(app,monkeypatch):
    calls=[];desktop_service.gate.resume()
    monkeypatch.setattr(codex_announcements,'request_manual',lambda:calls.append('check') or {'accepted':True})
    async def scenario(client):
        assert (await client.post('/api/local-console/overview/check/announcements')).status_code==401
        headers=await enter(client)
        assert (await client.post('/api/local-console/overview/check/announcements')).status_code==403
        assert not calls
        assert (await client.post('/api/local-console/overview/check/announcements',headers=headers)).json()['accepted']
        desktop_service.gate.pause()
        try:assert (await client.post('/api/local-console/overview/check/announcements',headers=headers)).status_code==409
        finally:desktop_service.gate.resume()
        assert calls==['check']
    run(app,scenario)


def test_links_and_bad_timestamps_cannot_leak_credentials():
    for url in ['javascript:alert(1)',''.join(['https', '://', 'account', ':', 'secret', '@example.com/a']),'file:///tmp/private']:
        assert r.safe_link(url) is None
    assert r.safe_link('https://example.com/news')
    for value in [True,math.inf,float('nan'),'bad',0]:assert r.stamp(value) is None


def test_memory_receipt_is_optional_validated_and_never_physical_proof():
    import importlib.util,json
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('receipt_overview_test',Path(__file__).resolve().parents[2]/'tools/firmware_receipt.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    raw=dict(schema=1,build_id='build-28',compatibility='INKSIGHT_COMPAT_V1_SSD1677_N32R16',network_json=True,physical_confirmed=False,flash_size_bytes=33554432,psram_size_bytes=16777216)
    result=module.verified_receipt(b'[INKSIGHT_RECEIPT] '+json.dumps(raw).encode(),'build-28')
    assert result['psram_size_bytes']==16777216 and not result['physical_confirmed']
    raw['psram_size_bytes']=16774323
    assert module.verified_receipt(b'[INKSIGHT_RECEIPT] '+json.dumps(raw).encode(),'build-28')['psram_size_bytes']==16774323
    raw['psram_size_bytes']=True
    assert 'psram_size_bytes' not in module.verified_receipt(b'[INKSIGHT_RECEIPT] '+json.dumps(raw).encode(),'build-28')


def test_selected_event_survives_other_analysis_failure_and_publication_failure():
    data=dict(enabled=True,state='current',selected_event=dict(event_id='e',revision='r'),analysis=dict(last_result='analysis_bad'),publication=dict(publication_attempts=[dict(event_id='e',revision='r',outstanding_failure=True)]))
    out=r.announcement_projection(data)
    assert out['result']=='selected' and out['publication']=='publication_failed'
    data['publication']['publication_attempts'][0]['event_id']='other'
    assert r.announcement_projection(data)['publication']=='not_confirmed'


def test_bad_receipt_container_is_unknown_not_overview_failure():
    assert r.device_snapshot({'_desktop_publications':[]},{'devices':[]})['devices']==[]


def test_news_fallback_has_current_issue_rule_not_old_private_body(tmp_path,monkeypatch):
    monkeypatch.setattr(r,'CLOUD_FILE',tmp_path/'absent')
    monkeypatch.setattr(news_schedule,'news_publication_snapshot',lambda:dict(date='2026-12-01',schedule_id='evening',origin='local-fallback',events=[],issue_status=dict(state='published')))
    monkeypatch.setattr(news_schedule,'_load',lambda:dict(last_collect=120,rejections=[dict(issue_key='2026-12-01|evening',rules='max-model-calls',rejected_body='private-body')]))
    monkeypatch.setattr(news_brief,'_load_state',lambda:{})
    monkeypatch.setattr(gold_feed,'status',lambda:{})
    monkeypatch.setattr(gold_feed,'_load_state',lambda:{})
    monkeypatch.setattr(codex_announcements,'diagnostics',lambda:{})
    out=r.snapshot()['feeds']['news']
    assert out['result']=='published_fallback' and out['failure_rule'] is None and out['resolution_rule']=='max-model-calls' and out['checked_at']==120
    assert out['failure_stage'] is None  # resolved history must not remain a current alarm
    assert 'private-body' not in str(out)


def test_gold_terminal_failure_is_visible_but_old_failure_not_resurrected(tmp_path,monkeypatch):
    monkeypatch.setattr(r,'CLOUD_FILE',tmp_path/'absent')
    monkeypatch.setattr(news_schedule,'news_publication_snapshot',lambda:{})
    monkeypatch.setattr(news_brief,'_load_state',lambda:{})
    monkeypatch.setattr(news_schedule,'_load',lambda:{})
    monkeypatch.setattr(codex_announcements,'diagnostics',lambda:{})
    monkeypatch.setattr(gold_feed,'status',lambda:dict(cache_status='stale',last_request_at=200))
    state=dict(last_success_at=100,logical_requests=dict(a=dict(at=200,ok=False,result='http_503',terminal=True)))
    monkeypatch.setattr(gold_feed,'_load_state',lambda:state)
    assert r.snapshot()['feeds']['gold']['failure_rule']=='http_503'
    state['last_success_at']=201
    assert r.snapshot()['feeds']['gold']['failure_rule'] is None


def test_announcement_removal_reason_and_retention_are_read_only():
    data=dict(enabled=True,state='current',processing=[dict(kind='reset_unspecified',status='expired',outcome='display_ended_unconfirmed',published_at=100,display_until=200,timezone=None,timezone_basis='not_stated',retention_basis='unknown_tomorrow_civil_envelope',evidence=['Tomorrow, we reset again.'])])
    projected=r.announcement_projection(data)
    assert projected['result']=='display_ended_unconfirmed'
    assert projected['processing'][0]['timezone'] is None
    data['processing'][0]['outcome']='official_completed'
    assert r.announcement_projection(data)['result']=='official_completed'


def test_device_history_does_not_invent_live_network_or_retry():
    out=r.device_snapshot({},dict(devices={'private':dict(observed_at=500,network_fetch_at=490,network_failure_at=450,network_failure_stage='dns',next_retry_at=600)}))['devices'][0]
    assert out['fetch_at']==490 and out['failure_stage']=='dns' and out['failure_at']==450
    assert out['next_retry_at'] is None
    assert r.device_snapshot({},dict(devices={'private':dict(observed_at=500)}))['devices'][0]['fetch_at'] is None
