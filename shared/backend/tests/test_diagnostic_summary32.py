import json,copy
from core import diagnostic_summary as d,runtime_overview as r
from test_firmware_setup_api import app,enter,run
from test_network_evidence32 import sample
from core.network_evidence import describe

NOW=1796286000

def runtime():return dict(native=dict(version='v0.1.0-test.32',build='32',state='current'),service=dict(paused=False,active=0),connection={},permissions={},device={'devices':[dict(build_id='build-20261203-145226-c5801e',capability=4,contact_at=NOW,network_evidence=describe(sample(),NOW))]},feeds={})

def test_summary_whitelist_blocks_nested_secrets_identifiers_paths_and_originals():
    x=runtime();x.update(password='do-not-export',ssid='do-not-export',token='do-not-export',path='/private/do-not-export')
    x['native']['error']={'token':'do-not-export'};x['device']['devices'][0].update(mac='do-not-export',source_url='do-not-export',network_address='do-not-export')
    x['feeds']['news']={'result':'do-not-export','failure_stage':'do-not-export','source_text':'do-not-export','links':['do-not-export']}
    x['connection']['cloud_error_class']=''.join(['https', '://', 'do-not-export', ':', 'do-not-export', '@private.invalid/a'])
    out=d.project(x,NOW);text=json.dumps(out);assert 'do-not-export' not in text and '/private/' not in text
    assert out['feeds']['news']['result']=='unknown' and out['connection']['cloud_error_class']=='unknown'
    assert not out['privacy']['automatic_upload'] and out['devices'][0]['network']['history']
    assert out['permissions']['configuration_requires_accessibility'] is False


def test_missing_and_corrupt_values_stay_unknown_and_bounded():
    x=runtime();x['native']['version']='v'+('9'*10000)+'.0.1';x['native']['build']='private-account';x['device']['devices']*=20
    out=d.project(x,NOW);assert out['app']['version'] is None and out['app']['build'] is None and len(out['devices'])==5
    assert d.project({},NOW)['connection']['next_retry_at'] is None
    x['device']['devices'][0]['network_evidence']['history'][0]['detail']='secret';assert 'secret' not in json.dumps(d.project(x,NOW))


def test_summary_requires_local_session_and_never_calls_provider_or_upload(app,monkeypatch):
    monkeypatch.setattr(r,'snapshot',runtime)
    async def scenario(client):
        assert (await client.get('/api/local-console/diagnostics/summary')).status_code==401
        await enter(client);out=await client.get('/api/local-console/diagnostics/summary')
        assert out.status_code==200 and out.headers['cache-control']=='no-store'
        assert out.json()['schema']==1 and not out.json()['privacy']['paid_model_call']
    run(app,scenario)


def test_connection_projection_distinguishes_known_failure_from_old_receipt():
    row=dict(contact_at=NOW,fetch_at=NOW-30,network_evidence={'current_stage':'wifi-association'})
    device={'devices':[row]}
    cloud={'_publisher_health':dict(last_cycle_at=NOW,last_failure_at=NOW-1,last_verified_at=NOW-50,failure_stage='upload',error_class='timeout')}
    out=r.connection_projection(cloud,device,{},NOW);assert out['publisher_state']=='cloud_failure' and out['device_state']=='reported_failure'
    out=r.connection_projection(cloud,device,{},NOW+600);assert out['publisher_state']=='stale_record' and out['device_state']=='stale_receipt' and out['current_failure_stage'] is None
    out=r.connection_projection({},device,{'paused':True},NOW);assert out['publisher_state']=='paused'
    assert out['next_retry_at'] is None and out['device_is_live'] is False
    row['network_evidence']['current_stage']='none';assert r.connection_projection({},device,{},NOW)['device_state']=='last_fetch_succeeded'
