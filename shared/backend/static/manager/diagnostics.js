/* Manual local allowlisted snapshot. Export exactly the preview, never raw state. */
(()=>{
 let reading=false,preview=null;
 const read=document.getElementById('previewDiagnostic'),save=document.getElementById('exportDiagnostic'),output=document.getElementById('diagnosticPreview'),feedback=document.getElementById('diagnosticFeedback');
 read.addEventListener('click',async()=>{
  if(reading)return;reading=true;preview=null;save.disabled=true;read.disabled=true;read.setAttribute('aria-busy','true');output.hidden=true;
  try{const result=await api('/diagnostics/summary');preview=JSON.stringify(result,null,2);output.textContent=preview;output.hidden=false;save.disabled=false;feedback.textContent='已读取本机摘要。请检查预览后导出；不会自动上传或提交到 GitHub。';}
  catch(_error){output.textContent='';feedback.textContent='摘要读取失败，未导出任何内容；请确认本机会话有效后重试。';}
  finally{reading=false;read.disabled=false;read.removeAttribute('aria-busy');}
 });
 save.addEventListener('click',()=>{if(preview===null)return;const url=URL.createObjectURL(new Blob([preview+'\n'],{type:'application/json;charset=utf-8'})),link=document.createElement('a');link.href=url;link.download='InkSight-diagnostic.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);feedback.textContent='已导出刚才预览的 JSON；文件未自动发送。';});
})();

// Prefill only a syntactically validated public App version. No user/device data.
document.addEventListener('inksight:loaded',()=>{const v=overview?.runtime?.native?.version;if(typeof v!=='string'||!/^v\d+\.\d+\.\d+-test\.\d+$/.test(v))return;document.querySelectorAll('a[href^="https://github.com/NuoYe-CCnC/InkSight-GLHF/issues/new?"]').forEach(a=>{const u=new URL(a.href);u.searchParams.set('version',v);a.href=u.toString();});});
