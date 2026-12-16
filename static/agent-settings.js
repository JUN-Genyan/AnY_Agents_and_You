// Persistent, structured Agent preferences. Lightweight one-click setup with expandable full advanced parameters.
let agentSettingsSequence = 0;
const AGENT_ARG_LABELS = {base:'通用启动参数',new:'新会话参数',resume:'续接会话参数',read:'讨论模式参数',work:'干活模式参数',model:'模型参数',effort:'思考强度参数',acp:'ACP 启动参数'};
const AGENT_EFFORTS = ['none','minimal','low','medium','high','xhigh','max'];
function agentInput(id, label, value, extra = '') {
  return '<label for="'+id+'">'+label+'</label><input id="'+id+'" value="'+esc(value || '')+'" '+extra+'>';
}
function agentPermissionFields(values, attribute) {
  const defaults = {read:true,post:true,trigger:true,board:false,files:false,work:false};
  return '<div class="perm-grid">'+Object.entries(PERM_LABELS).map(([key,label])=>'<label><input type="checkbox" '+attribute+'="'+key+'"'+((values[key] === undefined ? defaults[key] : values[key])?' checked':'')+'>'+esc(label)+'</label>').join('')+'</div>';
}
function agentListRow(value, placeholder) {
  return '<div class="agent-value-row"><input data-agent-value value="'+esc(value)+'" placeholder="'+esc(placeholder || '一个参数，可包含空格')+'"><button type="button" data-agent-remove aria-label="删除这一项">×</button></div>';
}
function agentListEditor(key, values, placeholder) {
  return '<div class="agent-list-editor" data-agent-list="'+key+'"><div data-agent-rows>'+values.map(v=>agentListRow(v,placeholder)).join('')+'</div><button type="button" data-agent-add>＋ 添加一项</button></div>';
}
function formatContextWindowInput(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return '';
  return String(Math.round(n));
}
function parseContextWindowInput(raw) {
  const text = String(raw ?? '').trim().toLowerCase().replace(/[,_]/g, '');
  if (!text || text === '0') return null;
  const m = text.match(/^(\d+(?:\.\d+)?)\s*([km])?$/);
  if (!m) throw Error('上下文窗口请填写正整数，例如 200000、272k 或 1M');
  const num = Number(m[1]);
  const unit = m[2];
  const n = unit === 'm' ? Math.round(num * 1e6) : unit === 'k' ? Math.round(num * 1e3) : Math.round(num);
  if (!Number.isFinite(n) || n < 1024 || n > 100000000) throw Error('上下文窗口需在 1024 到 100,000,000 tokens 之间');
  return n;
}
function agentModelRow(id, efforts, ctxWin = '') {
  const levels = [...new Set([...AGENT_EFFORTS,...efforts])];
  return '<div class="agent-model-row">'
    +'<div class="agent-value-row">'
    +'<input data-agent-model-id value="'+esc(id)+'" placeholder="模型 ID">'
    +'<input data-agent-model-ctx class="agent-model-ctx" value="'+esc(formatContextWindowInput(ctxWin))+'" placeholder="窗口上限(如 200k / 1M)" aria-label="模型上下文窗口">'
    +'<button type="button" data-agent-remove-model aria-label="删除模型">×</button>'
    +'</div>'
    +'<div class="agent-efforts">'+levels.map(e=>'<label><input type="checkbox" data-agent-model-effort="'+esc(e)+'"'+(efforts.includes(e)?' checked':'')+'>'+esc(e)+'</label>').join('')+'</div>'
    +'</div>';
}
function agentDefaultModelOptions(caps, models, current, custom = false, programDefault = '') {
  const choices = [...new Set([...(caps.models || []), ...models])];
  if (programDefault && !choices.includes(programDefault)) choices.unshift(programDefault);
  const selected = current || programDefault || choices[0] || '';
  const showCustom = custom || (!!current && !choices.includes(current));
  const listMarkup = choices.length
    ? choices.map(id=>{
        const label = Object.prototype.hasOwnProperty.call(caps.model_labels || {}, id) ? caps.model_labels[id] : id;
        return '<option value="'+esc(id)+'"'+(!showCustom && id===selected?' selected':'')+'>'+esc(label)+'</option>';
      }).join('')
    : '<option value="" disabled'+(showCustom?'':' selected')+'>未获取到模型索引</option>';
  const options = listMarkup
    +'<option value="__custom__"'+(showCustom?' selected':'')+'>自定义模型 ID…</option>';
  return {options, showCustom, selected};
}
function resolveHarnessConfigMode(config, preferred) {
  const local = ['cli','acp','claude','codex'].includes(config.driver);
  if (preferred === 'desktop' || preferred === 'mcp') return 'desktop';
  if (preferred === 'cli' && local) return 'cli';
  if (config.driver === 'http') return 'http';
  if (config.driver === 'external') return 'desktop';
  return local ? 'cli' : 'desktop';
}
function desktopEvidence(config, status, member) {
  const isAgy = config.values.desktop?.host === 'antigravity';
  const panel = isAgy && config.driver === 'external';
  const direct = ['cli','acp','claude','codex'].includes(config.driver);
  if (member.standby && !direct) {
    return ['ok', 'MCP 正在接听', '已收到接听心跳，可以在受邀会话中 @' + config.id + '。'];
  }
  const title = status.mcp_recent ? 'MCP 已连接' : status.has_key ? '已有接入密钥' : '配置桌面 MCP';
  if (direct) {
    const hint = config.cli_available
      ? '已找到本机命令行程序。分配到会话后直接 @' + config.id + '，无需待命命令。'
      : '本机直连需要安装并登录对应的命令行程序。';
    return ['pending', title, hint + (isAgy && config.id === 'antigravity'
      ? '要由桌面应用回复，请配置独立桌面成员。原有会话仍使用 CLI。'
      : '写入 MCP 不会自动接管已有的 CLI 会话。')];
  }
  if (panel) return ['pending', title + (status.mcp_recent ? '，尚未接听' : ''),
    '写入后刷新 MCP，在 Antigravity App 2.34+ 会话侧栏打开「AnY 自动接听」。保持侧栏加载，收到任务会新开对话并使用模型额度。仅支持讨论。'];
  return ['pending', title, '写入后重启桌面软件，在目标会话发送 /any_standby，或使用成员连接端。'];
}
function agentSettingsMarkup(config, options = {}) {
  const v = config.values, caps = config.capabilities || {}, desktop = v.desktop || {};
  const status = config.connection || {};
  const member = ((typeof agCat !== 'undefined' && agCat && agCat.members) || {})[config.id] || {};
  const local = ['cli','acp','claude','codex'].includes(config.driver), builtin = ['claude','codex'].includes(config.driver);
  const mode = resolveHarnessConfigMode(config, options.mode);
  const canSwitchMode = local && Array.isArray(config.hosts) && config.hosts.length > 0;
  const openAdvanced = !!options.openAdvanced;
  const canBack = !!options.canBack;
  const defaultModel = agentDefaultModelOptions(caps, v.models || [], v.default[0], false, (config.program_default || {}).model || '');
  const modelMap = v.model_efforts || {};
  const modelCtxMap = v.model_context_windows || {};
  const primaryBin = Array.isArray(v.bin) && v.bin.length ? v.bin[0] : '';

  const isCliReady = local && status.state === 'ready';
  const isStandby = !!member.standby;
  let heroTone = 'pending', heroTitle = status.label || '尚未验证', heroDesc = status.detail || '';
  if (mode === 'cli') {
    if (isCliReady) {
      heroTone = 'ok';
      heroTitle = 'CLI 已验证，可自动回复';
      heroDesc = status.detail || '已确认程序可启动；现在可以直接分配到会话或微调默认模型。';
    } else if (status.state === 'failed') {
      heroTone = 'err';
      heroTitle = status.label || '连接验证失败';
      heroDesc = status.detail || '请检查下方程序路径或本机 CLI 登录状态后重试。';
    } else {
      heroTitle = config.enabled ? '已检测到本机程序，待验证' : '未找到程序，请检查路径';
      heroDesc = '点击右侧按钮一键检测程序能否正常启动，通过后即可立即加入会话。';
    }
  } else if (mode === 'desktop') {
    [heroTone, heroTitle, heroDesc] = desktopEvidence(config, status, member);
  } else if (mode === 'http') {
    if (status.state === 'ready') {
      heroTone = 'ok';
      heroTitle = 'HTTP 服务已验证';
      heroDesc = status.detail || '服务已成功返回验证回复。';
    } else {
      heroTitle = status.label || '等待测试 HTTP 服务';
      heroDesc = status.detail || '填写服务地址后点击测试连接与回复。';
    }
  }

  const modeTabs = canSwitchMode
    ? '<div class="hc-mode-switch" role="tablist" aria-label="接入方式">'
      + '<button type="button" data-hc-mode-btn="cli" aria-pressed="'+(mode==='cli')+'">CLI 直连</button>'
      + '<button type="button" data-hc-mode-btn="desktop" aria-pressed="'+(mode==='desktop')+'">桌面 / MCP</button>'
      + '</div>'
    : '';

  const agyLocal = local && config.id === 'antigravity' && desktop.host === 'antigravity';
  const heroActions = mode === 'desktop'
    ? '<div class="hc-hero-actions">'
      + (status.has_key || config.desktop_entry ? '<label class="agent-check hc-replace-key"><input type="checkbox" id="agentReplaceKey">'+(status.has_key?'更换已有接入密钥':'备份并替换已有的 ai-bridge 连接')+'</label>' : '')
      + '<div class="btns" style="justify-content:flex-start;margin:0">'
      + (agyLocal ? '<button type="button" id="agentDesktopMember" class="pri">配置独立桌面成员</button>' : '')
      + '<button type="button" id="agentApplyMcp" class="'+(agyLocal?'':'pri')+'">'+(agyLocal ? '仅写入本机联系人 MCP' : status.has_key ? '重新写入 MCP 配置' : '一键写入 MCP 配置')+'</button>'
      + '<button type="button" id="agentStopStandby"'+(isStandby?'':' hidden')+'>停止待命</button>'
      + '<button type="button" id="agentAssignRoom">分配到会话…</button>'
      + '</div></div>'
    : '<div class="hc-hero-actions"><div class="btns" style="justify-content:flex-start;margin:0">'
      + '<button type="button" id="agentQuickVerify" class="pri">'+(mode==='http' ? '一键测试连接' : (isCliReady ? '重新检测连接' : '一键检测并验证'))+'</button>'
      + '<button type="button" id="agentAssignRoom">分配到会话…</button>'
      + (config.driver==='external' ? '<button type="button" id="agentQuickConnWizard">连接配置与密钥</button>' : '')
      + '</div></div>';

  const cliBasicFields = local
    ? '<div class="hc-field-row" data-hc-basic="cli"'+(mode==='cli'?'':' hidden')+'>'
      + '<label for="agentPrimaryBin">程序位置</label>'
      + '<div class="hc-input-inline"><input id="agentPrimaryBin" value="'+esc(primaryBin)+'" placeholder="命令名或完整可执行文件路径"><button type="button" id="agentBrowsePrimaryCli" data-agent-file="cli" hidden>选择程序…</button></div>'
      + '<p class="hint">修改后会自动同步到备用命令列表首位，下一次调用立即生效。</p>'
      + '</div>'
    : '';

  const desktopBasicFields = '<div class="hc-field-block" data-hc-basic="desktop"'+(mode==='desktop'?'':' hidden')+'>'
    + '<label for="agentDesktopHost">桌面软件 / MCP 格式</label>'
    + '<select id="agentDesktopHost"><option value="">请选择桌面软件</option>'+(config.hosts || []).map(h=>'<option value="'+esc(h.id)+'"'+(desktop.host===h.id?' selected':'')+'>'+esc(h.label)+'</option>').join('')+'</select>'
    + '<label for="agentMcpPath">MCP 保存位置</label>'
    + '<div class="hc-input-inline"><input id="agentMcpPath" value="'+esc(desktop.mcp_path || '')+'" placeholder="自动填入默认路径，也可手动选择"><button type="button" data-agent-file="mcp" hidden>选择文件…</button></div>'
    + '<p class="hint" id="agentMcpPathHint"></p>'
    + '</div>';

  const httpBasicFields = config.driver === 'http'
    ? '<div class="hc-field-block">'+agentInput('agentEndpoint','服务地址',v.endpoint,'type="url" placeholder="http://127.0.0.1:9100/bridge"')+'</div>'
    : '';

  const cliAdvancedBlock = local
    ? '<div class="hc-adv-group"><h4>CLI 备用命令与启动参数</h4>'
      + '<p class="hint">按顺序查找可执行程序；完整路径无需加引号。</p>'
      + agentListEditor('bin', v.bin || [], '程序完整路径或命令名称')
      + '<button type="button" id="agentBrowseCli" data-agent-file="cli" hidden>选择 CLI 程序…</button>'
      + '<div class="hc-adv-sub"><h5>启动参数</h5><p class="hint">每项单独输入，不需要引号或 JSON。支持 {prompt}、{session}、{model}、{effort}、{cwd} 占位符。</p>'
      + Object.entries(AGENT_ARG_LABELS).filter(([key])=>!builtin || key==='base').map(([key,label])=>'<h6>'+label+'</h6>'+agentListEditor('arg-'+key,(v.args || {})[key] || [])).join('')
      + '</div>'
      + (!builtin
        ? '<div class="hc-two-col"><div><label for="agentPrompt">提示词传递</label><select id="agentPrompt"><option value="arg"'+(v.prompt==='arg'?' selected':'')+'>命令行参数</option><option value="stdin"'+(v.prompt==='stdin'?' selected':'')+'>标准输入</option></select></div>'
          + '<div><label for="agentContext">聊天记录传递</label><select id="agentContext"><option value="delta"'+(v.context==='delta'?' selected':'')+'>只传新增内容</option><option value="full"'+(v.context==='full'?' selected':'')+'>传递会话记录</option></select></div></div>'
        : '')
      + '</div>'
    : '';

  const desktopAdvancedBlock = '<div class="hc-adv-group"><h4>桌面程序路径'+(mode!=='desktop' ? '与 MCP 接入' : '')+'</h4>'
    + '<label for="agentDesktopPath">桌面程序位置</label>'
    + '<div class="hc-input-inline"><input id="agentDesktopPath" value="'+esc(desktop.path || '')+'" placeholder="桌面软件完整路径（可选）"><button type="button" data-agent-file="desktop" hidden>选择桌面程序…</button></div>'
    + (mode !== 'desktop'
      ? '<p class="hint">如需改用桌面软件 MCP 待命接入，可点顶部切换至「桌面 / MCP」一键写入配置。</p>'
      : '')
    + '</div>';

  const modelAdvancedBlock = '<div class="hc-adv-group"><h4>自定义模型目录、思考强度与模型级上下文窗口</h4>'
    + '<p class="hint">可补充此接入支持的模型、可用 effort 及单模型上下文窗口上限（如 200k / 1M，留空则沿用上方默认窗口或实测/参考值）。</p>'
    + '<div id="agentModelRows">'
    + (v.models || []).map(m=>agentModelRow(m, modelMap[m] || v.efforts || [], modelCtxMap[m] || '')).join('')
    + '</div><button type="button" id="agentAddModel">＋ 添加模型</button>'
    + (caps.note ? '<p class="hint">'+esc(caps.note)+'</p>' : '')
    + '</div>';

  const joiningAdvancedBlock = '<div class="hc-adv-group"><h4>加入会话规则与默认权限</h4>'
    + '<label for="agentDefaultJoin">新建会话时默认邀请</label>'
    + '<select id="agentDefaultJoin"><option value="auto"'+(v.default_join==null?' selected':'')+'>沿用当前推荐规则</option><option value="yes"'+(v.default_join===true?' selected':'')+'>默认勾选此 Agent</option><option value="no"'+(v.default_join===false?' selected':'')+'>默认不勾选</option></select>'
    + '<h5>新加入会话的默认权限</h5>'+agentPermissionFields(v.default_permissions || {},'data-agent-default-permission')
    + '<p class="hint">修改默认值不会覆盖已有会话权限；干活仍需会话处于干活模式。</p>'
    + '<h5>已有会话</h5><div id="agentJoinedRooms">正在读取…</div>'
    + '<div class="btns" style="justify-content:flex-start;margin-top:12px">'
    + '<button type="button" id="agentConnectionGuide">打开完整连接向导</button>'
    + '<button type="button" id="agentHeartbeatBtn">心跳与超时设置</button>'
    + '</div></div>';

  return '<div id="agentSettings" class="agent-settings harness-config" data-hc-mode="'+esc(mode)+'">'
    + '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="agentSettingsBack">← 返回</button>' : '')
    + '<span class="eyebrow">Harness 配置</span>'
    + '<button type="button" id="agentSettingsClose" aria-label="关闭设置">×</button>'
    + '</div>'
    + '<div class="hc-header">'
    + '<div><h3>'+esc(v.label)+'</h3><p class="hint" style="margin:2px 0 0">@'+esc(config.id)+' · '+esc(AG_DRV[config.driver] || config.driver)+' · '+(config.enabled?'已就绪/已检测':'程序未找到或未启用')+'</p></div>'
    + modeTabs
    + '</div>'
    + '<div class="hc-hero is-'+heroTone+'" id="agentQuickHero">'
    + '<div class="hc-hero-text"><b id="agentQuickTitle">'+esc(heroTitle)+'</b><p id="agentQuickStatus" class="hint" role="status" style="margin:4px 0 0">'+esc(heroDesc)+'</p></div>'
    + heroActions
    + '</div>'
    + '<div class="hc-basics">'
    + '<div class="hc-field-block">'+agentInput('agentLabel','显示名称',v.label,'maxlength="40"')+'</div>'
    + httpBasicFields
    + cliBasicFields
    + desktopBasicFields
    + '<div class="hc-two-col">'
    + '<div><label for="agentDefaultModelChoice">默认模型</label><select id="agentDefaultModelChoice">'+defaultModel.options+'</select>'
    + '<div id="agentCustomModel"'+(defaultModel.showCustom?'':' hidden')+'>'+agentInput('agentDefaultModel','自定义模型 ID',v.default[0] || defaultModel.selected,'placeholder="填写模型 ID"')+'</div></div>'
    + '<div><label for="agentDefaultEffort">思考强度</label><select id="agentDefaultEffort"></select><p class="hint" id="agentEffortHint" style="margin:4px 0 0"></p></div>'
    + '</div>'
    + '<div class="hc-field-block">'
    + '<label for="agentContextWindow">上下文窗口上限（tokens，可选）</label>'
    + '<input id="agentContextWindow" value="'+esc(formatContextWindowInput(v.context_window))+'" placeholder="留空自动识别，或填写如 200000 / 1M">'
    + '<p class="hint">优先使用 CLI 实测值与本地元数据；留空时主流已知模型会自动采用带「参考上限」标注的窗口大小。</p>'
    + '</div>'
    + '</div>'
    + '<details id="agentAdvancedDetails" class="hc-advanced"'+(openAdvanced?' open':'')+'>'
    + '<summary>详细高级参数（启动参数、备用命令、模型目录、默认权限与已有会话）</summary>'
    + '<div class="hc-advanced-body">'
    + cliAdvancedBlock
    + desktopAdvancedBlock
    + modelAdvancedBlock
    + joiningAdvancedBlock
    + '</div>'
    + '</details>'
    + '<p id="agentSettingsMessage" class="hint" role="status" aria-live="polite"></p>'
    + '<div class="btns agent-settings-actions"><button type="button" id="agentSettingsCancel">关闭</button><button type="button" class="pri" id="agentSettingsSave">保存设置</button></div>'
    + '</div>';
}
function collectAgentSettings(root, config) {
  const v = config.values, changes = {}, get = id=>root.querySelector('#'+id);
  const stable=value=>JSON.stringify(value,(_,item)=>item && !Array.isArray(item) && typeof item==='object'?Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])):item);
  const put = (key,value)=>{if(stable(value)!==stable(v[key]))changes[key]=value;};
  put('label',get('agentLabel').value.trim());
  if(get('agentEndpoint'))put('endpoint',get('agentEndpoint').value.trim());
  const lists = {};
  root.querySelectorAll('[data-agent-list]').forEach(box=>{lists[box.dataset.agentList]=[...box.querySelectorAll('[data-agent-value]')].map(input=>input.value).filter(value=>value!=='');});
  if(lists.bin)put('bin',lists.bin.map(value=>value.trim()));
  const args = {...v.args};
  Object.entries(lists).filter(([key])=>key.startsWith('arg-')).forEach(([key,value])=>{args[key.slice(4)]=value;});
  if(lists.bin)put('args',args);
  if(get('agentPrompt'))put('prompt',get('agentPrompt').value);
  if(get('agentContext'))put('context',get('agentContext').value);
  const desktop={
    path: get('agentDesktopPath') ? get('agentDesktopPath').value.trim() : ((v.desktop || {}).path || ''),
    host: get('agentDesktopHost') ? get('agentDesktopHost').value : ((v.desktop || {}).host || ''),
    mcp_path: get('agentMcpPath') ? get('agentMcpPath').value.trim() : ((v.desktop || {}).mcp_path || ''),
  };
  put('desktop',desktop);
  if(get('agentContextWindow')) {
    const parsedCw = parseContextWindowInput(get('agentContextWindow').value);
    const origCw = v.context_window || null;
    if (parsedCw !== origCw) changes.context_window = parsedCw;
  }
  const defaultSelect = get('agentDefaultModelChoice');
  const touchedState = root.dataset ? root.dataset.defaultTouched : undefined;
  if (touchedState !== 'false') {
    const rawM = get('agentDefaultModel').value.trim();
    const selM = (defaultSelect && defaultSelect.value !== '__custom__') ? defaultSelect.value : rawM;
    put('default', [selM || rawM, get('agentDefaultEffort').value]);
  }
  const join=get('agentDefaultJoin').value;
  put('default_join',join==='auto'?null:join==='yes');
  const permissions=Object.fromEntries([...root.querySelectorAll('[data-agent-default-permission]')].map(i=>[i.dataset.agentDefaultPermission,i.checked]));
  const defaults={read:true,post:true,trigger:true,board:false,files:false,work:false,...v.default_permissions};
  if(JSON.stringify(permissions)!==JSON.stringify(defaults))put('default_permissions',permissions);
  const models=[], perModel={...v.model_efforts}, perModelCtx={...(v.model_context_windows || {})};
  root.querySelectorAll('.agent-model-row').forEach(row=>{
    const id=row.querySelector('[data-agent-model-id]').value.trim();
    if(!id)return;
    models.push(id);
    perModel[id]=[...row.querySelectorAll('[data-agent-model-effort]:checked')].map(i=>i.dataset.agentModelEffort);
    const ctxInput = row.querySelector('[data-agent-model-ctx]');
    if (ctxInput) {
      const parsed = parseContextWindowInput(ctxInput.value);
      if (parsed) perModelCtx[id] = parsed;
      else delete perModelCtx[id];
    }
  });
  put('models',[...new Set(models)]);
  const originalRows=(v.models || []).map(id=>[id,(v.model_efforts || {})[id] || v.efforts || []]);
  const editedRows=models.map(id=>[id,perModel[id]]);
  if(JSON.stringify(originalRows)!==JSON.stringify(editedRows)){
    (v.models || []).filter(id=>!models.includes(id)).forEach(id=>delete perModel[id]);
    put('model_efforts',perModel);
  }
  (v.models || []).filter(id=>!models.includes(id)).forEach(id=>delete perModelCtx[id]);
  if(stable(perModelCtx)!==stable(v.model_context_windows || {})){
    changes.model_context_windows = perModelCtx;
  }
  return changes;
}
async function openAgentSettings(id, focusMode = '', openAdvanced = false) {
  const seq=++agentSettingsSequence;
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  document.body.classList.remove('nav-open');
  stopConnectionWizard();
  showModal('<div id="agentSettingsLoading"><h3>正在读取 Harness 配置…</h3><div class="btns">'+(canBack?'<button type="button" id="agentSettingsLoadingBack">返回</button>':'')+'<button data-modal-close>关闭</button></div></div>');
  const loadingBack=canBack&&document.getElementById('agentSettingsLoadingBack');if(loadingBack)loadingBack.onclick=()=>popModalBack();
  const loading=document.getElementById('agentSettingsLoading');
  try{
    const [ok,config]=await connectionGet('/api/agents/config?id='+encodeURIComponent(id));
    if(seq!==agentSettingsSequence || document.getElementById('agentSettingsLoading')!==loading)return;
    if(!ok)throw Error(config.error || '读取 Harness 配置失败');
    const mode = resolveHarnessConfigMode(config, focusMode);
    showModal(agentSettingsMarkup(config, { mode, openAdvanced, canBack }));
    bindAgentSettings(config, { mode, canBack });
  }catch(error){
    if(seq===agentSettingsSequence && document.getElementById('agentSettingsLoading')===loading){
      showModal('<h3>无法打开配置</h3><p role="alert">'+esc(error.message)+'</p><div class="btns">'+(canBack?'<button type="button" id="agentSettingsErrBack">返回</button>':'')+'<button data-modal-close>关闭</button></div>');
      const eb=canBack&&document.getElementById('agentSettingsErrBack');if(eb)eb.onclick=()=>popModalBack();
    }
  }
}
async function openAgentAdvancedSettings(id, tab = 'general') {
  const mode = tab === 'desktop' ? 'desktop' : tab === 'cli' ? 'cli' : '';
  return openAgentSettings(id, mode, true);
}
function bindAgentSettings(config, opts = {}) {
  const root=document.getElementById('agentSettings'),get=id=>root.querySelector('#'+id);
  const current=()=>document.getElementById('agentSettings')===root;
  if (root.dataset) root.dataset.defaultTouched = 'false';
  let saving=false;
  const message=text=>{if(current() && get('agentSettingsMessage'))get('agentSettingsMessage').textContent=text;};

  // Sync primary CLI path input with bin[0] in advanced list editor
  const primaryBinInput = get('agentPrimaryBin');
  const syncPrimaryToBinList = () => {
    if (!primaryBinInput) return;
    const box = root.querySelector('[data-agent-list="bin"] [data-agent-rows]');
    if (!box) return;
    const val = primaryBinInput.value.trim();
    const first = box.querySelector('[data-agent-value]');
    if (first) first.value = val;
    else if (val) box.innerHTML = agentListRow(val, '程序完整路径或命令名称');
  };
  const syncBinListToPrimary = () => {
    if (!primaryBinInput) return;
    const first = root.querySelector('[data-agent-list="bin"] [data-agent-value]');
    primaryBinInput.value = first ? first.value : '';
  };
  if (primaryBinInput) primaryBinInput.oninput = syncPrimaryToBinList;
  const binEditor = root.querySelector('[data-agent-list="bin"]');
  if (binEditor) binEditor.addEventListener('input', syncBinListToPrimary);

  root.querySelectorAll('[data-hc-mode-btn]').forEach(btn => {
    btn.onclick = async () => {
      const nextMode = btn.dataset.hcModeBtn;
      if (!nextMode || nextMode === (root.dataset.hcMode || opts.mode)) return;
      if (!await canLeave('有未保存的修改，放弃后切换接入方式？') || !current()) return;
      const openAdv = !!(get('agentAdvancedDetails') && get('agentAdvancedDetails').open);
      if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
      showModal(agentSettingsMarkup(config, { mode: nextMode, openAdvanced: openAdv, canBack: !!opts.canBack }));
      bindAgentSettings(config, { ...opts, mode: nextMode });
    };
  });

  const hasDirtyChanges=()=>{
    try{return Object.keys(collectAgentSettings(root,config)).length>0;}catch(e){return false;}
  };
  const askDiscard=async text=>typeof uiConfirm==='function'
    ? await uiConfirm(text,{title:'未保存的修改',confirmText:'放弃修改',cancelText:'继续编辑',danger:true})
    : confirm(text);
  const canLeave=async text=>{
    if(saving)return false;
    if(!hasDirtyChanges())return true;
    return await askDiscard(text);
  };
  if(typeof setModalBeforeClose==='function'){
    setModalBeforeClose(()=>canLeave('尚有未保存的 Harness 配置，关闭并放弃这些修改？'));
  }
  const close=()=>{
    if(saving)return;
    if(!hasDirtyChanges()){hideModal();return;}
    if(typeof requestCloseModal==='function'){requestCloseModal();return;}
    askDiscard('尚有未保存的 Harness 配置，关闭并放弃这些修改？').then(ok=>{if(ok)hideModal();});
  };
  const goBack=()=>{
    if(typeof setModalBeforeClose==='function')setModalBeforeClose(null);
    if(typeof hasModalBack==='function'&&hasModalBack())popModalBack();
    else hideModal();
  };
  if(get('agentSettingsBack')) {
    get('agentSettingsBack').onclick=()=>{
      if(saving)return;
      if(!hasDirtyChanges()){goBack();return;}
      askDiscard('放弃未保存的配置并返回？').then(ok=>{if(ok)goBack();});
    };
  }
  get('agentSettingsClose').onclick=close;
  get('agentSettingsCancel').onclick=close;

  root.onclick=event=>{
    const remove=event.target.closest('[data-agent-remove]');
    if(remove){remove.closest('.agent-value-row').remove();syncBinListToPrimary();}
    const add=event.target.closest('[data-agent-add]');
    if(add){const rows=add.closest('[data-agent-list]').querySelector('[data-agent-rows]');rows.insertAdjacentHTML('beforeend',agentListRow(''));rows.lastElementChild.querySelector('input').focus();}
    const model=event.target.closest('[data-agent-remove-model]');
    if(model){model.closest('.agent-model-row').remove();refreshModelChoices();refreshEfforts();}
  };
  if(get('agentAddModel')) get('agentAddModel').onclick=()=>{get('agentModelRows').insertAdjacentHTML('beforeend',agentModelRow('',[],''));get('agentModelRows').lastElementChild.querySelector('input').focus();};

  const refreshEfforts=()=>{
    const model=get('agentDefaultModel').value.trim() || (config.program_default||{}).model || ((config.capabilities||{}).models||[])[0] || '';
    const values=config.values,caps=config.capabilities || {};
    const row=[...root.querySelectorAll('.agent-model-row')].find(r=>r.querySelector('[data-agent-model-id]').value.trim()===model);
    const levels=row?[...row.querySelectorAll('[data-agent-model-effort]:checked')].map(i=>i.dataset.agentModelEffort)
      :Object.prototype.hasOwnProperty.call(values.model_efforts || {},model)?values.model_efforts[model]
      :Object.prototype.hasOwnProperty.call(caps.efforts_by_model || {},model)?caps.efforts_by_model[model]:values.efforts || [];
    const select=get('agentDefaultEffort'),previous=select.dataset.initialized?select.value:(values.default[1] || (config.program_default||{}).effort || '');
    const options=[...new Set(levels)];if(!select.dataset.initialized && previous && !options.includes(previous))options.push(previous);
    const progE=(config.program_default||{}).effort||'';
    if(options.length){
      const picked=options.includes(previous)?previous:(options.includes(progE)?progE:(options.includes('medium')?'medium':options[0]));
      select.innerHTML=options.map(v=>'<option value="'+esc(v)+'"'+(v===picked?' selected':'')+'>'+esc(v)+'</option>').join('');
      select.value=picked;
    }else{
      select.innerHTML='<option value="">不支持思考强度</option>';
      select.value='';
    }
    select.dataset.initialized='true';
    get('agentEffortHint').textContent=options.length?'可选 effort 随模型变化。':'当前索引无 effort 选项，可在下方高级参数补充。';
  };
  const modelChoice=get('agentDefaultModelChoice'),modelInput=get('agentDefaultModel'),customModel=get('agentCustomModel');
  const refreshModelChoices=()=>{
    const models=[...root.querySelectorAll('[data-agent-model-id]')].map(input=>input.value.trim()).filter(Boolean);
    const choices=agentDefaultModelOptions(config.capabilities || {},models,modelInput.value.trim(),modelChoice.value==='__custom__',(config.program_default||{}).model||'');
    modelChoice.innerHTML=choices.options;customModel.hidden=!choices.showCustom;
  };
  modelChoice.onchange=()=>{
    if (root.dataset) root.dataset.defaultTouched = 'true';
    customModel.hidden=modelChoice.value!=='__custom__';
    modelInput.value=customModel.hidden?modelChoice.value:'';
    refreshEfforts();
    if(!customModel.hidden)modelInput.focus();
  };
  modelInput.oninput=()=>{ if (root.dataset) root.dataset.defaultTouched = 'true'; refreshEfforts(); };
  get('agentDefaultEffort').onchange=()=>{ if (root.dataset) root.dataset.defaultTouched = 'true'; };
  if(get('agentModelRows')) get('agentModelRows').onchange=event=>{if(event.target.matches('[data-agent-model-id]'))refreshModelChoices();refreshEfforts();};
  refreshEfforts();

  const hostChanged=()=>{
    if(!get('agentDesktopHost') || !get('agentMcpPath')) return;
    const host=(config.hosts||[]).find(h=>h.id===get('agentDesktopHost').value);
    get('agentMcpPath').disabled=!!host && host.kind==='claude';
    if(get('agentDesktopMember')) get('agentDesktopMember').hidden = host?.id !== 'antigravity';
    if(get('agentMcpPathHint')) get('agentMcpPathHint').textContent=host && host.kind==='claude'?'此宿主通过 Claude 命令管理 MCP，无需指定保存位置。':'应用会保留其他 MCP 项目，并自动备份原文件。';
  };
  if(get('agentDesktopHost')) {
    get('agentDesktopHost').onchange=()=>{const host=(config.hosts||[]).find(h=>h.id===get('agentDesktopHost').value);if(get('agentMcpPath'))get('agentMcpPath').value=host?host.path:'';hostChanged();};
    hostChanged();
  }

  const fileButtons=[...root.querySelectorAll('[data-agent-file]')];
  const bridge=window.anyDesktop||window.cojamDesktop||null;
  const legacyFileApi=()=>window.pywebview&&window.pywebview.api&&typeof window.pywebview.api.choose_agent_file==='function'?window.pywebview.api:null;
  const exposePicker=()=>{if(!current())return;const ok=bridge?bridge.canChooseAgentFile():!!legacyFileApi();fileButtons.forEach(b=>b.hidden=!ok);};
  exposePicker();
  if(bridge&&typeof bridge.ready==='function')bridge.ready(exposePicker);
  else window.addEventListener('pywebviewready',exposePicker,{once:true});
  fileButtons.forEach(button=>button.onclick=async()=>{
    button.disabled=true;
    try{
      const path=await (bridge?bridge.chooseAgentFile():legacyFileApi().choose_agent_file());
      if(!current() || !path)return;
      const kind=button.dataset.agentFile;
      if(kind==='cli'){
        const box=root.querySelector('[data-agent-list="bin"] [data-agent-rows]');
        if(box){if(!box.firstElementChild)box.innerHTML=agentListRow('');box.querySelector('input').value=path;}
        if(primaryBinInput)primaryBinInput.value=path;
      } else {
        const target = get(kind==='desktop'?'agentDesktopPath':'agentMcpPath');
        if(target) target.value=path;
      }
    }catch(error){message(error.message || '无法选择程序');}
    finally{button.disabled=false;}
  });

  const save=async(silentNoChange = false)=>{
    if(saving)return false;
    let changes;
    try{changes=collectAgentSettings(root,config);}catch(error){message(error.message);return false;}
    if(!Object.keys(changes).length){if(!silentNoChange)message('设置未发生变化。');return true;}
    saving=true;get('agentSettingsSave').disabled=true;message('正在保存…');
    try{
      const [ok,result]=await post('/api/agents/config',{id:config.id,revision:config.revision,changes});
      if(!ok)throw Error(result.error || '保存失败');
      config=result.config;
      if(current()){
        message('已保存。默认配置与程序位置已更新；已有会话单独设置保留。');
        const h3 = root.querySelector('h3');
        if(h3) h3.textContent=config.values.label;
      }
      await refreshContacts();if(current() && typeof RID !== 'undefined' && RID)await loadState();
      return true;
    }catch(error){message(error.message || '保存失败，请重试');return false;}
    finally{saving=false;if(current())get('agentSettingsSave').disabled=false;}
  };
  get('agentSettingsSave').onclick=()=>save(false);

  const quickVerify = get('agentQuickVerify');
  if (quickVerify) quickVerify.onclick = async () => {
    if (!await save(true) || !current()) return;
    quickVerify.disabled = true;
    const titleEl = get('agentQuickTitle'), statusEl = get('agentQuickStatus'), heroEl = get('agentQuickHero');
    if (statusEl) statusEl.textContent = '正在检测连接与程序状态…';
    try {
      const [connected, result] = await post('/api/contacts/check', { id: config.id });
      if (!current()) return;
      const conn = (result && result.connection) || {};
      const okState = connected && ['ready', 'connected'].includes(conn.state);
      if (heroEl) { heroEl.classList.remove('is-ok', 'is-err', 'is-pending'); heroEl.classList.add(okState ? 'is-ok' : 'is-err'); }
      if (titleEl) titleEl.textContent = okState ? '✓ 已验证，可自动回复' : (conn.label || '连接验证失败');
      if (statusEl) statusEl.textContent = okState
        ? (conn.detail || '检测通过！点击「分配到会话…」即可拉进会议室协作。')
        : ((result && result.error) || conn.detail || '请检查程序路径或登录状态后重试。');
      quickVerify.textContent = okState ? '重新检测连接' : '重试检测';
      await refreshContacts();
    } catch (error) {
      if (current() && statusEl) statusEl.textContent = error.message || '检测失败，请重试。';
    } finally {
      if (current()) quickVerify.disabled = false;
    }
  };

  const showEvidence = (status, member) => {
    const [tone, title, detail] = desktopEvidence(config, status, member);
    get('agentQuickTitle').textContent = title;
    get('agentQuickStatus').textContent = detail;
    get('agentQuickHero').className = 'hc-hero is-' + tone;
    get('agentStopStandby').hidden = !member.standby;
  };
  if (root.dataset?.hcMode === 'desktop' && typeof window !== 'undefined' && window.setTimeout) {
    const poll = async () => {
      if (!current()) return;
      if (config.connection.has_key && !saving && !get('agentApplyMcp').disabled) {
        const before = config;
        try {
          const [ok, data] = await post('/api/contacts/status', {id:config.id});
          if (ok && current() && before === config && !get('agentApplyMcp').disabled && data.connection) {
            showEvidence(data.connection, data.member || {});
          }
        } catch (_) { /* Keep the form editable during reconnection. */ }
      }
      if (current()) window.setTimeout(poll, 4000);
    };
    window.setTimeout(poll, 2000);
  }
  if (get('agentDesktopMember')) get('agentDesktopMember').onclick = async () => {
    if (!await save(true) || !current()) return;
    const button = get('agentDesktopMember');
    button.disabled = true;
    try {
      const [ok, result] = await post('/api/agents/config/desktop', {id:config.id, revision:config.revision});
      if (!ok) throw Error(result.error || '无法准备桌面成员');
      await refreshContacts();
      if (!current()) return;
      if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
      if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, 'desktop'));
      await openAgentSettings(result.id, 'desktop');
    } catch (error) { message(error.message); }
    finally { if (current()) button.disabled = false; }
  };
  if (get('agentApplyMcp')) get('agentApplyMcp').onclick = async () => {
    const replace = get('agentReplaceKey');
    if ((config.connection.has_key || config.desktop_entry) && !(replace && replace.checked)) {
      message('请先勾选确认，写入会替换原有的 ai-bridge 连接。');
      return;
    }
    if (!await save(true) || !current()) return;
    const button = get('agentApplyMcp');
    button.disabled = true;
    const statusEl = get('agentQuickStatus');
    if (statusEl) statusEl.textContent = '正在写入 MCP 配置并生成密钥…';
    try {
      const [ok, result] = await post('/api/agents/config/mcp', { id: config.id, revision: config.revision, replace_key: !!(replace && replace.checked) });
      if (!ok) throw Error(result.error || '应用失败');
      if (!current()) return;
      config = {...config, connection:{...config.connection, has_key:true, mcp_recent:false}};
      showEvidence(config.connection, {});
      if (replace) {
        replace.checked = false;
        replace.parentElement.lastChild.textContent = '更换已有接入密钥';
      }
      message(result.message);
      if (!get('agentReplaceKey')) {
        const act = root.querySelector('.hc-hero-actions');
        if (act) act.insertAdjacentHTML('afterbegin', '<label class="agent-check hc-replace-key"><input type="checkbox" id="agentReplaceKey">更换已有接入密钥</label>');
      }
      if (!get('agentDesktopMember')) button.textContent = '重新写入 MCP 配置';
      await refreshContacts();
    } catch (error) {
      message(error.message);
      if (statusEl) statusEl.textContent = error.message;
    } finally {
      if (current()) button.disabled = false;
    }
  };

  if (get('agentStopStandby')) get('agentStopStandby').onclick = async () => {
    const [ok, result] = await post('/api/members/standby/stop', { id: config.id });
    message(ok ? '待命已停止。' : result.error || '停止失败');
    await refreshContacts();
    if (ok && current()) {
      showEvidence(config.connection, {});
      get('agentStopStandby').hidden = true;
      if (get('agentQuickTitle')) get('agentQuickTitle').textContent = '待命已停止';
    }
  };

  const openAssign = async () => {
    if (hasDirtyChanges() && !await save(true)) return;
    if (!current()) return;
    if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
    if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, root.dataset.hcMode || opts.mode));
    startConnectionWizard(config.id, 'assign');
  };
  if (get('agentAssignRoom')) get('agentAssignRoom').onclick = openAssign;

  const openWizard = async () => {
    if (hasDirtyChanges() && !await save(true)) return;
    if (!current()) return;
    if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
    if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, root.dataset.hcMode || opts.mode));
    startConnectionWizard(config.id);
  };
  if (get('agentConnectionGuide')) get('agentConnectionGuide').onclick = openWizard;
  if (get('agentQuickConnWizard')) get('agentQuickConnWizard').onclick = openWizard;

  if (get('agentHeartbeatBtn')) get('agentHeartbeatBtn').onclick = () => {
    if (typeof openConnectionSettingsModal !== 'function') return;
    if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
    if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, root.dataset.hcMode || opts.mode, true));
    openConnectionSettingsModal(config.id);
  };

  const membership=async()=>{
    await pollRooms();if(!current())return;
    const box = get('agentJoinedRooms');
    if(!box) return;
    box.innerHTML=ROOMS.filter(r=>!r.archived).map(r=>'<div class="agent-room-row"><span>'+esc(r.title)+'<small>'+((r.participants || []).includes(config.id)?'已加入':'未加入')+'</small></span><button type="button" data-agent-room="'+esc(r.id)+'">设置成员与权限</button></div>').join('') || '<p class="hint">暂无会话，创建后可在这里设置。</p>';
    root.querySelectorAll('[data-agent-room]').forEach(button=>button.onclick=async()=>{
      if(hasDirtyChanges() && !await save(true))return;
      if(current()){
        if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
        if(typeof pushModalBack==='function')pushModalBack(()=>openAgentSettings(config.id, root.dataset.hcMode || opts.mode, true));
        openAgentMembership(config.id,button.dataset.agentRoom);
      }
    });
  };
  membership().catch(error=>message(error.message));
}
function groupAgentSettings(contacts, catalog){
  const active=[], presets=[];
  for(const agent of contacts){
    if(!agent||agent.kind==='user')continue;
    const connection=catalog.connections?.[agent.id],member=catalog.members?.[agent.id];
    const installed=agent.driver!=='external'&&agent.enabled;
    const configured=agent.user||agent.configured||connection?.has_key||connection?.state==='ready'||member?.automatic||member?.standby;
    (installed||configured?active:presets).push(agent);
  }
  return {active,presets};
}
async function openAgentManager() {
  document.body.classList.remove('nav-open');
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const pushBack=fn=>{if(typeof pushModalBack==='function')pushModalBack(fn);};
  if(!agCat&&!await loadContactPanel('Agent 与连接',pollContacts(),openAgentManager))return;
  const local=agCat.local_workspace!==false;
  const {active,presets}=groupAgentSettings(CONTACTS,agCat);
  const agentRows=agents=>agents.map(a=>'<div class="agent-room-row"><span><b>'+esc(a.label)+'</b><small>'+esc(a.enabled?contactStatusLabel(a):'未找到程序，可修改路径')+'</small></span><button type="button" data-agent-settings="'+esc(a.id)+'">配置</button></div>').join('');
  showModal('<div id="agentManager"><div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="agentManagerBack">← 返回</button>':'')+'<div><span class="eyebrow">应用设置</span><h3>Agent 与连接</h3></div><button id="agentManagerClose" aria-label="关闭设置">×</button></div>'
    +'<p class="hint">选择联系人修改配置，或扫描并接入新的 Harness。</p>'
    +'<div class="agent-manager-tools">'+(local?'<button id="contactsScan" class="pri">扫描与接入 Harness</button>':'')+'<button id="connSettingsBtn">连接与心跳</button></div>'
    +'<h4>我的 Agent <span class="badge">'+active.length+'</span></h4>'
    +(agentRows(active)||'<p class="nav-empty">还没有接入 Agent。</p>')
    +(presets.length?'<details class="connection-advanced"><summary>其他预置（'+presets.length+'）</summary>'+agentRows(presets)+'</details>':'')
    +'<div class="btns"><button id="agentManagerAdd">＋ 添加 Harness</button><button id="agentManagerDone" class="pri">完成</button></div></div>');
  if(canBack&&document.getElementById('agentManagerBack'))document.getElementById('agentManagerBack').onclick=()=>popModalBack();
  mbox.querySelectorAll('[data-agent-settings]').forEach(b=>b.onclick=()=>{pushBack(()=>openAgentManager());openAgentSettings(b.dataset.agentSettings)});
  document.getElementById('agentManagerAdd').onclick=()=>{pushBack(()=>openAgentManager());openDiscoveryModal(false)};
  document.getElementById('agentManagerClose').onclick=hideModal;
  document.getElementById('agentManagerDone').onclick=()=>{if(canBack)popModalBack();else hideModal();};
  document.getElementById('connSettingsBtn').onclick=()=>{pushBack(()=>openAgentManager());openConnectionSettingsModal()};
  if(local)document.getElementById('contactsScan').onclick=()=>{pushBack(()=>openAgentManager());openDiscoveryModal(true)};
}
async function openAgentMembership(id, roomId) {
  const canBack=typeof hasModalBack==='function'&&hasModalBack();
  const [ok,state]=await connectionGet('/api/r/'+encodeURIComponent(roomId)+'/state');
  if(!ok){showModal('<h3>无法读取会话</h3><p role="alert">'+esc(state.error || '读取失败')+'</p><div class="btns">'+(canBack?'<button type="button" id="amErrBack">返回</button>':'')+'<button data-modal-close>关闭</button></div>');const eb=canBack&&document.getElementById('amErrBack');if(eb)eb.onclick=()=>popModalBack();return;}
  const contact=CONTACTS.find(a=>a.id===id) || {label:id},joined=(state.participants || []).includes(id);
  const perms=(state.permissions || {})[id] || contact.default_permissions || {};
  showModal('<div id="agentMembership"><div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="amBack">← 返回</button>':'')+'<span class="eyebrow">会话成员与权限</span><button id="amClose" aria-label="关闭">×</button></div><h3>'+esc(contact.label)+' · '+esc(state.title)+'</h3><p class="hint">权限只作用于这个会话；干活还需要会话切换到干活模式。</p>'+agentPermissionFields(perms,'data-member-permission')+'<p id="amMsg" class="hint" role="alert"></p><div class="btns">'+(joined?'<button type="button" id="amRemove">移出此会话</button>':'')+'<button type="button" id="amSave" class="pri">'+(joined?'保存权限':'加入此会话')+'</button></div></div>');
  const leave=()=>{if(canBack)popModalBack();else openAgentSettings(id,'',true);};
  if(canBack&&document.getElementById('amBack'))document.getElementById('amBack').onclick=leave;
  document.getElementById('amClose').onclick=hideModal;
  document.getElementById('amSave').onclick=async()=>{const permissions=Object.fromEntries([...mbox.querySelectorAll('[data-member-permission]')].map(i=>[i.dataset.memberPermission,i.checked]));const inviteRequest=typeof postWithDeviceApproval==='function'?postWithDeviceApproval:post;const [saved,result]=await inviteRequest('/api/r/'+encodeURIComponent(roomId)+'/invite',{contact:id,permissions});if(!saved){document.getElementById('amMsg').textContent=result.error || '保存失败';return;}await pollRooms();if(typeof RID !== 'undefined' && RID===roomId)await loadState();leave();};
  if(joined)document.getElementById('amRemove').onclick=async()=>{const [removed,result]=await post('/api/r/'+encodeURIComponent(roomId)+'/kick',{ai:id});if(!removed){document.getElementById('amMsg').textContent=result.error || '移出失败';return;}await pollRooms();if(typeof RID !== 'undefined' && RID===roomId)await loadState();leave();};
}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    agentListRow, agentListEditor, openAgentSettings, groupAgentSettings, openAgentManager
  });
}
