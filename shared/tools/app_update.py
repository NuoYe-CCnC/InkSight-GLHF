#!/usr/bin/env python3
"""User-triggered, fixed-repository macOS update preparation and data-safe rollback.
No downloaded scripts are executed. Normal quit only; no automatic firmware write.
"""
from __future__ import annotations
import argparse, hashlib, json, os, plistlib, posixpath, re, shutil, stat, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path, PurePosixPath
import app_data
REPO='NuoYe-CCnC/InkSight-GLHF'
BASE='https://github.com/'+REPO
ASSET='InkSight-macOS-arm64.zip'
VERSION=re.compile(r'^v0\.1\.0-test\.(\d+)$')
MAX_ZIP=512*1024**2

def version(v):
    if not isinstance(v,str) or not VERSION.fullmatch(v):raise ValueError('invalid release version')
    return int(VERSION.fullmatch(v)[1])

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024**2),b''):h.update(b)
    return h.hexdigest()

def write(path,value):
    app_data._atomic_json(Path(path),value)

def fetch(url,limit):
    # Only caller-constructed GitHub paths; redirect targets are public GitHub asset hosts.
    request=urllib.request.Request(url,headers={'User-Agent':'InkSight-manual-update','Accept':'application/vnd.github+json'})
    import ssl, certifi
    with urllib.request.urlopen(request,timeout=30,context=ssl.create_default_context(cafile=certifi.where())) as r:
        from urllib.parse import urlsplit
        u=urlsplit(r.url)
        if u.scheme!='https' or u.hostname not in {'github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'}:raise ValueError('untrusted update redirect')
        raw=r.read(limit+1)
    if len(raw)>limit:raise ValueError('update asset too large')
    return raw

def releases():
    rows=json.loads(fetch('https://api.github.com/repos/'+REPO+'/releases?per_page=20',2*1024**2))
    valid=[r for r in rows if not r.get('draft') and VERSION.fullmatch(str(r.get('tag_name','')))]
    if not valid:raise ValueError('no supported public release')
    r=max(valid,key=lambda r:version(r['tag_name']));v=r['tag_name']
    if r.get('html_url')!=BASE+'/releases/tag/'+v:raise ValueError('release repository mismatch')
    return {'version':v,'release_url':r['html_url'],'prerelease':r.get('prerelease') is True,
            'app_update':'manual','firmware_update':'see_release_notes_and_device_capability','automatic':False}

def validate_zip(path):
    with zipfile.ZipFile(path) as z:
        names=set();total=0
        for info in z.infolist():
            name=info.filename;p=PurePosixPath(name)
            if any(ord(c)<32 for c in name) or str(p)!=name.rstrip('/') or '\\' in name or p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0]!='InkSight.app':raise ValueError('unsafe archive path')
            key=name.rstrip('/').casefold()
            if key in names:raise ValueError('duplicate archive entry')
            names.add(key);total+=info.file_size
            if len(names)>50000 or total>2*1024**3 or info.file_size>256*1024**2:raise ValueError('archive limits exceeded')
            if stat.S_ISLNK(info.external_attr>>16):
                if info.file_size>2048:raise ValueError('invalid symlink')
                target=z.read(info).decode('utf-8')
                normalized=posixpath.normpath(posixpath.join(posixpath.dirname(name),target))
                if target.startswith('/') or '\\' in target or not normalized.startswith('InkSight.app/'):raise ValueError('escaping symlink')
        # No files may be nested below a symlink, even if its target is internal.
        links={i.filename.rstrip('/').casefold() for i in z.infolist() if stat.S_ISLNK(i.external_attr>>16)}
        if any(any(parent.as_posix() in links for parent in PurePosixPath(n).parents) for n in names):raise ValueError('symlink archive ancestor')

def verify_app(app,v):
    subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(app)],check=True,capture_output=True)
    info=plistlib.loads((app/'Contents/Info.plist').read_bytes())
    if info.get('CFBundleIdentifier')!='cc.nuoye.inksight' or str(info.get('CFBundleVersion'))!=str(version(v)):raise ValueError('bundle identity/version mismatch')
    text=subprocess.run(['/usr/bin/codesign','-d','--verbose=4',str(app)],check=True,capture_output=True,text=True).stderr
    if 'Identifier=cc.nuoye.inksight' not in text:raise ValueError('signature identity mismatch')
    import platform
    required=tuple(int(x) for x in str(info.get('LSMinimumSystemVersion','0')).split('.'))
    actual=tuple(int(x) for x in platform.mac_ver()[0].split('.'))
    if platform.machine()!='arm64' or actual<required:raise ValueError('unsupported architecture/system version')
    source=app/'Contents/Resources/InkSight-Source'
    if not (source/'.inksight-source-candidate').is_file():raise ValueError('source candidate missing')
    return {'executable_sha256':sha(app/'Contents/MacOS/InkSight'),'ad_hoc_not_notarized':True}

def prepare(root,v):
    version(v);root=app_data._private_root(root)
    with app_data._lock(root):
        destination=root/v
        if destination.exists():raise ValueError('candidate already prepared; inspect existing state')
        stage=Path(tempfile.mkdtemp(prefix='.download-',dir=root))
        try:
            prefix=BASE+'/releases/download/'+v+'/'
            manifest=json.loads(fetch(prefix+'RELEASE-MANIFEST.json',1024**2))
            receipt=json.loads(fetch(prefix+ASSET+'.receipt.json',1024**2))
            if any(r.get('repository')!=BASE or r.get('version')!=v for r in (manifest,receipt)):raise ValueError('release provenance mismatch')
            if manifest.get('source_commit')!=receipt.get('source_commit') or manifest.get('source_tree')!=receipt.get('source_tree'):raise ValueError('source identity mismatch')
            digest=receipt.get('app_zip_sha256')
            if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('missing hash')
            rows=[r for r in manifest.get('assets',[]) if r.get('name')==ASSET]
            if len(rows)!=1 or rows[0].get('sha256')!=digest:raise ValueError('manifest hash mismatch')
            checksum=fetch(prefix+ASSET+'.sha256',4096).decode().split()
            if not checksum or checksum[0]!=digest:raise ValueError('checksum mismatch')
            archive=stage/ASSET;archive.write_bytes(fetch(prefix+ASSET,MAX_ZIP))
            if sha(archive)!=digest:raise ValueError('download hash mismatch')
            validate_zip(archive)
            subprocess.run(['/usr/bin/ditto','-x','-k',str(archive),str(stage/'unpacked')],check=True,capture_output=True,timeout=180)
            proof=verify_app(stage/'unpacked/InkSight.app',v)
            write(stage/'prepared.json',{'schema':1,'version':v,'source_commit':receipt['source_commit'],'zip_sha256':digest,'prepared_at':time.time(),**proof})
            os.replace(stage,destination)
            return {'state':'prepared','version':v,'signature_verified':True,'data_unchanged':True}
        finally:
            if stage.exists():shutil.rmtree(stage)

def migrate_latest(template,data_root,v):
    """Rollback stages *current* data into old code; never reuses old state.
    Compatibility validation failure leaves the current pointer unchanged.
    """
    root=app_data._private_root(data_root)
    old_target=root/'versions'/v
    displaced=None
    with app_data._lock(root):
        active=app_data._current(root)
        if active and active[0]==v:raise ValueError('already active')
        if old_target.exists():
            if old_target.is_symlink():raise ValueError('unsafe old runtime')
            displaced=root/'versions'/('.retained-'+v+'-'+str(time.time_ns()))
            os.replace(old_target,displaced)
    try:return app_data.ensure_install(template,root,v)
    except BaseException:
        if displaced and not old_target.exists():os.replace(displaced,old_target)
        raise

def apply(prepared,data_root,app_path):
    prepared=Path(prepared);data_root=Path(data_root);app_path=Path(app_path)
    if app_path!=Path.home()/'Applications/InkSight.app' or app_path.is_symlink():raise ValueError('unsupported install target')
    proof=json.loads((prepared/'prepared.json').read_text());v=proof['version'];version(v)
    candidate=prepared/'unpacked/InkSight.app';verified=verify_app(candidate,v)
    if verified['executable_sha256']!=proof['executable_sha256']:raise ValueError('candidate changed')
    if (prepared/'applied.json').exists():raise ValueError('update already applied')
    backup=data_root/'update-backups'/str(time.time_ns());backup.mkdir(parents=True,mode=0o700)
    # Ask the exact owned App to terminate normally. Never force-stop busy work.
    code='import AppKit; let a=NSRunningApplication.runningApplications(withBundleIdentifier:"cc.nuoye.inksight").filter{$0.bundleURL?.path==CommandLine.arguments[1]}; guard a.count==1 else{exit(2)}; print(a[0].terminate()); while !a[0].isTerminated {RunLoop.current.run(until:Date(timeIntervalSinceNow:0.2))}'
    subprocess.run(['/usr/bin/swift','-e',code,str(app_path)],check=True,capture_output=True,timeout=90)
    import fcntl
    lock=os.open(data_root/'.desktop.lock',os.O_CREAT|os.O_RDWR,0o600)
    retired=backup/'installed-original.app'
    stage=app_path.with_name('.InkSight-update-staged.app')
    pointer_backup=None
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        current=app_data._current(data_root)
        if not current:raise ValueError('active runtime unknown')
        prior=current[0]
        for source,target in [(app_path,backup/'InkSight.app'),(current[1].parent,backup/prior),(data_root/'current.json',backup/'current.json')]:
            subprocess.run(['/usr/bin/ditto',str(source),str(target)],check=True,capture_output=True)
        pointer_backup=backup/'current.json'
        subprocess.run(['/usr/bin/defaults','export','cc.nuoye.inksight',str(backup/'preferences.plist')],check=True,capture_output=True)
        if stage.exists():
            if verify_app(stage,v)['executable_sha256']!=proof['executable_sha256']:raise ValueError('existing update stage differs; inspection required')
        else:subprocess.run(['/usr/bin/ditto',str(candidate),str(stage)],check=True,capture_output=True,timeout=180)
        verify_app(stage,v)
        migrated=migrate_latest(stage/'Contents/Resources/InkSight-Source',data_root,v)
        os.replace(app_path,retired)
        os.replace(stage,app_path)
        write(prepared/'applied.json',{'version':v,'from_version':prior,'at':time.time(),'backup':str(backup),'migration':migrated})
    except BaseException:
        if pointer_backup and pointer_backup.exists():
            app_data._atomic_json(data_root/'current.json',json.loads(pointer_backup.read_text()))
        if retired.exists():
            if app_path.exists():os.replace(app_path,backup/'failed-replacement.app')
            os.replace(retired,app_path)
        raise
    finally:
        fcntl.flock(lock,fcntl.LOCK_UN);os.close(lock)
        # A safe failure must resume the retained App, not leave daily service stopped.
        if app_path.exists():subprocess.run(['/usr/bin/open','-g','-a',str(app_path)],check=False)
    return {'state':'installed','version':v,'latest_data_preserved':True,'permission':'requires_fresh_check','physical_screen':'not_verified','at':time.time()}

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['check','prepare','apply']);p.add_argument('--root',type=Path,required=True);p.add_argument('--version');p.add_argument('--data-root',type=Path);a=p.parse_args()
    if a.action=='check':result=releases()
    elif a.action=='prepare':result=prepare(a.root,a.version)
    else:
        version(a.version)
        try:result=apply(a.root/a.version,a.data_root,Path.home()/'Applications/InkSight.app')
        except BaseException as error:
            write(a.root/'last-apply.json',{'state':'failed','error_class':type(error).__name__,'at':time.time()});raise
        write(a.root/'last-apply.json',result)
    print(json.dumps(result))
if __name__=='__main__':main()
