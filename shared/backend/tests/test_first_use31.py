import copy
from core import first_use as f
from test_firmware_setup_api import app,enter,run


def inputs():
    config=dict(secret_status={},draft=None,degraded=False)
    runtime=dict(service=dict(paused=False),device=dict(devices=[]))
    firmware=dict(preflight=dict(checks={}),history={})
    return config,runtime,firmware


def test_blank_first_use_has_explicit_actions_and_never_seeds_credentials():
    c,r,fw=inputs();before=copy.deepcopy((c,r,fw));out=f.project(c,r,fw)
    assert out['mode']=='new' and not out['all_required_complete']
    assert (c,r,fw)==before and not out['calls_paid_model'] and not out['writes_device']
    rows={r['id']:r for r in out['steps']}
    assert rows['backend']['state']=='complete' and rows['configuration']['state']=='needed'
    assert rows['optional']['state']=='optional' and '每日寄语' in rows['optional']['note']
    assert all(r['page'] in {'overview','settings','maintenance','accounts'} for r in out['steps'])


def test_existing_config_and_failed_new_task_cannot_be_hidden_by_old_success():
    c,r,fw=inputs();c['secret_status']={k:{'configured':True} for k in ['wifi_networks','cloud_base_url','cloud_user','cloud_password']}
    r['device']['devices']=[dict(build_id='old',contact_at=100,fetch_at=90)]
    fw['history']=dict(builds=[dict(status='failed'),dict(status='completed')],flashes=[dict(status='network_timeout',verified_at=200,build_id='new')])
    out=f.project(c,r,fw,bound=True,usb_available=False);rows={r['id']:r for r in out['steps']}
    assert out['mode']=='existing' and rows['configuration']['state']=='complete'
    assert rows['device']['state']=='attention' and rows['build']['state']=='attention'
    assert rows['network']['state']=='needed' and rows['display']['state']=='needed'
    c['draft']={};assert f.project(c,r,fw)['steps'][1]['state']=='attention'


def test_matching_receipt_does_not_stand_in_for_physical_screen():
    c,r,fw=inputs();fw['history']['flashes']=[dict(status='completed',verified_at=200,build_id='new')]
    r['device']['devices']=[dict(build_id='new',contact_at=250,fetch_at=240)]
    rows={r['id']:r for r in f.project(c,r,fw)['steps']}
    assert rows['network']['state']=='complete' and rows['display']['state']=='needed'
    fw['history']['flashes'][0]['physical_display_confirmed']=True
    assert {r['id']:r for r in f.project(c,r,fw)['steps']}['display']['state']=='complete'


def test_first_use_endpoint_requires_local_session_and_is_read_only(app,monkeypatch):
    monkeypatch.setattr(f,'snapshot',lambda:{'writes_device':False,'calls_paid_model':False,'steps':[]})
    async def scenario(client):
        assert (await client.get('/api/local-console/first-use')).status_code==401
        await enter(client)
        out=await client.get('/api/local-console/first-use');assert out.status_code==200
        assert not out.json()['first_use']['writes_device']
    run(app,scenario)


def test_every_step_navigates_to_an_existing_control_on_the_correct_page():
    from html.parser import HTMLParser
    from pathlib import Path
    class Index(HTMLParser):
        def __init__(self):super().__init__();self.stack=[];self.controls={}
        def handle_starttag(self,tag,attrs):
            a=dict(attrs);page=a.get('data-page-panel') or (self.stack[-1][1] if self.stack else None)
            if a.get('id'):self.controls[a['id']]=page
            if tag not in {'input','img','link','meta','br','hr'}:self.stack.append((tag,page))
        def handle_endtag(self,tag):
            for i in range(len(self.stack)-1,-1,-1):
                if self.stack[i][0]==tag:self.stack=self.stack[:i];break
    index=Index();index.feed((Path(__file__).resolve().parents[1]/'static/manager/index.html').read_text())
    for row in f.project(*inputs())['steps']:
        assert row['target'] in index.controls,row
        assert index.controls[row['target']]==row['page'],row


def test_old_fetch_cannot_be_promoted_by_a_newer_usb_contact():
    c,r,fw=inputs();fw['history']['flashes']=[dict(status='completed',verified_at=200,build_id='same')]
    r['device']['devices']=[dict(build_id='same',contact_at=250,fetch_at=100)]
    assert {r['id']:r for r in f.project(c,r,fw)['steps']}['network']['state']=='needed'
