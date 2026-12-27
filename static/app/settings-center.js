import { applyLang, applyTheme, getLangPref, getThemePref, isEn, notifyAlert, notifyConfirm, resolveLang, root, safeStorageGet, safeStorageSet, t, tr } from './theme-i18n.js';
import { classifyExtensionBadges, validateImportPayload } from './harness-models.js';
import { activeProjectId, isLocalWorkspace, renderOnboarding } from './inspector-tabs.js';

let extensionsCache = null;
let personalDevicesCache = null;
let personalDevicesCacheAt = 0;
let settingsTab = 'general';
let extSubTab = 'skill';
let extImportOpen = false;
let langChangedHandled = false;
// ---- Global Settings Modal (General / Agents / Extensions / About) ----
async function fetchExtensions(refresh) {
  const pid = activeProjectId();
  const params = new URLSearchParams();
  if (pid) params.set('project_id', pid);
  if (refresh) params.set('refresh', '1');
  const url = '/api/extensions' + (params.toString() ? '?' + params.toString() : '');
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) {
    let msg = r.status === 404
      ? tr('后端扩展接口尚未就绪（待 M1 后端启用后自动加载）。', 'Backend extensions API is not ready yet.')
      : tr('读取扩展失败（HTTP ' + r.status + '）', 'Failed to load extensions (HTTP ' + r.status + ')');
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
  const groupEn = {
    '账号与设备': 'Account & Devices',
    '工作台': 'Workbench',
    '协作与执行': 'Collaboration & Execution',
    'AI 与扩展': 'AI & Extensions',
    '支持与更新': 'Support & Updates',
  };
  const tabEn = {
    hosts: 'Hosts & Connections',
    general: 'Appearance',
    notifications: 'Notifications',
    desktop: 'Desktop App',
    behavior: 'Collaboration Rules',
    execution: 'Execution & Safety',
    privacy: 'Local Data & Privacy',
  };
  const groupLabel = name => tr(name, groupEn[name] || name);
  const tabLabel = (id, label) => (tabEn[id] ? tr(label, tabEn[id]) : label);
  return '<div id="appSettingsModal" data-active-tab="' + esc(activeTab) + '">'
    + '<nav class="settings-nav" aria-label="' + esc(t('settings.title')) + '">'
    + '<div class="settings-nav-title">' + esc(t('settings.title')) + '</div>'
    + '<input type="search" id="settingsSearch" placeholder="' + esc(tr('搜索设置', 'Search settings')) + '" aria-label="' + esc(tr('搜索设置', 'Search settings')) + '">'
    + '<p class="hint" id="settingsNoMatch" hidden>' + esc(tr('未找到匹配的设置', 'No matching settings')) + '</p>'
    + groups.map(([group, tabs]) => '<div class="settings-nav-group"><div class="settings-nav-caption">' + esc(groupLabel(group)) + '</div>'
      + tabs.map(([id, label]) => '<button type="button" data-settings-tab="' + id + '" aria-selected="' + String(id === activeTab) + '">' + esc(tabLabel(id, label)) + '</button>').join('')
      + '</div>').join('')
    + '</nav>'
    + '<div class="settings-main"><div class="settings-head">'
    + (canBack ? '<button type="button" class="modal-back" id="settingsBackBtn">' + esc(tr('← 返回', '← Back')) + '</button>' : '')
    + '<select id="settingsSection" aria-label="' + esc(tr('设置分类', 'Settings section')) + '">' + groups.map(([group, tabs]) =>
      '<optgroup label="' + esc(groupLabel(group)) + '">' + tabs.map(([id, label]) => '<option value="' + id + '"' +
        (id === activeTab ? ' selected' : '') + '>' + esc(tabLabel(id, label)) + '</option>').join('') + '</optgroup>').join('') + '</select>'
    + '<h3>' + esc(heading) + '</h3>'
    + '<button type="button" class="settings-close" id="settingsCloseBtn" aria-label="' + esc(tr('关闭', 'Close')) + '">&times;</button></div>'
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
  return '<div class="settings-group"><h4>'+esc(tr('长任务与协作提醒','Long-Running Tasks & Collaboration Alerts'))+'</h4><p class="hint">'+esc(tr('AnY 面向长时间执行和多端协同；这些开关只影响当前设备，关闭后事件仍会完整留在会话记录里。','AnY is built for long-running tasks and multi-device collaboration. These toggles only apply to this device; all events remain recorded in your session history.'))+'</p>'
    +uiCheck('notifyApprovals',p.notifyApprovals,tr('需要确认工具操作时提醒','Notify when tool approval is required'),tr('Agent 请求高风险文件或命令操作时弹出，避免无人值守时错过安全确认。','Alerts you when an agent requests a high-risk file or command action so you never miss a safety prompt.'))
    +uiCheck('notifyCompleted',p.notifyCompleted,tr('后台任务完成时提醒','Notify when background tasks complete'))
    +uiCheck('notifyFailures',p.notifyFailures,tr('任务失败时提醒','Notify when a task fails'),tr('失败提醒建议保持开启，远程或后台执行时尤其需要及时发现。','Recommended to stay on, especially when running tasks remotely or in the background.'))
    +'</div>';
}

function renderPrivacyTab(){
  return '<div class="settings-group"><h4>'+esc(tr('本地优先的数据','Local-First Data'))+'</h4><p class="hint">'+esc(tr('会议记录、成员连接信息、附件与本机设置默认保存在这台电脑；只有你明确邀请设备或成员后，相关内容才会按对应权限共享。','Session transcripts, member connections, attachments, and local settings stay on this computer by default. Nothing is shared unless you explicitly authorize a device or invite someone.'))+'</p>'
    +'<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" id="privacyOpenDataDir">'+esc(tr('打开数据目录','Open Data Folder'))+'</button><button type="button" id="privacyOpenSessions">'+esc(tr('管理会话与回收站','Manage Sessions & Trash'))+'</button></div>'
    +'<p class="hint" id="privacyDataHint">'+esc(tr('浏览器或受邀远程端不能直接打开主机目录；请回到运行 AnY 的电脑操作。','Browsers and remote clients cannot open host folders directly. Perform this action on the computer running AnY.'))+'</p></div>'
    +'<div class="settings-group"><h4>'+esc(tr('导出与迁移','Export & Migration'))+'</h4><p class="hint">'+esc(tr('导出会议、回收站和协作/执行配置。为保护访问安全，设备密钥、邀请票、云账号凭据和联系人访问密钥不会包含在导出包里。','Export sessions, trash, and collaboration/execution settings. For security, device keys, invite tickets, cloud credentials, and contact access keys are excluded.'))+'</p>'
    +'<button type="button" class="pri" id="privacyExportData">'+esc(tr('导出本地数据（不含密钥）','Export Local Data (No Secrets)'))+'</button><div class="hint" id="privacyExportState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>'+esc(tr('回收站保留','Trash Retention'))+'</h4><p class="hint">'+esc(tr('删除的会议默认一直保留；设置天数后，超过期限的回收站内容会被彻底删除。已存在的旧条目从首次启用策略时重新计算宽限期。','Deleted sessions are kept indefinitely by default. Set a retention period to permanently purge older trash items. Existing items start their grace period when the policy is first enabled.'))+'</p>'
    +'<div class="field-row"><label for="privacyTrashDays">'+esc(tr('保留天数（0 = 不自动清理）','Retention days (0 = keep forever)'))+'</label><input id="privacyTrashDays" type="number" min="0" max="90" step="1"></div>'
    +'<div class="btns" style="justify-content:flex-start"><button type="button" id="privacyTrashSave">'+esc(tr('保存保留策略','Save Policy'))+'</button></div><div class="hint" id="privacyTrashState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>'+esc(tr('主机协作与执行设置','Host Collaboration & Execution Settings'))+'</h4><p class="hint">'+esc(tr('恢复全局协作约定、执行安全、邀请默认值和回收站策略为出厂默认；不会删除会议、联系人或邀请。','Restore global collaboration rules, execution safety, invite defaults, and trash retention to factory defaults. Sessions, contacts, and invites are kept.'))+'</p>'
    +'<button type="button" class="danger" id="privacyResetHostSettings">'+esc(tr('重置主机协作与执行设置','Reset Host Settings'))+'</button><div class="hint" id="privacyHostResetState" aria-live="polite" style="margin-top:8px"></div></div>'
    +'<div class="settings-group"><h4>'+esc(tr('当前客户端偏好','This Client\'s Preferences'))+'</h4><p class="hint">'+esc(tr('清除本机保存的主题、语言、通知和界面偏好，不影响会议数据、联系人或云端账号。','Clear theme, language, notification, and layout preferences stored in this client. Does not affect sessions, contacts, or your cloud account.'))+'</p>'
    +'<button type="button" class="danger" id="privacyResetLocalPrefs">'+esc(tr('清除当前客户端偏好','Clear Client Preferences'))+'</button><div class="hint" id="privacyResetState" aria-live="polite" style="margin-top:8px"></div></div>';
}

function renderDesktopTab(){
  const supported=Boolean(window.anyDesktop&&typeof window.anyDesktop.getPrefs==='function');
  return '<div class="settings-group"><h4>'+esc(tr('后台常驻与远程可达','Background Service & Remote Availability'))+'</h4>'
    +(supported?'<p class="hint">'+esc(tr('保持长任务、文件护栏和手机远程连接不中断；仅影响这台电脑上的 AnY 桌面应用。','Keep long-running tasks, file guards, and mobile remote access online. Applies only to the AnY desktop app on this computer.'))+'</p><label class="agent-check"><input type="checkbox" id="desktopLaunchAtLogin"> '+esc(tr('登录系统后自动启动 AnY','Launch AnY automatically at system login'))+'</label><label class="agent-check"><input type="checkbox" id="desktopMinimizeToTray"> '+esc(tr('关闭窗口时最小化到系统托盘','Minimize to system tray when closing the window'))+'</label><div class="hint" id="desktopPrefsHint" style="margin-top:8px"></div>':'<p class="hint">'+esc(tr('当前正在浏览器或远程端使用；安装 AnY 桌面应用后可配置开机启动与托盘常驻。','You are using a browser or remote client. Install the AnY desktop app to configure launch at login and system tray behavior.'))+'</p>')
    +'</div><div class="settings-group"><h4>'+esc(tr('维护','Maintenance'))+'</h4><p class="hint">'+esc(tr('排查连接、Harness 启动或执行问题时，可直接查看本机核心日志与数据目录。','Open local core logs and the data folder to troubleshoot connection, harness startup, or execution issues.'))+'</p>'
    +'<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" id="desktopOpenLogs"'+(supported?'':' disabled')+'>'+esc(tr('打开日志','Open Logs'))+'</button><button type="button" id="desktopOpenDataDir"'+(supported?'':' disabled')+'>'+esc(tr('打开数据目录','Open Data Folder'))+'</button><button type="button" id="desktopOpenAbout">'+esc(tr('检查更新','Check for Updates'))+'</button></div></div>';
}

function renderAppSettingsTab(kind){
  if(kind==='behavior'){
    return '<div class="settings-group"><h4>'+esc(tr('全局协作约定','Global Collaboration Rules'))+'</h4><p class="hint">'+esc(tr('写给所有 AI 成员的长期协作规则，会注入各类 Harness 的系统上下文；适合填写表达习惯、质量要求和通用安全边界。当前会议公告与单次消息里的明确要求优先。','Long-term guidelines injected into every AI member\'s system context across harnesses. Great for tone, quality standards, and general safety boundaries. Room goals and per-message instructions take precedence.'))+'</p>'
      +'<textarea id="appGlobalInstructions" rows="7" maxlength="4000" placeholder="'+esc(tr('例如：回复先给结论；修改代码后运行可用测试；涉及删除、覆盖或批量命令前先说明风险。','e.g. Lead with the conclusion; run available tests after code edits; explain risks before destructive or bulk commands.'))+'"></textarea><div class="hint" style="margin-top:6px"><span id="appInstructionsCount">0</span>/4000</div></div>'
      +'<div class="settings-group"><h4>'+esc(tr('回答语言','Response Language'))+'</h4><p class="hint">'+esc(tr('作为长期协作约定注入成员上下文；用户在某条消息里另行指定时，以该消息为准。','Injected into agent context as a default preference; explicit instructions in a message take precedence.'))+'</p><select id="appResponseLanguage"><option value="auto">'+esc(tr('跟随用户输入','Match user input'))+'</option><option value="zh-CN">'+esc(tr('优先简体中文','Prefer Simplified Chinese'))+'</option><option value="en">Prefer English</option></select></div>'
      +'<div class="settings-group"><h4>'+esc(tr('邀请默认值','Guest Invite Defaults'))+'</h4><p class="hint">'+esc(tr('控制游客邀请的初始有效期与会话权限；生成每张邀请时仍可按本次协作调整。','Default expiry and permissions for new guest invites. You can still customize each invite when creating it.'))+'</p>'
      +'<div class="field-row"><label for="appInviteExpiryDays">'+esc(tr('有效期（天）','Expiry (days)'))+'</label><input id="appInviteExpiryDays" type="number" min="1" max="30" step="1"></div>'
      +'<label class="agent-check"><input type="checkbox" id="appInviteDefaultPost"> '+esc(tr('默认允许游客发言','Allow guests to post by default'))+'</label>'
      +'<label class="agent-check"><input type="checkbox" id="appInviteDefaultTrigger"> '+esc(tr('默认允许游客调用开放的 Agent','Allow guests to trigger open agents by default'))+'</label>'
      +'<p class="hint">'+esc(tr('“读消息”始终开启；调用 Agent 仍受会话内成员权限与干活权限约束。','Reading messages is always enabled. Triggering agents remains subject to per-room member and Work mode permissions.'))+'</p></div>'
      +'<div class="settings-save-bar"><button type="button" class="pri" id="appSettingsSave" disabled>'+esc(tr('保存协作约定','Save Rules'))+'</button><button type="button" id="appSettingsDiscard" hidden>'+esc(tr('放弃修改','Discard'))+'</button><div class="hint" id="appSettingsState" aria-live="polite">'+esc(tr('主机设置 · 正在读取…','Host settings · Loading…'))+'</div></div>';
  }
  return '<div class="settings-group"><h4>'+esc(tr('新会话默认值','New Session Defaults'))+'</h4><p class="hint">'+esc(tr('只影响之后新建的会话；已有会话仍保留自己的模式与工作目录。','Applies to newly created sessions only. Existing sessions keep their own mode and working directory.'))+'</p>'
    +'<div class="field-row"><label for="appDefaultMode">'+esc(tr('默认模式','Default Mode'))+'</label><select id="appDefaultMode"><option value="discuss">'+esc(tr('讨论模式','Discuss Mode'))+'</option><option value="work">'+esc(tr('干活模式','Work Mode'))+'</option></select></div>'
    +'<div class="field-row"><label for="appDefaultWorkdir">'+esc(tr('默认工作目录','Default Working Directory'))+'</label><input id="appDefaultWorkdir" type="text" placeholder="'+esc(tr('留空使用 AnY 默认工作区','Leave blank for AnY default workspace'))+'"> <button type="button" id="appChooseWorkdir" hidden>'+esc(tr('选择…','Browse…'))+'</button></div><p class="hint" id="appDefaultWorkdirHint">'+esc(tr('后端会验证目录必须真实存在。','The backend verifies that the directory exists.'))+'</p></div>'
    +'<div class="settings-group"><h4>'+esc(tr('高风险操作确认','High-Risk Action Confirmation'))+'</h4><p class="hint">'+esc(tr('AnY 默认把高风险文件与命令操作留给用户确认；超时未处理时自动视为未批准并终止该次请求。','AnY asks for your confirmation before high-risk file or command actions. Timed-out requests are automatically denied.'))+'</p><div class="field-row"><label for="appApprovalTimeout">'+esc(tr('确认时限（秒）','Approval timeout (seconds)'))+'</label><input id="appApprovalTimeout" type="number" min="30" max="600" step="1"></div></div>'
    +'<div class="settings-group"><h4>'+esc(tr('文件护栏','File Guard'))+'</h4><p class="hint">'+esc(tr('同一个文件同一时间只允许一个协作成员修改，防止多 Agent 互相覆盖；这些值只影响之后的占用与续期。','Only one collaborator may modify a file at a time to prevent agents from overwriting each other. Applies to future locks and renewals.'))+'</p>'
    +'<div class="field-row"><label for="appGuardIdleMinutes">'+esc(tr('自动占用空闲释放（分钟）','Auto-lock idle release (minutes)'))+'</label><input id="appGuardIdleMinutes" type="number" min="5" max="240" step="1"></div>'
    +'<div class="field-row"><label for="appClaimDefaultMinutes">'+esc(tr('明着占用默认时长（分钟）','Manual lock default duration (minutes)'))+'</label><input id="appClaimDefaultMinutes" type="number" min="5" max="720" step="1"></div>'
    +'<div class="field-row"><label for="appClaimMaxMinutes">'+esc(tr('明着占用最长时长（分钟）','Manual lock max duration (minutes)'))+'</label><input id="appClaimMaxMinutes" type="number" min="30" max="720" step="1"></div></div>'
    +'<div class="settings-group"><h4>'+esc(tr('快照与撤回','Snapshots & Undo'))+'</h4><p class="hint">'+esc(tr('Git 工作目录可以拍摄执行前快照并按步撤回；非 Git 目录缺少这层保护。','Git directories support pre-execution snapshots and step-by-step undo. Non-Git directories lack this safeguard.'))+'</p>'
    +'<div class="field-row"><label for="appNonGitPolicy">'+esc(tr('非 Git 目录干活','Work mode in non-Git folders'))+'</label><select id="appNonGitPolicy"><option value="warn">'+esc(tr('提醒后允许执行','Warn and allow'))+'</option><option value="block">'+esc(tr('阻止执行','Block execution'))+'</option></select></div></div>'
    +'<div class="settings-save-bar"><button type="button" class="pri" id="appSettingsSave" disabled>'+esc(tr('保存执行设置','Save Settings'))+'</button><button type="button" id="appSettingsDiscard" hidden>'+esc(tr('放弃修改','Discard'))+'</button><div class="hint" id="appSettingsState" aria-live="polite">'+esc(tr('主机设置 · 正在读取…','Host settings · Loading…'))+'</div></div>';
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
    + seg('lang-choice', 'en', lang, t('settings.langEn'))
    + '</div></div>'
    + '<div class="settings-group"><h4>' + esc(tr('阅读密度与宽度', 'Reading Density & Width')) + '</h4><p class="hint">' + esc(tr('只影响当前客户端，立即生效。', 'Applies immediately to this client only.')) + '</p>'
    + '<div class="settings-field-label">' + esc(tr('文字大小', 'Text Size')) + '</div><div class="settings-segmented">'
    + uiChoice('textSize','small',prefs.textSize,tr('紧凑','Compact'))
    + uiChoice('textSize','standard',prefs.textSize,tr('标准','Standard'))
    + uiChoice('textSize','large',prefs.textSize,tr('较大','Large'))
    + '</div><div class="settings-field-label" style="margin-top:12px">' + esc(tr('会话内容宽度', 'Transcript Width')) + '</div><div class="settings-segmented">'
    + uiChoice('transcriptWidth','narrow',prefs.transcriptWidth,tr('专注','Focused'))
    + uiChoice('transcriptWidth','comfortable',prefs.transcriptWidth,tr('舒适','Comfortable'))
    + uiChoice('transcriptWidth','wide',prefs.transcriptWidth,tr('宽屏','Wide'))
    + '</div></div>'
    + '<div class="settings-group"><h4>' + esc(tr('辅助功能', 'Accessibility')) + '</h4>'
    + uiCheck('prefReduceMotion',prefs.reduceMotion,tr('减少界面动效','Reduce motion'))
    + uiCheck('prefHighContrast',prefs.highContrast,tr('增强界面边界对比','Increase border contrast'))
    + '</div>';
}

function renderAgentsTab() {
  const _tr = typeof tr === 'function' ? tr : (zh) => zh;
  const {active,presets} = groupAgentSettings(CONTACTS, agCat);
  const rows = agents => agents.map(a => {
    const status = typeof contactStatusLabel === 'function' ? contactStatusLabel(a) : '';
    const channel = typeof contactChannelLabel === 'function' ? contactChannelLabel(a) : (a.driver || '');
    return '<div class="ext-item"><div class="ext-item-top"><b>' + esc(a.label || a.id) + '</b>'
      + '<span class="ext-badge">@' + esc(a.id) + '</span>'
      + '<span class="ext-badge">' + esc(channel) + '</span>'
      + (status ? '<span class="ext-badge">' + esc(status) + '</span>' : '')
      + '<button type="button" style="margin-left:auto" data-settings-agent="' + esc(a.id) + '">' + esc(_tr('配置', 'Configure')) + '</button></div></div>';
  }).join('');
  return '<div class="ext-toolbar"><p class="hint" style="margin:0">' + esc(_tr('一键扫描并配置本机桌面端、CLI 端或自定义 Harness。', 'Scan and configure local desktop agents, CLI tools, or custom harnesses in one click.')) + '</p>'
    + '<div class="ext-actions"><button type="button" id="settingsOpenHeartbeat">' + esc(_tr('连接与心跳', 'Connections & Heartbeat')) + '</button><button type="button" class="pri" id="settingsAddAgent">' + esc(_tr('＋ 扫描与接入 Harness', '+ Scan & Connect Harness')) + '</button></div></div>'
    + '<div class="ext-list">' + (rows(active) || '<p class="hint">' + esc(_tr('尚未接入 Agent。', 'No agents connected yet.')) + '</p>') + '</div>'
    + (presets.length ? '<details class="connection-advanced"><summary>' + esc(_tr('其他预置 Agent（' + presets.length + '）', 'Other Preset Agents (' + presets.length + ')')) + '</summary><div class="ext-list">' + rows(presets) + '</div></details>' : '')
    + (typeof isLocalWorkspace === 'function' && isLocalWorkspace() ? '<details class="connection-advanced" id="settingsWorkerDetails"><summary>' + esc(_tr('执行设备（挂载远端 Agent）', 'Worker Devices (Remote Agents)')) + '</summary><p class="hint">' + esc(_tr('本机执行 ID：', 'Local Host ID: ')) + '<code id="connHostIdentity">' + esc(_tr('读取中…', 'Loading…')) + '</code></p><div id="connWorkerDevices"><p class="hint">' + esc(_tr('展开后加载执行设备…', 'Expand to load worker devices…')) + '</p></div></details>' : '');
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
      + '<label>' + esc(tr('目标 Agent', 'Target Agent')) + '<select id="extImpAgent">' + agents.map(a => '<option value="' + esc(a) + '">' + esc(a) + '</option>').join('') + '</select></label>'
      + '<label>' + esc(tr('导入范围', 'Scope')) + '<select id="extImpScope"><option value="user">' + esc(tr('个人（全局）', 'Personal (Global)')) + '</option>' + (pid ? '<option value="project">' + esc(tr('当前项目', 'Current Project')) + '</option>' : '') + '</select></label>'
      + '<label class="full">' + esc(tr('本地技能文件夹路径（含 SKILL.md）', 'Local Skill Folder Path (containing SKILL.md)')) + '<div class="ext-import-path-row"><input id="extImpPath" placeholder="' + esc(tr('例如：D:\\skills\\my-skill', 'e.g. /path/to/my-skill')) + '">'
      + (canPick ? '<button type="button" id="extImpPick">' + esc(tr('选择文件夹', 'Browse Folder')) + '</button>' : '') + '</div></label>'
      + '</div><p class="ext-error" id="extImpErr" role="alert"></p>'
      + '<div class="btns" style="margin-top:10px"><button type="button" id="extImpCancel">' + esc(tr('取消', 'Cancel')) + '</button><button type="button" class="pri" id="extImpSubmit">' + esc(tr('导入', 'Import')) + '</button></div></div>';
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
    html += '<p class="hint">' + esc(tr('当前分类下暂未发现扩展条目。', 'No extensions found in this category.')) + '</p>';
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
    [`${mod}+K`, tr('命令面板 / 搜索会话', 'Command palette / Search sessions')],
    [`${mod}+B`, tr('展开 / 收起左侧栏', 'Toggle left sidebar')],
    [`${mod}+\\`, tr('展开 / 收起右侧详情栏', 'Toggle session inspector')],
    [`${mod}+N`, tr('新建会话', 'New session')],
    [`${mod}+F`, tr('会话内全文搜索', 'Search within session')],
    [`${mod}+,`, tr('打开设置', 'Open Settings')],
    [`${mod}+ / - / 0`, tr('界面缩放与重置', 'Zoom in / out / reset')],
    ['Alt+↑ / ↓', tr('切换上一场 / 下一场会话', 'Previous / next session')],
  ];
  return '<div class="settings-group"><h4>AnY · Agents and You</h4>'
    + '<p class="hint" id="aboutVersionText">' + esc(tr('正在读取版本信息…', 'Checking version…')) + '</p>'
    + '<div class="btns" style="justify-content:flex-start;margin-top:12px">'
    + '<button type="button" class="pri" id="aboutCheckUpdate">' + esc(tr('检查更新', 'Check for Updates')) + '</button></div>'
    + '<div id="aboutUpdateStatus" class="hint" style="margin-top:10px" aria-live="polite"></div></div>'
    + '<div class="settings-group"><h4>' + esc(tr('快捷键一览', 'Keyboard Shortcuts')) + '</h4>'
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
    if(!r.ok)throw new Error(d.error||tr('读取失败','Failed to load'));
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
      if(hint)hint.textContent=tr('留空时使用：','When blank, uses: ')+(d.effective_default_workdir||tr('AnY 默认工作区','AnY default workspace'))+tr('；后端会验证目录真实存在。','. The backend verifies that the directory exists.');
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
      setState(dirty?tr('主机设置 · 未保存，切页保留草稿','Host settings · Unsaved (draft kept while switching tabs)'):tr('主机设置 · 保存后生效','Host settings · Takes effect after saving'));
    };
    body.addEventListener('input',track);
    body.addEventListener('change',track);
    discard.onclick=()=>{settingsDrafts.delete(kind);openAppSettings(kind)};
    track();
    if(save)save.onclick=async()=>{
      const payload=settingsDrafts.get(kind);
      if(!payload)return;
      save.disabled=true;setState(tr('正在保存…','Saving…'));
      const [ok,res]=await post('/api/settings/app',payload);
      if(!ok){save.disabled=false;setState(res?.error||tr('保存失败，草稿已保留','Save failed; draft preserved'));return}
      d.settings=res.settings||{...d.settings,...payload};
      if(settingsDrafts.get(kind)===payload)settingsDrafts.delete(kind);
      if(body.isConnected===false)return;
      track();
      if(!settingsDrafts.has(kind))setState(tr('已保存到当前主机','Saved to this host'));

    };
  }catch(e){setState(tr('无法读取主机应用设置：','Unable to load host settings: ')+(e.message||e))}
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
  if(hint&&canDesktop)hint.textContent=tr('数据目录包含会议与本地配置，请谨慎分享其中文件。','The data folder contains sessions and local settings. Share files inside with care.');
  const sessions=document.getElementById('privacyOpenSessions');
  if(sessions)sessions.onclick=()=>{hideModal();document.getElementById('bList')?.click()};

  const exportBtn=document.getElementById('privacyExportData'),exportState=document.getElementById('privacyExportState');
  if(exportBtn)exportBtn.onclick=async()=>{
    exportBtn.disabled=true;
    if(exportState)exportState.textContent=tr('正在整理会议与配置，大附件可能需要一些时间…','Packaging sessions and settings; large attachments may take a moment…');
    try{
      const response=await fetch('/api/data/export',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(!response.ok){
        let message=tr('导出失败','Export failed');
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
      if(exportState)exportState.textContent=tr('已开始下载，已排除后台任务文件。消息和附件可能含敏感信息，旧版导出包可能包含任务密钥，请勿公开分享。','Download started (background task files excluded). Messages and attachments may contain sensitive data — do not share publicly.');
    }catch(error){
      if(exportState)exportState.textContent=error.message||tr('导出失败','Export failed');
    }finally{exportBtn.disabled=false}
  };

  const trashDays=document.getElementById('privacyTrashDays'),trashSave=document.getElementById('privacyTrashSave'),trashState=document.getElementById('privacyTrashState');
  fetch('/api/settings/app',{cache:'no-store'}).then(r=>r.json().then(d=>({ok:r.ok,d}))).then(({ok,d})=>{
    if(!ok)throw Error((d&&d.error)||tr('无法读取主机设置','Unable to load host settings'));
    if(trashDays&&trashDays.isConnected)trashDays.value=(d.settings||{}).trash_retention_days??0;
  }).catch(error=>{if(trashState)trashState.textContent=error.message||tr('无法读取回收站策略','Unable to load trash retention policy')});
  if(trashSave)trashSave.onclick=async()=>{
    trashSave.disabled=true;
    if(trashState)trashState.textContent=tr('正在保存…','Saving…');
    const [ok,data]=await post('/api/settings/app',{trash_retention_days:Number(trashDays?.value||0)});
    trashSave.disabled=false;
    if(trashState)trashState.textContent=ok?tr('已保存。超过期限的回收站内容会在后台清理。','Saved. Trash items past the retention period will be purged in the background.'):((data&&data.error)||tr('保存失败','Save failed'));
  };

  const hostReset=document.getElementById('privacyResetHostSettings'),hostState=document.getElementById('privacyHostResetState');
  if(hostReset)hostReset.onclick=async()=>{
    const confirmed=typeof uiConfirm==='function'
      ?await uiConfirm(tr('恢复全局协作约定、执行安全、邀请默认值和回收站策略为出厂默认？会议、联系人和邀请不会被删除。','Restore global collaboration rules, execution safety, invite defaults, and trash retention to factory defaults? Sessions, contacts, and invites will not be deleted.'),{title:tr('重置主机设置','Reset Host Settings'),confirmText:tr('重置','Reset')})
      :confirm(tr('恢复主机协作与执行设置为出厂默认？','Restore host collaboration and execution settings to factory defaults?'));
    if(!confirmed)return;
    hostReset.disabled=true;
    const [ok,data]=await post('/api/settings/app/reset',{});
    hostReset.disabled=false;
    if(hostState)hostState.textContent=ok?tr('已恢复出厂默认。','Restored to factory defaults.'):((data&&data.error)||tr('重置失败','Reset failed'));
    if(ok&&trashDays)trashDays.value='0';
  };

  const reset=document.getElementById('privacyResetLocalPrefs'),state=document.getElementById('privacyResetState');
  if(reset)reset.onclick=()=>{
    [UI_PREF_KEY,'any_theme','any_lang','any_desktop_nav_collapsed','any_nav_collapsed'].forEach(key=>{try{localStorage.removeItem(key)}catch(e){}});
    if(state)state.textContent=tr('已清除，正在刷新界面…','Cleared. Reloading…');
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
      if(hint&&prefs&&prefs.launchAtLoginSupported===false)hint.textContent=tr('当前开发/便携形态不支持注册开机启动；正式安装版可用。','Launch at login is unavailable in dev/portable builds; available in the installed desktop app.');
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
        langChangedHandled = false;
        applyLang(btn.dataset.langChoice);
        root.anyCloudAccount?.setPreference('language', getLangPref());
        if (!langChangedHandled) openAppSettings('general');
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
          ? await uiConfirm(tr('撤销后，这台设备下次请求就会失去完整界面。继续？', 'Once revoked, this device will lose access on its next request. Continue?'), { title: tr('撤销设备', 'Revoke Device'), confirmText: tr('撤销设备', 'Revoke Device'), danger: true })
          : confirm(tr('撤销后，这台设备下次请求就会失去完整界面。继续？', 'Once revoked, this device will lose access on its next request. Continue?'));
        if (!okConfirm) return;
        const [ok, res] = await post('/api/devices/revoke', { id });
        if (!ok) { await notifyAlert((res && res.error) || tr('撤销失败', 'Revoke failed'), { title: tr('撤销失败', 'Revoke Failed') }); return; }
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
          if (!response.ok) throw Error((data && data.error) || tr('读取设备失败', 'Failed to load devices'));
          personalDevicesCache = data;
          personalDevicesCacheAt = Date.now();
          paintPersonal(data);
        })().catch(() => {
          if (!listEl.isConnected) return;
          const retry = document.createElement('button');
          retry.type = 'button';
          retry.textContent = tr('重试读取设备', 'Retry');
          retry.onclick = async () => {
            retry.disabled = true;
            await loadPersonalDevices(true);
          };
          const message = document.createElement('p');
          message.className = 'hint';
          message.setAttribute('role', 'status');
          message.textContent = tr('暂时无法读取设备列表。', 'Unable to load device list right now.');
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
          const unavailable = net.mode === 'local_only'
            ? tr('当前主机仅允许本机访问。', 'This host is set to local-only access.')
            : tr('未检测到可用入口，请检查网络。', 'No reachable address detected. Check your network settings.');
          const ttlMins = Math.ceil((net.code_ttl_seconds || 600) / 60);
          personalQuickCard.innerHTML = '<div class="remote-qr-card">'
            + '<div class="remote-qr-head"><h4>' + esc(tr('手机扫码直连', 'Quick Mobile QR Connect')) + '</h4><button type="button" class="link-btn" id="personalQuickQrNetwork">' + esc(tr('网络与访问', 'Network & Access')) + '</button></div>'
            + (addresses.length ? '<p class="hint">' + esc(tr('仅供本人使用。扫码即可控制这台主机，无需再次确认。生成新码会作废上一张直连码。', 'For personal use only. Scanning grants immediate control of this host without further confirmation. Generating a new code invalidates the previous one.')) + '</p>'
              + '<div class="remote-qr-body"><div class="remote-qr-visual">'
              + '<div id="personalQuickQrBox" class="remote-qr-box" hidden></div>'
              + '<div id="personalQuickQrStatus" class="remote-qr-status" role="status">' + esc(tr('接入码一次有效，' + ttlMins + ' 分钟后过期', 'One-time code, expires in ' + ttlMins + ' min')) + '</div></div>'
              + '<div class="remote-qr-side"><label class="remote-qr-addr">' + esc(tr('主机地址', 'Host URL')) + '<select id="personalQuickQrBase">'
              + addresses.map(url => '<option>' + esc(url) + '</option>').join('') + '</select></label>'
              + '<label class="remote-qr-addr">' + esc(tr('设备授权期限', 'Authorization Duration')) + '<select id="personalQuickQrDuration">' + deviceDurationOptions(net) + '</select></label>'
              + '<div class="remote-qr-actions"><button type="button" class="pri" id="personalQuickQrRefresh">' + esc(tr('生成一次性二维码', 'Generate One-Time QR')) + '</button>'
              + '<button type="button" id="personalQuickQrCopy" hidden>' + esc(tr('复制直连链接', 'Copy Direct Link')) + '</button><button type="button" id="personalQuickQrCancel" hidden>' + esc(tr('作废此码', 'Invalidate Code')) + '</button></div></div></div>'
              : '<p class="hint">' + esc(unavailable) + '</p>') + '</div>';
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
            if (ok) reset(tr('直连码已作废，已连接设备不受影响。', 'Quick code invalidated. Already-connected devices are unaffected.'));
            else status.textContent = result?.error || tr('作废失败，请重试', 'Failed to invalidate; please try again');
          };
          if (net.active_quick_code) {
            active = net.active_quick_code;
            cancel.hidden = false;
            status.textContent = tr('已有直连码 · ' + new Date(active.expires * 1000).toLocaleTimeString() + ' 到期', 'Active quick code · Expires ' + new Date(active.expires * 1000).toLocaleTimeString());
          }
          copy.onclick = async () => {
            if (active && await copyText(active.url) !== false) copy.textContent = tr('已复制', 'Copied');
          };
          issue.onclick = async () => {
            issue.disabled = base.disabled = duration.disabled = true;
            cancel.hidden = true;
            status.textContent = tr('正在生成…', 'Generating…');
            const [ok, result] = await post('/api/devices/code', {base: base.value, label: tr('手机设备', 'Mobile Device'), personal: true,
              quick: true, ttl_seconds: duration.value === 'never' ? null : Number(duration.value)});
            if (!box.isConnected) {
              if (ok && result?.id) await post('/api/devices/code/cancel', {id: result.id});
              return;
            }
            if (!ok || !result?.url) return reset(result?.error || tr('生成失败，请检查网络', 'Generation failed. Check your network.'));
            active = result;
            copy.textContent = tr('复制直连链接', 'Copy Direct Link');
            box.hidden = cancel.hidden = copy.hidden = false;
            renderConnectionQrUrl('personalQuickQrBox', result.url);
            status.textContent = tr('一次有效 · ' + new Date(result.expires * 1000).toLocaleTimeString() + ' 到期', 'One-time use · Expires ' + new Date(result.expires * 1000).toLocaleTimeString());
            timer = setInterval(async () => {
              if (!box.isConnected || !box.closest('#modal.show')) { clearInterval(timer); return; }
              try {
                const r = await fetch('/api/devices/code/status?id=' + encodeURIComponent(result.id), {cache:'no-store'});
                const state = await r.json();
                if (active !== result || !box.isConnected) return;
                if (r.status === 404 || state.expired) reset(tr('直连码已失效，请重新生成。', 'Quick code expired. Generate a new one.'));
                else if (state.used) {
                  reset(tr('新设备已连接，直连码已失效。', 'Device connected. Quick code has been consumed.'));
                  await loadPersonalDevices(true);
                }
              } catch { status.textContent = tr('暂时无法检查连接状态', 'Unable to check connection status'); }
            }, 2000);
          };
        };
        const loadQuickCard = async () => {
          personalQuickCard.textContent = tr('正在读取扫码连接设置…', 'Loading QR connect settings…');
          try {
            const response = await fetch('/api/settings/network', {cache:'no-store'});
            if (!response.ok) throw Error();
            showQuickCard(await response.json());
          } catch {
            if (!personalQuickCard.isConnected) return;
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.textContent = tr('重试读取连接设置', 'Retry');
            retry.onclick = loadQuickCard;
            personalQuickCard.replaceChildren(tr('暂时无法读取扫码连接设置。 ', 'Unable to load QR connect settings. '), retry);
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
          net.tailscale_serve_url ? tr('Tailscale Serve HTTPS：', 'Tailscale Serve HTTPS: ') + '<code>' + esc(net.tailscale_serve_url) + '</code>' : '',
          net.tailscale_url ? tr('Tailscale 直连：', 'Tailscale Direct: ') + '<code>' + esc(net.tailscale_url) + '</code>' : '',
          net.lan_url ? tr('局域网地址：', 'LAN Address: ') + '<code>' + esc(net.lan_url) + '</code>' : '',
        ].filter(Boolean);
        const scopes = [
          {
            id: 'local_only',
            label: isEn() ? 'Local only' : (modeById.local_only?.label || '仅本机'),
            desc: isEn()
              ? 'Only allow access from this computer (127.0.0.1). Disables LAN and remote entry points.'
              : (modeById.local_only?.desc || '只允许当前电脑访问（127.0.0.1），关闭局域网与远程入口。'),
            available: modeById.local_only ? modeById.local_only.available : true,
          },
          {
            id: 'private',
            label: tr('私有网络 / 自建部署（默认）', 'Private Network / Self-Hosted (Default)'),
            desc: tr('支持局域网、异地组网、内网域名、反向代理或自建穿透，全端统一同一主入口。', 'Works over LAN, mesh VPNs, internal domains, reverse proxies, or custom tunnels using one unified entry URL.'),
            available: true,
          },
          {
            id: 'cloud_relay',
            label: isEn() ? 'AnY Encrypted Cloud Relay' : (modeById.cloud_relay?.label || 'AnY 加密云中继'),
            desc: isEn()
              ? 'Zero-config remote access: sign in to get a dedicated HTTPS entry point. End-to-end TLS forwarded with zero sessions or files stored in the cloud, without exposing hostnames or LAN IPs.'
              : (modeById.cloud_relay?.desc || '免配置公网直连：登录云账号自动获得专属 HTTPS 入口，全程 TLS 加密转发且云端不保存任何会话与文件，不暴露设备名与内网 IP。'),
            available: modeById.cloud_relay ? modeById.cloud_relay.available : true,
          },
        ];
        const privateKinds = [
          {
            id: 'direct',
            label: tr('自动探测局域网 / 私有网络地址（默认，无需配置）', 'Auto-detect LAN / private network address (Default, zero config)'),
            desc: tr('无需填写域名，自动选用可用的局域网或私有网络地址。', 'No domain required; automatically picks an available LAN or private network address.'),
          },
          {
            id: 'custom_domain',
            label: tr('手动指定自定义域名 / 反向代理地址', 'Custom domain / reverse proxy URL'),
            desc: tr('填入你自己的内网域名或反代穿透地址（Nginx / Caddy / Cloudflare Tunnel / frp），不暴露本机设备名与内网 IP。', 'Enter your own domain or tunnel URL (Nginx / Caddy / Cloudflare Tunnel / frp) without exposing hostnames or LAN IPs.'),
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
          + '<label>' + esc(tr('自定义对外访问根地址', 'Custom External Root URL')) + '<input id="networkCustomUrl" type="url" placeholder="https://any.example.com" value="' + esc(customUrl) + '"' + (local ? '' : ' disabled') + '></label>'
          + '<p class="hint">' + esc(tr('填写完整根地址后，所有配对二维码和游客邀请链接都会统一走此入口，不会暴露本机设备名和内网 IP。', 'Once set, all pairing QR codes and guest invite links will use this entry URL without exposing your hostname or LAN IP.')) + '</p>'
          + '</div></div>';
        const relayInfo = net.cloud_relay || {};
        const relayStateMap = {
          connected: { text: tr('已连接', 'Connected'), cls: 'is-ok' },
          connecting: { text: tr('正在连接…', 'Connecting…'), cls: 'is-warn' },
          reconnecting: { text: tr('正在重连…', 'Reconnecting…'), cls: 'is-warn' },
          signed_out: { text: tr('请登录云账号', 'Sign in required'), cls: 'is-muted' },
          disabled: { text: tr('未启用', 'Disabled'), cls: 'is-muted' },
          error: { text: tr('连接异常', 'Connection error'), cls: 'is-err' },
        };
        const relayBadge = relayStateMap[relayInfo.state] || relayStateMap.disabled;
        const relayStatusHtml = local
          ? '<div id="networkCloudRelayStatus" class="cloud-relay-status-box"' + (curScope === 'cloud_relay' ? '' : ' hidden') + '>'
            + '<div class="cloud-relay-status-head">'
            + '<span class="cloud-relay-pill ' + relayBadge.cls + '">' + esc(relayBadge.text) + '</span>'
            + (relayInfo.region ? '<span class="hint">' + esc(tr('节点：', 'Region: ') + relayInfo.region) + '</span>' : '')
            + '</div>'
            + (relayInfo.public_url
              ? '<div class="cloud-relay-url-row"><code>' + esc(relayInfo.public_url) + '</code>'
                + '<button type="button" id="networkRelayCopyBtn">' + esc(tr('复制地址', 'Copy URL')) + '</button></div>'
              : '<p class="hint" style="margin:6px 0 0">' + esc(relayInfo.state === 'signed_out' ? tr('请先登录 AnY 云账号以恢复云中继通道。', 'Sign in to AnY Cloud to restore the relay tunnel.') : tr('建立加密隧道后将自动显示专属 HTTPS 地址。', 'Your dedicated HTTPS URL will appear once the encrypted tunnel connects.')) + '</p>')
            + (relayInfo.last_error ? '<p class="ext-error" style="margin:6px 0 0">' + esc(tr('最近错误：', 'Last error: ') + relayInfo.last_error) + '</p>' : '')
            + '<div class="cloud-relay-status-actions">'
            + '<button type="button" id="networkRelayReconnectBtn">' + esc(tr('重新连接中继', 'Reconnect Relay')) + '</button>'
            + '</div></div>'
          : '';
        const legacyBannerHtml = (local && net.legacy_relay_opt_in)
          ? '<div class="cloud-relay-account-bar" id="networkLegacyRelayBanner">'
            + '<span>' + esc(tr('你已登录 AnY 云账号，现在可以一键开启「AnY 加密云中继」，无需配置内网穿透即可在手机端直连本机。', 'You are signed in to AnY Cloud. Enable "AnY Encrypted Cloud Relay" in one click to connect from mobile with zero tunnel setup.')) + '</span>'
            + '<button type="button" class="pri" id="networkEnableRelayBtn">' + esc(tr('一键开启云中继', 'Enable Cloud Relay')) + '</button>'
            + '</div>'
          : '';
        const relayAccountHostHtml = local ? '<div id="networkCloudRelayAccountHost"></div>' + relayStatusHtml : '';
        mount.innerHTML = '<div class="settings-group"><h4>' + esc(tr('远程接入模式', 'Remote Access Mode')) + '</h4>'
          + '<p class="hint">' + esc(tr('决定其他设备如何访问这台主机，并统一所有二维码、邀请链接与 CLI 的默认主入口。', 'Controls how other devices reach this host and unifies the default URL for QR codes, invite links, and CLI.')) + '</p>'
          + legacyBannerHtml
          + (local ? '' : '<p class="hint connection-base-warning">' + esc(tr('切换网络模式请在运行 AnY 的电脑上进行。', 'Change network mode from the computer running AnY.')) + '</p>')
          + '<div class="network-modes">'
          + scopes.map(s => renderCard('networkScope', s, curScope, '', !(local && s.available))
            + (s.id === 'private' ? privatePanelHtml : '')
            + (s.id === 'cloud_relay' ? relayAccountHostHtml : '')).join('')
          + '</div>'
          + (local ? '<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" class="pri" id="networkSaveBtn">' + esc(tr('保存网络设置', 'Save Network Settings')) + '</button></div>' : '')
          + '<p id="networkStatusMsg" class="hint" role="status"></p>'
          + '<p id="networkErrorMsg" class="ext-error" role="alert"></p>'
          + '</div>'
          + '<div class="settings-group"><h4>' + esc(tr('当前生效主入口', 'Active Entry Point')) + '</h4>'
          + '<p class="hint">' + (preferred
            ? tr('当前统一对外主入口：', 'Active external entry URL: ') + '<code>' + esc(preferred) + '</code>'
            : esc(curMode === 'local_only'
              ? tr('已开启「仅本机」模式，外部设备无法访问此主机。', 'Local-only mode is active; external devices cannot reach this host.')
              : (curMode === 'cloud_relay'
                ? tr('云中继尚未就绪，请先确认已登录云账号并保持网络连接。', 'Cloud relay is not ready yet. Make sure you are signed in and online.')
                : tr('当前未检测到可用远程地址（仅本机 127.0.0.1 可访问）。', 'No reachable remote address detected (localhost 127.0.0.1 only).')))) + '</p>'
          + (detected.length ? '<div class="network-detected">' + detected.map(line => '<p class="hint">' + line + '</p>').join('') + '</div>' : '')
          + (net.hostname_hint ? '<p class="hint network-privacy-tip">' + esc(tr('隐私提示：', 'Privacy note: ') + net.hostname_hint.message) + '</p>' : '')
          + '<p class="hint">' + esc(tr('未登录外部访问者仅能看到登录页，无法通过接口获取上述内网 IP 或主机地址。', 'Unauthenticated external visitors only see the sign-in screen and cannot read your LAN IP or host addresses via API.')) + '</p>'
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
              ? '<span>' + tr('已登录云账号 ', 'Signed in as ') + '<strong>' + esc(cloudStatus.label) + '</strong>' + esc(tr('，可随时切换并启用 AnY 加密云中继。', '. You can switch to AnY Encrypted Cloud Relay anytime.')) + '</span>'
                + '<button type="button" id="networkOpenCloudAccountBtn">' + esc(tr('管理云账号', 'Manage Account')) + '</button>'
              : '<span>' + esc(tr('启用云中继需先登录 AnY 云账号，用于识别你的设备并签发临时加密隧道凭证。', 'Sign in to AnY Cloud to identify your device and issue encrypted tunnel credentials.')) + '</span>'
                + '<button type="button" class="pri" id="networkOpenCloudAccountBtn">' + esc(tr('登录云账号', 'Sign In')) + '</button>')
            + '</div>';
          const openCloudFromNetwork = document.getElementById('networkOpenCloudAccountBtn');
          if (openCloudFromNetwork) openCloudFromNetwork.onclick = () => openAppSettings('cloud');
        };
        syncRelayAccountBar();
        const copyRelayBtn = document.getElementById('networkRelayCopyBtn');
        if (copyRelayBtn && relayInfo.public_url) {
          copyRelayBtn.onclick = async () => {
            try { await navigator.clipboard.writeText(relayInfo.public_url); copyRelayBtn.textContent = tr('已复制', 'Copied'); setTimeout(() => { if (copyRelayBtn.isConnected) copyRelayBtn.textContent = tr('复制地址', 'Copy URL'); }, 1500); } catch (_) {}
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
              if (errEl) errEl.textContent = (res && res.error) || tr('开启失败', 'Failed to enable');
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
              !await uiConfirm(tr('这会断开所有远程设备的主机访问。已有授权将保留，重新开放后可再次连接。', 'This will disconnect all remote devices. Existing authorizations are kept and will work again once remote access is re-enabled.'), {title:tr('仅允许本机访问', 'Local-Only Access'),confirmText:tr('关闭远程访问', 'Disable Remote Access'),danger:true})) {
            saveBtn.disabled = false;
            return;
          }
          const [ok, res] = await post('/api/settings/network', payload);
          saveBtn.disabled = false;
          if (!ok) {
            if (errEl) errEl.textContent = (res && res.error) || tr('保存失败', 'Failed to save');
            return;
          }
          renderNetwork(res.network || net);
          const nextSt = document.getElementById('networkStatusMsg');
          if (nextSt) nextSt.textContent = picked === 'local_only'
            ? tr('已切换为「仅本机」模式，远程访问已立即关闭。', 'Switched to local-only mode. Remote access is now disabled.')
            : picked === 'cloud_relay'
              ? (res.network?.preferred_public_base
                ? tr('已开启 AnY 加密云中继，手机端登录同一云账号即可一键发现此主机。', 'AnY Encrypted Cloud Relay enabled. Sign in on mobile with the same account to discover this host.')
                : tr('已开启 AnY 加密云中继，正在建立加密隧道…', 'AnY Encrypted Cloud Relay enabled. Establishing encrypted tunnel…'))
              : res.network?.preferred_public_base
                ? tr('已保存主机入口，请在另一台设备上验证可达性。', 'Host entry URL saved. Verify reachability from another device.')
                : tr('已保存，暂未检测到可用入口。请检查网络后重新保存。', 'Saved, but no reachable address was detected. Check your network and save again.');
          if (picked === 'cloud_relay') setTimeout(reloadNetworkSnapshot, 1200);
        };
      };
      fetch('/api/settings/network', { cache: 'no-store' })
        .then(r => r.json().then(d => ({ ok: r.ok, d })))
        .then(({ ok, d }) => {
          if (!mount.isConnected) return;
          if (!ok) throw Error((d && d.error) || tr('读取网络设置失败', 'Failed to load network settings'));
          renderNetwork(d);
        })
        .catch(err => {
          if (mount.isConnected) AnyDOM.error(mount, err.message || tr('读取网络设置失败', 'Failed to load network settings'));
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
          recMount.innerHTML = '<details class="settings-recovery-details"><summary>' + esc(tr('紧急恢复与审批密钥（高级）', 'Emergency Recovery & Approval Keys (Advanced)')) + '</summary>'
            + '<p class="hint">' + esc(tr('日常手机清历史或换浏览器重连不需要密钥，直接通过 6 位验证码即可。仅当你丢失所有已授权设备、且不在主机旁需要远程一键撤销所有旧设备并冻结派活时，才会用到紧急恢复密钥。', 'You do not need these keys for routine reconnections — just use a 6-digit code. Only use emergency recovery keys if you lose all authorized devices and must remotely revoke access and freeze dispatch while away from this host.')) + '</p>'
            + '<div class="btns" style="justify-content:flex-start"><button type="button" id="connDeviceManagementKeys">' + esc(tr('生成恢复与审批密钥', 'Generate Recovery & Approval Keys')) + '</button></div>'
            + '<div id="connDeviceKeys"></div>'
            + (showCloudHost
              ? '<details class="connection-advanced" style="margin-top:14px"><summary>' + esc(tr('云账号跨主机登记与恢复', 'Cloud Account Multi-Host Registration & Recovery')) + '</summary>'
                + '<p class="hint">' + esc(tr('仅适用于同一 AnY 云账号下多台主机的集中应急冻结与恢复。', 'For centralized emergency freeze and recovery across multiple hosts under the same AnY Cloud account.')) + '</p>'
                + '<p id="connCloudHostStatus" role="status"></p>'
                + '<label>' + esc(tr('已有主机的审批密钥', 'Existing Host Approval Key')) + '<input type="password" id="connCloudHostApproval" autocomplete="off"></label>'
                + '<button type="button" id="connCloudHostBind">' + esc(tr('登记此主机', 'Register This Host')) + '</button>'
                + '<label>' + esc(tr('旧云端恢复密钥', 'Previous Cloud Recovery Key')) + '<input type="password" id="connCloudHostRecovery" autocomplete="off"></label>'
                + '<label>' + esc(tr('原账号邮箱（设备名额已用完时填写）', 'Account Email (if device limit is reached)')) + '<input type="email" id="connCloudHostEmail"></label>'
                + '<label>' + esc(tr('邮箱验证码', 'Email Verification Code')) + '<input id="connCloudHostEmailCode" inputmode="numeric"></label>'
                + '<button type="button" id="connCloudHostSendCode">' + esc(tr('发送恢复验证码', 'Send Recovery Code')) + '</button>'
                + '<label>' + esc(tr('新恢复密钥', 'New Recovery Key')) + '<input id="connCloudHostNewRecovery" readonly></label>'
                + '<label>' + esc(tr('新审批密钥', 'New Approval Key')) + '<input id="connCloudHostNewApproval" readonly></label>'
                + '<div class="btns"><button type="button" id="connCloudHostGenerate">' + esc(tr('生成新密钥', 'Generate New Keys')) + '</button><button type="button" id="connCloudHostRecover">' + esc(tr('执行云账号恢复', 'Run Cloud Recovery')) + '</button></div></details>'
              : '')
            + '<p id="settingsRecoveryErr" class="ext-error" role="alert"></p>'
            + '</details>';
          const createKeys = document.getElementById('connDeviceManagementKeys');
          if (createKeys) createKeys.onclick = async () => {
            if (!await notifyConfirm(tr('生成新密钥会使旧恢复密钥和审批密钥失效。请妥善单独保存新密钥。', 'Generating new keys invalidates any previous recovery and approval keys. Save the new keys in a secure place.'), { title: tr('生成管理密钥', 'Generate Management Keys') })) return;
            const [kOk, keys] = await post('/api/devices/management-keys', {});
            if (!kOk) {
              const err = document.getElementById('settingsRecoveryErr');
              if (err) err.textContent = (keys && keys.error) || tr('生成失败', 'Generation failed');
              return;
            }
            const box = document.getElementById('connDeviceKeys');
            if (!box) return;
            box.innerHTML = '<label>' + esc(tr('恢复密钥（仅显示一次）', 'Recovery Key (shown once)')) + '<input readonly></label><label>' + esc(tr('远程审批密钥（仅显示一次）', 'Remote Approval Key (shown once)')) + '<input readonly></label>';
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
      body.innerHTML = '<p class="hint">' + esc(tr('正在扫描扩展…', 'Scanning extensions…')) + '</p>';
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
          if (!ok) await notifyAlert((j && j.error) || tr('打开目录失败', 'Failed to open folder'), { title: tr('打开目录失败', 'Open Folder Failed') });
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
              const cname = j.conflict_name ? tr('「' + j.conflict_name + '」', ' "' + j.conflict_name + '"') : '';
              if (errEl) errEl.textContent = j.error || tr('已存在同名技能' + cname + '，已保留原技能。', 'A skill named' + cname + ' already exists; the original was kept.');
              subBtn.disabled = false;
              return;
            }
            if (!r.ok) {
              if (errEl) errEl.textContent = j.error || tr('导入失败（HTTP ' + r.status + '）', 'Import failed (HTTP ' + r.status + ')');
              subBtn.disabled = false;
              return;
            }
            extImportOpen = false;
            await loadAndPaint(true);
          } catch (e) {
            if (errEl) errEl.textContent = tr('导入请求失败，请检查后台连接。', 'Import request failed. Check that the backend is running.');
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
        if (verEl) verEl.textContent = tr('当前版本：', 'Current version: ') + (d.current || tr('未知', 'Unknown'));
        if (statusEl) {
          if (d.state === 'available') statusEl.textContent = tr('发现新版本：' + d.latest + '（可点击左下角「更新」安装）', 'New version available: ' + d.latest + ' (click "Update" in the account menu to install)');
          else if (d.state === 'current') statusEl.textContent = tr('当前已是最新版本（' + (d.latest || d.current || '') + '）。', 'You are on the latest version (' + (d.latest || d.current || '') + ').');
          else if (d.error) statusEl.textContent = d.error;
          else statusEl.textContent = '';
        }
      } catch (e) {
        if (verEl) verEl.textContent = tr('无法读取版本状态。', 'Unable to read version status.');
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
  return '<section class="settings-group host-summary"><h4 id="hostIdentity">' + esc(tr('当前主机', 'Current Host')) + '</h4>'
    + '<p id="hostFacts" class="hint" role="status">' + esc(tr('正在读取授权和网络状态…', 'Loading authorization and network status…')) + '</p>'
    + '<div class="host-actions"><button data-host-tab="personal" id="hostDevices">' + esc(tr('我的设备', 'My Devices')) + '</button>'
    + '<button data-host-tab="network">' + esc(tr('网络与访问', 'Network & Access')) + '</button><button data-host-tab="cloud">' + esc(tr('账号与同步', 'Account & Sync')) + '</button></div></section>'
    + '<section class="settings-group" id="workspaceSharingCard"><h4>' + esc(tr('同账号跨设备会话共享', 'Cross-Device Session Sharing')) + '</h4>'
    + '<p class="hint">' + esc(tr('决定同账号的其他电脑、终端和手机是否能直接查看或回复本机会话。默认「仅本机」，不会自动暴露本机项目或私人会话。', 'Controls whether your other computers, terminals, and phones on the same account can view or reply to local sessions. Defaults to local-only so private projects are never exposed automatically.')) + '</p>'
    + '<div class="field-row"><label for="wsPolicyMode">' + esc(tr('共享范围', 'Sharing Mode')) + '</label>'
    + '<select id="wsPolicyMode"><option value="local_only">' + esc(tr('仅本机（不共享）', 'Local only (not shared)')) + '</option><option value="view_only">' + esc(tr('仅查看历史（只读）', 'View history only (read-only)')) + '</option><option value="view_post">' + esc(tr('查看并发言（默认不自动唤起 AI）', 'View & post (no auto AI trigger)')) + '</option></select></div>'
    + '<label class="agent-check"><input type="checkbox" id="wsPolicyAllowAi"> ' + esc(tr('允许跨设备发言唤起 AI（需单独开启）', 'Allow cross-device posts to trigger AIs (opt-in)')) + '</label>'
    + '<label class="agent-check"><input type="checkbox" id="wsPolicyAllowCreate"> ' + esc(tr('允许跨设备在已有项目下新建会话', 'Allow creating new sessions in existing projects remotely')) + '</label>'
    + '<p class="hint" id="wsPolicyActiveInfo">' + esc(tr('正在读取当前共享策略…', 'Loading sharing policy…')) + '</p>'
    + '<div class="host-actions"><button type="button" class="pri" id="wsPolicySave">' + esc(tr('保存共享策略', 'Save Policy')) + '</button>'
    + '<button type="button" class="danger" id="wsPolicyRevokeAll">' + esc(tr('立即断开所有跨设备访问', 'Disconnect All Remote Sessions')) + '</button></div>'
    + '<p class="hint" id="wsPolicyStatus" role="status"></p></section>'
    + '<section class="settings-group"><h4>' + esc(tr('连接其他主机', 'Connect Another Host')) + '</h4>'
    + '<p class="hint">' + esc(tr('登录云账号后仍需主机授权。仅打开你信任的地址。切换时原工作区会保留。', 'Host authorization is still required even after signing in. Only open trusted URLs. Your current workspace stays open when switching.')) + '</p>'
    + '<form id="hostConnect"><label>' + esc(tr('主机地址、配对链接或会议邀请', 'Host URL, Pairing Link, or Room Invite')) + '<input type="url" required id="hostAddress" autocomplete="off" spellcheck="false" placeholder="https://…"></label>'
    + '<label>' + esc(tr('主机备注（可选）', 'Host Nickname (optional)')) + '<input id="hostNickname" maxlength="40" autocomplete="off" placeholder="' + esc(tr('例如 工作电脑', 'e.g. Work Laptop')) + '"></label>'
    + '<div class="host-actions"><button type="submit" class="pri">' + esc(tr('打开主机', 'Open Host')) + '</button><button type="button" id="hostJoin">' + esc(tr('加入会议室', 'Join Room')) + '</button></div>'
    + '<p id="hostError" role="alert"></p></form></section>'
    + '<section class="settings-group" id="accountHosts" hidden><div class="ext-toolbar"><h4>' + esc(tr('账号下的其他主机', 'Other Hosts on Your Account')) + '</h4>'
    + '<button type="button" id="findHosts">' + esc(tr('刷新', 'Refresh')) + '</button></div><div id="foundHosts" aria-live="polite"></div></section>'
    + '<section class="settings-group"><h4>' + esc(tr('最近使用的主机', 'Recent Hosts')) + '</h4><div id="hostHistory"></div>'
    + '<p class="hint">' + esc(tr('仅在当前工作台记住地址和备注。移除记录不会撤销授权，也不会退出云账号。', 'Addresses and nicknames are saved only in this workbench. Removing an entry does not revoke authorization or sign you out.')) + '</p></section>';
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
      error.textContent = tr('请使用 http:// 或 https:// 主机根地址、完整配对链接或会议邀请。', 'Enter an http:// or https:// host root URL, pairing link, or room invite.');
      address.focus();
      return;
    }
    try {
      if (root.anyDesktop?.openHost) await root.anyDesktop.openHost(link.href);
      else root.open(link.href, '_blank', 'noopener,noreferrer');
    } catch (_) {
      error.textContent = tr('打开失败，请检查主机地址、网络和远程访问设置。', 'Failed to open. Check the host URL, network, and remote access settings.');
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
      + '<button type="button" data-remove="' + i + '">' + esc(tr('移除', 'Remove')) + '</button></div>').join('')
      || '<p class="hint">' + esc(tr('暂无记录。连接后可从这里返回。', 'No recent hosts yet. Connected hosts will appear here.')) + '</p>';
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
    rows.textContent = tr('正在查找主机…', 'Searching for hosts…');
    const result = await root.anyCloudAccount.listHosts();
    if (!rows.isConnected) return;
    refresh.disabled = false;
    rows.replaceChildren();
    if (result.error) {
      rows.textContent = result.error === 'signed_out' ? tr('请先登录 AnY 账号。', 'Please sign in to your AnY account first.') : tr('查找失败，请刷新重试。', 'Search failed. Click Refresh to try again.');
      return;
    }
    for (const host of result.hosts || []) {
      const link = workspaceTarget(host.public_url);
      if (host.current || !link || link.protocol !== 'https:' || link.href !== link.origin + '/') continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = !host.online;
      button.textContent = host.label + ' · ' + link.host + (host.online ? tr(' · 连接', ' · Connect') : tr(' · 离线', ' · Offline'));
      button.onclick = () => launch(link, host.label);
      rows.append(button);
    }
    if (!rows.children.length) rows.textContent = tr('没有发现其他主机。可在另一台电脑的「网络与访问」开启云中继，或直接粘贴连接链接。', 'No other hosts found. Enable Cloud Relay under "Network & Access" on another computer, or paste a connection link directly.');
  };
  get('findHosts').onclick = findHosts;
  get('hostConnect').onsubmit = event => {
    event.preventDefault();
    launch(workspaceTarget(address.value.trim()), nickname.value.trim());
  };
  get('hostJoin').onclick = () => {
    const link = workspaceTarget(address.value.trim());
    if (!link || link.pathname === '/enroll') {
      error.textContent = tr('请在上方粘贴会议邀请或主机根地址，再点加入会议室。', 'Paste a room invite or host root URL above, then click Join Room.');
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
  identity.textContent = tr('当前主机 · ', 'Current Host · ') + (root.anyDesktop?.kind === 'electron' ? tr('本机', 'Local') : location.host);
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
    const role = data.local_workspace ? tr('本机', 'Local') : tr('远程 · ', 'Remote · ') + location.host;
    const mode = net.mode === 'local_only' ? tr('仅本机', 'Local only') : net.preferred_public_base || tr('暂无可用远程入口', 'No remote entry point');
    const id = data.host?.device_id;
    identity.textContent = role + (id ? ' · ' + id.slice(-8) : '');
    const scope = data.local_workspace ? tr('主机所有者', 'Host owner') : data.can_manage ? tr('可管理协作', 'Can manage collaboration') : current?.read_only ? tr('只读', 'Read-only') : tr('受限设备', 'Restricted device');
    const until = current ? (current.expires_at ? tr(' · 授权至 ', ' · Authorized until ') + new Date(current.expires_at * 1000).toLocaleString() : tr(' · 永久授权', ' · Permanent access')) : '';
    const activeDevices = (data.devices || []).filter(row => !row.expired).length;
    facts.textContent = (data.cloud_signed_in ? tr('主机云账号已登录', 'Host cloud account signed in') : tr('主机云账号未登录', 'Host cloud account not signed in'))
      + ' · ' + scope + until + '\n' + tr('网络入口 · ', 'Entry URL · ') + mode + '\n'
      + tr(activeDevices + ' 台已授权 · ' + count + ' 项待审批', activeDevices + ' authorized device(s) · ' + count + ' pending approval(s)');
    devices.textContent = count && data.can_manage
      ? tr('处理审批（' + count + '）', 'Review Approvals (' + count + ')')
      : data.local_workspace ? tr('添加设备', 'Add Device') : tr('我的设备', 'My Devices');
  }).catch(() => { facts.textContent = tr('暂时无法读取主机状态，请检查连接后重新打开。', 'Unable to load host status. Check your connection and try again.'); });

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
        const privateCount = (pol.private_rooms || []).length;
        activeInfo.textContent = tr(
          '当前活跃跨设备会话：' + activeCount + ' 个 · 已隐藏私人会话：' + privateCount + ' 个',
          'Active remote sessions: ' + activeCount + ' · Hidden private sessions: ' + privateCount
        );
      }
    };
    fetch('/api/workspace/policy', { cache: 'no-store' })
      .then(r => r.json().then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        if (ok) paintPolicy(d);
        else if (activeInfo) activeInfo.textContent = d?.error || tr('无法读取共享策略。', 'Unable to load sharing policy.');
      })
      .catch(() => { if (activeInfo) activeInfo.textContent = tr('无法读取共享策略。', 'Unable to load sharing policy.'); });
    if (saveBtn) saveBtn.onclick = async () => {
      saveBtn.disabled = true;
      if (stEl) stEl.textContent = tr('正在保存…', 'Saving…');
      const [ok, res] = await post('/api/workspace/policy', {
        sharing_mode: modeSel?.value || 'local_only',
        allow_ai: Boolean(aiChk?.checked),
        allow_create: Boolean(createChk?.checked),
      });
      saveBtn.disabled = false;
      if (!ok) {
        if (stEl) stEl.textContent = res?.error || tr('保存失败', 'Save failed');
        return;
      }
      paintPolicy(res.policy || res);
      if (stEl) stEl.textContent = tr('共享策略已更新并立即生效。', 'Sharing policy updated and active immediately.');
      root.anyWorkspaceDir?.refresh?.(true);
    };
    if (revokeBtn) revokeBtn.onclick = async () => {
      revokeBtn.disabled = true;
      const [ok, res] = await post('/api/workspace/sessions/revoke', {});
      revokeBtn.disabled = false;
      const revokedCount = res?.revoked || 0;
      if (stEl) stEl.textContent = ok
        ? tr('已断开 ' + revokedCount + ' 个活跃跨设备访问会话。', 'Disconnected ' + revokedCount + ' active remote session(s).')
        : (res?.error || tr('操作失败', 'Action failed'));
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
    const label = approval ? tr('待确认操作', 'Approval required') : badge?.[1] || (room.queued ? tr('排队中', 'Queued') : '');
    return label ? {room, label, approval} : null;
  }).filter(Boolean);
  const waiting = document.getElementById('devicePendingBanner');
  showModal('<h3>' + esc(tr('通知与任务', 'Inbox & Tasks')) + '</h3><div class="host-inbox">'
    + (waiting && !waiting.hidden ? '<button id="mobilePending">' + esc(tr('有新设备申请 · 查看审批', 'New device request · Review')) + '</button>' : '')
    + alerts.map(({room, label}, i) => '<button data-activity="' + i + '"><strong>' + esc(room.title || room.id)
      + '</strong><small>' + esc(label) + '</small></button>').join('')
    + (!alerts.length ? '<p class="hint">' + esc(tr('暂无新消息或运行中的任务。', 'No new notifications or running tasks.')) + '</p>' : '')
    + '</div><div class="btns"><button id="mobileReminder">' + esc(tr('通知设置', 'Notification Settings')) + '</button><button id="mobileDone">' + esc(tr('返回会话', 'Back to Session')) + '</button></div>');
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

function syncHostSwitcherLabel() {
  const button = typeof document !== 'undefined' && document.getElementById('hostSwitcher');
  if (!button || typeof location === 'undefined') return;
  const label = root.anyDesktop?.kind === 'electron' || ['localhost','127.0.0.1','[::1]'].includes(location.hostname)
    ? tr('本机', 'Local')
    : location.host;
  button.textContent = label + ' ▾';
  button.title = tr('主机与连接 · ', 'Hosts & Connections · ') + label;
}

function mountHostNavigation() {
  const button = document.getElementById('hostSwitcher');
  const nav = document.getElementById('mobileWorkbench');
  if (!button || !nav || typeof location === 'undefined') return;
  syncHostSwitcherLabel();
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
    general: tr('外观', 'Appearance'),
    behavior: tr('协作约定', 'Collaboration Rules'),
    notifications: tr('通知', 'Notifications'),
    privacy: tr('本地数据与隐私', 'Local Data & Privacy'),
    execution: tr('执行与安全', 'Execution & Safety'),
    hosts: tr('主机与连接', 'Hosts & Connections'),
    personal: t('settings.personal'),
    network: t('settings.network'),
    cloud: t('settings.cloud'),
    agents: t('settings.agents'),
    extensions: t('settings.extensions'),
    desktop: tr('桌面应用', 'Desktop App'),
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
      ? '<div class="settings-segmented" id="deviceViews"><button type="button" data-view="access" aria-pressed="true">' + esc(tr('本机访问', 'Local Access')) + '</button>'
        + '<button type="button" data-view="logins" aria-pressed="false">' + esc(tr('账号登录设备', 'Signed-in Devices')) + '</button></div>' : '')
      + '<div id="settingsLoginDevices" hidden></div><div id="settingsAccessDevices">' + '<div id="personalQuickQrMount" class="settings-group"></div><div id="personalPendingRequests" hidden></div><div class="settings-group"><div class="ext-toolbar"><div><h4>' + esc(tr('获准访问本机的设备', 'Authorized Devices')) + '</h4><p class="hint" style="margin:0">' + esc(tr('撤销后该设备将无法访问本机。账号登录状态单独管理。', 'Revoked devices can no longer access this host. Cloud account sign-in is managed separately.')) + '</p></div><div class="ext-actions"><button type="button" id="settingsPersonalDevices">' + esc(tr('高级配对 / 审批', 'Advanced Pairing / Approvals')) + '</button></div></div><div id="personalDeviceList"><p class="hint">' + esc(tr('正在读取已连接设备…', 'Loading connected devices…')) + '</p></div></div>' + '</div>'
    : settingsTab === 'network' ? '<div id="settingsNetworkMount"><p class="hint">' + esc(tr('正在读取网络与访问配置…', 'Loading network & access settings…')) + '</p></div>'
    : settingsTab === 'cloud' ? '<div id="settingsCloudMount"><p class="hint">' + esc(tr('正在加载云账号…', 'Loading cloud account…')) + '</p></div><div id="settingsRecoveryMount" class="settings-group"></div>'
    : settingsTab === 'agents' ? renderAgentsTab()
    : settingsTab === 'tutorial' ? '<div id="guideCenterMount" class="guide-center-mount"></div>'
    : settingsTab === 'about' ? renderAboutTab()
    : '<p class="hint">' + esc(tr('正在加载…', 'Loading…')) + '</p>';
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
    const keywords = {
      hosts: '电脑 远程 主机 切换 加入 邀请 连接 host remote switch join invite connect sharing',
      personal: '账号 登录 下线 本机 访问 手机 扫码 二维码 配对 审批 授权 device mobile qr pair approve revoke',
      network: '远程 地址 局域网 域名 network lan domain relay tailscale',
      cloud: '登录 同步 恢复 cloud account sync login recovery oauth',
      execution: '默认目录 工作目录 审批 文件保护 确认 execution safety workdir approval guard snapshot git',
      behavior: '邀请 语言 rules behavior instructions language invite',
      general: '语言 主题 字体 字号 文字大小 阅读密度与宽度 会话内容宽度 减少动态效果 减少界面动效 高对比度 增强界面边界对比 appearance theme language font text size reading density & width transcript width high contrast increase border contrast reduce motion',
      desktop: '托盘 启动 desktop tray login logs',
      agents: '成员 模型 心跳 agents models heartbeat harness worker',
      extensions: '技能 插件 mcp extensions skills plugins',
      tutorial: '教学 引导 tutorial getting started onboarding guide',
      about: '版本 更新 快捷键 about version update shortcuts',
      privacy: '回收站 导出 重置 privacy data export trash reset',
    };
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

if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('any:lang-changed', () => {
    syncHostSwitcherLabel();
    if (typeof document === 'undefined') return;
    const modal = document.getElementById('modal');
    const settingsEl = document.getElementById('appSettingsModal');
    if (settingsEl && (!modal || modal.classList.contains('show'))) {
      const loginsActive = settingsTab === 'personal'
        && document.querySelector('#deviceViews [data-view="logins"]')?.getAttribute('aria-pressed') === 'true';
      langChangedHandled = true;
      openAppSettings(settingsTab, loginsActive ? 'logins' : undefined);
    }
  });
}

export { applyInterfacePrefs, mountHostNavigation, openAppSettings };
