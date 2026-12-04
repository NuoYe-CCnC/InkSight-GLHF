"""Real scheduler/send and update migration paths; no provider/network calls."""
import copy, datetime as dt, importlib.util, json, socket, ssl, sys, zipfile
from pathlib import Path
from urllib.error import URLError
import pytest
from core import host_network as net, news_schedule as news, news_due_request as due
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'shared/tools'))
import app_update, app_data

@pytest.fixture
def offline(tmp_path,monkeypatch):
    monkeypatch.setattr(net,'FILE',tmp_path/'network.json')
    return net

def test_path_expiry_clock_jump_and_errors(offline):
    offline.report('unsatisfied',now=1000)
    assert offline.snapshot(now=1001)['offline']
    assert not offline.snapshot(now=1091)['offline']
    assert not offline.snapshot(now=999)['offline']
    assert offline.error_class(URLError(socket.gaierror(-2,'private value')))== 'dns'
    assert offline.error_class(ssl.SSLError('private endpoint'))=='tls'
    assert offline.error_class(URLError('private detail'))=='transport_unknown'
    assert offline.report([]) is False

def test_offline_schedule_defers_before_collect_or_budget(offline,monkeypatch,tmp_path):
    offline.report('unsatisfied')
    monkeypatch.setattr(news,'_STATE',tmp_path/'news.json')
    monkeypatch.setattr(news,'_config',lambda:{})
    monkeypatch.setattr(news,'_collect_if_due',lambda *_:pytest.fail('offline collect'))
    monkeypatch.setattr(news,'_run_one',lambda *_:pytest.fail('offline send'))
    result=news.tick(dt.datetime(2026,12,4,9))
    assert result['latest']['done']=='deferred:offline'
    assert news._load()['model_calls']=={}

def test_pending_due_request_reopens_same_identity(offline,monkeypatch,tmp_path):
    monkeypatch.setattr(due,'STATE_FILE',tmp_path/'due.json')
    value={'state':'due','inside_window':True,'issue_key':'2026-12-04|morning','model_calls':1}
    monkeypatch.setattr(news,'current_due_status',lambda *_:dict(value))
    calls=[]
    monkeypatch.setattr(news,'tick',lambda *_:calls.append(1) or {})
    clock=[1000];monkeypatch.setattr(due.time,'time',lambda:clock[0])
    assert due.check('news-20261204-morning')['action']=='pending'
    due.check('news-20261204-morning');assert len(calls)==1
    clock[0]=1061;due.check('news-20261204-morning');assert len(calls)==2
    value['state']='current';clock[0]=1122;due.check('news-20261204-morning')
    clock[0]=1200;assert due.check('news-20261204-morning')['deduped']

def test_completed_legacy_failure_rechecks_without_new_budget(offline,monkeypatch,tmp_path):
    monkeypatch.setattr(due,'STATE_FILE',tmp_path/'due.json')
    due.state_store.write_json(due.STATE_FILE,{'schema':1,'requests':{'news-20261204-morning':{'status':'done','at':1,'result':{'action':'not-updated'}}}})
    value={'state':'failed','inside_window':True,'model_calls':3,'max_model_calls':3}
    monkeypatch.setattr(news,'current_due_status',lambda *_:value)
    calls=[];monkeypatch.setattr(news,'tick',lambda *_:calls.append(1) or {})
    result=due.check('news-20261204-morning');assert calls==[1] and result['model_calls']==3

@pytest.mark.parametrize('name',['../escape','/absolute','InkSight.app/../x','InkSight.app\\evil'])
def test_update_zip_rejects_paths(tmp_path,name):
    p=tmp_path/'bad.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr(name,'bad')
    with pytest.raises(ValueError):app_update.validate_zip(p)

def test_update_zip_rejects_symlink_ancestor_and_escape(tmp_path):
    p=tmp_path/'bad.zip'
    with zipfile.ZipFile(p,'w') as z:
        info=zipfile.ZipInfo('InkSight.app/link');info.external_attr=(0o120777<<16);z.writestr(info,'../../outside')
    with pytest.raises(ValueError):app_update.validate_zip(p)

def template(path):
    (path/'shared/backend').mkdir(parents=True)
    (path/'.inksight-source-candidate').write_text('verified')
    (path/'shared/backend/.env.example').write_text('ADMIN_TOKEN=')
    cfg=path/'shared/config';cfg.mkdir()
    for name in ['inksight_config','inksight_secrets']:(cfg/(name+'.example.json')).write_text('{}')
    return path

def test_rollback_migrates_latest_data_not_old_state(tmp_path):
    root=tmp_path/'data';old=template(tmp_path/'old');new=template(tmp_path/'new')
    app_data.ensure_install(old,root,'v0.1.0-test.33')
    p=root/'versions/v0.1.0-test.33/source/shared/backend/state';p.mkdir();(p/'ledger.json').write_text('{"amount":1}')
    app_data.ensure_install(new,root,'v0.1.0-test.34')
    p=root/'versions/v0.1.0-test.34/source/shared/backend/state/ledger.json';p.write_text('{"amount":2}')
    app_update.migrate_latest(old,root,'v0.1.0-test.33')
    assert json.loads((root/'versions/v0.1.0-test.33/source/shared/backend/state/ledger.json').read_text())['amount']==2
    assert list((root/'versions').glob('.retained-*'))

def test_rollback_invalid_config_preserves_pointer(tmp_path,monkeypatch):
    root=tmp_path/'data';old=template(tmp_path/'old');new=template(tmp_path/'new')
    app_data.ensure_install(old,root,'v0.1.0-test.33');app_data.ensure_install(new,root,'v0.1.0-test.34')
    before=(root/'current.json').read_bytes()
    monkeypatch.setattr(app_data,'_validate_config',lambda _:(_ for _ in ()).throw(ValueError('incompatible')))
    with pytest.raises(ValueError):app_update.migrate_latest(old,root,'v0.1.0-test.33')
    assert (root/'current.json').read_bytes()==before
    assert (root/'versions/v0.1.0-test.33/source').exists()

from test_news_delivery_repair import env as news_env, transport as fake_transport

def test_exhausted_issue_real_free_recovery_once(news_env,monkeypatch,offline):
    rows,cfg,now=news_env;rows[0]['title']='OpenAI 发布 GPT-6 编程模型，支持代码生成'
    monkeypatch.setattr(news,'_config',lambda:cfg)
    state=news._load();key='2026-11-05|morning';state['model_calls']={key:3};state['done']={key:'skip:keep-old:final-validation'};news._save(state)
    calls=fake_transport(monkeypatch,[AssertionError('paid recovery forbidden')])
    result=news.tick(now+dt.timedelta(minutes=10))
    assert result['latest']['done']=='published' and not calls
    assert news._load()['model_calls'][key]==3
    body=news.brief._load_state()['current'];assert body['date']=='2026-11-05' and body['origin']=='local-fallback'
    news.tick(now+dt.timedelta(minutes=11));assert not calls

def test_invalid_free_recovery_preserves_old_date_and_budget(news_env,monkeypatch,offline):
    rows,cfg,now=news_env;monkeypatch.setattr(news,'_config',lambda:cfg)
    key='2026-11-05|morning';state=news._load();state['model_calls']={key:3};state['done']={key:'skip:max-model-calls'};news._save(state)
    old={'date':'2026-11-04','period':'evening','mode':'digest','text':'旧期内容','generated_at':1};news.brief._save_state({'current':old})
    calls=fake_transport(monkeypatch,[AssertionError('no paid calls')]);news.tick(now+dt.timedelta(minutes=10));news.tick(now+dt.timedelta(minutes=11))
    assert not calls and news.brief._load_state()['current']==old
    assert news._load()['source_recovery'][key]['state']=='no_eligible_sources'
    assert news._load()['model_calls'][key]==3

def test_update_apply_migrates_and_failure_restores_latest(tmp_path,monkeypatch):
    import shutil,subprocess
    home=tmp_path/'home';monkeypatch.setattr(Path,'home',lambda:home)
    installed=home/'Applications/InkSight.app';installed.mkdir(parents=True);(installed/'marker').write_text('old')
    data=home/'data';old=template(tmp_path/'old');new=template(tmp_path/'new');app_data.ensure_install(old,data,'v0.1.0-test.33')
    ledger=data/'versions/v0.1.0-test.33/source/shared/backend/state';ledger.mkdir();(ledger/'test.json').write_text('{"latest":3}')
    prepared=home/'updates/v0.1.0-test.34';candidate=prepared/'unpacked/InkSight.app';(candidate/'Contents/Resources').mkdir(parents=True);shutil.copytree(new,candidate/'Contents/Resources/InkSight-Source');(candidate/'marker').write_text('new')
    (prepared/'prepared.json').write_text(json.dumps({'version':'v0.1.0-test.34','executable_sha256':'proof'}))
    monkeypatch.setattr(app_update,'verify_app',lambda *_:{'executable_sha256':'proof'})
    def run(cmd,**kwargs):
        if cmd[0]=='/usr/bin/ditto':
            a,b=map(Path,cmd[1:3]);shutil.copytree(a,b) if a.is_dir() else shutil.copyfile(a,b)
        elif cmd[0]=='/usr/bin/defaults':Path(cmd[-1]).write_bytes(b'preferences')
        return subprocess.CompletedProcess(cmd,0)
    monkeypatch.setattr(app_update.subprocess,'run',run)
    replace=app_update.os.replace;failed=[False]
    def fail_swap(a,b):
        if Path(a).name=='.InkSight-update-staged.app' and not failed[0]:failed[0]=True;raise OSError('simulated replacement failure')
        return replace(a,b)
    monkeypatch.setattr(app_update.os,'replace',fail_swap)
    with pytest.raises(OSError):app_update.apply(prepared,data,installed)
    assert (installed/'marker').read_text()=='old'
    assert json.loads((data/'current.json').read_text())['version']=='v0.1.0-test.33'
    assert json.loads((ledger/'test.json').read_text())['latest']==3
    assert list((data/'update-backups').glob('*/current.json'))
    result=app_update.apply(prepared,data,installed)
    assert result['state']=='installed' and (installed/'marker').read_text()=='new'
    migrated=data/'versions/v0.1.0-test.34/source/shared/backend/state/test.json'
    assert json.loads(migrated.read_text())['latest']==3


def test_new_feedback_and_simulated_screenshot_are_in_source_archive():
    spec=importlib.util.spec_from_file_location('release34',ROOT/'shared/tools/release/build_candidate.py')
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    files={p.relative_to(ROOT).as_posix() for p in builder.collect(ROOT)}
    assert '.github/ISSUE_TEMPLATE/usage_help.yml' in files
    assert 'docs/screenshots/test34-manager-390-simulated.jpg' in files
