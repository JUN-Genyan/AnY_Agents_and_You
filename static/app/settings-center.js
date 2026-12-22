import { applyLang, applyTheme, getLangPref, getThemePref, notifyAlert, notifyConfirm, resolveLang, root, safeStorageGet, safeStorageSet, t } from './theme-i18n.js';
import { classifyExtensionBadges, validateImportPayload } from './harness-models.js';
import { activeProjectId, isLocalWorkspace, renderOnboarding } from './inspector-tabs.js';

let extensionsCache = null;
let personalDevicesCache = null;
let personalDevicesCacheAt = 0;
let settingsTab = 'general';
let extSubTab = 'skill';
let extImportOpen = false;
// ---- Global Settings Modal (General / Agents / Extensions / About) ----
async function fetchExtensions(refresh) {
  const pid = activeProjectId();
  const params = new URLSearchParams();
  if (pid) params.set('project_id', pid);
  if (refresh) params.set('refresh', '1');
  const url = '/api/extensions' + (params.toString() ? '?' + params.toString() : '');
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) {
    let msg = r.status === 404 ? '后端扩展接口尚未就绪（待 M1 后端启用后自动加载）。' : ('读取扩展失败（HTTP ' + r.status + '）');
    try { const j = await r.json(); if (j && j.error) msg = j.error; } catch (e) {}
    throw Error(msg);
  }
  return await r.json();
}

let activeGuideInstance = null;
function cleanupGuideInstance() {
  if (activeGuideInstance) {
    try { activeGuideInstance.destroy(); } catch (e) {}
    activeGuideInstance = null;
  }
}

function renderSettingsShell(activeTab, bodyHtml, heading) {
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  const groups = [
    ['账号与设备', [['hosts', '主机与连接'], ['cloud', t('settings.cloud')], ['personal', t('settings.personal')], ['network', t('settings.network')]]],
    ['工作台', [['general', '外观'], ['notifications', '通知'], ['desktop', '桌面应用']]],
    ['协作与执行', [['behavior', '协作约定'], ['execution', '执行与安全'], ['privacy', '本地数据与隐私']]],
    ['AI 与扩展', [['agents', t('settings.agents')], ['extensions', t('settings.extensions')]]],
    ['支持与更新', [['tutorial', t('settings.tutorial')], ['about', t('settings.about')]]],
  ];
  return '<div id="appSettingsModal" data-active-tab="' + esc(activeTab) + '">'
    + '<nav class="settings-nav" aria-label="' + esc(t('settings.title')) + '">'
    + '<div class="settings-nav-title">' + esc(t('settings.title')) + '</div>'
    + '<input type="search" id="settingsSearch" placeholder="搜索设置" aria-label="搜索设置">'
    + '<p class="hint" id="settingsNoMatch" hidden>未找到匹配的设置</p>'
    + groups.map(([group, tabs]) => '<div class="settings-nav-group"><div class="settings-nav-caption">' + esc(group) + '</div>'
      + tabs.map(([id, label]) => '<button type="button" data-settings-tab="' + id + '" aria-selected="' + String(id === activeTab) + '">' + esc(label) + '</button>').join('')
      + '</div>').join('')
    + '</nav>'
    + '<div class="settings-main"><div class="settings-head">'
    + (canBack ? '<button type="button" class="modal-back" id="settingsBackBtn">← 返回</button>' : '')
    + '<select id="settingsSection" aria-label="设置分类">' + groups.map(([group, tabs]) =>
      '<optgroup label="' + esc(group) + '">' + tabs.map(([id, label]) => '<option value="' + id + '"' +
        (id === activeTab ? ' selected' : '') + '>' + esc(label) + '</option>').join('') + '</optgroup>').join('') + '</select>'
    + '<h3>' + esc(heading) + '</h3>'
    + '<button type="button" class="settings-close" id="settingsCloseBtn" aria-label="关闭">&times;</button></div>'
    + '<div class="settings-body" id="settingsBody">' + bodyHtml + '</div></div></div>';
}

const UI_PREF_KEY = 'any_ui_preferences';
const UI_PREF_DEFAULTS = {textSize:'standard',transcriptWidth:'comfortable',reduceMotion:false,highContrast:false,notifyApprovals:true,notifyCompleted:true,notifyFailures:true};
function getUiPrefs(){
  try{const raw=localStorage.getItem(UI_PREF_KEY);return Object.assign({},UI_PREF_DEFAULTS,raw?JSON.parse(raw):{})}catch(e){return Object.assign({},UI_PREF_DEFAULTS)}
}
function applyInterfacePrefs(){
  if(!document.body)return;
  const p=getUiPrefs();
  document.body.classList.toggle('ui-text-small',p.textSize==='small');
  document.body.classList.toggle('ui-text-large',p.textSize==='large');
  document.body.classList.toggle('ui-transcript-narrow',p.transcriptWidth==='narrow');
  document.body.classList.toggle('ui-transcript-wide',p.transcriptWidth==='wide');
  document.body.classList.toggle('ui-reduce-motion',!!p.reduceMotion);
  document.body.classList.toggle('ui-high-contrast',!!p.highContrast);
}
function setUiPref(key,value){
  const p=getUiPrefs();p[key]=value;
  try{localStorage.setItem(UI_PREF_KEY,JSON.stringify(p))}catch(e){}
  applyInterfacePrefs();
}
function uiChoice(name,value,current,label){
  return '<button type="button" data-ui-choice="'+name+':'+value+'" aria-pressed="'+String(value===current)+'">'+esc(label)+'</button>';
}
function uiCheck(id,checked,label,hint){
  return '<label class="agent-check"><input type="checkbox" id="'+id+'"'+(checked?' checked':'')+'> '+esc(label)+'</label>'+(hint?'<p class="hint">'+esc(hint)+'</p>':'');
}
function renderNotificationsTab(){
  const p=getUiPrefs();
  return '<div class="settings-group"><h4>长任务与协作提醒</h4><p class="hint">AnY 面向长时间执行和多端协同；这些开关只影响当前设备，关闭后事件仍会完整留在会话记录里。</p>'
    +uiCheck('notifyApprovals',p.notifyApprovals,'需要确认工具操作时提醒','Agent 请求高风险文件或命令操作时弹出，避免无人值守时错过安全确认。')
    +uiCheck('notifyCompleted',p.notifyCompleted,'后台任务完成时提醒')
    +uiCheck('notifyFailures',p.notifyFailures,'任务失败时提醒','失败提醒建议保持开启，远程或后台执行时尤其需要及时发现。')
    +'</div>';
}

function renderPrivacyTab(){
  return '<div class="settings-group"><h4>本地优先的数据</h4><p class="hint">会议记录、成员连接信息、附件与本机设置默认保存在这台电脑；只有你明确邀请设备或成员后，相关内容才会按对应权限共享。</p>'
    +'<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" id="privacyOpenDataDir">打开数据目录</button><button type="button" id="privacyOpenSessions">管理会话与回收站</button></div>'
    +'<p class="hint" id="privacyDataHint">浏览器或受邀远程端不能直接打开主机目录；请回到运行 AnY 的电脑操作。</p></div>'
    +'<div class="settings-group"><h4>导出与迁移</h4><p class="hint">导出会议、回收站和协作/执行配置。为保护访问安全，设备密钥、邀请票、云账号凭据和联系人访问密钥不会包含在导出包里。</p>'
    +'<button type="button" class="pri" id="privacyExportData">导出本地数据（不含密钥）</button><div class="hint" id="privacyExportState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>回收站保留</h4><p class="hint">删除的会议默认一直保留；设置天数后，超过期限的回收站内容会被彻底删除。已存在的旧条目从首次启用策略时重新计算宽限期。</p>'
    +'<div class="field-row"><label for="privacyTrashDays">保留天数（0 = 不自动清理）</label><input id="privacyTrashDays" type="number" min="0" max="90" step="1"></div>'
    +'<div class="btns" style="justify-content:flex-start"><button type="button" id="privacyTrashSave">保存保留策略</button></div><div class="hint" id="privacyTrashState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>主机协作与执行设置</h4><p class="hint">恢复全局协作约定、执行安全、邀请默认值和回收站策略为出厂默认；不会删除会议、联系人或邀请。</p>'
    +'<button type="button" class="danger" id="privacyResetHostSettings">重置主机协作与执行设置</button><div class="hint" id="privacyHostResetState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>当前客户端偏好</h4><p class="hint">清除本机保存的主题、语言、通知和界面偏好，不影响会议数据、联系人或云端账号。</p>'
    +'<button type="button" class="danger" id="privacyResetLocalPrefs">清除当前客户端偏好</button><div class="hint" id="privacyResetState" aria-live="polite" style="margin-top:8px"></div></div>';
}

function renderDesktopTab(){
  const supported=Boolean(window.anyDesktop&&typeof window.anyDesktop.getPrefs==='function');
  return '<div class="settings-group"><h4>后台常驻与远程可达</h4>'
    +(supported?'<p class="hint">保持长任务、文件护栏和手机远程连接不中断；仅影响这台电脑上的 AnY 桌面应用。</p><label class="agent-check"><input type="checkbox" id="desktopLaunchAtLogin"> 登录系统后自动启动 AnY</label><label class="agent-check"><input type="checkbox" id="desktopMinimizeToTray"> 关闭窗口时最小化到系统托盘</label><div class="hint" id="desktopPrefsHint" style="margin-top:8px"></div>':'<p class="hint">当前正在浏览器或远程端使用；安装 AnY 桌面应用后可配置开机启动与托盘常驻。</p>')
    +'</div><div class="settings-group"><h4>维护</h4><p class="hint">排查连接、Harness 启动或执行问题时，可直接查看本机核心日志与数据目录。</p>'
    +'<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" id="desktopOpenLogs"'+(supported?'':' disabled')+'>打开日志</button><button type="button" id="desktopOpenDataDir"'+(supported?'':' disabled')+'>打开数据目录</button><button type="button" id="desktopOpenAbout">检查更新</button></div></div>';
}

function renderAppSettingsTab(kind){
  if(kind==='behavior'){
    return '<div class="settings-group"><h4>全局协作约定</h4><p class="hint">写给所有 AI 成员的长期协作规则，会注入各类 Harness 的系统上下文；适合填写表达习惯、质量要求和通用安全边界。当前会议公告与单次消息里的明确要求优先。</p>'
      +'<textarea id="appGlobalInstructions" rows="7" maxlength="4000" placeholder="例如：回复先给结论；修改代码后运行可用测试；涉及删除、覆盖或批量命令前先说明风险。"></textarea><div class="hint" style="margin-top:6px"><span id="appInstructionsCount">0</span>/4000</div></div>'
      +'<div class="settings-group"><h4>回答语言</h4><p class="hint">作为长期协作约定注入成员上下文；用户在某条消息里另行指定时，以该消息为准。</p><select id="appResponseLanguage"><option value="auto">跟随用户输入</option><option value="zh-CN">优先简体中文</option><option value="en">Prefer English</option></select></div>'
      +'<div class="settings-group"><h4>邀请默认值</h4><p class="hint">控制游客邀请的初始有效期与会话权限；生成每张邀请时仍可按本次协作调整。</p>'
      +'<div class="field-row"><label for="appInviteExpiryDays">有效期（天）</label><input id="appInviteExpiryDays" type="number" min="1" max="30" step="1"></div>'
      +'<label class="agent-check"><input type="checkbox" id="appInviteDefaultPost"> 默认允许游客发言</label>'
      +'<label class="agent-check"><input type="checkbox" id="appInviteDefaultTrigger"> 默认允许游客调用开放的 Agent</label>'
      +'<p class="hint">“读消息”始终开启；调用 Agent 仍受会话内成员权限与干活权限约束。</p></div>'
      +'<div class="settings-save-bar"><button type="button" class="pri" id="appSettingsSave" disabled>保存协作约定</button><button type="button" id="appSettingsDiscard" hidden>放弃修改</button><div class="hint" id="appSettingsState" aria-live="polite">主机设置 · 正在读取…</div></div>';
  }
  return '<div class="settings-group"><h4>新会话默认值</h4><p class="hint">只影响之后新建的会话；已有会话仍保留自己的模式与工作目录。</p>'
    +'<div class="field-row"><label for="appDefaultMode">默认模式</label><select id="appDefaultMode"><option value="discuss">讨论模式</option><option value="work">干活模式</option></select></div>'
    +'<div class="field-row"><label for="appDefaultWorkdir">默认工作目录</label><input id="appDefaultWorkdir" type="text" placeholder="留空使用 AnY 默认工作区"> <button type="button" id="appChooseWorkdir" hidden>选择…</button></div><p class="hint" id="appDefaultWorkdirHint">后端会验证目录必须真实存在。</p></div>'
    +'<div class="settings-group"><h4>高风险操作确认</h4><p class="hint">AnY 默认把高风险文件与命令操作留给用户确认；超时未处理时自动视为未批准并终止该次请求。</p><div class="field-row"><label for="appApprovalTimeout">确认时限（秒）</label><input id="appApprovalTimeout" type="number" min="30" max="600" step="1"></div></div>'
    +'<div class="settings-group"><h4>文件护栏</h4><p class="hint">同一个文件同一时间只允许一个协作成员修改，防止多 Agent 互相覆盖；这些值只影响之后的占用与续期。</p>'
    +'<div class="field-row"><label for="appGuardIdleMinutes">自动占用空闲释放（分钟）</label><input id="appGuardIdleMinutes" type="number" min="5" max="240" step="1"></div>'
    +'<div class="field-row"><label for="appClaimDefaultMinutes">明着占用默认时长（分钟）</label><input id="appClaimDefaultMinutes" type="number" min="5" max="720" step="1"></div>'
    +'<div class="field-row"><label for="appClaimMaxMinutes">明着占用最长时长（分钟）</label><input id="appClaimMaxMinutes" type="number" min="30" max="720" step="1"></div></div>'
    +'<div class="settings-group"><h4>快照与撤回</h4><p class="hint">Git 工作目录可以拍摄执行前快照并按步撤回；非 Git 目录缺少这层保护。</p>'
    +'<div class="field-row"><label for="appNonGitPolicy">非 Git 目录干活</label><select id="appNonGitPolicy"><option value="warn">提醒后允许执行</option><option value="block">阻止执行</option></select></div></div>'
    +'<div class="settings-save-bar"><button type="button" class="pri" id="appSettingsSave" disabled>保存执行设置</button><button type="button" id="appSettingsDiscard" hidden>放弃修改</button><div class="hint" id="appSettingsState" aria-live="polite">主机设置 · 正在读取…</div></div>';
}

function renderGeneralTab() {
  const theme = getThemePref();
  const lang = getLangPref();
  const prefs = getUiPrefs();
  const seg = (attr, val, cur, label) => '<button type="button" data-' + attr + '="' + val + '" aria-pressed="' + String(val === cur) + '">' + esc(label) + '</button>';
  return '<div class="settings-group"><h4>' + esc(t('settings.theme')) + '</h4><p class="hint">' + esc(t('settings.themeHint')) + '</p>'
    + '<div class="settings-segmented">'
    + seg('theme-choice', 'system', theme, t('settings.themeSystem'))
    + seg('theme-choice', 'light', theme, t('settings.themeLight'))
    + seg('theme-choice', 'dark', theme, t('settings.themeDark'))
    + '</div></div>'
    + '<div class="settings-group"><h4>' + esc(t('settings.lang')) + '</h4><p class="hint">' + esc(t('settings.langHint')) + '</p>'
    + '<div class="settings-segmented">'
    + seg('lang-choice', 'auto', lang, t('settings.langAuto'))
    + seg('lang-choice', 'zh-CN', lang, t('settings.langZh'))
    + seg('lang-choice', 'en', lang, 'English (Beta)')
    + '</div></div>'
    + '<div class="settings-group"><h4>阅读密度与宽度</h4><p class="hint">只影响当前客户端，立即生效。</p>'
    + '<div class="settings-field-label">文字大小</div><div class="settings-segmented">'
    + uiChoice('textSize','small',prefs.textSize,'紧凑')
    + uiChoice('textSize','standard',prefs.textSize,'标准')
    + uiChoice('textSize','large',prefs.textSize,'较大')
    + '</div><div class="settings-field-label" style="margin-top:12px">会话内容宽度</div><div class="settings-segmented">'
    + uiChoice('transcriptWidth','narrow',prefs.transcriptWidth,'专注')
    + uiChoice('transcriptWidth','comfortable',prefs.transcriptWidth,'舒适')
    + uiChoice('transcriptWidth','wide',prefs.transcriptWidth,'宽屏')
    + '</div></div>'
    + '<div class="settings-group"><h4>辅助功能</h4>'
    + uiCheck('prefReduceMotion',prefs.reduceMotion,'减少界面动效')
    + uiCheck('prefHighContrast',prefs.highContrast,'增强界面边界对比')
    + '</div>';
}

function renderAgentsTab() {
  const {active,presets} = groupAgentSettings(CONTACTS, agCat);
  const rows = agents => agents.map(a => {
    const status = typeof contactStatusLabel === 'function' ? contactStatusLabel(a) : '';
    const channel = typeof contactChannelLabel === 'function' ? contactChannelLabel(a) : (a.driver || '');
    return '<div class="ext-item"><div class="ext-item-top"><b>' + esc(a.label || a.id) + '</b>'
      + '<span class="ext-badge">@' + esc(a.id) + '</span>'
      + '<span class="ext-badge">' + esc(channel) + '</span>'
      + (status ? '<span class="ext-badge">' + esc(status) + '</span>' : '')
      + '<button type="button" style="margin-left:auto" data-settings-agent="' + esc(a.id) + '">配置</button></div></div>';
  }).join('');
  return '<div class="ext-toolbar"><p class="hint" style="margin:0">一键扫描并配置本机桌面端、CLI 端或自定义 Harness。</p>'
    + '<div class="ext-actions"><button type="button" id="settingsOpenHeartbeat">连接与心跳</button><button type="button" class="pri" id="settingsAddAgent">＋ 扫描与接入 Harness</button></div></div>'
    + '<div class="ext-list">' + (rows(active) || '<p class="hint">尚未接入 Agent。</p>') + '</div>'
    + (presets.length ? '<details class="connection-advanced"><summary>其他预置 Agent（' + presets.length + '）</summary><div class="ext-list">' + rows(presets) + '</div></details>' : '')
    + (typeof isLocalWorkspace === 'function' && isLocalWorkspace() ? '<details class="connection-advanced" id="settingsWorkerDetails"><summary>执行设备（挂载远端 Agent）</summary><p class="hint">本机执行 ID：<code id="connHostIdentity">读取中…</code></p><div id="connWorkerDevices"><p class="hint">展开后加载执行设备…</p></div></details>' : '');
}

function renderExtensionsContent(data, errorMsg) {
  const local = isLocalWorkspace();
  const roots = (data && data.skill_roots) || [];
  const importRoots = roots.filter(r => r && r.can_import);
  const items = ((data && data.items) || []).filter(i => i && i.kind === extSubTab);
  const subtabs = [
    ['skill', t('ext.skill')],
    ['plugin', t('ext.plugin')],
    ['mcp', t('ext.mcp')],
  ];
  let html = '<div class="ext-toolbar"><div class="ext-subtabs" role="tablist">'
    + subtabs.map(([id, label]) => '<button type="button" role="tab" data-ext-subtab="' + id + '" aria-selected="' + String(id === extSubTab) + '">' + esc(label) + '</button>').join('')
    + '</div><div class="ext-actions">'
    + (local && extSubTab === 'skill' && importRoots.length ? '<button type="button" class="pri" id="extImportToggle">' + esc(t('ext.import')) + '</button>' : '')
    + '<button type="button" id="extRefreshBtn">' + esc(t('ext.refresh')) + '</button>'
    + '</div></div>';

  if (errorMsg) {
    return html + '<p class="ext-error" role="alert">' + esc(errorMsg) + '</p>';
  }

  if (extImportOpen && local && extSubTab === 'skill' && importRoots.length) {
    const agents = [...new Set(importRoots.map(r => r.agent_id))];
    const pid = activeProjectId();
    const desktopBridge = window.anyDesktop || window.cojamDesktop;
    const canPick = Boolean(desktopBridge && desktopBridge.canChooseWorkdir());
    html += '<div class="ext-import-box" id="extImportBox"><h4>' + esc(t('ext.import')) + '</h4>'
      + '<div class="ext-import-grid">'
      + '<label>目标 Agent<select id="extImpAgent">' + agents.map(a => '<option value="' + esc(a) + '">' + esc(a) + '</option>').join('') + '</select></label>'
      + '<label>导入范围<select id="extImpScope"><option value="user">个人（全局）</option>' + (pid ? '<option value="project">当前项目</option>' : '') + '</select></label>'
      + '<label class="full">本地技能文件夹路径（含 SKILL.md）<div class="ext-import-path-row"><input id="extImpPath" placeholder="例如：D:\\skills\\my-skill">'
      + (canPick ? '<button type="button" id="extImpPick">选择文件夹</button>' : '') + '</div></label>'
      + '</div><p class="ext-error" id="extImpErr" role="alert"></p>'
      + '<div class="btns" style="margin-top:10px"><button type="button" id="extImpCancel">取消</button><button type="button" class="pri" id="extImpSubmit">导入</button></div></div>';
  }

  if (extSubTab === 'skill' && roots.length) {
    html += '<div class="ext-roots">' + roots.map(r =>
      '<div class="ext-root-row"><span><b>' + esc(r.agent_id) + '</b> · ' + esc(r.scope === 'project' ? t('ext.scopeProject') : t('ext.scopeUser')) + '</span>'
      + '<span class="ext-root-path">' + esc(r.path || '') + '</span>'
      + (local && r.can_open ? '<button type="button" data-open-root="' + esc(r.id) + '">' + esc(t('ext.openFolder')) + '</button>' : '')
      + '</div>'
    ).join('') + '</div>';
  }

  if (!items.length) {
    html += '<p class="hint">当前分类下暂未发现扩展条目。</p>';
    return html;
  }

  html += '<div class="ext-list">' + items.map(item => {
    const badges = classifyExtensionBadges(item);
    const agents = (item.agent_ids || []).map(a => '<span class="ext-badge">' + esc(a) + '</span>').join('');
    const badgeHtml = badges.map(b => '<span class="ext-badge' + (b.tone ? ' ' + b.tone : '') + '">' + esc(b.label) + '</span>').join('');
    return '<div class="ext-item"><div class="ext-item-top"><b>' + esc(item.name || item.id) + '</b>' + agents + badgeHtml + '</div>'
      + (item.description ? '<p class="ext-item-desc">' + esc(item.description) + '</p>' : '')
      + (item.source ? '<div class="ext-item-meta">' + esc(item.source) + '</div>' : '')
      + '</div>';
  }).join('') + '</div>';
  return html;
}

function renderAboutTab() {
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '');
  const mod = isMac ? '⌘' : 'Ctrl';
  const rows = [
    [`${mod}+K`, '命令面板 / 搜索会话'],
    [`${mod}+B`, '展开 / 收起左侧栏'],
    [`${mod}+\\`, '展开 / 收起右侧详情栏'],
    [`${mod}+N`, '新建会话'],
    [`${mod}+F`, '会话内全文搜索'],
    [`${mod}+,`, '打开设置'],
    [`${mod}+ / - / 0`, '界面缩放与重置'],
    ['Alt+↑ / ↓', '切换上一场 / 下一场会话'],
  ];
  return '<div class="settings-group"><h4>AnY · Agents and You</h4>'
    + '<p class="hint" id="aboutVersionText">正在读取版本信息…</p>'
    + '<div class="btns" style="justify-content:flex-start;margin-top:12px">'
    + '<button type="button" class="pri" id="aboutCheckUpdate">检查更新</button></div>'
    + '<div id="aboutUpdateStatus" class="hint" style="margin-top:10px" aria-live="polite"></div></div>'
    + '<div class="settings-group"><h4>快捷键一览</h4>'
    + '<div class="shortcuts-table">' + rows.map(([k, desc]) => '<div class="shortcut-row"><kbd>' + esc(k) + '</kbd><span>' + esc(desc) + '</span></div>').join('') + '</div></div>';
}

// Keep edits in this window only. Save changed fields to avoid overwriting CLI changes.
const settingsDrafts = new Map();
async function bindAppSettingsTab(kind){
  const body=document.getElementById('settingsBody'),state=document.getElementById('appSettingsState');
  if(!body)return;
  const setState=text=>{if(state)state.textContent=text||''};
  try{
    const r=await fetch('/api/settings/app',{cache:'no-store'});
    const d=await r.json();
    if(!r.ok)throw new Error(d.error||'读取失败');
    if(body.isConnected === false)return;
    const cfg={...d.settings,...settingsDrafts.get(kind)};
    if(kind==='behavior'){
      const ta=document.getElementById('appGlobalInstructions'),sel=document.getElementById('appResponseLanguage'),count=document.getElementById('appInstructionsCount');
      if(ta)ta.value=cfg.global_instructions||'';
      if(sel)sel.value=cfg.response_language||'auto';
      const inviteDays=document.getElementById('appInviteExpiryDays'),invitePost=document.getElementById('appInviteDefaultPost'),inviteTrigger=document.getElementById('appInviteDefaultTrigger');
      if(inviteDays)inviteDays.value=cfg.invite_expiry_days||7;
      if(invitePost)invitePost.checked=cfg.invite_default_post!==false;
      if(inviteTrigger)inviteTrigger.checked=cfg.invite_default_trigger===true;
      const sync=()=>{if(count&&ta)count.textContent=String(ta.value.length)};
      if(ta)ta.oninput=sync;sync();
    }else{
      const mode=document.getElementById('appDefaultMode'),wd=document.getElementById('appDefaultWorkdir'),timeout=document.getElementById('appApprovalTimeout'),choose=document.getElementById('appChooseWorkdir'),hint=document.getElementById('appDefaultWorkdirHint');
      if(mode)mode.value=cfg.default_room_mode||'discuss';
      if(wd)wd.value=cfg.default_workdir||'';
      if(timeout)timeout.value=cfg.approval_timeout_seconds||90;
      const guardIdle=document.getElementById('appGuardIdleMinutes'),claimDefault=document.getElementById('appClaimDefaultMinutes'),claimMax=document.getElementById('appClaimMaxMinutes'),nonGit=document.getElementById('appNonGitPolicy');
      if(guardIdle)guardIdle.value=cfg.file_guard_auto_idle_minutes||30;
      if(claimDefault)claimDefault.value=cfg.file_claim_default_minutes||30;
      if(claimMax)claimMax.value=cfg.file_claim_max_minutes||240;
      if(nonGit)nonGit.value=cfg.non_git_work_policy||'warn';
      if(hint)hint.textContent='留空时使用：'+(d.effective_default_workdir||'AnY 默认工作区')+'；后端会验证目录真实存在。';
      if(choose&&window.anyDesktop?.chooseWorkdir){
        choose.hidden=false;
        choose.onclick=async()=>{const picked=await window.anyDesktop.chooseWorkdir().catch(()=>null);if(picked&&wd){wd.value=picked;wd.dispatchEvent(new Event("input",{bubbles:true}))}};
      }
    }
    const save=document.getElementById('appSettingsSave');
    const discard=document.getElementById('appSettingsDiscard');
    const readForm=()=>kind==='behavior'
        ?{global_instructions:document.getElementById('appGlobalInstructions')?.value||'',response_language:document.getElementById('appResponseLanguage')?.value||'auto',invite_expiry_days:Number(document.getElementById('appInviteExpiryDays')?.value||7),invite_default_post:document.getElementById('appInviteDefaultPost')?.checked!==false,invite_default_trigger:document.getElementById('appInviteDefaultTrigger')?.checked===true}
        :{default_room_mode:document.getElementById('appDefaultMode')?.value||'discuss',default_workdir:document.getElementById('appDefaultWorkdir')?.value||'',approval_timeout_seconds:Number(document.getElementById('appApprovalTimeout')?.value||90),file_guard_auto_idle_minutes:Number(document.getElementById('appGuardIdleMinutes')?.value||30),file_claim_default_minutes:Number(document.getElementById('appClaimDefaultMinutes')?.value||30),file_claim_max_minutes:Number(document.getElementById('appClaimMaxMinutes')?.value||240),non_git_work_policy:document.getElementById('appNonGitPolicy')?.value||'warn'};
    const track=()=>{
      const changes=Object.fromEntries(Object.entries(readForm()).filter(([key,value])=>value!==d.settings[key]));
      const dirty=Object.keys(changes).length>0;
      if(dirty)settingsDrafts.set(kind,changes);else settingsDrafts.delete(kind);
      save.disabled=!dirty;
      discard.hidden=!dirty;
      setState(dirty?'主机设置 · 未保存，切页保留草稿':'主机设置 · 保存后生效');
    };
    body.addEventListener('input',track);
    body.addEventListener('change',track);
    discard.onclick=()=>{settingsDrafts.delete(kind);openAppSettings(kind)};
    track();
    if(save)save.onclick=async()=>{
      const payload=settingsDrafts.get(kind);
      if(!payload)return;
      save.disabled=true;setState('正在保存…');
      const [ok,res]=await post('/api/settings/app',payload);
      if(!ok){save.disabled=false;setState(res?.error||'保存失败，草稿已保留');return}
      d.settings=res.settings||{...d.settings,...payload};
      if(settingsDrafts.get(kind)===payload)settingsDrafts.delete(kind);
      if(body.isConnected===false)return;
      track();
      if(!settingsDrafts.has(kind))setState('已保存到当前主机');

    };
  }catch(e){setState('无法读取主机应用设置：'+(e.message||e))}
}

function bindNotificationSettings(body){
  ['notifyApprovals','notifyCompleted','notifyFailures'].forEach(id=>{
    const box=document.getElementById(id);
    if(box)box.onchange=()=>setUiPref(id,box.checked);
  });
}

function bindPrivacySettings(body){
  const openDir=document.getElementById('privacyOpenDataDir'),hint=document.getElementById('privacyDataHint');
  const canDesktop=Boolean(window.anyDesktop?.openDataDir);
  if(openDir){
    openDir.disabled=!canDesktop;
    openDir.onclick=()=>window.anyDesktop?.openDataDir?.().catch(()=>{});
  }
  if(hint&&canDesktop)hint.textContent='数据目录包含会议与本地配置，请谨慎分享其中文件。';
  const sessions=document.getElementById('privacyOpenSessions');
  if(sessions)sessions.onclick=()=>{hideModal();document.getElementById('bList')?.click()};

  const exportBtn=document.getElementById('privacyExportData'),exportState=document.getElementById('privacyExportState');
  if(exportBtn)exportBtn.onclick=async()=>{
    exportBtn.disabled=true;
    if(exportState)exportState.textContent='正在整理会议与配置，大附件可能需要一些时间…';
    try{
      const response=await fetch('/api/data/export',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(!response.ok){
        let message='导出失败';
        try{message=(await response.json()).error||message}catch(e){}
        throw Error(message);
      }
      const blob=await response.blob();
      const url=URL.createObjectURL(blob);
      const link=document.createElement('a');
      const stamp=new Date().toISOString().slice(0,19).replace(/[:T]/g,'-');
      link.href=url;
      link.download='any-local-data-'+stamp+'.zip';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),5000);
      if(exportState)exportState.textContent='已开始下载，已排除后台任务文件。消息和附件可能含敏感信息，旧版导出包可能包含任务密钥，请勿公开分享。';
    }catch(error){
      if(exportState)exportState.textContent=error.message||'导出失败';
    }finally{exportBtn.disabled=false}
  };

  const trashDays=document.getElementById('privacyTrashDays'),trashSave=document.getElementById('privacyTrashSave'),trashState=document.getElementById('privacyTrashState');
  fetch('/api/settings/app',{cache:'no-store'}).then(r=>r.json().then(d=>({ok:r.ok,d}))).then(({ok,d})=>{
    if(!ok)throw Error((d&&d.error)||'无法读取主机设置');
    if(trashDays&&trashDays.isConnected)trashDays.value=(d.settings||{}).trash_retention_days??0;
  }).catch(error=>{if(trashState)trashState.textContent=error.message||'无法读取回收站策略'});
  if(trashSave)trashSave.onclick=async()=>{
    trashSave.disabled=true;
    if(trashState)trashState.textContent='正在保存…';
    const [ok,data]=await post('/api/settings/app',{trash_retention_days:Number(trashDays?.value||0)});
    trashSave.disabled=false;
    if(trashState)trashState.textContent=ok?'已保存。超过期限的回收站内容会在后台清理。':((data&&data.error)||'保存失败');
  };

  const hostReset=document.getElementById('privacyResetHostSettings'),hostState=document.getElementById('privacyHostResetState');
  if(hostReset)hostReset.onclick=async()=>{
    const confirmed=typeof uiConfirm==='function'
      ?await uiConfirm('恢复全局协作约定、执行安全、邀请默认值和回收站策略为出厂默认？会议、联系人和邀请不会被删除。',{title:'重置主机设置',confirmText:'重置'})
      :confirm('恢复主机协作与执行设置为出厂默认？');
    if(!confirmed)return;
    hostReset.disabled=true;
    const [ok,data]=await post('/api/settings/app/reset',{});
    hostReset.disabled=false;
    if(hostState)hostState.textContent=ok?'已恢复出厂默认。':((data&&data.error)||'重置失败');
    if(ok&&trashDays)trashDays.value='0';
  };

  const reset=document.getElementById('privacyResetLocalPrefs'),state=document.getElementById('privacyResetState');
  if(reset)reset.onclick=()=>{
    [UI_PREF_KEY,'any_theme','any_lang','any_desktop_nav_collapsed','any_nav_collapsed'].forEach(key=>{try{localStorage.removeItem(key)}catch(e){}});
    if(state)state.textContent='已清除，正在刷新界面…';
    setTimeout(()=>location.reload(),450);
  };
}

function bindDesktopSettings(body){
  const launch=document.getElementById('desktopLaunchAtLogin'),tray=document.getElementById('desktopMinimizeToTray'),hint=document.getElementById('desktopPrefsHint');
  if(window.anyDesktop?.getPrefs){
    window.anyDesktop.getPrefs().then(prefs=>{
      if(launch&&launch.isConnected){
        launch.checked=Boolean(prefs&&prefs.launchAtLogin);
        launch.disabled=prefs&&prefs.launchAtLoginSupported===false;
      }
      if(tray&&tray.isConnected)tray.checked=Boolean(prefs&&prefs.minimizeToTray);
      if(hint&&prefs&&prefs.launchAtLoginSupported===false)hint.textContent='当前开发/便携形态不支持注册开机启动；正式安装版可用。';
    }).catch(()=>{});
  }
  if(launch)launch.onchange=()=>window.anyDesktop?.setPrefs?.({launchAtLogin:launch.checked}).catch(()=>{});
  if(tray)tray.onchange=()=>window.anyDesktop?.setPrefs?.({minimizeToTray:tray.checked}).catch(()=>{});
  const logs=document.getElementById('desktopOpenLogs'),dir=document.getElementById('desktopOpenDataDir'),about=document.getElementById('desktopOpenAbout');
  if(logs)logs.onclick=()=>window.anyDesktop?.openLogs?.().catch(()=>{});
  if(dir)dir.onclick=()=>window.anyDesktop?.openDataDir?.().catch(()=>{});
  if(about)about.onclick=()=>openAppSettings('about');
}

async function bindSettingsTab(tab) {
  const body = document.getElementById('settingsBody');
  if (!body) return;
  if (tab === 'general') {
    body.querySelectorAll('[data-theme-choice]').forEach(btn => {
      btn.onclick = () => {
        applyTheme(btn.dataset.themeChoice);
        root.anyCloudAccount?.setPreference('theme', getThemePref());
        openAppSettings('general');
      };
    });
    body.querySelectorAll('[data-lang-choice]').forEach(btn => {
      btn.onclick = () => {
        applyLang(btn.dataset.langChoice);
        root.anyCloudAccount?.setPreference('language', getLangPref());
        openAppSettings('general');
      };
    });
    body.querySelectorAll('[data-ui-choice]').forEach(btn => {
      btn.onclick = () => {
        const [key, value] = btn.dataset.uiChoice.split(':');
        setUiPref(key, value);
        openAppSettings('general');
      };
    });
    [['prefReduceMotion','reduceMotion'],['prefHighContrast','highContrast']].forEach(([id,key])=>{
      const box=document.getElementById(id);
      if(box)box.onchange=()=>setUiPref(key,box.checked);
    });
  } else if (tab === 'behavior' || tab === 'execution') {
    bindAppSettingsTab(tab);
  } else if (tab === 'notifications') {
    bindNotificationSettings(body);
  } else if (tab === 'privacy') {
    bindPrivacySettings(body);
  } else if (tab === 'desktop') {
    bindDesktopSettings(body);
  } else if (tab === 'hosts') {
    bindHostCenter(body);
  } else if (tab === 'personal') {
    const views = document.getElementById('deviceViews');
    if (views) {
      const logins = document.getElementById('settingsLoginDevices');
      const access = document.getElementById('settingsAccessDevices');
      views.querySelectorAll('button').forEach(button => {
        button.onclick = () => {
          views.querySelectorAll('button').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
          logins.hidden = button.dataset.view !== 'logins';
          access.hidden = !logins.hidden;
          if (!logins.hidden) root.anyCloudAccount?.mount(logins);
        };
      });
    }
    const personalQuickCard = document.getElementById('personalQuickQrMount');
    const devices = document.getElementById('settingsPersonalDevices');
    if (devices) devices.onclick = () => {
      pushModalBack(() => openAppSettings('personal'));
      startConnectionWizard('', 'mydevice');
    };
    const personalDeviceHandlers = reload => ({
      onConfigure: (device, rooms) => {
        if (typeof pushModalBack === 'function') pushModalBack(() => openAppSettings('personal'));
        if (typeof openOwnerDeviceConfig === 'function') openOwnerDeviceConfig(device, rooms);
      },
      onRevoke: async id => {
        const okConfirm = typeof uiConfirm === 'function'
          ? await uiConfirm('撤销后，这台设备下次请求就会失去完整界面。继续？', { title: '撤销设备', confirmText: '撤销设备', danger: true })
          : confirm('撤销后，这台设备下次请求就会失去完整界面。继续？');
        if (!okConfirm) return;
        const [ok, res] = await post('/api/devices/revoke', { id });
        if (!ok) { await notifyAlert((res && res.error) || '撤销失败', { title: '撤销失败' }); return; }
        personalDevicesCache = null;
        personalDevicesCacheAt = 0;
        if (typeof refreshContacts === 'function') await refreshContacts();
        if (typeof loadState === 'function') await loadState();
        if (listEl.isConnected) await reload(true);
      },
    });
    const listEl = document.getElementById('personalDeviceList');
    const pendingEl = document.getElementById('personalPendingRequests');
    if (listEl && typeof fetch === 'function') {
      let readingDevices;
      const paintPersonal = data => {
        if (typeof renderPendingLoginRequests === 'function' && pendingEl && pendingEl.isConnected) {
          renderPendingLoginRequests(pendingEl, data.pending_requests || [], {
            onChanged: async () => {
              personalDevicesCache = null;
              personalDevicesCacheAt = 0;
              if (typeof refreshContacts === 'function') await refreshContacts();
              await loadPersonalDevices(true);
            },
          });
        }
        if (typeof renderOwnerDevicesList === 'function' && listEl.isConnected) {
          renderOwnerDevicesList(listEl, data.devices || [], data.rooms || [], personalDeviceHandlers(loadPersonalDevices));
        }
      };
      const loadPersonalDevices = async (force) => {
        if (readingDevices) {
          await readingDevices;
          if (!force || !listEl.isConnected) return;
          if (readingDevices) return readingDevices;
        }
        if (!force && personalDevicesCache && Date.now() - personalDevicesCacheAt < 15000) {
          paintPersonal(personalDevicesCache);
          return;
        }
        readingDevices = (async () => {
          const response = await fetch('/api/devices', { cache: 'no-store' });
          const data = await response.json();
          if (!listEl.isConnected) return;
          if (!response.ok) throw Error((data && data.error) || '读取设备失败');
          personalDevicesCache = data;
          personalDevicesCacheAt = Date.now();
          paintPersonal(data);
        })().catch(() => {
          if (!listEl.isConnected) return;
          const retry = document.createElement('button');
          retry.type = 'button';
          retry.textContent = '重试读取设备';
          retry.onclick = async () => {
            retry.disabled = true;
            await loadPersonalDevices(true);
          };
          const message = document.createElement('p');
          message.className = 'hint';
          message.setAttribute('role', 'status');
          message.textContent = '暂时无法读取设备列表。';
          if (personalDevicesCache) paintPersonal(personalDevicesCache);
          else listEl.replaceChildren();
          listEl.append(message, retry);
        }).finally(() => { readingDevices = null; });
        return readingDevices;
      };
      loadPersonalDevices(true);
      if (pendingEl) {
        pendingEl.refreshRequests = rows => {
          if (!readingDevices && !pendingEl.contains(document.activeElement) &&
              JSON.stringify(rows) !== JSON.stringify(personalDevicesCache?.pending_requests || [])) {
            return loadPersonalDevices(true);
          }
        };
      }

      if (personalQuickCard && isLocalWorkspace()) {
        const showQuickCard = net => {
          if (!personalQuickCard.isConnected) return;
          const addresses = net.mode === 'local_only' ? [] : Array.from(new Set([
            net.preferred_public_base, net.tailscale_serve_url, net.tailscale_url, net.lan_url,
          ].filter(Boolean)));
          const unavailable = net.mode === 'local_only' ? '当前主机仅允许本机访问。' : '未检测到可用入口，请检查网络。';
          personalQuickCard.innerHTML = '<div class="remote-qr-card">'
            + '<div class="remote-qr-head"><h4>手机扫码直连</h4><button type="button" class="link-btn" id="personalQuickQrNetwork">网络与访问</button></div>'
            + (addresses.length ? '<p class="hint">仅供本人使用。扫码即可控制这台主机，无需再次确认。生成新码会作废上一张直连码。</p>'
              + '<div class="remote-qr-body"><div class="remote-qr-visual">'
              + '<div id="personalQuickQrBox" class="remote-qr-box" hidden></div>'
              + '<div id="personalQuickQrStatus" class="remote-qr-status" role="status">接入码一次有效，' + Math.ceil((net.code_ttl_seconds || 600) / 60) + ' 分钟后过期</div></div>'
              + '<div class="remote-qr-side"><label class="remote-qr-addr">主机地址<select id="personalQuickQrBase">'
              + addresses.map(url => '<option>' + esc(url) + '</option>').join('') + '</select></label>'
              + '<label class="remote-qr-addr">设备授权期限<select id="personalQuickQrDuration">' + deviceDurationOptions(net) + '</select></label>'
              + '<div class="remote-qr-actions"><button type="button" class="pri" id="personalQuickQrRefresh">生成一次性二维码</button>'
              + '<button type="button" id="personalQuickQrCopy" hidden>复制直连链接</button><button type="button" id="personalQuickQrCancel" hidden>作废此码</button></div></div></div>'
              : '<p class="hint">' + unavailable + '</p>') + '</div>';
          const get = id => personalQuickCard.querySelector('#personalQuickQr' + id);
          get('Network').onclick = () => openAppSettings('network');
          if (!addresses.length) return;
          const box = get('Box'), status = get('Status'), issue = get('Refresh'), cancel = get('Cancel');
          const copy = get('Copy'), duration = get('Duration'), base = get('Base');
          let active = null, timer;
          const reset = message => {
            clearInterval(timer);
            active = null;
            box.replaceChildren();
            box.hidden = cancel.hidden = copy.hidden = true;
            base.disabled = duration.disabled = issue.disabled = false;
            status.textContent = message;
          };
          cancel.onclick = async () => {
            const code = active;
            cancel.disabled = true;
            const [ok, result] = await post('/api/devices/code/cancel', {id: code.id});
            cancel.disabled = false;
            if (active !== code) return;
            if (ok) reset('直连码已作废，已连接设备不受影响。');
            else status.textContent = result?.error || '作废失败，请重试';
          };
          if (net.active_quick_code) {
            active = net.active_quick_code;
            cancel.hidden = false;
            status.textContent = '已有直连码 · ' + new Date(active.expires * 1000).toLocaleTimeString() + ' 到期';
          }
          copy.onclick = async () => {
            if (active && await copyText(active.url) !== false) copy.textContent = '已复制';
          };
          issue.onclick = async () => {
            issue.disabled = base.disabled = duration.disabled = true;
            cancel.hidden = true;
            status.textContent = '正在生成…';
            const [ok, result] = await post('/api/devices/code', {base: base.value, label: '手机设备', personal: true,
              quick: true, ttl_seconds: duration.value === 'never' ? null : Number(duration.value)});
            if (!box.isConnected) {
              if (ok && result?.id) await post('/api/devices/code/cancel', {id: result.id});
              return;
            }
            if (!ok || !result?.url) return reset(result?.error || '生成失败，请检查网络');
            active = result;
            copy.textContent = '复制直连链接';
            box.hidden = cancel.hidden = copy.hidden = false;
            renderConnectionQrUrl('personalQuickQrBox', result.url);
            status.textContent = '一次有效 · ' + new Date(result.expires * 1000).toLocaleTimeString() + ' 到期';
            timer = setInterval(async () => {
              if (!box.isConnected || !box.closest('#modal.show')) { clearInterval(timer); return; }
              try {
                const r = await fetch('/api/devices/code/status?id=' + encodeURIComponent(result.id), {cache:'no-store'});
                const state = await r.json();
                if (active !== result || !box.isConnected) return;
                if (r.status === 404 || state.expired) reset('直连码已失效，请重新生成。');
                else if (state.used) {
                  reset('新设备已连接，直连码已失效。');
                  await loadPersonalDevices(true);
                }
              } catch { status.textContent = '暂时无法检查连接状态'; }
            }, 2000);
          };
        };
        const loadQuickCard = async () => {
          personalQuickCard.textContent = '正在读取扫码连接设置…';
          try {
            const response = await fetch('/api/settings/network', {cache:'no-store'});
            if (!response.ok) throw Error();
            showQuickCard(await response.json());
          } catch {
            if (!personalQuickCard.isConnected) return;
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.textContent = '重试读取连接设置';
            retry.onclick = loadQuickCard;
            personalQuickCard.replaceChildren('暂时无法读取扫码连接设置。 ', retry);
          }
        };
        loadQuickCard();
      }
    }
  } else if (tab === 'network') {
    const mount = document.getElementById('settingsNetworkMount');
    if (mount && typeof fetch === 'function') {
      const local = isLocalWorkspace();
      const renderNetwork = net => {
        const modeById = Object.fromEntries((Array.isArray(net.modes) ? net.modes : []).map(m => [m.id, m]));
        const curMode = net.mode || 'direct';
        const isPrivate = curMode === 'direct' || curMode === 'custom_domain';
        const curScope = curMode === 'local_only' ? 'local_only' : (isPrivate ? 'private' : curMode);
        const curPrivateKind = curMode === 'custom_domain' ? 'custom_domain' : 'direct';
        const customUrl = net.custom_base_url || '';
        const preferred = net.preferred_public_base || '';
        const detected = [
          net.tailscale_serve_url ? 'Tailscale Serve HTTPS：<code>' + esc(net.tailscale_serve_url) + '</code>' : '',
          net.tailscale_url ? 'Tailscale 直连：<code>' + esc(net.tailscale_url) + '</code>' : '',
          net.lan_url ? '局域网地址：<code>' + esc(net.lan_url) + '</code>' : '',
        ].filter(Boolean);
        const scopes = [
          modeById.local_only || {
            id: 'local_only',
            label: '仅本机',
            desc: '只允许当前电脑访问（127.0.0.1），关闭局域网与远程入口。',
            available: true,
          },
          {
            id: 'private',
            label: '私有网络 / 自建部署（默认）',
            desc: '支持局域网、异地组网、内网域名、反向代理或自建穿透，全端统一同一主入口。',
            available: true,
          },
          modeById.cloud_relay || {
            id: 'cloud_relay',
            label: 'AnY 加密云中继',
            desc: '免配置公网直连：登录云账号自动获得专属 HTTPS 入口，全程 TLS 加密转发且云端不保存任何会话与文件，不暴露设备名与内网 IP。',
            available: true,
          },
        ];
        const privateKinds = [
          {
            id: 'direct',
            label: '自动探测局域网 / 私有网络地址（默认，无需配置）',
            desc: '无需填写域名，自动选用可用的局域网或私有网络地址。',
          },
          {
            id: 'custom_domain',
            label: '手动指定自定义域名 / 反向代理地址',
            desc: '填入你自己的内网域名或反代穿透地址（Nginx / Caddy / Cloudflare Tunnel / frp），不暴露本机设备名与内网 IP。',
          },
        ];
        const renderCard = (name, item, selectedId, extraClass, disabled) => '<label class="network-mode-card'
          + (extraClass ? ' ' + extraClass : '')
          + (selectedId === item.id ? ' is-active' : '')
          + (disabled ? ' is-disabled' : '') + '">'
          + '<input type="radio" name="' + name + '" value="' + esc(item.id) + '"'
          + (selectedId === item.id ? ' checked' : '') + (disabled ? ' disabled' : '') + '>'
          + '<span><b>' + esc(item.label) + '</b><small>' + esc(item.desc) + '</small></span></label>';
        const privatePanelHtml = '<div id="networkPrivatePanel" class="network-private-panel"' + (isPrivate ? '' : ' hidden') + '>'
          + '<div class="network-submodes">'
          + privateKinds.map(k => renderCard('networkPrivateKind', k, curPrivateKind, 'network-subcard', !local)).join('')
          + '</div>'
          + '<div id="networkCustomUrlRow" class="network-custom-row"' + (curPrivateKind === 'custom_domain' ? '' : ' hidden') + '>'
          + '<label>自定义对外访问根地址<input id="networkCustomUrl" type="url" placeholder="https://any.example.com" value="' + esc(customUrl) + '"' + (local ? '' : ' disabled') + '></label>'
          + '<p class="hint">填写完整根地址后，所有配对二维码和游客邀请链接都会统一走此入口，不会暴露本机设备名和内网 IP。</p>'
          + '</div></div>';
        const relayInfo = net.cloud_relay || {};
        const relayStateMap = {
          connected: { text: '已连接', cls: 'is-ok' },
          connecting: { text: '正在连接…', cls: 'is-warn' },
          reconnecting: { text: '正在重连…', cls: 'is-warn' },
          signed_out: { text: '请登录云账号', cls: 'is-muted' },
          disabled: { text: '未启用', cls: 'is-muted' },
          error: { text: '连接异常', cls: 'is-err' },
        };
        const relayBadge = relayStateMap[relayInfo.state] || relayStateMap.disabled;
        const relayStatusHtml = local
          ? '<div id="networkCloudRelayStatus" class="cloud-relay-status-box"' + (curScope === 'cloud_relay' ? '' : ' hidden') + '>'
            + '<div class="cloud-relay-status-head">'
            + '<span class="cloud-relay-pill ' + relayBadge.cls + '">' + esc(relayBadge.text) + '</span>'
            + (relayInfo.region ? '<span class="hint">节点：' + esc(relayInfo.region) + '</span>' : '')
            + '</div>'
            + (relayInfo.public_url
              ? '<div class="cloud-relay-url-row"><code>' + esc(relayInfo.public_url) + '</code>'
                + '<button type="button" id="networkRelayCopyBtn">复制地址</button></div>'
              : '<p class="hint" style="margin:6px 0 0">' + (relayInfo.state === 'signed_out' ? '请先登录 AnY 云账号以恢复云中继通道。' : '建立加密隧道后将自动显示专属 HTTPS 地址。') + '</p>')
            + (relayInfo.last_error ? '<p class="ext-error" style="margin:6px 0 0">最近错误：' + esc(relayInfo.last_error) + '</p>' : '')
            + '<div class="cloud-relay-status-actions">'
            + '<button type="button" id="networkRelayReconnectBtn">重新连接中继</button>'
            + '</div></div>'
          : '';
        const legacyBannerHtml = (local && net.legacy_relay_opt_in)
          ? '<div class="cloud-relay-account-bar" id="networkLegacyRelayBanner">'
            + '<span>你已登录 AnY 云账号，现在可以一键开启「AnY 加密云中继」，无需配置内网穿透即可在手机端直连本机。</span>'
            + '<button type="button" class="pri" id="networkEnableRelayBtn">一键开启云中继</button>'
            + '</div>'
          : '';
        const relayAccountHostHtml = local ? '<div id="networkCloudRelayAccountHost"></div>' + relayStatusHtml : '';
        mount.innerHTML = '<div class="settings-group"><h4>远程接入模式</h4>'
          + '<p class="hint">决定其他设备如何访问这台主机，并统一所有二维码、邀请链接与 CLI 的默认主入口。</p>'
          + legacyBannerHtml
          + (local ? '' : '<p class="hint connection-base-warning">切换网络模式请在运行 AnY 的电脑上进行。</p>')
          + '<div class="network-modes">'
          + scopes.map(s => renderCard('networkScope', s, curScope, '', !(local && s.available))
            + (s.id === 'private' ? privatePanelHtml : '')
            + (s.id === 'cloud_relay' ? relayAccountHostHtml : '')).join('')
          + '</div>'
          + (local ? '<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" class="pri" id="networkSaveBtn">保存网络设置</button></div>' : '')
          + '<p id="networkStatusMsg" class="hint" role="status"></p>'
          + '<p id="networkErrorMsg" class="ext-error" role="alert"></p>'
          + '</div>'
          + '<div class="settings-group"><h4>当前生效主入口</h4>'
          + '<p class="hint">' + (preferred ? '当前统一对外主入口：<code>' + esc(preferred) + '</code>' : (curMode === 'local_only' ? '已开启「仅本机」模式，外部设备无法访问此主机。' : (curMode === 'cloud_relay' ? '云中继尚未就绪，请先确认已登录云账号并保持网络连接。' : '当前未检测到可用远程地址（仅本机 127.0.0.1 可访问）。'))) + '</p>'
          + (detected.length ? '<div class="network-detected">' + detected.map(line => '<p class="hint">' + line + '</p>').join('') + '</div>' : '')
          + (net.hostname_hint ? '<p class="hint network-privacy-tip">隐私提示：' + esc(net.hostname_hint.message) + '</p>' : '')
          + '<p class="hint">未登录外部访问者仅能看到登录页，无法通过接口获取上述内网 IP 或主机地址。</p>'
          + '</div>';
        const reloadNetworkSnapshot = () => fetch('/api/settings/network', { cache: 'no-store' })
          .then(r => r.json().then(d => ({ ok: r.ok, d })))
          .then(({ ok, d }) => { if (ok && mount.isConnected) renderNetwork(d); })
          .catch(() => {});
        const syncRelayAccountBar = () => {
          const host = document.getElementById('networkCloudRelayAccountHost');
          if (!host) return;
          const cloudStatus = root.anyCloudAccount?.getStatus?.();
          if (!local || !(cloudStatus?.enabled || cloudStatus?.signed_in)) {
            host.innerHTML = '';
            return;
          }
          host.innerHTML = '<div class="cloud-relay-account-bar" id="networkCloudRelayAccountBar">'
            + (cloudStatus.signed_in
              ? '<span>已登录云账号 <strong>' + esc(cloudStatus.label) + '</strong>，可随时切换并启用 AnY 加密云中继。</span>'
                + '<button type="button" id="networkOpenCloudAccountBtn">管理云账号</button>'
              : '<span>启用云中继需先登录 AnY 云账号，用于识别你的设备并签发临时加密隧道凭证。</span>'
                + '<button type="button" class="pri" id="networkOpenCloudAccountBtn">登录云账号</button>')
            + '</div>';
          const openCloudFromNetwork = document.getElementById('networkOpenCloudAccountBtn');
          if (openCloudFromNetwork) openCloudFromNetwork.onclick = () => openAppSettings('cloud');
        };
        syncRelayAccountBar();
        const copyRelayBtn = document.getElementById('networkRelayCopyBtn');
        if (copyRelayBtn && relayInfo.public_url) {
          copyRelayBtn.onclick = async () => {
            try { await navigator.clipboard.writeText(relayInfo.public_url); copyRelayBtn.textContent = '已复制'; setTimeout(() => { if (copyRelayBtn.isConnected) copyRelayBtn.textContent = '复制地址'; }, 1500); } catch (_) {}
          };
        }
        const reconnectBtn = document.getElementById('networkRelayReconnectBtn');
        if (reconnectBtn) {
          reconnectBtn.onclick = async () => {
            reconnectBtn.disabled = true;
            const [ok, res] = await post('/api/settings/network/relay/reconnect', {});
            reconnectBtn.disabled = false;
            if (ok && res && res.network) renderNetwork(res.network);
            setTimeout(reloadNetworkSnapshot, 1200);
          };
        }
        const enableRelayBtn = document.getElementById('networkEnableRelayBtn');
        if (enableRelayBtn) {
          enableRelayBtn.onclick = async () => {
            enableRelayBtn.disabled = true;
            const [ok, res] = await post('/api/settings/network', { mode: 'cloud_relay' });
            enableRelayBtn.disabled = false;
            if (ok && res && res.network) {
              renderNetwork(res.network);
              setTimeout(reloadNetworkSnapshot, 1200);
            } else {
              const errEl = document.getElementById('networkErrorMsg');
              if (errEl) errEl.textContent = (res && res.error) || '开启失败';
            }
          };
        }
        if (typeof root.addEventListener === 'function') {
          if (typeof mount._cloudAccountListener === 'function' && typeof root.removeEventListener === 'function') {
            root.removeEventListener('any:cloud-account-changed', mount._cloudAccountListener);
          }
          const onCloudAccountChanged = () => {
            if (!mount.isConnected) {
              if (typeof root.removeEventListener === 'function') {
                root.removeEventListener('any:cloud-account-changed', onCloudAccountChanged);
              }
              return;
            }
            syncRelayAccountBar();
            reloadNetworkSnapshot();
          };
          mount._cloudAccountListener = onCloudAccountChanged;
          root.addEventListener('any:cloud-account-changed', onCloudAccountChanged);
        }
        const syncNetworkVisibility = () => {
          const scope = mount.querySelector('input[name="networkScope"]:checked')?.value || 'private';
          const subKind = mount.querySelector('input[name="networkPrivateKind"]:checked')?.value || 'direct';
          mount.querySelectorAll('input[name="networkScope"]').forEach(r => r.closest('.network-mode-card')?.classList.toggle('is-active', r.checked));
          mount.querySelectorAll('input[name="networkPrivateKind"]').forEach(r => r.closest('.network-mode-card')?.classList.toggle('is-active', r.checked));
          const panel = document.getElementById('networkPrivatePanel');
          if (panel) panel.hidden = scope !== 'private';
          const customRow = document.getElementById('networkCustomUrlRow');
          if (customRow) customRow.hidden = !(scope === 'private' && subKind === 'custom_domain');
          const relayBox = document.getElementById('networkCloudRelayStatus');
          if (relayBox) relayBox.hidden = scope !== 'cloud_relay';
        };
        mount.querySelectorAll('input[name="networkScope"], input[name="networkPrivateKind"]').forEach(radio => {
          radio.onchange = syncNetworkVisibility;
        });
        const saveBtn = document.getElementById('networkSaveBtn');
        if (saveBtn) saveBtn.onclick = async () => {
          const scope = mount.querySelector('input[name="networkScope"]:checked')?.value || 'private';
          const subKind = mount.querySelector('input[name="networkPrivateKind"]:checked')?.value || 'direct';
          const picked = scope === 'local_only'
            ? 'local_only'
            : (scope === 'cloud_relay' ? 'cloud_relay' : (subKind === 'custom_domain' ? 'custom_domain' : 'direct'));
          const customVal = (document.getElementById('networkCustomUrl')?.value || '').trim();
          const errEl = document.getElementById('networkErrorMsg');
          const stEl = document.getElementById('networkStatusMsg');
          if (errEl) errEl.textContent = '';
          if (stEl) stEl.textContent = '';
          saveBtn.disabled = true;
          const payload = picked === 'custom_domain' ? { mode: picked, custom_base_url: customVal } : { mode: picked };
          if (picked === 'local_only' && curMode !== 'local_only' &&
              !await uiConfirm('这会断开所有远程设备的主机访问。已有授权将保留，重新开放后可再次连接。', {title:'仅允许本机访问',confirmText:'关闭远程访问',danger:true})) {
            saveBtn.disabled = false;
            return;
          }
          const [ok, res] = await post('/api/settings/network', payload);
          saveBtn.disabled = false;
          if (!ok) {
            if (errEl) errEl.textContent = (res && res.error) || '保存失败';
            return;
          }
          renderNetwork(res.network || net);
          const nextSt = document.getElementById('networkStatusMsg');
          if (nextSt) nextSt.textContent = picked === 'local_only'
            ? '已切换为「仅本机」模式，远程访问已立即关闭。'
            : picked === 'cloud_relay'
              ? (res.network?.preferred_public_base ? '已开启 AnY 加密云中继，手机端登录同一云账号即可一键发现此主机。' : '已开启 AnY 加密云中继，正在建立加密隧道…')
              : res.network?.preferred_public_base ? '已保存主机入口，请在另一台设备上验证可达性。' : '已保存，暂未检测到可用入口。请检查网络后重新保存。';
          if (picked === 'cloud_relay') setTimeout(reloadNetworkSnapshot, 1200);
        };
      };
      fetch('/api/settings/network', { cache: 'no-store' })
        .then(r => r.json().then(d => ({ ok: r.ok, d })))
        .then(({ ok, d }) => {
          if (!mount.isConnected) return;
          if (!ok) throw Error((d && d.error) || '读取网络设置失败');
          renderNetwork(d);
        })
        .catch(err => {
          if (mount.isConnected) AnyDOM.error(mount, err.message || '读取网络设置失败');
        });
    }
  } else if (tab === 'cloud') {
    const cloudMount = document.getElementById('settingsCloudMount');
    if (cloudMount) root.anyCloudAccount?.mount(cloudMount);
    const recMount = document.getElementById('settingsRecoveryMount');
    if (recMount && isLocalWorkspace() && typeof fetch === 'function') {
      fetch('/api/devices', { cache: 'no-store' })
        .then(r => r.json().then(d => ({ ok: r.ok, d })))
        .then(({ ok, d }) => {
          if (!ok || !recMount.isConnected) return;
          const showCloudHost = Boolean(d.cloud_signed_in || (d.cloud_host && d.cloud_host.linked));
          recMount.innerHTML = '<details class="settings-recovery-details"><summary>紧急恢复与审批密钥（高级）</summary>'
            + '<p class="hint">日常手机清历史或换浏览器重连不需要密钥，直接通过 6 位验证码即可。仅当你丢失所有已授权设备、且不在主机旁需要远程一键撤销所有旧设备并冻结派活时，才会用到紧急恢复密钥。</p>'
            + '<div class="btns" style="justify-content:flex-start"><button type="button" id="connDeviceManagementKeys">生成恢复与审批密钥</button></div>'
            + '<div id="connDeviceKeys"></div>'
            + (showCloudHost
              ? '<details class="connection-advanced" style="margin-top:14px"><summary>云账号跨主机登记与恢复</summary>'
                + '<p class="hint">仅适用于同一 AnY 云账号下多台主机的集中应急冻结与恢复。</p>'
                + '<p id="connCloudHostStatus" role="status"></p>'
                + '<label>已有主机的审批密钥<input type="password" id="connCloudHostApproval" autocomplete="off"></label>'
                + '<button type="button" id="connCloudHostBind">登记此主机</button>'
                + '<label>旧云端恢复密钥<input type="password" id="connCloudHostRecovery" autocomplete="off"></label>'
                + '<label>原账号邮箱（设备名额已用完时填写）<input type="email" id="connCloudHostEmail"></label>'
                + '<label>邮箱验证码<input id="connCloudHostEmailCode" inputmode="numeric"></label>'
                + '<button type="button" id="connCloudHostSendCode">发送恢复验证码</button>'
                + '<label>新恢复密钥<input id="connCloudHostNewRecovery" readonly></label>'
                + '<label>新审批密钥<input id="connCloudHostNewApproval" readonly></label>'
                + '<div class="btns"><button type="button" id="connCloudHostGenerate">生成新密钥</button><button type="button" id="connCloudHostRecover">执行云账号恢复</button></div></details>'
              : '')
            + '<p id="settingsRecoveryErr" class="ext-error" role="alert"></p>'
            + '</details>';
          const createKeys = document.getElementById('connDeviceManagementKeys');
          if (createKeys) createKeys.onclick = async () => {
            if (!await notifyConfirm('生成新密钥会使旧恢复密钥和审批密钥失效。请妥善单独保存新密钥。', { title: '生成管理密钥' })) return;
            const [kOk, keys] = await post('/api/devices/management-keys', {});
            if (!kOk) {
              const err = document.getElementById('settingsRecoveryErr');
              if (err) err.textContent = (keys && keys.error) || '生成失败';
              return;
            }
            const box = document.getElementById('connDeviceKeys');
            if (!box) return;
            box.innerHTML = '<label>恢复密钥（仅显示一次）<input readonly></label><label>远程审批密钥（仅显示一次）<input readonly></label>';
            const inputs = box.querySelectorAll('input');
            inputs[0].value = keys.recovery;
            inputs[1].value = keys.approval;
          };
          if (showCloudHost && typeof bindCloudHostControls === 'function') {
            const fakeW = { seq: 0 };
            const origCurrent = typeof wizardCurrent === 'function' ? wizardCurrent : null;
            const origErr = typeof wizardError === 'function' ? wizardError : null;
            bindCloudHostControls(fakeW, d.cloud_host);
            void origCurrent; void origErr;
          }
        })
        .catch(() => {});
    }
  } else if (tab === 'agents') {
    const pushSettingsAgentsBack = () => {
      if (typeof pushModalBack === 'function') pushModalBack(() => openAppSettings('agents'));
    };
    const hb = document.getElementById('settingsOpenHeartbeat');
    if (hb) hb.onclick = () => { if (typeof openConnectionSettingsModal === 'function') { pushSettingsAgentsBack(); openConnectionSettingsModal(); } };
    const add = document.getElementById('settingsAddAgent');
    if (add) add.onclick = () => { if (typeof openDiscoveryModal === 'function') { pushSettingsAgentsBack(); openDiscoveryModal(false); } else if (typeof startConnectionWizard === 'function') { pushSettingsAgentsBack(); startConnectionWizard('', 'ai'); } };
    body.querySelectorAll('[data-settings-agent]').forEach(btn => {
      btn.onclick = () => { if (typeof openAgentSettings === 'function') { pushSettingsAgentsBack(); openAgentSettings(btn.dataset.settingsAgent); } };
    });
    const workerDetails = document.getElementById('settingsWorkerDetails');
    if (workerDetails && typeof fetch === 'function') {
      let workersLoaded = false;
      workerDetails.addEventListener('toggle', async () => {
        if (!workerDetails.open || workersLoaded) return;
        workersLoaded = true;
        try {
          const r = await fetch('/api/devices', { cache: 'no-store' });
          const d = await r.json();
          if (!r.ok || !workerDetails.isConnected) return;
          const hostEl = document.getElementById('connHostIdentity');
          if (hostEl && d.host?.device_id) hostEl.textContent = d.host.device_id;
          if (typeof renderWorkerDevices === 'function') renderWorkerDevices({ seq: 0 }, d.workers || []);
        } catch (e) {}
      });
    }
  } else if (tab === 'extensions') {
    const loadAndPaint = async (refresh) => {
      body.innerHTML = '<p class="hint">正在扫描扩展…</p>';
      try {
        extensionsCache = await fetchExtensions(refresh);
        body.innerHTML = renderExtensionsContent(extensionsCache, '');
      } catch (err) {
        body.innerHTML = renderExtensionsContent(extensionsCache, err.message);
      }
      wireExtHandlers();
    };
    const wireExtHandlers = () => {
      body.querySelectorAll('[data-ext-subtab]').forEach(btn => {
        btn.onclick = () => { extSubTab = btn.dataset.extSubtab; extImportOpen = false; body.innerHTML = renderExtensionsContent(extensionsCache, ''); wireExtHandlers(); };
      });
      const refBtn = document.getElementById('extRefreshBtn');
      if (refBtn) refBtn.onclick = () => loadAndPaint(true);
      const impBtn = document.getElementById('extImportToggle');
      if (impBtn) impBtn.onclick = () => { extImportOpen = !extImportOpen; body.innerHTML = renderExtensionsContent(extensionsCache, ''); wireExtHandlers(); };
      body.querySelectorAll('[data-open-root]').forEach(btn => {
        btn.onclick = async () => {
          btn.disabled = true;
          const [ok, j] = await post('/api/extensions/open-folder', { root_id: btn.dataset.openRoot });
          btn.disabled = false;
          if (!ok) await notifyAlert((j && j.error) || '打开目录失败', { title: '打开目录失败' });
        };
      });
      const cancelBtn = document.getElementById('extImpCancel');
      if (cancelBtn) cancelBtn.onclick = () => { extImportOpen = false; body.innerHTML = renderExtensionsContent(extensionsCache, ''); wireExtHandlers(); };
      const pickBtn = document.getElementById('extImpPick');
      const desktopBridge = window.anyDesktop || window.cojamDesktop;
      if (pickBtn && desktopBridge) {
        pickBtn.onclick = async () => {
          try {
            const p = await desktopBridge.chooseWorkdir();
            const inp = document.getElementById('extImpPath');
            if (p && inp) inp.value = p;
          } catch (e) {}
        };
      }
      const subBtn = document.getElementById('extImpSubmit');
      if (subBtn) {
        subBtn.onclick = async () => {
          const errEl = document.getElementById('extImpErr');
          const agent_id = (document.getElementById('extImpAgent') || {}).value;
          const scope = (document.getElementById('extImpScope') || {}).value;
          const source_path = (document.getElementById('extImpPath') || {}).value;
          const check = validateImportPayload({ agent_id, scope, project_id: activeProjectId(), source_path });
          if (!check.ok) { if (errEl) errEl.textContent = check.error; return; }
          subBtn.disabled = true;
          if (errEl) errEl.textContent = '';
          try {
            const r = await fetch('/api/extensions/import-skill', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(check.payload),
            });
            const j = await r.json().catch(() => ({}));
            if (r.status === 409) {
              const cname = j.conflict_name ? '「' + j.conflict_name + '」' : '';
              if (errEl) errEl.textContent = j.error || ('已存在同名技能' + cname + '，已保留原技能。');
              subBtn.disabled = false;
              return;
            }
            if (!r.ok) {
              if (errEl) errEl.textContent = j.error || ('导入失败（HTTP ' + r.status + '）');
              subBtn.disabled = false;
              return;
            }
            extImportOpen = false;
            await loadAndPaint(true);
          } catch (e) {
            if (errEl) errEl.textContent = '导入请求失败，请检查后台连接。';
            subBtn.disabled = false;
          }
        };
      }
    };
    if (extensionsCache) {
      body.innerHTML = renderExtensionsContent(extensionsCache, '');
      wireExtHandlers();
    } else {
      await loadAndPaint(false);
    }
  } else if (tab === 'tutorial') {
    const mount = document.getElementById('guideCenterMount');
    if (mount) {
      cleanupGuideInstance();
      if (typeof setModalBeforeClose === 'function') {
        setModalBeforeClose(() => { cleanupGuideInstance(); return true; });
      }
      if (root.anyGuideCenter && typeof root.anyGuideCenter.renderInSettings === 'function') {
        activeGuideInstance = root.anyGuideCenter.renderInSettings(mount, {
          lang: resolveLang(getLangPref()),
          renderLiveOnboarding: renderOnboarding,
          openTab: openAppSettings,
          onCloseModal: () => {
            cleanupGuideInstance();
            if (typeof hideModal === 'function') hideModal();
          },
        });
      } else {
        renderOnboarding(mount);
      }
    }
  } else if (tab === 'about') {
    const verEl = document.getElementById('aboutVersionText');
    const statusEl = document.getElementById('aboutUpdateStatus');
    const checkBtn = document.getElementById('aboutCheckUpdate');
    const loadStatus = async (url) => {
      try {
        const r = await fetch(url, { cache: 'no-store' });
        const d = await r.json();
        if (verEl) verEl.textContent = '当前版本：' + (d.current || '未知');
        if (statusEl) {
          if (d.state === 'available') statusEl.textContent = '发现新版本：' + d.latest + '（可点击左下角「更新」安装）';
          else if (d.state === 'current') statusEl.textContent = '当前已是最新版本（' + (d.latest || d.current || '') + '）。';
          else if (d.error) statusEl.textContent = d.error;
          else statusEl.textContent = '';
        }
      } catch (e) {
        if (verEl) verEl.textContent = '无法读取版本状态。';
      }
    };
    loadStatus('/api/update/status');
    if (checkBtn) checkBtn.onclick = () => {
      // The update modal owns the whole flow and keeps the sidebar entry in sync.
      if (window.anyUpdate && typeof window.anyUpdate.open === 'function') window.anyUpdate.open();
      else loadStatus('/api/update/check');
    };
  }
}

const hostHistoryKey = 'any.recent.hosts.v1';
function workspaceTarget(value) {
  try {
    const link = new URL(value);
    if (!['http:', 'https:'].includes(link.protocol) || link.username || link.password || link.search) return null;
    if (link.pathname === '/' && !link.hash) return link;
    if (link.pathname === '/enroll' && /^#(?:device=[\w.-]+|code=[\w.-]+(?:&quick=1)?)$/.test(link.hash)) return link;
    if (link.pathname === '/join' && /^#(?:invite|key)=[\w.-]+$/.test(link.hash)) return link;
  } catch (_) { /* Show validation at the input. */ }
  return null;
}

function recentHosts() {
  try {
    const rows = JSON.parse(safeStorageGet(hostHistoryKey, '[]'));
    return rows.filter(row => row && typeof row.name === 'string' &&
      typeof row.origin === 'string' && workspaceTarget(row.origin)?.origin === row.origin).slice(0, 16);
  } catch (_) { return []; }
}

function hostCenterHtml() {
  return '<section class="settings-group host-summary"><h4 id="hostIdentity">当前主机</h4>'
    + '<p id="hostFacts" class="hint" role="status">正在读取授权和网络状态…</p>'
    + '<div class="host-actions"><button data-host-tab="personal" id="hostDevices">我的设备</button>'
    + '<button data-host-tab="network">网络与访问</button><button data-host-tab="cloud">账号与同步</button></div></section>'
    + '<section class="settings-group" id="workspaceSharingCard"><h4>同账号跨设备会话共享</h4>'
    + '<p class="hint">决定同账号的其他电脑、终端和手机是否能直接查看或回复本机会话。默认「仅本机」，不会自动暴露本机项目或私人会话。</p>'
    + '<div class="field-row"><label for="wsPolicyMode">共享范围</label>'
    + '<select id="wsPolicyMode"><option value="local_only">仅本机（不共享）</option><option value="view_only">仅查看历史（只读）</option><option value="view_post">查看并发言（默认不自动唤起 AI）</option></select></div>'
    + '<label class="agent-check"><input type="checkbox" id="wsPolicyAllowAi"> 允许跨设备发言唤起 AI（需单独开启）</label>'
    + '<label class="agent-check"><input type="checkbox" id="wsPolicyAllowCreate"> 允许跨设备在已有项目下新建会话</label>'
    + '<p class="hint" id="wsPolicyActiveInfo">正在读取当前共享策略…</p>'
    + '<div class="host-actions"><button type="button" class="pri" id="wsPolicySave">保存共享策略</button>'
    + '<button type="button" class="danger" id="wsPolicyRevokeAll">立即断开所有跨设备访问</button></div>'
    + '<p class="hint" id="wsPolicyStatus" role="status"></p></section>'
    + '<section class="settings-group"><h4>连接其他主机</h4>'
    + '<p class="hint">登录云账号后仍需主机授权。仅打开你信任的地址。切换时原工作区会保留。</p>'
    + '<form id="hostConnect"><label>主机地址、配对链接或会议邀请<input type="url" required id="hostAddress" autocomplete="off" spellcheck="false" placeholder="https://…"></label>'
    + '<label>主机备注（可选）<input id="hostNickname" maxlength="40" autocomplete="off" placeholder="例如 工作电脑"></label>'
    + '<div class="host-actions"><button type="submit" class="pri">打开主机</button><button type="button" id="hostJoin">加入会议室</button></div>'
    + '<p id="hostError" role="alert"></p></form></section>'
    + '<section class="settings-group" id="accountHosts" hidden><div class="ext-toolbar"><h4>账号下的其他主机</h4>'
    + '<button type="button" id="findHosts">刷新</button></div><div id="foundHosts" aria-live="polite"></div></section>'
    + '<section class="settings-group"><h4>最近使用的主机</h4><div id="hostHistory"></div>'
    + '<p class="hint">仅在当前工作台记住地址和备注。移除记录不会撤销授权，也不会退出云账号。</p></section>';
}

function bindHostCenter(body) {
  const get = id => body.querySelector('#' + id);
  const error = get('hostError');
  const history = get('hostHistory');
  const address = get('hostAddress');
  const nickname = get('hostNickname');
  const launch = async (link, name) => {
    error.textContent = '';
    if (!link) {
      error.textContent = '请使用 http:// 或 https:// 主机根地址、完整配对链接或会议邀请。';
      address.focus();
      return;
    }
    try {
      if (root.anyDesktop?.openHost) await root.anyDesktop.openHost(link.href);
      else root.open(link.href, '_blank', 'noopener,noreferrer');
    } catch (_) {
      error.textContent = '打开失败，请检查主机地址、网络和远程访问设置。';
      return;
    }
    if (link.pathname !== '/join') {
      const others = recentHosts().filter(row => row.origin !== link.origin);
      const saved = [{ origin: link.origin, name: name || link.host }, ...others].slice(0, 16);
      safeStorageSet(hostHistoryKey, JSON.stringify(saved));
      draw();
    }
    address.value = nickname.value = '';
  };
  function draw() {
    const rows = recentHosts();
    history.innerHTML = rows.map((row, i) => '<div class="host-row"><button type="button" data-connect="' + i + '"><strong>'
      + esc(row.name) + '</strong><small>' + esc(row.origin) + '</small></button>'
      + '<button type="button" data-remove="' + i + '">移除</button></div>').join('')
      || '<p class="hint">暂无记录。连接后可从这里返回。</p>';
    history.querySelectorAll('[data-connect]').forEach(btn => btn.onclick = () => {
      const row = rows[Number(btn.dataset.connect)];
      launch(workspaceTarget(row.origin), row.name);
    });
    history.querySelectorAll('[data-remove]').forEach(btn => btn.onclick = () => {
      const selected = rows[Number(btn.dataset.remove)];
      safeStorageSet(hostHistoryKey, JSON.stringify(recentHosts().filter(row => row.origin !== selected.origin)));
      draw();
    });
  }
  draw();
  const findHosts = async () => {
    const rows = get('foundHosts');
    const refresh = get('findHosts');
    refresh.disabled = true;
    rows.textContent = '正在查找主机…';
    const result = await root.anyCloudAccount.listHosts();
    if (!rows.isConnected) return;
    refresh.disabled = false;
    rows.replaceChildren();
    if (result.error) {
      rows.textContent = result.error === 'signed_out' ? '请先登录 AnY 账号。' : '查找失败，请刷新重试。';
      return;
    }
    for (const host of result.hosts || []) {
      const link = workspaceTarget(host.public_url);
      if (host.current || !link || link.protocol !== 'https:' || link.href !== link.origin + '/') continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = !host.online;
      button.textContent = host.label + ' · ' + link.host + (host.online ? ' · 连接' : ' · 离线');
      button.onclick = () => launch(link, host.label);
      rows.append(button);
    }
    if (!rows.children.length) rows.textContent = '没有发现其他主机。可在另一台电脑的「网络与访问」开启云中继，或直接粘贴连接链接。';
  };
  get('findHosts').onclick = findHosts;
  get('hostConnect').onsubmit = event => {
    event.preventDefault();
    launch(workspaceTarget(address.value.trim()), nickname.value.trim());
  };
  get('hostJoin').onclick = () => {
    const link = workspaceTarget(address.value.trim());
    if (!link || link.pathname === '/enroll') {
      error.textContent = '请在上方粘贴会议邀请或主机根地址，再点加入会议室。';
      address.focus();
      return;
    }
    link.pathname = '/join';
    launch(link, '');
  };
  body.querySelectorAll('[data-host-tab]').forEach(btn => btn.onclick = () => {
    pushModalBack(() => openAppSettings('hosts'));
    openAppSettings(btn.dataset.hostTab);
  });
  const identity = get('hostIdentity'), facts = get('hostFacts'), devices = get('hostDevices');
  identity.textContent = '当前主机 · ' + (root.anyDesktop?.kind === 'electron' ? '本机' : location.host);
  connectionGet('/api/devices').then(([ok, data]) => {
    if (!facts.isConnected) return;
    if (!ok) throw Error();
    if (data.local_workspace && data.cloud_signed_in && root.anyCloudAccount?.listHosts) {
      get('accountHosts').hidden = false;
      void findHosts();
    }
    const net = data.network || {};
    const count = (data.pending_requests || []).length;
    const current = (data.devices || []).find(row => row.current);
    const role = data.local_workspace ? '本机' : '远程 · ' + location.host;
    const mode = net.mode === 'local_only' ? '仅本机' : net.preferred_public_base || '暂无可用远程入口';
    const id = data.host?.device_id;
    identity.textContent = role + (id ? ' · ' + id.slice(-8) : '');
    const scope = data.local_workspace ? '主机所有者' : data.can_manage ? '可管理协作' : current?.read_only ? '只读' : '受限设备';
    const until = current ? (current.expires_at ? ' · 授权至 ' + new Date(current.expires_at * 1000).toLocaleString() : ' · 永久授权') : '';
    facts.textContent = (data.cloud_signed_in ? '主机云账号已登录' : '主机云账号未登录')
      + ' · ' + scope + until + '\n网络入口 · ' + mode + '\n'
      + (data.devices || []).filter(row => !row.expired).length + ' 台已授权 · ' + count + ' 项待审批';
    devices.textContent = count && data.can_manage ? '处理审批（' + count + '）' : data.local_workspace ? '添加设备' : '我的设备';
  }).catch(() => { facts.textContent = '暂时无法读取主机状态，请检查连接后重新打开。'; });

  // Bind workspace cross-device sharing policy panel
  const wsCard = get('workspaceSharingCard');
  if (wsCard && isLocalWorkspace()) {
    const modeSel = get('wsPolicyMode');
    const aiChk = get('wsPolicyAllowAi');
    const createChk = get('wsPolicyAllowCreate');
    const activeInfo = get('wsPolicyActiveInfo');
    const saveBtn = get('wsPolicySave');
    const revokeBtn = get('wsPolicyRevokeAll');
    const stEl = get('wsPolicyStatus');
    const paintPolicy = pol => {
      if (!pol || !modeSel?.isConnected) return;
      modeSel.value = pol.sharing_mode || 'local_only';
      if (aiChk) aiChk.checked = Boolean(pol.allow_ai);
      if (createChk) createChk.checked = Boolean(pol.allow_create);
      if (activeInfo) {
        const activeCount = Array.isArray(pol.active_sessions)
          ? pol.active_sessions.length
          : (Number(pol.active_sessions) || 0);
        activeInfo.textContent = '当前活跃跨设备会话：' + activeCount
          + ' 个 · 已隐藏私人会话：' + ((pol.private_rooms || []).length) + ' 个';
      }
    };
    fetch('/api/workspace/policy', { cache: 'no-store' })
      .then(r => r.json().then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        if (ok) paintPolicy(d);
        else if (activeInfo) activeInfo.textContent = d?.error || '无法读取共享策略。';
      })
      .catch(() => { if (activeInfo) activeInfo.textContent = '无法读取共享策略。'; });
    if (saveBtn) saveBtn.onclick = async () => {
      saveBtn.disabled = true;
      if (stEl) stEl.textContent = '正在保存…';
      const [ok, res] = await post('/api/workspace/policy', {
        sharing_mode: modeSel?.value || 'local_only',
        allow_ai: Boolean(aiChk?.checked),
        allow_create: Boolean(createChk?.checked),
      });
      saveBtn.disabled = false;
      if (!ok) {
        if (stEl) stEl.textContent = res?.error || '保存失败';
        return;
      }
      paintPolicy(res.policy || res);
      if (stEl) stEl.textContent = '共享策略已更新并立即生效。';
      root.anyWorkspaceDir?.refresh?.(true);
    };
    if (revokeBtn) revokeBtn.onclick = async () => {
      revokeBtn.disabled = true;
      const [ok, res] = await post('/api/workspace/sessions/revoke', {});
      revokeBtn.disabled = false;
      if (stEl) stEl.textContent = ok ? ('已断开 ' + (res?.revoked || 0) + ' 个活跃跨设备访问会话。') : (res?.error || '操作失败');
      fetch('/api/workspace/policy', { cache: 'no-store' }).then(r => r.json()).then(paintPolicy).catch(() => {});
    };
  } else if (wsCard) {
    wsCard.hidden = true;
  }
}

function mobileActivity() {
  const rooms = ROOMS.filter(room => !room.archived);
  const alerts = rooms.map(room => {
    const badge = roomBadge(room);
    const approval = room.id === RID && Object.values(S?.ais || {}).some(ai => ai?.approval);
    const label = approval ? '待确认操作' : badge?.[1] || (room.queued ? '排队中' : '');
    return label ? {room, label, approval} : null;
  }).filter(Boolean);
  const waiting = document.getElementById('devicePendingBanner');
  showModal('<h3>通知与任务</h3><div class="host-inbox">'
    + (waiting && !waiting.hidden ? '<button id="mobilePending">有新设备申请 · 查看审批</button>' : '')
    + alerts.map(({room, label}, i) => '<button data-activity="' + i + '"><strong>' + esc(room.title || room.id)
      + '</strong><small>' + esc(label) + '</small></button>').join('')
    + (!alerts.length ? '<p class="hint">暂无新消息或运行中的任务。</p>' : '')
    + '</div><div class="btns"><button id="mobileReminder">通知设置</button><button id="mobileDone">返回会话</button></div>');
  const pending = document.getElementById('mobilePending');
  if (pending) pending.onclick = () => openAppSettings('personal');
  document.getElementById('mobileReminder').onclick = () => openAppSettings('notifications');
  document.getElementById('mobileDone').onclick = hideModal;
  document.querySelectorAll('[data-activity]').forEach(btn => btn.onclick = () => {
    const {room, approval} = alerts[Number(btn.dataset.activity)];
    hideModal();
    if (room.id !== RID) switchRoom(room.id);
    else if (approval) feed.querySelector('.awaiting-confirmation')?.scrollIntoView({block:'center'});
    else setMeetingSide(true);
  });
}

function mountHostNavigation() {
  const button = document.getElementById('hostSwitcher');
  const nav = document.getElementById('mobileWorkbench');
  if (!button || !nav || typeof location === 'undefined') return;
  const label = root.anyDesktop?.kind === 'electron' || ['localhost','127.0.0.1','[::1]'].includes(location.hostname) ? '本机' : location.host;
  button.textContent = label + ' ▾';
  button.title = '主机与连接 · ' + label;
  button.onclick = () => openAppSettings('hosts');
  document.getElementById('mobileNew').onclick = () => openNew(false);
  document.getElementById('mobileConnect').onclick = button.onclick;
  const icons = {rooms: 'message', hosts: 'device', profile: 'user'};
  nav.querySelectorAll('button').forEach(btn => {
    const key = btn.dataset.panel;
    const bell = '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.7"><path d="M4 17h16l-2-3V9a6 6 0 0 0-12 0v5l-2 3M10 20a2.5 2.5 0 0 0 4 0"/></svg>';
    btn.insertAdjacentHTML('afterbegin', key === 'inbox' ? bell : uiIcon(icons[key]));
    btn.onclick = () => {
      if (key === 'rooms') {
        showContactsNav(false);
        document.body.classList.add('nav-open');
      } else if (key === 'inbox') mobileActivity();
      else openAppSettings(key === 'hosts' ? 'hosts' : 'cloud');
    };
  });
}

function openAppSettings(tab, deviceView) {
  cleanupGuideInstance();
  settingsTab = tab || settingsTab || 'general';
  const headings = {
    general: '外观',
    behavior: '协作约定',
    notifications: '通知',
    privacy: '本地数据与隐私',
    execution: '执行与安全',
    hosts: '主机与连接',
    personal: t('settings.personal'),
    network: t('settings.network'),
    cloud: t('settings.cloud'),
    agents: t('settings.agents'),
    extensions: t('settings.extensions'),
    desktop: '桌面应用',
    tutorial: t('settings.tutorial'),
    about: t('settings.about'),
  };
  const bodyHtml = settingsTab === 'general' ? renderGeneralTab()
    : settingsTab === 'behavior' ? renderAppSettingsTab('behavior')
    : settingsTab === 'notifications' ? renderNotificationsTab()
    : settingsTab === 'privacy' ? renderPrivacyTab()
    : settingsTab === 'execution' ? renderAppSettingsTab('execution')
    : settingsTab === 'desktop' ? renderDesktopTab()
    : settingsTab === 'hosts' ? hostCenterHtml()
    : settingsTab === 'personal' ? (isLocalWorkspace()
      ? '<div class="settings-segmented" id="deviceViews"><button type="button" data-view="access" aria-pressed="true">本机访问</button>'
        + '<button type="button" data-view="logins" aria-pressed="false">账号登录设备</button></div>' : '')
      + '<div id="settingsLoginDevices" hidden></div><div id="settingsAccessDevices">' + '<div id="personalQuickQrMount" class="settings-group"></div><div id="personalPendingRequests" hidden></div><div class="settings-group"><div class="ext-toolbar"><div><h4>获准访问本机的设备</h4><p class="hint" style="margin:0">撤销后该设备将无法访问本机。账号登录状态单独管理。</p></div><div class="ext-actions"><button type="button" id="settingsPersonalDevices">高级配对 / 审批</button></div></div><div id="personalDeviceList"><p class="hint">正在读取已连接设备…</p></div></div>' + '</div>'
    : settingsTab === 'network' ? '<div id="settingsNetworkMount"><p class="hint">正在读取网络与访问配置…</p></div>'
    : settingsTab === 'cloud' ? '<div id="settingsCloudMount"><p class="hint">正在加载云账号…</p></div><div id="settingsRecoveryMount" class="settings-group"></div>'
    : settingsTab === 'agents' ? renderAgentsTab()
    : settingsTab === 'tutorial' ? '<div id="guideCenterMount" class="guide-center-mount"></div>'
    : settingsTab === 'about' ? renderAboutTab()
    : '<p class="hint">正在加载…</p>';
  showModal(renderSettingsShell(settingsTab, bodyHtml, headings[settingsTab] || t('settings.title')));
  document.body.classList.remove('nav-open');
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  const backBtn = canBack && document.getElementById('settingsBackBtn');
  if (backBtn && typeof popModalBack === 'function') backBtn.onclick = () => { cleanupGuideInstance(); popModalBack(); };
  const closeBtn = document.getElementById('settingsCloseBtn');
  if (closeBtn) closeBtn.onclick = () => { cleanupGuideInstance(); hideModal(); };
  const section = document.getElementById('settingsSection');
  if (section) section.onchange = () => openAppSettings(section.value);
  const search = document.getElementById('settingsSearch');
  if (search) search.oninput = () => {
    const keywords = {hosts:'电脑 远程 主机 切换 加入 邀请 连接', personal:'账号 登录 下线 本机 访问 手机 扫码 二维码 配对 审批 授权', network:'远程 地址 局域网 域名', cloud:'登录 同步 恢复',
      execution:'默认目录 工作目录 审批 文件保护 确认', behavior:'邀请 语言', general:'语言 主题', desktop:'托盘 启动',
      agents:'成员 模型 心跳', extensions:'技能 插件 mcp', about:'版本 更新', privacy:'回收站 导出'};
    const term = search.value.trim().toLowerCase();
    let found = false;
    mbox.querySelectorAll('.settings-nav-group').forEach(group => {
      let matches = false;
      group.querySelectorAll('[data-settings-tab]').forEach(btn => {
        const content = [group.firstElementChild.textContent, btn.textContent, keywords[btn.dataset.settingsTab]].join(' ');
        btn.hidden = !content.toLowerCase().includes(term);
        if (!btn.hidden) matches = found = true;
      });
      group.hidden = !matches;
    });
    document.getElementById('settingsNoMatch').hidden = found;
  };
  mbox.querySelectorAll('[data-settings-tab]').forEach(btn => {
    btn.onclick = () => openAppSettings(btn.dataset.settingsTab);
  });
  const current = mbox.querySelector?.('[data-settings-tab][aria-selected="true"]');
  current?.scrollIntoView?.({block:'nearest'});
  bindSettingsTab(settingsTab);
  if (settingsTab === 'personal' && deviceView === 'logins') {
    document.querySelector('#deviceViews [data-view="logins"]')?.click();
  }
}


export { applyInterfacePrefs, mountHostNavigation, openAppSettings };
