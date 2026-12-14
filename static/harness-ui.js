// AnY Harness UI (M2 + M3):
// - Theme (system / light / dark) and Language (auto / zh-CN / en)
// - Composer bar (mode, target-aware model chip + popover, extensions shortcut, / skill menu)
// - Right inspector 3-tab controller (Agents / Board / Output) with inline session tools
// - Global Settings center (General / Agents & Connections / Extensions / About & Updates)
(function (root) {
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
      'nav.cloudAccount': '账号与同步',
      'nav.update': '更新',
      'nav.quit': '退出 AnY',
      'nav.search': '搜索项目或会话',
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
      'composer.hint': '@ 指定成员 · / 命令与技能',
      'composer.placeholder': '有什么新想法？@ 指定成员，/ 命令与技能…',
      'composer.desktopManaged': '由桌面端管理',
      'composer.desktopSkillHint': '为桌面端接入，技能由原软件管理，请在原软件中使用。',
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
      'settings.themeHint': '立即生效。开启云同步后，主题会同步到同账号设备。',
      'settings.themeSystem': '跟随系统',
      'settings.themeLight': '浅色',
      'settings.themeDark': '深色',
      'settings.lang': '界面语言',
      'settings.langHint': '立即生效。开启云同步后，语言会同步到同账号设备。',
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
      'nav.cloudAccount': 'Account & Sync',
      'nav.update': 'Update',
      'nav.quit': 'Quit AnY',
      'nav.search': 'Search projects or sessions',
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
      'composer.hint': '@ mention · / commands & skills',
      'composer.placeholder': 'Type a message… @ to mention, / for commands & skills',
      'composer.desktopManaged': 'Managed by desktop app',
      'composer.desktopSkillHint': 'is connected via desktop MCP. Skills are managed in its host app.',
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
      'settings.themeHint': 'Applies immediately. Syncs across your devices when cloud sync is enabled.',
      'settings.themeSystem': 'System',
      'settings.themeLight': 'Light',
      'settings.themeDark': 'Dark',
      'settings.lang': 'Language',
      'settings.langHint': 'Applies immediately. Syncs across your devices when cloud sync is enabled.',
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
    const nav = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language.toLowerCase() : 'zh-cn';
    return nav.startsWith('en') ? 'en' : 'zh-CN';
  }

  function getLangPref() {
    const v = safeStorageGet(LANG_KEY, 'auto');
    return (v === 'zh-CN' || v === 'en' || v === 'auto') ? v : 'auto';
  }

  function t(key) {
    const lang = resolveLang(getLangPref());
    return (I18N[lang] && I18N[lang][key]) || I18N['zh-CN'][key] || key;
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
      if (root.anyDesktop?.setTheme) root.anyDesktop.setTheme(resolvedMode);
    } catch (e) {}
    return value;
  }

  function applyLang(pref) {
    const value = (pref === 'zh-CN' || pref === 'en') ? pref : 'auto';
    safeStorageSet(LANG_KEY, value);
    const resolved = resolveLang(value);
    if (typeof document === 'undefined') return resolved;
    document.documentElement.lang = resolved;
    document.querySelectorAll('[data-i18n]').forEach(el => {
      el.textContent = t(el.dataset.i18n);
    });
    const search = document.getElementById('navSearch');
    if (search) search.placeholder = t('nav.search');
    const taEl = document.getElementById('ta');
    if (taEl) taEl.placeholder = t('composer.placeholder');
    const extBtn = document.getElementById('composerExtBtn');
    if (extBtn) extBtn.textContent = t('composer.ext');
    if (typeof syncHarnessUi === 'function') syncHarnessUi();
    return resolved;
  }

  // ===== Pure Helpers (Unit-Testable) =====

  function getRoomAiIds(state) {
    const parts = (state && state.participants) || [];
    const ais = (state && state.ais) || {};
    const agents = (state && state.agents) || [];
    const userSet = new Set(agents.filter(a => a && a.kind === 'user').map(a => a.id));
    const ordered = parts.filter(id => !userSet.has(id) && (ais[id] || agents.some(a => a.id === id && a.kind !== 'user')));
    if (ordered.length) return ordered;
    return Object.keys(ais);
  }

  function isDesktopManaged(state, aiId) {
    const exec = state && state.execution && state.execution[aiId];
    const mo = state && state.ais && state.ais[aiId] && state.ais[aiId].model;
    if (exec && exec.endpoint === 'desktop') return true;
    if (mo && (mo.apply_status === 'read_only' || mo.model_supported === false)) return true;
    return false;
  }

  function extractExplicitMentions(text, aiIds) {
    const valid = new Set(aiIds || []);
    const found = [];
    const re = /(^|[\s(（])@([A-Za-z0-9_.-]+)/g;
    let m;
    while ((m = re.exec(String(text || ''))) !== null) {
      const id = m[2];
      if (valid.has(id) && !found.includes(id)) found.push(id);
    }
    return found;
  }

  function composerMention(text, state, clicked) {
    const rawIds = [...new Set([...(state?.participants || []), ...getRoomAiIds(state), '用户', 'user'])];
    const idMap = new Map(rawIds.map(id => [id.toLowerCase() === 'user' ? 'user' : id.toLowerCase(), id.toLowerCase() === 'user' ? '用户' : id]));
    const escaped = rawIds.slice().sort((a, b) => b.length - a.length).map(id => id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const original = String(text || '');
    const pattern = new RegExp('(^|[\\s(（])@(' + escaped.join('|') + ')(?![A-Za-z0-9_])', 'gi');
    const mentions = [];
    let m;
    while ((m = pattern.exec(original)) !== null) {
      const id = idMap.get(m[2].toLowerCase()) || m[2].toLowerCase();
      if (!mentions.includes(id)) mentions.push(id);
    }
    const targetId = clicked ? (idMap.get(String(clicked).toLowerCase()) || String(clicked)) : '';
    if (!targetId) {
      const selected = mentions.length === 1 ? mentions[0] : (mentions[mentions.length - 1] || '');
      return { selected, mentions, count: mentions.length, text: original };
    }
    let nextMentions;
    let nextText;
    if (mentions.includes(targetId)) {
      nextMentions = mentions.filter(id => id !== targetId);
      const targetEsc = targetId.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const removeRe = targetId === '用户'
        ? /(^|[\s(（])@(?:用户|user)(?![A-Za-z0-9_])[ \t]?/gi
        : new RegExp('(^|[\\s(（])@' + targetEsc + '(?![A-Za-z0-9_])[ \\t]?', 'gi');
      nextText = original.replace(removeRe, (full, lead) => lead).replace(/^[ \t]+/, '');
    } else {
      nextMentions = [...mentions, targetId];
      const leadRe = new RegExp('^(?:@(?:' + escaped.join('|') + ')(?![A-Za-z0-9_])[ \\t]*)+', 'i');
      const leadMatch = original.match(leadRe);
      if (leadMatch) {
        const prefix = leadMatch[0].replace(/[ \t]+$/, '');
        const rest = original.slice(leadMatch[0].length);
        nextText = prefix + ' @' + targetId + ' ' + rest;
      } else {
        const body = original.trimStart();
        nextText = '@' + targetId + ' ' + body;
      }
    }
    const selected = nextMentions.length === 1 ? nextMentions[0] : (nextMentions[nextMentions.length - 1] || '');
    return { selected, mentions: nextMentions, count: nextMentions.length, text: nextText };
  }

  function resolveComposerTarget(text, state) {
    const aiIds = getRoomAiIds(state);
    const { mentions } = composerMention(text, state);
    if (mentions.length) {
      const mentionedAis = mentions.filter(id => aiIds.includes(id));
      if (mentionedAis.length === 1) {
        return { mode: 'single', aiId: mentionedAis[0], explicit: true, aiIds: mentionedAis };
      }
      if (mentionedAis.length > 1) {
        return { mode: 'multi', aiIds: mentionedAis, explicit: true, allAiIds: aiIds };
      }
      return { mode: 'multi', aiIds: [], explicit: true, allAiIds: aiIds };
    }
    if (aiIds.length === 1) {
      return { mode: 'single', aiId: aiIds[0], explicit: false, aiIds };
    }
    return { mode: 'multi', aiIds, explicit: false, allAiIds: aiIds };
  }

  function agentDisplayName(state, contacts, id) {
    const list = (state && state.agents) || contacts || [];
    const found = list.find(a => a && a.id === id);
    return (found && found.label) || id;
  }

  function buildModelChipState(text, state, contacts) {
    const target = resolveComposerTarget(text, state);
    if (!state || !state.meeting || !target.aiIds.length) {
      return { disabled: true, label: t('composer.model'), readonly: false, pending: false, target };
    }
    if (target.mode === 'single') {
      const id = target.aiId;
      const name = agentDisplayName(state, contacts, id);
      const x = (state.ais && state.ais[id]) || {};
      const mo = x.model || {};
      const desktop = isDesktopManaged(state, id);
      if (desktop) {
        const reported = mo.observed && mo.observed.model ? mo.observed.model : '';
        const textLabel = reported
          ? name + ' · ' + reported
          : name + ' · ' + t('composer.desktopManaged');
        return { disabled: false, label: textLabel, readonly: true, pending: false, target };
      }
      const concreteLabel = (mo.label && mo.label !== '未获取模型索引')
        ? mo.label
        : (mo.effective_model || mo.default_model || mo.model || (mo.observed && mo.observed.model) || '');
      const modelLabel = concreteLabel || t('composer.model');
      const pending = mo.apply_status === 'pending';
      return {
        disabled: false,
        label: name + ' · ' + modelLabel,
        readonly: false,
        pending,
        target,
      };
    }
    const count = target.aiIds.length;
    return {
      disabled: false,
      label: t('composer.model') + ' (' + count + ')',
      readonly: false,
      pending: target.aiIds.some(id => {
        const mo = state.ais && state.ais[id] && state.ais[id].model;
        return mo && mo.apply_status === 'pending';
      }),
      target,
    };
  }

  function parseSlashQuery(text, cursorPos) {
    const s = String(text || '');
    const pos = typeof cursorPos === 'number' ? cursorPos : s.length;
    const before = s.slice(0, pos);
    const m = before.match(/(^|\s)\/([A-Za-z0-9_.:-]*)$/);
    if (!m) return null;
    const slashStart = pos - m[2].length - 1;
    return { query: m[2].toLowerCase(), start: slashStart, end: pos };
  }

  function filterSlashSkills(text, cursorPos, state, toolsByAi, contacts) {
    const slash = parseSlashQuery(text, cursorPos);
    if (!slash) return null;
    const target = resolveComposerTarget(text, state);
    const q = slash.query;
    const desktopNotes = [];
    const entriesMap = new Map();

    if (target.mode === 'single') {
      const id = target.aiId;
      const name = agentDisplayName(state, contacts, id);
      if (isDesktopManaged(state, id)) {
        return {
          slash,
          target,
          desktopOnly: true,
          notice: '@' + name + ' ' + t('composer.desktopSkillHint'),
          items: [],
          desktopNotes: [],
        };
      }
      const tools = (toolsByAi && toolsByAi[id]) || null;
      const skills = (tools && tools.skills) || [];
      skills.filter(k => k && k.on !== false).forEach(k => {
        const nm = String(k.name || '');
        if (q && !nm.toLowerCase().includes(q) && !String(k.desc || '').toLowerCase().includes(q)) return;
        entriesMap.set(nm, { name: nm, desc: k.desc || '', agentIds: [id], agentLabels: [name] });
      });
      return { slash, target, desktopOnly: false, notice: '', items: [...entriesMap.values()], desktopNotes };
    }

    // Multi-agent / broadcast
    target.aiIds.forEach(id => {
      const name = agentDisplayName(state, contacts, id);
      if (isDesktopManaged(state, id)) {
        desktopNotes.push(name + '：' + t('ext.hostManaged'));
        return;
      }
      const tools = (toolsByAi && toolsByAi[id]) || null;
      const skills = (tools && tools.skills) || [];
      skills.filter(k => k && k.on !== false).forEach(k => {
        const nm = String(k.name || '');
        if (q && !nm.toLowerCase().includes(q) && !String(k.desc || '').toLowerCase().includes(q)) return;
        if (!entriesMap.has(nm)) {
          entriesMap.set(nm, { name: nm, desc: k.desc || '', agentIds: [id], agentLabels: [name] });
        } else {
          const prev = entriesMap.get(nm);
          if (!prev.agentIds.includes(id)) {
            prev.agentIds.push(id);
            prev.agentLabels.push(name);
          }
        }
      });
    });

    return {
      slash,
      target,
      desktopOnly: false,
      notice: desktopNotes.length ? desktopNotes.join(' · ') : '',
      items: [...entriesMap.values()],
      desktopNotes,
    };
  }

  const SLASH_COMMANDS = [
    {
      name: 'compact',
      aliases: ['压缩'],
      argsHint: '[@成员]',
      fillArgs: false,
      desc: '压缩上下文（只记要点；可填 @成员 或 /compact 成员）',
      descEn: 'Compact context (optionally @agent)',
    },
    {
      name: 'skills',
      aliases: ['skill', '技能'],
      argsHint: '[@成员]',
      fillArgs: false,
      desc: '配置本会话技能、MCP 与插件',
      descEn: 'Configure session skills, MCP & plugins',
    },
    {
      name: 'mode',
      aliases: ['模式'],
      argsHint: '[discuss|work]',
      fillArgs: false,
      desc: '切换只读讨论模式或允许改文件的干活模式',
      descEn: 'Switch discuss/work mode (/mode work or discuss)',
    },
    {
      name: 'model',
      aliases: ['模型'],
      argsHint: '[@成员]',
      fillArgs: false,
      desc: '调整当前成员模型与思考强度',
      descEn: 'Choose model and reasoning effort',
    },
    {
      name: 'stop',
      aliases: ['停'],
      argsHint: '[@成员]',
      fillArgs: false,
      desc: '立即打断正在回复或排队的 AI（默认全停）',
      descEn: 'Stop running/queued agent replies',
    },
    {
      name: 'debate',
      aliases: ['论道'],
      argsHint: '[议题]',
      fillArgs: false,
      desc: '发起多轮 AI 轮流论道并总结',
      descEn: 'Start multi-round agent debate',
    },
    {
      name: 'debate-continue',
      aliases: ['继续论道'],
      argsHint: '[补充意见]',
      fillArgs: false,
      desc: '补充意见，继续上一场论道',
      descEn: 'Continue the previous debate with feedback',
    },
    {
      name: 'debate-finish',
      aliases: ['finish', '总结论道'],
      argsHint: '',
      fillArgs: false,
      desc: '结束当前论道并请主持人总结收尾',
      descEn: 'Finish active debate and summarize',
    },
    {
      name: 'wrapup',
      aliases: ['落盘'],
      argsHint: '',
      fillArgs: false,
      desc: '整理会议结论落盘并提交',
      descEn: 'Wrap up session conclusions to docs/git',
    },
    {
      name: 'status',
      aliases: ['状态'],
      argsHint: '',
      fillArgs: false,
      desc: '打开右侧详情查看目录、文件护栏与上下文用量',
      descEn: 'Show workspace, file locks & context details',
    },
    {
      name: 'agents',
      aliases: ['成员'],
      argsHint: '',
      fillArgs: false,
      desc: '管理本场会话成员与权限开关',
      descEn: 'Manage session members and permissions',
    },
    {
      name: 'scan',
      aliases: ['扫描'],
      argsHint: '',
      fillArgs: false,
      desc: '重新扫描本机安装的 CLI 与桌面端 Harness',
      descEn: 'Scan local installed CLI and desktop harnesses',
    },
    {
      name: 'connect',
      aliases: ['接入', '连接'],
      argsHint: '[@成员]',
      fillArgs: false,
      desc: '配置 Agent 接入方式、MCP 与参数设置',
      descEn: 'Configure agent connections and settings',
    },
    {
      name: 'invite',
      aliases: ['邀请'],
      argsHint: '',
      fillArgs: false,
      desc: '新增 AI 成员、手机设备或邀请他人旁听',
      descEn: 'Add agent, device or invite participant',
    },
    {
      name: 'handoff',
      aliases: ['交终端'],
      argsHint: '@成员',
      fillArgs: true,
      desc: '将本机 AI 会话交给原生终端继续操作',
      descEn: 'Hand off native session to terminal',
    },
    {
      name: 'return',
      aliases: ['收回'],
      argsHint: '@成员',
      fillArgs: true,
      desc: '从终端收回已交出的 AI 会话控制权',
      descEn: 'Return session from terminal to room',
    },
    {
      name: 'announce',
      aliases: ['目标', '公告'],
      argsHint: '[内容]',
      fillArgs: false,
      desc: '设置或编辑本场会议的目标公告',
      descEn: 'Set or edit meeting goal/announcement',
    },
    {
      name: 'todo',
      aliases: ['待办'],
      argsHint: '内容',
      fillArgs: true,
      desc: '向当前会话看板新增一条待办（/todo 内容）',
      descEn: 'Add todo item to board (/todo text)',
    },
    {
      name: 'done',
      aliases: ['完成'],
      argsHint: '#编号',
      fillArgs: true,
      desc: '标记看板中的 #编号 待办为已完成',
      descEn: 'Mark board todo #id as done (/done #id)',
    },
    {
      name: 'undo',
      aliases: ['撤回'],
      argsHint: '',
      fillArgs: false,
      desc: '预览并按步撤回最近一次干活文件修改',
      descEn: 'Preview and undo latest edit step',
    },
    {
      name: 'update',
      aliases: ['更新'],
      argsHint: '',
      fillArgs: false,
      desc: '检查并安装 AnY 新版本',
      descEn: 'Check for AnY updates',
    },
    {
      name: 'new',
      aliases: ['新建'],
      argsHint: '',
      fillArgs: false,
      desc: '在当前项目下新建一场会话',
      descEn: 'Create a new session in current project',
    },
    {
      name: 'resume',
      aliases: ['会话列表', '切换'],
      argsHint: '',
      fillArgs: false,
      desc: '切换历史会话或打开项目/回收站管理',
      descEn: 'Browse/switch sessions and trash',
    },
    {
      name: 'project',
      aliases: ['项目'],
      argsHint: '',
      fillArgs: false,
      desc: '新建绑定本地工作目录的项目',
      descEn: 'Create a new workspace project',
    },
    {
      name: 'rename',
      aliases: ['改名'],
      argsHint: '[新标题]',
      fillArgs: false,
      desc: '修改当前会话标题',
      descEn: 'Rename current session',
    },
    {
      name: 'guide',
      aliases: ['tutorial', '教学', '指南'],
      argsHint: '',
      fillArgs: false,
      desc: '打开设置内的使用教学与动态演示中心',
      descEn: 'Open in-app interactive guide & demos in Settings',
    },
    {
      name: 'help',
      aliases: ['帮助'],
      argsHint: '',
      fillArgs: false,
      desc: '查看所有斜杠命令说明与示例',
      descEn: 'Show all slash commands and usage',
    },
    {
      name: 'quit',
      aliases: ['exit', '退出'],
      argsHint: '',
      fillArgs: false,
      desc: '安全退出 AnY 客户端与后台服务',
      descEn: 'Quit AnY client and backend server',
    },
  ];

  const SLASH_COMMAND_MAP = new Map();
  SLASH_COMMANDS.forEach(cmd => {
    SLASH_COMMAND_MAP.set(cmd.name.toLowerCase(), cmd);
    (cmd.aliases || []).forEach(a => SLASH_COMMAND_MAP.set(String(a).toLowerCase(), cmd));
  });
  const MEMBER_ARG_COMMANDS = new Set(['compact', 'skills', 'stop', 'model', 'handoff', 'return', 'connect']);

  function filterSlashCommands(text, cursorPos, state, contacts) {
    const slash = parseSlashQuery(text, cursorPos);
    if (!slash) return null;
    const q = slash.query;
    const target = resolveComposerTarget(text, state);
    const isEn = resolveLang(getLangPref()) === 'en';
    const isCjk = /[\u4e00-\u9fa5]/.test(q);
    const matched = SLASH_COMMANDS.filter(cmd =>
      !q
      || cmd.name.includes(q)
      || (cmd.aliases || []).some(a => a.toLowerCase().includes(q))
      || (isCjk && (cmd.desc.toLowerCase().includes(q) || cmd.descEn.toLowerCase().includes(q)))
    );
    if (q) {
      matched.sort((a, b) => Number(!a.name.startsWith(q)) - Number(!b.name.startsWith(q)));
    }
    const items = matched.map(cmd => ({
      kind: 'command',
      name: cmd.name,
      argsHint: cmd.argsHint || '',
      fillArgs: Boolean(cmd.fillArgs),
      desc: isEn ? cmd.descEn : cmd.desc,
      agentIds: target.mode === 'single' ? [target.aiId] : (target.aiIds || []),
      agentLabels: [],
    }));
    return { slash, target, items };
  }

  function buildSlashMenuModel(text, cursorPos, state, toolsByAi, contacts) {
    const cmdRes = filterSlashCommands(text, cursorPos, state, contacts);
    const skillRes = filterSlashSkills(text, cursorPos, state, toolsByAi, contacts);
    const slash = (cmdRes && cmdRes.slash) || (skillRes && skillRes.slash) || null;
    const target = (cmdRes && cmdRes.target) || (skillRes && skillRes.target) || resolveComposerTarget(text, state);
    const commandItems = (cmdRes && cmdRes.items) || [];
    const skillItems = ((skillRes && skillRes.items) || []).map(item => Object.assign({ kind: 'skill' }, item));
    const ownerIds = [];
    skillItems.forEach(item => {
      (item.agentIds || []).forEach(id => {
        if (!ownerIds.includes(id)) ownerIds.push(id);
      });
    });
    const singleSkillOwnerLabel = ownerIds.length === 1 ? agentDisplayName(state, contacts, ownerIds[0]) : '';
    const showPerSkillOwnerTags = ownerIds.length > 1;
    return {
      slash,
      target,
      desktopOnly: Boolean(skillRes && skillRes.desktopOnly && !commandItems.length),
      notice: (skillRes && skillRes.notice) || '',
      commandItems,
      skillItems,
      singleSkillOwnerLabel,
      showPerSkillOwnerTags,
      items: [...commandItems, ...skillItems],
    };
  }

  function parseComposerSlashCommand(text, state) {
    const s = String(text || '').trim();
    if (s.startsWith('//')) return null;
    const m = s.match(/^((?:@[A-Za-z0-9_.-]+\s+)*)\/([A-Za-z0-9_.\-\u4e00-\u9fa5]+)(?:\s+([\s\S]*))?$/);
    if (!m) return null;
    const spec = SLASH_COMMAND_MAP.get(m[2].toLowerCase());
    if (!spec) return null;
    const aiIds = getRoomAiIds(state);
    const mentions = extractExplicitMentions(s, aiIds);
    const arg = (m[3] || '').trim();
    let targetIds = [];
    let error = '';
    if (MEMBER_ARG_COMMANDS.has(spec.name)) {
      if (arg) {
        const cleanArg = arg.replace(/^@/, '').trim();
        const pool = spec.name === 'connect' && Array.isArray(state && state.agents)
          ? [...new Set([...aiIds, ...state.agents.map(a => a && a.id).filter(Boolean)])]
          : aiIds;
        const matched = pool.find(id => id.toLowerCase() === cleanArg.toLowerCase())
          || pool.find(id => agentDisplayName(state, null, id).toLowerCase() === cleanArg.toLowerCase());
        if (matched) targetIds = [matched];
        else error = '未找到可操作的会话成员：' + arg;
      } else if (mentions.length) {
        targetIds = mentions;
      }
    } else if (mentions.length) {
      targetIds = mentions;
    }
    return {
      command: spec.name,
      targetIds,
      explicitTarget: Boolean((MEMBER_ARG_COMMANDS.has(spec.name) && arg) || mentions.length),
      argText: arg,
      error,
    };
  }

  function applySlashSelection(text, slash, skillItem, target) {
    const before = text.slice(0, slash.start);
    const after = text.slice(slash.end);
    const inserted = '/' + skillItem.name + (after.startsWith(' ') ? '' : ' ');
    let next = before + inserted + after;
    let recipientIds = target.explicit ? (target.mode === 'single' ? [target.aiId] : target.aiIds) : skillItem.agentIds;
    // If user had NOT explicitly @-mentioned anyone and the skill targets a subset of agents, prepend @agent.
    if (!target.explicit && target.mode === 'multi' && skillItem.agentIds && skillItem.agentIds.length === 1) {
      const prefix = '@' + skillItem.agentIds[0] + ' ';
      if (!next.startsWith(prefix)) next = prefix + next;
    }
    return { text: next, recipientIds };
  }

  function classifyExtensionBadges(item) {
    const badges = [];
    const tags = Array.isArray(item && item.tags) ? item.tags : [];
    const scope = item && item.scope;
    const hostManaged = tags.includes('host_managed') || scope === 'host';
    if (scope === 'user') badges.push({ label: t('ext.scopeUser'), tone: '' });
    else if (scope === 'project') badges.push({ label: t('ext.scopeProject'), tone: '' });
    if (hostManaged) {
      badges.push({ label: t('ext.hostManaged'), tone: 'warn' });
    } else if (item && item.default_on === false) {
      badges.push({ label: t('ext.defaultOff'), tone: 'warn' });
    } else if (item && item.default_on === true) {
      badges.push({ label: t('ext.defaultOn'), tone: 'ok' });
    }
    if (tags.includes('hooks')) badges.push({ label: 'hooks', tone: 'warn' });
    if (tags.includes('synced')) badges.push({ label: 'synced', tone: '' });
    if (item && item.plugin_id) badges.push({ label: 'plugin: ' + item.plugin_id, tone: '' });
    return badges;
  }

  function validateImportPayload({ agent_id, scope, project_id, source_path }) {
    const cleanAgent = String(agent_id || '').trim();
    const cleanScope = scope === 'project' ? 'project' : 'user';
    const cleanPath = String(source_path || '').trim();
    if (!cleanAgent) return { ok: false, error: '请选择目标 Agent。' };
    if (!cleanPath) return { ok: false, error: '请填写本地技能文件夹路径。' };
    const payload = { agent_id: cleanAgent, scope: cleanScope, source_path: cleanPath };
    if (cleanScope === 'project') {
      const cleanProj = String(project_id || '').trim();
      if (!cleanProj) return { ok: false, error: '当前没有选中的项目，请改用「个人」范围或先进入项目会话。' };
      payload.project_id = cleanProj;
    }
    return { ok: true, payload };
  }

  function blockedWorkTargets(state, target) {
    if (!state || state.mode !== 'work' || !state.permissions || !target) return [];
    const ids = target.mode === 'single' ? [target.aiId] : (target.aiIds || []);
    return ids.filter(id => state.permissions[id] && state.permissions[id].work === false);
  }

  function buildOnboardingState(state, contacts) {
    if (!state || !state.meeting) {
      return {
        roomAiIds: [],
        roomAis: [],
        availableContactAis: [],
        testPrompt: t('onboard.defaultTestPrompt'),
      };
    }
    const roomAiIds = getRoomAiIds(state);
    const allContacts = Array.isArray(contacts) ? contacts : ((state && state.agents) || []);
    const roomAis = roomAiIds.map(id => {
      const meta = allContacts.find(c => c && c.id === id)
        || ((state && state.agents) || []).find(c => c && c.id === id)
        || {};
      return {
        id,
        label: meta.label || id,
        color: meta.color || '#64748b',
        letter: meta.letter || String(id).slice(0, 1).toUpperCase(),
        enabled: meta.enabled !== false,
      };
    });
    const inRoom = new Set(roomAiIds);
    const availableContactAis = allContacts
      .filter(c => c && c.kind !== 'user' && c.enabled && !inRoom.has(c.id))
      .map(c => ({ id: c.id, label: c.label || c.id }));
    return {
      roomAiIds,
      roomAis,
      availableContactAis,
      testPrompt: t('onboard.defaultTestPrompt'),
    };
  }

  function buildVerificationTrackerState(state, messages, runningIds, tracker) {
    if (!tracker || tracker.dismissed || !state || state.meeting !== tracker.roomId) {
      return { active: false, allReplied: false, repliedCount: 0, totalCount: 0, items: [] };
    }
    const roomSet = new Set(getRoomAiIds(state));
    const targetAiIds = (tracker.targetAiIds || []).filter(id => roomSet.has(id));
    if (!targetAiIds.length) {
      return { active: false, allReplied: false, repliedCount: 0, totalCount: 0, items: [] };
    }
    const baseline = Number.isInteger(tracker.baselineMaxId) ? tracker.baselineMaxId : -1;
    const list = Array.isArray(messages) ? messages : [];
    let recent = list.filter(m => m && !m.recalled && Number(m.id) > baseline);
    if (tracker.prompt) {
      const source = recent.find(m => m.speaker === '你' && m.text === tracker.prompt);
      recent = source ? recent.filter(m => m.source_message === source.id) : [];
    }
    const runningSet = new Set(Array.isArray(runningIds) ? runningIds : []);
    const contacts = (state && state.agents) || [];
    const items = targetAiIds.map(id => {
      const label = agentDisplayName(state, contacts, id);
      const aiState = (state.ais && state.ais[id]) || {};
      const replied = recent.some(m => m.speaker === id);
      if (replied) return { id, label, status: 'replied', detail: '' };
      if (runningSet.has(id) || aiState.busy) return { id, label, status: 'running', detail: '' };
      const sysErr = recent.find(m => m.failure?.ai === id) || (!tracker.prompt && recent.find(m => m.speaker === '系统' && typeof m.text === 'string' && m.text.includes(id) && /失败|超时|错误|error|failed/i.test(m.text)));
      if (aiState.last_error || sysErr) {
        return { id, label, status: 'failed', detail: aiState.last_error || (sysErr && sysErr.text) || '' };
      }
      return { id, label, status: 'waiting', detail: '' };
    });
    const repliedCount = items.filter(i => i.status === 'replied').length;
    return {
      active: true,
      allReplied: repliedCount === items.length,
      repliedCount,
      totalCount: items.length,
      items,
    };
  }

  function parseMentionQuery(text, cursor) {
    const pos = typeof cursor === 'number' ? cursor : String(text || '').length;
    const before = String(text || '').slice(0, pos);
    const m = before.match(/(?:^|[\s(（[【,，。！？：;；])@([\w\u4e00-\u9fa5.-]*)$/);
    if (!m) return null;
    const prefix = m[1] || '';
    const start = pos - prefix.length - 1;
    return { prefix, start, end: pos };
  }

  function buildMentionItems(prefix, state, contacts) {
    const q = String(prefix || '').trim().toLowerCase();
    const parts = Array.isArray(state?.participants) ? state.participants : [];
    const byId = new Map();
    [...(Array.isArray(state?.agents) ? state.agents : []), ...(Array.isArray(contacts) ? contacts : [])].forEach(a => {
      if (a && a.id && !byId.has(a.id)) byId.set(a.id, a);
    });
    const ais = (state && state.ais) || {};
    const running = new Set(Array.isArray(state?.running) ? state.running : []);
    return parts.map(id => {
      const meta = byId.get(id) || { id, label: id, kind: 'ai' };
      const label = meta.label || id;
      const info = ais[id] || {};
      const status = info.approval ? '待确认' : running.has(id) ? '回复中' : info.handed_off ? '终端中' : info.busy ? '排队' : '在线';
      return { kind: 'mention', id, name: id, label, status, role: meta.kind === 'user' ? '成员' : 'AI' };
    }).filter(item => !q || item.id.toLowerCase().includes(q) || item.label.toLowerCase().includes(q));
  }

  const HR_RING_R = 7;
  const HR_RING_C = +(2 * Math.PI * HR_RING_R).toFixed(2);

  function buildHeaderRosterPillModel(id, meta, info, member, execInfo, running) {
    const label = (meta && meta.label) || id;
    const color = (meta && meta.color) || '#888';
    const isWorking = !!(
      (running && (running.has(id) || running.has('compact:' + id)))
      || (info && (info.busy || info.compacting))
    );
    const isRemoteOffline = !!(
      (member && (member.transport === 'desktop' || member.transport === 'member') && member.automatic === false)
      || (execInfo && execInfo.online === false)
    );
    const isDisconnected = !isWorking && (
      isRemoteOffline
      || (meta && meta.enabled === false)
      || (info && info.failure != null)
    );
    const status = isWorking ? 'working' : isDisconnected ? 'disconnected' : 'idle';
    let statusText = '空闲';
    if (info && info.approval) statusText = '待确认';
    else if (info && info.compacting) statusText = '压缩中';
    else if (isWorking) statusText = '工作中';
    else if (isRemoteOffline) statusText = '已断联';
    else if (meta && meta.enabled === false) statusText = '已停用';
    else if (info && info.failure != null) statusText = '调用失败';
    else if (info && info.handed_off) statusText = '终端接管';

    const ctx = (info && info.ctx) || {};
    let ctxRatio = null;
    if (ctx.used > 0 && ctx.window > 0) {
      ctxRatio = Math.max(0, Math.min(1, ctx.used / ctx.window));
    } else if (typeof ctx.ratio === 'number' && ctx.ratio > 0) {
      ctxRatio = Math.max(0, Math.min(1, ctx.ratio));
    }
    const ctxPct = ctxRatio != null ? Math.min(100, Math.round(ctxRatio * 100)) : null;
    const fmtTokens = n => typeof fmtK === 'function'
      ? fmtK(n)
      : (n >= 1e6 ? (n / 1e6).toFixed(n % 1e6 ? 1 : 0) + 'M' : Math.round(n / 1000) + 'k');
    const winSource = String(ctx.window_source || '');
    const winTag = winSource === 'reference' ? '（参考上限）'
      : winSource === 'custom' ? '（自定义上限）' : '';
    let ctxSummary = '暂无数据';
    let ctxDetail = '回过一轮话后显示上下文用量';
    let ctxUnknownWindow = false;
    if (ctx.used > 0 && ctx.window > 0) {
      ctxSummary = ctxPct + '%';
      ctxDetail = fmtTokens(ctx.used) + ' / ' + fmtTokens(ctx.window) + ' tokens' + winTag + (ctx.time ? ' · ' + ctx.time : '');
    } else if (ctxPct != null) {
      ctxSummary = ctxPct + '%';
      ctxDetail = '已用比例 ' + ctxPct + '%' + (ctx.time ? ' · ' + ctx.time : '');
    } else if (ctx.used > 0) {
      ctxSummary = fmtTokens(ctx.used);
      ctxDetail = '已用 ' + fmtTokens(ctx.used) + ' tokens · 上限未知' + (ctx.time ? ' · ' + ctx.time : '');
      ctxUnknownWindow = true;
    }
    const modelLabel = (info && info.model && info.model.label) || '未获取模型索引';
    const endpointLabel = (execInfo && execInfo.label)
      || (member && member.transport === 'desktop' ? '桌面 MCP'
        : member && member.transport === 'member' ? '成员连接端'
        : member && member.transport === 'http' ? 'HTTP 服务'
        : 'CLI 直连');
    return {
      id,
      label,
      color,
      status,
      statusText,
      ctxRatio,
      ctxPct,
      ctxSummary,
      ctxDetail,
      ctxWindowSource: winSource,
      ctxUnknownWindow,
      modelLabel,
      endpointLabel,
      hasApproval: !!(info && info.approval),
      hasFailure: !!(info && info.failure != null),
      isRemoteOffline,
      dashOffset: ctxRatio != null ? +(HR_RING_C * (1 - ctxRatio)).toFixed(2) : HR_RING_C,
    };
  }

  // ===== Export pure API for Node unit tests =====
  const exported = {
    applyTheme,
    applyLang,
    getThemePref,
    getLangPref,
    resolveLang,
    getRoomAiIds,
    isDesktopManaged,
    extractExplicitMentions,
    resolveComposerTarget,
    composerMention,
    parseMentionQuery,
    buildMentionItems,
    buildModelChipState,
    buildHeaderRosterPillModel,
    blockedWorkTargets,
    buildOnboardingState,
    buildVerificationTrackerState,
    parseSlashQuery,
    filterSlashCommands,
    parseComposerSlashCommand,
    buildSlashMenuModel,
    filterSlashSkills,
    applySlashSelection,
    classifyExtensionBadges,
    validateImportPayload,
  };
  root.AnYHarness = exported;
  root.CojamHarness = exported;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exported;
  }

  if (typeof document === 'undefined') return;

  // ===== Live Browser Integration =====
  const toolsCache = new Map(); // key: rid + ':' + aiId -> tools payload
  const toolsRequests = new Map();
  let slashRevision = 0;
  let slashActiveIndex = 0;
  let slashState = null;
  let currentSideTab = safeStorageGet(SIDE_TAB_KEY, 'agents');
  let extensionsCache = null;
  let personalDevicesCache = null;
  let personalDevicesCacheAt = 0;
  let settingsTab = 'general';
  let extSubTab = 'skill';
  let extImportOpen = false;
  let verifyTracker = null;
  let verifySig = '';

  function htmlEsc(v) {
    if (typeof esc === 'function') return esc(v);
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function currentMaxMessageId() {
    if (typeof msgById === 'undefined' || !msgById) return -1;
    let maxId = -1;
    for (const m of Object.values(msgById)) {
      const id = Number(m && m.id) || 0;
      if (id > maxId) maxId = id;
    }
    return maxId;
  }

  function fillComposerText(text, autoSend) {
    const taEl = document.getElementById('ta');
    if (!taEl) return;
    taEl.value = text;
    taEl.dispatchEvent(new Event('input', { bubbles: true }));
    if (autoSend && typeof send === 'function') {
      send();
    } else {
      taEl.focus();
    }
  }

  function renderOnboarding(container) {
    const state = typeof S !== 'undefined' ? S : null;
    const contacts = typeof CONTACTS !== 'undefined' ? CONTACTS : [];
    const model = buildOnboardingState(state, contacts);

    const lang = resolveLang(getLangPref());
    const starters = lang === 'en'
      ? [
          'Summarize the project structure and main entry points',
          'Let us discuss a design plan for a new feature',
          'Help investigate a recent error or failing test',
        ]
      : [
          '先帮我梳理这个项目的目录和核心入口',
          '我想做一个新功能，先一起讨论方案',
          '帮我排查最近的一处报错原因',
        ];
    const card = document.createElement('section');
    card.id = 'roomOnboarding';
    card.className = 'room-onboarding';
    card.setAttribute('aria-label', t('onboard.title'));

    const step1Done = model.roomAis.length > 0;
    const step1Class = step1Done ? 'is-done' : 'is-active';
    const step2Class = !step1Done ? 'is-disabled' : 'is-active';
    const step3Class = !step1Done ? 'is-disabled' : '';

    const step1Desc = step1Done
      ? t('onboard.step1Ready').replace('{n}', String(model.roomAis.length))
      : t('onboard.step1Empty');
    const chipsHtml = step1Done
      ? '<div class="onboard-ai-chips">' + model.roomAis.map(a =>
          '<span class="onboard-ai-chip" style="--c:' + htmlEsc(a.color) + '"><span class="onboard-ai-dot"></span>' + htmlEsc(a.label) + '</span>'
        ).join('') + '</div>'
      : '';
    const step1Actions = step1Done
      ? '<button type="button" data-onboard-action="manage">' + htmlEsc(t('onboard.manageMembers')) + '</button>'
        + '<button type="button" data-onboard-action="connect">' + htmlEsc(t('onboard.addMoreAi')) + '</button>'
      : '<button type="button" class="pri" data-onboard-action="connect">' + htmlEsc(t('onboard.addAi')) + '</button>'
        + (model.availableContactAis.length
          ? '<button type="button" data-onboard-action="manage">' + htmlEsc(t('onboard.pickFromContacts')) + '</button>'
          : '');

    const step2Body = step1Done
      ? '<p>' + htmlEsc(t('onboard.step2Desc')) + '</p>'
        + '<div class="onboard-prompt-preview">' + htmlEsc(model.testPrompt) + '</div>'
        + '<div class="onboard-actions">'
        + '<button type="button" class="pri" data-onboard-action="send-test">' + htmlEsc(t('onboard.sendTest')) + '</button>'
        + '<button type="button" data-onboard-action="fill-test">' + htmlEsc(t('onboard.fillTest')) + '</button>'
        + '</div>'
      : '<p>' + htmlEsc(t('onboard.step2NeedAi')) + '</p>'
        + '<div class="onboard-actions"><button type="button" disabled>' + htmlEsc(t('onboard.sendTest')) + '</button></div>';

    const step3Body = '<p>' + htmlEsc(t('onboard.step3Desc')) + '</p>'
      + '<div class="onboard-starters">' + starters.map((s, idx) =>
        '<button type="button" class="onboard-starter" data-onboard-starter="' + idx + '"' + (step1Done ? '' : ' disabled') + '>' + htmlEsc(s) + '</button>'
      ).join('') + '</div>';

    card.innerHTML =
      '<div class="onboard-head"><h2>' + htmlEsc(t('onboard.title')) + '</h2><p>' + htmlEsc(t('onboard.subtitle')) + '</p></div>'
      + '<div class="onboard-steps">'
      +   '<div class="onboard-step ' + step1Class + '"><span class="onboard-step-num">' + (step1Done ? '✓' : '1') + '</span><div class="onboard-step-body"><h3>' + htmlEsc(t('onboard.step1Title')) + '</h3><p>' + htmlEsc(step1Desc) + '</p>' + chipsHtml + '<div class="onboard-actions">' + step1Actions + '</div></div></div>'
      +   '<div class="onboard-step ' + step2Class + '"><span class="onboard-step-num">2</span><div class="onboard-step-body"><h3>' + htmlEsc(t('onboard.step2Title')) + '</h3>' + step2Body + '</div></div>'
      +   '<div class="onboard-step ' + step3Class + '"><span class="onboard-step-num">3</span><div class="onboard-step-body"><h3>' + htmlEsc(t('onboard.step3Title')) + '</h3>' + step3Body + '</div></div>'
      + '</div>';

    card.onclick = async e => {
      const actionBtn = e.target.closest('[data-onboard-action]');
      if (actionBtn) {
        const act = actionBtn.dataset.onboardAction;
        if (act === 'connect') {
          if (typeof pushModalBack === 'function' && card.closest('#appSettingsModal')) {
            pushModalBack(() => openAppSettings('tutorial'));
          }
          if (typeof startConnectionWizard === 'function') startConnectionWizard('', 'ai');
          else if (typeof openConnection === 'function') openConnection();
        } else if (act === 'manage') {
          if (typeof pushModalBack === 'function' && card.closest('#appSettingsModal')) {
            pushModalBack(() => openAppSettings('tutorial'));
          }
          if (typeof openAgents === 'function') openAgents();
        } else if (act === 'fill-test') {
          hideModal();
          fillComposerText(model.testPrompt, false);
        } else if (act === 'send-test') {
          if (S?.meeting !== state.meeting) return;
          verifyTracker = {
            roomId: state.meeting,
            baselineMaxId: currentMaxMessageId(),
            targetAiIds: model.roomAiIds.slice(),
            prompt: model.testPrompt,
            dismissed: false,
          };
          verifySig = '';
          actionBtn.disabled = true;
          const attempt = verifyTracker;
          const [ok, data] = await post(api('send'), {text:model.testPrompt});
          if (verifyTracker !== attempt || S?.meeting !== state.meeting) return;
          if (!ok) {
            verifyTracker = null;
            actionBtn.disabled = false;
            await notifyAlert(data.error || '发送失败，请重试。', { title: '发送失败' });
          } else {
            if (card.isConnected) hideModal();
            poll();
          }
        }
        return;
      }
      const starterBtn = e.target.closest('[data-onboard-starter]');
      if (starterBtn) {
        const text = starters[Number(starterBtn.dataset.onboardStarter)];
        if (text) { hideModal(); fillComposerText(text, false); }
      }
    };

    container.appendChild(card);
  }

  function syncVerificationBanner() {
    const feedEl = document.getElementById('feed');
    if (!feedEl) return;
    const state = typeof S !== 'undefined' ? S : null;
    if (verifyTracker && (!state || state.meeting !== verifyTracker.roomId)) {
      verifyTracker = null;
    }
    const messages = typeof msgById !== 'undefined' && msgById ? Object.values(msgById) : [];
    const runningIds = (typeof lastRun !== 'undefined' && lastRun && lastRun.running) || [];
    const model = buildVerificationTrackerState(state, messages, runningIds, verifyTracker);
    const existing = document.getElementById('roomVerifyBanner');
    if (!model.active) {
      if (existing) existing.remove();
      verifySig = '';
      return;
    }

    const lang = resolveLang(getLangPref());
    const sig = JSON.stringify({ lang, model });
    if (existing && verifySig === sig) return;
    verifySig = sig;

    const statusLabel = st => st === 'replied' ? t('verify.replied')
      : st === 'running' ? t('verify.running')
      : st === 'failed' ? t('verify.failed')
      : t('verify.waiting');
    const summaryText = (model.allReplied ? t('verify.doneTitle') : t('verify.runningTitle'))
      .replace('{done}', String(model.repliedCount))
      .replace('{total}', String(model.totalCount));

    const banner = existing || document.createElement('div');
    banner.id = 'roomVerifyBanner';
    banner.className = 'room-verify-banner' + (model.allReplied ? ' is-done' : '');
    banner.setAttribute('role', 'status');
    banner.innerHTML =
      '<span class="room-verify-summary">' + htmlEsc(summaryText) + '</span>'
      + '<div class="room-verify-chips">' + model.items.map(item =>
        '<span class="verify-chip is-' + htmlEsc(item.status) + '" title="' + htmlEsc(item.detail || '') + '">'
        + htmlEsc(item.label) + ' · ' + htmlEsc(statusLabel(item.status))
        + '</span>'
      ).join('') + '</div>'
      + '<button type="button" class="room-verify-close">' + htmlEsc(t('verify.dismiss')) + '</button>';

    const closeBtn = banner.querySelector('.room-verify-close');
    if (closeBtn) {
      closeBtn.onclick = () => {
        if (verifyTracker) verifyTracker.dismissed = true;
        banner.remove();
        verifySig = '';
      };
    }

    if (!existing) feedEl.insertBefore(banner, feedEl.firstChild);
  }

  function activeProjectId() {
    if (typeof S !== 'undefined' && S && S.project) return S.project;
    if (typeof ROOMS !== 'undefined' && typeof RID !== 'undefined' && RID) {
      const rm = ROOMS.find(r => r.id === RID);
      if (rm && rm.project) return rm.project;
    }
    return '';
  }

  function isLocalWorkspace() {
    return !(typeof agCat !== 'undefined' && agCat && agCat.local_workspace === false);
  }

  function ensureRoomTools(aiId) {
    const key = RID + ':' + aiId;
    if (toolsCache.has(key)) return toolsCache.get(key);
    if (toolsRequests.has(key)) return toolsRequests.get(key);
    const request = fetch(api('tools') + '?ai=' + encodeURIComponent(aiId), { cache: 'no-store' })
      .then(r => r.ok ? r.json() : null)
      .then(data => {
        if (data && toolsRequests.get(key) === request) toolsCache.set(key, data);
        return data;
      })
      .catch(() => null)
      .finally(() => { if (toolsRequests.get(key) === request) toolsRequests.delete(key); });
    toolsRequests.set(key, request);
    return request;
  }

  let inspectedStep = null;
  let changesPaneSignature = '';

  function drawChangesPane() {
    const pane = document.getElementById('sideChangesPane');
    if (!pane) return;
    const room = S?.meeting;
    if (inspectedStep?.room !== room) inspectedStep = room ? {room, seq:null} : null;
    const rows = (S?.steps || []).slice().reverse();
    if (inspectedStep?.archived && !rows.some(row => row.seq === inspectedStep.seq)) rows.push(inspectedStep.archived);
    const step = rows.find(row => row.seq === inspectedStep?.seq) || rows[0];
    const signature = JSON.stringify([room, rows, step?.seq, S?.steps_undone]);
    if (signature === changesPaneSignature) return;
    changesPaneSignature = signature;
    if (!step) {
      pane.innerHTML = '<p class="hint">这场会话还没有记录到文件改动。</p>';
      return;
    }
    const undone = (S?.steps_undone || []).includes(step.seq);
    pane.innerHTML = '<label class="change-step-label">改动步骤<select data-change-step>' + rows.map(row =>
      '<option value="' + esc(String(row.seq)) + '"' + (row.seq === step.seq ? ' selected' : '') + '>第 ' + esc(String(row.seq)) + ' 步 · ' + esc(row.ai) + ' · ' + esc(row.time || '') + '</option>').join('')
      + '</select></label><div class="change-files">' + step.files.map(file => '<button type="button" data-change-file="' + esc(file.path) + '" aria-pressed="false"><span>' + esc(file.st) + '</span>' + esc(file.path) + '</button>').join('')
      + '</div><div class="change-diff" aria-live="polite">选择文件查看差异。</div>'
      + (undone ? '<p class="hint">这一步已撤回。</p>' : '<button type="button" data-change-undo>预览撤回这一步</button>');
    pane.querySelector('[data-change-step]').onchange = event => openStepChanges(Number(event.target.value));
    const undo = pane.querySelector('[data-change-undo]');
    if (undo) undo.onclick = () => undoStep(step.seq);
    const output = pane.querySelector('.change-diff');
    let diffRequest = null;
    pane.querySelectorAll('[data-change-file]').forEach(button => {
      button.onclick = async () => {
        const request = {};
        diffRequest = request;
        pane.querySelectorAll('[data-change-file]').forEach(file => file.setAttribute('aria-pressed', String(file === button)));
        output.textContent = '正在读取差异…';
        const [ok, data] = await post(api('step/diff'), {step:step.seq, path:button.dataset.changeFile});
        if (room !== S?.meeting || diffRequest !== request || !output.isConnected) return;
        if (!ok || !data.diff) {
          output.textContent = data.reason || data.error || '这份文件没有可显示的差异。';
          return;
        }
        const rawLines = data.diff.split('\n');
        let addCount = 0, delCount = 0;
        const pre = document.createElement('pre');
        pre.tabIndex = 0;
        let lineNum = 0;
        for (const line of rawLines) {
          lineNum += 1;
          const span = document.createElement('span');
          if (line.startsWith('+') && !line.startsWith('+++')) { span.className = 'diff-add'; addCount += 1; }
          else if (line.startsWith('-') && !line.startsWith('---')) { span.className = 'diff-remove'; delCount += 1; }
          const ln = document.createElement('i');
          ln.className = 'diff-ln';
          ln.textContent = String(lineNum).padStart(3, ' ');
          span.appendChild(ln);
          span.appendChild(document.createTextNode(line || '\u00a0'));
          pre.appendChild(span);
        }
        const bar = document.createElement('div');
        bar.className = 'diff-stats';
        bar.innerHTML = '<span><b class="diff-add-n">+' + addCount + '</b> <b class="diff-del-n">-' + delCount + '</b></span><button type="button" class="diff-expand-btn">放大查看</button>';
        bar.querySelector('.diff-expand-btn').onclick = () => {
          if (typeof showModal === 'function') {
            showModal('<h3>' + esc(button.dataset.changeFile) + '（+' + addCount + ' -' + delCount + '）</h3><div class="change-diff change-diff-modal"></div><div class="btns"><button type="button" id="diffModalClose">关闭</button></div>');
            const mount = document.querySelector('.change-diff-modal');
            if (mount) mount.appendChild(pre.cloneNode(true));
            const closeBtn = document.getElementById('diffModalClose');
            if (closeBtn) closeBtn.onclick = hideModal;
          }
        };
        output.replaceChildren(bar, pre);
      };
    });
  }

  async function openStepChanges(seq) {
    const room = S?.meeting;
    if (!room || !Number.isInteger(seq)) return;
    const request = {room, seq, archived:null};
    inspectedStep = request;
    if (!(S.steps || []).some(row => row.seq === seq)) {
      const [ok, data] = await post(api('step/info'), {step:seq});
      if (room !== S?.meeting || inspectedStep !== request) return;
      if (!ok) return await notifyAlert('这一步的改动记录已不可用。', { title: '记录不可用' });
      request.archived = data.step;
    }
    openInspectorTab('changes');
  }

  function attachRoomFeedback(message, element) {
    if (message.step != null) {
      const inspect = document.createElement('button');
      inspect.type = 'button';
      inspect.className = 'inspect-step';
      inspect.textContent = '查看改动';
      inspect.onclick = () => openStepChanges(message.step);
      element.appendChild(inspect);
    }
    if (!message.approval && !message.failure) return;
    element.classList.add('has-room-feedback');
    const controls = document.createElement('div');
    controls.className = 'room-feedback';
    controls.dataset.feedbackId = message.id;
    controls.innerHTML = '<span class="room-feedback-state"></span><div class="room-feedback-actions"></div><p class="room-feedback-error" role="status" hidden></p>';
    element.appendChild(controls);
  }

  let approvalCountdownTimer = 0;

  function updateApprovalCountdowns() {
    const cards = typeof feed !== 'undefined' && feed ? [...feed.querySelectorAll('[data-approval-deadline]')] : [];
    if (!cards.length) {
      if (approvalCountdownTimer) { clearInterval(approvalCountdownTimer); approvalCountdownTimer = 0; }
      return;
    }
    let expired = false;
    const now = Date.now();
    cards.forEach(card => {
      const deadline = Number(card.dataset.approvalDeadline || 0);
      const note = card.querySelector('.room-feedback-state');
      if (!note || !deadline) return;
      const secs = Math.max(0, Math.ceil((deadline - now) / 1000));
      if (secs > 0) {
        note.textContent = '这次操作需要你确认（剩余 ' + secs + ' 秒，超时将自动拒绝）。';
      } else {
        note.textContent = '确认已超时，正在刷新状态…';
        delete card.dataset.approvalDeadline;
        expired = true;
      }
    });
    if (expired) {
      if (typeof loadState === 'function') loadState();
      if (typeof poll === 'function') poll();
    }
  }

  function syncRoomFeedback() {
    const room = S?.meeting;
    if (!room) return;
    let hasActiveApproval = false;
    feed.querySelectorAll('[data-feedback-id]').forEach(card => {
      const id = Number(card.dataset.feedbackId), message = msgById[id];
      if (!message) return;
      const approval = message.approval;
      const failure = message.failure;
      const agent = S.ais?.[(approval || failure).ai];
      const active = approval ? agent?.approval?.id === approval.id : agent?.failure === id && !agent.busy && failure.retryable;
      if (approval && active) {
        hasActiveApproval = true;
        const liveApproval = agent?.approval || approval;
        let deadline = 0;
        if (typeof liveApproval.remaining === 'number' && Number.isFinite(liveApproval.remaining)) {
          deadline = Date.now() + Math.max(0, liveApproval.remaining) * 1000;
        } else if (typeof liveApproval.expires_at === 'number' && Number.isFinite(liveApproval.expires_at)) {
          deadline = liveApproval.expires_at * 1000;
        }
        if (deadline) card.dataset.approvalDeadline = String(deadline);
      } else {
        delete card.dataset.approvalDeadline;
      }
      const signature = JSON.stringify([active, S.mode, S.running, S.queued, S.steps_undone, (S.claims || []).map(claim => claim.key)]);
      if (card.dataset.state === signature) return;
      card.dataset.state = signature;
      card.closest('.msg').classList.toggle('awaiting-confirmation', Boolean(approval && active));
      card.closest('.msg').classList.toggle('execution-failed', Boolean(failure));
      const note = card.querySelector('.room-feedback-state');
      const actions = card.querySelector('.room-feedback-actions');
      const error = card.querySelector('.room-feedback-error');
      actions.replaceChildren();
      error.hidden = true;
      let submitting = false;
      function addAction(label, url, payload, confirmText) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.onclick = async () => {
          if (submitting) return;
          if (confirmText && !await notifyConfirm(confirmText, { title: '请确认', confirmText: '继续', cancelText: '取消' })) return;
          submitting = true;
          actions.querySelectorAll('button').forEach(action => { action.disabled = true; });
          error.hidden = true;
          const [ok, data] = await post(api(url), payload);
          if (room !== S?.meeting || !card.isConnected) return;
          if (!ok) {
            submitting = false;
            error.textContent = data.error || '操作失败，请重试。';
            error.hidden = false;
            actions.querySelectorAll('button').forEach(action => { action.disabled = false; });
          } else {
            delete card.dataset.approvalDeadline;
            actions.replaceChildren();
            note.textContent = approval ? '确认已提交。' : '已安排重试。';
            poll();
          }
        };
        actions.appendChild(button);
      }
      if (approval) {
        if (active) {
          const dl = Number(card.dataset.approvalDeadline || 0);
          const secs = dl ? Math.max(0, Math.ceil((dl - Date.now()) / 1000)) : 0;
          note.textContent = secs > 0
            ? '这次操作需要你确认（剩余 ' + secs + ' 秒，超时将自动拒绝）。'
            : '这次操作需要你确认。';
          addAction('仅允许这次', 'turn/approval', {id:approval.id, decision:'allow'});
          addAction('拒绝', 'turn/approval', {id:approval.id, decision:'deny'});
        } else {
          note.textContent = '确认已结束。';
        }
        return;
      }
      note.textContent = failure.changes === 'recorded' ? '这一步有已记录的文件改动。'
        : failure.changes === 'unknown' ? '这一步的改动无法确认，请先检查工作区。' : '这一步在讨论模式下失败。';
      if (failure.step != null) {
        const inspect = document.createElement('button');
        inspect.type = 'button';
        inspect.textContent = '查看改动';
        inspect.onclick = () => openStepChanges(failure.step);
        actions.appendChild(inspect);
      }
      if (!active) return;
      addAction(failure.mode === 'work' ? '保留现状并重试' : '重试', 'turn/retry', {id, action:'continue'},
        failure.changes === 'unknown' ? '这一步可能已修改文件。确认按当前工作区状态重试？' : '');
      if (failure.undo_possible) {
        post(api('turn/retry/preview'), {id}).then(([ok, data]) => {
          if (submitting || room !== S?.meeting || !card.isConnected || card.dataset.state !== signature) return;
          if (ok) addAction('撤回后重试', 'turn/retry', {id, action:'undo'}, '撤回这一步的 ' + data.plan.items.length + ' 个文件改动后重试？');
        });
      }
    });
    if (hasActiveApproval) {
      updateApprovalCountdowns();
      if (!approvalCountdownTimer && typeof setInterval === 'function') {
        approvalCountdownTimer = setInterval(updateApprovalCountdowns, 1000);
        if (approvalCountdownTimer && typeof approvalCountdownTimer.unref === 'function') approvalCountdownTimer.unref();
      }
    } else if (approvalCountdownTimer) {
      clearInterval(approvalCountdownTimer);
      approvalCountdownTimer = 0;
    }
  }

  // ---- Right Inspector ----
  function setSideTab(tab) {
    const valid = ['agents', 'board', 'output', 'changes'].includes(tab) ? tab : 'agents';
    currentSideTab = valid;
    safeStorageSet(SIDE_TAB_KEY, valid);
    const side = document.getElementById('side');
    if (!side) return;
    side.querySelectorAll('[data-side-tab]').forEach(btn => {
      btn.setAttribute('aria-selected', String(btn.dataset.sideTab === valid));
    });
    side.querySelectorAll('[data-side-group]').forEach(el => {
      el.hidden = el.dataset.sideGroup !== valid;
    });
    if (valid === 'agents') drawSideAgentsPane();
    if (valid === 'changes') drawChangesPane();
  }

  function openInspectorTab(tab) {
    setSideTab(tab);
    if (typeof setMeetingSide === 'function') setMeetingSide(true);
    const btn = document.getElementById('sideToggleBtn');
    if (btn) btn.setAttribute('aria-expanded', 'true');
  }

  function drawSideAgentsPane() {
    const pane = document.getElementById('sideAgentsPane');
    if (!pane) return;
    const state = typeof S !== 'undefined' ? S : null;
    const contacts = typeof CONTACTS !== 'undefined' ? CONTACTS : [];
    const aiIds = getRoomAiIds(state);
    if (!state || !state.meeting || !aiIds.length) {
      pane.innerHTML = '<p class="hint">当前会话还没有 AI 成员。可在会话管理中邀请成员。</p>';
      return;
    }
    pane.innerHTML = aiIds.map(id => {
      const x = (state.ais && state.ais[id]) || {};
      const mo = x.model || {};
      const desktop = isDesktopManaged(state, id);
      const name = agentDisplayName(state, contacts, id);
      const color = typeof agentColor === 'function' ? agentColor(id) : '#888';
      const legacyDirect = state.agents?.some(agent => agent.id === id && typeof isLegacyDirectContact === 'function' && isLegacyDirectContact(agent));
      const endpointLabel = legacyDirect ? '已停用' : desktop ? t('composer.desktopManaged') : ((state.execution && state.execution[id] && state.execution[id].endpoint) || 'CLI').toUpperCase();
      const modelDesc = legacyDirect
        ? 'API Key 直连已停用'
        : desktop
          ? (mo.observed && mo.observed.model ? '实际回报：' + mo.observed.model : t('composer.desktopManaged'))
          : ((mo.label && mo.label !== '未获取模型索引') ? mo.label : inheritModelText(mo));
      const ctxDesc = typeof ctxTitle === 'function' ? ctxTitle(x) : '';
      const permBlocked = state.mode === 'work' && state.permissions && state.permissions[id] && state.permissions[id].work === false;
      const [activity, activityClass] = x.approval ? ['等你确认', 'is-approval']
        : x.busy ? ['运行中', 'is-running'] : x.failure != null ? ['执行失败', 'is-failed'] : [];
      return '<div class="side-agent-card" data-side-agent="' + esc(id) + '">'
        + '<div class="side-agent-head"><span class="side-agent-dot" style="--c:' + esc(color) + '"></span>'
        + '<span class="side-agent-name">' + esc(name) + '</span>'
        + '<span class="side-agent-badge' + (desktop ? ' desktop' : '') + '">' + esc(endpointLabel) + '</span></div>'
        + (activity ? '<p class="side-agent-meta side-agent-activity ' + activityClass + '">' + esc(activity) + '</p>' : '')
        + (permBlocked ? '<p class="side-agent-meta" style="color:var(--work)">当前会议已切到干活模式，但此成员未开启「允许干活」权限，仍将只读。</p>' : '')
        + '<p class="side-agent-meta">' + esc(modelDesc) + (legacyDirect ? '<br>仅保留历史数据，不能再参与讨论' : ctxDesc ? '<br>' + esc(ctxDesc) : '') + '</p>'
        + '<div class="side-agent-actions">'
        + (permBlocked ? '<button type="button" data-open-perms="' + esc(id) + '">开启允许干活</button>' : '')
        + '<button type="button" data-open-ai="' + esc(id) + '">模型与执行端</button>'
        + '</div></div>';
    }).join('');
  }

  // 具体生效的模型 / 强度文案：直接显示实际生效值，不再用「跟随接入设置」占位
  function inheritModelText(mo) {
    const v = (mo && (mo.model || mo.effective_model || mo.default_model || (mo.observed && mo.observed.model) || (mo.models && mo.models[0]))) || '';
    if (!v) return '未获取模型索引';
    return typeof modelOptionLabel === 'function' ? modelOptionLabel(mo, v) : v;
  }
  function inheritEffortText(mo) {
    const e = (mo && (mo.effort || mo.effective_effort || mo.default_effort || (mo.observed && mo.observed.effort))) || '';
    return e ? (EFFORT_LABELS[e] || e) : '';
  }

  // ---- Composer Bar + Model Popover ----
  function syncComposerBar() {
    const state = typeof S !== 'undefined' ? S : null;
    const contacts = typeof CONTACTS !== 'undefined' ? CONTACTS : [];
    const taEl = document.getElementById('ta');
    const modeBtn = document.getElementById('composerModeBtn');
    const modelBtn = document.getElementById('composerModelBtn');
    const extBtn = document.getElementById('composerExtBtn');
    const targetHint = document.getElementById('composerTargetHint');
    const has = !!(state && state.meeting);
    const work = !!(has && state.mode === 'work');

    const modeTag = document.getElementById('modeTag');
    if (modeTag) modeTag.textContent = work ? t('mode.work') : '';

    if (modeBtn) {
      const debateState = state && state.debate && state.debate.status;
      const busy = has && Boolean((state.running || []).length || state.queued || debateState === 'running' || debateState === 'summarizing');
      modeBtn.disabled = !has || busy || (typeof modeSwitching !== 'undefined' && modeSwitching);
      modeBtn.classList.toggle('work', work);
      modeBtn.textContent = work ? t('mode.work') : t('mode.discuss');
      const restricted = work ? (state.participants || []).filter(id=>state.ais?.[id]&&state.permissions?.[id]?.work===false) : [];
      modeBtn.title = restricted.length ? '仅只读：' + restricted.map(id=>agentDisplayName(state,contacts,id)).join('、') : '切换讨论 / 干活模式';
    }
    if (extBtn) {
      extBtn.disabled = !has;
      extBtn.textContent = t('composer.ext');
    }
    if (modelBtn) {
      const { mentions } = composerMention(taEl ? taEl.value : '', state);
      document.getElementById('quick')?.querySelectorAll?.('[data-mention]').forEach(button => {
        button.setAttribute('aria-pressed', String(mentions.includes(button.dataset.mention)));
      });
      const chip = buildModelChipState(taEl ? taEl.value : '', state, contacts);
      modelBtn.disabled = chip.disabled;
      if (chip.disabled) {
        if (!has) modelBtn.title = '请先新建或打开一个会话';
        else if (!getRoomAiIds(state).length) modelBtn.title = '当前会话暂无 AI 成员，请先在「成员与权限」中邀请 AI';
        else modelBtn.title = '当前仅 @ 人类成员，无需切换 AI 模型';
      } else {
        modelBtn.title = '查看或切换当前会话模型';
      }
      modelBtn.classList.toggle('readonly', chip.readonly);
      modelBtn.classList.toggle('pending', chip.pending);
      modelBtn.innerHTML = (chip.pending ? '<span class="chip-dot" title="' + esc(t('composer.pending')) + '"></span>' : '')
        + '<span class="chip-text">' + esc(chip.label) + '</span>';
      if (targetHint) {
        const blocked = blockedWorkTargets(state, chip.target);
        if (!has || !chip.target.aiIds.length) {
          targetHint.innerHTML = '';
        } else if (blocked.length) {
          const bNames = blocked.map(id => agentDisplayName(state, contacts, id)).join('、');
          targetHint.innerHTML = '<button type="button" data-composer-perms style="border:0;background:none;padding:0;color:var(--work);font:inherit;cursor:pointer" title="点击打开成员与权限设置">'
            + esc(bNames) + ' 仅只读（点此开启允许干活）</button>';
        } else if (chip.target.explicit) {
          const names = (chip.target.mode === 'single' ? [chip.target.aiId] : chip.target.aiIds)
            .map(id => '@' + agentDisplayName(state, contacts, id));
          targetHint.textContent = t('composer.sendTo') + ' ' + names.join(' ');
        } else {
          targetHint.textContent = '';
        }
      }
    }
  }

  function closeComposerPopover() {
    const pop = document.getElementById('composerPopover');
    const btn = document.getElementById('composerModelBtn');
    if (pop) pop.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function renderComposerModelPopover() {
    const pop = document.getElementById('composerPopover');
    const btn = document.getElementById('composerModelBtn');
    const taEl = document.getElementById('ta');
    if (!pop || !S || !S.meeting) return;
    const target = resolveComposerTarget(taEl ? taEl.value : '', S);
    const list = target.mode === 'single' ? [target.aiId] : target.aiIds;
    if (!list.length) return;

    const rows = list.map(id => {
      const x = (S.ais && S.ais[id]) || {};
      const mo = x.model || {};
      const desktop = isDesktopManaged(S, id);
      const name = agentDisplayName(S, CONTACTS, id);
      const busy = !!(x.busy || (S.running || []).includes(id) || (S.running || []).includes('compact:' + id));
      if (desktop) {
        const reported = mo.observed && mo.observed.model ? mo.observed.model : t('composer.desktopManaged');
        return '<div class="pop-agent-row" data-pop-ai="' + esc(id) + '">'
          + '<div class="pop-agent-top"><b>' + esc(name) + '</b><span class="pop-agent-status">' + esc(t('composer.desktopManaged')) + '</span></div>'
          + '<div class="pop-agent-foot"><span>' + esc(reported) + '</span>'
          + '<button type="button" data-pop-open="' + esc(id) + '">' + esc(t('composer.openFull')) + '</button></div></div>';
      }
      const rawModels = Array.isArray(mo.models) ? mo.models : [];
      const curModel = mo.model || mo.effective_model || mo.default_model || (mo.observed && mo.observed.model) || rawModels[0] || '';
      const models = (curModel && !rawModels.includes(curModel)) ? [curModel, ...rawModels] : rawModels;
      const efforts = typeof modelEfforts === 'function' ? modelEfforts(mo, curModel) : (mo.efforts || []);
      const rawEffort = mo.effort || mo.effective_effort || mo.default_effort || (mo.observed && mo.observed.effort) || '';
      const curEffort = efforts.includes(rawEffort) ? rawEffort : (efforts.includes('medium') ? 'medium' : (efforts[0] || ''));
      const statusText = busy ? t('composer.busy') : (mo.apply_status === 'pending' ? t('composer.pending') : ((mo.label && mo.label !== '未获取模型索引') ? mo.label : ''));
      const modelOptions = models.length
        ? models.map(v => '<option value="' + esc(v) + '"' + (v === curModel ? ' selected' : '') + '>' + esc(modelOptionLabel(mo, v)) + '</option>').join('')
        : '<option value="" disabled selected>未获取到模型索引（点刷新）</option>';
      const effortOptions = efforts.length
        ? '<label class="pop-agent-field"><span>' + esc(t('composer.effortField')) + '</span><select data-pop-effort="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>'
          + efforts.map(e => '<option value="' + esc(e) + '"' + (e === curEffort ? ' selected' : '') + '>' + esc((EFFORT_LABELS[e] || e)) + '</option>').join('') + '</select></label>'
        : '';
      return '<div class="pop-agent-row" data-pop-ai="' + esc(id) + '">'
        + '<div class="pop-agent-top"><b>' + esc(name) + '</b><span class="pop-agent-status">' + esc(statusText) + '</span></div>'
        + '<div class="pop-agent-controls"><label class="pop-agent-field"><span>' + esc(t('composer.modelField')) + '</span><select data-pop-model="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + modelOptions + '</select></label>' + effortOptions + '</div>'
        + '<div class="pop-agent-foot"><button type="button" data-pop-refresh="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>刷新索引</button><button type="button" data-pop-open="' + esc(id) + '">' + esc(t('composer.openFull')) + '</button>'
        + '<button type="button" class="pri" data-pop-save="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + esc(t('composer.save')) + '</button></div></div>';
    }).join('');

    pop.innerHTML = '<div class="composer-popover-head"><strong>' + esc(t('composer.model')) + '</strong><button type="button" id="popCloseBtn" aria-label="关闭">&times;</button></div>' + rows;
    pop.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const closeBtn = document.getElementById('popCloseBtn');
    if (closeBtn) closeBtn.onclick = closeComposerPopover;
  }

  // ---- Slash Skill & Command Autocomplete ----
  function invalidateRoomTools(rid, aiId) {
    if (!rid) return;
    for (const cache of [toolsCache, toolsRequests]) {
      if (aiId) cache.delete(rid + ':' + aiId);
      else for (const key of cache.keys()) if (key.startsWith(rid + ':')) cache.delete(key);
    }
  }

  function isToolConfigurable(aiId) {
    if (!S || !aiId || isDesktopManaged(S, aiId)) return false;
    const spec = (typeof agentMeta === 'function' ? agentMeta(aiId) : null) || {};
    const x = (S.ais && S.ais[aiId]) || {};
    return ['claude', 'codex'].includes(spec.driver) || Boolean(x.caps && x.caps.tools);
  }

  function openSlashSkillsModal(preferredAi) {
    if (!S || !S.meeting) { openAppSettings('extensions'); return; }
    const aiIds = getRoomAiIds(S);
    const configurable = aiIds.filter(isToolConfigurable);
    const desktopIds = aiIds.filter(id => isDesktopManaged(S, id));
    const activeAi = (preferredAi && configurable.includes(preferredAi)) ? preferredAi : (configurable[0] || '');
    const canBack = typeof hasModalBack === 'function' && hasModalBack();
    let html = '<div id="slashSkillsModal">'
      + (canBack ? '<div class="connection-heading"><button type="button" class="modal-back" id="skillsBackBtn">← 返回</button><h3>技能与工具配置（当前会话）</h3><button type="button" id="skillsHeaderClose" aria-label="关闭">×</button></div>' : '<h3>技能与工具配置（当前会话）</h3>');
    if (preferredAi && isDesktopManaged(S, preferredAi)) {
      html += '<p class="hint">' + esc(agentDisplayName(S, CONTACTS, preferredAi)) + ' 为桌面端接入，技能与扩展由原软件管理，请在原软件中使用。</p>';
    }
    if (configurable.length > 1) {
      html += '<div class="ext-subtabs" role="tablist" style="margin-bottom:10px">'
        + configurable.map(id => '<button type="button" role="tab" data-skills-ai="' + esc(id) + '" aria-selected="' + String(id === activeAi) + '">' + esc(agentDisplayName(S, CONTACTS, id)) + '</button>').join('')
        + '</div>';
    }
    if (activeAi) {
      html += '<div id="toolsBox"><div class="hint">读取中…</div></div>';
    } else {
      html += '<p class="hint">' + (desktopIds.length ? '当前会话的成员均为桌面端管理，请在原软件中管理技能与工具。' : '当前会话没有可配置的 Agent 成员。') + '</p>';
    }
    html += '<div class="btns" style="margin-top:14px"><button type="button" id="skillsOpenExt">全局扩展与导入</button><button type="button" id="skillsCloseBtn">关闭</button></div></div>';
    showModal(html);
    const backBtn = canBack && document.getElementById('skillsBackBtn');
    if (backBtn) backBtn.onclick = () => popModalBack();
    const headerClose = document.getElementById('skillsHeaderClose');
    if (headerClose) headerClose.onclick = hideModal;
    const closeBtn = document.getElementById('skillsCloseBtn');
    if (closeBtn) closeBtn.onclick = hideModal;
    const extBtn = document.getElementById('skillsOpenExt');
    if (extBtn) extBtn.onclick = () => {
      if (typeof pushModalBack === 'function') pushModalBack(() => openSlashSkillsModal(activeAi));
      openAppSettings('extensions');
    };
    mbox.querySelectorAll('[data-skills-ai]').forEach(btn => {
      btn.onclick = () => openSlashSkillsModal(btn.dataset.skillsAi);
    });
    if (activeAi && typeof loadTools === 'function') {
      loadTools(activeAi, (S.ais && S.ais[activeAi]) || {}, () => openSlashSkillsModal(activeAi));
    }
  }

  async function executeSlashCompact(targetIds, explicitTarget) {
    if (!S || !S.meeting || !RID) return false;
    const aiIds = getRoomAiIds(S);
    const ids = targetIds && targetIds.length ? targetIds : aiIds;
    if (explicitTarget) {
      for (const id of ids) {
        const name = agentDisplayName(S, CONTACTS, id);
        const x = (S.ais && S.ais[id]) || {};
        if (isDesktopManaged(S, id)) {
          await notifyAlert(name + ' 当前不由 CLI 执行，请在当前执行端压缩。', { title: '无法压缩' });
          return false;
        }
        if (x.handed_off) {
          await notifyAlert(name + ' 在终端里，收回来再压。', { title: '无法压缩' });
          return false;
        }
        if (x.compacting) {
          await notifyAlert(name + ' 正在压缩中。', { title: '正在压缩' });
          return false;
        }
        if (x.can_compact === false) {
          await notifyAlert(name + ' 还没建会话，或暂无可压缩的新记录。', { title: '暂无可压缩内容' });
          return false;
        }
      }
      for (const id of ids) {
        const [ok, j] = await post(api('compact'), { ai: id });
        if (!ok) { await notifyAlert((j && j.error) || '压缩失败', { title: '压缩失败' }); return false; }
      }
    } else {
      const compressible = ids.filter(id => {
        const x = (S.ais && S.ais[id]) || {};
        return !isDesktopManaged(S, id) && !x.handed_off && !x.compacting && x.can_compact !== false;
      });
      if (!compressible.length) {
        await notifyAlert('当前没有可压缩的成员（可能尚未建立会话、无可压缩新记录或由桌面端管理）。', { title: '无法压缩' });
        return false;
      }
      if (compressible.length === aiIds.length) {
        const [ok, j] = await post(api('compact'), {});
        if (!ok) { await notifyAlert((j && j.error) || '压缩失败', { title: '压缩失败' }); return false; }
      } else {
        for (const id of compressible) {
          const [ok, j] = await post(api('compact'), { ai: id });
          if (!ok) { await notifyAlert((j && j.error) || '压缩失败', { title: '压缩失败' }); return false; }
        }
      }
    }
    await loadState();
    if (typeof poll === 'function') poll();
    return true;
  }

  function showSlashHelpModal() {
    if (typeof showModal !== 'function') return;
    const rows = SLASH_COMMANDS.map(cmd =>
      '<tr><td><code>/' + esc(cmd.name) + (cmd.argsHint ? ' ' + esc(cmd.argsHint) : '') + '</code></td><td>' + esc(cmd.desc) + '</td></tr>'
    ).join('');
    showModal(
      '<div id="slashHelpModal">'
      + '<div class="connection-heading"><h3>全部内置命令</h3><button type="button" id="slashHelpClose" aria-label="关闭">×</button></div>'
      + '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px">'
      + '<p class="hint" style="margin:0;flex:1 1 260px">在输入框输入 <code>/</code> 可同时检索内置命令与各 Agent 技能；发送以斜杠开头的普通文字可用 <code>//</code> 开头。</p>'
      + '<button type="button" class="pri" id="slashHelpOpenGuide">使用教学与动态演示</button>'
      + '</div>'
      + '<div style="max-height:55vh;overflow:auto"><table class="slash-help-table"><tbody>' + rows + '</tbody></table></div>'
      + '</div>'
    );
    const closeBtn = document.getElementById('slashHelpClose');
    if (closeBtn && typeof hideModal === 'function') closeBtn.onclick = hideModal;
    const guideBtn = document.getElementById('slashHelpOpenGuide');
    if (guideBtn) guideBtn.onclick = () => openAppSettings('tutorial');
  }

  async function executeSlashCommand(command, targetIds, explicitTarget, argText = '') {
    closeSlashMenu();
    const targetId = targetIds && targetIds[0] ? targetIds[0] : '';
    switch (command) {
      case 'skills':
        openSlashSkillsModal(targetId);
        return true;
      case 'compact':
        return await executeSlashCompact(targetIds || [], explicitTarget);
      case 'mode': {
        const arg = String(argText || '').trim().toLowerCase();
        if (!arg) return await toggleMode();
        const want = (arg === 'work' || arg === '干活') ? 'work' : ((arg === 'discuss' || arg === '讨论') ? 'discuss' : '');
        if (!want) { await notifyAlert('用法：/mode discuss 或 /mode work', { title: '命令用法' }); return false; }
        return await toggleMode(want);
      }
      case 'model':
        if (targetId && typeof openAi === 'function') openAi(targetId);
        else document.getElementById('composerModelBtn')?.click();
        return true;
      case 'stop':
        if (typeof stopAi === 'function') await stopAi(targetId);
        return true;
      case 'debate': {
        const btn = document.getElementById('debateBtn');
        if (btn) btn.click();
        if (argText) {
          setTimeout(() => {
            const topicEl = document.querySelector('#debateForm [name="topic"]');
            if (topicEl && !topicEl.value) topicEl.value = argText;
          }, 0);
        }
        return true;
      }
      case 'debate-continue': {
        if (typeof canContinueDebate !== 'function' || !canContinueDebate()) {
          await notifyAlert('当前没有可继续的论道。', { title: '无法继续论道' });
          return false;
        }
        openDebateContinue();
        const feedback = document.querySelector('#debateContinueForm [name="feedback"]');
        if (!feedback) return false;
        feedback.value = argText;
        return true;
      }
      case 'debate-finish': {
        const [ok, j] = await post(api('debate/finish'), {});
        if (!ok) { await notifyAlert((j && j.error) || '当前没有可结束的论道', { title: '操作失败' }); return false; }
        if (S && j && j.debate) S.debate = j.debate;
        if (typeof drawDebate === 'function') drawDebate();
        if (typeof poll === 'function') poll();
        return true;
      }
      case 'wrapup':
        document.getElementById('bWrap')?.click();
        return true;
      case 'status':
        if (typeof setMeetingSide === 'function') setMeetingSide(true);
        else document.getElementById('sideToggleBtn')?.click();
        return true;
      case 'agents':
        if (typeof openAgents === 'function') await openAgents();
        else document.getElementById('bAgents')?.click();
        return true;
      case 'scan':
        if (typeof openDiscoveryModal === 'function') await openDiscoveryModal(true);
        return true;
      case 'connect':
        if (targetId && typeof openAi === 'function' && S && S.ais && S.ais[targetId]) openAi(targetId);
        else if (targetId && typeof openAgentSettings === 'function') await openAgentSettings(targetId);
        else if (typeof openAgentManager === 'function') await openAgentManager();
        return true;
      case 'invite':
        if (typeof openConnection === 'function') openConnection();
        else document.getElementById('bAdd')?.click();
        return true;
      case 'handoff':
      case 'return': {
        let ai = targetId;
        if (!ai && S && S.ais) {
          const candidates = Object.keys(S.ais).filter(id => command === 'return' ? S.ais[id].handed_off : !S.ais[id].handed_off);
          if (candidates.length === 1) ai = candidates[0];
        }
        if (!ai) { await notifyAlert('请指定要操作的 @成员，例如：/' + command + ' claude', { title: '缺少成员' }); return false; }
        const [ok, j] = await post(api('handoff'), { ai, on: command === 'handoff' });
        if (!ok) { await notifyAlert((j && j.error) || '操作失败', { title: '操作失败' }); return false; }
        await loadState();
        if (typeof poll === 'function') poll();
        if (command === 'handoff' && typeof openAi === 'function') openAi(ai);
        return true;
      }
      case 'announce':
        if (argText) {
          const [ok, j] = await post(api('announcement'), { text: argText });
          if (!ok) { await notifyAlert((j && j.error) || '公告保存失败', { title: '保存失败' }); return false; }
          await loadState();
          if (typeof poll === 'function') poll();
        } else {
          document.getElementById('annBtn')?.click();
        }
        return true;
      case 'todo':
        if (!argText) {
          const ann = document.getElementById('ann');
          if (ann) ann.classList.add('open');
          document.getElementById('bText')?.focus();
          return false;
        }
        if (typeof boardPost === 'function') await boardPost({ op: 'add', kind: 'todo', text: argText });
        return true;
      case 'done': {
        const m = String(argText || '').match(/\d+/);
        if (!m) { await notifyAlert('用法：/done #待办编号', { title: '命令用法' }); return false; }
        if (typeof boardPost === 'function') await boardPost({ op: 'done', id: Number(m[0]) });
        return true;
      }
      case 'undo': {
        const steps = ((S && S.steps) || []).filter(st => !st.undone);
        if (!steps.length) {
          if (typeof setMeetingSide === 'function') setMeetingSide(true);
          await notifyAlert('当前会话暂无可撤回的文件修改步骤。', { title: '暂无可撤回步骤' });
          return false;
        }
        if (typeof undoStep === 'function') await undoStep(steps[steps.length - 1].seq);
        return true;
      }
      case 'new':
        if (typeof openNew === 'function') await openNew();
        else document.getElementById('bNew')?.click();
        return true;
      case 'resume':
        if (typeof openList === 'function') await openList();
        else document.getElementById('bList')?.click();
        return true;
      case 'project':
        if (typeof openProject === 'function') await openProject();
        return true;
      case 'rename':
        if (argText) {
          const [ok, j] = await post(api('rename'), { title: argText });
          if (!ok) { await notifyAlert((j && j.error) || '重命名失败', { title: '重命名失败' }); return false; }
          await loadState();
          if (typeof pollRooms === 'function') await pollRooms();
        } else if (typeof openRename === 'function' && S) {
          openRename(RID, S.title);
        }
        return true;
      case 'update':
        if (root.anyUpdate && typeof root.anyUpdate.open === 'function') root.anyUpdate.open();
        else openAppSettings('about');
        return true;
      case 'guide':
        openAppSettings('tutorial');
        return true;
      case 'help':
        showSlashHelpModal();
        return true;
      case 'quit':
        document.getElementById('quitApp')?.click();
        return true;
      default:
        return false;
    }
  }

  async function handleComposerSlashCommand(text) {
    const parsed = parseComposerSlashCommand(text, S);
    if (!parsed) return { handled: false };
    if (parsed.error) {
      await notifyAlert(parsed.error, { title: '命令提示' });
      return { handled: true, clear: false };
    }
    const ok = await executeSlashCommand(parsed.command, parsed.targetIds, parsed.explicitTarget, parsed.argText);
    return { handled: true, clear: Boolean(ok) };
  }

  exported.handleComposerSlashCommand = handleComposerSlashCommand;
  exported.invalidateRoomTools = invalidateRoomTools;

  function closeSlashMenu() {
    slashRevision++;
    const menu = document.getElementById('slashMenu');
    if (menu) menu.hidden = true;
    slashState = null;
    slashActiveIndex = 0;
  }
  root.closeComposerSlashMenu = closeSlashMenu;

  function renderSlashItem(item, idx, showOwnerTags) {
    const active = idx === slashActiveIndex ? ' active' : '';
    const cmdCls = item.kind === 'command' ? ' is-command' : '';
    let rightHtml = '';
    if (item.kind === 'command') {
      rightHtml = item.argsHint ? '<span class="slash-cmd-arg">' + esc(item.argsHint) + '</span>' : '';
    } else if (showOwnerTags && Array.isArray(item.agentLabels) && item.agentLabels.length) {
      rightHtml = '<span class="slash-item-agents">' + item.agentLabels.map(l => '<span class="slash-agent-tag">' + esc(l) + '</span>').join('') + '</span>';
    }
    return (
      '<button type="button" role="option" aria-selected="' + (idx === slashActiveIndex) + '" class="slash-item' + active + cmdCls + '" data-slash-idx="' + idx + '">'
      + '<span class="slash-item-main"><span class="slash-item-name">/' + esc(item.name) + '</span>'
      + (item.desc ? '<span class="slash-item-desc">' + esc(item.desc) + '</span>' : '') + '</span>'
      + rightHtml
      + '</button>'
    );
  }

  function updateSlashMenu() {
    const taEl = document.getElementById('ta');
    const menu = document.getElementById('slashMenu');
    if (!taEl || !menu || !S || !S.meeting) return closeSlashMenu();
    const roomId = RID, value = taEl.value, cursor = taEl.selectionStart;
    const slash = parseSlashQuery(value, cursor);
    if (!slash) {
      const mention = parseMentionQuery(value, cursor);
      if (!mention) return closeSlashMenu();
      const items = buildMentionItems(mention.prefix, S, typeof CONTACTS !== 'undefined' ? CONTACTS : []);
      if (!items.length) return closeSlashMenu();
      slashActiveIndex = Math.min(slashActiveIndex, items.length - 1);
      slashState = { items, mention, isMention: true };
      menu.innerHTML = '<div class="slash-section-head"><span>@ 提及成员</span><span class="slash-section-meta">' + items.length + ' 位</span></div>'
        + items.map((item, idx) => '<button type="button" class="slash-item' + (idx === slashActiveIndex ? ' active' : '') + '" role="option" aria-selected="' + String(idx === slashActiveIndex) + '" data-slash-idx="' + idx + '"><span class="slash-name">@' + esc(item.id) + '</span><span class="slash-desc">' + esc(item.label) + ' · ' + esc(item.role) + ' · ' + esc(item.status) + '</span></button>').join('');
      menu.hidden = false;
      return;
    }
    const revision = ++slashRevision;
    const target = resolveComposerTarget(value, S);
    const needIds = (target.mode === 'single' ? [target.aiId] : target.aiIds).filter(id => !isDesktopManaged(S, id));
    const missing = needIds.filter(id => !toolsCache.has(roomId + ':' + id));
    drawSlashMenu(menu, value, cursor, roomId, needIds, missing.length > 0);
    if (!missing.length) return;
    Promise.all(missing.map(ensureRoomTools)).then(() => {
      if (revision !== slashRevision || RID !== roomId || S?.meeting !== roomId || taEl.value !== value || taEl.selectionStart !== cursor) return;
      drawSlashMenu(menu, value, cursor, roomId, needIds, false);
    });
  }

  function drawSlashMenu(menu, value, cursor, roomId, needIds, loading) {
    const toolsByAi = {};
    needIds.forEach(id => { toolsByAi[id] = toolsCache.get(roomId + ':' + id) || null; });
    const model = buildSlashMenuModel(value, cursor, S, toolsByAi, CONTACTS);
    const selected = slashState?.items[slashActiveIndex];
    const selectedIndex = selected ? model.items.findIndex(item => item.kind === selected.kind && item.name === selected.name) : -1;
    slashActiveIndex = Math.max(0, selectedIndex);
    slashState = model;

    let html = '';
    if (model.notice) html += '<div class="slash-notice">' + esc(model.notice) + '</div>';
    if (!model.items.length) {
      if (!model.desktopOnly) html += '<div class="slash-notice">' + esc(loading ? t('composer.loadingSkills') : t('composer.noSkills')) + '</div>';
    } else {
      let cursorIdx = 0;
      if (model.commandItems.length) {
        html += '<div class="slash-section-head"><span>内置命令 · Harness 与会话</span><span class="slash-section-meta">' + model.commandItems.length + ' 项</span></div>';
        html += model.commandItems.map(item => renderSlashItem(item, cursorIdx++, false)).join('');
      }
      if (model.skillItems.length) {
        const ownerMeta = model.singleSkillOwnerLabel
          ? esc(model.singleSkillOwnerLabel) + ' · ' + model.skillItems.length + ' 项'
          : '多成员 · ' + model.skillItems.length + ' 项';
        html += '<div class="slash-section-head"><span>Agent 技能</span><span class="slash-section-meta">' + ownerMeta + '</span></div>';
        html += model.skillItems.map(item => renderSlashItem(item, cursorIdx++, model.showPerSkillOwnerTags)).join('');
      }
    }
    menu.innerHTML = html;
    menu.hidden = false;
  }

  function moveSlashSelection(step) {
    const menu = document.getElementById('slashMenu');
    const previous = menu.querySelector('.slash-item.active');
    previous?.classList.remove('active');
    previous?.setAttribute('aria-selected', 'false');
    const count = slashState.items.length;
    slashActiveIndex = (slashActiveIndex + step + count) % count;
    const next = menu.querySelector('[data-slash-idx="' + slashActiveIndex + '"]');
    next?.classList.add('active');
    next?.setAttribute('aria-selected', 'true');
    next?.scrollIntoView({block:'nearest'});
  }

  async function pickSlashItem(idx, mode = 'execute') {
    if (!slashState || !slashState.items[idx]) return;
    const taEl = document.getElementById('ta');
    if (!taEl) return;
    const item = slashState.items[idx];
    if (item.kind === 'mention' && slashState.mention) {
      const before = taEl.value.slice(0, slashState.mention.start);
      const after = taEl.value.slice(slashState.mention.end);
      const inserted = '@' + item.id + (after.startsWith(' ') ? '' : ' ');
      taEl.value = before + inserted + after;
      const pos = before.length + inserted.length;
      taEl.setSelectionRange?.(pos, pos);
      taEl.focus?.();
      closeSlashMenu();
      syncComposerBar();
      return;
    }
    const currentSlash = slashState.slash;
    const currentTarget = slashState.target;
    if (item.kind === 'command') {
      const before = taEl.value.slice(0, currentSlash.start);
      const after = taEl.value.slice(currentSlash.end);
      if (mode === 'tab' || item.fillArgs) {
        taEl.value = before + '/' + item.name + (after.startsWith(' ') ? '' : ' ') + after;
        closeSlashMenu();
        taEl.focus();
        if (typeof saveDraft === 'function') saveDraft();
        syncComposerBar();
        return;
      }
      const stripped = (before + after).replace(/\s{2,}/g, ' ').trim();
      const targetIds = currentTarget.explicit
        ? (currentTarget.mode === 'single' ? [currentTarget.aiId] : currentTarget.aiIds)
        : [];
      const ok = await executeSlashCommand(item.name, targetIds, currentTarget.explicit, '');
      if (ok) {
        taEl.value = /^(?:@[A-Za-z0-9_.-]+\s*)+$/.test(stripped) ? '' : stripped;
        if (typeof saveDraft === 'function') saveDraft();
        syncComposerBar();
      }
      return;
    }
    const applied = applySlashSelection(taEl.value, currentSlash, item, currentTarget);
    taEl.value = applied.text;
    closeSlashMenu();
    taEl.focus();
    if (typeof saveDraft === 'function') saveDraft();
    syncComposerBar();
  }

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
          try {
            if (!force && personalDevicesCache && Date.now() - personalDevicesCacheAt < 15000) {
              paintPersonal(personalDevicesCache);
              return;
            }
            const response = await fetch('/api/devices', { cache: 'no-store' });
            const data = await response.json();
            if (!listEl.isConnected) return;
            if (!response.ok) throw Error((data && data.error) || '读取设备失败');
            personalDevicesCache = data;
            personalDevicesCacheAt = Date.now();
            paintPersonal(data);
          } catch (error) {
            if (listEl.isConnected) listEl.innerHTML = '<p class="ext-error" role="alert">' + esc(error.message || '读取设备失败') + '</p>';
          }
        };
        loadPersonalDevices(true);
        if (pendingEl) {
          pendingEl.refreshRequests = rows => {
            if (!pendingEl.contains(document.activeElement) &&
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
          fetch('/api/settings/network', {cache:'no-store'}).then(async r => {
            if (!r.ok) throw Error();
            showQuickCard(await r.json());
          }).catch(() => { personalQuickCard.textContent = '无法读取网络设置，请重新打开我的设备。'; });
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
              label: 'AnY 加密云中继（即将上线）',
              desc: '免配置直连，由中继分发无语义短链，端到端加密且不暴露主机名与 IP。',
              available: false,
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
          mount.innerHTML = '<div class="settings-group"><h4>远程接入模式</h4>'
            + '<p class="hint">决定其他设备如何访问这台主机，并统一所有二维码、邀请链接与 CLI 的默认主入口。</p>'
            + (local ? '' : '<p class="hint connection-base-warning">切换网络模式请在运行 AnY 的电脑上进行。</p>')
            + '<div class="network-modes">'
            + scopes.map(s => renderCard('networkScope', s, curScope, '', !(local && s.available)) + (s.id === 'private' ? privatePanelHtml : '')).join('')
            + '</div>'
            + (local ? '<div class="btns" style="justify-content:flex-start;margin-top:12px"><button type="button" class="pri" id="networkSaveBtn">保存网络设置</button></div>' : '')
            + '<p id="networkStatusMsg" class="hint" role="status"></p>'
            + '<p id="networkErrorMsg" class="ext-error" role="alert"></p>'
            + '</div>'
            + '<div class="settings-group"><h4>当前生效主入口</h4>'
            + '<p class="hint">' + (preferred ? '当前统一对外主入口：<code>' + esc(preferred) + '</code>' : (curMode === 'local_only' ? '已开启「仅本机」模式，外部设备无法访问此主机。' : '当前未检测到可用远程地址（仅本机 127.0.0.1 可访问）。')) + '</p>'
            + (detected.length ? '<div class="network-detected">' + detected.map(line => '<p class="hint">' + line + '</p>').join('') + '</div>' : '')
            + (net.hostname_hint ? '<p class="hint network-privacy-tip">隐私提示：' + esc(net.hostname_hint.message) + '</p>' : '')
            + '<p class="hint">未登录外部访问者仅能看到登录页，无法通过接口获取上述内网 IP 或主机地址。</p>'
            + '</div>';
          const syncNetworkVisibility = () => {
            const scope = mount.querySelector('input[name="networkScope"]:checked')?.value || 'private';
            const subKind = mount.querySelector('input[name="networkPrivateKind"]:checked')?.value || 'direct';
            mount.querySelectorAll('input[name="networkScope"]').forEach(r => r.closest('.network-mode-card')?.classList.toggle('is-active', r.checked));
            mount.querySelectorAll('input[name="networkPrivateKind"]').forEach(r => r.closest('.network-mode-card')?.classList.toggle('is-active', r.checked));
            const panel = document.getElementById('networkPrivatePanel');
            if (panel) panel.hidden = scope !== 'private';
            const customRow = document.getElementById('networkCustomUrlRow');
            if (customRow) customRow.hidden = !(scope === 'private' && subKind === 'custom_domain');
          };
          mount.querySelectorAll('input[name="networkScope"], input[name="networkPrivateKind"]').forEach(radio => {
            radio.onchange = syncNetworkVisibility;
          });
          const saveBtn = document.getElementById('networkSaveBtn');
          if (saveBtn) saveBtn.onclick = async () => {
            const scope = mount.querySelector('input[name="networkScope"]:checked')?.value || 'private';
            const subKind = mount.querySelector('input[name="networkPrivateKind"]:checked')?.value || 'direct';
            const picked = scope === 'local_only' ? 'local_only' : (subKind === 'custom_domain' ? 'custom_domain' : 'direct');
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
              : res.network?.preferred_public_base ? '已保存主机入口，请在另一台设备上验证可达性。' : '已保存，暂未检测到可用入口。请检查网络后重新保存。';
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
            if (mount.isConnected) mount.innerHTML = '<p class="ext-error" role="alert">' + esc(err.message || '读取网络设置失败') + '</p>';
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
      + '<section class="settings-group"><h4>连接其他主机</h4>'
      + '<p class="hint">登录云账号后仍需主机授权。仅打开你信任的地址。切换时原工作区会保留。</p>'
      + '<form id="hostConnect"><label>主机地址、配对链接或会议邀请<input type="url" required id="hostAddress" autocomplete="off" spellcheck="false" placeholder="https://…"></label>'
      + '<label>主机备注（可选）<input id="hostNickname" maxlength="40" autocomplete="off" placeholder="例如 工作电脑"></label>'
      + '<div class="host-actions"><button type="submit" class="pri">打开主机</button><button type="button" id="hostJoin">加入会议室</button></div>'
      + '<p id="hostError" role="alert"></p></form></section>'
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

  function openAppSettings(tab) {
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
      : settingsTab === 'personal' ? '<div id="personalQuickQrMount" class="settings-group"></div><div id="personalPendingRequests" hidden></div><div class="settings-group"><div class="ext-toolbar"><div><h4>已连接这台主机的设备</h4><p class="hint" style="margin:0">扫码连接或经主机批准后，设备会持久记住身份，关闭网页重开可直接进入。</p></div><div class="ext-actions"><button type="button" id="settingsPersonalDevices">高级配对 / 审批</button></div></div><div id="personalDeviceList"><p class="hint">正在读取已连接设备…</p></div></div>'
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
      const keywords = {hosts:'电脑 远程 主机 切换 加入 邀请 连接', personal:'手机 扫码 二维码 配对 审批 授权', network:'远程 地址 局域网 域名', cloud:'登录 同步 恢复',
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
  }

  function prewarmRoomTools() {
    if (typeof fetch !== 'function' || typeof api !== 'function' || !RID || !S || S.meeting !== RID) return;
    (S.participants || []).filter(id => !isDesktopManaged(S, id)).forEach(id => {
      if (!toolsCache.has(RID + ':' + id)) ensureRoomTools(id);
    });
  }

  // ---- Wire DOM Events ----
  const dismissedNonGitRooms = new Set();
  function syncNonGitBanner() {
    const feedEl = document.getElementById('feed');
    if (!feedEl || !feedEl.parentNode) return;
    let banner = document.getElementById('nonGitBanner');
    const shouldShow = Boolean(S && S.meeting && S.mode === 'work' && S.workdir && !S.git && !dismissedNonGitRooms.has(S.meeting));
    if (!shouldShow) {
      if (banner) banner.hidden = true;
      return;
    }
    if (!banner) {
      banner = document.createElement('div');
      banner.id = 'nonGitBanner';
      banner.className = 'non-git-banner';
      banner.setAttribute('role', 'status');
      banner.innerHTML = '<span>当前工作目录不是 Git 仓库，干活模式将无法自动快照与按步撤回。建议切换到 Git 项目目录或在目录中运行 <code>git init</code>。</span><button type="button" id="nonGitDismiss" aria-label="忽略提示">知道了</button>';
      feedEl.parentNode.insertBefore(banner, feedEl);
      banner.querySelector('#nonGitDismiss').onclick = () => {
        if (S && S.meeting) dismissedNonGitRooms.add(S.meeting);
        banner.hidden = true;
      };
    }
    banner.hidden = false;
  }

  let hrPopoverAi = null;
  let hrPopoverPinned = false;
  let hrPopoverAnchor = null;
  let hrPopoverHideTimer = null;

  function ensureHeaderRosterPopover() {
    let pop = document.getElementById('headerRosterPopover');
    if (pop) return pop;
    pop = document.createElement('div');
    pop.id = 'headerRosterPopover';
    pop.className = 'hr-popover';
    pop.setAttribute('role', 'tooltip');
    pop.hidden = true;
    pop.addEventListener('mouseenter', () => {
      if (hrPopoverHideTimer) { clearTimeout(hrPopoverHideTimer); hrPopoverHideTimer = null; }
    });
    pop.addEventListener('mouseleave', () => {
      if (!hrPopoverPinned) scheduleHideHeaderRosterPopover();
    });
    document.body.appendChild(pop);
    document.addEventListener('click', e => {
      if (!hrPopoverAi) return;
      if (e.target.closest('#headerRosterPopover') || e.target.closest('#headerRosterPills')) return;
      hideHeaderRosterPopover(true);
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && hrPopoverAi) hideHeaderRosterPopover(true);
    });
    return pop;
  }

  function hideHeaderRosterPopover(force) {
    if (hrPopoverHideTimer) { clearTimeout(hrPopoverHideTimer); hrPopoverHideTimer = null; }
    if (!force && hrPopoverPinned) return;
    hrPopoverAi = null;
    hrPopoverPinned = false;
    hrPopoverAnchor = null;
    const pop = document.getElementById('headerRosterPopover');
    if (pop) pop.hidden = true;
    document.querySelectorAll('#headerRosterPills .hr-pill.is-pinned').forEach(el => el.classList.remove('is-pinned'));
  }

  function scheduleHideHeaderRosterPopover() {
    if (hrPopoverHideTimer) clearTimeout(hrPopoverHideTimer);
    hrPopoverHideTimer = setTimeout(() => hideHeaderRosterPopover(false), 140);
  }

  function positionHeaderRosterPopover(pop, anchor) {
    if (!pop || !anchor || !anchor.isConnected) return;
    const rect = anchor.getBoundingClientRect();
    const popW = pop.offsetWidth || 256;
    const vw = window.innerWidth || 1280;
    const left = Math.max(10, Math.min(vw - popW - 10, rect.left + rect.width / 2 - popW / 2));
    const top = Math.min((window.innerHeight || 800) - 40, rect.bottom + 8);
    pop.style.left = Math.round(left) + 'px';
    pop.style.top = Math.round(top) + 'px';
  }

  function renderHeaderRosterPopover(ai, anchor) {
    const pop = ensureHeaderRosterPopover();
    const agents = Array.isArray(S?.agents) ? S.agents : (typeof CONTACTS !== 'undefined' ? CONTACTS : []);
    const meta = agents.find(a => a && a.id === ai) || { label: ai, color: '#888' };
    const info = (S && S.ais && S.ais[ai]) || {};
    const member = (S && S.members && S.members[ai]) || null;
    const execInfo = (S && S.execution && S.execution[ai]) || null;
    const running = new Set((S && S.running) || []);
    const m = buildHeaderRosterPillModel(ai, meta, info, member, execInfo, running);
    const levelCls = m.ctxPct != null ? (m.ctxPct >= 80 ? ' is-hi' : m.ctxPct >= 60 ? ' is-med' : '') : '';
    const barHtml = m.ctxPct != null
      ? '<div class="hr-pop-bar"><div class="hr-pop-bar-fill' + levelCls + '" style="width:' + m.ctxPct + '%"></div></div>'
      : '';
    const noteHtml = m.isRemoteOffline
      ? '<div class="hr-pop-note">当前连接已断开，请检查对应执行端或桌面端状态。</div>'
      : m.hasFailure
        ? '<div class="hr-pop-note">上一轮调用失败，可在右侧成员面板查看或重试。</div>'
        : m.hasApproval
          ? '<div class="hr-pop-note">正在等待你的操作确认。</div>'
          : '';
    pop.innerHTML =
      '<div class="hr-pop-head">'
      + '<span class="hr-pop-title"><span class="hr-pop-brand" style="background:' + htmlEsc(m.color) + '"></span><span>' + htmlEsc(m.label) + '</span></span>'
      + '<span class="hr-pop-badge is-' + m.status + '">' + htmlEsc(m.statusText) + '</span>'
      + '</div>'
      + '<div class="hr-pop-rows">'
      + '<div class="hr-pop-row"><span class="hr-pop-k">模型</span><span class="hr-pop-v">' + htmlEsc(m.modelLabel) + '</span></div>'
      + '<div class="hr-pop-row"><span class="hr-pop-k">执行端</span><span class="hr-pop-v">' + htmlEsc(m.endpointLabel) + '</span></div>'
      + '</div>'
      + '<div class="hr-pop-ctx">'
      + '<div class="hr-pop-ctx-top"><span class="hr-pop-k">上下文使用</span><span class="hr-pop-ctx-pct' + levelCls + '">' + htmlEsc(m.ctxSummary) + '</span></div>'
      + barHtml
      + '<div class="hr-pop-ctx-sub">' + htmlEsc(m.ctxDetail) + '</div>'
      + '</div>'
      + noteHtml;
    pop.hidden = false;
    positionHeaderRosterPopover(pop, anchor || hrPopoverAnchor);
  }

  function showHeaderRosterPopover(ai, anchor, pin) {
    if (hrPopoverHideTimer) { clearTimeout(hrPopoverHideTimer); hrPopoverHideTimer = null; }
    hrPopoverAi = ai;
    hrPopoverAnchor = anchor;
    if (pin !== undefined) hrPopoverPinned = !!pin;
    document.querySelectorAll('#headerRosterPills .hr-pill.is-pinned').forEach(el => el.classList.remove('is-pinned'));
    if (hrPopoverPinned && anchor) anchor.classList.add('is-pinned');
    renderHeaderRosterPopover(ai, anchor);
  }

  function syncHeaderRosterPills() {
    const heading = document.querySelector('.chat-toolbar .room-heading');
    if (!heading) return;
    let box = document.getElementById('headerRosterPills');
    const parts = (S && S.meeting && Array.isArray(S.participants)) ? S.participants : [];
    const ais = (S && S.ais) || {};
    const membersMap = (S && S.members) || {};
    const execMap = (S && S.execution) || {};
    const running = new Set((S && S.running) || []);
    const agents = Array.isArray(S?.agents) ? S.agents : (typeof CONTACTS !== 'undefined' ? CONTACTS : []);
    const aiParts = parts.filter(id => {
      const m = agents.find(a => a && a.id === id);
      return !m || m.kind !== 'user';
    });
    if (!aiParts.length) {
      if (box) box.hidden = true;
      hideHeaderRosterPopover(true);
      return;
    }
    if (!box) {
      box = document.createElement('div');
      box.id = 'headerRosterPills';
      box.className = 'header-roster-pills';
      box.addEventListener('mouseover', e => {
        const btn = e.target.closest('[data-header-ai]');
        if (!btn) return;
        if (hrPopoverPinned && hrPopoverAi && hrPopoverAi !== btn.dataset.headerAi) return;
        showHeaderRosterPopover(btn.dataset.headerAi, btn);
      });
      box.addEventListener('mouseout', e => {
        const btn = e.target.closest('[data-header-ai]');
        if (!btn) return;
        if (e.relatedTarget && (btn.contains(e.relatedTarget) || e.relatedTarget.closest?.('#headerRosterPopover'))) return;
        if (!hrPopoverPinned) scheduleHideHeaderRosterPopover();
      });
      box.addEventListener('focusin', e => {
        const btn = e.target.closest('[data-header-ai]');
        if (btn) showHeaderRosterPopover(btn.dataset.headerAi, btn);
      });
      box.addEventListener('focusout', e => {
        if (!hrPopoverPinned && (!e.relatedTarget || !e.relatedTarget.closest?.('#headerRosterPills'))) {
          scheduleHideHeaderRosterPopover();
        }
      });
      // Click only toggles/pins the lightweight floating card; never opens the config modal.
      box.addEventListener('click', e => {
        const btn = e.target.closest('[data-header-ai]');
        if (!btn) return;
        const ai = btn.dataset.headerAi;
        if (hrPopoverPinned && hrPopoverAi === ai) hideHeaderRosterPopover(true);
        else showHeaderRosterPopover(ai, btn, true);
      });
      heading.appendChild(box);
    }
    box.hidden = false;
    box.innerHTML = aiParts.slice(0, 5).map(id => {
      const meta = agents.find(a => a && a.id === id) || { label: id, color: '#888' };
      const m = buildHeaderRosterPillModel(id, meta, ais[id] || {}, membersMap[id] || null, execMap[id] || null, running);
      const cls = [
        'hr-pill',
        'is-' + m.status,
        m.hasApproval ? 'is-ap' : '',
        m.hasFailure ? 'is-fail' : '',
        m.ctxPct != null && m.ctxPct >= 80 ? 'is-ctx-hi' : (m.ctxPct != null && m.ctxPct >= 60 ? 'is-ctx-med' : ''),
        m.ctxPct != null && m.ctxPct >= 100 ? 'is-ctx-full' : '',
        hrPopoverPinned && hrPopoverAi === id ? 'is-pinned' : '',
      ].filter(Boolean).join(' ');
      const arcSvg = m.ctxRatio != null && m.ctxRatio > 0
        ? '<circle class="hr-ctx-arc" cx="9" cy="9" r="' + HR_RING_R + '" fill="none" stroke-width="2" stroke-dasharray="' + HR_RING_C + '" stroke-dashoffset="' + m.dashOffset + '" transform="rotate(-90 9 9)" />'
        : (m.ctxUnknownWindow
          ? '<circle class="hr-ctx-arc is-unknown-win" cx="9" cy="9" r="' + HR_RING_R + '" fill="none" stroke-width="1.8" stroke-dasharray="3.2 2.4" />'
          : '');
      const ringSvg = '<span class="hr-ring-wrap" aria-hidden="true">'
        + '<svg class="hr-ring" viewBox="0 0 18 18">'
        + '<circle class="hr-ctx-track" cx="9" cy="9" r="' + HR_RING_R + '" fill="none" stroke-width="2" />'
        + arcSvg
        + '<circle class="hr-status-dot is-' + m.status + '" cx="9" cy="9" r="3.8" />'
        + '</svg></span>';
      return '<button type="button" class="' + cls + '" data-header-ai="' + htmlEsc(id) + '" aria-label="' + htmlEsc(m.label + ' · ' + m.statusText + ' · ' + m.ctxSummary) + '">'
        + ringSvg
        + '<span class="hr-name">' + htmlEsc(m.label) + '</span>'
        + '</button>';
    }).join('');
    if (hrPopoverAi) {
      const escapedAi = typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
        ? CSS.escape(hrPopoverAi)
        : String(hrPopoverAi).replace(/"/g, '\\"');
      const nextAnchor = box.querySelector('[data-header-ai="' + escapedAi + '"]');
      if (nextAnchor) {
        hrPopoverAnchor = nextAnchor;
        renderHeaderRosterPopover(hrPopoverAi, nextAnchor);
      } else {
        hideHeaderRosterPopover(true);
      }
    }
  }

  function syncHarnessUi() {
    syncComposerBar();
    setSideTab(currentSideTab);
    prewarmRoomTools();
    syncVerificationBanner();
    syncRoomFeedback();
    syncHeaderRosterPills();
    syncNonGitBanner();
  }

  root.syncHarnessUi = syncHarnessUi;
  root.syncComposerBar = syncComposerBar;
  root.attachRoomFeedback = attachRoomFeedback;
  root.drawSideAgentsPane = drawSideAgentsPane;
  root.openAppSettings = openAppSettings;
  root.openInspectorTab = openInspectorTab;

  // Apply persisted preferences immediately without turning the factory default into a manual choice.
  applyTheme(getThemePref(), false);
  applyLang(getLangPref());
  applyInterfacePrefs();
  root.anyCloudAccount?.start({
    read: key => key === 'theme' ? getThemePref() : getLangPref(),
    apply: (key, value) => key === 'theme' ? applyTheme(value) : applyLang(value),
  });
  setSideTab(currentSideTab);

  mountHostNavigation();
  const openSettingsBtn = document.getElementById('openSettingsBtn');
  if (openSettingsBtn) openSettingsBtn.onclick = () => openAppSettings('general');

  // Lightweight host notification banner when a remote device requests login
  let dismissedPendingIds = new Set();
  async function pollPendingDeviceBanner() {
    const banner = document.getElementById('devicePendingBanner');
    if (!banner || typeof fetch !== 'function') return;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    if (typeof agCat !== 'undefined' && agCat && agCat.manage_collaboration === false && agCat.local_workspace === false) return;
    try {
      const r = await fetch('/api/devices/pending', { cache: 'no-store' });
      if (!r.ok) return;
      const d = await r.json();
      const reqs = Array.isArray(d.requests) ? d.requests : [];
      const panel = document.getElementById('personalPendingRequests');
      if (panel?.closest('#modal.show')) {
        await panel.refreshRequests?.(reqs);
      }
      const activeIds = new Set(reqs.map(x => x.id));
      dismissedPendingIds.forEach(id => { if (!activeIds.has(id)) dismissedPendingIds.delete(id); });
      const visible = reqs.filter(x => !dismissedPendingIds.has(x.id));
      if (!visible.length) {
        banner.hidden = true;
        banner.innerHTML = '';
        return;
      }
      const first = visible[0];
      const extra = visible.length > 1 ? ' 等 ' + visible.length + ' 台设备' : '';
      banner.hidden = false;
      banner.innerHTML = '<span>设备「' + esc(first.label) + '」' + esc(extra) + '正在请求设备用户登录</span>'
        + '<span class="device-pending-actions"><button type="button" class="pri" id="devicePendingOpen">去输入 6 位码批准</button>'
        + '<button type="button" id="devicePendingDismiss">稍后</button></span>';
      const openBtn = document.getElementById('devicePendingOpen');
      if (openBtn) openBtn.onclick = () => {
        if (typeof startConnectionWizard === 'function') startConnectionWizard('', 'mydevice');
        else openAppSettings('personal');
      };
      const dismissBtn = document.getElementById('devicePendingDismiss');
      if (dismissBtn) dismissBtn.onclick = () => {
        visible.forEach(x => dismissedPendingIds.add(x.id));
        banner.hidden = true;
      };
    } catch (e) {}
  }
  if (typeof document !== 'undefined' && document.getElementById('devicePendingBanner') && typeof setInterval === 'function') {
    setTimeout(pollPendingDeviceBanner, 2500);
    setInterval(pollPendingDeviceBanner, 6000);
  }

  const sideTabs = document.getElementById('sideTabs');
  if (sideTabs) {
    sideTabs.addEventListener('click', e => {
      const btn = e.target.closest('[data-side-tab]');
      if (btn) setSideTab(btn.dataset.sideTab);
    });
  }

  const sideAgentsPane = document.getElementById('sideAgentsPane');
  if (sideAgentsPane) {
    sideAgentsPane.addEventListener('click', e => {
      const permBtn = e.target.closest('[data-open-perms]');
      if (permBtn && typeof openAgents === 'function') {
        if (typeof setMeetingSide === 'function') setMeetingSide(false);
        openAgents();
        return;
      }
      const openBtn = e.target.closest('[data-open-ai]');
      if (openBtn && typeof openAi === 'function') {
        if (typeof setMeetingSide === 'function') setMeetingSide(false);
        openAi(openBtn.dataset.openAi);
        return;
      }
    });
  }

  const composerModeBtn = document.getElementById('composerModeBtn');
  if (composerModeBtn) composerModeBtn.onclick = () => { if (typeof toggleMode === 'function') toggleMode(); };

  const composerTargetHintEl = document.getElementById('composerTargetHint');
  if (composerTargetHintEl) {
    composerTargetHintEl.addEventListener('click', e => {
      if (e.target.closest('[data-composer-perms]') && typeof openAgents === 'function') openAgents();
    });
  }

  const composerExtBtn = document.getElementById('composerExtBtn');
  if (composerExtBtn) composerExtBtn.onclick = () => {
    closeComposerPopover();
    closeSlashMenu();
    if (typeof S !== 'undefined' && S && S.meeting) openSlashSkillsModal();
    else openAppSettings('extensions');
  };

  const composerModelBtn = document.getElementById('composerModelBtn');
  if (composerModelBtn) {
    composerModelBtn.onclick = () => {
      const pop = document.getElementById('composerPopover');
      if (pop && !pop.hidden) closeComposerPopover();
      else { closeSlashMenu(); renderComposerModelPopover(); }
    };
  }

  const composerPopover = document.getElementById('composerPopover');
  if (composerPopover) {
    composerPopover.addEventListener('change', e => {
      const sel = e.target.closest('[data-pop-model]');
      if (!sel || !S || !S.ais) return;
      const aiId = sel.dataset.popModel;
      const mo = (S.ais[aiId] && S.ais[aiId].model) || {};
      const effSel = composerPopover.querySelector('[data-pop-effort="' + aiId + '"]');
      if (!effSel || typeof modelEfforts !== 'function') return;
      const choices = modelEfforts(mo, sel.value);
      if (choices.length) {
        const picked = choices.includes(effSel.value) ? effSel.value : (choices.includes('medium') ? 'medium' : choices[0]);
        effSel.innerHTML = choices.map(c => '<option value="' + esc(c) + '"' + (c === picked ? ' selected' : '') + '>' + esc(EFFORT_LABELS[c] || c) + '</option>').join('');
        effSel.value = picked;
        effSel.disabled = false;
      } else {
        effSel.innerHTML = '<option value="">不支持思考强度</option>';
        effSel.value = '';
        effSel.disabled = true;
      }
    });
    composerPopover.addEventListener('click', async e => {
      const refreshBtn = e.target.closest('[data-pop-refresh]');
      if (refreshBtn && RID) {
        const aiId = refreshBtn.dataset.popRefresh;
        refreshBtn.disabled = true;
        refreshBtn.textContent = '刷新中…';
        try {
          const [ok, j] = await post('/api/r/' + encodeURIComponent(RID) + '/models/refresh', { ai: aiId });
          if (!ok) throw Error((j && j.error) || '刷新模型索引失败');
          await loadState();
          renderComposerModelPopover();
        } catch (err) {
          await notifyAlert((err && err.message) || '刷新模型索引失败', { title: '刷新失败' });
          refreshBtn.disabled = false;
          refreshBtn.textContent = '刷新索引';
        }
        return;
      }
      const openBtn = e.target.closest('[data-pop-open]');
      if (openBtn) {
        closeComposerPopover();
        if (typeof openAi === 'function') openAi(openBtn.dataset.popOpen);
        return;
      }
      const saveBtn = e.target.closest('[data-pop-save]');
      if (saveBtn) {
        const aiId = saveBtn.dataset.popSave;
        const modelSel = composerPopover.querySelector('[data-pop-model="' + aiId + '"]');
        const effSel = composerPopover.querySelector('[data-pop-effort="' + aiId + '"]');
        saveBtn.disabled = true;
        const [ok, j] = await post(api('models'), {
          ai: aiId,
          model: modelSel ? modelSel.value : '',
          effort: effSel ? effSel.value : '',
        });
        if (!ok) {
          await notifyAlert((j && j.error) || '保存失败', { title: '保存失败' });
          saveBtn.disabled = false;
          return;
        }
        await loadState();
        renderComposerModelPopover();
      }
    });
  }

  const slashMenu = document.getElementById('slashMenu');
  if (slashMenu) {
    slashMenu.addEventListener('mousedown', e => e.preventDefault());
    slashMenu.addEventListener('click', e => {
      const item = e.target.closest('[data-slash-idx]');
      if (item) pickSlashItem(Number(item.dataset.slashIdx), 'execute');
    });
  }

  const taEl = document.getElementById('ta');
  if (taEl) {
    taEl.addEventListener('input', () => {
      syncComposerBar(); updateSlashMenu();
    });
    taEl.addEventListener('click', () => { syncComposerBar(); updateSlashMenu(); });
    taEl.addEventListener('keyup', e => {
      if (['ArrowLeft', 'ArrowRight'].includes(e.key)) updateSlashMenu();
    });
    taEl.addEventListener('keydown', e => {
      if (!slashState || !slashState.items.length) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        moveSlashSelection(1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        moveSlashSelection(-1);
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        e.stopImmediatePropagation();
        pickSlashItem(slashActiveIndex, e.key === 'Tab' ? 'tab' : 'execute');
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeSlashMenu();
      }
    }, true);
  }

  // Also sync composer bar when quick @ buttons are clicked
  const quickBar = document.getElementById('quick');
  if (quickBar) quickBar.addEventListener('click', () => setTimeout(syncComposerBar, 0));

  document.addEventListener('pointerdown', e => {
    const pop = document.getElementById('composerPopover');
    const btn = document.getElementById('composerModelBtn');
    if (pop && !pop.hidden && !pop.contains(e.target) && (!btn || !btn.contains(e.target))) {
      closeComposerPopover();
    }
    const sm = document.getElementById('slashMenu');
    if (sm && !sm.hidden && !sm.contains(e.target) && e.target !== taEl) {
      closeSlashMenu();
    }
  });

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      closeComposerPopover();
      closeSlashMenu();
    }
  });

  /* ===== gui2: account menu + empty-state greeting ===== */
  (function gui2Shell(){
    const accountBtn=document.getElementById('accountBtn'),accountMenu=document.getElementById('accountMenu');
    if(accountBtn&&accountMenu){
      const setMenu=open=>{
        accountMenu.hidden=!open;
        accountBtn.setAttribute('aria-expanded',String(open));
        if(open){const first=[...accountMenu.querySelectorAll('button')].find(b=>!b.hidden);first&&first.focus()}
      };
      accountBtn.addEventListener('click',e=>{e.stopPropagation();setMenu(accountMenu.hidden)});
      document.addEventListener('click',e=>{
        if(accountMenu.hidden)return;
        if(!accountMenu.contains(e.target)&&!accountBtn.contains(e.target))setMenu(false);
      });
      document.addEventListener('keydown',e=>{
        if(e.key==='Escape'&&!accountMenu.hidden){setMenu(false);accountBtn.focus()}
      });
      accountMenu.addEventListener('click',e=>{if(e.target.closest('button'))setMenu(false)});
    }
    const feedEl=document.getElementById('feed');
    const syncEmpty=()=>{
      if(!document.body)return
      const empty=feedEl&&!feedEl.querySelector('.msg,.agent-progress');
      document.body.classList.toggle('chat-empty',!!empty);
      let noRoom=true;
      try{noRoom=(typeof RID==='undefined')||!RID}catch(e){}
      document.body.classList.toggle('no-room',noRoom);
    };
    if(feedEl&&typeof MutationObserver==='function')new MutationObserver(syncEmpty).observe(feedEl,{childList:true,subtree:true});
    if(typeof setInterval==='function'){const gui2Timer=setInterval(syncEmpty,700);if(gui2Timer&&typeof gui2Timer.unref==='function')gui2Timer.unref()}
    syncEmpty();
  })();
})(typeof window !== 'undefined' ? window : globalThis);
