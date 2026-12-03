import copy
from core import codex_reset_observations as o,codex_announcements as c,codex_announcement_analysis as a
from test_reset_lifecycle_v4 import posts,config,SECOND
from core import codex_event_lifecycle as life,codex_announcement_parser as parser,state_store


def test_four_fact_types_remain_separate_and_user_confirmation_closes_only_current_account(tmp_path,monkeypatch):
    monkeypatch.setattr(o,'STATE_FILE',tmp_path/'private.json');monkeypatch.setattr(a,'STATE_FILE',tmp_path/'analysis.json')
    monkeypatch.setattr(o,'sample',lambda now:{})
    from core import desktop_quota
    monkeypatch.setattr(desktop_quota,'account_key',lambda:'account-A')
    now=SECOND+26*3600;cfg=config();state=c._default(cfg);state['posts']={p['id']:p for p in posts()}
    event=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))[0]['selected_event']
    for remaining,stamp,window in [(30,now,now+10000),(90,now+60,now+20000)]:
        o.observe([event],dict(identity='account-A',stamp=stamp,count=2,valid=True,quota_valid=True,remaining=remaining,window=window,plan='plus'),stamp)
    observation=o.snapshot(now+60)
    assert observation['quota_observations'][0]['causality']=='not_attributed'
    assert observation['quota_observations'][0]['context']=='window_or_plan_changed'
    assert c._snapshot(state,cfg,now+60,dict(account_present=True,plan='plus'))[0]['selected_event']
    assert not o.user_confirmed(event)
    o.confirm_user(event,now+100,identity='account-A')
    assert o.user_confirmed(event,'account-A') and not o.user_confirmed(event,'account-B')
    assert c._snapshot(state,cfg,now+101,dict(account_present=True,plan='plus'))[0]['selected_event'] is None
    next_round=dict(event,event_id=event['event_id']+'-new',published_at=now+50)
    assert not o.user_confirmed(next_round,'account-A')
    assert not o.user_confirmed(dict(event,revision='f'*24),'account-A')
    assert not o.user_confirmed(dict(event,published_at=event['published_at']+1),'account-A')
    assert state['posts'][posts()[1]['id']]['text']==posts()[1]['text']


def test_ambiguous_or_previous_completion_cannot_close_next_round():
    original=posts()[1];now=SECOND+3600
    for text in ['All done.','Previous reset completed.']:
        reply=dict(original,id='2128999999999999999',text=text,published_at=now,parent_id=original['id'],url='https://x.com/thsottiaux/status/2128999999999999999')
        rows,_=parser.parse_posts([original,reply],now=now+1)
        assert parser.select_events(rows,now=now+1,plan='plus')['reset_unspecified']['semantic_id']=='next_reset'
        if text=='All done.':assert any(r.get('status')=='uncertain' and r.get('time_basis')=='round_reference_ambiguous' for r in rows)


def test_quota_observations_do_not_bridge_expiry_identity_or_out_of_order(tmp_path,monkeypatch):
    monkeypatch.setattr(o,'STATE_FILE',tmp_path/'private.json');now=SECOND+60;event=life.literal_rounds(posts()[1],now)[-1]
    def sample(at,remaining,identity='A',valid=True):return dict(identity=identity,stamp=at,count=None,valid=False,quota_valid=valid,remaining=remaining,window=now+3600,plan='plus')
    o.observe([event],sample(now,30),now)
    o.observe([event],sample(now-1,100),now)
    o.observe([event],sample(now+60,100,valid=False),now+60)
    o.observe([event],sample(now+120,100),now+120)
    assert not o.snapshot(now+120,identity='A')['quota_observations']
    o.observe([event],sample(now+180,100,identity='B'),now+180)
    assert not o.snapshot(now+180,identity='B')['quota_observations']


def test_confirming_one_live_round_does_not_hide_another(tmp_path,monkeypatch):
    monkeypatch.setattr(o,'STATE_FILE',tmp_path/'private.json');monkeypatch.setattr(a,'STATE_FILE',tmp_path/'analysis.json')
    from core import desktop_quota
    monkeypatch.setattr(desktop_quota,'account_key',lambda:'A')
    first=posts()[1];second=dict(first,id='2129988888888888888',published_at=SECOND+60,url='https://x.com/thsottiaux/status/2129988888888888888')
    cfg=config();state=c._default(cfg);state['posts']={r['id']:r for r in [first,second]};now=SECOND+120
    selected=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))[0]['selected_event']
    assert selected['post_id']==second['id']
    o.confirm_user(selected,now,identity='A')
    remaining=c._snapshot(state,cfg,now+1,dict(account_present=True,plan='plus'))[0]['selected_event']
    assert remaining['post_id']==first['id']


def test_private_observation_error_does_not_hide_valid_public_snapshot(monkeypatch):
    from core import desktop_quota
    monkeypatch.setattr(desktop_quota,'quota_snapshot_base',lambda now=None:dict(remaining_percent=50,reason=None))
    monkeypatch.setattr(c,'snapshot',lambda now=None:dict(enabled=True,selected_event=None))
    monkeypatch.setattr(o,'sample',lambda now:(_ for _ in ()).throw(ValueError('private sample unavailable')))
    monkeypatch.setattr(o,'snapshot',lambda now:dict(status='unavailable',observations=[]))
    result=desktop_quota.snapshot(now=SECOND)
    assert result['remaining_percent']==50 and result['announcements']['enabled']


def test_stale_confirmation_request_is_rejected_without_recording(tmp_path,monkeypatch):
    import pytest
    monkeypatch.setattr(o,'STATE_FILE',tmp_path/'private.json');monkeypatch.setattr(a,'STATE_FILE',tmp_path/'analysis.json')
    cfg=config();state=c._default(cfg);state['posts']={r['id']:r for r in posts()};now=SECOND+26*3600
    monkeypatch.setattr(c,'_config',lambda:dict(codex_announcements=cfg))
    monkeypatch.setattr(c,'_state',lambda config:state)
    selected=c._snapshot(state,cfg,now,dict(account_present=True,plan='plus'))[0]['selected_event']
    with pytest.raises(ValueError,match='event_changed_refresh_first'):
        c.confirm_received(selected['event_id'],now,expected_revision='f'*24)
    assert not (tmp_path/'private.json').exists()
