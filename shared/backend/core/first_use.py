"""Read-only first-use projection over existing setup and receipt evidence.

Never writes configuration, probes USB, fetches a provider, or starts a job.
An old successful task cannot override a newer failed/interrupted task.
"""
import time
from . import state_store


def project(config_view,runtime,firmware,*,usb_available=False,bound=False):
    secret=config_view.get('secret_status') or {};checks=(firmware.get('preflight') or {}).get('checks') or {}
    history=firmware.get('history') or {};device=runtime.get('device') or {};boards=device.get('devices') or []
    existing=bool(bound or boards);draft=config_view.get('draft') is not None
    def configured(name):return bool((secret.get(name) or {}).get('configured'))
    rows=[]
    def add(key,title,state,note,page,target):rows.append(dict(id=key,title=title,state=state,note=note,page=page,target=target))
    paused=(runtime.get('service') or {}).get('paused')
    add('backend','启动本机后台','attention' if paused else 'complete',
        '后台已暂停，请从 Is 恢复运行。' if paused else '本机后台已响应；不会因此认定设备已联网。','overview','systemStatus')
    required=all(configured(k) for k in ('wifi_networks','cloud_base_url','cloud_user','cloud_password'))
    add('configuration','必要配置','attention' if draft or config_view.get('degraded') else 'complete' if required else 'needed',
        '有未应用草稿，请到设备与运行核对后应用；旧配置继续生效。' if draft else
        '配置有错误，请核对后重新保存；不使用公共示例替换你的设置。' if config_view.get('degraded') else
        'Wi-Fi 与云端已保存，尚不代表联网成功。' if required else
        '填写至少一组2.4GHz Wi-Fi和WebDAV地址、账户、应用密码，保存到草稿后确认应用。','settings' if draft else 'accounts','applyDraft' if draft else 'wifiRows')
    add('optional','可选服务','optional',
        '新闻密钥已配置；是否可用仍按既有校验判断，不自动付费试调用。' if configured('news_deepseek_api_key') else
        '未配新闻密钥时使用既有本地每日寄语。余额、金价、OpenAI费用与预告均可稍后配置，不必填写。','accounts','newsKey')
    prepared=all((checks.get(k) or {}).get('ready') for k in ('host','fonts','tools','storage'))
    add('preparation','字体与构建工具','complete' if prepared else 'needed',
        '本机构建条件已就绪。' if prepared else '从小米官方链接获取MiSans并自行导入，按需准备工具和可用空间；不会自动下载或调用模型。','maintenance','preparationTitle')
    add('device','连接与识别设备','complete' if bound and usb_available else 'attention' if existing else 'needed',
        '已有设备绑定；USB已可见，写入前仍会核对真实身份。' if bound and usb_available else
        '已有设备记录；升级保留设置。请接数据线并只读识别目标，不能凭串口名认定板型。' if existing else
        '连接数据线，点击查找USB、只读识别并核对实物后绑定；未连接时可先完成配置。','maintenance','detectPreparationUsb')
    builds=history.get('builds') or [];flashes=history.get('flashes') or [];build=builds[0] if builds else {};flash=flashes[0] if flashes else {}
    built=build.get('status')=='completed' and not build.get('stale')
    failed=build.get('status') in {'failed','interrupted','cancelled'}
    add('build','构建固件','attention' if failed or build.get('stale') else 'complete' if built else 'working' if build.get('status') in {'queued','running'} else 'needed',
        '最近构建未完成或配置已变；保留旧可用版本，请查看原因后重新构建。' if failed or build.get('stale') else
        '固件构建完成；尚未写入设备。' if built else '通过准备检查后在维护页构建。已有设备可继续使用，升级时再进行此步。','maintenance','buildFirmware')
    written=bool(flash.get('verified_at'));bad=flash.get('status') in {'failed','interrupted','settings_changed'}
    add('flash','写入或保留设置升级','attention' if bad else 'complete' if written else 'working' if flash.get('status') in {'queued','running'} else 'needed',
        '最近写入需要处理，请查看错误及受控回退入口；不以旧成功记录覆盖。' if bad else
        '写入已回读校验，联网与画面仍需独立确认。' if written else
        '核对设备与备份后，已有设备默认保留设置升级；首次安装须自行确认目标。不会自动擦除或刷写。','maintenance','openFlash')
    latest=max(boards,key=lambda r:r.get('contact_at') or 0,default={});contact=latest.get('contact_at');fetch=latest.get('fetch_at')
    current_receipt=bool(fetch and written and not bad and fetch>=flash['verified_at'] and contact and contact>=flash['verified_at'] and latest.get('build_id')==flash.get('build_id'))
    add('network','确认设备取数','complete' if current_receipt else 'attention' if fetch and not written else 'needed',
        '已有可信设备取数回执，请同时核对总览中的记录时间；不表示设备现在持续在线。' if current_receipt else
        '已有历史取数回执，但尚未与本次写入对应；请核对总览的时间与构建。' if fetch and not written else '等待匹配本次构建的设备取数回执。云端回读、Wi-Fi已保存或取得IP都不能替代取数成功。','overview','runtimeTitle')
    physical=bool(flash.get('physical_display_confirmed'))
    add('display','确认实体显示','complete' if physical else 'needed',
        '已记录这次任务的人工显示确认。' if physical else '查看实体屏的更新时间、文字及两页布局；有对应写入任务时可在维护页记录人工确认。预览不是实屏。','maintenance','confirmPhysical' if written and not physical else 'firmwareEvidence')
    return dict(mode='existing' if existing else 'new',title='已有设备：保留配置继续使用或升级' if existing else '开始使用 InkSight',
                steps=rows,all_required_complete=all(r['state'] in {'complete','optional'} for r in rows),
                saved_configuration_unchanged=True,calls_paid_model=False,writes_device=False)


def snapshot():
    from . import local_console_config,runtime_overview,firmware_tasks
    binding,error=state_store.read_json(state_store.state_path('desktop_device_binding.json'))
    return project(local_console_config.view(),runtime_overview.snapshot(),firmware_tasks.status_snapshot(),
        usb_available=bool(firmware_tasks.detect_devices()),bound=bool(not error and isinstance(binding,dict) and binding.get('mac')))
