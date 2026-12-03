import sys,json,urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
import cloud_publish as p


def test_health_preserves_failed_cloud_fact_until_actual_verified_recovery():
    state={};p.record_publisher_health(state,result='uploading',phase='upload',now=100)
    p.record_publisher_health(state,result='failed',phase='readback',error_class='readback_mismatch',now=101)
    p.record_publisher_health(state,result='unchanged',phase='local',now=102)
    row=state['_publisher_health'];assert row['error_class']=='readback_mismatch' and row['last_failure_at']==101 and row['last_cycle_at']==102
    p.record_publisher_health(state,result='verified',phase='readback',now=103)
    assert row['last_verified_at']==103 and row['error_class'] is None and row['attempts']==1


def test_real_publish_readback_failure_records_stage_without_credential_error_text(monkeypatch,capsys):
    calls=[]
    def request(method,url,*args,**kw):
        calls.append(method)
        if method=='GET':return (404,b'') if calls.count('GET')==1 else (200,b'wrong document')
        return 201,b''
    monkeypatch.setattr(p,'_webdav_request',request)
    receipt={};assert not p.publish_one('https://private.invalid/folder','private-user','private-secret','AABBCCDDEEFF',{'ts':1796286000},receipt=receipt)
    assert receipt['failure_stage']=='readback' and receipt['error_class']=='readback_mismatch'
    assert not any(word in capsys.readouterr().out for word in ['private-secret','private-user','private.invalid'])


def test_error_classifier_never_uses_raw_error_message():
    error=urllib.error.HTTPError('https://private.invalid',403,'password=secret',{},None)
    assert p.transport_error_class(error)=='forbidden'
    assert p.transport_error_class(urllib.error.URLError('password=secret'))=='transport'
