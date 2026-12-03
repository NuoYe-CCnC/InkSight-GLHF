/* Local snapshot only. All provider text is rendered as text, never markup. */
(() => {
  const labels = {official_completed:'原文已确认完成',official_retracted:'原文已撤回',display_ended_unconfirmed:'显示期限结束，尚未确认完成',needs_confirmation:'预告时间或内容待确认',unknown:'未知',state_unavailable:'本机状态暂不可读',disabled:'已关闭',checking:'正在查询',analysis_failed:'原文已抓取，分析失败',pending_analysis:'原文已抓取，待分析',original_pending:'来源原文待核验',selected:'已选中有效预告',no_active_event:'本轮无有效预告',received:'本次机会已由你确认收到',current:'有效',fresh:'有效',stale:'数据已陈旧',missing:'尚无数据',not_checked:'尚未查询',published_fallback:'本期已出刊 · 采用校验后的原文',published:'本期已出刊',generating:'正在生成',waiting:'等待本期更新',due:'本期待更新',failed:'本期未能发布，保留上一期',expired:'本期窗口已结束',old:'沿用旧期内容','not-due':'尚未到发布时间','not-due-empty':'尚无已发布内容',cloud_verified:'云端已回读，设备尚未匹配确认',device_confirmed:'事件、修订和发布数据已获设备确认',publication_failed:'上传或回读失败，沿用旧发布',not_confirmed:'尚无匹配的发布确认',auth_required:'来源需要处理授权'};
  const reasons = {'max-model-calls':'已达本期模型调用次数；生成预算已停止，原文兜底或上一期内容按终检结果保留',network:'网络连接失败',timeout:'来源响应超时',unauthorized:'来源拒绝授权',forbidden:'来源拒绝访问',rate_limited:'来源限流，等待重试',stale_quote:'来源返回的报价已陈旧',response_older_than_cache:'来源报价早于本机缓存',invalid_response:'来源返回格式异常',source_unavailable:'来源暂不可用'};
  const stages={transport:'模型请求',response_usage:'用量返回',response_choices:'模型返回',response_finish:'输出完整性',response_json:'JSON解析',event_validation:'事件核验',source_request:'来源请求',generation_validation:'生成与终检'};
  function node(tag, content, className) { const el=document.createElement(tag);if(content!==undefined)el.textContent=content;if(className)el.className=className;return el; }
  function fact(list, label, value) {const row=node('div');row.append(node('dt',label),node('dd',value));list.append(row);}
  function when(at) {return at?new Date(Number(at)*1000).toLocaleString('zh-CN',{hour12:false}):'未知（未记录）';}
  function render(data) {
    const facts=document.getElementById('runtimeFacts'),feeds=document.getElementById('runtimeFeeds');facts.replaceChildren();feeds.replaceChildren();
    if(!data){document.getElementById('runtimeFeedback').textContent='运行状态暂不可读，请刷新重试';return;}
    const native=data.native||{},device=data.device||{},boards=device.devices||[];
    fact(facts,'本机 App',native.state==='current'?`${native.version} · 构建 ${native.build}`:'未知（等待 App 最近报告）');
    fact(facts,'后台服务',data.service?.paused?'已暂停':data.service?'运行中':'未知');
    fact(facts,'设备已确认固件',boards.length?boards.map(r=>`${r.build_id||'构建未知'} · ${r.capability?`预告 v${r.capability}`:'能力未知'}`).join('；'):'未知（尚无可信设备回执）');
    fact(facts,'最近已知设备联系（USB回执）',when(Math.max(0,...boards.map(r=>Number(r.contact_at)||0))));
    const latest=boards.reduce((a,b)=>(Number(b.contact_at)||0)>(Number(a?.contact_at)||0)?b:a,null);
    fact(facts,'设备最近成功取数',when(latest?.fetch_at));
    fact(facts,'设备最近失败',latest?.failure_stage?`${({'wifi-scan':'未发现可连接网络','wifi-association':'关联未完成','wifi-authentication':'认证或关联失败','ip-dhcp':'未取得IP地址',dns:'域名解析失败',tls:'安全连接失败',http:'取数请求失败',json:'返回数据无法解析'})[latest.failure_stage]||'阶段待核对'} · ${when(latest.failure_at)}${latest.fetch_at&&latest.failure_at&&latest.fetch_at>latest.failure_at?'；此后已成功取数':''}`:'未知（最近回执未提供）');
    fact(facts,'设备下次重试','未知（离线或深睡时无法实时确认）');
    fact(facts,'最近云端回读',when(device.readback_at));
    document.getElementById('runtimeFeedback').textContent=`本机状态读取于 ${when(data.as_of)}`;
    for(const [key,title] of [['news','科技简报'],['gold','金价'],['announcements','重置预告']]) {
      const item=data.feeds?.[key]||{},card=node('section',undefined,'runtime-feed');card.setAttribute('aria-label',title);
      card.append(node('h3',title),node('p',labels[item.result]||'状态待核对','runtime-result'));
      const detail=node('dl',undefined,'details');fact(detail,'来源数据时间',when(item.source_at));fact(detail,'最近检查',when(item.checked_at));
      if(item.generated_at)fact(detail,'内容生成时间',when(item.generated_at));
      if(key==='announcements'){fact(detail,'最近查询成功',when(item.success_at));fact(detail,'发布与接收',labels[item.publication]||'未知');}
      card.append(detail);
      const failure=node('details');failure.append(node('summary','查看状态原因'));
      let explanation=item.failure_rule?`${reasons[item.failure_rule]||(/^http_\d{3}$/.test(item.failure_rule)?'来源返回 HTTP '+item.failure_rule.slice(5):'生成或分析校验未通过')}；阶段 ${stages[item.failure_stage]||item.failure_stage||'未知'}；规则 ${item.failure_rule}${item.failure_field?`；字段 ${item.failure_field}`:''}`:item.result==='analysis_failed'?`分析未成功：${item.analysis_result||'旧记录未保存具体失败字段'}。进入设备与运行查看完整分析记录。`:item.result==='received'?'这是本机用户确认，不代表自动检测到账，也不会操作你的重置机会。':item.result==='selected'?'预告来自公开原文；适用套餐与时间按原文校验，实际到账以账户为准。':item.result==='original_pending'?'辅助线索尚未核到可信作者原文，暂不作为有效预告。':item.result==='pending_analysis'?'原文已保留在队列中，等待既有分析预算与重试时段。':item.result==='stale'?'仍保留最近有效数据；本机记录已超出新鲜期。':item.result==='failed'?'本期生成或终检未通过。上期内容已保留；请到内容管理核对任务与来源。':item.result==='unknown'||item.result==='state_unavailable'?'证据不足，未推测为成功。': '当前结果来自已有本机记录；没有记录的检查时间显示未知。';
      failure.append(node('p',explanation,'fine'));card.append(failure);
      if(key==='announcements' && item.processing?.length){
        const history=node('details');history.append(node('summary','预告处理说明'));
        const names={quota_reset:'额度重置',reset_grant:'手动机会',reset_unspecified:'重置类型未说明'};
        const outcomes={active:'有效计划；实际执行尚未确认',official_completed:'原文说明上一轮已完成',official_retracted:'原文已撤回',display_ended_unconfirmed:'本地显示期限结束，尚未确认完成',needs_confirmation:'内容待确认',source_unavailable:'原文暂不可用',user_confirmed:'你已确认收到，仅对本账户本次事件有效'};
        for(const row of item.processing){
          const group=node('dl',undefined,'details');fact(group,'识别事件',`${names[row.kind]||'重置'} · ${outcomes[row.outcome]||'待核对'}`);
          fact(group,'原文发布时间',when(row.published_at));
          fact(group,'预计时间',row.target_at?when(row.target_at):'时间待确认');
          fact(group,'时区依据',row.timezone?`${row.timezone} · ${row.timezone_basis==='verified_same_event_context'?'已验证同事件上下文':'原文或已验证上下文'}`:'原文未注明，不推测作者时区');
          fact(group,'本地显示期限',when(row.display_until));
          if(row.retention_basis==='round_reference_ambiguous')fact(group,'未闭环原因','原文未明确完成哪一轮，不据此关闭下一轮计划');
          if(row.retention_basis==='unknown_tomorrow_civil_envelope')fact(group,'期限说明','按明日日期范围有界保留，最长72小时；不是官方截止时间');
          if(row.retention_basis==='approximate_target_plus_6h')fact(group,'期限说明','约定时间后保留6小时，不代表已经完成');
          for(const quote of row.evidence||[])fact(group,'原文依据',quote);
          if(row.source_url){try{const url=new URL(row.source_url);if(url.protocol==='https:'&&!url.username&&!url.password){const source=node('a',row.outcome==='active'?'查看此预告原文':'查看此历史原文');source.href=url.href;source.target='_blank';source.rel='noreferrer noopener';group.append(source);}}catch(_error){}}
          history.append(group);
        }
        card.append(history);
      }
      const actions=node('div',undefined,'actions');
      for(const [index,url] of (item.links||[]).entries()) {try{const parsed=new URL(url);if(!['https:','http:'].includes(parsed.protocol)||parsed.username||parsed.password)continue;const link=node('a',`${key==='announcements'?(item.result==='selected'?'查看当前预告原文':'查看历史原文'):'查看原文'}${index+1}`,'secondary link-button compact');link.href=parsed.href;link.target='_blank';link.rel='noreferrer noopener';actions.append(link);}catch(_error){}}
      const button=node('button',key==='news'?'查看内容与任务':'重新查询','secondary');button.type='button';
      if(key==='news'){button.onclick=()=>document.querySelector('[data-go="content"]').click();}
      else {button.disabled=!item.can_query;button.title=key==='announcements'?'沿用已有调度与预算，开启分析时可能使用模型':'沿用金价请求间隔与退避';button.onclick=async()=>{button.disabled=true;try{const reply=await api(`/overview/check/${key}`,{method:'POST'});if(reply.accepted===false||reply.ok===false){document.getElementById('runtimeFeedback').textContent=reply.disabled?'此项已关闭':reply.error_class?'查询暂未成功，请查看状态原因':'请求已合并或需等待既有重试时段';}else{document.getElementById('runtimeFeedback').textContent=key==='announcements'?'查询已登记，后台将按现有预算处理；稍后刷新状态':'查询已完成';}}catch(error){document.getElementById('runtimeFeedback').textContent=`查询未完成：${error.message}`;}finally{try{const feedback=document.getElementById('runtimeFeedback').textContent;const latest=await api('/overview');render(latest.runtime);document.getElementById('runtimeFeedback').textContent=feedback;}catch(_error){button.disabled=false;}}};}
      actions.append(button);card.append(actions);feeds.append(card);
    }
  }
  let reading=false;
  async function refresh(){if(reading)return;reading=true;const b=document.getElementById('refreshRuntime');b.disabled=true;b.setAttribute('aria-busy','true');try{const value=await api('/overview');render(value.runtime);}catch(error){document.getElementById('runtimeFeedback').textContent=`读取失败：${error.message}`;}finally{reading=false;b.disabled=false;b.removeAttribute('aria-busy');}}
  document.getElementById('refreshRuntime').addEventListener('click',refresh);
  document.addEventListener('inksight:loaded',()=>render(overview?.runtime));
  window.inkSightEntry?.then(refresh).catch(()=>{});
})();
