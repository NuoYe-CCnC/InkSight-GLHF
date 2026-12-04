/* Manual fixed-repository updates. Never checks/downloads on page load. */
(()=>{
 let busy=false,timer=null;
 const feedback=document.getElementById('appUpdateFeedback'),version=document.getElementById('appUpdateVersion');
 const buttons=[...document.querySelectorAll('[data-app-update]')];
 const names={idle:'尚未检查',checking:'正在检查公开版本',available:'已读取公开版本',preparing:'正在下载并校验，原 App 保持运行',prepared:'附件、签名与源码标识已校验，可主动安装',installing:'正在正常退出、备份和迁移；旧会话将失效，请稍后从 Is 重新打开配置',installed:'已安装；需核对实际权限与设备状态',failed:'未完成；保留当前版本与数据'};
 async function refresh(){try{const data=await api('/app-update');feedback.textContent=`${names[data.state]||'状态待核对'}${data.version?' · '+data.version:''}${data.message?'；'+data.message:''}${data.error_class?'（'+data.error_class+'）':''}`;if(data.version&&data.state==='available')version.value=data.version;
  const running=['checking','preparing','installing'].includes(data.state);buttons.forEach(b=>b.disabled=running);if(running&&!timer)timer=setInterval(refresh,2000);if(!running&&timer){clearInterval(timer);timer=null;}}
 catch(_){feedback.textContent='本机会话已结束或服务正在重启，请从 Is → 打开配置重新进入；无需 root 登录。';if(timer)clearInterval(timer);timer=null;}}
 buttons.forEach(b=>b.addEventListener('click',async()=>{if(busy)return;busy=true;buttons.forEach(x=>x.disabled=true);try{const action=b.dataset.appUpdate;await api('/app-update/'+action,{method:'POST',body:JSON.stringify({version:version.value.trim()})});await refresh();}catch(error){feedback.textContent='操作未完成：'+error.message;buttons.forEach(x=>x.disabled=false);}finally{busy=false;}}));
})();
