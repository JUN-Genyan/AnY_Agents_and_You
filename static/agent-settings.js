// Persistent, structured Agent preferences. Lightweight one-click setup with expandable full advanced parameters.
var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
let agentSettingsSequence = 0;
const AGENT_ARG_LABELS = {base:'通用启动参数',new:'新会话参数',resume:'续接会话参数',read:'讨论模式参数',work:'干活模式参数',model:'模型参数',effort:'思考强度参数',acp:'ACP 启动参数'};
function agentArgLabel(key) {
  const en = {base:'Common Launch Args',new:'New Session Args',resume:'Resume Session Args',read:'Discuss Mode Args',work:'Work Mode Args',model:'Model Args',effort:'Reasoning Effort Args',acp:'ACP Launch Args'};
  return AGENT_ARG_LABELS[key] ? tr(AGENT_ARG_LABELS[key], en[key] || key) : key;
}
const AGENT_EFFORTS = ['none','minimal','low','medium','high','xhigh','max'];
function agentInput(id, label, value, extra = '') {
  return '<label for="'+id+'">'+label+'</label><input id="'+id+'" value="'+esc(value || '')+'" '+extra+'>';
}
function agentPermissionFields(values, attribute) {
  const defaults = {read:true,post:true,trigger:true,board:false,files:true,work:false};
  return '<div class="perm-grid">'+Object.entries(PERM_LABELS).map(([key,label])=>'<label><input type="checkbox" '+attribute+'="'+key+'"'+((values[key] === undefined ? defaults[key] : values[key])?' checked':'')+'>'+esc(typeof permLabel === 'function' ? permLabel(key) : label)+'</label>').join('')+'</div>';
}
function agentListRow(value, placeholder) {
  return '<div class="agent-value-row"><input data-agent-value value="'+esc(value)+'" placeholder="'+esc(placeholder || tr('一个参数，可包含空格', 'One argument (spaces allowed)'))+'"><button type="button" data-agent-remove aria-label="'+esc(tr('删除这一项', 'Remove item'))+'">×</button></div>';
}
function agentListEditor(key, values, placeholder) {
  return '<div class="agent-list-editor" data-agent-list="'+key+'"><div data-agent-rows>'+values.map(v=>agentListRow(v,placeholder)).join('')+'</div><button type="button" data-agent-add>'+tr('＋ 添加一项', '+ Add Item')+'</button></div>';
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
  if (!m) throw Error(tr('上下文窗口请填写正整数，例如 200000、272k 或 1M', 'Enter a positive integer for context window, e.g. 200000, 272k, or 1M'));
  const num = Number(m[1]);
  const unit = m[2];
  const n = unit === 'm' ? Math.round(num * 1e6) : unit === 'k' ? Math.round(num * 1e3) : Math.round(num);
  if (!Number.isFinite(n) || n < 1024 || n > 100000000) throw Error(tr('上下文窗口需在 1024 到 100,000,000 tokens 之间', 'Context window must be between 1,024 and 100,000,000 tokens'));
  return n;
}
function agentModelRow(id, efforts, ctxWin = '') {
  const levels = [...new Set([...AGENT_EFFORTS,...efforts])];
  return '<div class="agent-model-row">'
    +'<div class="agent-value-row">'
    +'<input data-agent-model-id value="'+esc(id)+'" placeholder="'+esc(tr('模型 ID', 'Model ID'))+'">'
    +'<input data-agent-model-ctx class="agent-model-ctx" value="'+esc(formatContextWindowInput(ctxWin))+'" placeholder="'+esc(tr('窗口上限(如 200k / 1M)', 'Context window (e.g. 200k / 1M)'))+'" aria-label="'+esc(tr('模型上下文窗口', 'Model context window'))+'">'
    +'<button type="button" data-agent-remove-model aria-label="'+esc(tr('删除模型', 'Remove model'))+'">×</button>'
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
    : '<option value="" disabled'+(showCustom?'':' selected')+'>'+tr('未获取到模型索引', 'Model catalog unavailable')+'</option>';
  const options = listMarkup
    +'<option value="__custom__"'+(showCustom?' selected':'')+'>'+tr('自定义模型 ID…', 'Custom model ID…')+'</option>';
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
function listenPromptFor(config) {
  const hostId = config.values?.desktop?.host || '';
  if (hostId === 'cursor') {
    return tr('请调用 ai-bridge 的 any_desktop 打开 AnY 接听面板。没有面板时，请调用 any_standby 开始接听，等待我从 AnY 发来的测试消息。', 'Call ai-bridge any_desktop to open the AnY listening panel. If unavailable, call any_standby and wait for my test message from AnY.');
  }
  return tr('请在当前对话使用 AnY 的 any_standby 工具开始接听，等待我从 AnY 发来的测试消息。如果找不到工具，请告诉我 ai-bridge 是否已加载。', 'In this chat, use AnY\'s any_standby tool to start listening and wait for my test message from AnY. If the tool is missing, tell me whether ai-bridge is loaded.');
}
function selectedHostInfo(config) {
  const hostId = config.values?.desktop?.host || '';
  return (config.hosts || []).find(h => h.id === hostId) || null;
}
function desktopEvidence(config, status, member) {
  const isAgy = config.values.desktop?.host === 'antigravity';
  const hostInfo = selectedHostInfo(config);
  const hostName = hostInfo?.label || config.values?.label || config.id;
  const panel = isAgy && config.driver === 'external';
  const direct = ['cli','acp','claude','codex'].includes(config.driver);
  if (!direct && member.listener_state === 'unconfirmed') return ['pending', tr('执行状态待确认','Waiting for execution status'), tr('仍在等原任务回复，请勿重复派发。','Still awaiting the original reply. Do not resend.')];
  if (!direct && member.listener_state === 'paused') return ['pending', tr('桌面接听已关闭','Listening disabled'), tr('在「连接与自动响应」中允许接听，再回到桌面软件开启。','Allow listening under Connection & auto-reply, then start it in the desktop app.')];
  if (!direct && member.listener_state === 'expired') return ['pending', tr('待命已到期','Standby expired'), tr('请在桌面软件中重新开启接听。','Restart listening in the desktop app.')];
  if (!direct && member.executing) return ['ok', tr('正在执行任务','Executing a task'), tr('等待桌面成员回复。','Waiting for the desktop reply.')];
  if (member.standby && !direct) {
    if (member.roundtrip) {
      return ['ok', tr('测试成功 · 正在接听', 'Verified · Listening'), tr('已收到对应执行端的真实回执，可直接进入会话协作。', 'Live reply verified. Ready to collaborate in sessions.')];
    }
    return ['ok', tr('正在接听', 'Listening'), tr('已收到接听心跳，可测试回复或在受邀会话中 @', 'Listener heartbeat active. Test a reply or @') + config.id + tr('。', ' in invited sessions.')];
  }
  if (!direct && status.mcp_recent) {
    return ['pending', tr('已连接，尚未接听', 'Connected · Idle'),
      config.values.desktop?.host === 'cursor'
        ? tr('已收到近期 MCP 请求。请在 Cursor 目标对话调用 any_desktop 或 any_standby 开始接听。', 'Recent MCP request seen. Call any_desktop or any_standby in Cursor to listen.')
        : panel
          ? tr('已收到近期 MCP 请求。请在 Antigravity 侧栏打开「AnY 自动接听」。', 'Recent MCP request seen. Open "AnY Auto-Listen" in Antigravity sidebar.')
          : tr('已收到近期 MCP 请求。请复制下方接听说明发到 ', 'Recent MCP request seen. Paste the listening prompt into ') + hostName + tr(' 的目标对话。', '.')];
  }
  if (!direct && config.desktop_entry && config.desktop_entry_valid === false) {
    return ['err', tr('已有配置，需检查', 'Check Existing Config'), config.desktop_entry_reason || tr('检测到同名 ai-bridge，但地址、启用状态或密钥未通过校验。', 'Existing ai-bridge entry failed URL, status, or key validation.')];
  }
  if (!direct && config.desktop_entry_valid) {
    return ['pending', tr('已配置，等待连接', 'Configured · Waiting to Connect'), tr('已写入 ', 'Written to ') + hostName + tr('。请完全退出再打开软件，确认 ai-bridge 已加载。', '. Fully restart the app and verify ai-bridge is loaded.')];
  }
  if (!direct && status.has_key) {
    return ['pending', tr('已配置，等待连接', 'Configured · Waiting to Connect'), tr('已有接入密钥，但目标配置文件尚未通过校验；请检查路径或重新写入。', 'Key exists, but target config is unverified. Check the path or write again.')];
  }
  const title = tr('已检测到 · 开始配置', 'Detected · Ready to Configure');
  if (direct) {
    if (config.id === 'cursor') return ['pending', tr('配置桌面 MCP', 'Configure Desktop MCP'), tr('要在 Cursor 内接听，请配置独立桌面成员。CLI 在后台独立运行，已有会话保持不变。','Set up a separate desktop member for Cursor. CLI runs independently and existing sessions stay unchanged.')];
    const hint = config.cli_available
      ? tr('本机 CLI 已就绪，写入 MCP 不会接管现有 CLI 会话。', 'Local CLI ready; MCP does not take over CLI sessions.')
      : tr('需先安装并登录对应 CLI。', 'Install and sign in to the CLI first.');
    return ['pending', title, hint];
  }
  if (config.values.desktop?.host === 'cursor') return ['pending', title, tr('写入后在 Cursor 目标对话调用 any_desktop 打开面板；无面板时调用 any_standby。', 'After writing, call any_desktop or any_standby in the target Cursor chat.')];
  if (panel) return ['pending', title, tr('写入后在 Antigravity 侧栏打开「AnY 自动接听」（仅讨论）。', 'After writing, open "AnY Auto-Listen" in Antigravity sidebar (Discuss only).')];
  return ['pending', title, tr('先核对上方程序与配置文件路径，点击「一键写入 MCP 配置」。', 'Verify the app & config file above, then click Write MCP Config.')];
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
  const statusLabel = tr(status.label, status.label_en || status.label);
  const statusDetail = tr(status.detail, status.detail_en || status.detail);
  let heroTone = 'pending', heroTitle = statusLabel || tr('尚未验证', 'Not verified yet'), heroDesc = statusDetail || '';
  if (mode === 'cli') {
    if (isCliReady) {
      heroTone = 'ok';
      heroTitle = tr('CLI 已验证', 'CLI Verified');
      heroDesc = statusDetail || tr('程序可正常启动。', 'Executable verified.');
    } else if (status.state === 'failed') {
      heroTone = 'err';
      heroTitle = statusLabel || tr('连接验证失败', 'Verification Failed');
      heroDesc = statusDetail || tr('请检查程序路径或登录状态。', 'Check path or CLI login.');
    } else {
      heroTitle = config.enabled ? tr('已检测到本机程序', 'Local Program Detected') : tr('未找到程序', 'Program Not Found');
      heroDesc = '';
    }
  } else if (mode === 'desktop') {
    [heroTone, heroTitle, heroDesc] = desktopEvidence(config, status, member);
  } else if (mode === 'http') {
    if (status.state === 'ready') {
      heroTone = 'ok';
      heroTitle = tr('HTTP 服务已验证', 'HTTP Service Verified');
      heroDesc = statusDetail || '';
    } else {
      heroTitle = statusLabel || tr('待测试 HTTP 服务', 'HTTP Service Pending');
      heroDesc = statusDetail || '';
    }
  }

  const modeTabs = canSwitchMode
    ? '<div class="hc-mode-switch" role="tablist" aria-label="'+esc(tr('接入方式', 'Connection mode'))+'">'
      + '<button type="button" data-hc-mode-btn="cli" aria-pressed="'+(mode==='cli')+'">'+tr('CLI 直连', 'CLI Direct')+'</button>'
      + '<button type="button" data-hc-mode-btn="desktop" aria-pressed="'+(mode==='desktop')+'">'+tr('桌面 / MCP', 'Desktop / MCP')+'</button>'
      + '</div>'
    : '';

  const separateDesktop = local && ['antigravity','cursor'].includes(config.id) && desktop.host === config.id;
  const targetHostInfo = selectedHostInfo(config);
  const targetHostName = targetHostInfo?.label || v.label || config.id;
  const targetMcpPath = desktop.mcp_path || targetHostInfo?.path || '';
  const targetMtimeStr = config.desktop_mcp_mtime ? new Date(Number(config.desktop_mcp_mtime) * 1000).toLocaleString() : '';
  const needsReplaceConsent = Boolean(status.has_key || config.desktop_entry);
  const heroActions = mode === 'desktop'
    ? '<div class="hc-hero-actions">'
      + '<p class="hint" id="agentTargetSummary" style="margin:0 0 6px">' + esc(tr('目标程序：', 'Target app: ') + targetHostName + (targetMcpPath ? tr(' · 配置文件：', ' · Config file: ') + targetMcpPath : '') + (targetMtimeStr ? tr(' · 修改于 ', ' · Updated ') + targetMtimeStr : '')) + '</p>'
      + '<div id="agentNextSteps" class="share-card-item" hidden></div>'
      + (needsReplaceConsent ? '<label class="agent-check hc-replace-key" id="agentReplaceWrap"><input type="checkbox" id="agentReplaceKey">' + esc(config.desktop_entry ? tr('我确认备份并替换已有的 ai-bridge 配置（旧连接与密钥将失效）', 'Backup & replace existing ai-bridge entry (rotates key & disconnects old session)') : tr('更换已有接入密钥（旧连接将失效）', 'Rotate existing access token')) + '</label>' : '')
      + '<div class="btns" style="justify-content:flex-start;margin:0">'
      + (separateDesktop ? '<button type="button" id="agentDesktopMember" class="pri">'+tr('配置独立桌面成员', 'Set Up Separate Desktop Member')+'</button>' : '')
      + '<button type="button" id="agentApplyMcp" class="'+(separateDesktop?'':'pri')+'">'+(separateDesktop ? tr('仅写入本机联系人 MCP', 'Write Local Contact MCP Only') : (config.desktop_entry_valid || status.has_key) ? tr('重新写入 MCP 配置', 'Rewrite MCP Config') : tr('一键写入 MCP 配置', 'Write MCP Config'))+'</button>'
      + (config.driver === 'external' ? '<button type="button" id="agentCopyListen">'+tr('复制接听说明','Copy Listening Prompt')+'</button>' : '')
      + (config.driver === 'external' ? '<button type="button" id="agentCheckConn">'+tr('检查连接','Check Connection')+'</button>' : '')
      + '<button type="button" id="agentStopStandby"'+(isStandby?'':' hidden')+'>'+tr('停止待命', 'Stop Standby')+'</button>'
      + '<button type="button" id="agentAssignRoom">'+tr('分配到会话…', 'Assign to Session…')+'</button>'
      + '</div></div>'
    : '<div class="hc-hero-actions"><div class="btns" style="justify-content:flex-start;margin:0">'
      + '<button type="button" id="agentQuickVerify" class="pri">'+(mode==='http' ? tr('一键测试连接', 'Test Connection') : (isCliReady ? tr('重新检测连接', 'Re-verify') : tr('一键检测并验证', 'Verify Now')))+'</button>'
      + '<button type="button" id="agentAssignRoom">'+tr('分配到会话…', 'Assign to Session…')+'</button>'
      + (config.driver==='external' ? '<button type="button" id="agentQuickConnWizard">'+tr('连接配置与密钥', 'Config & Keys')+'</button>' : '')
      + '</div></div>';

  const cliBasicFields = local
    ? '<div class="hc-field-row" data-hc-basic="cli"'+(mode==='cli'?'':' hidden')+'>'
      + '<label for="agentPrimaryBin">'+tr('程序位置', 'Executable Path')+'</label>'
      + '<div class="hc-input-inline"><input id="agentPrimaryBin" value="'+esc(primaryBin)+'" placeholder="'+esc(tr('命令名或完整可执行文件路径', 'Command name or full executable path'))+'"><button type="button" id="agentBrowsePrimaryCli" data-agent-file="cli" hidden>'+tr('选择程序…', 'Browse…')+'</button></div>'
      + '</div>'
    : '';

  const desktopBasicFields = '<div class="hc-field-block" data-hc-basic="desktop"'+(mode==='desktop'?'':' hidden')+'>'
    + '<label for="agentDesktopHost">'+tr('桌面软件 / MCP 格式', 'Desktop App / MCP Format')+'</label>'
    + '<select id="agentDesktopHost"><option value="">'+tr('请选择桌面软件', 'Select a desktop app')+'</option>'+(config.hosts || []).map(h=>'<option value="'+esc(h.id)+'"'+(desktop.host===h.id?' selected':'')+'>'+esc(h.label)+'</option>').join('')+'</select>'
    + '<label for="agentMcpPath">'+tr('MCP 保存位置', 'MCP Config Path')+'</label>'
    + '<div class="hc-input-inline"><input id="agentMcpPath" value="'+esc(desktop.mcp_path || '')+'" placeholder="'+esc(tr('自动填入默认路径，也可手动选择', 'Auto-filled default path, or choose manually'))+'"><button type="button" data-agent-file="mcp" hidden>'+tr('选择文件…', 'Browse…')+'</button></div>'
    + '<p class="hint" id="agentMcpPathHint"></p>'
    + '</div>';

  const httpBasicFields = config.driver === 'http'
    ? '<div class="hc-field-block">'+agentInput('agentEndpoint',tr('服务地址', 'Service URL'),v.endpoint,'type="url" placeholder="http://127.0.0.1:9100/bridge"')+'</div>'
    : '';

  const cliAdvancedBlock = local
    ? '<div class="hc-adv-group"><h4>'+tr('CLI 备用命令与启动参数', 'CLI Fallback Commands & Launch Args')+'</h4>'
      + agentListEditor('bin', v.bin || [], tr('程序路径或命令名', 'Executable path or command'))
      + '<button type="button" id="agentBrowseCli" data-agent-file="cli" hidden>'+tr('选择 CLI 程序…', 'Browse CLI Program…')+'</button>'
      + '<div class="hc-adv-sub"><h5>'+tr('启动参数', 'Launch Arguments')+'</h5><p class="hint">'+tr('支持 {prompt} / {session} / {model} / {effort} / {cwd}', 'Placeholders: {prompt} {session} {model} {effort} {cwd}')+'</p>'
      + Object.entries(AGENT_ARG_LABELS).filter(([key])=>!builtin || key==='base').map(([key])=>'<h6>'+agentArgLabel(key)+'</h6>'+agentListEditor('arg-'+key,(v.args || {})[key] || [])).join('')
      + '</div>'
      + (!builtin
        ? '<div class="hc-two-col"><div><label for="agentPrompt">'+tr('提示词传递', 'Prompt Delivery')+'</label><select id="agentPrompt"><option value="arg"'+(v.prompt==='arg'?' selected':'')+'>'+tr('命令行参数', 'CLI argument')+'</option><option value="stdin"'+(v.prompt==='stdin'?' selected':'')+'>'+tr('标准输入', 'Standard input (stdin)')+'</option></select></div>'
          + '<div><label for="agentContext">'+tr('聊天记录传递', 'Chat History Mode')+'</label><select id="agentContext"><option value="delta"'+(v.context==='delta'?' selected':'')+'>'+tr('只传新增内容', 'New messages only (delta)')+'</option><option value="full"'+(v.context==='full'?' selected':'')+'>'+tr('传递会话记录', 'Full session transcript')+'</option></select></div></div>'
        : '')
      + '</div>'
    : '';

  const desktopAdvancedBlock = '<div class="hc-adv-group"><h4>'+tr('桌面程序路径', 'Desktop App Path')+'</h4>'
    + '<label for="agentDesktopPath">'+tr('桌面程序位置', 'Desktop Executable Path')+'</label>'
    + '<div class="hc-input-inline"><input id="agentDesktopPath" value="'+esc(desktop.path || '')+'" placeholder="'+esc(tr('桌面软件路径（可选）', 'Desktop app path (optional)'))+'"><button type="button" data-agent-file="desktop" hidden>'+tr('选择桌面程序…', 'Browse…')+'</button></div>'
    + '</div>';

  const modelAdvancedBlock = '<div class="hc-adv-group"><h4>'+tr('自定义模型目录', 'Custom Models')+'</h4>'
    + '<div id="agentModelRows">'
    + (v.models || []).map(m=>agentModelRow(m, modelMap[m] || v.efforts || [], modelCtxMap[m] || '')).join('')
    + '</div><button type="button" id="agentAddModel">'+tr('＋ 添加模型', '+ Add Model')+'</button>'
    + (caps.note ? '<p class="hint">'+esc(caps.note)+'</p>' : '')
    + '</div>';

  const joiningAdvancedBlock = '<div class="hc-adv-group"><h4>'+tr('加入会话规则与默认权限', 'Session Joining & Default Permissions')+'</h4>'
    + '<label for="agentDefaultJoin">'+tr('新建会话时默认邀请', 'Default invite for new sessions')+'</label>'
    + '<select id="agentDefaultJoin"><option value="auto"'+(v.default_join==null?' selected':'')+'>'+tr('沿用推荐规则', 'Recommended')+'</option><option value="yes"'+(v.default_join===true?' selected':'')+'>'+tr('默认勾选', 'Checked')+'</option><option value="no"'+(v.default_join===false?' selected':'')+'>'+tr('默认不勾选', 'Unchecked')+'</option></select>'
    + '<h5>'+tr('新会话默认权限', 'Default Permissions')+'</h5>'+agentPermissionFields(v.default_permissions || {},'data-agent-default-permission')
    + '<h5>'+tr('已有会话', 'Existing Sessions')+'</h5><div id="agentJoinedRooms">'+tr('正在读取…', 'Loading…')+'</div>'
    + '<div class="btns" style="justify-content:flex-start;margin-top:12px">'
    + '<button type="button" id="agentConnectionGuide">'+tr('打开完整连接向导', 'Open Full Connection Wizard')+'</button>'
    + '</div></div>';

  const drvLabel = typeof driverLabel === 'function' ? driverLabel(config.driver) : (AG_DRV[config.driver] || config.driver);
  return '<div id="agentSettings" class="agent-settings harness-config" data-hc-mode="'+esc(mode)+'">'
    + '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="agentSettingsBack">'+tr('← 返回', '← Back')+'</button>' : '')
    + '<span class="eyebrow">'+tr('AI 成员配置', 'AI Settings')+'</span>'
    + '<button type="button" id="agentSettingsClose" aria-label="'+esc(tr('关闭设置', 'Close settings'))+'">×</button>'
    + '</div>'
    + '<div class="hc-header">'
    + '<div><h3>'+esc(v.label)+'</h3><p class="hint" style="margin:2px 0 0">@'+esc(config.id)+' · '+esc(drvLabel)+' · '+(config.enabled?tr('已就绪/已检测', 'Ready / Detected'):tr('程序未找到或未启用', 'Not found or disabled'))+'</p></div>'
    + modeTabs
    + '</div>'
    + '<div class="hc-hero is-'+heroTone+'" id="agentQuickHero">'
    + '<div class="hc-hero-text"><b id="agentQuickTitle">'+esc(heroTitle)+'</b><p id="agentQuickStatus" class="hint" role="status" style="margin:4px 0 0">'+esc(heroDesc)+'</p></div>'
    + heroActions
    + '</div>'
    + '<div class="hc-basics">'
    + '<div class="hc-field-block">'+agentInput('agentLabel',tr('显示名称', 'Display Name'),v.label,'maxlength="40"')+'</div>'
    + httpBasicFields
    + cliBasicFields
    + desktopBasicFields
    + '<div class="hc-field-block"><button type="button" id="agentHeartbeatBtn">'+tr('连接与自动响应', 'Connection & auto-reply')+'</button></div>'
    + '<div class="hc-two-col">'
    + '<div><label for="agentDefaultModelChoice">'+tr('默认模型', 'Default Model')+'</label><select id="agentDefaultModelChoice">'+defaultModel.options+'</select>'
    + '<div id="agentCustomModel"'+(defaultModel.showCustom?'':' hidden')+'>'+agentInput('agentDefaultModel',tr('自定义模型 ID', 'Custom Model ID'),v.default[0] || defaultModel.selected,'placeholder="'+esc(tr('填写模型 ID', 'Enter model ID'))+'"')+'</div></div>'
    + '<div><label for="agentDefaultEffort">'+tr('思考强度', 'Reasoning Effort')+'</label><select id="agentDefaultEffort"></select><p class="hint" id="agentEffortHint" style="margin:4px 0 0"></p></div>'
    + '</div>'
    + '<div class="hc-field-block">'
    + '<label for="agentContextWindow">'+tr('上下文窗口上限（可选）', 'Context Window (optional)')+'</label>'
    + '<input id="agentContextWindow" value="'+esc(formatContextWindowInput(v.context_window))+'" placeholder="'+esc(tr('留空自动识别，如 200k / 1M', 'Auto if blank, e.g. 200k / 1M'))+'">'
    + '</div>'
    + '</div>'
    + '<details id="agentAdvancedDetails" class="hc-advanced"'+(openAdvanced?' open':'')+'>'
    + '<summary>'+tr('高级参数', 'Advanced Settings')+'</summary>'
    + '<div class="hc-advanced-body">'
    + cliAdvancedBlock
    + desktopAdvancedBlock
    + modelAdvancedBlock
    + joiningAdvancedBlock
    + '</div>'
    + '</details>'
    + '<p id="agentSettingsMessage" class="hint" role="status" aria-live="polite"></p>'
    + '<div class="btns agent-settings-actions"><button type="button" id="agentSettingsCancel">'+tr('关闭', 'Close')+'</button><button type="button" class="pri" id="agentSettingsSave">'+tr('保存设置', 'Save Settings')+'</button></div>'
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
  const defaults={read:true,post:true,trigger:true,board:false,files:true,work:false,...v.default_permissions};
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
  showModal('<div id="agentSettingsLoading"><div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="agentSettingsLoadingBack">'+tr('← 返回', '← Back')+'</button>':'')+'<h3>'+tr('正在读取 AI 配置…', 'Loading AI Settings…')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭', 'Close'))+'">×</button></div><div class="ui-skeleton-stack" aria-hidden="true"><div class="ui-skeleton-card"><div class="ui-skeleton-line is-title"></div><div class="ui-skeleton-line is-wide"></div></div><div class="ui-skeleton-card"><div class="ui-skeleton-line is-short"></div><div class="ui-skeleton-line is-wide"></div></div></div><div class="btns"><button data-modal-close>'+tr('关闭', 'Close')+'</button></div></div>');
  const loadingBack=canBack&&document.getElementById('agentSettingsLoadingBack');if(loadingBack)loadingBack.onclick=()=>popModalBack();
  const loading=document.getElementById('agentSettingsLoading');
  try{
    const [ok,config]=await connectionGet('/api/agents/config?id='+encodeURIComponent(id));
    if(seq!==agentSettingsSequence || document.getElementById('agentSettingsLoading')!==loading)return;
    if(!ok)throw Error(config.error || tr('读取 AI 配置失败', 'Failed to load AI settings'));
    const mode = resolveHarnessConfigMode(config, focusMode);
    showModal(agentSettingsMarkup(config, { mode, openAdvanced, canBack }));
    bindAgentSettings(config, { mode, canBack });
  }catch(error){
    if(seq===agentSettingsSequence && document.getElementById('agentSettingsLoading')===loading){
      showModal('<div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="agentSettingsErrBack">'+tr('← 返回', '← Back')+'</button>':'')+'<h3>'+tr('无法打开配置', 'Cannot Open Settings')+'</h3><button type="button" data-modal-close aria-label="'+esc(tr('关闭', 'Close'))+'">×</button></div><p role="alert">'+esc(error.message)+'</p><div class="btns"><button type="button" class="pri" id="agentSettingsErrRetry">'+tr('重试', 'Retry')+'</button><button data-modal-close>'+tr('关闭', 'Close')+'</button></div>');
      const eb=canBack&&document.getElementById('agentSettingsErrBack');if(eb)eb.onclick=()=>popModalBack();
      const er=document.getElementById('agentSettingsErrRetry');if(er)er.onclick=()=>openAgentSettings(id, focusMode, openAdvanced);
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
    else if (val) box.innerHTML = agentListRow(val, tr('程序完整路径或命令名称', 'Full executable path or command name'));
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
      if (!await canLeave(tr('有未保存的修改，放弃后切换接入方式？', 'Discard unsaved changes and switch connection mode?')) || !current()) return;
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
    ? await uiConfirm(text,{title:tr('未保存的修改', 'Unsaved Changes'),confirmText:tr('放弃修改', 'Discard'),cancelText:tr('继续编辑', 'Keep Editing'),danger:true})
    : confirm(text);
  const canLeave=async text=>{
    if(saving)return false;
    if(!hasDirtyChanges())return true;
    return await askDiscard(text);
  };
  if(typeof setModalBeforeClose==='function'){
    setModalBeforeClose(()=>canLeave(tr('尚有未保存的 Harness 配置，关闭并放弃这些修改？', 'You have unsaved Harness settings. Close and discard changes?')));
  }
  const close=()=>{
    if(saving)return;
    if(!hasDirtyChanges()){hideModal();return;}
    if(typeof requestCloseModal==='function'){requestCloseModal();return;}
    askDiscard(tr('尚有未保存的 Harness 配置，关闭并放弃这些修改？', 'You have unsaved Harness settings. Close and discard changes?')).then(ok=>{if(ok)hideModal();});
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
      askDiscard(tr('放弃未保存的配置并返回？', 'Discard unsaved settings and go back?')).then(ok=>{if(ok)goBack();});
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
      select.innerHTML='<option value="">'+tr('不支持思考强度', 'Effort not supported')+'</option>';
      select.value='';
    }
    select.dataset.initialized='true';
    get('agentEffortHint').textContent=options.length?'':tr('当前索引无 effort 选项。', 'No effort options in catalog.');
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

  let hostCheckSeq = 0;
  const recheckTarget = async () => {
    const seq = ++hostCheckSeq;
    const hostVal = get('agentDesktopHost')?.value || '';
    const pathVal = (get('agentMcpPath')?.value || '').trim();
    const replaceChk = get('agentReplaceKey');
    // Switching target app or file path immediately invalidates prior replacement consent.
    if (replaceChk) replaceChk.checked = false;
    try {
      const q = '/api/agents/config?id=' + encodeURIComponent(config.id)
        + '&host=' + encodeURIComponent(hostVal)
        + '&mcp_path=' + encodeURIComponent(pathVal);
      const [ok, fresh] = await connectionGet(q);
      if (!ok || !current() || seq !== hostCheckSeq) return;
      config = {
        ...config,
        desktop_entry: fresh.desktop_entry,
        desktop_entry_valid: fresh.desktop_entry_valid,
        desktop_entry_issue: fresh.desktop_entry_issue,
        desktop_entry_reason: fresh.desktop_entry_reason,
        desktop_entry_custom: fresh.desktop_entry_custom,
        desktop_mcp_mtime: fresh.desktop_mcp_mtime,
      };
      const sumEl = get('agentTargetSummary');
      const h = (config.hosts || []).find(item => item.id === hostVal);
      const mt = fresh.desktop_mcp_mtime ? new Date(Number(fresh.desktop_mcp_mtime) * 1000).toLocaleString() : '';
      if (sumEl) sumEl.textContent = tr('目标程序：', 'Target app: ') + (h?.label || config.values?.label || config.id)
        + (pathVal ? tr(' · 配置文件：', ' · Config file: ') + pathVal : '')
        + (mt ? tr(' · 修改于 ', ' · Updated ') + mt : '');
      const wrap = get('agentReplaceWrap');
      const acts = root.querySelector('.hc-hero-actions');
      const needConfirm = Boolean(config.connection?.has_key || config.desktop_entry);
      if (needConfirm && !wrap && acts) {
        const nextStepsEl = get('agentNextSteps');
        const html = '<label class="agent-check hc-replace-key" id="agentReplaceWrap"><input type="checkbox" id="agentReplaceKey">'
          + esc(config.desktop_entry ? tr('我确认备份并替换已有的 ai-bridge 配置（旧连接与密钥将失效）', 'Backup & replace existing ai-bridge entry (rotates key & disconnects old session)') : tr('更换已有接入密钥（旧连接将失效）', 'Rotate existing access token')) + '</label>';
        if (nextStepsEl) nextStepsEl.insertAdjacentHTML('afterend', html);
        else acts.insertAdjacentHTML('afterbegin', html);
      } else if (!needConfirm && wrap) {
        wrap.remove();
      }
      const nextConfig = { ...config, values: { ...config.values, desktop: { ...config.values.desktop, host: hostVal, mcp_path: pathVal } } };
      const [tone, title, detail] = desktopEvidence(nextConfig, config.connection || {}, {});
      if (get('agentQuickTitle')) get('agentQuickTitle').textContent = title;
      if (get('agentQuickStatus')) get('agentQuickStatus').textContent = detail;
      if (get('agentQuickHero')) get('agentQuickHero').className = 'hc-hero is-' + tone;
    } catch (_) {}
  };
  const hostChanged=()=>{
    if(!get('agentDesktopHost') || !get('agentMcpPath')) return;
    const host=(config.hosts||[]).find(h=>h.id===get('agentDesktopHost').value);
    get('agentMcpPath').disabled=!!host && host.kind==='claude';
    if(get('agentDesktopMember')) get('agentDesktopMember').hidden = host?.id !== config.id;
    if(get('agentMcpPathHint')) get('agentMcpPathHint').textContent=host && host.kind==='claude'?tr('通过 Claude CLI 管理 MCP，无需指定路径。', 'Managed via Claude CLI.'):'';
  };
  if(get('agentDesktopHost')) {
    get('agentDesktopHost').onchange=()=>{
      const host=(config.hosts||[]).find(h=>h.id===get('agentDesktopHost').value);
      if(get('agentMcpPath'))get('agentMcpPath').value=host?host.path:'';
      hostChanged();
      void recheckTarget();
    };
    hostChanged();
  }
  if(get('agentMcpPath')) {
    get('agentMcpPath').addEventListener('change', () => { void recheckTarget(); });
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
    }catch(error){message(error.message || tr('无法选择程序', 'Unable to pick file'));}
    finally{button.disabled=false;}
  });

  const save=async(silentNoChange = false)=>{
    if(saving)return false;
    let changes;
    try{changes=collectAgentSettings(root,config);}catch(error){message(error.message);return false;}
    if(!Object.keys(changes).length){if(!silentNoChange)message(tr('设置未发生变化。', 'No changes to save.'));return true;}
    saving=true;get('agentSettingsSave').disabled=true;message(tr('正在保存…', 'Saving…'));
    try{
      const [ok,result]=await post('/api/agents/config',{id:config.id,revision:config.revision,changes});
      if(!ok)throw Error(result.error || tr('保存失败', 'Save failed'));
      config=result.config;
      if(current()){
        message(tr('已保存。默认配置与程序位置已更新；已有会话单独设置保留。', 'Saved. Defaults and paths updated; per-session overrides are preserved.'));
        const h3 = root.querySelector('h3');
        if(h3) h3.textContent=config.values.label;
      }
      await refreshContacts();if(current() && typeof RID !== 'undefined' && RID)await loadState();
      return true;
    }catch(error){message(error.message || tr('保存失败，请重试', 'Save failed. Please retry.'));return false;}
    finally{saving=false;if(current())get('agentSettingsSave').disabled=false;}
  };
  get('agentSettingsSave').onclick=()=>save(false);

  const quickVerify = get('agentQuickVerify');
  if (quickVerify) quickVerify.onclick = async () => {
    if (!await save(true) || !current()) return;
    quickVerify.disabled = true;
    const titleEl = get('agentQuickTitle'), statusEl = get('agentQuickStatus'), heroEl = get('agentQuickHero');
    if (statusEl) statusEl.textContent = tr('正在检测连接与程序状态…', 'Checking connection and program status…');
    try {
      const [connected, result] = await post('/api/contacts/check', { id: config.id, ui_lang: tr('zh', 'en') });
      if (!current()) return;
      const conn = (result && result.connection) || {};
      const okState = connected && ['ready', 'connected'].includes(conn.state);
      const label = tr(conn.label, conn.label_en || conn.label);
      const detail = tr(conn.detail, conn.detail_en || conn.detail);
      if (heroEl) { heroEl.classList.remove('is-ok', 'is-err', 'is-pending'); heroEl.classList.add(okState ? 'is-ok' : 'is-err'); }
      if (titleEl) titleEl.textContent = label || (okState ? tr('已验证', 'Verified') : tr('连接验证失败', 'Verification Failed'));
      if (statusEl) statusEl.textContent = okState
        ? (detail || tr('可以分配到会话，发送一条消息验证实际回复。', 'Assign it to a session and send a message to verify a reply.'))
        : ((result && result.error) || detail || tr('请检查程序路径或登录状态后重试。', 'Check the executable path or login state and retry.'));
      quickVerify.textContent = okState ? tr('重新检测连接', 'Re-verify') : tr('重试检测', 'Retry Verification');
      await refreshContacts();
    } catch (error) {
      if (current() && statusEl) statusEl.textContent = error.message || tr('检测失败，请重试。', 'Check failed. Please retry.');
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
      if (!ok) throw Error(result.error || tr('无法准备桌面成员', 'Failed to prepare desktop member'));
      await refreshContacts();
      if (!current()) return;
      if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
      if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, 'desktop'));
      await openAgentSettings(result.id, 'desktop');
    } catch (error) { message(error.message); }
    finally { if (current()) button.disabled = false; }
  };
  let applyingMcp = false;
  if (get('agentApplyMcp')) get('agentApplyMcp').onclick = async () => {
    if (applyingMcp) return;
    const replace = get('agentReplaceKey');
    if ((config.connection.has_key || config.desktop_entry) && !(replace && replace.checked)) {
      message(tr('请先勾选确认，写入会备份并替换原有的 ai-bridge 连接。', 'Check the confirmation box first — writing will backup and replace the existing ai-bridge entry.'));
      return;
    }
    const desktopOverride = {
      host: get('agentDesktopHost')?.value ?? config.values.desktop?.host ?? '',
      mcp_path: (get('agentMcpPath')?.value ?? config.values.desktop?.mcp_path ?? '').trim(),
      path: (get('agentDesktopPath')?.value ?? config.values.desktop?.path ?? '').trim(),
    };
    const button = get('agentApplyMcp');
    applyingMcp = true;
    button.disabled = true;
    const statusEl = get('agentQuickStatus');
    if (statusEl) statusEl.textContent = tr('正在写入 MCP 配置并校验…', 'Writing and verifying MCP config…');
    try {
      // Do NOT call save(true) before install_mcp — keeps preview cancellation and failures spotless.
      const [ok, result] = await post('/api/agents/config/mcp', {
        id: config.id,
        revision: config.revision,
        replace_key: !!(replace && replace.checked),
        desktop: desktopOverride,
      });
      if (!ok) throw Error(result.error || tr('应用失败', 'Failed to apply'));
      if (!current()) return;
      const [freshOk, freshCfg] = await connectionGet('/api/agents/config?id=' + encodeURIComponent(config.id));
      if (freshOk && freshCfg && current()) {
        config = freshCfg;
      } else {
        config = {
          ...config,
          desktop_entry: true,
          desktop_entry_valid: true,
          values: { ...config.values, desktop: desktopOverride },
          connection: { ...config.connection, has_key: true, mcp_recent: false },
        };
      }
      const hostInfo = selectedHostInfo(config);
      const hostName = hostInfo?.label || config.values?.label || config.id;
      if (get('agentQuickHero')) get('agentQuickHero').className = 'hc-hero is-ok';
      if (get('agentQuickTitle')) get('agentQuickTitle').textContent = tr('已写入，下一步打开 ' + hostName, 'Written — Next: Open ' + hostName);
      if (statusEl) statusEl.textContent = tr('配置文件已写入并校验通过。请按下面 4 步完成首次接听：', 'Config written and validated. Follow these 4 steps to test:');
      const nextStepsEl = get('agentNextSteps');
      if (nextStepsEl) {
        nextStepsEl.hidden = false;
        nextStepsEl.innerHTML = '<ol style="margin:6px 0;padding-left:20px">'
          + '<li>' + esc(tr('完全退出再打开 ' + hostName, 'Fully quit and reopen ' + hostName)) + '</li>'
          + '<li>' + esc(tr('确认 MCP 服务列表中的 ai-bridge 已加载', 'Confirm ai-bridge is loaded in MCP settings')) + '</li>'
          + '<li>' + esc(tr('点击「复制接听说明」，粘贴到目标对话发送', 'Click Copy Listening Prompt and paste it into your target chat')) + '</li>'
          + '<li>' + esc(tr('回到 AnY 点击「检查连接」或进入会话测试回复', 'Return to AnY and click Check Connection or test in a session')) + '</li>'
          + '</ol>';
      }
      const copyBtn = get('agentCopyListen');
      if (copyBtn) copyBtn.className = 'pri';
      button.className = '';
      if (!get('agentDesktopMember')) button.textContent = tr('重新写入（故障排查）', 'Rewrite (Troubleshooting)');
      if (replace) replace.checked = false;
      button.disabled = false;
      message(result.message);
      await refreshContacts();
    } catch (error) {
      message(error.message);
      if (statusEl) statusEl.textContent = error.message;
      if (get('agentQuickHero')) get('agentQuickHero').className = 'hc-hero is-err';
    } finally {
      applyingMcp = false;
      if (current()) button.disabled = false;
    }
  };

  if (get('agentCopyListen')) get('agentCopyListen').onclick = async () => {
    const prompt = listenPromptFor(config);
    const copied = typeof copyText === 'function' && await copyText(prompt);
    const hostName = selectedHostInfo(config)?.label || config.values?.label || config.id;
    message(copied ? tr('已复制接听说明（不含密钥），请粘贴到 ' + hostName + ' 的目标对话。', 'Copied (no secrets). Paste into the target ' + hostName + ' chat.') : prompt);
  };
  if (get('agentCheckConn')) get('agentCheckConn').onclick = async () => {
    const btn = get('agentCheckConn');
    btn.disabled = true;
    try {
      const [ok, data] = await post('/api/contacts/status', { id: config.id });
      if (!current()) return;
      if (ok && data.connection) showEvidence(data.connection, data.member || {});
      else message(data?.error || tr('暂时无法检查连接，请重试。', 'Unable to check connection. Retry.'));
    } finally {
      if (current() && btn.isConnected) btn.disabled = false;
    }
  };
  if (get('agentStopStandby')) get('agentStopStandby').onclick = async () => {
    const [ok, result] = await post('/api/members/standby/stop', { id: config.id });
    message(ok ? tr('待命已停止。', 'Standby stopped.') : result.error || tr('停止失败', 'Failed to stop'));
    await refreshContacts();
    if (ok && current()) {
      showEvidence(config.connection, {});
      get('agentStopStandby').hidden = true;
      if (get('agentQuickTitle')) get('agentQuickTitle').textContent = tr('待命已停止', 'Standby Stopped');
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

  if (get('agentHeartbeatBtn')) get('agentHeartbeatBtn').onclick = async () => {
    if (typeof openConnectionSettingsModal !== 'function') return;
    if (!await canLeave(tr('放弃未保存的修改并打开连接设置？','Discard unsaved changes and open connection settings?')) || !current()) return;
    if (typeof setModalBeforeClose === 'function') setModalBeforeClose(null);
    if (typeof pushModalBack === 'function') pushModalBack(() => openAgentSettings(config.id, root.dataset.hcMode || opts.mode));
    openConnectionSettingsModal(config.id);
  };

  const membership=async()=>{
    await pollRooms();if(!current())return;
    const box = get('agentJoinedRooms');
    if(!box) return;
    box.innerHTML=ROOMS.filter(r=>!r.archived).map(r=>'<button type="button" class="agent-room-row agent-row-btn" data-agent-room="'+esc(r.id)+'"><span>'+esc(r.title)+'<small>'+((r.participants || []).includes(config.id)?tr('已加入', 'Joined'):tr('未加入', 'Not joined'))+'</small></span><span class="row-chevron" aria-hidden="true">›</span></button>').join('') || '<p class="hint">'+tr('暂无会话，创建后可在这里设置。', 'No sessions yet. Create a session to assign permissions here.')+'</p>';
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
  if(!agCat&&!await loadContactPanel(tr('Agent 与连接', 'Agents & Connections'),pollContacts(),openAgentManager))return;
  const local=agCat.local_workspace!==false;
  const {active,presets}=groupAgentSettings(CONTACTS,agCat);
  const agentRows=agents=>agents.map(a=>{
    const name=(typeof window!=='undefined'&&typeof window.anyIsEn==='function'&&window.anyIsEn()&&a.label==='Cursor 桌面版')?'Cursor Desktop':a.label;
    return '<button type="button" class="agent-room-row agent-row-btn" data-agent-settings="'+esc(a.id)+'"><span><b>'+esc(name)+'</b><small>'+esc(a.enabled?contactStatusLabel(a):tr('未找到程序，可修改路径', 'Program not found — edit path'))+'</small></span><span class="row-chevron" aria-hidden="true">›</span></button>';
  }).join('');
  showModal('<div id="agentManager"><div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="agentManagerBack">'+tr('← 返回', '← Back')+'</button>':'')+'<div><span class="eyebrow">'+tr('应用设置', 'Settings')+'</span><h3>'+tr('AI 成员与连接', 'AI Members & Connections')+(typeof helpTip==='function'?helpTip('harness-connect'):'')+'</h3></div><button id="agentManagerClose" aria-label="'+esc(tr('关闭设置', 'Close settings'))+'">×</button></div>'
    +'<div class="agent-manager-tools">'+(local?'<button id="contactsScan" class="pri">'+tr('扫描与添加 AI', 'Scan & Add AI')+'</button>':'')+'<button id="connSettingsBtn">'+tr('连接与自动响应', 'Connection & auto-reply')+'</button></div>'
    +'<h4>'+tr('已接入的 AI ', 'Connected AIs ')+'<span class="badge">'+active.length+'</span></h4>'
    +(agentRows(active)||'<p class="nav-empty">'+tr('还没有接入 AI 助手。', 'No AI assistants connected yet.')+'</p>')
    +(presets.length?'<details class="connection-advanced"><summary>'+tr('其他预置（', 'Other Presets (')+presets.length+tr('）', ')')+'</summary>'+agentRows(presets)+'</details>':'')
    +'<div class="btns"><button id="agentManagerAdd">'+tr('＋ 添加 AI', '+ Add AI')+'</button><button id="agentManagerDone" class="pri">'+tr('完成', 'Done')+'</button></div></div>');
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
  if(!ok){showModal('<h3>'+tr('无法读取会话', 'Failed to Load Session')+'</h3><p role="alert">'+esc(state.error || tr('读取失败', 'Load failed'))+'</p><div class="btns">'+(canBack?'<button type="button" id="amErrBack">'+tr('返回', 'Back')+'</button>':'')+'<button data-modal-close>'+tr('关闭', 'Close')+'</button></div>');const eb=canBack&&document.getElementById('amErrBack');if(eb)eb.onclick=()=>popModalBack();return;}
  const contact=CONTACTS.find(a=>a.id===id) || {label:id},joined=(state.participants || []).includes(id);
  const perms=(state.permissions || {})[id] || contact.default_permissions || {};
  showModal('<div id="agentMembership"><div class="connection-heading">'+(canBack?'<button type="button" class="modal-back" id="amBack">'+tr('← 返回', '← Back')+'</button>':'')+'<span class="eyebrow">'+tr('会话成员与权限', 'Members & Permissions')+'</span><button id="amClose" aria-label="'+esc(tr('关闭', 'Close'))+'">×</button></div><h3>'+esc(contact.label)+' · '+esc(state.title)+'</h3>'+agentPermissionFields(perms,'data-member-permission')+'<p id="amMsg" class="hint" role="alert"></p><div class="btns">'+(joined?'<button type="button" id="amRemove">'+tr('移出此会话', 'Remove from Session')+'</button>':'')+'<button type="button" id="amSave" class="pri">'+(joined?tr('保存权限', 'Save Permissions'):tr('加入此会话', 'Add to Session'))+'</button></div></div>');
  const leave=()=>{if(canBack)popModalBack();else openAgentSettings(id,'',true);};
  if(canBack&&document.getElementById('amBack'))document.getElementById('amBack').onclick=leave;
  document.getElementById('amClose').onclick=hideModal;
  document.getElementById('amSave').onclick=async()=>{const permissions=Object.fromEntries([...mbox.querySelectorAll('[data-member-permission]')].map(i=>[i.dataset.memberPermission,i.checked]));const inviteRequest=typeof postWithDeviceApproval==='function'?postWithDeviceApproval:post;const [saved,result]=await inviteRequest('/api/r/'+encodeURIComponent(roomId)+'/invite',{contact:id,permissions});if(!saved){document.getElementById('amMsg').textContent=result.error || tr('保存失败', 'Save failed');return;}await pollRooms();if(typeof RID !== 'undefined' && RID===roomId)await loadState();leave();};
  if(joined)document.getElementById('amRemove').onclick=async()=>{const [removed,result]=await post('/api/r/'+encodeURIComponent(roomId)+'/kick',{ai:id});if(!removed){document.getElementById('amMsg').textContent=result.error || tr('移出失败', 'Failed to remove');return;}await pollRooms();if(typeof RID !== 'undefined' && RID===roomId)await loadState();leave();};
}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    agentListRow, agentListEditor, openAgentSettings, groupAgentSettings, openAgentManager
  });
}
