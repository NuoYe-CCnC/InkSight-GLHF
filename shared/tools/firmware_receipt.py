#!/usr/bin/env python3
"""Bounded USB network receipt, no reset lines, no private raw-log output."""
import argparse
import json
import time
import serial
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from core.network_evidence import sanitize as sanitize_network_evidence


def verified_receipt(line,build_id):
    prefix=b'[INKSIGHT_RECEIPT] '
    if not line.startswith(prefix) or len(line)>8192:return None
    try:data=json.loads(line[len(prefix):])
    except (ValueError,UnicodeError):return None
    if (not isinstance(data,dict) or type(data.get('schema')) is not int or data.get('schema')!=1 or data.get('build_id')!=build_id
        or data.get('compatibility')!='INKSIGHT_COMPAT_V1_SSD1677_N32R16'
        or data.get('network_json') is not True or data.get('physical_confirmed') is not False):return None
    result={'network_verified':True,'transport':'physical-USB-after-verified-image',
            'build_id':build_id,'physical_confirmed':False}
    for key in ('flash_size_bytes', 'psram_size_bytes'):
        if type(data.get(key)) is int and 0 < data[key] <= 64*1024*1024:
            result[key] = data[key]
    for key in ('announcement_schema_max','announcement_event_id','announcement_revision','announcement_delivery_state','payload_id','membership_schema_max','membership_date_type','membership_date',
                'membership_precision','membership_state','membership_text','document_ts','network_fetch_at','network_failure_at','network_failure_stage'):
        if key in data and isinstance(data[key],(str,int)) and len(str(data[key]))<=160:
            result[key]=data[key]
    evidence=sanitize_network_evidence(data.get("network_diagnostics"))
    if evidence is not None:result["network_diagnostics"]=evidence
    return result


def verified_status(line,build_id):
    prefix=b'[INKSIGHT_NETWORK] '
    if not line.startswith(prefix) or len(line)>8192:return None
    try:data=json.loads(line[len(prefix):])
    except (ValueError,UnicodeError):return None
    if (not isinstance(data,dict) or type(data.get('schema')) is not int or data['schema']!=1 or data.get('build_id')!=build_id
        or data.get('compatibility')!='INKSIGHT_COMPAT_V1_SSD1677_N32R16' or data.get('network_json') is not False
        or data.get('diagnostic_only') is not True or data.get('physical_confirmed') is not False):return None
    evidence=sanitize_network_evidence(data.get('network_diagnostics'))
    if evidence is None or evidence['current_stage']==0:return None
    result=dict(network_verified=False,diagnostic_only=True,transport='physical-USB-after-verified-image',build_id=build_id,physical_confirmed=False,network_diagnostics=evidence)
    stamp=data.get('network_failure_at')
    if type(stamp) is int and 1672502400<=stamp<=4102444800:result['network_failure_at']=stamp
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',required=True)
    parser.add_argument('--build-id',required=True);parser.add_argument('--seconds',type=int,default=70)
    args=parser.parse_args()
    port=serial.Serial(port=None,baudrate=115200,timeout=.2)
    port.port=args.port;port.dtr=False;port.rts=False;port.open()
    deadline=time.monotonic()+min(90,max(1,args.seconds));buffer=b'';latest_status=None
    try:
        while time.monotonic()<deadline:
            buffer+=port.read(min(4096,port.in_waiting or 1))
            if len(buffer)>16384:buffer=buffer[-8192:]
            while b'\n' in buffer:
                line,buffer=buffer.split(b'\n',1)
                status=verified_status(line.rstrip(b'\r'),args.build_id)
                if status:latest_status=status
                result=verified_receipt(line.rstrip(b'\r'),args.build_id)
                if result:print(json.dumps(result));return 0
    finally:port.close()
    print(json.dumps(latest_status or {'network_verified':False,'physical_confirmed':False,'reason':'receipt_not_seen'}))
    return 0


if __name__=='__main__':raise SystemExit(main())
