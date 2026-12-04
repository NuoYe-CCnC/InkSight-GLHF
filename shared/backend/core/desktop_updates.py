"""Explicit local update jobs. Fixed repository, version-only input, no auto-run."""
import importlib.util, json, os, re, shutil, subprocess, sys, threading, time
from pathlib import Path
from . import state_store
ROOT=Path(__file__).resolve().parents[3]
HOME=ROOT.parents[2]/'updates' if re.fullmatch(r'v0\.1\.0-test\.\d+',ROOT.parent.name) else ROOT/'.local/updates'
LOCK=threading.Lock()

def tool():
    path=ROOT/'shared/tools'
    if str(path) not in sys.path:sys.path.insert(0,str(path))
    import app_update
    return app_update

def status():
    row,error=state_store.read_json(HOME/'job.json')
    result=row if isinstance(row,dict) and not error else {'state':'idle'}
    applied,error=state_store.read_json(HOME/'last-apply.json')
    if not error and isinstance(applied,dict):
        if applied.get('at',0)>=result.get('at',0):result.update(state=applied.get('state'),version=applied.get('version'))
        result['last_apply']={k:applied.get(k) for k in ('state','version','latest_data_preserved','permission','error_class')}
    if result.get('state')=='installing' and type(result.get('helper_pid')) is int:
        try:os.kill(result['helper_pid'],0)
        except ProcessLookupError:result.update(state='failed',message='更新进程已结束但未确认成功；原备份保留，请核对当前版本后重试。')
    return result

def _save(**value):
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    state_store.write_json(HOME/'job.json',dict(at=time.time(),**value))

def start(action,version=None):
    if action not in {'check','prepare','apply'}:raise ValueError('unsupported action')
    if action!='check':tool().version(version)
    if status().get('state')=='installing':raise RuntimeError('安装任务正在退出与迁移，请稍候')
    if not LOCK.acquire(blocking=False):raise RuntimeError('已有更新任务进行中')
    if action=='apply':
        try:
            candidate=HOME/version/'unpacked/InkSight.app'
            proof=tool().verify_app(candidate,version)
            prepared=json.loads((HOME/version/'prepared.json').read_text())
            if proof['executable_sha256']!=prepared['executable_sha256']:raise ValueError('candidate changed')
            if ROOT.parent.name==version:raise ValueError('already active')
            _save(state='installing',version=version,action=action)
            runner=HOME/'trusted-local-runner';runner.mkdir(mode=0o700,exist_ok=True)
            for name in ('app_update.py','app_data.py'):shutil.copyfile(ROOT/'shared/tools'/name,runner/name)
            process=subprocess.Popen([str(candidate/'Contents/Resources/Python/bin/python3.11'),'-B',str(runner/'app_update.py'),'apply','--root',str(HOME),'--version',version,'--data-root',str(ROOT.parents[2])],start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
            _save(state='installing',version=version,action=action,helper_pid=process.pid)
            return {'state':'installing','normal_quit_requested':True}
        finally:LOCK.release()
    def work():
        try:
            _save(state='checking' if action=='check' else 'preparing',action=action,version=version)
            result=tool().releases() if action=='check' else tool().prepare(HOME,version)
            _save(action=action,**{**result,'state':'available' if action=='check' else 'prepared'})
        except Exception as error:_save(state='failed',action=action,error_class=type(error).__name__,message='未完成，现有 App 和数据保留；请检查网络或附件校验后重试。')
        finally:LOCK.release()
    threading.Thread(target=work,daemon=True).start()
    return {'state':'started'}
