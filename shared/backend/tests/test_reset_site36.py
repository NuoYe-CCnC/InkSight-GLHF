import copy
from test_codex_forecast_native_v2 import binaries
from test_news_forecast_footer import graphics
from core import codex_reset_site as site,codex_announcements as c,codex_announcement_analysis as analysis
from core import codex_announcement_parser as parser,codex_announcement_view as view
from core import codex_event_lifecycle as life
from test_reset_lifecycle_v4 import posts,config,SECOND

DONE=1796284037

def completion():
    row=dict(posts()[1],id='2128395632465576043',published_at=DONE,
             url='https://x.com/thsottiaux/status/2128395632465576043',text='My dot just confirmed that the reset is done')
    return row


def test_actual_standalone_completion_closes_only_unique_live_next_round(tmp_path,monkeypatch):
    monkeypatch.setattr(analysis,'STATE_FILE',tmp_path/'analysis')
    state=c._default(config());state['posts']={r['id']:r for r in posts()+[completion()]}
    for clock,wanted in [(DONE-1,True),(DONE+1,False),(DONE+86400,False)]:
        snap,_=c._snapshot(state,config(),clock,dict(account_present=True,plan='plus'))
        assert bool(view.nearest_event(snap,clock))==wanted
    rows,_=c._revisions(state,config(),DONE+1,{'plan':'plus'})
    terminal=[r for r in rows if r.get('closure_basis')]
    assert len({r['event_id'] for r in terminal})==1 and terminal[0]['event_id'].endswith(':next_reset')
    assert terminal[0]['original_published_at']==SECOND


def test_standalone_ambiguous_or_untrusted_does_not_close():
    extra=dict(posts()[1],id='2128000000000000000',published_at=SECOND+60,url='https://x.com/thsottiaux/status/2128000000000000000')
    rows,_=parser.parse_posts(posts()+[extra,completion()],now=DONE+1)
    assert parser.select_events(rows,now=DONE+1,plan='plus')
    rows,_=parser.parse_posts(posts()+[dict(completion(),author_id='11111')],now=DONE+1)
    assert parser.select_events(rows,now=DONE+1,plan='plus')


def test_48h_cached_retention_cannot_revive_on_repeated_collection():
    row=life.literal_rounds(posts()[1],SECOND+1)[-1]
    assert row['expires_at']<=SECOND+48*3600
    old=dict(row,expires_at=SECOND+72*3600,display_until=SECOND+72*3600)
    bounded=life.bound_rows([old])[0]
    assert bounded['expires_at']==SECOND+48*3600
    assert life.bound_rows([bounded])[0]==bounded
    assert life.bound_rows([old],12)[0]['expires_at']==SECOND+12*3600


def body(*,scheduled=None,latest=None,watch=None):
    return {'meta':{'api_version':'v1'},'data':{'scheduled_reset':scheduled,'latest_reset':latest,'active_watch':watch}}


def scheduled():
    return dict(id='2128000000000000000',reset_type='regular',announced_at='2026-12-02T04:44:12Z',
        scheduled_for='2026-12-03T08:00:00Z',status='scheduled',text='A reset is scheduled.',
        source={'type':'x_post','author':'thsottiaux','url':'https://x.com/thsottiaux/status/2128000000000000000'})


def test_synthetic_explicit_api_time_wins_local_unknown_not_double_converted(tmp_path,monkeypatch):
    monkeypatch.setattr(analysis,'STATE_FILE',tmp_path/'analysis');now=SECOND+5*3600
    cache=site.collect({},now,requester=lambda path:body(scheduled=scheduled()))
    assert cache['last_result']=='current'
    state=c._default(config());original=dict(posts()[1],id=scheduled()['id'],url=scheduled()['source']['url'],text='Codex will reset quota tomorrow.');state['posts']={original['id']:original};state['reset_site']=cache
    snap,_=c._snapshot(state,config(),now,dict(account_present=True,plan='plus'))
    event=view.nearest_event(snap,now)
    assert event and view.display_lines(event)==('预计','12-03 16:00 重置')
    assert event['expires_at']<=SECOND+48*3600
    assert len(site.merge([event],cache,now))==1


def test_site_failure_or_absence_is_not_withdrawal():
    now=SECOND+10;cache=site.collect({},now,requester=lambda p:body(scheduled=scheduled()))
    def fail(path):raise TimeoutError()
    failed=site.collect(cache,now+60,requester=fail)
    absent=site.collect(cache,now+60,requester=lambda p:body())
    assert failed['items']==absent['items']==cache['items']
    assert failed['last_success_at']==now and failed['last_error']=='timeout'
    assert site.revisions(failed,SECOND+49*3600)[0]['status']=='expired'


def test_api_unverified_observation_not_promoted_and_missing_time_not_fabricated():
    value=scheduled();value['source']={'type':'observed'}
    assert site.collect({},SECOND,requester=lambda p:body(scheduled=value))['last_result']=='failed'
    value=scheduled();value['scheduled_for']=None
    row=site.revisions(site.collect({},SECOND,requester=lambda p:body(scheduled=value)),SECOND+1)[0]
    assert row['target_at'] is None and row['time_type']=='unknown'


def test_site_adoption_preserves_round_identity_and_business_scope():
    now=SECOND+60;value=scheduled();value['text']='ChatGPT Business teams will receive a reset tomorrow.'
    cache=site.collect({},now,requester=lambda p:body(scheduled=value))
    old=site.revisions(cache,now)[0]
    old.update(event_id='original:round',plans=['business'],excluded_plans=['plus'],target_at=None)
    merged=site.merge([old],cache,now)
    assert len(merged)==1 and merged[0]['event_id']=='original:round'
    assert merged[0]['plans']==['business'] and merged[0]['excluded_plans']==['plus']
    assert not parser.select_events(merged,now=now,plan='plus')


def test_site_scheduled_phase_updates_future_but_preserves_completed_round():
    now=SECOND+60;value=scheduled();value['id']=posts()[1]['id'];value['source']['url']=posts()[1]['url']
    cache=site.collect({},now,requester=lambda p:body(scheduled=value))
    rows=life.literal_rounds(posts()[1],now)
    merged=site.merge(rows,cache,now)
    assert len(merged)==2 and {r['event_id'] for r in merged}=={r['event_id'] for r in rows}
    assert sum(r['status']=='fulfilled' for r in merged)==1
    future=next(r for r in merged if r['status']=='pending')
    assert future['adopted_source']=='ai_resets_shared_api' and future['target_at'] is not None


def test_site_daily_check_is_independent_of_primary_auth_block(tmp_path,monkeypatch):
    from core import state_store,gmail_service,host_network,desktop_service
    cfg=config();cfg['reset_site_enabled']=True
    current=SECOND+5*3600;state=c._default(cfg);state.update(auth_blocked=True,next_allowed_at=current+86400)
    monkeypatch.setattr(c,'STATE_FILE',tmp_path/'public.json')
    monkeypatch.setattr(analysis,'STATE_FILE',tmp_path/'analysis.json')
    monkeypatch.setattr(gmail_service,'STATE_FILE',tmp_path/'gmail.json')
    monkeypatch.setattr(host_network,'snapshot',lambda **kw:{'offline':False})
    monkeypatch.setattr(c,'_config',lambda:{'codex_announcements':cfg})
    state_store.write_json(c.STATE_FILE,state);calls=[]
    def fetch(path,timeout=8):calls.append(path);return body(scheduled=scheduled())
    monkeypatch.setattr(site,'fetch',fetch)
    desktop_service.gate.resume()
    config_full={'codex_announcements':cfg,'panel_display':{},'device_policy':{}}
    def no_primary(*args):raise AssertionError('primary auth backoff must hold')
    c.tick(now=current,config=config_full,context={'account_present':True,'plan':'plus','remaining':50},requester=no_primary)
    assert calls==['status'] and c._state(cfg)['reset_site']['last_result']=='current'
    c.tick(now=current+120,config=config_full,context={'account_present':True,'plan':'plus','remaining':50},requester=no_primary)
    assert calls==['status']


def test_site_prediction_beats_local_inference_but_requires_original_anchor():
    now=SECOND+3600;item=scheduled()
    cache=site.collect({},now,requester=lambda p:body(scheduled=item))
    old=site.revisions(cache,now)[0];old.pop('adopted_source');old['target_at']=SECOND+4000
    watch={'level':'elevated','forecast_window':'2026-12-03T08:00:00Z','observed_at':'2026-12-02T05:44:12Z',
           'expires_at':'2026-12-03T12:44:12Z','source':item['source']}
    predicted=site.merge_prediction([old],watch,now)[0]
    assert predicted['target_at']==1796284800 and predicted['confidence']=='tentative' and predicted['delivery_state']=='possible'
    assert predicted['published_at']==old['published_at']
    assert site.merge_prediction([],watch,now)==[]
    ambiguous=dict(watch,forecast_window='tomorrow afternoon')
    assert site.merge_prediction([old],ambiguous,now)[0]['target_at'] is None
    assert site.merge_prediction([dict(old,adopted_source='ai_resets_shared_api')],watch,now)[0]['confidence']=='explicit'


def test_native_target_after_local_cutoff_keeps_known_time_until_48h(binaries,graphics,tmp_path,monkeypatch):
    from test_codex_forecast_native_v2 import run
    from test_news_forecast_footer import paint
    from test_codex_announcement_views import document
    monkeypatch.setattr(analysis,'STATE_FILE',tmp_path/'analysis')
    value=scheduled();value['scheduled_for']='2026-12-05T08:00:00Z'
    now=SECOND+5*3600;cache=site.collect({},now,requester=lambda p:body(scheduled=value))
    state=c._default(config());state['reset_site']=cache
    snap,_=c._snapshot(state,config(),now,dict(account_present=True,plan='plus'))
    event=view.nearest_event(snap,now)
    assert event and event['target_at']>event['expires_at']==SECOND+48*3600
    for clock,expected in [(now,True),(event['expires_at'],False)]:
        assert run(binaries[0],{'now':clock,'announcements':snap})['enabled']==expected
        assert bool(run(binaries[1],{'now':clock,'ai':{'announcements':snap},'inspect_selected':True})['selected'])==expected
        doc=document();doc['screen']['pages']['ai']['announcements']=snap
        paint(graphics,doc,clock,page=0);paint(graphics,doc,clock,page=1)


def test_complete_site_fact_retires_model_job_without_paid_key_or_budget_reset(tmp_path,monkeypatch):
    from core import state_store
    cfg=config();cfg['analysis_enabled']=True;now=SECOND+60
    value=scheduled();original=dict(posts()[1],id=value['id'],url=value['source']['url'],text='Codex will reset quota tomorrow.')
    monkeypatch.setattr(analysis,'STATE_FILE',tmp_path/'analysis.json')
    analysis.enqueue({original['id']:original},cfg,now)
    before=analysis._state();budget=copy.deepcopy(before['budgets'])
    state={'reset_site':site.collect({},now,requester=lambda p:body(scheduled=value))}
    def forbidden():raise AssertionError('verified source must not need model key')
    monkeypatch.setattr(analysis,'_key',forbidden)
    result=analysis.process_one(c._analysis_config(state,cfg,now),now)
    after=analysis._state()
    assert not after['queue'] and after['budgets']==budget
    assert after['source_coverage'][-1]['paid_sends']==0
