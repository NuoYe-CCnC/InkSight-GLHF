"""Same v3 event through production Python, C++ pixels and real NSMenu actions."""
import copy
from pathlib import Path
import json
import pytest
from core import codex_announcements as c, codex_announcement_schedule as policy
from core import codex_announcement_view as view,activity_signals
from test_reset_forecast_v3 import historical,at
from test_codex_forecast_native_v2 import binaries,run
from test_news_forecast_footer import graphics,paint
from test_codex_announcement_views import document


def snapshot(phase):
    cfg=copy.deepcopy(policy.DEFAULTS);rows=historical();clock=at('2026-11-11T16:45')
    if phase=='rolling':clock=rows[2]['published_at']+60
    else:rows=rows[:2]
    state=c._default(cfg);state['posts']={r['id']:r for r in rows}
    result,_=c._snapshot(state,cfg,clock,dict(account_present=True,plan='plus',plan_valid_until=clock+86400))
    if phase=='expected':
        e=result['selected_event'];e.update(confidence='explicit',delivery_state='expected',time_type='exact',target_at=clock+3600,
            time_relation='before',expires_at=clock+3600,valid_until=clock+3600);result[e['kind']]=copy.deepcopy(e)
    if phase=='window':
        e=result['selected_event'];e.update(confidence='explicit',delivery_state='expected',time_type='window',target_at=None,
            range_start_at=clock+600,range_end_at=clock+3600,time_relation='at',expires_at=clock+3600,valid_until=clock+3600)
        result[e['kind']]=copy.deepcopy(e)
    return result,clock


@pytest.mark.parametrize('phase',['possible','expected','rolling','window'])
def test_both_pages_pixels_and_right_alignment(graphics,phase):
    snap,clock=snapshot(phase);doc=document();doc['ts']=clock;ai=doc['screen']['pages']['ai'];ai['announcements']=snap
    event=snap['selected_event'];plain=copy.deepcopy(doc);plain['screen']['pages']['ai'].pop('announcements')
    panel=paint(graphics,doc,clock,page=0)
    labels=[o for o in panel.ops if o.get('baseline') in {225,256} and o['text'] in view.display_lines(event) and o['ink'][1]==461]
    assert len(labels)==2 and all(o['ink'][1]==461 for o in labels)
    assert {o['baseline'] for o in labels}=={225,256}
    assert all(o['ink'][0]>=24+panel.ink_width(graphics[1]['reg24'],'7 日窗口')+16 for o in labels)
    assert_approved_bar(panel,doc)
    news=paint(graphics,doc,clock,page=1);base=paint(graphics,plain,clock,page=1)
    assert news.fb[:42800]==base.fb[:42800]
    footer=[o for o in news.ops if o.get('baseline')==461];left,right=footer[-2:]
    assert right['text']==view.news_footer_text(snap,clock) and right['ink'][0]-left['ink'][1]>=16
    assert paint(graphics,doc,event['valid_until'],page=0).fb==paint(graphics,plain,event['valid_until'],page=0).fb


@pytest.mark.parametrize('phase',['possible','expected','rolling','window'])
def test_real_is_star_opens_only_revalidated_primary_original(binaries,phase):
    snap,clock=snapshot(phase);event=snap['selected_event']
    menu=run(binaries[0],dict(now=clock,announcements=snap))
    assert menu['enabled'] and menu['label']=='37%*' and menu['opened']==[event['canonical_source_url']]
    assert ('可能' if phase=='possible' else '正在' if phase=='rolling' else '预计') in menu['detail']
    expired=run(binaries[0],dict(now=event['valid_until'],announcements=snap))
    assert not expired['enabled'] and expired['label']=='37%' and expired['opened']==[]
    firmware=run(binaries[1],dict(now=clock,ai={'announcements':snap},inspect_selected=True,inspect_footer=True))
    assert firmware['selected']==event and firmware['footer']==view.news_footer_text(snap,clock)


def test_phase_changes_only_visual_keys_without_forcing_activity():
    snap,clock=snapshot('possible');ai=document()['screen']['pages']['ai'];ai['announcements']=snap
    original=copy.deepcopy(ai);key=activity_signals.ai_visual_key(ai,now=clock)
    for e in [snap['selected_event'],snap['reset_grant']]:e.update(delivery_state='rolling',confidence='explicit')
    assert activity_signals.activity_key(ai)==activity_signals.activity_key(original)
    assert activity_signals.ai_visual_key(ai,now=clock)!=key


def test_safe_old_firmware_projection_matches_both_pixel_paths(graphics):
    from core.codex_public_events import for_capability
    snap,clock=snapshot('expected');doc=document();doc['screen']['pages']['ai']['announcements']=for_capability(snap,2)
    panel=paint(graphics,doc,clock,page=0)
    assert any(op['text']=='预计' and op['baseline']==225 for op in panel.ops)
    assert not any(op.get('baseline')==277 for op in panel.ops)


def test_projection_revision_changes_transport_not_pixels(monkeypatch):
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
    import cloud_publish
    from core import codex_event_receipts
    snap,clock=snapshot('possible');doc=document();doc['screen']['pages']['ai']['announcements']=snap
    monkeypatch.setattr(cloud_publish.time,'time',lambda:clock)
    monkeypatch.setattr(codex_event_receipts,'capability',lambda mac:3)
    first=cloud_publish.adapt_device_document(doc,'001122334455')
    altered=copy.deepcopy(doc)
    for key in ['selected_event','reset_grant']:altered['screen']['pages']['ai']['announcements'][key]['revision']='e'*24
    second=cloud_publish.adapt_device_document(altered,'001122334455')
    assert first['screen']['payload_id']==second['screen']['payload_id']
    assert first['screen']['publish_id']!=second['screen']['publish_id']


def assert_approved_bar(panel,doc):
    # Independent approved geometry, not derived from renderer constants.
    used=doc['screen']['pages']['ai'].get('codex_7d_used')
    remaining=100-float(used) if isinstance(used,(int,float)) and 0<=used<=100 else 0
    fill=int(433*remaining/100)
    for y in range(270,296):
        for x in range(24,461):
            black=not bool(panel.fb[y*100+x//8] & (0x80>>(x%8)))
            expected=y<272 or y>=294 or x<26 or x>=459 or x<26+fill
            assert black==expected,(x,y,fill)


@pytest.mark.parametrize('remaining',[0,48,100,None])
@pytest.mark.parametrize('phase',['none','possible','expected','rolling','window','long_range','v2'])
def test_approved_full_bar_and_optional_account_avoidance(graphics,phase,remaining):
    snap,clock=snapshot('window' if phase=='long_range' else 'expected' if phase in {'none','v2'} else phase)
    doc=document();doc['ts']=clock;ai=doc['screen']['pages']['ai'];ai['codex_7d_used']=None if remaining is None else 100-remaining
    if phase=='long_range':
        for event in (snap['selected_event'],snap[snap['selected_event']['kind']]):
            event.update(range_end_at=clock+13*86400,expires_at=clock+13*86400,valid_until=clock+13*86400)
    if phase=='v2':
        from core.codex_public_events import for_capability
        snap=for_capability(snap,2)
    if phase!='none':ai['announcements']=snap
    doc['screen']['display_preferences'].update(show_openai_api_info=True,show_codex_credits=True)
    ai.update(openai_api_manual_balance=20,codex_credit_balance=100)
    panel=paint(graphics,doc,clock,page=0);assert_approved_bar(panel,doc)
    plain=copy.deepcopy(doc);plain['screen']['pages']['ai'].pop('announcements',None)
    assert_approved_bar(paint(graphics,plain,clock,page=0),plain)
    # All changed geometry is confined above the approved progress region;
    # the used/reset row and the rest of the AI layout retain their pixels.
    texts=[o['text'] for o in panel.ops]
    if phase!='none':
        assert not any(t.startswith(('API','点数余额')) for t in texts)
        expiry=snap['selected_event']['valid_until']
        assert paint(graphics,doc,expiry,page=0).fb==paint(graphics,plain,expiry,page=0).fb
        assert doc['screen']['display_preferences']['show_openai_api_info'] is True
        assert doc['screen']['display_preferences']['show_codex_credits'] is True
    else:
        assert any(t.startswith('API') for t in texts) and '点数余额' in texts
    news=paint(graphics,doc,clock,page=1);base=paint(graphics,plain,clock,page=1)
    assert news.fb[:42800]==base.fb[:42800]
