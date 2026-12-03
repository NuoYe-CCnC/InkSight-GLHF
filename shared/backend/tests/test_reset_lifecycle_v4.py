"""Actual December posts, replayed through parse, selection and wire projection."""
import copy
from core import codex_announcements as c, codex_announcement_parser as p
from core import codex_announcement_view as v, codex_announcement_analysis as a
from core import codex_announcement_schedule as policy, codex_public_events as public
from core import codex_event_lifecycle as life, codex_announcement_time as timing
from core import codex_announcement_jobs as jobs

FIRST=1796105630
SECOND=1796186652

def posts():
    return [dict(id=ident,text=text,published_at=stamp,parent_id=None,text_complete=True,
        author='thsottiaux',author_id='1953337039510003712',url='https://x.com/thsottiaux/status/'+ident)
        for ident,stamp,text in [
            ('2127647342405054646',FIRST,"Global reset tomorrow around 4pm PST. We're so back"),
            ('2127987172976529572',SECOND,'Took a while longer to propagate, but all done. Tomorrow, we reset again. Will just say that it will by by EOD and not a specific time to give a little more flexibility.')]]


def config():
    cfg=copy.deepcopy(policy.DEFAULTS);cfg.update(enabled=True,authors=[copy.deepcopy(public.DEFAULT_AUTHORS[0])])
    return cfg


def test_actual_posts_split_completion_and_future_without_timezone_borrowing(tmp_path,monkeypatch):
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'missing')
    now=SECOND+26*3600
    cfg=config();state=c._default(cfg);state['posts']={r['id']:r for r in posts()}
    rows,_=c._revisions(state,cfg,now,{'plan':'plus'})
    mixed=[r for r in rows if r['post_id']==posts()[1]['id']]
    unique={r['event_id']:r for r in mixed}
    assert len(unique)==2
    done=next(r for r in unique.values() if r['status']=='fulfilled')
    future=next(r for r in unique.values() if r['status']=='pending')
    assert done['event_id']!=future['event_id'] and done['event_phase']=='fulfilled'
    assert future['event_phase']=='future' and future['target_at'] is None
    assert future['source_time_zone'] is None and future['timezone_basis']=='not_stated'
    assert 'Tomorrow' in future['field_sources']['status']['quote']
    assert 'all done' not in future['field_sources']['status']['quote']
    snap,_=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus',plan_valid_until=now+86400))
    assert snap['schema_version']==4 and snap['selected_event']['event_id']==future['event_id']
    assert v.display_lines(v.nearest_event(snap,now))==('预计重置','时间待定')
    assert v.news_footer_text(snap,now)=='Codex 预计重置 · 时间待定'
    assert not v.nearest_event(snap,future['expires_at'])
    assert c._snapshot(state,cfg,future['expires_at'],dict(account_present=True,plan='plus'))[0]['selected_event'] is None


def test_around_is_expected_not_receipt_and_does_not_expire_at_target():
    row=life.literal_rounds(posts()[0],FIRST+60)[0]
    assert row['target_at']==1796169600 and row['expires_at']==1796169600+6*3600
    later=life.literal_rounds(posts()[0],row['target_at']+1)[0]
    assert later['status']=='pending' and later['completion_state']=='not_confirmed'
    assert later['revision']==row['revision']
    assert life.literal_rounds(posts()[0],row['expires_at'])[0]['status']=='expired'


def test_eod_literal_zone_or_verified_context_only():
    text='Tomorrow, we reset again by EOD'
    assert timing.parse_time(text,SECOND)['target_at'] is None
    explicit=timing.parse_time(text+' PST',SECOND)
    assert explicit['target_at']==1796284800 and explicit['time_relation']=='before'
    parent=dict(text='Codex reset tomorrow PST',published_at=SECOND-60)
    assert timing.parse_time(text,SECOND,parents=[parent])['target_at']==1796284800
    # Public round classifier does not let an ordinary adjacent/reply parent
    # claim to be the same semantic round.
    row=life.literal_rounds(posts()[1],SECOND+60,parents=[parent])[-1]
    assert row['target_at'] is None


def test_repeat_collection_does_not_extend_retention_or_paid_budget():
    post=posts()[1];row=life.literal_rounds(post,SECOND+60)[-1]
    again=life.literal_rounds(dict(post,first_seen_at=SECOND+500,last_seen_at=SECOND+3600),SECOND+3600)[-1]
    assert row['expires_at']==again['expires_at']<=SECOND+54*3600
    assert row['revision']==again['revision']
    state={'queue':[],'processed':{},'revisions':[],'analysis_jobs_version':2,'budgets':{}}
    jobs.enqueue(state,{post['id']:post},config(),SECOND+60)
    assert len(state['budgets'])==1
    budget=next(iter(state['budgets'].values()));budget['paid_send_count']=3
    jobs.enqueue(state,{post['id']:dict(post,last_seen_at=SECOND+300)},config(),SECOND+300)
    assert len(state['queue'])==1 and budget['paid_send_count']==3


def test_untrusted_quoted_negative_or_request_not_literal_plan():
    source=posts()[1]
    for change in [dict(author='other'),dict(author_id='123456'),dict(text='Please '+source['text']),dict(text='He said "'+source['text']+'"'),dict(text='Not '+source['text']),dict(text_complete=False)]:
        assert not life.literal_rounds(dict(source,**change),SECOND+1)


def test_legacy_capability_preserves_its_bounded_expiry(tmp_path,monkeypatch):
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'missing');now=SECOND+26*3600;cfg=config()
    state=c._default(cfg);state['posts']={r['id']:r for r in posts()}
    snap,_=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))
    assert v.nearest_event(snap,now)
    for cap in (2,3):
        old=public.for_capability(snap,cap)
        assert old['schema_version']==cap
        assert not v.nearest_event(old,now)


def test_unknown_plan_extra_checks_bounded_across_restart():
    from core import codex_event_followup as f
    cfg=config();post=posts()[1];row=life.literal_rounds(post,SECOND+60)[-1];state={}
    f.prepare(state,[row],cfg,SECOND+60)
    assert len(state['event_check_plans'])==2
    f.reserve(state,SECOND+25*3600,extra=True)
    count=sum(bool(r.get('attempted_at')) for r in state['event_check_plans'].values())
    assert count==1
    reloaded=copy.deepcopy(state)
    f.prepare(reloaded,[life.literal_rounds(post,SECOND+27*3600)[-1]],cfg,SECOND+27*3600)
    assert len(reloaded['event_check_plans'])==2
    f.reserve(reloaded,row['expires_at']+1,extra=True)
    f.prepare(reloaded,[life.literal_rounds(post,row['expires_at']+2)[-1]],cfg,row['expires_at']+2)
    assert len(reloaded['event_check_plans'])==2
    assert all(r.get('attempted_at') for r in reloaded['event_check_plans'].values())


def test_new_round_selected_while_older_approximation_still_retained(tmp_path,monkeypatch):
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'missing');cfg=config();now=SECOND+60
    state=c._default(cfg);state['posts']={r['id']:r for r in posts()}
    snap,_=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))
    assert snap['selected_event']['post_id']==posts()[1]['id']
    assert snap['selected_event']['target_at'] is None


from test_codex_forecast_native_v2 import binaries,run
from test_news_forecast_footer import graphics,paint
from test_codex_announcement_views import document
from test_reset_forecast_native_v3 import assert_approved_bar


def test_v4_real_menu_cpp_two_pages_and_safe_expiry(binaries,graphics,tmp_path,monkeypatch):
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'missing');cfg=config();now=SECOND+26*3600
    state=c._default(cfg);state['posts']={r['id']:r for r in posts()}
    snap,_=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))
    doc=document();doc['ts']=now;doc['screen']['pages']['ai']['announcements']=snap
    event=snap['selected_event']
    for clock in (now,event['expires_at']):
        wanted=v.nearest_event(snap,clock)
        menu=run(binaries[0],dict(now=clock,announcements=snap))
        fw=run(binaries[1],dict(now=clock,ai={'announcements':snap},inspect_selected=True,inspect_footer=True))
        assert menu['label']==('37%*' if wanted else '37%')
        assert menu['opened']==([event['canonical_source_url']] if wanted else [])
        assert fw['selected']==wanted
        assert fw['footer']==(v.news_footer_text(snap,clock) or '')
        ai=paint(graphics,doc,clock,page=0);assert_approved_bar(ai,doc)
        paint(graphics,doc,clock,page=1)
    for fields in ({'retention_version':True},{'display_until':event['expires_at']+1}, {'expires_at':SECOND+73*3600,'valid_until':SECOND+73*3600,'display_until':SECOND+73*3600}):
        bad=copy.deepcopy(snap);bad['selected_event'].update(fields);bad[event['kind']]=copy.deepcopy(bad['selected_event'])
        assert not v.nearest_event(bad,now)
        assert not run(binaries[0],dict(now=now,announcements=bad))['enabled']
        assert run(binaries[1],dict(now=now,ai={'announcements':bad},inspect_selected=True))['selected'] is None


def test_verified_completion_or_retraction_only_closes_that_round():
    source=posts()[1];now=SECOND+3600
    for text,status in [('Next reset completed.','fulfilled'),('Next reset cancelled.','retracted')]:
        reply=dict(source,id='2128999999999999999',url='https://x.com/thsottiaux/status/2128999999999999999',text=text,published_at=now,parent_id=source['id'])
        rows,_=p.parse_posts([source,reply],now=now+1)
        assert not p.select_events(rows,now=now+1,plan='plus')
        assert any(r['status']==status and r['event_id'].endswith(':next_reset') for r in rows)
        separate=dict(source,id='2129888888888888888',url='https://x.com/thsottiaux/status/2129888888888888888',published_at=now+60)
        rows,_=p.parse_posts([source,reply,separate],now=now+61)
        assert p.select_events(rows,now=now+61,plan='plus')['reset_unspecified']['post_id']==separate['id']


def test_actual_post_overview_does_not_call_next_expired_round_completed(tmp_path,monkeypatch):
    from core import runtime_overview
    monkeypatch.setattr(a,'STATE_FILE',tmp_path/'missing');cfg=config();state=c._default(cfg)
    state['posts']={r['id']:r for r in posts()};now=SECOND+60
    until=life.literal_rounds(posts()[1],now)[-1]['expires_at']
    for clock,wanted in [(now,'active'),(until,'display_ended_unconfirmed')]:
        processing=c.processing_explanation(state,cfg,clock,{'plan':'plus'})
        assert processing[0]['outcome']==wanted
        if clock==until:
            out=runtime_overview.announcement_projection(dict(enabled=True,state='current',processing=processing))
            assert out['result']=='display_ended_unconfirmed'
