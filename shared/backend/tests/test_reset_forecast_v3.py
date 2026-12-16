"""Offline, time-blind public replay and private-account separation contracts."""
import copy
import json
from pathlib import Path
from datetime import datetime
import pytest
from core import codex_announcements as c, codex_announcement_parser as p
from core import codex_announcement_schedule as policy, codex_announcement_view as view
from core import codex_announcement_analysis as analysis, codex_reset_observations as obs
from core import codex_event_followup as follow, codex_public_events as public
from core import codex_event_receipts as receipts, codex_public_source_io as source_io
from core import operator_config,desktop_service,state_store

FIXTURE=Path(__file__).parent/'fixtures/reset_v3/november_tibo.json'


def at(text):return datetime.fromisoformat(text+'+08:00').timestamp()


@pytest.fixture
def env(tmp_path,monkeypatch):
    cfg=copy.deepcopy(policy.DEFAULTS);cfg.update(enabled=True,authors=[copy.deepcopy(public.DEFAULT_AUTHORS[0])])
    config=dict(codex_announcements=cfg,panel_display={},device_policy={})
    for mod,name in [(c,'public'),(analysis,'analysis'),(obs,'private'),(receipts,'device')]:monkeypatch.setattr(mod,'STATE_FILE',tmp_path/(name+'.json'))
    monkeypatch.setattr(c,'_config',lambda:config)
    monkeypatch.setattr(obs,'sample',lambda now:dict(identity='synthetic-account',valid=False,stamp=None,count=None))
    desktop_service.gate.resume()
    return cfg,config,dict(account_present=True,plan='plus',plan_valid_until=at('2026-12-01T00:00'),remaining=50)


def historical():return copy.deepcopy(json.loads(FIXTURE.read_text())['posts'])


def select(rows,now,plan='plus'):
    rev,_=p.parse_posts(rows,now=now)
    return p.select_events(rev,now=now,plan=plan)


def post(text,stamp,parent=None,ident='2122000000000000001',author='thsottiaux',user_id='1953337039510003712'):
    return dict(text=text,published_at=stamp,id=ident,parent_id=parent,author=author,author_id=user_id,url=f'https://x.com/{author}/status/{ident}')


def test_time_blind_nov11_before_nov13(env):
    cfg,config,context=env;rows=historical();first=at('2026-11-11T16:45')
    # Later post is physically absent from the first input, not just ignored.
    state=c._default(cfg);state['posts']={row['id']:dict(row,first_seen_at=first,last_seen_at=first) for row in rows[:2]}
    first_snapshot,_=c._snapshot(state,cfg,first,context)
    e=first_snapshot['selected_event']
    assert e['post_id']=='2120410480204525936' and e['delivery_state']=='possible'
    assert e['target_at'] is None and view.display_lines(e)==('可能发放','时间待定')
    assert view.visible_events(first_snapshot,first) and first_snapshot['schema_version']==3
    state['posts'][rows[2]['id']]=dict(rows[2],first_seen_at=rows[2]['published_at']+60)
    later=rows[2]['published_at']+60
    second,_=c._snapshot(state,cfg,later,context);roll=second['selected_event']
    assert roll['delivery_state']=='rolling' and roll['event_id']==e['event_id']
    assert view.display_lines(roll)==('正在发放','分批到账')
    # New 48h policy stays anchored to the first round statement, not rollout receipt.
    assert roll['expires_at']==min(rows[2]['published_at']+86400,e['published_at']+48*3600)
    assert not view.nearest_event(second,roll['expires_at'])


@pytest.mark.parametrize('text',[
    'Please give Codex a banked reset tomorrow.',
    'Perhaps Tibo says a Codex banked reset tomorrow.',
    'If Codex gets a banked reset tomorrow, that would be fun.',
    'Haha perhaps a good time for a Codex banked reset tomorrow.',
    'The average Codex banked reset happens tomorrow.',
    'Maybe I should come out of the basement.',
])
def test_false_positives(text):
    now=at('2026-11-11T16:45');assert not select([post(text,now-60)],now)


def test_possible_retraction_and_later_own_correction():
    rows=historical()[:2];t=rows[1]['published_at']+100
    cancel=post('Cancelled. Not happening.',t,parent=rows[1]['id'])
    assert not select(rows+[cancel],t+1)
    delayed=post('Update: the banked reset will land tomorrow before 10am PST.',t,parent=rows[1]['id'])
    e=select(rows+[delayed],t+1)['reset_grant'];assert e['delivery_state']=='expected'
    assert e['target_at']==at('2026-11-12T02:00')


def test_cross_author_cannot_lend_kind_time_or_scope(env):
    rows=historical()[:2];t=rows[1]['published_at']+60
    foreign=post('The banked reset has been activated; should land soon!',t,rows[1]['id'],author='ajambrosino',user_id='58865213')
    e=select(rows+[foreign],t)['reset_grant'];assert e['delivery_state']=='possible'
    cfg,_,context=env;cfg['authors'].append(copy.deepcopy(public.DEFAULT_AUTHORS[1]))
    state=c._default(cfg);state['posts']={row['id']:row for row in rows+[foreign]}
    result,_=c._snapshot(state,cfg,t,context);assert result['selected_event']['source_author']=='thsottiaux'


def test_unknown_plan_public_display_and_explicit_exclusion(env):
    cfg,_,context=env;t=at('2026-11-11T16:45')
    row=post('Perhaps Codex Pro users will get a banked reset tomorrow.',t-60)
    state=c._default(cfg);state['posts']={row['id']:row}
    e,_=c._snapshot(state,cfg,t,dict(context,account_present=False,plan=None))
    assert e['selected_event'] and not e['selected_event']['account_plan_known']
    excluded=dict(row,text='Perhaps Codex users excluding Plus will get a banked reset tomorrow.')
    state['posts']={row['id']:excluded}
    assert not c._snapshot(state,cfg,t,context)[0]['selected_event']


@pytest.mark.parametrize('counts,identities,stamps,expected',[
    ([2,3],['same','same'],[0,60],1),([2,2],['same','same'],[0,60],0),
    ([2,1],['same','same'],[0,60],0),([2,3],['same','other'],[0,60],0),
    ([2,3],['same','same'],[0,1900],0),([2,3],['same','same'],[60,0],0),
])
def test_private_count_freshness_identity_order_and_overlap(env,counts,identities,stamps,expected):
    now=at('2026-11-11T16:45');event=select(historical()[:2],now)['reset_grant']
    for count,identity,offset in zip(counts,identities,stamps):
        stamp=now+offset
        obs.observe([event,dict(event,event_id='overlapping-plan')],dict(identity=identity,valid=True,count=count,stamp=stamp),stamp)
    result=obs.snapshot(now+max(stamps),identity=identities[-1]);assert len(result['observations'])==expected
    if expected:assert result['observations'][0]['text']=='可用重置次数 2→3'
    assert 'identity' not in json.dumps(result) and 'same' not in json.dumps(result)


def test_no_baseline_global_refill_or_closed_event_is_not_a_grant(env):
    now=at('2026-11-11T16:45');e=select(historical()[:2],now)['reset_grant']
    obs.observe([],dict(identity='same',valid=True,count=2,stamp=now),now)
    obs.observe([e],dict(identity='same',valid=True,count=3,stamp=now+60),now+60)
    assert not obs.snapshot(now+60)['observations']
    obs.observe([e],dict(identity='same',valid=True,count=3,stamp=now+120,remaining=100),now+120)
    assert not obs.snapshot(now+120)['observations']


def test_followup_reserved_before_io_and_survives_display_expiry(env):
    cfg,_,_=env;t=at('2026-11-11T16:45');e=select(historical()[:2],t)['reset_grant'];e['first_seen_at']=t
    state={};follow.prepare(state,[e],cfg,t);row=follow.due(state,cfg,t)
    assert row['at']==t+6*3600
    later=t+6*3600
    assert policy.decision(dict(state,daily_success_slot='2026-11-11@06:00'),cfg,now=later)['reason']=='event_followup'
    follow.reserve(state,later,extra=True);assert not follow.due(json.loads(json.dumps(state)),cfg,later+1)
    # Next Beijing day may check a NEW phase, never rerun the old phase.
    assert not follow.due(state,cfg,t+86400)
    deadline=dict(e,time_type='exact',target_at=t+900,time_relation='before',expires_at=t+900,event_phase='delayed')
    other={};follow.prepare(other,[deadline],cfg,t)
    assert not view.valid_event(dict(deadline,valid_until=t+900),deadline['kind'],3,t+900)
    assert follow.due(other,cfg,t+900)['at']==t+900


def test_daily_06_carries_unknown_and_manual_consumes_due_phase(env):
    cfg,_,_=env;t=at('2026-11-12T03:00');e=post('unused',t)
    event=dict(select(historical()[:2],historical()[1]['published_at']+1)['reset_grant'],published_at=t,expires_at=t+86400,first_seen_at=t)
    state={};follow.prepare(state,[event],cfg,t)
    assert follow.due(state,cfg,t)['at']==at('2026-11-12T06:00')
    follow.reserve(state,at('2026-11-12T06:00'))
    assert not follow.due(state,cfg,at('2026-11-12T10:00'))


def test_explicit_start_delay_and_phase_non_extension(env):
    cfg,_,_=env;t=at('2026-11-11T16:45');event=select(historical()[:2],t)['reset_grant']
    event.update(time_type='exact',target_at=t+600,time_relation='at',expires_at=t+600,first_seen_at=t)
    state={};follow.prepare(state,[event],cfg,t)
    assert follow.due(state,cfg,t)['at']==t+1500
    follow.prepare(state,[dict(event,revision='b'*24)],cfg,t+60)
    assert len(state['event_check_plans'])==1


def test_author_config_migration_and_candidate_gate():
    original={'schema_version':2,'codex_announcements':{'enabled':False,'followup_enabled':False,'target_handle':'different','target_user_id':'1234567'}}
    upgraded=operator_config._upgrade_public_document(original)
    assert not upgraded['codex_announcements']['followup_enabled'] and not upgraded['codex_announcements']['enabled']
    assert upgraded['codex_announcements']['authors'][0]['handle']=='different' and 'authors' not in original['codex_announcements']
    config=copy.deepcopy(operator_config.DEFAULT_CONFIG)
    config['codex_announcements']['authors'][1]['trust']='trusted'
    assert any('Andrew remains candidate' in e for e in operator_config.validate_config(config))


def test_old_firmware_never_draws_possible_as_certain(env):
    cfg,_,context=env;t=at('2026-11-11T16:45');state=c._default(cfg);state['posts']={r['id']:r for r in historical()[:2]}
    snap=c._snapshot(state,cfg,t,context)[0]
    assert public.for_capability(snap,2)['selected_event'] is None
    assert public.for_capability(snap,3)==snap


def test_original_robots_denial_remains_pending():
    row=historical()[1];calls=[]
    def requester(url,timeout):calls.append(url);return 'User-agent: *\nDisallow: /'
    with pytest.raises(ValueError,match='robots_disallowed'):source_io.original(row,8,requester=requester)
    assert calls==['https://x.com/robots.txt']
    assert not source_io.safe_official('https://learn.chatgpt.com.evil/docs/changelog#x')
    assert not source_io.safe_official(source_io.OFFICIAL+'#ok?redirect=bad')


def test_official_changelog_requires_explicit_codex_reset_dated_original():
    t=at('2026-11-11T16:45')
    page='<li id="codex-reset" data-product="codex"><time>2026-11-11</time><h3>Codex</h3><p>We will issue a Codex banked reset within two hours.</p></li>'
    def fetch(url,timeout):return 'User-agent: *\nAllow: /' if url.endswith('robots.txt') else page
    rows=source_io.official(t,8,requester=fetch)
    assert len(rows)==1 and rows[0]['url']==source_io.OFFICIAL+'#codex-reset'
    assert select(rows,t)['reset_grant']['source_type']=='official_changelog'
    assert not source_io.official(t,8,requester=lambda url,timeout:'User-agent: *\nAllow: /' if url.endswith('robots.txt') else page.replace('banked reset','product update'))


def test_device_receipt_needs_matching_event_revision_and_payload(env):
    t=at('2026-11-11T16:45');e=select(historical()[:2],t)['reset_grant'];mac='001122334455'
    assert receipts.diagnostics(e,{})['state']=='unknown'
    r=dict(network_verified=True,transport='physical-USB-after-verified-image',physical_confirmed=False,announcement_schema_max=3,
        announcement_event_id=e['event_id'],announcement_revision=e['revision'],payload_id='sample-payload',document_ts=t,build_id='isolated')
    assert receipts.record(mac,r,t)
    pub={mac:dict(document={'ts':t,'screen':{'payload_id':'sample-payload'}})}
    assert receipts.diagnostics(e,pub)['state']=='matched'
    assert receipts.diagnostics(dict(e,revision='c'*24),pub)['state']=='unknown'
    assert not receipts.diagnostics(e,pub)['devices'][0]['physical_confirmed']
    assert receipts.record(mac,dict(r,announcement_schema_max=None),t+1)
    assert receipts.diagnostics(e,pub)['devices'][0]['reason']=='legacy_receipt_unknown' and receipts.diagnostics(e,pub)['state']=='unknown'


def test_multiple_sources_failure_preserves_other_verified_event_and_budget(env):
    cfg,_,context=env;cfg['authors'].append(copy.deepcopy(public.DEFAULT_AUTHORS[1]));now=at('2026-11-11T16:45');calls=[]
    state=c._default(cfg)
    def request(path,query,timeout):
        calls.append(path)
        if 'ajambrosino' in path:raise c.SourceFailure('connect_timeout')
        return (200,{'code':200,'results':[dict(type='status',id=r['id'],text=r['text'],created_timestamp=r['published_at'],url=r['url'],author={'screen_name':r['author'],'id':r['author_id']},replying_to={'screen_name':r['author'],'status':r.get('parent_id')}) for r in historical()[:2]]})
    result=c._collect(state,cfg,now,request,context)
    assert result['source_statuses']['ajambrosino']['state']=='pending_verification'
    assert c._snapshot(result,cfg,now,context)[0]['selected_event']['delivery_state']=='possible'
    assert result['requests']==len(calls)<=cfg['source_request_budget']


def test_public_model_context_never_contains_account_sample(env,monkeypatch):
    cfg,_,_=env;t=at('2026-11-11T16:45');rows=historical()[:2]
    analysis.enqueue({r['id']:dict(r,account_key='must-not-leave',availableCount=99) for r in rows},cfg,t)
    payload=json.dumps(analysis._state()['queue'])
    assert 'must-not-leave' not in payload and 'availableCount' not in payload
    before=copy.deepcopy(analysis._state()['queue'])
    analysis.enqueue({r['id']:r for r in rows},cfg,t+100)
    assert analysis._state()['queue']==before


def test_live_tick_extra_and_manual_restart_share_one_phase(env):
    cfg,config,context=env;now=at('2026-11-11T16:45');calls=[]
    def request(path,query,timeout):
        calls.append(path)
        return 200,{'code':200,'results':[dict(type='status',id=r['id'],text=r['text'],created_timestamp=r['published_at'],url=r['url'],author={'screen_name':r['author'],'id':r['author_id']},replying_to={'screen_name':r['author'],'status':r.get('parent_id')}) for r in historical()[:2]]}
    assert c.tick(now=now,config=config,context=context,requester=request)['ok']
    before=len(calls);later=now+6*3600
    assert not c.tick(now=later-1,config=config,context=context,requester=request)['queried']
    # A manual request at the planned point also consumes the phase/day budget.
    assert c.tick(now=later,manual=True,config=config,context=context,requester=request)['ok']
    assert len(calls)>before;after=len(calls)
    assert not c.tick(now=later+3600,config=config,context=context,requester=request)['queried']
    assert len(calls)==after and all(r.get('attempted_at') for r in c._state(cfg)['event_check_plans'].values())


def test_explicit_window_and_safe_expiry(env):
    cfg,_,_=env;t=at('2026-11-11T16:45')
    event=select([post('Codex will issue a banked reset from tomorrow 9am to 11am PST.',t-60)],t)['reset_grant']
    assert event['time_type']=='window' and event['range_start_at']==at('2026-11-13T01:00')
    state={};follow.prepare(state,[event],cfg,t)
    assert follow.due(state,cfg,t)['at']==at('2026-11-13T01:15')
    assert public.for_capability(dict(schema_version=3,enabled=True,selected_event=event),2)['selected_event'] is None


def test_private_corruption_does_not_poison_public_display_or_quota(env):
    obs.STATE_FILE.write_text('{"schema":1,"observations":3,"baseline":"invalid"}')
    assert obs.snapshot(at('2026-11-11T16:45'))['status']=='unavailable'
    assert obs.observe([],{},at('2026-11-11T16:45')) is False


def test_credits_only_are_visual_without_page_activity():
    from test_phase3_scheduling import _ai
    from core import activity_signals
    a=_ai();b=copy.deepcopy(a);b['reset_credits_available']=a['reset_credits_available']+1
    b['reset_expiry_list']=a['reset_expiry_list']+[at('2026-11-20T12:00')]
    assert activity_signals.activity_key(a)==activity_signals.activity_key(b)
    assert activity_signals.ai_visual_key(a)!=activity_signals.ai_visual_key(b)


def test_config_author_list_is_saved_and_reloaded_without_touching_choices(tmp_path):
    config=copy.deepcopy(operator_config.DEFAULT_CONFIG);config['codex_announcements']['followup_enabled']=False
    config['codex_announcements']['followup_unknown_hours']=9
    path=tmp_path/'config.json';path.write_text(json.dumps(config))
    effective=operator_config.load_effective(config_path=path,secrets_path=tmp_path/'secrets.json',legacy_path=tmp_path/'legacy.json',use_last_known_good=False)
    assert effective.config['codex_announcements']['authors']==config['codex_announcements']['authors']
    assert not effective.config['codex_announcements']['followup_enabled']
    assert effective.config['codex_announcements']['followup_unknown_hours']==9


def test_cross_author_literal_evidence_cannot_enter_model_revision():
    t=at('2026-11-11T16:45');first=post('Codex will get a banked reset tomorrow.',t)
    foreign=post('All Pro users within two hours.',t,ident='2122000000000000002',author='another',user_id='2345678')
    event=dict(post_id=first['id'],root_post_id=first['id'],kind='reset_grant',status='future',time_text='within two hours',plans=[],related_post_ids=[],
        evidence={'kind':{'post_id':first['id'],'quote':'banked reset'},'status':{'post_id':first['id'],'quote':'will get'},'time':{'post_id':foreign['id'],'quote':'within two hours'}})
    with pytest.raises(ValueError,match='nonliteral_field_evidence'):analysis.validate_output({'events':[event]},[first,foreign],t)


def test_same_phase_time_clarification_never_buys_another_check(env):
    cfg,_,_=env;t=at('2026-11-11T16:45');event=select(historical()[:2],t)['reset_grant'];event['first_seen_at']=t
    state={};follow.prepare(state,[event],cfg,t);follow.reserve(state,t+6*3600,extra=True)
    clarified=dict(event,revision='f'*24,time_type='exact',target_at=t+86400,time_relation='before',expires_at=t+86400)
    follow.prepare(state,[clarified],cfg,t+6*3600+1)
    assert len(state['event_check_plans'])==1 and not follow.due(state,cfg,t+86400)
    follow.prepare(state,[],cfg,t+86400)
    assert all(row.get('attempted_at') or row.get('closed_reason') for row in state['event_check_plans'].values())


def test_actual_settings_functions_render_and_roundtrip():
    import subprocess
    root=Path(__file__).resolve().parents[3]
    result=subprocess.run(['node',str(Path(__file__).with_name('announcement_settings_test.cjs')),
        str(root/'shared/backend/static/manager/manager.js')],capture_output=True,text=True,check=True)
    assert 'PASS source settings rendering' in result.stdout


def test_repeated_rollout_without_earlier_weak_notice_cannot_extend_24h():
    now=at('2026-11-11T16:45')
    first=post('The Codex banked reset is rolling out to accounts.',now)
    second=post('The Codex banked reset is still rolling out.',now+3600,ident='2122000000000000002')
    e=select([first,second],now+3601)['reset_grant']
    assert e['event_id'].endswith(first['id']) and e['expires_at']==now+86400
    assert not select([first,second],now+86400)


def test_rollout_retains_own_verified_explicit_deadline():
    now=at('2026-11-11T16:45')
    plan=post('We will give Codex users a banked reset within two hours.',now)
    started=post('The banked reset has been activated and should land soon.',now+600,parent=plan['id'],ident='2122000000000000002')
    e=select([plan,started],now+601)['reset_grant']
    assert e['delivery_state']=='rolling' and e['expires_at']==now+7200
