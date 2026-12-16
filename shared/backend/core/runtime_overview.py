"""Local, read-only operational overview. No collection or publication here.

Native version is a fresh authenticated process report; device capability is
only a verified USB receipt. Neither package metadata nor cloud GET is a device
acknowledgement. Raw provider errors, device identifiers and credentials stay
out of this projection.
"""
from pathlib import Path
import json
import math
import re
import threading
import time
from urllib.parse import urlsplit

from . import state_store

_lock = threading.Lock()
_native = {}
NATIVE_TTL = 60
CLOUD_FILE = Path(__file__).resolve().parents[2] / 'tools/.cloud_publish_state.json'


def stamp(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) and value > 0 else None
    except (ValueError, TypeError):
        return None


def report_native(body, *, now=None):
    """Called solely after per-launch desktop-token authentication."""
    if not isinstance(body, dict):
        return False
    version = body.get('app_version')
    build = body.get('app_build')
    if (not isinstance(version, str) or len(version) > 64 or not re.fullmatch(r'v?\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?', version)
            or not isinstance(build, str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', build)):
        return False
    from . import host_network
    host_network.report(body.get('network_path', 'unknown'), now=now)
    with _lock:
        _native.clear()
        _native.update(version=version, build=build, reported_at=time.time() if now is None else now)
    return True


def native_snapshot(now):
    with _lock:
        row = dict(_native)
    at = stamp(row.get('reported_at'))
    return row | {'state': 'current' if at and 0 <= now-at <= NATIVE_TTL else 'unknown'}


def safe_link(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = urlsplit(value)
        if url.scheme in {'https', 'http'} and url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return None


def _read(path):
    try:
        if path.stat().st_size > 16*1024*1024:
            return {}
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def device_snapshot(cloud, receipts, *, now=None):
    from . import network_evidence
    now=time.time() if now is None else now
    rows = []
    devices = receipts.get('devices')
    for key, row in (devices if isinstance(devices, dict) else {}).items():
        if not isinstance(row, dict):
            continue
        cap = row.get('capability')
        build = row.get('build_id')
        rows.append({'contact_at': stamp(row.get('observed_at')),
                     'capability': cap if type(cap) is int and cap in {1, 2, 3, 4} else None,
                     'fetch_at':stamp(row.get('network_fetch_at')),
                     'failure_at':stamp(row.get('network_failure_at')),
                     'failure_stage':row.get('network_failure_stage') if row.get('network_failure_stage') in {'wifi-scan','wifi-association','wifi-authentication','ip-dhcp','dns','tls','http','json'} else None,
                     'next_retry_at':None,
                     'network_evidence':network_evidence.describe(row.get('network_diagnostics'),now),
                     'contact_kind':row.get('contact_kind') if row.get('contact_kind') in {'verified_usb_network_receipt','verified_usb_failure_status'} else 'verified_usb_network_receipt',
                     'build_id': build if isinstance(build, str) and re.fullmatch(r'[A-Za-z0-9._-]{1,80}', build) else None})
        for field in ('flash_size_bytes', 'psram_size_bytes'):
            if type(row.get(field)) is int and 0 < row[field] <= 64*1024*1024:
                rows[-1][field] = row[field]
    publications = cloud.get('_desktop_publications')
    pubs = [r for r in (publications if isinstance(publications, dict) else {}).values() if isinstance(r, dict)]
    # Legacy last_success_at does not establish when GET readback completed.
    return {'devices': rows[:20], 'readback_at': max((stamp(r.get('readback_verified_at')) or 0 for r in pubs), default=0) or None,
            'physical_confirmed': False, 'contact_kind': 'verified_usb_network_receipt'}


def announcement_projection(data):
    model = data.get('analysis') or {}
    event = data.get('selected_event') or {}
    pub = data.get('publication') or {}
    state = data.get('state', 'not_checked')
    result = ('disabled' if not data.get('enabled') else 'checking' if data.get('busy') else 'selected' if event else
              'analysis_failed' if str(model.get('last_result', '')).startswith(('analysis_', 'model_http_', 'model_invalid')) else
              'pending_analysis' if model.get('pending') else 'state_unavailable' if model.get('last_result') == 'state_unavailable' else
              'original_pending' if any(r.get('state') == 'pending_verification' for r in (data.get('source_statuses') or {}).values() if isinstance(r, dict)) else
              'no_active_event' if state == 'current' else state)
    # Personal receipt is a local success, not an upstream collection failure.
    if not event and str(data.get('summary', '')).startswith('此账户已确认收到') and result == 'no_active_event':
        result = 'received'
    evidence = event.get('evidence') or []
    if isinstance(evidence, dict):
        evidence = [evidence]
    links = [safe_link(r.get('url')) for r in evidence if isinstance(r, dict)]
    links += [safe_link(event.get('canonical_source_url') or event.get('source_url'))]
    originals = [r for r in data.get('recent_candidates', []) if isinstance(r, dict) and r.get('identity_trust') == 'trusted']
    if not event:
        links += [safe_link(r.get('source_url')) for r in originals[:4]]
    failures = [r for r in model.get('attempts', []) if isinstance(r, dict) and r.get('rule')] if str(model.get('last_result', '')).startswith(('analysis_', 'model_http_', 'model_invalid')) else []
    failure = failures[-1] if failures else {}
    def code(value):
        return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', value) else None
    publish_failed = any(r.get('event_id') == event.get('event_id') and r.get('revision') == event.get('revision') and r.get('outstanding_failure') for r in pub.get('publication_attempts', []) if isinstance(r, dict))
    processing=[]
    for row in data.get('processing',[])[:8]:
        if not isinstance(row,dict):continue
        processing.append({k:row.get(k) for k in ('kind','status','outcome','timezone','timezone_basis','retention_basis','adopted_source')} |
            {k:stamp(row.get(k)) for k in ('published_at','target_at','display_until')} |
            {'source_url':safe_link(row.get('source_url')),'evidence':[q[:500] for q in row.get('evidence',[])[:2] if isinstance(q,str)]})
    if not event and result=='no_active_event' and processing:
        outcome=processing[0].get('outcome')
        if outcome=='user_confirmed':result='received'
        elif outcome in {'official_completed','official_retracted','display_ended_unconfirmed','needs_confirmation'}:result=outcome
    site=data.get('reset_site') or {};mail=data.get('gmail') or {}
    channels={name:{'checked_at':stamp(value.get('last_attempt_at')),'success_at':stamp(value.get('last_success_at')),
        'result':code(value.get('last_result') or value.get('state')),'reason':code(value.get('last_error'))}
        for name,value in [('site',site),('gmail',mail)]}
    return {'result': result, 'channels':channels,'adopted_source':code(event.get('adopted_source')),'processing':processing, 'source_at': stamp(event.get('published_at') or event.get('public_published_at')) or max((stamp(r.get('published_at')) or 0 for r in originals), default=0) or None,
            'checked_at': stamp(data.get('last_attempt_at')), 'success_at': stamp(data.get('last_success_at')),
            'failure_stage': code(failure.get('stage')), 'failure_rule': code(failure.get('rule')),
            'failure_field': code(failure.get('field')), 'analysis_result': code(model.get('last_result')),
            'publication': 'publication_failed' if publish_failed else 'device_confirmed' if pub.get('device_ack') else 'cloud_verified' if pub.get('matching_verified_publications') else 'not_confirmed',
            'links': list(dict.fromkeys(r for r in links if r))[:4],
            'can_query': bool(data.get('enabled') and not data.get('busy'))}


def connection_projection(cloud,device,service,now):
    """Separate stale knowledge from a positively reported fault."""
    row=cloud.get('_publisher_health');row=row if isinstance(row,dict) else {};cycle=stamp(row.get('last_cycle_at'))
    failure=stamp(row.get('last_failure_at'));verified=stamp(row.get('last_verified_at'))
    stage=row.get('failure_stage') if row.get('failure_stage') in {'cloud_directory','upload','readback','local_payload'} else None
    error=row.get('error_class');allowed={'unauthorized','forbidden','rate_limited','timeout','dns','tls','transport','readback_mismatch','payload_unavailable'}
    if error not in allowed and not (isinstance(error,str) and re.fullmatch('http_[1-5][0-9]{2}',error)):error=None
    latest=max(device.get('devices') or [],key=lambda r:r.get('contact_at') or 0,default={})
    evidence=latest.get('network_evidence') or {};contact=stamp(latest.get('contact_at'))
    recent=bool(contact and 0<=now-contact<=300)
    reported_failure=bool(evidence.get('current_stage') not in {None,'none'})
    return dict(publisher_state='paused' if service.get('paused') else 'unknown' if not cycle else 'stale_record' if now-cycle>300 else
                    'local_payload_failure' if stage=='local_payload' and failure and failure>(verified or 0) else
                    'cloud_failure' if stage and failure and failure>(verified or 0) else 'running',
                publisher_checked_at=cycle,cloud_failure_stage=stage,cloud_error_class=error,last_cloud_failure_at=failure,
                device_state='reported_failure' if recent and reported_failure else 'stale_receipt' if contact and not recent else
                    'last_fetch_succeeded' if recent and latest.get('fetch_at') else 'unknown',
                device_contact_at=contact,current_failure_stage=evidence.get('current_stage') if recent and reported_failure else None,
                next_retry_at=None,device_is_live=False,
                basis='local_publisher_record_and_image_verified_USB; no ongoing device telemetry')


def migration_projection(data):
    if not isinstance(data,dict) or data.get('schema')!=1 or data.get('state')!='completed':return {'state':'unknown'}
    def version(value):return value if isinstance(value,str) and re.fullmatch(r'v\d{1,3}\.\d{1,3}\.\d{1,3}(?:-test\.\d{1,4})?',value) else None
    target=version(data.get('to_version'))
    if not target:return {'state':'unknown'}
    groups=data.get('preserved_user_data_groups')
    return dict(schema=1,state='completed',from_version=version(data.get('from_version')),to_version=target,completed_at=stamp(data.get('completed_at')),
        configuration_structure_validated=data.get('configuration_structure_validated') is True,preserved_user_data_groups=groups if type(groups) is int and 0<=groups<=100 else None)


def snapshot():
    from . import desktop_service, gold_feed, news_brief, news_schedule, codex_announcements
    now = time.time()
    with desktop_service.gate._lock:
        service = {'paused': desktop_service.gate.paused, 'active': desktop_service.gate.active}
    cloud = _read(CLOUD_FILE)
    receipts = _read(state_store.state_path('codex_event_receipts.json'))
    result = {'as_of': now, 'native': native_snapshot(now), 'service': service,
              'device': device_snapshot(cloud, receipts,now=now), 'feeds': {}}
    version_dir=Path(__file__).resolve().parents[4]
    result['migration']=migration_projection(_read(version_dir/'migration.json')) if re.fullmatch(r'v\d{1,3}\.\d{1,3}\.\d{1,3}(?:-test\.\d{1,4})?',version_dir.name) else {'state':'unknown'}
    result['connection']=connection_projection(cloud,result['device'],service,now)
    from .deepseek_token_tracker import snapshot as token_snapshot
    tokens=token_snapshot(at=now)
    result['today_tokens']={k:tokens.get(k) for k in ('date','tokens','known_tokens','actual_tokens','inferred_tokens','complete','unknown_calls','source')}
    result['today_tokens']['timezone']='Asia/Shanghai'
    result['today_tokens']['display_policy']='max_recorded_usage_and_balance_estimate'
    result['today_tokens']['date_basis']=tokens.get('date_basis')
    from . import host_network, host_recovery
    result['host_recovery']={'network':host_network.snapshot(now=now),'last':host_recovery.status()}

    apple=_read(state_store.state_path('apple_subscription.json'));permission_at=stamp(apple.get('permission_reported_at'))
    result['permissions']={'accessibility':'unknown' if not permission_at or not 0<=now-permission_at<=120 else 'trusted' if apple.get('accessibility_trusted') is True else 'not_granted' if apple.get('accessibility_trusted') is False else 'unknown','reported_at':permission_at,'required_for':'apple_subscription_read_only','configuration_requires_accessibility':False}
    for name, load in [('news', news_schedule.news_publication_snapshot), ('gold', gold_feed.status), ('announcements', codex_announcements.diagnostics)]:
        try:
            data = load()
            if name == 'news':
                brief = news_brief._load_state()
                ledger = news_schedule._load()
                checks = [stamp(r.get('at')) for r in brief.get('log', []) if isinstance(r, dict) and r.get('reason') == 'collect']
                checks.append(stamp(ledger.get('last_collect')))
                times = [stamp(r.get('published_at') or r.get('event_at')) for r in data.get('events', []) if isinstance(r, dict)]
                expected=(data.get('issue_status') or {}).get('expected') or {}
                current_key = str(expected.get('date') or data.get('date') or '') + '|' + str(expected.get('id') or data.get('schedule_id') or data.get('period') or '')
                rejected = [r for r in ledger.get('rejections', []) if isinstance(r, dict) and r.get('issue_key') == current_key]
                status = (data.get('issue_status') or {}).get('state', 'unknown')
                failure = rejected[-1] if rejected and status != 'published' else {}
                transport = next((r.get('transport_class') for r in reversed(rejected) if r.get('transport_class')), None) if failure else None
                if transport not in {'dns','tls','timeout','transport','transport_unknown'}:transport=None
                resolution_rule = rejected[-1].get('rules') if rejected and status == 'published' else None
                if not isinstance(resolution_rule,str) or not re.fullmatch(r'[A-Za-z0-9_.:, -]{1,240}',resolution_rule):resolution_rule=None
                rule = failure.get('rules')
                if not isinstance(rule, str) or not re.fullmatch(r'[A-Za-z0-9_.:, -]{1,240}', rule):
                    rule = None
                status = (data.get('issue_status') or {}).get('state', 'unknown')
                result['feeds'][name] = {'result': 'published_fallback' if status == 'published' and data.get('origin') == 'local-fallback' else status,
                    'source_at': max((t for t in times if t), default=None), 'checked_at': max((t for t in checks if t), default=None),
                    'content_date': data.get('date'), 'content_issue': data.get('issue_title'), 'expected_issue': expected, 'recovery': ledger.get('recovery'), 'source_recovery': (ledger.get('source_recovery') or {}).get(current_key), 'retry': (ledger.get('retries') or {}).get(current_key), 'generated_at': stamp(data.get('generated_at')), 'failure_rule': rule, 'resolution_rule': resolution_rule, 'failure_stage': 'transport' if transport else 'generation_validation' if rule else None, 'transport_class': transport,
                    'links': list(dict.fromkeys(safe_link(r.get('url')) for r in data.get('events', []) if isinstance(r, dict) and safe_link(r.get('url'))))[:4]}
            elif name == 'gold':
                item = data.get('item') or {}
                gold_state = gold_feed._load_state()
                pending = gold_state.get('pending_requests') or {}
                failures = [r for r in pending.values() if isinstance(r, dict)]
                failures += [r for r in (gold_state.get('logical_requests') or {}).values() if isinstance(r, dict) and r.get('ok') is False]
                failures = [r for r in failures if (stamp(r.get('at')) or 0) >= (stamp(gold_state.get('last_success_at')) or 0)]
                failure = max(failures, key=lambda r: stamp(r.get('at')) or 0, default={})
                error = failure.get('last_error') or failure.get('result')
                if not isinstance(error, str) or not re.fullmatch(r'network|timeout|unauthorized|forbidden|rate_limited|stale_quote|response_older_than_cache|invalid_response|http_[1-5][0-9]{2}', error):
                    error = 'source_unavailable' if failure else None
                result['feeds'][name] = {'result': data.get('cache_status', 'unknown'), 'source_at': stamp(item.get('updated_at')),
                    'checked_at': stamp(data.get('last_request_at')), 'links': [], 'can_query': not service['paused'],
                    'failure_stage': 'source_request' if failure else None,
                    'failure_rule': error}
            else:
                result['feeds'][name] = announcement_projection(data)
                result['feeds'][name]['can_query'] &= not service['paused']
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            result['feeds'][name] = {'result': 'state_unavailable', 'links': [], 'can_query': False}
    return result
