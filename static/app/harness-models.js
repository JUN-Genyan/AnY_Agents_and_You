import { getLangPref, resolveLang, t, tr } from './theme-i18n.js';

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
  const userToken = resolveLang(getLangPref()) === 'en' ? 'user' : '用户';
  const rawIds = [...new Set([...(state?.participants || []), ...getRoomAiIds(state), '用户', 'user'])];
  const idMap = new Map(rawIds.map(id => {
    const low = id.toLowerCase();
    return [low, (low === 'user' || low === '用户') ? '用户' : id];
  }));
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
  const insertToken = targetId === '用户' ? userToken : targetId;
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
      nextText = prefix + ' @' + insertToken + ' ' + rest;
    } else {
      const body = original.trimStart();
      nextText = '@' + insertToken + ' ' + body;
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
      desktopNotes.push(name + tr('：', ': ') + t('ext.hostManaged'));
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
    argsHintEn: '[@agent]',
    fillArgs: false,
    desc: '压缩上下文',
    descEn: 'Compact context',
  },
  {
    name: 'skills',
    aliases: ['skill', '技能'],
    argsHint: '[@成员]',
    argsHintEn: '[@agent]',
    fillArgs: false,
    desc: '配置本会话技能、MCP 与插件',
    descEn: 'Configure session skills, MCP & plugins',
  },
  {
    name: 'mode',
    aliases: ['模式'],
    argsHint: '[discuss|work]',
    argsHintEn: '[discuss|work]',
    fillArgs: false,
    desc: '切换只读讨论模式或允许改文件的干活模式',
    descEn: 'Switch discuss/work mode (/mode work or discuss)',
  },
  {
    name: 'model',
    aliases: ['模型'],
    argsHint: '[@成员]',
    argsHintEn: '[@agent]',
    fillArgs: false,
    desc: '调整当前成员模型与思考强度',
    descEn: 'Choose model and reasoning effort',
  },
  {
    name: 'stop',
    aliases: ['停'],
    argsHint: '[@成员]',
    argsHintEn: '[@agent]',
    fillArgs: false,
    desc: '打断正在回复或排队的 AI',
    descEn: 'Stop running/queued agent replies',
  },
  {
    name: 'debate',
    aliases: ['论道'],
    argsHint: '[议题]',
    argsHintEn: '[topic]',
    fillArgs: false,
    desc: '发起多轮 AI 轮流论道并总结',
    descEn: 'Start multi-round agent debate',
  },
  {
    name: 'debate-resume',
    aliases: ['恢复论道'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '从断点恢复未完成的论道',
    descEn: 'Resume an interrupted or failed debate from checkpoint',
  },
  {
    name: 'debate-continue',
    aliases: ['继续论道'],
    argsHint: '[补充意见]',
    argsHintEn: '[feedback]',
    fillArgs: false,
    desc: '补充意见，继续上一场论道',
    descEn: 'Continue the previous debate with feedback',
  },
  {
    name: 'debate-finish',
    aliases: ['finish', '总结论道'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '结束当前论道并请主持人总结收尾',
    descEn: 'Finish active debate and summarize',
  },
  {
    name: 'wrapup',
    aliases: ['落盘'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '整理会议结论落盘并提交',
    descEn: 'Wrap up session conclusions to docs/git',
  },
  {
    name: 'status',
    aliases: ['状态'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '打开右侧详情查看目录、文件护栏与上下文用量',
    descEn: 'Show workspace, file locks & context details',
  },
  {
    name: 'agents',
    aliases: ['成员'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '管理本场会话成员与权限开关',
    descEn: 'Manage session members and permissions',
  },
  {
    name: 'scan',
    aliases: ['扫描'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '重新扫描本机安装的 CLI 与桌面端 Harness',
    descEn: 'Scan local installed CLI and desktop harnesses',
  },
  {
    name: 'connect',
    aliases: ['接入', '连接'],
    argsHint: '[@成员]',
    argsHintEn: '[@agent]',
    fillArgs: false,
    desc: '配置 Agent 接入方式、MCP 与参数设置',
    descEn: 'Configure agent connections and settings',
  },
  {
    name: 'invite',
    aliases: ['邀请'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '新增 AI 成员、手机设备或邀请他人旁听',
    descEn: 'Add agent, device or invite participant',
  },
  {
    name: 'handoff',
    aliases: ['交终端'],
    argsHint: '@成员',
    argsHintEn: '@agent',
    fillArgs: true,
    desc: '将本机 AI 会话交给原生终端继续操作',
    descEn: 'Hand off native session to terminal',
  },
  {
    name: 'return',
    aliases: ['收回'],
    argsHint: '@成员',
    argsHintEn: '@agent',
    fillArgs: true,
    desc: '从终端收回已交出的 AI 会话控制权',
    descEn: 'Return session from terminal to room',
  },
  {
    name: 'announce',
    aliases: ['目标', '公告'],
    argsHint: '[内容]',
    argsHintEn: '[text]',
    fillArgs: false,
    desc: '设置或编辑本场会议的目标公告',
    descEn: 'Set or edit meeting goal/announcement',
  },
  {
    name: 'todo',
    aliases: ['待办'],
    argsHint: '内容',
    argsHintEn: 'text',
    fillArgs: true,
    desc: '新增看板待办',
    descEn: 'Add board todo',
  },
  {
    name: 'done',
    aliases: ['完成'],
    argsHint: '#编号',
    argsHintEn: '#id',
    fillArgs: true,
    desc: '标记待办已完成',
    descEn: 'Mark board todo done',
  },
  {
    name: 'undo',
    aliases: ['撤回'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '预览并按步撤回最近一次干活文件修改',
    descEn: 'Preview and undo latest edit step',
  },
  {
    name: 'update',
    aliases: ['更新'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '检查并安装 AnY 新版本',
    descEn: 'Check for AnY updates',
  },
  {
    name: 'new',
    aliases: ['新建'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '在当前项目下新建一场会话',
    descEn: 'Create a new session in current project',
  },
  {
    name: 'resume',
    aliases: ['会话列表', '切换'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '切换历史会话或打开项目/回收站管理',
    descEn: 'Browse/switch sessions and trash',
  },
  {
    name: 'project',
    aliases: ['项目'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '新建绑定本地工作目录的项目',
    descEn: 'Create a new workspace project',
  },
  {
    name: 'rename',
    aliases: ['改名'],
    argsHint: '[新标题]',
    argsHintEn: '[title]',
    fillArgs: false,
    desc: '修改当前会话标题',
    descEn: 'Rename current session',
  },
  {
    name: 'guide',
    aliases: ['tutorial', '教学', '指南'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '打开设置内的使用教学与动态演示中心',
    descEn: 'Open in-app interactive guide & demos in Settings',
  },
  {
    name: 'help',
    aliases: ['帮助'],
    argsHint: '',
    argsHintEn: '',
    fillArgs: false,
    desc: '查看所有斜杠命令说明与示例',
    descEn: 'Show all slash commands and usage',
  },
  {
    name: 'quit',
    aliases: ['exit', '退出'],
    argsHint: '',
    argsHintEn: '',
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
    argsHint: isEn ? (cmd.argsHintEn ?? cmd.argsHint ?? '') : (cmd.argsHint || ''),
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
      else error = tr('未找到可操作的会话成员：', 'Session member not found: ') + arg;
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
  if (!cleanAgent) return { ok: false, error: tr('请选择目标 Agent。', 'Select a target Agent.') };
  if (!cleanPath) return { ok: false, error: tr('请填写本地技能文件夹路径。', 'Enter the local skill folder path.') };
  const payload = { agent_id: cleanAgent, scope: cleanScope, source_path: cleanPath };
  if (cleanScope === 'project') {
    const cleanProj = String(project_id || '').trim();
    if (!cleanProj) return { ok: false, error: tr('当前没有选中的项目，请改用「个人」范围或先进入项目会话。', 'No project is currently selected. Use "User" scope or open a project session first.') };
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

function localizeEndpointLabel(rawLabel, member, execInfo) {
  const enMap = {
    'CLI 直连': 'CLI Direct',
    'ACP 应用服务': 'ACP App Server',
    '桌面': 'Desktop App',
    '桌面 MCP': 'Desktop MCP',
    '外部成员': 'External Member',
    '成员连接端': 'Member Connector',
    'Harness 桥接': 'Harness Bridge',
    'HTTP 服务': 'HTTP Service',
  };
  if (rawLabel) {
    return resolveLang(getLangPref()) === 'en' ? (enMap[rawLabel] || rawLabel) : rawLabel;
  }
  if (execInfo && execInfo.endpoint === 'desktop') return tr('桌面 MCP', 'Desktop MCP');
  if (member && member.transport === 'desktop') return tr('桌面 MCP', 'Desktop MCP');
  if (member && member.transport === 'member') return tr('成员连接端', 'Member Connector');
  if (member && member.transport === 'http') return tr('HTTP 服务', 'HTTP Service');
  return tr('CLI 直连', 'CLI Direct');
}

function buildMentionItems(prefix, state, contacts) {
  const q = String(prefix || '').trim().toLowerCase();
  const parts = Array.isArray(state?.participants) ? state.participants : [];
  const byId = new Map();
  [...(Array.isArray(state?.agents) ? state.agents : []), ...(Array.isArray(contacts) ? contacts : [])].forEach(a => {
    if (a && a.id && !byId.has(a.id)) byId.set(a.id, a);
  });
  const ais = (state && state.ais) || {};
  const membersMap = (state && state.members) || {};
  const execMap = (state && state.execution) || {};
  const running = new Set(Array.isArray(state?.running) ? state.running : []);
  const items = parts.map(id => {
    const meta = byId.get(id) || { id, label: id, kind: 'ai' };
    const label = meta.label || id;
    const info = ais[id] || {};
    const member = membersMap[id] || null;
    const execInfo = execMap[id] || null;
    const isWorking = !!(running.has(id) || info.busy || info.compacting);
    const isRemoteOffline = !!(
      (member && (member.transport === 'desktop' || member.transport === 'member') && member.automatic === false)
      || (execInfo && execInfo.online === false)
    );
    const isDisabled = !isWorking && meta.enabled === false;
    const status = info.approval ? tr('待确认', 'Pending')
      : running.has(id) ? tr('回复中', 'Replying')
      : info.handed_off ? tr('终端中', 'Terminal')
      : info.busy ? tr('排队', 'Queued')
      : isRemoteOffline ? tr('已断联', 'Offline')
      : isDisabled ? tr('已停用', 'Disabled')
      : tr('在线', 'Online');
    return {
      kind: 'mention',
      id,
      name: id,
      label,
      status,
      offline: isRemoteOffline || isDisabled,
      role: meta.kind === 'user' ? tr('成员', 'Member') : 'AI',
    };
  }).filter(item => !q || item.id.toLowerCase().includes(q) || item.label.toLowerCase().includes(q));
  const humanToken = resolveLang(getLangPref()) === 'en' ? 'user' : '用户';
  if (!q || 'user'.includes(q) || '用户'.includes(q) || '仅记录'.includes(q) || 'note'.includes(q)) {
    items.push({
      kind: 'mention',
      id: humanToken,
      name: humanToken,
      label: tr('用户（仅记录，不触发 AI）', 'User (note only, no AI reply)'),
      status: '',
      offline: false,
      role: tr('成员', 'Human'),
    });
  }
  return items;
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
  );
  const isFailed = !isWorking && !isDisconnected && !!(info && info.failure != null);
  const status = isWorking ? 'working' : isDisconnected ? 'disconnected' : isFailed ? 'failed' : 'idle';
  let statusText = tr('空闲', 'Idle');
  if (info && info.approval) statusText = tr('待确认', 'Approval');
  else if (info && info.compacting) statusText = tr('压缩中', 'Compacting');
  else if (isWorking) statusText = tr('工作中', 'Working');
  else if (isRemoteOffline) statusText = tr('已断联', 'Offline');
  else if (meta && meta.enabled === false) statusText = tr('已停用', 'Disabled');
  else if (isFailed) statusText = tr('上次失败', 'Last failed');
  else if (info && info.handed_off) statusText = tr('终端接管', 'In Terminal');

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
  const winTag = winSource === 'reference' ? tr('（参考上限）', ' (reference limit)')
    : winSource === 'custom' ? tr('（自定义上限）', ' (custom limit)') : '';
  let ctxSummary = tr('暂无数据', 'No data');
  let ctxDetail = tr('回过一轮话后显示上下文用量', 'Context usage appears after the first reply');
  let ctxUnknownWindow = false;
  if (ctx.used > 0 && ctx.window > 0) {
    ctxSummary = ctxPct + '%';
    ctxDetail = fmtTokens(ctx.used) + ' / ' + fmtTokens(ctx.window) + ' tokens' + winTag + (ctx.time ? ' · ' + ctx.time : '');
  } else if (ctxPct != null) {
    ctxSummary = ctxPct + '%';
    ctxDetail = tr('已用比例 ', 'Used ') + ctxPct + '%' + (ctx.time ? ' · ' + ctx.time : '');
  } else if (ctx.used > 0) {
    ctxSummary = fmtTokens(ctx.used);
    ctxDetail = tr('已用 ', 'Used ') + fmtTokens(ctx.used) + tr(' tokens · 上限未知', ' tokens · limit unknown') + (ctx.time ? ' · ' + ctx.time : '');
    ctxUnknownWindow = true;
  }
  const rawModelLabel = info && info.model && info.model.label;
  const modelLabel = (rawModelLabel && rawModelLabel !== '未获取模型索引') ? rawModelLabel : tr('未获取模型索引', 'Model catalog unavailable');
  const endpointLabel = localizeEndpointLabel(execInfo && execInfo.label, member, execInfo);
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


export { HR_RING_C, HR_RING_R, SLASH_COMMANDS, agentDisplayName, applySlashSelection, blockedWorkTargets, buildHeaderRosterPillModel, buildMentionItems, buildModelChipState, buildOnboardingState, buildSlashMenuModel, buildVerificationTrackerState, classifyExtensionBadges, composerMention, extractExplicitMentions, filterSlashCommands, filterSlashSkills, getRoomAiIds, isDesktopManaged, parseComposerSlashCommand, parseMentionQuery, parseSlashQuery, resolveComposerTarget, validateImportPayload };
