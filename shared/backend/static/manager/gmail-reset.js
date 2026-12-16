/* Operate surface: explicit actions only; no automatic mailbox access. */
(()=>{
 const buttons=Array.from(document.querySelectorAll('[data-gmail]')),feedback=document.getElementById('gmailFeedback'),file=document.getElementById('gmailClientFile');let busy=false;
 for(const button of buttons)button.addEventListener('click',async()=>{
  if(busy)return;busy=true;buttons.forEach(b=>b.disabled=true);feedback.textContent='正在处理，请留意系统浏览器或钥匙串提示。';
  try{
   const action=button.dataset.gmail;let options={method:action==='status'?'GET':'POST'};
   if(action==='client'){
    if(!file.files.length)throw new Error('请先选择 Google 桌面客户端 JSON 文件。');
    if(file.files[0].size>16384)throw new Error('文件过大，请核对桌面客户端 JSON。');
    let data;try{data=JSON.parse(await file.files[0].text());}catch(_){throw new Error('文件不是有效 JSON。');}
    options.body=JSON.stringify(data);
   }
   if(action==='verify-subscription')options.body=JSON.stringify({sender:document.getElementById('gmailSender').value.trim(),subject:document.getElementById('gmailSubject').value.trim(),confirmed:document.getElementById('gmailSubscriptionConfirmed').checked});
   const result=await api('/gmail/'+action,options);
   if(action==='client'){file.value='';feedback.textContent='客户端已保存到本机钥匙串，可以连接 Google 账号。';}
   else if(action==='verify-subscription')feedback.textContent='已核验真实通知及来源认证；可启用轮询并保存、应用配置。';
   else if(result.state==='connected_verified')feedback.textContent='账号及订阅通知身份已核验；轮询仍由配置开关控制。';
   else if(result.state==='sender_unverified')feedback.textContent='真实订阅发件人和主题尚未核验，未读取邮件。';
   else if(result.state==='disabled')feedback.textContent='轮询开关已关闭；若要启用，请保存并应用配置。';
   else if(action==='disconnect')feedback.textContent=result.remote_revoked?'本机授权已清除，Google 撤销已确认。':'本机授权已清除；远端撤销未确认，可到 Google 账号的第三方连接中移除 InkSight。';
   else if(result.state==='authorizing')feedback.textContent='请在系统浏览器选择账号并同意只读权限；完成后点击“读取授权状态”。';
   else if(result.state==='connected_sender_unverified')feedback.textContent='账号已连接；等待首封真实订阅通知核验发件人和主题，自动处理尚未开启。';
   else feedback.textContent=result.detail||'尚未连接，请先导入客户端，再连接 Google 账号。';
  }catch(error){feedback.textContent=error.message||'未能完成，请检查本机会话后重试。';}
  finally{busy=false;buttons.forEach(b=>b.disabled=false);}
 });
})();
