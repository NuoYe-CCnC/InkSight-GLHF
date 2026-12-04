"""Manual local support summary, built from an explicit field allowlist.

Never packages raw state/logs. Unknown nested fields and strings are dropped,
not scrubbed with a denylist. No network, model call, upload or config write.
"""
import re,time
from . import runtime_overview as runtime
from .network_evidence import KINDS,STAGES,integer


def mapping(value):return value if isinstance(value,dict) else {}

def choice(value,allowed):return value if isinstance(value,str) and value in allowed else 'unknown'
def stamp(value,now):return value if type(value) in {int,float} and 1672502400<=value<=now+300 else None
def number(value,low,high):return value if integer(value,low,high) else None


def evidence_summary(value,now):
    if not isinstance(value,dict):return None
    safe=dict(current_stage=choice(value.get('current_stage'),set(STAGES)),retry_count=number(value.get('retry_count'),0,32),
        ignored_intentional_or_leave=number(value.get('ignored_intentional_or_leave'),0,65535),
        ignored_outside_window=number(value.get('ignored_outside_window'),0,65535),origin_generation_known=False,next_retry_at=None,history=[])
    rows=value.get('history');rows=rows[-18:] if isinstance(rows,list) else []
    for row in rows:
        if not isinstance(row,dict) or row.get('kind') not in set(KINDS.values()):continue
        kind=row['kind'];detail=row.get('detail');flags=row.get('flags')
        detail_bounds={'round':(0,0),'scan':(-2,1000),'attempt':(0,120000),'disconnect_observed':(0,65535),'associated':(0,0),'ip_acquired':(0,0),'attempt_result':(0,255),'failure':(1,8),'data_valid':(0,0),'retry_planned':(0,86400),'io_result':(-65535,65535)}
        if not integer(detail,*detail_bounds[kind]) or not integer(flags,0,63):continue
        if kind=='disconnect_observed' and detail==8:continue
        safe['history'].append(dict(kind=kind,sequence=number(row.get('sequence'),1,4294967295),boot=number(row.get('boot'),0,4294967295),
            uptime_ms=number(row.get('uptime_ms'),0,4294967295),at=stamp(row.get('at'),now),attempt=number(row.get('attempt'),0,4294967295),
            slot=number(row.get('slot'),-1,4),detail=detail,flags=flags,elapsed_ms=number(row.get('elapsed_ms'),0,120000)))
    return safe


def project(value,now):
    value=value if isinstance(value,dict) else {};native=mapping(value.get('native'));service=mapping(value.get('service'));device=mapping(value.get('device'));conn=mapping(value.get('connection'));permissions=mapping(value.get('permissions'))
    version=native.get('version');build=native.get('build')
    result=dict(schema=1,created_at=now,app=dict(version=version if isinstance(version,str) and len(version)<=32 and re.fullmatch(r'v?\d{1,3}\.\d{1,3}\.\d{1,3}(?:-test\.\d{1,4})?',version) else None,
        build=build if isinstance(build,str) and re.fullmatch(r'\d{1,8}',build) else None,report_state=choice(native.get('state'),{'current','unknown'})),
        service=dict(paused=service.get('paused') if type(service.get('paused')) is bool else None,active_operations=number(service.get('active'),0,100)),
        permissions=dict(accessibility=choice(permissions.get('accessibility'),{'trusted','not_granted','unknown'}),reported_at=stamp(permissions.get('reported_at'),now),configuration_requires_accessibility=False),
        connection=dict(publisher_state=choice(conn.get('publisher_state'),{'paused','unknown','stale_record','local_payload_failure','cloud_failure','running'}),
            publisher_checked_at=stamp(conn.get('publisher_checked_at'),now),cloud_failure_stage=choice(conn.get('cloud_failure_stage'),{'cloud_directory','upload','readback','local_payload'}),
            cloud_error_class=choice(conn.get('cloud_error_class'),{'unauthorized','forbidden','rate_limited','timeout','dns','tls','transport','readback_mismatch','payload_unavailable'}|{'http_'+str(i) for i in range(100,600)}),
            last_cloud_failure_at=stamp(conn.get('last_cloud_failure_at'),now),device_state=choice(conn.get('device_state'),{'reported_failure','stale_receipt','last_fetch_succeeded','unknown'}),
            device_contact_at=stamp(conn.get('device_contact_at'),now),current_failure_stage=choice(conn.get('current_failure_stage'),set(STAGES)),next_retry_at=None,device_is_live=False),
        migration=runtime.migration_projection(value.get('migration')),devices=[],feeds={},privacy=dict(policy='explicit-field-allowlist-v1',raw_logs_included=False,identifiers_included=False,network_addresses_included=False,provider_content_included=False,automatic_upload=False,paid_model_call=False),physical_screen='not_part_of_automatic_diagnostic')
    rows=device.get('devices');rows=rows[:5] if isinstance(rows,list) else []
    for index,row in enumerate(rows):
        if not isinstance(row,dict):continue
        build_id=row.get('build_id')
        result['devices'].append(dict(device_number=index+1,build=build_id if isinstance(build_id,str) and re.fullmatch(r'build-\d{8}-\d{6}-[a-f0-9]{6}',build_id) else None,
            capability=number(row.get('capability'),1,4),contact_at=stamp(row.get('contact_at'),now),fetch_at=stamp(row.get('fetch_at'),now),
            failure_at=stamp(row.get('failure_at'),now),failure_stage=choice(row.get('failure_stage'),set(STAGES)),contact_kind=choice(row.get('contact_kind'),{'verified_usb_network_receipt','verified_usb_failure_status'}),network=evidence_summary(row.get('network_evidence'),now)))
    allowed_results={'disabled','checking','selected','analysis_failed','pending_analysis','state_unavailable','original_pending','no_active_event','received','official_completed','official_retracted','display_ended_unconfirmed','needs_confirmation','unknown','current','fresh','stale','missing','not_checked','published_fallback','published','generating','waiting','due','failed','expired','old','not-due','not-due-empty','auth_required'}
    for name in ['news','gold','announcements']:
        row=mapping(mapping(value.get('feeds')).get(name))
        result['feeds'][name]=dict(result=choice(row.get('result'),allowed_results),source_at=stamp(row.get('source_at'),now),checked_at=stamp(row.get('checked_at'),now),
            failure_stage=choice(row.get('failure_stage'),{'transport','response_usage','response_choices','response_finish','response_json','event_validation','source_request','generation_validation'}))
    host=mapping(value.get('host_recovery'));network=mapping(host.get('network'));news=mapping(mapping(value.get('feeds')).get('news'));retry=mapping(news.get('retry'));recovery=mapping(news.get('recovery'))
    result['host_recovery']=dict(path=choice(network.get('state'),{'satisfied','unsatisfied','requires_connection','unknown'}),reported_at=stamp(network.get('at'),now),
        news_state=choice(recovery.get('state'),{'checking','waiting_network'}),next_retry_at=stamp(retry.get('next_at'),now),transport_class=choice(news.get('transport_class'),{'dns','tls','timeout','transport','transport_unknown'}))
    return result


def snapshot():return project(runtime.snapshot(),time.time())
