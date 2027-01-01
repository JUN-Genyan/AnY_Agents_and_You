const root = typeof window !== 'undefined' ? window : globalThis;
const notifyAlert = (msg, opts) => typeof root.uiAlert === 'function' ? root.uiAlert(msg, opts) : (alert(msg), Promise.resolve());
const notifyConfirm = (msg, opts) => typeof root.uiConfirm === 'function' ? root.uiConfirm(msg, opts) : Promise.resolve(confirm(msg));
const THEME_KEY = 'any_theme';
const LANG_KEY = 'any_lang';
const SIDE_TAB_KEY = 'any_side_tab';
const LEGACY_KEYS = { any_theme: 'cojam_theme', any_lang: 'cojam_lang', any_side_tab: 'cojam_side_tab' };

const I18N = {
  'zh-CN': {
    'nav.settings': '设置',
    'nav.new': '＋ 新建会话',
    'nav.newLabel': '新建会话',
    'nav.sessions': '会话',
    'nav.contacts': '联系人',
    'nav.projects': '项目与会话',
    'nav.allContacts': '全部联系人',
    'nav.manage': '管理',
    'nav.connect': '＋ 接入',
    'nav.localUser': '本机用户',
    'nav.cloudLogin': '登录云账号',
    'nav.cloudAccount': '账号与同步',
    'nav.update': '更新',
    'nav.quit': '退出 AnY',
    'nav.search': '搜索项目、会话或设备',
    'nav.contactsSearch': '搜索联系人或设备',
    'side.title': '会话详情与看板',
    'side.rename': '改名',
    'side.members': '成员与权限',
    'side.wrapup': '整理并落盘',
    'side.goal': '目标',
    'side.edit': '编辑',
    'side.cancel': '取消',
    'side.claims': '正在改的文件',
    'side.claimMine': '我在改…',
    'side.env': '环境',
    'side.ctx': '上下文',
    'side.tabAgents': '成员',
    'side.tabBoard': '看板',
    'side.tabOutput': '产出',
    'side.tabChanges': '改动',
    'mode.discuss': '讨论模式',
    'mode.work': '干活模式',
    'composer.model': '模型',
    'composer.modelField': '模型',
    'composer.effortField': '思考强度',
    'composer.ext': '扩展',
    'composer.hint': '@ 成员 · / 命令',
    'composer.placeholder': '输入消息…（@ 成员，/ 命令）',
    'composer.desktopManaged': '由桌面端管理',
    'composer.desktopSkillHint': '由原桌面软件管理技能。',
    'composer.noSkills': '当前没有可用命令或技能。',
    'composer.loadingSkills': '正在读取 Agent 技能…',
    'composer.sendTo': '将发送给',
    'composer.allAgents': '全员',
    'composer.save': '保存',
    'composer.openFull': '执行端与详情',
    'composer.pending': '下轮生效',
    'composer.busy': '运行中锁定',
    'settings.title': '设置',
    'settings.general': '通用',
    'settings.personal': '我的设备',
    'settings.network': '网络与访问',
    'settings.cloud': '账号与同步',
    'settings.agents': 'AI 成员与连接',
    'settings.extensions': '扩展',
    'settings.about': '关于与更新',
    'settings.tutorial': '使用教学',
    'settings.theme': '外观主题',
    'settings.themeHint': '支持云同步',
    'settings.themeSystem': '跟随系统',
    'settings.themeLight': '浅色',
    'settings.themeDark': '深色',
    'settings.lang': '界面语言',
    'settings.langHint': '支持云同步',
    'settings.langAuto': '自动',
    'settings.langZh': '简体中文',
    'settings.langEn': 'English',
    'ext.skill': '技能',
    'ext.plugin': '插件',
    'ext.mcp': 'MCP',
    'ext.refresh': '刷新',
    'ext.import': '导入本地技能',
    'ext.openFolder': '打开目录',
    'ext.hostManaged': '由原软件管理',
    'ext.defaultOff': '默认关闭',
    'ext.defaultOn': '默认开启',
    'ext.scopeUser': '个人',
    'ext.scopeProject': '项目',
    'ext.scopeHost': '宿主',
    'onboard.title': '开始第一场协作',
    'onboard.subtitle': '接入 AI，在这个房间测试回复，再开始协作。',
    'onboard.step1Title': '接入 AI',
    'onboard.step1Empty': '当前会话还没有 AI 成员。扫描或连接本机已有 CLI / 桌面端即可开聊。',
    'onboard.step1Ready': '已接入 {n} 位 AI 成员：',
    'onboard.addAi': '接入 AI',
    'onboard.addMoreAi': '接入更多 AI',
    'onboard.manageMembers': '管理本会话成员',
    'onboard.pickFromContacts': '从已有联系人拉入',
    'onboard.step2Title': '实测真实回复',
    'onboard.step2NeedAi': '先完成第 1 步接入至少一位 AI，再在房间内发送测试消息验证真实回复。',
    'onboard.step2Desc': '直接通过当前房间发送一句短测试（含 Claude / Codex 真实链路），确认成员都能正常回复。',
    'onboard.sendTest': '发送测试消息验证',
    'onboard.fillTest': '填入输入框',
    'onboard.step3Title': '发第一条消息',
    'onboard.step3Desc': '选一句开场白填入会话输入框，或回到会话后输入自己的任务。',
    'onboard.defaultTestPrompt': '请简短回复一句「已就绪」，确认我们可以开始协作。',
    'verify.runningTitle': '正在验证真实回复（{done}/{total}）',
    'verify.doneTitle': '全部 {total} 位 AI 已成功回复，可以开始协作！',
    'verify.replied': '已回复',
    'verify.running': '回复中…',
    'verify.waiting': '等待回复',
    'verify.failed': '失败',
    'verify.dismiss': '关闭',
  },
  en: {
    'nav.settings': 'Settings',
    'nav.new': '+ New Session',
    'nav.newLabel': 'New Session',
    'nav.sessions': 'Sessions',
    'nav.contacts': 'Contacts',
    'nav.projects': 'Projects & Sessions',
    'nav.allContacts': 'All Contacts',
    'nav.manage': 'Manage',
    'nav.connect': '+ Connect',
    'nav.localUser': 'Local User',
    'nav.cloudLogin': 'Sign in',
    'nav.cloudAccount': 'Account & Sync',
    'nav.update': 'Update',
    'nav.quit': 'Quit AnY',
    'nav.search': 'Search projects, sessions or devices',
    'nav.contactsSearch': 'Search contacts or devices',
    'side.title': 'Session Inspector',
    'side.rename': 'Rename',
    'side.members': 'Members & Permissions',
    'side.wrapup': 'Wrap Up',
    'side.goal': 'Goal',
    'side.edit': 'Edit',
    'side.cancel': 'Cancel',
    'side.claims': 'Active File Locks',
    'side.claimMine': 'Lock File…',
    'side.env': 'Environment',
    'side.ctx': 'Context',
    'side.tabAgents': 'Agents',
    'side.tabBoard': 'Board',
    'side.tabOutput': 'Output',
    'side.tabChanges': 'Changes',
    'mode.discuss': 'Discuss',
    'mode.work': 'Work',
    'composer.model': 'Models',
    'composer.modelField': 'Model',
    'composer.effortField': 'Reasoning effort',
    'composer.ext': 'Extensions',
    'composer.hint': '@ mention · / commands',
    'composer.placeholder': 'Message… (@ mention, / commands)',
    'composer.desktopManaged': 'Managed by desktop app',
    'composer.desktopSkillHint': 'Skills are managed in its host app.',
    'composer.noSkills': 'No matching commands or skills.',
    'composer.loadingSkills': 'Loading agent skills…',
    'composer.sendTo': 'To',
    'composer.allAgents': 'All agents',
    'composer.save': 'Save',
    'composer.openFull': 'Endpoint & details',
    'composer.pending': 'Next turn',
    'composer.busy': 'Locked while busy',
    'settings.title': 'Settings',
    'settings.general': 'General',
    'settings.personal': 'My Devices',
    'settings.network': 'Network & Access',
    'settings.cloud': 'Account & Sync',
    'settings.agents': 'AI Members & Connections',
    'settings.extensions': 'Extensions',
    'settings.about': 'About & Updates',
    'settings.tutorial': 'Getting Started',
    'settings.theme': 'Appearance',
    'settings.themeHint': 'Syncs with cloud',
    'settings.themeSystem': 'System',
    'settings.themeLight': 'Light',
    'settings.themeDark': 'Dark',
    'settings.lang': 'Language',
    'settings.langHint': 'Syncs with cloud',
    'settings.langAuto': 'Auto',
    'settings.langZh': '简体中文',
    'settings.langEn': 'English',
    'ext.skill': 'Skills',
    'ext.plugin': 'Plugins',
    'ext.mcp': 'MCP',
    'ext.refresh': 'Refresh',
    'ext.import': 'Import Local Skill',
    'ext.openFolder': 'Open Folder',
    'ext.hostManaged': 'Managed by host app',
    'ext.defaultOff': 'Off by default',
    'ext.defaultOn': 'On by default',
    'ext.scopeUser': 'User',
    'ext.scopeProject': 'Project',
    'ext.scopeHost': 'Host',
    'onboard.title': 'Start Your First Session',
    'onboard.subtitle': 'Connect AI members and test their replies in this room.',
    'onboard.step1Title': 'Connect AI',
    'onboard.step1Empty': 'No AI members in this room yet. Scan or connect a local CLI or desktop agent.',
    'onboard.step1Ready': '{n} AI member(s) connected:',
    'onboard.addAi': 'Connect AI',
    'onboard.addMoreAi': 'Connect More AI',
    'onboard.manageMembers': 'Manage Room Members',
    'onboard.pickFromContacts': 'Add from Contacts',
    'onboard.step2Title': 'Verify Real Reply',
    'onboard.step2NeedAi': 'Connect at least one AI in Step 1, then send a test message here to verify real replies.',
    'onboard.step2Desc': 'Send a short test message directly through this room (verifies Claude / Codex end-to-end).',
    'onboard.sendTest': 'Send Test & Verify',
    'onboard.fillTest': 'Fill Composer',
    'onboard.step3Title': 'Send First Message',
    'onboard.step3Desc': 'Pick a starter prompt or return to your session to type your own task.',
    'onboard.defaultTestPrompt': 'Please reply briefly with "Ready" to confirm we can start collaborating.',
    'verify.runningTitle': 'Verifying real replies ({done}/{total})',
    'verify.doneTitle': 'All {total} AI(s) replied successfully — ready to collaborate!',
    'verify.replied': 'Replied',
    'verify.running': 'Replying…',
    'verify.waiting': 'Waiting',
    'verify.failed': 'Failed',
    'verify.dismiss': 'Dismiss',
  },
};

function safeStorageGet(key, fallback) {
  try {
    const val = localStorage.getItem(key);
    if (val) return val;
    const legacy = LEGACY_KEYS[key] ? localStorage.getItem(LEGACY_KEYS[key]) : '';
    return legacy || fallback;
  } catch (e) { return fallback; }
}
function safeStorageSet(key, val) {
  try { localStorage.setItem(key, val); } catch (e) {}
}

function resolveLang(pref) {
  if (pref === 'en' || pref === 'zh-CN') return pref;
  const nav = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language.toLowerCase() : 'en';
  return nav.startsWith('zh') ? 'zh-CN' : 'en';
}

function getLangPref() {
  const v = safeStorageGet(LANG_KEY, 'auto');
  return (v === 'zh-CN' || v === 'en' || v === 'auto') ? v : 'auto';
}

function isEn() {
  return resolveLang(getLangPref()) === 'en';
}

function tr(zh, en) {
  return isEn() ? en : zh;
}

function t(key) {
  const lang = resolveLang(getLangPref());
  return (I18N[lang] && I18N[lang][key]) || I18N['zh-CN'][key] || key;
}

function applyDomI18n(container) {
  if (typeof document === 'undefined') return;
  const scope = container || document;
  const en = isEn();
  scope.querySelectorAll('[data-i18n]').forEach(el => {
    el.textContent = t(el.dataset.i18n);
  });
  scope.querySelectorAll('[data-i18n-en]').forEach(el => {
    if (el.dataset.i18nZh === undefined) el.dataset.i18nZh = el.textContent;
    el.textContent = en ? el.dataset.i18nEn : el.dataset.i18nZh;
  });
  scope.querySelectorAll('[data-i18n-placeholder-en]').forEach(el => {
    if (el.dataset.i18nPlaceholderZh === undefined) el.dataset.i18nPlaceholderZh = el.getAttribute('placeholder') || '';
    el.setAttribute('placeholder', en ? el.dataset.i18nPlaceholderEn : el.dataset.i18nPlaceholderZh);
  });
  scope.querySelectorAll('[data-i18n-title-en]').forEach(el => {
    if (el.dataset.i18nTitleZh === undefined) el.dataset.i18nTitleZh = el.getAttribute('title') || '';
    el.setAttribute('title', en ? el.dataset.i18nTitleEn : el.dataset.i18nTitleZh);
  });
  scope.querySelectorAll('[data-i18n-aria-en]').forEach(el => {
    if (el.dataset.i18nAriaZh === undefined) el.dataset.i18nAriaZh = el.getAttribute('aria-label') || '';
    el.setAttribute('aria-label', en ? el.dataset.i18nAriaEn : el.dataset.i18nAriaZh);
  });
}

function getThemePref() {
  const v = safeStorageGet(THEME_KEY, 'light');
  return (v === 'light' || v === 'dark' || v === 'system') ? v : 'light';
}

function applyTheme(pref, persist = true) {
  const value = (pref === 'light' || pref === 'dark') ? pref : 'system';
  if (persist) safeStorageSet(THEME_KEY, value);
  if (typeof document === 'undefined') return value;
  const el = document.documentElement;
  if (value === 'system') delete el.dataset.theme;
  else el.dataset.theme = value;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.content = value === 'system' ? 'light dark' : value;
  document.querySelectorAll('meta[name="theme-color"][data-system-media]').forEach(tag => {
    const theme = tag.dataset.theme;
    tag.media = value === 'system' ? tag.dataset.systemMedia : value === theme ? 'all' : 'not all';
  });
  try {
    const resolvedDark = value === 'dark' || (value === 'system' && typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: dark)').matches);
    const resolvedMode = resolvedDark ? 'dark' : 'light';
    if (root.pywebview?.api?.set_theme) root.pywebview.api.set_theme(resolvedMode);
    if (root.anyDesktop?.syncTheme) root.anyDesktop.syncTheme(resolvedMode);
    else if (root.anyDesktop?.setTheme) root.anyDesktop.setTheme(resolvedMode);
  } catch (e) {}
  return value;
}

function applyLang(pref) {
  const value = (pref === 'zh-CN' || pref === 'en') ? pref : 'auto';
  safeStorageSet(LANG_KEY, value);
  const resolved = resolveLang(value);
  try { root.anyDesktop?.syncLang?.(value); } catch (e) {}
  if (typeof document === 'undefined') return resolved;
  document.documentElement.lang = resolved;
  applyDomI18n(document);
  const search = document.getElementById('navSearch');
  if (search) {
    search.placeholder = t(document.getElementById('navSessions')?.hidden ? 'nav.contactsSearch' : 'nav.search');
    search.setAttribute('aria-label', search.placeholder);
  }
  const taEl = document.getElementById('ta');
  if (taEl) taEl.placeholder = t('composer.placeholder');
  const extBtn = document.getElementById('composerExtBtn');
  if (extBtn) extBtn.textContent = t('composer.ext');
  if (typeof root.syncHarnessUi === 'function') root.syncHarnessUi();
  else if (typeof syncHarnessUi === 'function') syncHarnessUi();
  try {
    if (typeof CustomEvent === 'function' && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('any:lang-changed', { detail: { lang: resolved } }));
    }
  } catch (e) {}
  return resolved;
}

root.anyIsEn = isEn;
root.anyTr = tr;
root.anyT = t;
root.anyApplyI18n = applyDomI18n;
root.anyResolveLang = resolveLang;

export { SIDE_TAB_KEY, applyDomI18n, applyLang, applyTheme, getLangPref, getThemePref, isEn, notifyAlert, notifyConfirm, resolveLang, root, safeStorageGet, safeStorageSet, t, tr };
