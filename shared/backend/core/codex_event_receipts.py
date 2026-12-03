"""Private device capabilities and event/revision-matched transport receipts.

Called only with a build-verified USB receipt. Neither cloud GET nor a browser
claim can become a device or physical-screen confirmation.
"""
import re
from . import state_store, network_evidence

STATE_FILE=state_store.state_path('codex_event_receipts.json')


def record(mac,receipt,now):
    if not isinstance(receipt,dict) or receipt.get('network_verified') is not True or receipt.get('transport')!='physical-USB-after-verified-image' or receipt.get('physical_confirmed') is not False:return False
    mac=re.sub('[:-]','',mac).upper()
    if not re.fullmatch('[A-F0-9]{12}',mac):return False
    capability=receipt.get('announcement_schema_max')
    if capability is not None and (type(capability) is not int or capability not in {1,2,3,4}):return False
    with state_store.file_lock(STATE_FILE,operation='device-event-receipt'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data={'devices':{}}
        elif error or not isinstance(data,dict):return False
        old=data['devices'].get(mac,{})
        if old.get('observed_at',0)>now:return False
        data['devices'][mac]=dict(observed_at=now,capability=capability,build_id=receipt.get('build_id'),
            event_id=receipt.get('announcement_event_id'),revision=receipt.get('announcement_revision'),
            payload_id=receipt.get('payload_id'),document_ts=receipt.get('document_ts'),physical_confirmed=False,contact_kind='verified_usb_network_receipt')
        for field in ('network_fetch_at','network_failure_at'):
            value=receipt.get(field)
            if type(value) is int and 1672502400<=value<=now+300:data['devices'][mac][field]=value
        stage=receipt.get('network_failure_stage')
        if stage in {'wifi-scan','wifi-association','wifi-authentication','ip-dhcp','dns','tls','http','json'}:
            data['devices'][mac]['network_failure_stage']=stage
        for field in ('flash_size_bytes', 'psram_size_bytes'):
            if type(receipt.get(field)) is int and 0 < receipt[field] <= 64*1024*1024:
                data['devices'][mac][field] = receipt[field]
        evidence=network_evidence.sanitize(receipt.get("network_diagnostics"))
        if evidence is not None:data["devices"][mac]["network_diagnostics"]=evidence
        data['devices']=dict(list(data['devices'].items())[-20:]);state_store.write_json(STATE_FILE,data)
    return True


def capability(mac):
    data,error=state_store.read_json(STATE_FILE)
    row=(data or {}).get('devices',{}).get(re.sub('[:-]','',mac).upper(),{}) if not error else {}
    # Unknown boards receive the conservative v2 subset. No capability is
    # inferred from a matching App version or cloud document.
    value=row.get('capability')
    return value if type(value) is int and value in {1,2,3,4} else 2


def diagnostics(event,publications):
    data,error=state_store.read_json(STATE_FILE)
    if error:return dict(state='unknown',reason='no_verified_device_receipt',devices=[])
    result=[]
    for mac,row in (data or {}).get('devices',{}).items():
        pub=(publications or {}).get(mac,{})
        doc=pub.get('document',{});payload=doc.get('screen',{}).get('payload_id')
        matching=bool((row.get('capability') or 0)>=3 and event and row.get('event_id')==event.get('event_id') and row.get('revision')==event.get('revision')
                      and payload and row.get('payload_id')==payload and row.get('document_ts')==doc.get('ts'))
        result.append(dict(observed_at=row.get('observed_at'),capability=row.get('capability'),event_id=row.get('event_id'),
            revision=row.get('revision'),matching_event_and_document=matching,physical_confirmed=False,
            reason='matching_network_receipt' if matching else 'legacy_receipt_unknown' if not row.get('capability') else 'event_revision_or_payload_not_matched'))
    return dict(state='matched' if any(r['matching_event_and_document'] for r in result) else 'unknown',devices=result)


def record_network_status(mac,receipt,now):
    """Only the guarded, image-verified USB path calls this, never cloud/HTTP."""
    if (not isinstance(receipt,dict) or receipt.get('network_verified') is not False or receipt.get('diagnostic_only') is not True
        or receipt.get('transport')!='physical-USB-after-verified-image' or receipt.get('physical_confirmed') is not False):return False
    evidence=network_evidence.sanitize(receipt.get('network_diagnostics'))
    build=receipt.get('build_id');mac=re.sub('[:-]','',mac).upper()
    if not evidence or evidence['current_stage']==0 or not re.fullmatch('[A-F0-9]{12}',mac) or not isinstance(build,str) or not re.fullmatch('[A-Za-z0-9._-]{1,80}',build):return False
    with state_store.file_lock(STATE_FILE,operation='device-event-receipt'):
        data,error=state_store.read_json(STATE_FILE)
        if error=='missing':data={'devices':{}}
        elif error or not isinstance(data,dict) or not isinstance(data.get('devices'),dict):return False
        old=data['devices'].get(mac,{})
        if old.get('observed_at',0)>now:return False
        row=dict(old,observed_at=now,build_id=build,physical_confirmed=False,network_diagnostics=evidence,contact_kind='verified_usb_failure_status')
        if old.get('build_id')!=build:
            row['capability']=None
            for key in ['event_id','revision','payload_id','document_ts']:row.pop(key,None)
        stamp=receipt.get('network_failure_at')
        if type(stamp) is int and 1672502400<=stamp<=now+300:row['network_failure_at']=stamp
        else:row.pop('network_failure_at',None) # a new untimed fault must not reuse an older fault's date
        row['network_failure_stage']=network_evidence.STAGES[evidence['current_stage']]
        data['devices'][mac]=row;data['devices']=dict(list(data['devices'].items())[-20:]);state_store.write_json(STATE_FILE,data)
    return True
