from pathlib import Path
import subprocess,copy
from core import network_evidence as n
FW=Path(__file__).resolve().parents[2]/'firmware/src'

def sample():return dict(schema=1,boot=2,current_stage=0,retries=0,ignored_leave=1,ignored_outside=2,retry_seconds=0,rows=[[2,2,200,1796285959,1,0,9,0,4,30]],failures=[[1,1,100,1796285759,1,1,4,201,32,0]])

def test_real_rtc_ring_preserves_failure_across_sleep_and_bounds_events(tmp_path):
    source=tmp_path/'run.cpp';source.write_text(r'''
#include <cassert>
#include "network_evidence_model.h"
#include "network_diag_scope.h"
int main(){NetworkEvidenceModel m={};m.beginBoot();m.startAttempt(0,15000,1,10,0);
NetworkDiagScope s;s.open(m.attempt,"private-target");s.begin(100);
const uint8_t old[]="other-target", target[]="private-target";
m.disconnect(201,s.eligible(110,old,12,false),false,20,0);assert(m.count==1 && m.ignoredOutside==1);
m.disconnect(8,true,false,20,0);assert(m.failureCount==0 && m.ignoredLeave==1);
m.disconnect(202,true,true,20,0);assert(m.failureCount==0);
for(int i=0;i<1000;i++)m.disconnect(201,s.eligible(110,target,14,false),false,20,0);
assert(m.failureCount==3 && m.disconnects==3);m.failure(3,30,0);m.retry(1,30,31,0);
auto asleep=m;asleep.beginBoot();assert(asleep.retries==1 && asleep.failureCount==5);
asleep.data(100,1796285959);assert(asleep.currentStage==0 && asleep.retries==0 && asleep.failureCount==5);
for(int i=0;i<1000;i++)asleep.add(11,200,7,200,1796285960);
assert(asleep.count==24 && asleep.failureCount==5 && sizeof(asleep)<=1200);
s.close();assert(!s.eligible(120,target,14,false));
}
''')
    executable=tmp_path/'run';subprocess.run(['c++','-std=c++17','-I',str(FW),str(source),'-o',str(executable)],check=True,capture_output=True);subprocess.run([str(executable)],check=True)

def test_allowlist_discards_nested_secrets_and_bounds_rows():
    x=sample();x.update(password='secret',ssid='private',raw_error={'token':'secret'});x['rows']*=100
    out=n.sanitize(x);assert out and len(out['rows'])==12 and not any(k in out for k in ['password','ssid','raw_error'])
    x['rows'].append([True]*10);assert n.sanitize(x) and all(type(v) is int for r in n.sanitize(x)['rows'] for v in r)
    x['current_stage']=True;assert n.sanitize(x) is None

def test_recovered_evidence_keeps_prior_failures_without_claiming_cause_or_current_retry():
    out=n.describe(sample(),1796286000);assert out['current_stage']=='none' and out['next_retry_at'] is None
    assert [r['kind'] for r in out['history']]==['disconnect_observed','data_valid']
    assert out['origin_generation_known'] is False
    bad=sample();bad['failures'][0][7]=8;assert not n.sanitize(bad)['failures']

def test_offline_status_requires_exact_verified_build_and_never_becomes_network_delivery(tmp_path,monkeypatch):
    import json,sys
    sys.path.insert(0,str(FW.parents[1]/'tools'))
    from firmware_receipt import verified_status,verified_receipt
    from core import codex_event_receipts as c
    monkeypatch.setattr(c,'STATE_FILE',tmp_path/'receipts.json')
    payload=dict(schema=1,build_id='known-build',compatibility='INKSIGHT_COMPAT_V1_SSD1677_N32R16',network_json=False,diagnostic_only=True,physical_confirmed=False,network_failure_at=1796286000,network_diagnostics=sample())
    payload['network_diagnostics']['current_stage']=3
    line=b'[INKSIGHT_NETWORK] '+json.dumps(payload).encode()
    assert verified_status(line,'different') is None and verified_receipt(line,'known-build') is None
    row=verified_status(line,'known-build');assert row and row['network_verified'] is False
    assert c.record_network_status('AABBCCDDEEFF',row,1796286001)
    stored=json.loads(c.STATE_FILE.read_text())['devices']['AABBCCDDEEFF']
    assert 'network_fetch_at' not in stored and stored['contact_kind']=='verified_usb_failure_status'
    success=dict(row,network_verified=True,diagnostic_only=False,network_fetch_at=1796286002,network_failure_stage='wifi-authentication')
    success['network_diagnostics']=sample();assert c.record('AABBCCDDEEFF',success,1796286003)
    stored=json.loads(c.STATE_FILE.read_text())['devices']['AABBCCDDEEFF'];assert stored['network_diagnostics']['current_stage']==0 and stored['network_fetch_at']==1796286002


def test_new_untimed_failure_does_not_reuse_prior_fault_time(tmp_path,monkeypatch):
    import json
    from core import codex_event_receipts as c,runtime_overview as overview
    monkeypatch.setattr(c,'STATE_FILE',tmp_path/'receipts.json')
    receipt=dict(network_verified=True,transport='physical-USB-after-verified-image',physical_confirmed=False,build_id='known',network_fetch_at=1796286000,network_failure_at=1796285900,network_failure_stage='wifi-scan',network_diagnostics=sample())
    assert c.record('AABBCCDDEEFF',receipt,1796286001)
    receipt.update(network_verified=False,diagnostic_only=True);receipt.pop('network_failure_at');receipt['network_diagnostics']['current_stage']=2
    assert c.record_network_status('AABBCCDDEEFF',receipt,1796286010)
    state=json.loads(c.STATE_FILE.read_text());row=state['devices']['AABBCCDDEEFF'];assert 'network_failure_at' not in row and row['network_fetch_at']==1796286000
    device=overview.device_snapshot({},state,now=1796286011)
    assert device['devices'][0]['failure_at'] is None
    assert overview.connection_projection({},device,{},1796286011)['device_state']=='reported_failure'
