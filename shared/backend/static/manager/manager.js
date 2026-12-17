const $ = (id) => document.getElementById(id);
const pageNames = {overview:"总览",content:"内容管理",settings:"设备与运行",accounts:"API 与账户",maintenance:"维护"};
let csrf = "";
let view = null;
let overview = null;
let pendingIssueKey = "";
let firmwareCheck = null;
let lastBuild = null;
let flashPlan = null;
let lastFlash = null;
let rollbackPlan = null;
let toastTimer;
let formDirty = false;

function toast(message, error=false){const node=$("toast");node.textContent=message;node.style.background=error?"#8d3e43":"#263139";node.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>node.hidden=true,3200)}
$("readAnnouncements").addEventListener("click", async () => {
  const button = $("readAnnouncements");
  button.disabled = true;
  try {
    const result = await api("/codex-announcements");
    // Source text/rejection values are untrusted data, never HTML.
    renderAnnouncementDiagnostics(result);
    $("announcementDiagnostics").textContent = JSON.stringify(result, null, 2);
  } catch (error) {
    $("announcementDiagnostics").textContent = error.message;
  } finally { button.disabled = false; }
});
function text(value,fallback="--"){return value===null||value===undefined||value===""?fallback:String(value)}
function html(value){return text(value,"").replace(/[&<>"']/g,char=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char])}
function dateTime(epoch){if(!epoch)return "--";return new Date(Number(epoch)*1000).toLocaleString("zh-CN",{hour12:false})}
function safeUrl(value){try{const parsed=new URL(String(value||""));return ["http:","https:"].includes(parsed.protocol)?parsed.href:""}catch(_error){return ""}}
function clone(value){return JSON.parse(JSON.stringify(value))}
function stableId(prefix){return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,7)}`}
function formatSteps(rows){return (rows||[]).map(row=>`${row.after_seconds}:${row.interval_seconds}`).join(", ")}
function parseSteps(value,label){const parts=String(value||"").split(",").map(item=>item.trim()).filter(Boolean);if(!parts.length)throw new Error(`${label}至少填写一组阶梯`);const rows=parts.map(item=>{const match=item.match(/^(\d+)\s*:\s*(\d+)$/);if(!match)throw new Error(`${label}格式应为“等待秒数:检查间隔秒数”`);return {after_seconds:Number(match[1]),interval_seconds:Number(match[2])}});if(rows[0].after_seconds!==0)throw new Error(`${label}第一组等待秒数必须是 0`);for(let index=0;index<rows.length;index+=1){if(rows[index].interval_seconds<10)throw new Error(`${label}检查间隔不能小于 10 秒`);if(index&&rows[index].after_seconds<=rows[index-1].after_seconds)throw new Error(`${label}等待秒数必须递增`)}return rows}
function formatDates(rows){return (rows||[]).join(", ")}
function parseDates(value,label){const rows=String(value||"").split(",").map(item=>item.trim()).filter(Boolean);for(const item of rows){if(!/^\d{4}-\d{2}-\d{2}$/.test(item)||Number.isNaN(Date.parse(`${item}T00:00:00Z`)))throw new Error(`${label}必须使用 YYYY-MM-DD 格式`)}if(new Set(rows).size!==rows.length)throw new Error(`${label}不能包含重复日期`);return rows}
function usd2(value){const match=String(value??"").match(/^(-?)(\d+)(?:\.(\d*))?$/);if(!match)return "--";const negative=match[1]==="-";const digits=(match[3]||"")+"000";let cents=BigInt(match[2])*100n+BigInt(digits.slice(0,2));if(digits[2]>="5")cents+=1n;const whole=cents/100n;const fraction=String(cents%100n).padStart(2,"0");return `${negative&&cents!==0n?"-":""}${whole}.${fraction}`}
async function api(path,options={}){const headers={"Accept":"application/json",...(options.headers||{})};if(options.body)headers["Content-Type"]="application/json";if(options.method&&options.method!=="GET"&&csrf)headers["X-CSRF-Token"]=csrf;let response;try{response=await fetch(`/api/local-console${path}`,{credentials:"same-origin",...options,headers})}catch(_error){throw new Error("无法连接本机服务，请确认 InkSight 已启动后重试")}let data={};try{data=await response.json()}catch(_error){data={error:`HTTP ${response.status}`}}if(response.status===401){$("loginOverlay").hidden=false;$("loginError").textContent="会话已过期，请从 InkSight 菜单重新打开配置";throw new Error("请从 InkSight 菜单重新打开配置")}if(!response.ok){const error=new Error((data.details&&data.details.join("；"))||data.detail||data.error||`HTTP ${response.status}`);error.code=data.conflict||data.error;error.reloadRequired=!!data.reload_required;throw error}return data}

function showPage(name){document.querySelectorAll("[data-page-panel]").forEach(node=>node.classList.toggle("is-active",node.dataset.pagePanel===name));document.querySelectorAll(".nav").forEach(node=>node.classList.toggle("is-active",node.dataset.page===name));$("pageTitle").textContent=pageNames[name]||name;$("sidebar").classList.remove("open");window.scrollTo({top:0,behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth"})}
function confirmLeaveDirty(){return !formDirty||confirm("当前页面有尚未保存的修改。确定放弃这些输入并切换页面吗？")}
document.querySelectorAll(".nav").forEach(button=>button.addEventListener("click",()=>{if(confirmLeaveDirty())showPage(button.dataset.page)}));
document.querySelectorAll("[data-go]").forEach(button=>button.addEventListener("click",()=>{if(confirmLeaveDirty())showPage(button.dataset.go)}));
window.addEventListener("beforeunload",event=>{if(formDirty){event.preventDefault();event.returnValue=""}});
document.querySelectorAll("[data-close]").forEach(button=>button.addEventListener("click",()=>$(button.dataset.close).hidden=true));
$("menu").addEventListener("click",()=>$("sidebar").classList.toggle("open"));

function activePublic(){return clone((view&&view.draft&&view.draft.public)||(view&&view.effective)||{});}
function renderStatus(){const cfg=overview.config;const node=$("systemStatus");const issue=overview.current_issue;let title="系统可用",message="配置有效，管理端已连接本机后台。";if(overview.runtime?.service?.paused){title="后台已暂停";message="当前显示已有记录；从 Is 恢复后继续自动工作。";node.style.background="var(--warn-soft)"}else if(cfg.degraded){title="配置已降级";message="当前继续使用上一份有效配置，请检查错误。";node.style.background="var(--warn-soft)"}else if(!issue){title="尚无内容";message="可以在内容管理中生成一期，或等待定时计划。";node.style.background="var(--warn-soft)"}else{node.style.background="var(--good-soft)"}node.querySelector("strong").textContent=title;node.querySelector("p").textContent=message;const draft=view&&view.draft;const pending=[overview.credential&&overview.credential.state,overview.openai_costs_credential&&overview.openai_costs_credential.state].includes("pending_validation");let saveLabel=pending?"已应用，等待验证":"已应用并验证";if(draft)saveLabel=draft.expired||draft.base_changed?"草稿冲突，需重新载入":"草稿已保存，尚未应用";if(formDirty)saveLabel="有尚未保存的修改";$("saveState").textContent=saveLabel;$("configState").textContent=cfg.degraded?"降级":"有效";$("configState").className=`pill ${cfg.degraded?"warn":"good"}`;$("fingerprint").textContent=cfg.fingerprint;$("draftState").textContent=draft?(draft.expired?"已过期":draft.base_changed?"基准已变化":"等待应用"):"无";$("backendVersion").textContent=overview.version}
function renderIssue(){const issue=overview.current_issue||{};$("currentTitle").textContent=text(issue.issue_title,"暂无内容");$("contentTitle").textContent=text(issue.issue_title,"暂无内容");$("currentText").textContent=text(issue.text,"暂无内容");$("contentBody").textContent=text(issue.text,"暂无内容");$("currentOrigin").textContent=text(issue.origin);$("currentTime").textContent=dateTime(issue.generated_at);const events=Array.isArray(issue.events)?issue.events:[];const ai=issue.origin==="deepseek"?'<span class="pill">AI 摘要</span>':"";$("contentSources").innerHTML=ai+events.map(event=>{const url=safeUrl(event.url);const name=html(event.source||event.title||"来源");const when=dateTime(event.published_at||event.event_at);return `<span>${url?`<a href="${html(url)}" target="_blank" rel="noreferrer">${name}</a>`:name}<small>${html(when)}</small></span>`}).join("");const fresh=issue.freshness||"unknown";const label={fresh:"有效",stale:"沿用旧版",error:"错误",unknown:"未知"}[fresh]||fresh;[$("freshness"),$("contentFresh")].forEach(node=>{node.textContent=label;node.className=`pill ${fresh==="fresh"?"good":"warn"}`})}
function renderCredential(){const state=overview.credential.state;const map={active:["可用","密钥已验证并启用。","good"],missing:["未配置","手动生成将显示本地每日寄语。","warn"],disabled:["已停用","保留上一份有效内容。","warn"],pending_validation:["待验证","填写了密钥，但尚未确认可用。","warn"],auth_failure:["授权失败","请检查新闻 API 密钥。","warn"],temporary_failure:["暂时不可用","稍后可继续重试。","warn"]};const row=map[state]||[state,"状态未知。","warn"];$("apiState").textContent=row[0];$("apiState").className=`pill ${row[2]}`;$("apiNote").textContent=row[1]}
function renderSchedule(){const windows=(overview.schedule&&overview.schedule.effective_windows)||[];const rows=windows.length?windows:((overview.schedule&&overview.schedule.rows)||[]);$("scheduleList").innerHTML=rows.map(row=>`<li><span>${html(row.start||row.time)}</span><div><strong>${html(row.label)}</strong><small>${row.cutoff?`本期窗口 ${html(row.start)} 至 ${html(row.cutoff)} · ${row.day_type==="workday"?"工作日":"休息日"}`:(row.enabled?html((row.day_types||[]).join(" / ")):"已停用")}</small></div></li>`).join("")||"<li>暂无计划</li>"}
function renderTasks(){const rows=overview.manual_tasks||[];$("taskList").innerHTML=rows.map(row=>`<div class="task"><strong>${html(row.title)} · ${html(row.status)}</strong><small>${html(row.id)} · ${html(row.outcome||"等待执行")}</small></div>`).join("")||"<p class=\"fine\">暂无手动任务</p>"}
function scheduleRow(row){const day=(row.day_types||["all"])[0];return `<div class="schedule-row" data-schedule-id="${html(row.id)}"><input data-field="label" aria-label="期刊名称" maxlength="16" value="${html(row.label)}"><input data-field="time" aria-label="发布时间" type="time" value="${html(row.time)}"><input data-field="cutoff" aria-label="单期截止时间，可留空" type="time" value="${html(row.cutoff||"")}"><select data-field="day" aria-label="适用日期"><option value="all" ${day==="all"?"selected":""}>每天</option><option value="workday" ${day==="workday"?"selected":""}>工作日</option><option value="restday" ${day==="restday"?"selected":""}>休息日</option></select><label class="inline-check"><input data-field="enabled" type="checkbox" ${row.enabled?"checked":""}>启用</label><button class="secondary compact" type="button" data-remove-schedule>删除</button></div>`}
function windowRow(day,row){return `<div class="window-row" data-window-id="${html(row.id)}" data-window-day="${day}"><input data-field="start" aria-label="开始时间" type="time" value="${html(row.start)}"><span>至</span><input data-field="end" aria-label="结束时间" type="time" value="${html(row.end)}"><select data-field="mode" aria-label="运行模式"><option value="active" ${row.mode==="active"?"selected":""}>活跃</option><option value="light" ${row.mode==="light"?"selected":""}>轻量</option><option value="night" ${row.mode==="night"?"selected":""}>夜间</option></select><button class="secondary compact" type="button" data-remove-window>删除</button></div>`}
function renderOpenaiCosts(){const value=overview.openai_costs||{};const credential=overview.openai_costs_credential||{};const states={missing:"未配置",pending_validation:"待验证",unauthorized:"密钥无效",forbidden:"权限不足",rate_limited:"请求受限",network:"网络失败",organization_mismatch:"组织不匹配",temporary_failure:"暂时不可用",current:"数据有效",stale:"沿用旧值"};$("openaiCostState").textContent=states[value.state]||states[credential.state]||text(value.state||credential.state,"未知");$("openaiCostState").className=`pill ${value.state==="current"?"good":"warn"}`;$("openaiCostValue").textContent=value.complete?`${usd2(value.amount)} ${value.currency||"USD"}`:"-- USD";$("openaiCostNote").textContent=value.complete?`${value.month} UTC 自然月 · ${value.stale?"上次完整快照，当前刷新失败":"完整快照"} · 更新 ${dateTime(value.checked_at)}`:"按 UTC 自然月统计整个所选组织。只有完整翻页成功后才显示数值。"}
function renderForms(){const cfg=activePublic();if(!cfg.news_digest)return;$("maxCalls").value=cfg.news_digest.max_calls_per_issue;$("maxInput").value=cfg.news_digest.max_input_tokens;$("maxOutput").value=cfg.news_digest.max_output_tokens;$("workdayNewsCutoff").value=cfg.news_digest.workday_cutoff||"22:00";$("restdayNewsCutoff").value=cfg.news_digest.restday_cutoff||"20:00";$("allowMissedCatchup").checked=cfg.news_digest.allow_missed_catchup!==false;$("scheduleEditor").innerHTML=(cfg.news_digest.schedules||[]).map(scheduleRow).join("");const effective=(overview.schedule&&overview.schedule.effective_windows)||[];$("newsWindowPreview").innerHTML=effective.map(row=>`<span>${html(row.label)} ${html(row.start)} 至 ${html(row.cutoff)}</span>`).join("")||"<span>当前日期没有启用的期刊</span>";const windows=(cfg.device_policy&&cfg.device_policy.activity_windows)||{};for(const day of ["workday","restday"]){$(`${day}Windows`).innerHTML=(windows[day]||[]).map(row=>windowRow(day,row)).join("")}const gold=cfg.gold_refresh||{};$("goldScheduled").checked=!!gold.scheduled_enabled;$("goldWake").checked=!!gold.wake_enabled;$("goldActive").checked=!!(gold.mode_enabled||{}).active;$("goldLight").checked=!!(gold.mode_enabled||{}).light;$("goldNight").checked=!!(gold.mode_enabled||{}).night;$("goldMinInterval").value=gold.minimum_request_interval_seconds??30;$("goldRecoveryCooldown").value=gold.intraday_recovery_cooldown_seconds??21600;$("goldRecoveryAttempts").value=gold.intraday_recovery_max_attempts_per_day??2;const panel=cfg.panel_display||{};$("showWeekday").checked=!!panel.show_weekday;$("showLunar").checked=!!panel.show_lunar;$("showSolar").checked=!!panel.show_solar_terms;$("showFestivals").checked=!!panel.show_festivals;$("showCodex").checked=!!panel.show_codex_credits;$("showApi").checked=!!panel.show_openai_api_info;const sw=cfg.device_policy.page_switch;$("defaultPage").value=sw.default_page;$("activeIdle").value=sw.active_idle_seconds;$("lightIdle").value=sw.light_idle_seconds;const member=cfg.codex_member||{};const planSelect=$("codexPlan");if(/^PRO [1-9][0-9]{0,5}$/.test(member.plan||"")&&!Array.from(planSelect.options).some(o=>o.value===member.plan)){planSelect.add(new Option(member.plan,member.plan))}planSelect.value=member.plan||"";$("codexStatus").value=member.renewal_status||"unknown";$("codexDate").value=member.valid_until_date||"";const costs=cfg.openai_costs||{};$("openaiPollMinutes").value=costs.poll_interval_minutes??60;$("openaiOrganization").value=costs.organization_id||"";document.querySelectorAll("[data-secret]").forEach(node=>{const status=view.secret_status[node.dataset.secret]||{};node.textContent=status.configured?(status.count?`已配置 ${status.count} 组`:"已配置"):"未配置";node.className=`pill ${status.configured?"good":""}`});if(!$("wifiRows").children.length){$("wifiRows").innerHTML=Array.from({length:5},(_,index)=>`<div class="wifi-row"><input data-wifi-ssid="${index}" placeholder="Wi-Fi ${index+1} 名称"><input data-wifi-pass="${index}" type="password" autocomplete="new-password" placeholder="密码"></div>`).join("")}$("applyBar").hidden=!view.draft}
function renderPolicyForms(){const net=activePublic().device_policy?.network||{};$("recentSuccessFirst").checked=net.recent_success_first!==false;$("wifiCooldown").value=net.failure_cooldown_seconds??300;$("wifiFailureThreshold").value=net.failure_cooldown_threshold??2;$("wifiRediscovery").value=net.rediscovery_rounds??5;renderAnnouncementSettings(activePublic().codex_announcements||{});$("appleSubscriptionEnabled").checked=Boolean(activePublic().apple_subscription?.enabled);$("announcementsEnabled").checked=Boolean(activePublic().codex_announcements?.enabled);$("announcementAnalysisEnabled").checked=Boolean(activePublic().codex_announcements?.analysis_enabled);const cfg=activePublic();const policy=cfg.device_policy||{};const news=policy.news_check||{};const adaptive=policy.adaptive_check||{};const calendar=policy.calendar_overrides||{};$("newsCheckEnabled").checked=news.enabled!==false;$("newsFollowup").value=news.followup_seconds??300;$("newsFollowupPoll").value=news.followup_poll_seconds??60;$("observationSeconds").value=adaptive.observation_seconds??300;$("observationPoll").value=adaptive.observation_poll_seconds??60;$("unknownMaxAge").value=adaptive.unknown_max_age_seconds??1800;$("adaptiveActive").value=formatSteps(adaptive.active);$("adaptiveLight").value=formatSteps(adaptive.light);$("adaptiveNight").value=formatSteps(adaptive.night);$("manualWorkdays").value=formatDates(calendar.manual_workdays);$("manualHolidays").value=formatDates(calendar.manual_holidays)}
function renderSecretStatuses(){const statuses=(view.draft&&view.draft.secret_status)||view.secret_status;document.querySelectorAll("[data-secret]").forEach(node=>{const status=statuses[node.dataset.secret]||{};node.textContent=status.configured?(status.count?`${view.draft?"草稿":"已"}配置 ${status.count} 组`:(view.draft?"草稿已配置":"已配置")):(view.draft?"草稿未配置":"未配置");node.className=`pill ${status.configured?"good":""}`})}
function renderNewsSourceForms(){const cfg=activePublic();const news=cfg.news_digest||{};const sourceMap=news.source_enabled||Object.fromEntries((news.sources||[]).map(id=>[id,true]));document.querySelectorAll("[data-news-source]").forEach(node=>node.checked=sourceMap[node.dataset.newsSource]===true)}
function collectNewsSourceSettings(cfg){const switches=Object.fromEntries(Array.from(document.querySelectorAll("[data-news-source]"),node=>[node.dataset.newsSource,node.checked]));cfg.news_digest.source_enabled=switches;cfg.news_digest.sources=Object.entries(switches).filter(([,enabled])=>enabled).map(([id])=>id);return cfg}
function renderAll(){renderStatus();renderIssue();renderCredential();renderCodexCollector();renderSchedule();renderTasks();renderOpenaiCosts();renderForms();renderNewsSourceForms();renderPolicyForms();renderSecretStatuses()}

function renderCodexCollector(){const state=overview.codex_collector||{};const names={not_started:"未开始",current:"正常",retrying:"重试中",stale:"数据陈旧",unavailable:"状态文件异常"};const reasons={cli_missing:"未找到 Codex 程序",cli_start:"Codex 程序无法启动",rpc_unavailable:"本机额度接口无响应",rpc_error:"本机额度接口报错",missing_7d:"本次没有 7 日额度",push_failed:"提交到本机后台失败",unexpected:"采集出现意外错误"};$("codexCollectorState").textContent=names[state.status]||"未知";$("codexCollectorState").className=`pill ${state.status==="current"?"good":"warn"}`;$("codexCollectorSuccess").textContent=dateTime(state.last_success_at);$("codexCollectorAttempt").textContent=dateTime(state.last_attempt_at);$("codexCollectorNote").textContent=state.status==="current"?"已采集并接收完整的 7 日额度。":state.status==="not_started"?"尚无本机采集记录；请检查采集器是否已启用。":state.status==="unavailable"?"本机采集状态文件无法读取；旧额度保持不变，请检查磁盘和文件权限。":`${reasons[state.reason]||"尚未取得新数据"}。保留上一份有效额度，不将未知值当作 0。${state.next_retry_at?`下次重试 ${dateTime(state.next_retry_at)}。`:""}`}

function markDirty(){formDirty=true;if(overview&&view)renderStatus()}
function isConfigInput(target){const page=target.closest("[data-page-panel]");return target.matches("input,select")&&page&&["settings","accounts"].includes(page.dataset.pagePanel)}
document.querySelector("main").addEventListener("input",event=>{if(isConfigInput(event.target))markDirty()});
document.querySelector("main").addEventListener("change",event=>{if(isConfigInput(event.target))markDirty()});

let previewDevices=[],previewSequence=0,previewRequest=null;
function previewDateTime(epoch){return epoch?new Date(Number(epoch)*1000).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"}):"未知"}
function clearPreview(message){const img=$("previewImage");img.classList.remove("ready");img.removeAttribute("src");if(img.dataset.url){URL.revokeObjectURL(img.dataset.url);delete img.dataset.url}$("exportPreview").hidden=true;$("exportPreview").removeAttribute("href");$("previewMessage").textContent=message;$("previewMessage").hidden=false;$("previewMeta").textContent=""}
async function loadPreviewDevices(){
  const sequence=++previewSequence;if(previewRequest)previewRequest.abort();
  clearPreview("正在读取发布记录");$("previewFrame").setAttribute("aria-busy","false");$("loadPreview").disabled=true;
  try{const data=await api("/preview/devices");if(sequence!==previewSequence)return;
    const select=$("previewDevice"),previous=select.value;previewDevices=data.devices;
    const states={published:"最新成功发布",unpublished:"无发布记录",snapshot_missing:"等待完整快照",snapshot_invalid:"快照校验异常"};
    select.innerHTML=previewDevices.length?previewDevices.map(row=>`<option value="${html(row.id)}">${html(row.label)} (${html(states[row.state]||"来源不可用")}${row.published_at?` ${html(previewDateTime(row.published_at))}`:""})</option>`).join(""):'<option value="">尚未绑定设备</option>';
    if(previewDevices.some(row=>row.id===previous))select.value=previous;
    $("loadPreview").disabled=!previewDevices.length;
    $("cloudCheck").disabled=!previewDevices.length;
    if(previewDevices.length)await loadPreview();else clearPreview("尚未绑定设备。请先在 App 中选择实际设备，再等待正常发布。");
  }catch(error){if(sequence===previewSequence){clearPreview(error.message);$("previewSourceNote").textContent="来源读取失败，请刷新后重试。"}}
}
async function loadPreview(source="published"){
  if(typeof source!=="string")source="published";
  const sequence=++previewSequence;if(previewRequest)previewRequest.abort();previewRequest=new AbortController();
  const img=$("previewImage"),button=$("loadPreview"),device=previewDevices.find(row=>row.id===$("previewDevice").value),page=$("previewPage").value;
  clearPreview("正在渲染所选快照");button.disabled=true;button.textContent="正在渲染";$("previewFrame").setAttribute("aria-busy","true");
  $("previewSourceNote").textContent=source==="unbound"?"未绑定占位诊断，不对应任何设备或账户。":device?`${device.label}${device.publication_kind==="connection_check"?"（连接验收快照，非设备轮询文件）":""}：${device.published_at?`最近成功发布 ${previewDateTime(device.published_at)} (北京时间)`:"无成功发布记录"}。只读取已保存快照，不刷新数据源。`:"尚未选择设备。";
  try{
    if(source==="published"&&!device)throw new Error("尚未绑定设备，无法预览发布内容。");
    const params=new URLSearchParams({device_id:device?.id||"",page,source});
    const response=await fetch(`/api/local-console/preview?${params}`,{signal:previewRequest.signal,credentials:"same-origin",headers:{Accept:"image/png"}});
    if(sequence!==previewSequence)return;
    if(response.status===401){$("loginOverlay").hidden=false;$("loginError").textContent="会话已过期，请从 InkSight 菜单重新打开配置";throw new Error("会话已过期，请从 InkSight 菜单重新打开配置")}
    if(!response.ok){let message="预览失败，请重试";try{const body=await response.json();message=body.detail||body.error||message}catch(_error){}throw new Error(message)}
    if(!(response.headers.get("Content-Type")||"").startsWith("image/png"))throw new Error("预览未返回 PNG，未显示旧图。");
    const blob=await response.blob();if(sequence!==previewSequence)return;
    const url=URL.createObjectURL(blob);img.dataset.url=url;img.src=url;await img.decode();
    if(sequence!==previewSequence){URL.revokeObjectURL(url);return}
    if(img.naturalWidth!==800||img.naturalHeight!==480)throw new Error("预览尺寸异常，应为 800 × 480。");
    img.classList.add("ready");$("previewMessage").hidden=true;
    const published=Number(response.headers.get("X-InkSight-Published-At")),stale=response.headers.get("X-InkSight-Snapshot-Stale")==="1";
    $("previewMeta").textContent=source==="unbound"?"诊断画面：仅缺数据占位，不是设备最新发布。":`${response.headers.get("X-InkSight-Publication-Kind")==="connection_check"?"连接验收快照，不是设备轮询文件。":""}${stale?"旧快照，超过 30 分钟未成功发布。":""}发布及渲染基准：${previewDateTime(published)} (北京时间)。800 × 480 原始像素；设备显示未确认，当前页面未知。`;
    const link=$("exportPreview");link.href=url;link.download=`InkSight-${source}-${page}-${published||"diagnostic"}.png`;link.hidden=false;button.textContent="刷新预览";
  }catch(error){if(sequence!==previewSequence)return;clearPreview(error.name==="AbortError"?"预览已取消":error.message);button.textContent="重试预览"}
  finally{if(sequence===previewSequence){button.disabled=!previewDevices.length;$("previewFrame").setAttribute("aria-busy","false")}}
}
async function loadFirmware(){return firmwareController.refresh()}
const firmwareController=createFirmwareController({api});
firmwareController.subscribe(state=>{
  firmwareCheck=state.data?.preflight||null;
  lastBuild=state.canFlash?state.build:null;
  $("buildFirmware").disabled=!state.canBuild;
  $("buildFirmware").textContent=['queued','running'].includes(state.build?.status)?"构建中…":"构建固件";
  $("openFlash").disabled=!state.canFlash;
  $("cancelBuild").hidden=!['queued','running'].includes(state.build?.status);
  let label=state.error?"准备检查失败，请重试":state.checking?"正在检查准备条件":state.preparing?"正在准备"+(state.preparing.kind==='fonts'?'字体':'构建工具'):state.data?.preflight.ready?"可以构建":"准备条件不完整";
  if(!state.error&&state.build&&!state.checking)label=state.build.stale?"配置或源码已变化，请重新构建":firmwareStatus(state.build.status);
  if(!state.error&&['queued','running'].includes(state.build?.status))label=firmwareStatus(state.build.status);
  $("firmwareState").textContent=label;
  $("firmwareState").className='pill '+(state.error||!state.data?.preflight.ready?'warn':'good');
  lastFlash=state.data?.history.flashes?.[0]||null;
  $("prepareRollback").disabled=state.checking||!lastFlash||!(lastFlash.install_mode==="update"&&lastFlash.backup_available&&["completed","network_timeout","failed","waiting_heartbeat"].includes(lastFlash.status));
  const rollback=state.data?.history.rollbacks?.[0];
  if(rollback&&["written_unconfirmed","completed"].includes(rollback.status)){
    $("prepareRollback").disabled=true;
    $("firmwareState").textContent=rollback.status==="completed"?"回退与旧版心跳已验证":"回退已校验，待实体屏确认";
  }
});
document.addEventListener('inksight:firmware',()=>loadFirmware());
window.addEventListener('online',()=>loadFirmware());
window.addEventListener('focus',()=>loadFirmware());
document.addEventListener('visibilitychange',()=>{if(!document.hidden)loadFirmware()});
const firmwareEvents=typeof BroadcastChannel==='undefined'?null:new BroadcastChannel('inksight-firmware-'+location.port);
if(firmwareEvents)firmwareEvents.addEventListener('message',()=>firmwareController.refresh({invalidate:true}));
async function loadAll(){firmwareController.invalidate();try{overview=await api("/overview");view=await api("/config");formDirty=false;renderAll();await loadPreviewDevices();await loadFirmware();document.dispatchEvent(new Event("inksight:loaded"))}catch(error){await loadFirmware();throw error}}
async function bootstrap(){try{await window.inkSightEntry;const data=await api("/bootstrap");csrf=data.csrf_token;$("loginOverlay").hidden=true;await loadAll()}catch(error){$("loginOverlay").hidden=false;$("loginError").textContent=error.message}}

$("refresh").addEventListener("click",async()=>{try{await loadAll();toast("状态已刷新")}catch(error){toast(error.message,true)}});
$("loadPreview").addEventListener("click",loadPreview);
$("cloudCheck").addEventListener('click',async()=>{
  const button=$("cloudCheck");if(button.disabled)return;button.disabled=true;
  try{
    const check=await api('/cloud/connection-check');
    if(!confirm('在当前已应用的 WebDAV 目录创建唯一测试文件并回读？不会覆盖既有文件，不启动自动发布或调用付费模型。临时探针会清理，完整快照保留供预览，不作为设备轮询文件。'))return;
    $("cloudCheckState").textContent='正在上传、回读并核对内容；这不代表设备已显示。';
    const result=await api('/cloud/connection-check',{method:'POST',body:JSON.stringify({device_id:$("previewDevice").value,confirmation_token:check.confirmation_token})});
    $("cloudCheckState").textContent=`上传及 SHA256 回读通过；探针${result.task.probe_cleaned?'已清理':'需清理'}，临时分片${result.task.part_cleaned?'已清理':'需清理'}。保留 1 份完整快照供预览；${result.task.objects[1].move_supported?'服务端 MOVE 成功':'使用直接 PUT 回退，不声称原子替换'}。设备显示未确认。`;
    await loadPreviewDevices();
  }catch(error){$("cloudCheckState").textContent='连接验收失败，旧成功快照保留。'+error.message;toast(error.message,true)}
  finally{button.disabled=!previewDevices.length}
});
$("previewDevice").addEventListener("change",()=>loadPreview());
$("previewPage").addEventListener("change",()=>loadPreview());
$("previewUnbound").addEventListener("click",()=>loadPreview("unbound"));
$("addSchedule").addEventListener("click",()=>{$("scheduleEditor").insertAdjacentHTML("beforeend",scheduleRow({id:stableId("issue"),label:"新一期",time:"12:00",cutoff:"",enabled:true,day_types:["all"]}));markDirty()});
$("scheduleEditor").addEventListener("click",event=>{const button=event.target.closest("[data-remove-schedule]");if(button){button.closest("[data-schedule-id]").remove();markDirty()}});
document.querySelectorAll("[data-add-window]").forEach(button=>button.addEventListener("click",()=>{const day=button.dataset.addWindow;$(`${day}Windows`).insertAdjacentHTML("beforeend",windowRow(day,{id:stableId(day),start:"09:00",end:"18:00",mode:"active"}));markDirty()}));
document.querySelectorAll(".window-editor").forEach(editor=>editor.addEventListener("click",event=>{const button=event.target.closest("[data-remove-window]");if(button){button.closest("[data-window-id]").remove();markDirty()}}));

function collectSettings(){const cfg=activePublic();cfg.apple_subscription={enabled:$("appleSubscriptionEnabled").checked};cfg.codex_announcements.enabled=$("announcementsEnabled").checked;cfg.codex_announcements.analysis_enabled=$("announcementAnalysisEnabled").checked;collectAnnouncementSettings(cfg.codex_announcements);cfg.news_digest.max_calls_per_issue=Number($("maxCalls").value);if(cfg.reserved&&cfg.reserved.news)cfg.reserved.news.max_calls_per_issue=cfg.news_digest.max_calls_per_issue;cfg.news_digest.max_input_tokens=Number($("maxInput").value);cfg.news_digest.max_output_tokens=Number($("maxOutput").value);cfg.news_digest.allow_missed_catchup=$("allowMissedCatchup").checked;cfg.news_digest.workday_cutoff=$("workdayNewsCutoff").value;cfg.news_digest.restday_cutoff=$("restdayNewsCutoff").value;cfg.news_digest.schedules=Array.from(document.querySelectorAll("[data-schedule-id]"),row=>{const item={id:row.dataset.scheduleId,label:row.querySelector('[data-field="label"]').value.trim(),time:row.querySelector('[data-field="time"]').value,enabled:row.querySelector('[data-field="enabled"]').checked,day_types:[row.querySelector('[data-field="day"]').value]};const cutoff=row.querySelector('[data-field="cutoff"]').value;if(cutoff)item.cutoff=cutoff;return item});for(const day of ["workday","restday"]){cfg.device_policy.activity_windows[day]=Array.from(document.querySelectorAll(`[data-window-day="${day}"]`),row=>({id:row.dataset.windowId,start:row.querySelector('[data-field="start"]').value,end:row.querySelector('[data-field="end"]').value,mode:row.querySelector('[data-field="mode"]').value}))}cfg.gold_refresh.scheduled_enabled=$("goldScheduled").checked;cfg.gold_refresh.wake_enabled=$("goldWake").checked;cfg.gold_refresh.mode_enabled={active:$("goldActive").checked,light:$("goldLight").checked,night:$("goldNight").checked};cfg.gold_refresh.minimum_request_interval_seconds=Number($("goldMinInterval").value);cfg.gold_refresh.intraday_recovery_cooldown_seconds=Number($("goldRecoveryCooldown").value);cfg.gold_refresh.intraday_recovery_max_attempts_per_day=Number($("goldRecoveryAttempts").value);cfg.panel_display.show_weekday=$("showWeekday").checked;cfg.panel_display.show_lunar=$("showLunar").checked;cfg.panel_display.show_solar_terms=$("showSolar").checked;cfg.panel_display.show_festivals=$("showFestivals").checked;cfg.panel_display.show_codex_credits=$("showCodex").checked;cfg.panel_display.show_openai_api_info=$("showApi").checked;cfg.device_policy.page_switch.default_page=$("defaultPage").value;cfg.device_policy.page_switch.active_idle_seconds=Number($("activeIdle").value);cfg.device_policy.page_switch.light_idle_seconds=Number($("lightIdle").value);return cfg}
function collectPolicySettings(cfg){const policy=cfg.device_policy;policy.network={...policy.network,recent_success_first:$("recentSuccessFirst").checked,failure_cooldown_seconds:Number($("wifiCooldown").value),failure_cooldown_threshold:Number($("wifiFailureThreshold").value),rediscovery_rounds:Number($("wifiRediscovery").value)};policy.news_check={enabled:$("newsCheckEnabled").checked,followup_seconds:Number($("newsFollowup").value),followup_poll_seconds:Number($("newsFollowupPoll").value)};policy.adaptive_check={observation_seconds:Number($("observationSeconds").value),observation_poll_seconds:Number($("observationPoll").value),unknown_max_age_seconds:Number($("unknownMaxAge").value),active:parseSteps($("adaptiveActive").value,"活跃模式阶梯"),light:parseSteps($("adaptiveLight").value,"轻量模式阶梯"),night:parseSteps($("adaptiveNight").value,"夜间模式阶梯")};const manualWorkdays=parseDates($("manualWorkdays").value,"手动工作日");const manualHolidays=parseDates($("manualHolidays").value,"手动休息日");if(manualWorkdays.some(value=>manualHolidays.includes(value)))throw new Error("同一天不能同时设为手动工作日和手动休息日");policy.calendar_overrides={manual_workdays:manualWorkdays,manual_holidays:manualHolidays};return cfg}
async function save(publicConfig,secretUpdates={}){const expectedRevision=view&&view.draft&&view.draft.revision;view=await api("/config/draft",{method:"PUT",body:JSON.stringify({public:publicConfig,secret_updates:secretUpdates,expected_revision:expectedRevision||null})});overview=await api("/overview");formDirty=false;renderAll();toast("草稿已保存，尚未应用")}
$("saveDraft").addEventListener("click",async()=>{try{await save(collectNewsSourceSettings(collectPolicySettings(collectSettings())))}catch(error){toast(error.message,true)}});
$("discardDraft").addEventListener("click",async()=>{try{view=await api("/config/draft",{method:"DELETE",body:JSON.stringify({expected_revision:view&&view.draft&&view.draft.revision})});overview=await api("/overview");formDirty=false;renderAll();toast("草稿已放弃")}catch(error){toast(error.message,true)}});
$("applyDraft").addEventListener("click",async()=>{if(!confirm("确认应用这份草稿？运行时设置供后续任务读取。Wi-Fi 列表仅用于首次安装；兼容升级保留设备原网络，不代替单独配网。"))return;try{firmwareController.invalidate();view=await api("/config/apply",{method:"POST",body:JSON.stringify({expected_revision:view&&view.draft&&view.draft.revision})});overview=await api("/overview");formDirty=false;renderAll();firmwareEvents?.postMessage("changed");await firmwareController.refresh({invalidate:true});toast("配置已经应用，变更的密钥需单独验证")}catch(error){await loadFirmware();toast(error.message,true)}});
$("saveAccounts").addEventListener("click",async()=>{try{const cfg=activePublic();const plan=$("codexPlan").value;if(plan){cfg.codex_member={plan,renewal_status:$("codexStatus").value,valid_until_date:$("codexDate").value||null,precision:"date",source:"manual"}}else{cfg.codex_member={}}cfg.openai_costs.poll_interval_minutes=Number($("openaiPollMinutes").value);cfg.openai_costs.organization_id=$("openaiOrganization").value.trim()||null;const updates={};const fields=[["news_deepseek_api_key","newsKey","clearNewsKey"],["deepseek_api_key","deepseekKey","clearDeepseekKey"],["goldapi_key","goldKey","clearGoldKey"],["openai_admin_api_key","openaiAdminKey","clearOpenaiKey"]];for(const [name,id,clearId] of fields){if($(clearId).checked&&$(id).value)throw new Error("同一项不能同时替换和清除");if($(clearId).checked)updates[name]="";else if($(id).value)updates[name]=$(id).value}const cloudValues=["cloudUrl","cloudUser","cloudPassword"].map(id=>$(id).value);if($("clearCloud").checked&&cloudValues.some(Boolean))throw new Error("云端凭据不能同时替换和清除");if($("clearCloud").checked){updates.cloud_base_url="";updates.cloud_user="";updates.cloud_password=""}else{[["cloud_base_url","cloudUrl"],["cloud_user","cloudUser"],["cloud_password","cloudPassword"]].forEach(([name,id])=>{if($(id).value)updates[name]=$(id).value})}const networks=Array.from({length:5},(_,index)=>({ssid:document.querySelector(`[data-wifi-ssid="${index}"]`).value.trim(),password:document.querySelector(`[data-wifi-pass="${index}"]`).value})).filter(row=>row.ssid||row.password);if($("clearWifi").checked&&networks.length)throw new Error("Wi-Fi 不能同时替换和清空");if($("clearWifi").checked)updates.wifi_networks=[];else if(networks.length){if(networks.some(row=>!row.ssid))throw new Error("Wi-Fi 密码不能脱离名称单独填写");updates.wifi_networks=networks}await save(cfg,updates);["newsKey","deepseekKey","goldKey","openaiAdminKey","cloudUrl","cloudUser","cloudPassword"].forEach(id=>$(id).value="");document.querySelectorAll("[data-wifi-ssid],[data-wifi-pass]").forEach(input=>input.value="");["clearNewsKey","clearDeepseekKey","clearGoldKey","clearOpenaiKey","clearCloud","clearWifi"].forEach(id=>$(id).checked=false);showPage("settings")}catch(error){toast(error.message,true)}});
function appliedKeyReady(name){if(formDirty||(view&&view.draft&&(view.draft.changed_secret_fields||[]).includes(name))){toast("这项密钥仍在草稿中。请先保存并应用草稿，再进行验证。",true);return false}return true}
$("validateNewsKey").addEventListener("click",async()=>{if(!appliedKeyReady("news_deepseek_api_key"))return;if(!confirm("验证当前已经应用的新闻密钥？这会调用 DeepSeek 的余额查询接口，不会生成内容或产生模型费用。"))return;try{await api("/credentials/news/validate",{method:"POST"});await loadAll();toast("新闻密钥验证通过")}catch(error){await loadAll();toast(error.message,true)}});
$("verifyOpenaiCosts").addEventListener("click",async()=>{if(!appliedKeyReady("openai_admin_api_key"))return;if(!confirm("验证当前已经应用的 OpenAI Admin API Key，并查询一次当前 UTC 月组织费用？请求只读取费用，不会创建模型任务或资源。"))return;try{await api("/openai-costs/verify",{method:"POST"});await loadAll();toast("费用密钥验证通过，月消费已更新")}catch(error){await loadAll();toast(error.message,true)}});
$("refreshOpenaiCosts").addEventListener("click",async()=>{if(!confirm("立即刷新当前 UTC 月组织费用？60 秒内的重复请求会被合并。"))return;try{await api("/openai-costs/refresh",{method:"POST"});await loadAll();toast("月消费已刷新")}catch(error){await loadAll();toast(error.message,true)}});

$("newIssue").addEventListener("click",async()=>{try{const data=await api("/manual-issues/preflight");const g=data.generation;pendingIssueKey=(crypto.randomUUID?crypto.randomUUID():`browser-${Date.now()}-${Math.random().toString(16).slice(2)}`);$("issuePreflight").innerHTML=`<div><span>模型</span><strong>${text(g.model)}</strong></div><div><span>最多调用</span><strong>${text(g.max_calls_per_issue)} 次</strong></div><div><span>Token 限制</span><strong>${text(g.max_input_tokens)} / ${text(g.max_output_tokens)}</strong></div><div><span>无 API 时</span><strong>${data.fallback==="daily_message"?"本地每日寄语":"保留有效内容"}</strong></div>`;$("confirmIssue").checked=false;$("runIssue").disabled=true;$("issueOverlay").hidden=false}catch(error){toast(error.message,true)}});
$("confirmIssue").addEventListener("change",event=>$("runIssue").disabled=!event.target.checked);
$("runIssue").addEventListener("click",async()=>{try{$("runIssue").disabled=true;const data=await api("/manual-issues",{method:"POST",body:JSON.stringify({idempotency_key:pendingIssueKey,title:"手动生成"})});localStorage.setItem("inksight_last_issue",data.task.id);$("issueOverlay").hidden=true;toast("任务已记录，正在后台执行");await loadAll();pollTask(data.task.id)}catch(error){toast(error.message,true);$("runIssue").disabled=false}});
async function pollTask(taskId){for(let i=0;i<30;i+=1){await new Promise(resolve=>setTimeout(resolve,2000));try{const data=await api(`/manual-issues/${encodeURIComponent(taskId)}`);if(!["queued","running"].includes(data.task.status)){await loadAll();toast(data.task.status==="completed"?"新一期任务已完成":"任务未完成，请查看操作记录",data.task.status!=="completed");return}}catch(error){toast(error.message,true);return}}}

$("buildFirmware").addEventListener("click",async()=>{try{await firmwareController.start(()=>confirm("开始本机固件构建？按刚检查的配置与工具生成，不会连接或写入 USB 设备。"));firmwareEvents?.postMessage("changed")}catch(error){toast(error.message,true)}});
$("cancelBuild").addEventListener("click",async()=>{try{if(confirm("取消当前固件构建？不会写入设备，已有可用固件保留。"))await firmwareController.stopBuild()}catch(error){toast(error.message,true)}});
async function pollBuild(){return loadFirmware()}
$("openFlash").addEventListener("click",async()=>{if(!lastBuild)return;try{const data=await api("/firmware/devices");if(!data.devices.length)throw new Error("没有检测到可用的 USB 串口");$("deviceSelect").innerHTML=data.devices.map(row=>`<option value="${html(row.id)}">${html(row.label)} · ${html(row.path_hint)}</option>`).join("");$("flashSummary").innerHTML=`<div><span>固定目标</span><strong>${html(lastBuild.target)}</strong></div><div><span>芯片</span><strong>${html(lastBuild.chip)}</strong></div><div><span>配置指纹</span><strong>${html(lastBuild.config_fingerprint)}</strong></div><div><span>Wi-Fi</span><strong>${html(lastBuild.wifi_count)} 组</strong></div>`;flashPlan=null;$("flashConfirmBlock").hidden=true;$("identifyActions").hidden=false;$("flashOverlay").hidden=false}catch(error){toast(error.message,true)}});
$("identifyDevice").addEventListener("click",async()=>{
  try {
    $("identifyDevice").disabled=true;
    $("installMode").disabled=true;$("deviceSelect").disabled=true;
    const response=await api("/firmware/flash-plans",{method:"POST",body:JSON.stringify({
      build_id:lastBuild.id,device_id:$("deviceSelect").value,install_mode:$("installMode").value})});
    let plan=response.plan;
    while(["queued","running"].includes(plan.status)){
      $("identifyDevice").textContent=plan.progress||"只读核对与备份中";
      await new Promise(resolve=>setTimeout(resolve,1500));
      plan=(await api(`/firmware/flash-plans/${encodeURIComponent(plan.id)}`)).plan;
    }
    if(plan.status!=="ready")throw new Error(plan.error||"核对未完成，未写入设备");
    flashPlan=plan;
    $("flashSummary").innerHTML+=`<div><span>设备指纹</span><strong>${html(plan.device_fingerprint)}</strong></div><div><span>Flash 容量</span><strong>${html(plan.flash_size)}</strong></div><div><span>模式与分区</span><strong>${html(plan.install_mode)} / ${html(plan.partition_state)}</strong></div><div><span>固件摘要</span><strong>${html(plan.artifact_sha256.slice(0,12))}</strong></div><div><span>备份</span><strong>已逐项校验，确认后会再备份最新状态</strong></div><div><span>确认期限</span><strong>${dateTime(plan.expires_at)}</strong></div>`;
    $("flashScope").textContent=plan.scope;$("identifyActions").hidden=true;
    $("flashConfirmBlock").hidden=false;$("confirmFlash").checked=false;$("runFlash").disabled=true;
  } catch(error){flashPlan=null;toast(error.message,true)}
  finally {$("identifyDevice").disabled=false;$("identifyDevice").textContent="核对设备与分区";$("installMode").disabled=false;$("deviceSelect").disabled=false}
});
$("confirmFlash").addEventListener("change",event=>$("runFlash").disabled=!event.target.checked);
$("runFlash").addEventListener("click",async()=>{if(!flashPlan)return;try{$("runFlash").disabled=true;const data=await api("/firmware/flashes",{method:"POST",body:JSON.stringify({plan_id:flashPlan.id,confirmation_token:flashPlan.confirmation_token})});localStorage.setItem("inksight_last_flash",data.task.id);localStorage.removeItem("inksight_last_rollback");$("flashOverlay").hidden=true;$("firmwareState").textContent="正在刷写";toast("刷写已开始，请勿拔出设备");document.dispatchEvent(new Event('inksight:firmware'));pollFlash(data.task.id)}catch(error){toast(error.message,true);$("runFlash").disabled=false}});
async function pollFlash(taskId){for(let i=0;i<240;i+=1){await new Promise(resolve=>setTimeout(resolve,3000));try{const data=await api(`/firmware/flashes/${encodeURIComponent(taskId)}`);const status=data.task.status;if(status==="waiting_heartbeat"){$("firmwareState").textContent="写入已校验，等待设备联网";$("prepareRollback").disabled=!(data.task.install_mode==="update"&&data.task.backup_available);continue}if(!["queued","running"].includes(status)){if(status==="completed"){toast("写入校验与设备联网回执均已确认；实体屏仍需人工核对");$("firmwareState").textContent="刷写已验证"}else if(status==="network_timeout"){toast("写入已校验，但设备未在时限内联网",true);$("firmwareState").textContent="联网待检查"}else{toast(data.task.error||"刷写失败，请先核对备份",true);$("firmwareState").textContent="刷写失败"}await loadFirmware();return}}catch(error){toast(error.message,true);return}}}

$("prepareRollback").addEventListener("click",async()=>{if(!lastFlash)return;try{const data=await api("/firmware/devices");if(!data.devices.length)throw new Error("没有检测到可用的 USB 串口");$("rollbackDeviceSelect").innerHTML=data.devices.map(row=>`<option value="${html(row.id)}">${html(row.label)} · ${html(row.path_hint)}</option>`).join("");$("rollbackSummary").innerHTML=`<div><span>上次更新</span><strong>${html(lastFlash.id)}</strong></div><div><span>设备指纹</span><strong>${html(lastFlash.device_fingerprint)}</strong></div>`;rollbackPlan=null;$("rollbackConfirmBlock").hidden=true;$("rollbackIdentifyActions").hidden=false;$("rollbackOverlay").hidden=false}catch(error){toast(error.message,true)}});
$("identifyRollback").addEventListener("click",async()=>{if(!lastFlash)return;try{$("identifyRollback").disabled=true;const data=await api("/firmware/rollback-plans",{method:"POST",body:JSON.stringify({flash_id:lastFlash.id,device_id:$("rollbackDeviceSelect").value})});rollbackPlan=data.plan;$("rollbackSummary").innerHTML+=`<div><span>已核对设备</span><strong>${html(rollbackPlan.device_fingerprint)} · ${html(rollbackPlan.flash_size)}</strong></div><div><span>原始启动项摘要</span><strong>${html(rollbackPlan.restore_ota_sha256.slice(0,12))}</strong></div>`;$("rollbackScope").textContent=rollbackPlan.scope;$("rollbackIdentifyActions").hidden=true;$("rollbackConfirmBlock").hidden=false;$("confirmRollback").checked=false;$("runRollback").disabled=true}catch(error){toast(error.message,true)}finally{$("identifyRollback").disabled=false}});
$("confirmRollback").addEventListener("change",event=>$("runRollback").disabled=!event.target.checked);
$("runRollback").addEventListener("click",async()=>{if(!rollbackPlan)return;try{$("runRollback").disabled=true;const data=await api("/firmware/rollbacks",{method:"POST",body:JSON.stringify({plan_id:rollbackPlan.id,confirmation_token:rollbackPlan.confirmation_token})});localStorage.setItem("inksight_last_rollback",data.task.id);$("rollbackOverlay").hidden=true;$("firmwareState").textContent="正在回退";toast("回退已开始，请勿拔出设备");pollRollback(data.task.id)}catch(error){toast(error.message,true);$("runRollback").disabled=false}});
async function pollRollback(taskId){for(let i=0;i<240;i+=1){await new Promise(resolve=>setTimeout(resolve,3000));try{const data=await api(`/firmware/rollbacks/${encodeURIComponent(taskId)}`);const status=data.task.status;if(["queued","running"].includes(status))continue;if(status==="written_unconfirmed"){$("firmwareState").textContent="回退已校验，等待旧版心跳或实体屏确认";$("prepareRollback").disabled=true;continue}if(status==="completed"){$("firmwareState").textContent="回退与旧版心跳已验证";toast("回退与旧版设备心跳均已确认");localStorage.removeItem("inksight_last_flash");$("prepareRollback").disabled=true;return}toast(data.task.error||"回退未完成，备份仍保留",true);$("firmwareState").textContent="回退需检查";return}catch(error){toast(error.message,true);return}}toast("尚未收到旧版心跳，请确认设备实际联网与上屏",true)}

bootstrap();

// Public post text is always textContent. Links have an exact author/status
// allowlist, independent of the general-purpose URL helper above.
function renderAnnouncementDiagnostics(result){
  const root=$("announcementSummary");root.replaceChildren();
  const stamp=value=>value?new Date(Number(value)*1000).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}):"未知";
  const sourceStates={current:"正常",no_links:"页面可读，未发现原帖链接",disabled:"未启用",not_checked:"尚未查询",dns:"域名解析失败",connection:"连接失败",connect_timeout:"连接超时",read_timeout:"读取超时",timeout:"请求超时",tls_certificate:"证书校验失败",tls_handshake:"TLS 握手失败",decode:"文本解码失败",invalid_json:"响应格式不符",http_error:"HTTP 请求失败",robots_disallowed:"站点不允许抓取",robots_cooldown:"等待站点要求的间隔",unknown_network:"网络故障，具体原因未知"};
  const reasons={aggregate_prediction_not_announcement:"历史均值或预测，不作为公告",tentative_accepted:"本人弱预告，按可能显示",user_confirmed:"此账户已确认收到",candidate_not_trusted:"候选作者，尚不可独立上屏",selected:"当前预告",expired:"已过期",fulfilled:"已完成公告",retracted:"已撤回",uncertain:"时间已撤下",pending:"可信计划",
    codex_scope_missing:"缺少可核验的 Codex 系列背景",future_intent_missing:"未明确说明未来计划",event_kind_missing:"未识别重置计划",
    timezone_missing_or_ambiguous:"时区未说明或冲突，保留时间待定",date_missing:"日期未说明，保留时间待定",request_or_joke:"请求或玩笑，不采用",
    conditional_or_uncertain:"假设或不确定表述，不采用",negative_or_past_not_a_forecast:"取消或事后说明，不作未来预告",
    parent_date_crosses_day:"回复跨日，未借用父帖日期",first_seen_unknown:"旧记录缺少首次发现时间，无法追溯",collected_after_deadline:"首次记录已晚于截止时间"};
  const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text;return el};
  const section=(title,rows)=>{const box=node("section","");box.append(node("h3",title));const dl=node("dl","");
    for(const [label,value] of rows){const pair=node("div","");pair.append(node("dt",label),node("dd",String(value??"--")));dl.append(pair)}box.append(dl);root.append(box)};
  section("采集状态（北京时间）",[["状态",result.enabled?(sourceStates[result.state]||result.state||"尚未查询"):"未启用"],["最后尝试",stamp(result.last_attempt_at)],
    ["最后成功",stamp(result.last_success_at)],["下次查询（当前计划）",stamp(result.next_query_at)],
    ["最近失败",result.last_error?`${result.last_error.stage} · ${result.last_error.reason}${result.last_error.status?` · HTTP ${result.last_error.status}`:""}`:"无已记录失败"]]);
  for(const [name,source] of Object.entries(result.auxiliary_sources||{}))section(name==="whenreset"?"whenreset 辅助来源":"nextreset 辅助来源",
    [["状态",source.enabled?(sourceStates[source.state]||source.state):"未启用"],["最后尝试",stamp(source.last_attempt_at)],["最后成功",stamp(source.last_success_at)],
     ["下次允许查询",stamp(source.next_allowed_at)],["最近失败",source.last_error?`${source.last_error.stage} · ${source.last_error.reason}${source.last_http_status?` · HTTP ${source.last_http_status}`:""}`:"无已记录失败"]]);
  section("来源身份与查询",(result.source_authors||[]).map(row=>[row.handle,`${row.trust==="trusted"?"可信":"候选（不上屏）"} · ${row.enabled?"启用":"关闭"}`]));
  section("事件补查",(result.event_checks||[]).slice(-10).map(row=>[`${row.phase} · ${row.reason}`,row.attempted_at?`已核查 ${stamp(row.attempted_at)}`:row.closed_reason||`计划 ${stamp(row.at)}`]));
  const analysis=result.analysis||{};
  const attempts=analysis.attempts||[];
  const lastFailure=[...attempts].reverse().find(row=>row.state==="failed");
  const analysisLabels={local_rules_success:"原文明示，已本地识别",success:"分析已通过",model_http_401:"模型授权待核对",model_http_403:"模型授权待核对",model_http_429:"等待服务限流解除"};
  const stageLabels={transport:"连接模型",response_usage:"核对返回用量",response_choices:"核对返回结构",response_finish:"检查返回是否完整",response_json:"解析返回格式",event_validation:"核对原文证据"};
  const fieldLabels={plans:"适用套餐",count:"发放次数",time:"时间依据",root_post_id:"回复关系",stages:"发放阶段",usage:"返回用量",finish_reason:"输出是否截断",content:"返回内容",evidence:"原文证据",event:"事件内容",response:"服务返回"};
  const ruleLabels={unsupported_scope:"套餐标记不受支持",scope_not_verified:"套餐缺少对应原文证据",count_not_literal:"次数没有直接证据",nonliteral_field_evidence:"字段证据不属于本条事件",model_truncated_or_incomplete:"返回未完成或被截断",invalid_json:"返回不是完整的规定格式",model_blank:"返回内容为空",unverified_event_source:"原帖或回复关系未核实",negative_grant_not_future:"原文是否定或取消，不能作为未来发放",historical_completion_not_future:"原文说明已完成，不能作为未来发放"};
  section("分析与展示",[["抓取",result.last_success_at?"原文已抓取":"尚未抓取成功"],["分析",analysisLabels[analysis.last_result]||(String(analysis.last_result||"").startsWith("analysis_")?"分析未通过校验":"尚无已通过的分析记录")],
    ["待处理事件",analysis.pending||0],["当前展示",result.selected_event?"已选中公开预告":(result.processing||[])[0]?.outcome==="user_confirmed"?"此账户已确认本轮，已收起该提醒":(result.processing||[])[0]?.outcome==="display_ended_unconfirmed"?"显示期限结束，未确认完成":"没有当前有效预告"],
    ["最近分析失败",lastFailure?`${stageLabels[lastFailure.stage]||"分析检查"}：${ruleLabels[lastFailure.rule]||"该项未通过检查"}；需核对${fieldLabels[lastFailure.field]||"返回内容"}`:"旧版未保存具体失败细节，不能倒推原因"],
    ["付费次数限制","每个实质事件最多3次，重启或重复查询不重新计数"]]);
  for(const row of (result.personal_confirmations||[]).slice(-5))section("个人到账确认",[["确认来源","用户确认，非自动检测"],["确认记录时间",stamp(row.recorded_at)],["实际到账时刻 / 次数","未据此推断"]]);
  for(const row of (result.confirmable_events||[]).slice(-4)){
    const button=node("button",row.kind==="reset_grant"?"此条我已收到":"此轮我已确认重置");button.type="button";button.className="secondary compact";
    button.addEventListener("click",async()=>{button.disabled=true;try{await api("/codex-announcements/received",{method:"POST",body:JSON.stringify({event_id:row.event_id,revision:row.revision})});toast("已记录你的确认；不会操作重置机会");$("readAnnouncements").click()}catch(error){toast(error.message,true);button.disabled=false}});
    root.append(node("p",`公开预告 ${row.post_id} · 只记录本账户确认`),button);
  }
  const historical=node("details");historical.append(node("summary","历史预告与撤下原因"));
  for(const row of (result.event_history||[]).slice(-20).reverse()){
    const description=row.outcome==="expired_not_confirmed"?"显示期限结束，未确认完成":row.status==="fulfilled"?"官方完成":row.status==="retracted"?"官方撤回":"历史识别记录，不代表仍在展示";
    historical.append(node("p",`${stamp(row.published_at)} · ${description}`));
    if(typeof row.source_url==="string"&&/^https:\/\/(?:x\.com|twitter\.com)\/[A-Za-z0-9_]{1,15}\/status\/[0-9]{5,24}$/.test(row.source_url)){const link=node("a","查看历史原文");link.href=row.source_url;link.target="_blank";link.rel="noreferrer noopener";historical.append(link);}
  }
  root.append(historical);
  const days=Object.entries(result.daily_runs||{}).slice(-3);
  section("每日查询记录",days.map(([slot,row])=>[slot,`首次开始 ${stamp(row.first_started_at)}；首次成功 ${stamp(row.first_success_at)}；最后成功 ${stamp(row.last_success_at)}`]));
  section("已退休的核验线索",(result.retired_originals||[]).slice(-8).map(row=>[row.id,"超出核验时效，保留历史，不占用新消息核验次数"]));
  section("个人额度回升观察",(result.account_observation?.quota_observations||[]).map(row=>[row.text,`${stamp(row.at)} · ${row.context==="same_window"?"同一窗口":"窗口或套餐已变化"}；原因未确认，不关闭预告`]));
  section("个人次数观察",(result.account_observation?.observations||[]).map(row=>[row.text,`${stamp(row.at)} · 不归因于特定预告`]));
  for(const [name,row] of Object.entries(result.source_statuses||{}))section(name,[["来源核验",row.reason||row.state],["最近检查",stamp(row.at)],["新增 / 重复线索",`${row.new_links??"--"} / ${row.duplicate_links??"--"}`]]);
  const publication=result.publication||{};
  const receipt=publication.device_receipts||{};
  section("设备网络回执",[["匹配状态",receipt.state||"未知"],["原因",receipt.reason||"按事件、修订和数据版本匹配；不代表实屏观察"]]);
  root.append(node("p",publication.matching_verified_publications?.length?"当前预告已进入云端回读成功的快照；没有设备实屏送达回执。":"尚无当前预告的云端回读记录；后台识别和设备显示分别验收。"));
  for(const row of (result.recent_candidates||[]).slice(0,12)){
    const item=node("article","");item.append(node("h3",reasons[row.outcome]||reasons[row.reason]||row.reason||"未采用"));
    if(row.display_label)item.append(node("p",row.display_label));
    item.append(node("p",row.text||""),node("p",`原帖 ${stamp(row.published_at)} · 首次发现 ${stamp(row.first_seen_at)} · 最近发现 ${stamp(row.last_seen_at)} · 首次识别 ${stamp(row.first_recognized_at)}`));
    if(reasons[row.reason])item.append(node("p",reasons[row.reason]));
    if(row.timing_evidence)item.append(node("p",reasons[row.timing_evidence]||"已记录抓取时间；账户额度变动不能单独证明该公告兑现。"));
    const author=row.source_author||result.target_handle||"thsottiaux", url=row.source_url;
    if(/^[A-Za-z0-9_]{1,15}$/.test(author)&&/^[0-9]{5,24}$/.test(row.post_id||"")&&["x.com","twitter.com"].some(host=>url===`https://${host}/${author}/status/${row.post_id}`)){
      const link=node("a","查看作者原文");link.href=url;link.target="_blank";link.rel="noopener noreferrer";item.append(link)
    }root.append(item)
  }
}

$("readAutomationStatus").addEventListener("click",async()=>{try{const result=await api("/automation");const a=result.apple||{};const n=result.announcements||{};$("automationStatus").textContent=[`订阅：${a.enabled?"已启用":"已关闭"} · ${text(a.label)}`,`最近成功：${bjDateTime(a.last_success_at)}；最近尝试：${bjDateTime(a.last_attempt_at)}`,`下次检查：${bjDateTime(a.next_check_at)}；来源：${text(a.source)}`,`订阅状态：${text(a.summary)}；说明：${text(a.last_error)}`,`预告：${n.enabled?"已启用":"已关闭"} · ${text(n.state)}`,`最近成功：${bjDateTime(n.last_success_at)}；最近尝试：${bjDateTime(n.last_attempt_at)}`,`下次查询：${bjDateTime(n.next_query_at)}；来源：${text(n.provider)}`,`分析：${text(n.analysis?.last_result)}；待分析：${n.analysis?.pending||0}`].join("\n")}catch(e){$("automationStatus").textContent=e.message}});

function bjDateTime(epoch){return epoch?new Date(Number(epoch)*1000).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"}):"--"}

$("reloadConsole").addEventListener("click",()=>{if(confirmLeaveDirty())location.reload();});

function renderAnnouncementSettings(cfg){
 $("gmailEnabled").checked=cfg.gmail_enabled===true;
 $("announcementMaxHours").value=cfg.max_display_hours??48;$("announcementResetSite").checked=cfg.reset_site_enabled===true;
 const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text;return el};
 const switches={announcementFollowup:"followup_enabled",announcementWhenreset:"whenreset_enabled",announcementNextreset:"nextreset_enabled",announcementOfficial:"official_changelog_enabled",announcementFallback:"original_fallback_enabled"};
 for(const [id,key] of Object.entries(switches))$(id).checked=cfg[key]??(key==="followup_enabled");
 $("announcementStartDelay").value=cfg.followup_start_delay_minutes??15;$("announcementUnknownDelay").value=cfg.followup_unknown_hours??6;
 const root=$("announcementAuthorRows");root.replaceChildren();
 const rows=cfg.authors||[{handle:cfg.target_handle||"thsottiaux",user_id:cfg.target_user_id||"1953337039510003712",trust:"trusted",enabled:true}];
 for(let i=0;i<6;i++){
  const author=rows[i]||{}, row=node("fieldset","");row.dataset.announcementAuthor=String(i);row.append(node("legend",`公开来源 ${i+1}`));
  for(const [key,label] of [["handle","作者用户名"],["user_id","公开稳定ID"],["identity_evidence","身份核实原文链接"],["reset_samples","本人重置公告样本链接"]]){
   const box=node("label",label),input=node("input","");input.type="text";input.dataset.authorField=key;input.value=Array.isArray(author[key])?author[key].join(" "):(author[key]||"");box.append(input);row.append(box)
  }
  const trust=node("select","");trust.dataset.authorField="trust";
  for(const [value,label] of [["candidate","候选（不上屏）"],["trusted","可信（经身份与样本核实）"]]){const opt=node("option",label);opt.value=value;trust.append(opt)}trust.value=author.trust||"candidate";
  const label=node("label","启用此来源"),enabled=node("input","");enabled.type="checkbox";enabled.dataset.authorField="enabled";enabled.checked=author.enabled===true;label.prepend(enabled);row.append(trust,label);root.append(row)
 }
}
function collectAnnouncementSettings(cfg){
 cfg.gmail_enabled=$("gmailEnabled").checked;
 cfg.max_display_hours=Number($("announcementMaxHours").value);cfg.reset_site_enabled=$("announcementResetSite").checked;
 for(const [id,key] of Object.entries({announcementFollowup:"followup_enabled",announcementWhenreset:"whenreset_enabled",announcementNextreset:"nextreset_enabled",announcementOfficial:"official_changelog_enabled",announcementFallback:"original_fallback_enabled"}))cfg[key]=$(id).checked;
 cfg.followup_start_delay_minutes=Number($("announcementStartDelay").value);cfg.followup_unknown_hours=Number($("announcementUnknownDelay").value);
 cfg.authors=Array.from(document.querySelectorAll("[data-announcement-author]")).map(row=>{const value={};for(const input of row.querySelectorAll("[data-author-field]")){const key=input.dataset.authorField;value[key]=input.type==="checkbox"?input.checked:input.value.trim();if(["identity_evidence","reset_samples"].includes(key))value[key]=value[key]?value[key].split(/\s+/):[]}return value}).filter(row=>row.handle||row.user_id);
}
