/* Local snapshot only. All provider text is rendered as text, never markup. */
(() => {
  const labels = {official_completed:'原文已确认完成',official_retracted:'原文已撤回',display_ended_unconfirmed:'显示期限结束，尚未确认完成',needs_confirmation:'预告时间或内容待确认',unknown:'未知',state_unavailable:'本机状态暂不可读',disabled:'已关闭',checking:'正在查询',analysis_failed:'原文已抓取，分析失败',pending_analysis:'原文已抓取，待分析',original_pending:'来源原文待核验',selected:'已选中有效预告',no_active_event:'本轮无有效预告',received:'本次机会已由你确认收到',current:'有效',fresh:'有效',stale:'数据已陈旧',missing:'尚无数据',not_checked:'尚未查询',published_fallback:'本期已出刊 · 采用校验后的原文',published:'本期已出刊',generating:'正在生成',waiting:'等待本期更新',due:'本期待更新',failed:'本期未能发布，保留上一期',expired:'本期窗口已结束',old:'沿用旧期内容','not-due':'尚未到发布时间','not-due-empty':'尚无已发布内容',cloud_verified:'云端已回读，设备尚未匹配确认',device_confirmed:'事件、修订和发布数据已获设备确认',publication_failed:'上传或回读失败，沿用旧发布',not_confirmed:'尚无匹配的发布确认',auth_required:'来源需要处理授权'};
  const reasons = {'max-model-calls':'已达本期模型调用次数；生成预算已停止，原文兜底或上一期内容按终检结果保留',network:'网络连接失败',timeout:'来源响应超时',unauthorized:'来源拒绝授权',forbidden:'来源拒绝访问',rate_limited:'来源限流，等待重试',stale_quote:'来源返回的报价已陈旧',response_older_than_cache:'来源报价早于本机缓存',invalid_response:'来源返回格式异常',source_unavailable:'来源暂不可用'};
  const stages={transport:'模型请求',response_usage:'用量返回',response_choices:'模型返回',response_finish:'输出完整性',response_json:'JSON解析',event_validation:'事件核验',source_request:'来源请求',generation_validation:'生成与终检'};
  function node(tag, content, className) { const el=document.createElement(tag);if(content!==undefined)el.textContent=content;if(className)el.className=className;return el; }
  function fact(list, label, value) {const row=node('div');row.append(node('dt',label),node('dd',value));list.append(row);}
  function when(at) {return at?new Date(Number(at)*1000).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'}):'未知（未记录）';}
  function render(data) {
    const facts=document.getElementById('runtimeFacts'),feeds=document.getElementById('runtimeFeeds');facts.replaceChildren();feeds.replaceChildren();
    if(!data){document.getElementById('runtimeFeedback').textContent='运行状态暂不可读，请刷新重试';return;}
    const native=data.native||{},device=data.device||{},boards=device.devices||[];
    fact(facts,'本机 App',native.state==='current'?`${native.version} · 构建 ${native.build}`:'未知（等待 App 最近报告）');
    fact(facts,'后台服务',data.service?.paused?'已暂停':data.service?'运行中':'未知');
    const migration=data.migration||{};fact(facts,'本机升级迁移',migration.state==='completed'?`${migration.from_version||'首次安装'} → ${migration.to_version} · 迁移已完成${migration.preserved_user_data_groups?'，已保留原用户数据':''}`:'尚无此版本迁移记录');
    if(migration.state==='completed')fact(facts,'迁移检查',`${migration.configuration_structure_validated?'配置结构校验通过':'配置校验待核对'} · ${when(migration.completed_at)}；设备联网与实屏另验`);
    fact(facts,'设备已确认固件',boards.length?boards.map(r=>`${r.build_id||'构建未知'} · ${r.capability?`预告 v${r.capability}`:'能力未知'}`).join('；'):'未知（尚无可信设备回执）');
    fact(facts,'最近已知设备联系（USB回执）',when(Math.max(0,...boards.map(r=>Number(r.contact_at)||0))));
    const latest=boards.reduce((a,b)=>(Number(b.contact_at)||0)>(Number(a?.contact_at)||0)?b:a,null);
    fact(facts,'设备最近成功取数',when(latest?.fetch_at));
    fact(facts,'设备最近失败',latest?.failure_stage?`${({'wifi-scan':'未发现可连接网络','wifi-association':'关联未完成','wifi-authentication':'认证或关联失败','ip-dhcp':'未取得IP地址',dns:'域名解析失败',tls:'安全连接失败',http:'取数请求失败',json:'返回数据无法解析'})[latest.failure_stage]||'阶段待核对'} · ${when(latest.failure_at)}${latest.fetch_at&&latest.failure_at&&latest.fetch_at>latest.failure_at?'；此后已成功取数':''}`:'未知（最近回执未提供）');
    fact(facts,'设备下次重试','未知（离线或深睡时无法实时确认）');
    fact(facts,'最近云端回读',when(device.readback_at));
    const connection=data.connection||{},permissions=data.permissions||{};
    const publisherLabels={paused:'发布服务已暂停',unknown:'尚无发布端运行记录',stale_record:'发布端记录陈旧，可能已暂停或休眠',local_payload_failure:'本机内容准备失败',cloud_failure:'上次云端操作失败，尚未确认恢复',running:'发布循环最近有运行记录'};
    const deviceLabels={reported_failure:'最近可信回执已报告网络失败',stale_receipt:'仅回执陈旧，设备当前状态未知',last_fetch_succeeded:'最近回执取数成功，非实时在线',unknown:'设备状态未知'};
    fact(facts,'发布端状态',publisherLabels[connection.publisher_state]||'未知');
    fact(facts,'最近发布端检查',when(connection.publisher_checked_at));
    fact(facts,'设备状态依据',deviceLabels[connection.device_state]||'未知');
    if(connection.publisher_state==='cloud_failure'||connection.publisher_state==='local_payload_failure'){
      fact(facts,'上次发布失败',`${({cloud_directory:'云端目录访问',upload:'上传',readback:'云端回读',local_payload:'本机内容准备'})[connection.cloud_failure_stage]||'阶段待核对'} · ${reasons[connection.cloud_error_class]||({dns:'域名解析失败',tls:'安全连接失败',transport:'连接失败',readback_mismatch:'回读内容不一致',payload_unavailable:'尚无可用内容'})[connection.cloud_error_class]||'操作未完成'} · ${when(connection.last_cloud_failure_at)}`);
    }
    fact(facts,'Apple续期查询权限',`${({trusted:'最近报告已授权',not_granted:'未授权，仅影响Apple续期查询',unknown:'尚无近期授权报告'})[permissions.accessibility]||'未知'} · ${when(permissions.reported_at)}`);
    const usage=data.today_tokens||{};
    fact(facts,'API 原始 usage 已记录',`${usage.actual_tokens??'未知'} Token；仅已返回用量的请求，不代表供应商账单完整`);
    fact(facts,'余额变化估算',`${usage.inferred_tokens??'未知'} Token；按现有价格/时段估算，非精确 usage`);
    fact(facts,'主显示口径','取已记录 usage 与余额估算两者较高值；缺失请求保留不完整标记，按北京时间发送日归属；旧汇总保留原归属日');
    const recovery=data.host_recovery||{};
    fact(facts,'主机网络依据',`${recovery.network?.offline?'系统近期报告无可用网络，内容任务暂缓':'未确认离线，按原日程和有界重试执行'}；系统路径可用不等于远程服务正常`);
    fact(facts,'今日 DeepSeek Token',`${usage.tokens==null?'未知':String(usage.tokens)+(usage.complete?'':'+')} · ${usage.date||'日期未知'}（北京时间）${Number(usage.unknown_calls)>0?'；'+usage.unknown_calls+'次请求未取得用量，统计不完整':''}`);
    renderNetwork(latest?.network_evidence,connection);

    document.getElementById('runtimeFeedback').textContent=`本机状态读取于 ${when(data.as_of)}`;
    for(const [key,title] of [['news','科技简报'],['gold','金价'],['announcements','重置预告']]) {
      const item=data.feeds?.[key]||{},card=node('section',undefined,'runtime-feed');card.setAttribute('aria-label',title);
      card.append(node('h3',title),node('p',labels[item.result]||'状态待核对','runtime-result'));
      const detail=node('dl',undefined,'details');fact(detail,'来源数据时间',when(item.source_at));fact(detail,'最近检查',when(item.checked_at));
      if(item.generated_at)fact(detail,'内容生成时间',when(item.generated_at));
      if(item.resolution_rule)fact(detail,'已恢复前的原因',reasons[item.resolution_rule]||'先前生成或终检未通过；现已发布，本项是历史原因');
      if(item.transport_class)fact(detail,'请求失败类别',({dns:'域名解析',tls:'安全连接',timeout:'超时',transport:'连接失败',transport_unknown:'运输失败，旧记录未明确底层原因'})[item.transport_class]||'未知');
      if(key==='news') {
        fact(detail,'现保留内容',`${item.content_date||'日期未知'} · ${item.content_issue||'刊次未知'}；检查/上传不会改变刊期`);
        fact(detail,'下一次恢复',item.recovery?.state==='waiting_network'?'等待网络恢复；仍沿用本期调用预算':item.retry?.next_at?`${when(item.retry.next_at)} 后按当期窗口检查`:'原日程检查最新应出刊期；不补发全部旧刊');
        if(item.source_recovery)fact(detail,'无模型补刊',item.source_recovery.state==='published'?'已用通过终检的来源原文补刊':'无合格来源，保留旧期；不重新分配模型次数');
      }
      if(key==='announcements'){fact(detail,'采用来源',({ai_resets_shared_api:'中文站共享上游（同源合并）',ai_resets_shared_api_prediction:'中文站共享上游的预测（不是确认）',verified_subscription_email:'已核验订阅邮件'})[item.adopted_source]||'可信公开原文');for(const [channel,record] of Object.entries(item.channels||{})){fact(detail,channel==='site'?'中文站共享源检查':'Gmail检查',`${when(record.checked_at)} · ${record.result||'尚未检查'}${record.reason?' · '+record.reason:''}`);}fact(detail,'最近查询成功',when(item.success_at));fact(detail,'发布与接收',labels[item.publication]||'未知');}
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
          if(row.retention_basis==='unknown_tomorrow_civil_envelope')fact(group,'期限说明','按明日日期范围有界保留，最长48小时；不是官方截止时间');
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

  function renderNetwork(evidence,connection){
    const root=document.getElementById('networkEvidence');if(!root)return;root.replaceChildren();
    const help=node('details');help.append(node('summary','设备不更新怎么办'),node('p','先比较最近成功取数和云端回读时间，再检查发布服务是否暂停或停更。仅回执陈旧时，设备当前状态未知；有可信失败记录再按阶段检查。需要分享时，可在下方手动预览并导出脱敏诊断，不会自动上传。','fine'));root.append(help);
    const advice=node('p',connection.publisher_state==='paused'?'可从 Is 恢复发布；此状态不能说明设备Wi-Fi情况。':connection.publisher_state==='cloud_failure'?'请核对已应用的WebDAV配置和Mac网络；不要仅凭此项修改设备Wi-Fi。':connection.publisher_state==='local_payload_failure'?'请检查本机内容与后台状态；这不是设备联网失败的证据。':connection.publisher_state==='stale_record'?'请确认Mac唤醒且Is后台仍在运行；无法据此认定设备断网。':connection.device_state==='reported_failure'?'可查看下方设备记录，并核对2.4GHz网络；原因码不能单独判定密码错误。':'设备离线或睡眠时无法实时上报；回执陈旧不等于已知网络故障。','fine');root.append(advice);
    root.append(node('p','辅助功能仅用于 Apple 续期只读查询，配置、用量采集和发布无需此权限。ad-hoc 更新签名变化时可能需要重新授权；请只为最终正式 App 操作。','fine'));
    const box=node('details');box.append(node('summary','最近设备网络记录（脱敏）'));
    box.append(node('p','内存环形记录，深睡保留、断电或非深睡复位可能丢失；只在可信USB读取后更新，不是持续在线遥测。主动离开及原因8过滤；同网络名的延迟回调仍无法确定原始代次。','fine'));
    if(!evidence){box.append(node('p','最近回执未提供详细记录；不据此猜测失败原因。'));root.append(box);return;}
    box.append(node('p',`已过滤主动离开/原因8：${Number(evidence.ignored_intentional_or_leave)||0}；窗口外断连：${Number(evidence.ignored_outside_window)||0}。当前故障：${evidence.current_stage==='none'?'最近取数已恢复':'按最近回执记录，当前在线状态未知'}。`));
    const names={round:'连接轮开始',scan:'扫描完成',attempt:'尝试连接',disconnect_observed:'断连事件（仅窗口匹配）',associated:'已关联',ip_acquired:'已取得IP',attempt_result:'连接尝试结束',failure:'失败阶段',data_valid:'取回有效数据',retry_planned:'已记录重试计划',io_result:'取数阶段结果'};
    const stageNames=['无','扫描','关联','认证或关联','IP/DHCP','DNS','TLS','HTTP','JSON'];
    const list=node('ol',undefined,'network-history');
    for(const row of (evidence.history||[]).slice(-18)){
      const item=node('li'),slot=Number(row.slot);let detail=`结果码 ${row.detail}`;
      if(row.kind==='attempt')detail=`预算 ${row.detail}ms；扫描${(row.flags&1)?((row.flags&2)?'发现目标':'未发现或隐藏'):'结果未知'}`;
      if(row.kind==='disconnect_observed')detail=`原始原因码 ${row.detail}；归属不能确定，不直接认定为认证失败`;
      if(row.kind==='failure')detail=`${stageNames[row.detail]||'未知阶段'}`;
      if(row.kind==='retry_planned')detail=`当时计划 ${row.detail}秒后重试，累计 ${row.flags}次；不是当前重试承诺`;
      if(row.kind==='io_result')detail=`${stageNames[row.flags]||'阶段未知'} · 结果 ${row.detail}`;
      if(row.kind==='data_valid')detail='已解析新文档，当前故障清除，有限历史保留';
      item.append(node('strong',names[row.kind]||'记录'),node('p',`${when(row.at)} · 启动轮 ${row.boot} / 尝试 ${row.attempt} · ${slot>=0?'网络槽位 '+(slot+1):'未绑定槽位'} · ${detail} · 耗时 ${Number(row.elapsed_ms)||0}ms`));list.append(item);
    }
    box.append(list);root.append(box);
  }
  let reading=false;
  async function refresh(){if(reading)return;reading=true;const b=document.getElementById('refreshRuntime');b.disabled=true;b.setAttribute('aria-busy','true');try{const value=await api('/overview');render(value.runtime);}catch(error){document.getElementById('runtimeFeedback').textContent=`读取失败：${error.message}`;}finally{reading=false;b.disabled=false;b.removeAttribute('aria-busy');}}
  document.getElementById('refreshRuntime').addEventListener('click',refresh);
  document.addEventListener('inksight:loaded',()=>render(overview?.runtime));
  window.inkSightEntry?.then(refresh).catch(()=>{});
})();
