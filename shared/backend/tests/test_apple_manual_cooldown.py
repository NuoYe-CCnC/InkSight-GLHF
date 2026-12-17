"""Persisted short manual cooldown is independent of automatic failure backoff."""
import concurrent.futures
import copy
from core import apple_subscription as a, automation_schedule as schedule, state_store
from test_pro_renewal37 import setup
from test_apple_subscription import result
from test_automation_schedule import at


def test_rejected_clicks_restart_and_double_request_do_not_extend_cooldown(setup):
    t=at('2026-12-17T16:00');assert a.request(manual=True,now=t)['accepted']
    assert a.request(manual=True,now=t+1)['reason']=='in_progress'
    job=a.claim(now=t+2)
    row=result()['extracted'];row['product']='ChatGPT Pro'
    assert a.complete(job['id'],result(extracted=row),now=t+10)['ok']
    for sec in [11,20,40,69]:
        reply=a.request(manual=True,now=t+sec)
        assert not reply['accepted'] and reply['reason']=='manual_cooldown'
        assert reply['next_check_at']==t+70
        # Same file after restart, not an in-memory timestamp or last click.
        assert a._load()['manual_next_allowed_at']==t+60
    assert '冷却至' in a.status(now=t+69)['summary']
    assert a.request(manual=True,now=t+70)['accepted']


def test_concurrent_manual_requests_create_only_one_job(setup):
    t=at('2026-12-17T16:00')
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        replies=list(pool.map(lambda _:a.request(manual=True,now=t),range(12)))
    assert sum(r['accepted'] for r in replies)==1
    assert a._load()['job']['status']=='queued'


def test_failure_updates_automatic_six_hours_not_short_manual_clock(setup):
    t=at('2026-12-17T16:00');a.request(manual=True,now=t);job=a.claim(now=t+1)
    assert not a.complete(job['id'],result(outcome='foreground_changed_preserved_no_cleanup',normal_cleanup_complete=False),now=t+10)['ok']
    s=a._load();assert s['next_allowed_at']==t+10+21600
    assert not schedule.apple_due(s,t+71)['due']
    assert a.request(manual=True,now=t+71)['accepted']


def test_pause_disable_permission_and_inflight_guards_still_apply(setup,monkeypatch):
    from core import desktop_service
    t=at('2026-12-17T16:00');desktop_service.gate.pause()
    assert a.request(manual=True,now=t)['reason']=='paused'
    desktop_service.gate.resume();monkeypatch.setattr(a,'_config',lambda:{'enabled':False})
    assert a.request(manual=True,now=t)['reason']=='disabled'
    monkeypatch.setattr(a,'_config',lambda:{'enabled':True});a.report_permission(False)
    assert a.claim(now=t) is None
    # Explicit manual may request recheck, but final native permission validation
    # is unchanged; untrusted/permission-missing result cannot become a date.
    assert a.request(manual=True,now=t)['accepted'];j=a.claim(now=t+1)
    assert not a.complete(j['id'],result(outcome='skipped_permission_missing_no_prompt',official_url_count=0),now=t+2)['ok']
    assert a._load()['blocked']=='待授权' and a._load()['record'] is None
