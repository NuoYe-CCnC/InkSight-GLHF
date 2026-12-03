/* Navigation only; never downloads, probes, applies config or writes a device. */
(()=>{
  let reading=false,initialized=false;
  const states={complete:'已完成',needed:'待完成',attention:'需处理',working:'进行中',optional:'可选'};
  function node(tag,text){const e=document.createElement(tag);e.textContent=text;return e;}
  async function refresh(){
    if(reading)return;reading=true;const button=document.getElementById('refreshFirstUse');button.disabled=true;button.setAttribute('aria-busy','true');
    try{
      const result=await api('/first-use'),value=result.first_use;document.getElementById('firstUseTitle').textContent=value.title;if(!initialized){if(value.mode==='new')document.getElementById('firstUse').open=true;initialized=true;}
      const list=document.getElementById('firstUseSteps');list.replaceChildren();
      for(const step of value.steps){
        const row=node('li',''),heading=node('strong',step.title);row.append(heading,node('span',states[step.state]||'未知'),node('p',step.note));
        const action=node('button',step.state==='complete'?'查看此步':'前往此步');action.type='button';action.className='secondary';
        action.onclick=()=>{if(!confirmLeaveDirty())return;showPage(step.page);const target=document.getElementById(step.target);if(target){target.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});if(target.matches('button,input,select'))target.focus();}};
        row.append(action);list.append(row);
      }
      document.getElementById('firstUseFeedback').textContent=value.all_required_complete?'各项证据已齐全；关闭引导不会停止后台。':'按需完成下列步骤；可随时收起。已有配置不会因进入引导而被覆盖。';
    }catch(error){document.getElementById('firstUseFeedback').textContent='步骤读取失败，请刷新重试；未更改现有设置。';document.getElementById('firstUseSteps').replaceChildren();}
    finally{reading=false;button.disabled=false;button.removeAttribute('aria-busy');}
  }
  document.getElementById('openFirstUse').addEventListener('click',()=>{const flow=document.getElementById('firstUse');flow.open=true;flow.scrollIntoView({block:'start'});});
  document.getElementById('refreshFirstUse').addEventListener('click',refresh);
  document.addEventListener('inksight:loaded',refresh);
})();
