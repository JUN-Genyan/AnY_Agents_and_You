import { GUIDE_MODULES } from './app/guide-content.js';
import { QUICK_TOUR_STEPS } from './app/guide-steps.js';
// AnY Desktop In-App Guide Center, Interactive Feature Demos & Live Spotlight Walkthrough
// Offline, zero-dependency, theme-aware, zh-CN & en bilingual.
(function (root) {
  'use strict';

  const PROGRESS_KEY = 'any_guide_progress_v1';

  // 15 plain-language glossary terms (Section 14.4)
  const GLOSSARY_TERMS = [
    { term: 'Harness', zh: 'AI 执行外壳（如 Claude Code / Codex CLI）', en: 'AI execution runner (e.g. Claude Code / Codex CLI)', desc: '把底层大模型变成能读文件、跑命令、按步骤干活的本地或远程执行工具。', descEn: 'Wraps an AI model into a runner that can read files, run commands, and complete multi-step work.' },
    { term: 'CLI', zh: '命令行工具', en: 'Command-Line Interface', desc: '在终端窗口里通过文字命令操作 AnY 或 AI 工具的方式，适合无桌面服务器和脚本流程。', descEn: 'Text-based terminal interface for controlling AnY or AI tools, ideal for headless servers and automation.' },
    { term: 'ACP', zh: '常驻协作协议', en: 'Agent Client Protocol', desc: '让本机 AI 执行端保持常驻并与 AnY 持续收发进度与授权请求的标准通信协议。', descEn: 'Persistent protocol letting local AI runners stream live progress and approval requests to AnY.' },
    { term: 'MCP', zh: '扩展工具协议', en: 'Model Context Protocol', desc: '给 AI 外挂浏览器、数据库、文档等工具的标准接口，可在会话的「扩展」中按需开关。', descEn: 'Standard plugin protocol that connects AIs to external tools, databases, or browsers.' },
    { term: '上下文', zh: '当前对话记忆窗口', en: 'Context Window', desc: 'AI 在当前这一轮实际能“看到”的历史消息与文件内容总量；越满越容易遗忘早期细节，可通过 /compact 压缩。', descEn: 'How much conversation and file content the AI can currently hold in working memory; use /compact when nearly full.' },
    { term: 'Token', zh: '文本计量单位', en: 'Token', desc: '模型计费与计算上下文长度的基本片段（约等于 1 个英文词或 1–2 个汉字）。', descEn: 'Basic text unit used by AI models for context limits and usage accounting.' },
    { term: '模型', zh: '具体推理引擎版本', en: 'Model', desc: '执行端背后调用的 AI 版本，不同模型在速度、推理深度和额度消耗上有所区别。', descEn: 'The specific AI model powering an agent, trading off speed, reasoning depth, and cost.' },
    { term: '思考强度', zh: '推理深度档位', en: 'Reasoning Effort', desc: '控制支持深度思考的模型在回答前投入多少分析步骤；越高越严谨但耗时更长。', descEn: 'Controls how deeply a reasoning model analyzes a problem before responding.' },
    { term: '主机', zh: '运行 AnY 核心的电脑', en: 'Host', desc: '保存你的项目目录、本地会话数据并真正运行本地 AI 工具的那台电脑（本机或你授权的其他电脑）。', descEn: 'The computer running AnY Core, holding your local project files and running local AI tools.' },
    { term: '中继', zh: '跨网安全转发通道', en: 'Relay', desc: '当手机或另一台电脑与主机不在同一局域网时，帮助已授权设备安全访问主机的托管通道。', descEn: 'Managed forwarding channel allowing authorized devices to reach your host across different networks.' },
    { term: '工作目录', zh: 'AI 允许查看和修改的文件夹', en: 'Working Directory', desc: '会话绑定的本地项目目录；仅讨论模式只读不改文件，干活模式才允许在此目录下写入。', descEn: 'The local folder bound to a session; Discuss mode is read-only while Work mode allows edits inside it.' },
    { term: 'Git 快照', zh: '按步改动记录与一键撤回', en: 'Git Snapshot', desc: '在 Git 仓库中自动记录 AI 每一步的文件改动，方便查看差异并按步撤回；非 Git 目录无法自动撤回。', descEn: 'Tracks each AI edit step inside a Git repository so you can inspect diffs and undo step by step.' },
    { term: '仅讨论', zh: '只读不改文件的安全模式', en: 'Discuss Mode', desc: '适合头脑风暴、方案评审和查资料，AI 不能修改你的代码或执行破坏性命令。', descEn: 'Read-only brainstorming and review mode where AIs cannot modify workspace files.' },
    { term: '干活模式', zh: '允许 AI 修改文件与执行命令', en: 'Work Mode', desc: '授权 AI 在工作目录内编写代码、创建文件或运行测试，高风险操作会先弹窗征求你的确认。', descEn: 'Authorizes AIs to edit files and run commands in the working directory with approval gates for risky actions.' },
    { term: '多 AI 论道', zh: '多模型独立观点 + 交叉讨论 + 总结', en: 'Multi-AI Debate', desc: '让多位 AI 先盲发独立意见、再多轮互评反驳，最后由你指定的总结成员沉淀可执行结论。', descEn: 'Structured blind round-1 answers followed by cross-critique rounds and a final chair synthesis.' },
  ];

  const GUIDE_SYNONYMS = [
    ['论坛', '辩论', '讨论', '多模型讨论', '论道', 'debate', 'forum'],
    ['代理', '智能体', 'ai助手', '成员', 'agent', 'harness'],
    ['添加ai', '添加 ai', '连接模型', '接入工具', '接入', 'quickstart', 'connect'],
    ['手机连接', '扫码', '远程访问', '二维码', '设备管理', 'devices', 'mobile', 'qr'],
    ['踢下线', '注销设备', '下线', '登录设备', 'devices', 'revoke', 'logout'],
    ['撤回', '恢复', '备份', '快照', '改动', 'undo', 'snapshot', 'safety'],
    ['服务器', '电脑', '其他设备', '主机', '连接', 'devices', 'host', 'remote'],
  ];

  function expandQueryTokens(rawQuery) {
    const q = String(rawQuery || '').trim().toLowerCase();
    if (!q) return [];
    const tokens = [q];
    for (const group of GUIDE_SYNONYMS) {
      if (group.some(word => q.includes(word) || word.includes(q))) {
        for (const alias of group) {
          if (!tokens.includes(alias)) tokens.push(alias);
        }
      }
    }
    return tokens;
  }

  function htmlEsc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatInlineCode(str) {
    return htmlEsc(str).replace(/`([^`]+)`/g, '<code>$1</code>');
  }

  function isEn(lang) {
    return lang === 'en';
  }

  function defaultLang() {
    return typeof root.anyIsEn === 'function' && root.anyIsEn() ? 'en' : 'zh-CN';
  }

  function pick(lang, zh, en) {
    return isEn(lang) ? (en || zh) : zh;
  }

  // ===== Progress Persistence (5 states: unseen / viewed / in_progress / completed / skipped) =====
  const STATES_KEY = 'any_guide_states_v1';

  function getDefaultStorage() {
    try {
      return typeof localStorage !== 'undefined' ? localStorage : null;
    } catch (e) {
      return null;
    }
  }

  function emptyProgress() {
    return { visitedModules: [], completedTours: [], lastModuleId: '' };
  }

  function loadGuideMeta(storage) {
    const store = storage || getDefaultStorage();
    if (!store) return { moduleStates: {}, lastSteps: {} };
    try {
      const raw = store.getItem(STATES_KEY);
      if (!raw) return { moduleStates: {}, lastSteps: {} };
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return { moduleStates: {}, lastSteps: {} };
      return {
        moduleStates: parsed.moduleStates && typeof parsed.moduleStates === 'object' ? Object.assign({}, parsed.moduleStates) : {},
        lastSteps: parsed.lastSteps && typeof parsed.lastSteps === 'object' ? Object.assign({}, parsed.lastSteps) : {},
      };
    } catch (e) {
      return { moduleStates: {}, lastSteps: {} };
    }
  }

  function saveGuideMeta(meta, storage) {
    const store = storage || getDefaultStorage();
    if (!store) return;
    try {
      store.setItem(STATES_KEY, JSON.stringify({
        moduleStates: meta?.moduleStates && typeof meta.moduleStates === 'object' ? meta.moduleStates : {},
        lastSteps: meta?.lastSteps && typeof meta.lastSteps === 'object' ? meta.lastSteps : {},
      }));
    } catch (e) {}
  }

  function loadGuideProgress(storage) {
    const store = storage || getDefaultStorage();
    if (!store) return emptyProgress();
    try {
      const raw = store.getItem(PROGRESS_KEY);
      if (!raw) return emptyProgress();
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return emptyProgress();
      return {
        visitedModules: Array.isArray(parsed.visitedModules) ? [...new Set(parsed.visitedModules.map(String))] : [],
        completedTours: Array.isArray(parsed.completedTours) ? [...new Set(parsed.completedTours.map(String))] : [],
        lastModuleId: typeof parsed.lastModuleId === 'string' ? parsed.lastModuleId : '',
      };
    } catch (e) {
      return emptyProgress();
    }
  }

  function saveGuideProgress(progress, storage) {
    const store = storage || getDefaultStorage();
    if (!store) return;
    try {
      store.setItem(PROGRESS_KEY, JSON.stringify({
        visitedModules: Array.isArray(progress?.visitedModules) ? progress.visitedModules : [],
        completedTours: Array.isArray(progress?.completedTours) ? progress.completedTours : [],
        lastModuleId: typeof progress?.lastModuleId === 'string' ? progress.lastModuleId : '',
      }));
    } catch (e) {}
  }

  function getModuleState(progress, moduleId, storage) {
    const meta = loadGuideMeta(storage);
    const st = progress?.moduleStates?.[moduleId] || meta.moduleStates?.[moduleId];
    if (['unseen', 'viewed', 'in_progress', 'completed', 'skipped'].includes(st)) return st;
    if (progress?.completedTours?.includes(moduleId)) return 'completed';
    if (progress?.visitedModules?.includes(moduleId)) return 'viewed';
    return 'unseen';
  }

  function setModuleState(moduleId, state, storage) {
    if (!moduleId || !['unseen', 'viewed', 'in_progress', 'completed', 'skipped'].includes(state)) {
      return loadGuideProgress(storage);
    }
    const prog = loadGuideProgress(storage);
    const meta = loadGuideMeta(storage);
    meta.moduleStates[moduleId] = state;
    if (state !== 'unseen' && !prog.visitedModules.includes(moduleId)) prog.visitedModules.push(moduleId);
    if (state === 'completed' && !prog.completedTours.includes(moduleId)) prog.completedTours.push(moduleId);
    if (state !== 'completed') prog.completedTours = prog.completedTours.filter(id => id !== moduleId);
    prog.lastModuleId = moduleId;
    saveGuideMeta(meta, storage);
    saveGuideProgress(prog, storage);
    return prog;
  }

  function getModuleLastStep(moduleId, storage) {
    const meta = loadGuideMeta(storage);
    return Number(meta.lastSteps?.[moduleId]) || 0;
  }

  function setModuleLastStep(moduleId, step, storage) {
    if (!moduleId) return;
    const meta = loadGuideMeta(storage);
    meta.lastSteps[moduleId] = Math.max(0, Number(step) || 0);
    saveGuideMeta(meta, storage);
  }

  function markModuleVisited(moduleId, storage) {
    if (!moduleId) return loadGuideProgress(storage);
    const prog = loadGuideProgress(storage);
    if (!prog.visitedModules.includes(moduleId)) prog.visitedModules.push(moduleId);
    // Opening a module marks it "viewed" ONLY — never promotes to "completed".
    const cur = getModuleState(prog, moduleId, storage);
    if (cur === 'unseen') {
      const meta = loadGuideMeta(storage);
      meta.moduleStates[moduleId] = 'viewed';
      saveGuideMeta(meta, storage);
    }
    prog.lastModuleId = moduleId;
    saveGuideProgress(prog, storage);
    return prog;
  }

  function markTourCompleted(tourId, storage) {
    if (!tourId) return loadGuideProgress(storage);
    const prog = loadGuideProgress(storage);
    if (!prog.completedTours.includes(tourId)) prog.completedTours.push(tourId);
    if (GUIDE_MODULES.some(m => m.id === tourId)) {
      const meta = loadGuideMeta(storage);
      meta.moduleStates[tourId] = 'completed';
      saveGuideMeta(meta, storage);
    }
    saveGuideProgress(prog, storage);
    return prog;
  }

  function resetGuideProgress(storage) {
    const store = storage || getDefaultStorage();
    if (store) {
      try { store.removeItem(PROGRESS_KEY); } catch (e) {}
      try { store.removeItem(STATES_KEY); } catch (e) {}
    }
    return emptyProgress();
  }

  // ===== Filtering (with Synonym Expansion + Glossary Match) =====
  function filterGuideModules(query, lang) {
    const tokens = expandQueryTokens(query);
    if (!tokens.length) return GUIDE_MODULES.slice();
    return GUIDE_MODULES.filter(mod => {
      const hay = [
        mod.id,
        mod.title,
        mod.titleEn,
        mod.summary,
        mod.summaryEn,
        mod.badge,
        mod.badgeEn,
        ...(mod.keywords || []),
        ...((mod.tutorial && mod.tutorial.commands) || []),
        ...((mod.tutorial && mod.tutorial.shortcuts) || []),
        ...((mod.tutorial && mod.tutorial.steps) || []),
        ...((mod.tutorial && mod.tutorial.stepsEn) || []),
        ...(mod.demoSteps || []).flatMap(s => [s.label, s.labelEn, s.caption, s.captionEn]),
      ].join(' ').toLowerCase();
      return tokens.some(tok => hay.includes(tok));
    });
  }

  function filterGlossaryTerms(query) {
    const tokens = expandQueryTokens(query);
    if (!tokens.length) return GLOSSARY_TERMS.slice();
    return GLOSSARY_TERMS.filter(item => {
      const hay = [item.term, item.zh, item.en, item.desc, item.descEn].join(' ').toLowerCase();
      return tokens.some(tok => hay.includes(tok));
    });
  }

  // ===== Pure Demo Timeline Controller =====
  function createDemoController(options) {
    const opts = options || {};
    const stepCount = Math.max(1, Number(opts.stepCount) || 4);
    const intervalMs = Math.max(400, Number(opts.intervalMs) || 3400);
    const reducedMotion = Boolean(opts.reducedMotion);
    const onChange = typeof opts.onChange === 'function' ? opts.onChange : () => {};

    let step = 0;
    let playing = !reducedMotion;
    let timer = null;
    let destroyed = false;

    function clearTimer() {
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
    }

    function schedule() {
      clearTimer();
      if (!playing || destroyed) return;
      timer = setInterval(() => {
        if (destroyed || !playing) return;
        step = (step + 1) % stepCount;
        emit();
      }, intervalMs);
    }

    function emit() {
      onChange({ step, playing, stepCount });
    }

    function pause() {
      playing = false;
      clearTimer();
      emit();
    }

    function play() {
      if (destroyed) return;
      playing = true;
      schedule();
      emit();
    }

    function toggle() {
      if (playing) pause();
      else play();
    }

    function goTo(idx) {
      const clamped = Math.max(0, Math.min(stepCount - 1, Number(idx) || 0));
      step = clamped;
      playing = false;
      clearTimer();
      emit();
    }

    function next() {
      step = (step + 1) % stepCount;
      playing = false;
      clearTimer();
      emit();
    }

    function prev() {
      step = (step - 1 + stepCount) % stepCount;
      playing = false;
      clearTimer();
      emit();
    }

    function replay() {
      step = 0;
      playing = !reducedMotion;
      if (playing) schedule();
      else clearTimer();
      emit();
    }

    function destroy() {
      destroyed = true;
      playing = false;
      clearTimer();
    }

    if (playing) schedule();

    return {
      getState: () => ({ step, playing, stepCount }),
      play,
      pause,
      toggle,
      next,
      prev,
      goTo,
      replay,
      destroy,
    };
  }

  // ===== Pure Spotlight Walkthrough Controller =====
  function createSpotlightController(options) {
    const opts = options || {};
    const steps = Array.isArray(opts.steps) ? opts.steps : [];
    const resolveTarget = typeof opts.resolveTarget === 'function' ? opts.resolveTarget : () => null;
    const onRender = typeof opts.onRender === 'function' ? opts.onRender : () => {};
    const onExit = typeof opts.onExit === 'function' ? opts.onExit : () => {};
    const onComplete = typeof opts.onComplete === 'function' ? opts.onComplete : () => {};

    let active = false;
    let index = 0;
    let lastFallback = false;

    function renderCurrent() {
      if (!active || !steps.length) return;
      const step = steps[index];
      try {
        if (typeof step.prepare === 'function') step.prepare();
      } catch (e) {}
      let resolved = null;
      try {
        resolved = resolveTarget(step);
      } catch (e) {
        resolved = null;
      }
      const validRect = resolved && resolved.rect && resolved.rect.width > 0 && resolved.rect.height > 0;
      lastFallback = !validRect;
      onRender({
        active: true,
        index,
        total: steps.length,
        step,
        target: validRect ? resolved : null,
        fallbackCentered: lastFallback,
      });
    }

    function start(startIdx) {
      if (!steps.length) return false;
      active = true;
      index = Math.max(0, Math.min(steps.length - 1, Number(startIdx) || 0));
      renderCurrent();
      return true;
    }

    function goTo(idx) {
      if (!active || !steps.length) return;
      index = Math.max(0, Math.min(steps.length - 1, Number(idx) || 0));
      renderCurrent();
    }

    function next() {
      if (!active) return;
      if (index + 1 >= steps.length) {
        active = false;
        onComplete();
        onExit('complete');
        return;
      }
      index += 1;
      renderCurrent();
    }

    function prev() {
      if (!active || index <= 0) return;
      index -= 1;
      renderCurrent();
    }

    function skip() {
      next();
    }

    function exit(reason) {
      if (!active) return;
      active = false;
      onExit(reason || 'exit');
    }

    function destroy() {
      if (active) exit('destroy');
    }

    return {
      getState: () => ({ active, index, total: steps.length, fallbackCentered: lastFallback }),
      start,
      goTo,
      next,
      prev,
      skip,
      exit,
      refresh: renderCurrent,
      destroy,
    };
  }

  // ===== Semantic Animated Demo Scenes (7 modules × 4 steps) =====
  function renderDemoStageHtml(moduleId, stepIndex, lang) {
    const s = Math.max(0, Math.min(3, Number(stepIndex) || 0));
    const t = (zh, en) => htmlEsc(pick(lang, zh, en));

    if (moduleId === 'quickstart') {
      return (
        '<div class="gd-scene gd-scene-quickstart" data-demo-module="quickstart" data-demo-step="' + s + '">'
        + '<div class="gd-window">'
        +   '<div class="gd-sidebar">'
        +     '<div class="gd-nav-tabs">'
        +       '<span class="gd-pill' + (s === 3 ? ' is-focus' : '') + '">' + t('会话', 'Sessions') + '</span>'
        +       '<span class="gd-pill' + (s <= 2 ? ' is-focus' : '') + '">' + t('联系人', 'Contacts') + '</span>'
        +     '</div>'
        +     '<div class="gd-side-row' + (s === 0 ? ' is-pulse' : '') + '"><span>' + t('全部联系人', 'All Contacts') + '</span><b class="gd-btn-mini' + (s === 0 ? ' is-pri' : '') + '">＋ ' + t('接入', 'Connect') + '</b></div>'
        +     '<div class="gd-contact-mini' + (s >= 2 ? ' is-ready' : '') + '"><i style="--dot:#ba6044"></i><span>Claude Code</span><em>' + (s >= 2 ? t('已就绪', 'Ready') : t('已发现', 'Found')) + '</em></div>'
        +     '<div class="gd-contact-mini' + (s >= 2 ? ' is-ready' : '') + '"><i style="--dot:#168066"></i><span>Codex CLI</span><em>' + (s >= 2 ? t('已就绪', 'Ready') : t('已发现', 'Found')) + '</em></div>'
        +   '</div>'
        +   '<div class="gd-canvas">'
        +     (s === 0
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('接入向导 · 选择类型', 'Connection Wizard') + '</div>'
            + '<div class="gd-grid-2"><div class="gd-tile is-selected"><b>' + t('本机 Harness', 'Local Harness') + '</b><small>CLI / ACP / MCP</small></div>'
            + '<div class="gd-tile"><b>' + t('邀请协作者', 'Invite Guests') + '</b><small>' + t('链接与二维码', 'Link & QR') + '</small></div></div></div>'
          : s === 1
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('自动扫描本机已安装工具…', 'Scanning installed local tools…') + '</div>'
            + '<div class="gd-scan-list">'
            +   '<div class="gd-scan-row is-found"><span>Claude Code</span><span class="gd-tag">CLI</span><span class="gd-check">✓</span></div>'
            +   '<div class="gd-scan-row is-found"><span>OpenAI Codex</span><span class="gd-tag">CLI</span><span class="gd-check">✓</span></div>'
            +   '<div class="gd-scan-row"><span>Cursor / Antigravity</span><span class="gd-tag">MCP</span><span class="gd-check">' + t('配置', 'Setup') + '</span></div>'
            + '</div></div>'
          : s === 2
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('验证通过 · 直接复用本机账号', 'Verified · Native Login Reused') + '</div>'
            + '<div class="gd-verify-badges">'
            +   '<span class="gd-ok-pill">✓ Claude Code · ' + t('登录态正常', 'Signed in') + '</span>'
            +   '<span class="gd-ok-pill">✓ Codex · ' + t('可执行', 'Ready') + '</span>'
            + '</div><div class="gd-sub-note">' + t('无需 API Key，不经第三方中转。', 'No API key required; runs locally.') + '</div></div>'
          : '<div class="gd-chat-mini is-enter">'
            +   '<div class="gd-msg is-me"><b>' + t('你', 'You') + '</b><span>' + t('请简短回复「已就绪」，确认我们可以开始协作。', 'Reply "Ready" to verify collaboration.') + '</span></div>'
            +   '<div class="gd-msg is-ai" style="--dot:#ba6044"><b>Claude</b><span>' + t('已就绪，已读取当前项目目录。', 'Ready — workspace folder detected.') + '</span></div>'
            +   '<div class="gd-msg is-ai" style="--dot:#168066"><b>Codex</b><span>' + t('已就绪，随时可以开始讨论或改代码。', 'Ready to discuss or implement.') + '</span></div>'
            + '</div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    if (moduleId === 'collab') {
      return (
        '<div class="gd-scene gd-scene-collab" data-demo-module="collab" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col">'
        +   '<div class="gd-topbar">'
        +     '<span class="gd-folder-chip">📁 AnY-app <small>main</small></span>'
        +     '<div class="gd-roster">'
        +       '<span class="gd-avatar' + (s >= 2 ? ' is-busy' : '') + '" style="--dot:#ba6044">Claude</span>'
        +       '<span class="gd-avatar' + (s === 1 || s >= 2 ? ' is-focus' : '') + '" style="--dot:#168066">Codex</span>'
        +       '<span class="gd-avatar" style="--dot:#3468cf">Kimi</span>'
        +     '</div>'
        +   '</div>'
        +   '<div class="gd-chat-mini">'
        +     (s === 0
          ? '<div class="gd-project-split is-enter">'
            + '<div class="gd-proj-box is-selected"><b>📁 web-app</b><small>' + t('会话 1：接口设计', 'Room 1: API Design') + '</small><small>' + t('会话 2：性能排查', 'Room 2: Perf Debug') + '</small></div>'
            + '<div class="gd-proj-box"><b>📁 docs-site</b><small>' + t('会话 3：发布文案', 'Room 3: Launch Copy') + '</small></div>'
            + '</div>'
          : s === 1
          ? '<div class="gd-msg is-me is-enter"><b>' + t('你', 'You') + '</b><span><mark class="gd-mention">@codex</mark> ' + t('帮我核查 login.py 的边界条件', 'Check edge cases in login.py') + '</span></div>'
            + '<div class="gd-route-bar is-enter">' + t('本条消息请 Codex 回复', 'Codex is asked to reply to this message') + '</div>'
          : s === 2
          ? '<div class="gd-msg is-ai is-enter" style="--dot:#ba6044"><b>Claude</b><span>' + t('架构视角：建议把鉴权抽成独立中间件。', 'Architecture: extract auth middleware.') + '</span></div>'
            + '<div class="gd-msg is-ai is-enter" style="--dot:#168066"><b>Codex</b><span>' + t('实现视角：发现 2 处空 token 未拦截，可补单测。', 'Code: found 2 missing empty-token checks.') + '</span></div>'
            + '<div class="gd-route-bar">' + t('共用同一会话上下文 · 各 AI 底层记忆独立', 'Shared room context · independent agent memories') + '</div>'
          : '<div class="gd-quote-box is-enter"><span>↩ ' + t('引用 Claude：把鉴权抽成独立中间件…', 'Quoting Claude: extract auth middleware…') + '</span></div>'
            + '<div class="gd-msg is-me is-enter"><b>' + t('你', 'You') + '</b><span>' + t('这部分怎么兼容老版本客户端？', 'How do we keep legacy clients compatible?') + '</span></div>'
            + '<div class="gd-route-bar">' + t('自动定向回复 Claude · 支持 /compact 单独压缩上下文', 'Auto-targets Claude · /compact per agent') + '</div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    if (moduleId === 'debate') {
      return (
        '<div class="gd-scene gd-scene-debate" data-demo-module="debate" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col">'
        +   '<div class="gd-debate-ribbon">'
        +     '<span class="gd-phase' + (s === 0 ? ' is-on' : '') + '">' + t('设定议题', 'Setup') + '</span>'
        +     '<span class="gd-phase' + (s === 1 ? ' is-on' : '') + '">' + t('R1 盲答', 'R1 Blind') + '</span>'
        +     '<span class="gd-phase' + (s === 2 ? ' is-on' : '') + '">' + t('R2 互评', 'R2 Critique') + '</span>'
        +     '<span class="gd-phase' + (s === 3 ? ' is-on' : '') + '">' + t('总结落锤', 'Summary') + '</span>'
        +   '</div>'
        +   '<div class="gd-debate-body">'
        +     (s === 0
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('发起多 AI 论道', 'Start Multi-AI Debate') + '</div>'
            + '<div class="gd-kv"><span>' + t('议题', 'Topic') + '</span><b>' + t('热更新采用增量包还是全量安装包？', 'Incremental bundle vs full installer?') + '</b></div>'
            + '<div class="gd-kv"><span>' + t('参辩', 'Members') + '</span><b>Claude · Codex · Kimi</b></div>'
            + '<div class="gd-kv"><span>' + t('总结人', 'Chair') + '</span><b>Claude · ' + t('最多 3 轮', 'Max 3 rounds') + '</b></div></div>'
          : s === 1
          ? '<div class="gd-blind-grid is-enter">'
            + '<div class="gd-blind-card" style="--dot:#ba6044"><b>Claude</b><small>' + t('独立作答中 · 互不可见', 'Answering blindly') + '</small><p>' + t('推荐增量包 + ABI 校验，提速 10 倍。', 'Incremental bundle + ABI gate: 10x faster.') + '</p></div>'
            + '<div class="gd-blind-card" style="--dot:#168066"><b>Codex</b><small>' + t('独立作答中 · 互不可见', 'Answering blindly') + '</small><p>' + t('需带哈希校验与自动回滚防砖。', 'Needs SHA-256 + rollback safety.') + '</p></div>'
            + '</div>'
          : s === 2
          ? '<div class="gd-chat-mini is-enter">'
            + '<div class="gd-msg is-ai" style="--dot:#168066"><b>Codex · R2</b><span>' + t('同意 Claude 的 ABI 门禁，但便携版缺写权限时应自动降级全量包。', 'Agree on ABI gate, but add fallback for read-only portable dirs.') + '</span></div>'
            + '<div class="gd-msg is-skip"><b>Kimi · R2</b><span>' + t('无新增分歧，本轮自动跳过。', 'No new objections — skipped automatically.') + '</span></div>'
            + '</div>'
          : '<div class="gd-summary-box is-enter">'
            + '<div class="gd-summary-head">★ ' + t('总结人 · Claude 输出结论', 'Chair Summary · Claude') + '</div>'
            + '<ul><li>' + t('默认启用增量热更新 + SHA-256 校验与启动回滚', 'Ship verified incremental bundles with rollback') + '</li>'
            + '<li>' + t('原生依赖变更或便携版无权限时自动回退全量包', 'Fallback to full installer on ABI bump or read-only dir') + '</li></ul>'
            + '<div class="gd-route-bar">' + t('支持 /debate-finish 提前收尾 · /debate-continue 追加续论', '/debate-finish early · /debate-continue for follow-up') + '</div></div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    if (moduleId === 'safety') {
      return (
        '<div class="gd-scene gd-scene-safety" data-demo-module="safety" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col">'
        +   '<div class="gd-topbar">'
        +     '<span class="gd-mode-pill ' + (s === 0 ? 'is-discuss' : 'is-work') + '">' + (s === 0 ? t('讨论模式 · 只读保护', 'Discuss · Read-only') : t('干活模式 · 护栏开启', 'Work · Guarded')) + '</span>'
        +     '<span class="gd-tag">' + (s >= 2 ? t('🔒 文件锁生效中', '🔒 File Lock Active') : t('权限受控', 'Scoped Permissions')) + '</span>'
        +   '</div>'
        +   '<div class="gd-safety-body">'
        +     (s === 0
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('讨论模式：只出方案，不改文件', 'Discuss Mode: Plan First, Zero File Edits') + '</div>'
            + '<div class="gd-safe-row"><span>Claude / Codex</span><span class="gd-ok-pill">' + t('受支持调用自动只读', 'Read-only enforced') + '</span></div>'
            + '<div class="gd-sub-note">' + t('放心头脑风暴，确认方案后再放行修改。', 'Brainstorm safely before granting write access.') + '</div></div>'
          : s === 1
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('干活模式 + 成员级权限开关', 'Work Mode + Per-Member Permissions') + '</div>'
            + '<div class="gd-safe-row"><span>Codex</span><span class="gd-toggle is-on">' + t('允许干活 ✓', 'Allow Work ✓') + '</span></div>'
            + '<div class="gd-safe-row"><span>Claude</span><span class="gd-toggle">' + t('仅参与评审', 'Review Only') + '</span></div></div>'
          : s === 2
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('文件锁防冲突', 'File Lock Prevents Conflicts') + '</div>'
            + '<div class="gd-lock-row"><code>bridge/updater.py</code><span class="gd-lock-badge">' + t('🔒 Codex 编辑中', '🔒 Locked by Codex') + '</span></div>'
            + '<div class="gd-lock-row"><code>static/app.css</code><span class="gd-lock-badge is-user">' + t('🔒 我在改…（已锁定）', '🔒 Locked by You') + '</span></div>'
            + '<div class="gd-sub-note">' + t('其他 AI 请求改同一文件会被安全拦住，避免互相覆盖。', 'Concurrent writes to locked files are blocked automatically.') + '</div></div>'
          : '<div class="gd-diff-box is-enter">'
            + '<div class="gd-diff-head"><span>Step #4 · <code>bridge/updater.py</code> (+12 / -3)</span><b class="gd-undo-btn">↶ ' + t('撤回此步', 'Undo Step') + '</b></div>'
            + '<div class="gd-diff-line is-del">- timeout = 5</div>'
            + '<div class="gd-diff-line is-add">+ timeout = max(5, configured_timeout)</div>'
            + '<div class="gd-sub-note">' + t('写入私有 Git 索引，不污染你的 git status。', 'Stored in private Git index — git status stays clean.') + '</div></div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    if (moduleId === 'models-skills') {
      return (
        '<div class="gd-scene gd-scene-models" data-demo-module="models-skills" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col">'
        +   '<div class="gd-models-body">'
        +     (s === 0
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('单成员独立切模型，不阻塞忙成员', 'Per-Member Model Switching') + '</div>'
            + '<div class="gd-safe-row"><span>Claude</span><span class="gd-tag is-busy">' + t('运行中锁定', 'Busy · Locked') + '</span></div>'
            + '<div class="gd-safe-row"><span>Codex</span><span class="gd-ok-pill">gpt-5.4 · high ▾</span></div>'
            + '<div class="gd-sub-note">' + t('随时给空闲成员换模型与思考强度。', 'Adjust idle agents without interrupting active work.') + '</div></div>'
          : s === 1
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('扩展中心 · 技能 / 插件 / MCP', 'Extensions · Skills / Plugins / MCP') + '</div>'
            + '<div class="gd-chip-row"><span class="gd-pill is-focus">' + t('技能 (6)', 'Skills (6)') + '</span><span class="gd-pill">' + t('插件 (2)', 'Plugins (2)') + '</span><span class="gd-pill">MCP (3)</span></div>'
            + '<div class="gd-scan-row is-found"><span>code-review-checklist</span><span class="gd-tag">' + t('项目', 'Project') + '</span></div>'
            + '<div class="gd-scan-row is-found"><span>systematic-debugging</span><span class="gd-tag">' + t('个人', 'User') + '</span></div></div>'
          : s === 2
          ? '<div class="gd-slash-pop is-enter">'
            + '<div class="gd-slash-item is-active"><code>/debate</code><span>' + t('发起多 AI 论道', 'Start multi-AI debate') + '</span></div>'
            + '<div class="gd-slash-item"><code>/mode work</code><span>' + t('切换干活模式', 'Switch to Work mode') + '</span></div>'
            + '<div class="gd-slash-item"><code>/compact</code><span>' + t('压缩成员上下文', 'Compact context') + '</span></div>'
            + '<div class="gd-slash-input">/de<span class="gd-caret"></span></div></div>'
          : '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('与原生终端无缝交接', 'Seamless Native Terminal Handoff') + '</div>'
            + '<div class="gd-term-line">$ /handoff codex  →  <code>codex resume 019a...</code></div>'
            + '<div class="gd-term-line">$ /return codex   →  ' + t('已收回到 AnY 会话', 'Resumed inside AnY') + '</div>'
            + '<div class="gd-sub-note">' + t('保留底层上下文，想用原生 CLI 时随时切出去。', 'Keep full native context when stepping into your CLI.') + '</div></div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    if (moduleId === 'remote-invite') {
      return (
        '<div class="gd-scene gd-scene-remote" data-demo-module="remote-invite" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col">'
        +   '<div class="gd-remote-body">'
        +     (s === 0
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('主机网络访问模式', 'Host Network Access Mode') + '</div>'
            + '<div class="gd-grid-3">'
            +   '<div class="gd-tile"><b>' + t('仅本机', 'Local') + '</b><small>127.0.0.1</small></div>'
            +   '<div class="gd-tile is-selected"><b>' + t('私有网络 / 自建', 'Private / Self-hosted') + '</b><small>' + t('局域网 / 反代域名', 'LAN / Custom URL') + '</small></div>'
            +   '<div class="gd-tile"><b>' + t('AnY 加密云中继', 'AnY Cloud Relay') + '</b><small>' + t('免配置公网直连', 'Zero-config HTTPS') + '</small></div>'
            + '</div></div>'
          : s === 1
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('邀请协作者 · 单会话权限隔离', 'Invite Guest · Per-Room Permissions') + '</div>'
            + '<div class="gd-invite-split">'
            +   '<div class="gd-qr-mock" aria-hidden="true"><span></span><span></span><span></span><span></span></div>'
            +   '<div class="gd-perm-list"><div>✓ ' + t('读取当前会话消息', 'Read this room') + '</div><div>✓ ' + t('参与发言讨论', 'Send messages') + '</div><div>☐ ' + t('唤起指定 AI（可选）', 'Trigger AI (optional)') + '</div></div>'
            + '</div></div>'
          : s === 2
          ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('挂载其他设备上的 Harness', 'Mount Remote Harness') + '</div>'
            + '<div class="gd-bridge-flow">'
            +   '<span class="gd-node-box">' + t('你的 AnY 主机', 'Your AnY Host') + '</span>'
            +   '<span class="gd-arrow">⇄ ' + t('加密凭证 · 无需入站端口', 'Token · No inbound port') + ' ⇄</span>'
            +   '<span class="gd-node-box">' + t('同事的成员连接端', 'Peer Connector') + '</span>'
            + '</div></div>'
          : '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('配对「我的设备」', 'Pair Personal Device') + '</div>'
            + '<div class="gd-code-pair"><span class="gd-digits">4 8 2 · 9 1 7</span><span class="gd-ok-pill">' + t('批准登录 · 30天有效', 'Approve · 30d TTL') + '</span></div>'
            + '<div class="gd-sub-note">' + t('手机扫码或输入 6 位码，随时查看进度、审批工具操作，怀疑泄露可一键撤销。', 'Control sessions & approvals from phone; revoke anytime.') + '</div></div>')
        +   '</div>'
        + '</div></div>'
      );
    }

    // Default: board-shortcuts
    return (
      '<div class="gd-scene gd-scene-board" data-demo-module="board-shortcuts" data-demo-step="' + s + '">'
      + '<div class="gd-window gd-window-col">'
      +   '<div class="gd-board-body">'
      +     (s === 0
        ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('会议目标（自动注入每次 AI 调用）', 'Room Goal (Injected on Every AI Turn)') + '</div>'
          + '<div class="gd-goal-box">' + t('完成 2.8 版应用内动态教学与官网 CLI 文档，确保全端同步且零死链。', 'Ship in-app dynamic guide and website CLI docs with zero broken links.') + '</div></div>'
        : s === 1
        ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('人机共享看板 · 待办与公告', 'Shared Board · Todos & Notes') + '</div>'
          + '<div class="gd-todo-row is-done">☑ ' + t('完成 7 大功能动态演示脚本', 'Finalize 7 feature demo scripts') + '</div>'
          + '<div class="gd-todo-row">☐ ' + t('补充官网 cli.html 命令速查', 'Publish website cli.html reference') + '</div>'
          + '<div class="gd-todo-row is-note">📌 ' + t('公告：教学入口只放在设置内', 'Note: Guide lives strictly inside Settings') + '</div></div>'
        : s === 2
        ? '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('一键整理并落盘 → 产出栏', 'Wrap Up → Output Artifacts') + '</div>'
          + '<div class="gd-scan-row is-found"><span>📄 wrapup-2026-12-10.md</span><span class="gd-ok-pill">' + t('已落盘', 'Saved') + '</span></div>'
          + '<div class="gd-sub-note">' + t('自动提炼讨论结论、已修改文件与未完成待办。', 'Captures summary, changed files, and open action items.') + '</div></div>'
        : '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + t('高频效率快捷键', 'Essential Shortcuts') + '</div>'
          + '<div class="gd-kbd-grid">'
          +   '<div><kbd>Ctrl+K</kbd><span>' + t('搜索会话', 'Search') + '</span></div>'
          +   '<div><kbd>Ctrl+B</kbd><span>' + t('左侧栏', 'Sidebar') + '</span></div>'
          +   '<div><kbd>Ctrl+\\</kbd><span>' + t('右侧看板', 'Inspector') + '</span></div>'
          +   '<div><kbd>Ctrl+F</kbd><span>' + t('搜消息', 'Find') + '</span></div>'
          + '</div></div>')
      +   '</div>'
      + '</div></div>'
    );
  }

  // ===== Live Spotlight DOM Runner =====
  let activeSpotlight = null;

  function isElementVisible(el) {
    if (!el || typeof el.getBoundingClientRect !== 'function') return false;
    if (el.hidden) return false;
    try {
      const style = typeof getComputedStyle === 'function' ? getComputedStyle(el) : null;
      if (style && (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0')) return false;
      const rect = el.getBoundingClientRect();
      if (!(rect.width > 0 && rect.height > 0)) return false;
      const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
      const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
      if (rect.right <= 0 || rect.left >= vw || rect.bottom <= 0 || rect.top >= vh) return false;
      return true;
    } catch (e) {
      return false;
    }
  }

  function isSideInspectorOpen() {
    if (typeof document === 'undefined') return false;
    const side = document.getElementById('side');
    return Boolean(
      (side && side.classList && side.classList.contains('on'))
      || (document.body && document.body.classList && document.body.classList.contains('meeting-side-docked'))
    );
  }

  function applyStepPrepare(prepareSpec, snapshot) {
    if (!prepareSpec || typeof document === 'undefined') return false;
    let animated = false;
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    if (prepareSpec.nav) {
      if (typeof root.switchNavPane === 'function') {
        root.switchNavPane(prepareSpec.nav);
      } else {
        const btn = document.getElementById(prepareSpec.nav === 'contacts' ? 'navContactsButton' : 'navSessionsButton');
        if (btn && typeof btn.click === 'function') btn.click();
      }
      if (vw < 850 && document.body && !document.body.classList.contains('nav-open')) {
        snapshot.openedMobileNav = true;
        document.body.classList.add('nav-open');
        animated = true;
      } else if (document.body && document.body.classList.contains('nav-collapsed')) {
        snapshot.uncollapsedNav = true;
        const toggle = document.getElementById('navToggle');
        if (toggle && typeof toggle.click === 'function') toggle.click();
        animated = true;
      }
    }
    if (prepareSpec.side) {
      const wasOpen = isSideInspectorOpen();
      if (!wasOpen) {
        snapshot.openedSide = true;
        animated = true;
      }
      if (typeof root.openInspectorTab === 'function') {
        root.openInspectorTab(prepareSpec.side);
      } else {
        if (!wasOpen && typeof root.setMeetingSide === 'function') root.setMeetingSide(true);
        const tabBtn = document.querySelector('[data-side-tab="' + prepareSpec.side + '"]');
        if (tabBtn && typeof tabBtn.click === 'function') tabBtn.click();
      }
    }
    return animated;
  }

  function restorePrepareSnapshot(snapshot) {
    if (!snapshot || typeof document === 'undefined') return;
    if (snapshot.openedSide) {
      const sideDocked = Boolean(document.body && document.body.classList && document.body.classList.contains('meeting-side-docked'));
      if (!sideDocked) {
        if (typeof root.setMeetingSide === 'function') root.setMeetingSide(false);
        else {
          const closeBtn = document.getElementById('sideX');
          if (closeBtn && typeof closeBtn.click === 'function') closeBtn.click();
        }
      }
    }
    if (snapshot.openedMobileNav && document.body) {
      document.body.classList.remove('nav-open');
    }
    if (snapshot.uncollapsedNav && document.body && !document.body.classList.contains('nav-collapsed')) {
      const navClose = document.getElementById('navClose');
      if (navClose && typeof navClose.click === 'function') navClose.click();
    }
  }

  function stopTour() {
    if (activeSpotlight) {
      const inst = activeSpotlight;
      activeSpotlight = null;
      inst.destroy();
    }
  }

  function startTour(tourId, options) {
    if (typeof document === 'undefined') return false;
    stopTour();

    const opts = options || {};
    const lang = opts.lang || defaultLang();
    const isQuick = tourId === 'quick';
    const mod = isQuick ? null : GUIDE_MODULES.find(m => m.id === tourId);
    const rawSteps = isQuick ? QUICK_TOUR_STEPS : (mod ? mod.tourSteps : []);
    if (!rawSteps.length) return false;

    const tourLabel = isQuick
      ? pick(lang, '新手全景导览', 'Quick Interface Tour')
      : pick(lang, mod.title, mod.titleEn);

    if (typeof opts.onCloseModal === 'function') opts.onCloseModal();
    else if (typeof root.hideModal === 'function') root.hideModal();

    const snapshot = { openedSide: false, uncollapsedNav: false, openedMobileNav: false };
    let settleTimer = null;
    const overlay = document.createElement('div');
    overlay.className = 'guide-spotlight-root';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', tourLabel);
    overlay.innerHTML =
      '<div class="guide-spotlight-backdrop"></div>'
      + '<div class="guide-spotlight-ring" hidden></div>'
      + '<div class="guide-spotlight-card" tabindex="-1"></div>';
    document.body.appendChild(overlay);

    const ringEl = overlay.querySelector('.guide-spotlight-ring');
    const cardEl = overlay.querySelector('.guide-spotlight-card');

    const steps = rawSteps.map(s => Object.assign({}, s, {
      prepare: () => {
        const animated = applyStepPrepare(s.prepare, snapshot);
        if (animated) {
          if (settleTimer) clearTimeout(settleTimer);
          settleTimer = setTimeout(() => {
            settleTimer = null;
            if (activeSpotlight === ctrl) ctrl.refresh();
          }, 250);
        }
      },
    }));

    function placeCard(rect) {
      const vw = window.innerWidth || 1024;
      const vh = window.innerHeight || 768;
      const cw = Math.min(360, vw - 24);
      cardEl.style.width = cw + 'px';
      const ch = cardEl.offsetHeight || 200;
      if (overlay.classList) overlay.classList.toggle('is-fallback', !rect);

      if (!rect) {
        ringEl.hidden = true;
        cardEl.classList.add('is-centered');
        cardEl.style.left = Math.max(12, Math.round((vw - cw) / 2)) + 'px';
        cardEl.style.top = Math.max(12, Math.round((vh - ch) / 2)) + 'px';
        return;
      }

      const pad = 6;
      const rx = Math.max(4, rect.left - pad);
      const ry = Math.max(4, rect.top - pad);
      const rw = Math.min(vw - rx - 4, rect.width + pad * 2);
      const rh = Math.min(vh - ry - 4, rect.height + pad * 2);

      ringEl.hidden = false;
      ringEl.style.left = rx + 'px';
      ringEl.style.top = ry + 'px';
      ringEl.style.width = rw + 'px';
      ringEl.style.height = rh + 'px';

      cardEl.classList.remove('is-centered');
      const gap = 14;
      let top = ry + rh + gap;
      let left = rx;
      if (top + ch > vh - 12) {
        top = ry - ch - gap;
      }
      if (top < 12) {
        // Place beside target if vertical space is tight
        top = Math.max(12, Math.min(vh - ch - 12, ry));
        left = (rx + rw + gap + cw <= vw - 12) ? (rx + rw + gap) : Math.max(12, rx - cw - gap);
      }
      left = Math.max(12, Math.min(vw - cw - 12, left));
      cardEl.style.left = Math.round(left) + 'px';
      cardEl.style.top = Math.round(top) + 'px';
    }

    function onKeyDown(e) {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        ctrl.exit('esc');
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        ctrl.next();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        ctrl.prev();
      }
    }

    function onViewportChange() {
      ctrl.refresh();
    }

    const ctrl = createSpotlightController({
      steps,
      resolveTarget: step => {
        const el = step.target ? document.querySelector(step.target) : null;
        if (!isElementVisible(el)) return null;
        try { el.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }); } catch (e) {}
        const rect = el.getBoundingClientRect();
        return { el, rect };
      },
      onRender: st => {
        const stepTitle = pick(lang, st.step.title, st.step.titleEn);
        const stepBody = pick(lang, st.step.body, st.step.bodyEn);
        const fallbackNote = st.fallbackCentered
          ? '<p class="guide-spot-fallback">' + htmlEsc(pick(
              lang,
              '提示：当前界面状态未显示此控件（例如尚未打开会话），你仍可先阅读说明或继续下一步。',
              'Note: This control is hidden in the current view (e.g. no active session). You can keep reading or continue.'
            )) + '</p>'
          : '';
        const dots = steps.map((_, idx) =>
          '<button type="button" class="guide-spot-dot' + (idx === st.index ? ' is-active' : (idx < st.index ? ' is-done' : ''))
          + '" data-spot-goto="' + idx + '" aria-label="' + htmlEsc(pick(lang, '第 ' + (idx + 1) + ' 步', 'Step ' + (idx + 1))) + '">'
          + (idx + 1) + '</button>'
        ).join('');
        const isLast = st.index + 1 >= st.total;

        cardEl.innerHTML =
          '<div class="guide-spot-head">'
          +   '<span class="guide-spot-kicker">' + htmlEsc(tourLabel) + ' · ' + (st.index + 1) + '/' + st.total + '</span>'
          +   '<button type="button" class="guide-spot-close" data-spot-action="exit" aria-label="' + htmlEsc(pick(lang, '退出导览', 'Exit tour')) + '">&times;</button>'
          + '</div>'
          + '<h4 class="guide-spot-title">' + htmlEsc(stepTitle) + '</h4>'
          + '<p class="guide-spot-body">' + htmlEsc(stepBody) + '</p>'
          + fallbackNote
          + '<div class="guide-spot-dots" role="tablist" aria-label="' + htmlEsc(pick(lang, '导览步骤', 'Tour steps')) + '">' + dots + '</div>'
          + '<div class="guide-spot-actions">'
          +   '<button type="button" class="guide-spot-link" data-spot-action="return-guide">' + htmlEsc(pick(lang, '返回使用教学', 'Back to Guide')) + '</button>'
          +   '<div class="guide-spot-nav">'
          +     '<button type="button" data-spot-action="prev"' + (st.index === 0 ? ' disabled' : '') + '>' + htmlEsc(pick(lang, '上一步', 'Prev')) + '</button>'
          +     (!isLast ? '<button type="button" class="subtle" data-spot-action="skip">' + htmlEsc(pick(lang, '跳过此步', 'Skip')) + '</button>' : '')
          +     '<button type="button" class="pri" data-spot-action="next">' + htmlEsc(isLast ? pick(lang, '完成', 'Done') : pick(lang, '下一步', 'Next')) + '</button>'
          +   '</div>'
          + '</div>';

        placeCard(st.target ? st.target.rect : null);
        cardEl.focus?.();
      },
      onComplete: () => {
        markTourCompleted(tourId);
      },
      onExit: reason => {
        if (settleTimer) {
          clearTimeout(settleTimer);
          settleTimer = null;
        }
        window.removeEventListener('keydown', onKeyDown, true);
        window.removeEventListener('resize', onViewportChange);
        window.removeEventListener('scroll', onViewportChange, true);
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        restorePrepareSnapshot(snapshot);
        if (activeSpotlight === ctrl) activeSpotlight = null;
        if (reason === 'return-guide') {
          if (typeof opts.onReturnToGuide === 'function') opts.onReturnToGuide(mod ? mod.id : '');
          else if (typeof root.openAppSettings === 'function') root.openAppSettings('tutorial');
        }
      },
    });

    overlay.addEventListener('click', e => {
      const gotoBtn = e.target.closest('[data-spot-goto]');
      if (gotoBtn) {
        ctrl.goTo(Number(gotoBtn.dataset.spotGoto));
        return;
      }
      const actBtn = e.target.closest('[data-spot-action]');
      if (!actBtn) return;
      const act = actBtn.dataset.spotAction;
      if (act === 'prev') ctrl.prev();
      else if (act === 'next') ctrl.next();
      else if (act === 'skip') ctrl.skip();
      else if (act === 'exit') ctrl.exit('close');
      else if (act === 'return-guide') ctrl.exit('return-guide');
    });

    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', onViewportChange);
    window.addEventListener('scroll', onViewportChange, true);
    activeSpotlight = ctrl;
    return ctrl.start(0);
  }

  // ===== Deep Actions from Feature Tutorials =====
  function runDeepAction(actionId, options) {
    const opts = options || {};
    const returnToGuide = () => {
      if (typeof opts.openTab === 'function') opts.openTab('tutorial');
      else if (typeof root.openAppSettings === 'function') root.openAppSettings('tutorial');
    };
    const pushBack = () => {
      if (typeof root.pushModalBack === 'function') root.pushModalBack(returnToGuide);
    };

    if (actionId === 'connect') {
      pushBack();
      if (typeof root.startConnectionWizard === 'function') root.startConnectionWizard('', 'ai');
      else if (typeof root.openConnection === 'function') root.openConnection();
    } else if (actionId === 'open-debate') {
      const hasRoom = Boolean(root.S && root.S.meeting);
      const btn = typeof document !== 'undefined' ? document.getElementById('debateBtn') : null;
      if (!hasRoom || !btn || btn.disabled) {
        const lang = opts.lang || defaultLang();
        const msg = pick(lang, '请先打开或新建一场包含 AI 成员的会话，再发起多 AI 论道。', 'Open or create a session with AI members first to start a Multi-AI Debate.');
        if (typeof root.uiAlert === 'function') root.uiAlert(msg, { title: pick(lang, '暂无法发起论道', 'No Active Session') });
        return;
      }
      pushBack();
      if (typeof root.openDebate === 'function') root.openDebate();
      else btn.click();
    } else if (actionId === 'open-extensions') {
      if (typeof opts.openTab === 'function') opts.openTab('extensions');
      else if (typeof root.openAppSettings === 'function') root.openAppSettings('extensions');
    } else if (actionId === 'open-personal-devices') {
      if (typeof opts.openTab === 'function') opts.openTab('personal');
      else if (typeof root.openAppSettings === 'function') root.openAppSettings('personal');
    } else if (actionId === 'open-changes' || actionId === 'open-board') {
      if (typeof opts.onCloseModal === 'function') opts.onCloseModal();
      else if (typeof root.hideModal === 'function') root.hideModal();
      const targetTab = actionId === 'open-changes' ? 'changes' : 'board';
      if (typeof root.openInspectorTab === 'function') {
        root.openInspectorTab(targetTab);
      } else {
        if (!isSideInspectorOpen() && typeof root.setMeetingSide === 'function') root.setMeetingSide(true);
        document.querySelector('[data-side-tab="' + targetTab + '"]')?.click?.();
      }
    } else if (actionId === 'focus-composer') {
      if (typeof opts.onCloseModal === 'function') opts.onCloseModal();
      else if (typeof root.hideModal === 'function') root.hideModal();
      const ta = document.getElementById('ta');
      if (ta) {
        ta.focus();
        if (!ta.value) {
          ta.value = '@';
          ta.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }
    }
  }

  // ===== Settings Workbench Renderer =====
  function renderInSettings(container, options) {
    if (!container) return { destroy() {} };
    const opts = options || {};
    const lang = opts.lang || defaultLang();
    const reducedMotion = Boolean(
      typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );

    let progress = loadGuideProgress();
    let searchQuery = '';
    let selectedId = opts.initialModuleId || progress.lastModuleId || GUIDE_MODULES[0].id;
    if (!GUIDE_MODULES.some(m => m.id === selectedId)) selectedId = GUIDE_MODULES[0].id;
    let demoCtrl = null;
    let destroyed = false;

    function destroyDemo() {
      if (demoCtrl) {
        demoCtrl.destroy();
        demoCtrl = null;
      }
    }

    function selectModule(moduleId) {
      if (!GUIDE_MODULES.some(m => m.id === moduleId)) return;
      selectedId = moduleId;
      progress = markModuleVisited(moduleId);
      renderAll();
    }

    function renderStageAndCaption(mod, state) {
      const stageHost = container.querySelector('#guideStageCanvas');
      const captionEl = container.querySelector('#guideStepCaption');
      const playBtn = container.querySelector('[data-demo-ctrl="toggle"]');
      const barFill = container.querySelector('#guideProgressFill');
      if (!stageHost) return;

      stageHost.innerHTML = renderDemoStageHtml(mod.id, state.step, lang);
      const stepInfo = mod.demoSteps[state.step] || mod.demoSteps[0];
      if (captionEl) {
        captionEl.innerHTML =
          '<span class="guide-step-counter">' + (state.step + 1) + ' / ' + state.stepCount + '</span>'
          + '<strong>' + htmlEsc(pick(lang, stepInfo.label, stepInfo.labelEn)) + '</strong>'
          + '<span>' + htmlEsc(pick(lang, stepInfo.caption, stepInfo.captionEn)) + '</span>';
      }
      container.querySelectorAll('[data-demo-step-btn]').forEach(btn => {
        const idx = Number(btn.dataset.demoStepBtn);
        btn.setAttribute('aria-selected', String(idx === state.step));
        btn.classList.toggle('is-active', idx === state.step);
      });
      if (playBtn) {
        playBtn.textContent = state.playing
          ? pick(lang, '暂停', 'Pause')
          : pick(lang, '播放', 'Play');
        playBtn.setAttribute('aria-pressed', String(state.playing));
      }
      if (barFill) {
        barFill.style.width = Math.round(((state.step + 1) / state.stepCount) * 100) + '%';
      }
    }

    function stateMeta(st) {
      const map = {
        unseen: ['', pick(lang, '未查看', 'Unseen'), ''],
        viewed: ['○', pick(lang, '已浏览', 'Viewed'), ' is-visited'],
        in_progress: ['◐', pick(lang, '进行中', 'In Progress'), ' is-progress'],
        completed: ['✓', pick(lang, '已完成', 'Completed'), ' is-toured'],
        skipped: ['–', pick(lang, '已跳过', 'Skipped'), ' is-skipped'],
      };
      return map[st] || map.unseen;
    }

    function renderAll() {
      if (destroyed) return;
      destroyDemo();
      progress = markModuleVisited(selectedId);

      const filtered = filterGuideModules(searchQuery, lang);
      const glossaryMatches = filterGlossaryTerms(searchQuery);
      const currentMod = filtered.find(m => m.id === selectedId) || filtered[0] || GUIDE_MODULES[0];
      if (currentMod) selectedId = currentMod.id;

      const completedCount = GUIDE_MODULES.filter(m => getModuleState(progress, m.id) === 'completed').length;
      const viewedCount = GUIDE_MODULES.filter(m => ['viewed', 'in_progress', 'completed'].includes(getModuleState(progress, m.id))).length;
      const curState = getModuleState(progress, currentMod.id);
      const [, curStateLabel] = stateMeta(curState);

      const navItemsHtml = filtered.length
        ? filtered.map(m => {
            const active = m.id === currentMod.id;
            const st = getModuleState(progress, m.id);
            const [icon, label, cls] = stateMeta(st);
            return (
              '<button type="button" class="guide-nav-item' + (active ? ' is-active' : '') + '" data-guide-mod="' + htmlEsc(m.id) + '" aria-current="' + (active ? 'true' : 'false') + '">'
              + '<span class="guide-nav-num">' + htmlEsc(m.order) + '</span>'
              + '<span class="guide-nav-text">'
              +   '<b>' + htmlEsc(pick(lang, m.title, m.titleEn)) + '</b>'
              +   '<small>' + htmlEsc(pick(lang, m.badge, m.badgeEn)) + '</small>'
              + '</span>'
              + '<span class="guide-nav-status' + cls + '" title="' + htmlEsc(label) + '">' + icon + '</span>'
              + '</button>'
            );
          }).join('')
        : '<div class="guide-empty-search">'
          + '<p>' + htmlEsc(pick(lang, '没有直接匹配的专题。你可以试试这些常用主题：', 'No direct module match. Try one of these popular topics:')) + '</p>'
          + '<div class="guide-chip-list">'
          + '<button type="button" class="guide-cmd-chip" data-guide-suggest="论道">' + htmlEsc(pick(lang, '多 AI 论道', 'Multi-AI Debate')) + '</button>'
          + '<button type="button" class="guide-cmd-chip" data-guide-suggest="接入">' + htmlEsc(pick(lang, '接入 AI 成员', 'Connect AI')) + '</button>'
          + '<button type="button" class="guide-cmd-chip" data-guide-suggest="设备">' + htmlEsc(pick(lang, '手机与跨设备', 'Devices & Remote')) + '</button>'
          + '<button type="button" class="guide-cmd-chip" data-guide-suggest="撤回">' + htmlEsc(pick(lang, '快照与撤回', 'Snapshots & Undo')) + '</button>'
          + '</div></div>';

      const stepsPillsHtml = currentMod.demoSteps.map((st, idx) =>
        '<button type="button" role="tab" class="guide-step-pill' + (idx === 0 ? ' is-active' : '') + '" data-demo-step-btn="' + idx + '" aria-selected="' + String(idx === 0) + '">'
        + '<i>' + (idx + 1) + '</i><span>' + htmlEsc(pick(lang, st.label, st.labelEn)) + '</span></button>'
      ).join('');

      const tutSteps = pick(lang, currentMod.tutorial.steps, currentMod.tutorial.stepsEn);
      const tutTips = pick(lang, currentMod.tutorial.tips, currentMod.tutorial.tipsEn);
      const tutShortcuts = pick(lang, currentMod.tutorial.shortcuts, currentMod.tutorial.shortcutsEn);
      const tutCommands = currentMod.tutorial.commands || [];

      const glossaryHtml = '<details class="guide-glossary" id="guideGlossary"' + (searchQuery.trim() && glossaryMatches.length ? ' open' : '') + '>'
        + '<summary>' + htmlEsc(pick(lang, '常用术语速查（' + glossaryMatches.length + ' / ' + GLOSSARY_TERMS.length + '）', 'Plain-Language Glossary (' + glossaryMatches.length + ' / ' + GLOSSARY_TERMS.length + ')')) + '</summary>'
        + '<div class="guide-glossary-grid">'
        + (glossaryMatches.length
          ? glossaryMatches.map(item =>
              '<div class="guide-glossary-item"><b>' + htmlEsc(item.term) + '</b><small>' + htmlEsc(pick(lang, item.zh, item.en)) + '</small><p>' + htmlEsc(pick(lang, item.desc, item.descEn)) + '</p></div>'
            ).join('')
          : '<p class="hint">' + htmlEsc(pick(lang, '未匹配到术语，请尝试搜索「Harness」「上下文」「中继」「干活模式」等关键词。', 'No matching terms. Try Harness, Context, Relay, or Work Mode.')) + '</p>')
        + '</div></details>';

      container.innerHTML =
        '<div class="guide-center">'
        + '<div class="guide-toolbar">'
        +   '<label class="guide-search-wrap"><input type="search" id="guideSearchInput" value="' + htmlEsc(searchQuery) + '" placeholder="' + htmlEsc(pick(lang, '搜索功能、术语或同义词（如 论坛、扫码、踢下线、撤回）…', 'Search features, terms, or synonyms…')) + '"></label>'
        +   '<div class="guide-toolbar-right">'
        +     '<span class="guide-progress-pill">' + htmlEsc(pick(lang, '已完成 ' + completedCount + '/' + GUIDE_MODULES.length + ' · 已浏览 ' + viewedCount, 'Completed ' + completedCount + '/' + GUIDE_MODULES.length + ' · Viewed ' + viewedCount)) + '</span>'
        +     '<button type="button" class="subtle" data-guide-action="reset-progress">' + htmlEsc(pick(lang, '重置', 'Reset')) + '</button>'
        +     '<button type="button" class="pri" data-guide-action="quick-tour">' + htmlEsc(pick(lang, '▶ 新手全景导览', '▶ Quick UI Tour')) + '</button>'
        +   '</div>'
        + '</div>'
        + '<div class="guide-layout">'
        +   '<aside class="guide-sidebar" aria-label="' + htmlEsc(pick(lang, '功能教学目录', 'Tutorial modules')) + '">' + navItemsHtml + '</aside>'
        +   '<section class="guide-detail">'
        +     '<div class="guide-detail-head">'
        +       '<div class="guide-detail-title">'
        +         '<span class="guide-badge">' + htmlEsc(pick(lang, currentMod.badge, currentMod.badgeEn)) + ' · ' + htmlEsc(curStateLabel) + '</span>'
        +         '<h4>' + htmlEsc(pick(lang, currentMod.title, currentMod.titleEn)) + '</h4>'
        +         '<p>' + htmlEsc(pick(lang, currentMod.summary, currentMod.summaryEn)) + '</p>'
        +       '</div>'
        +       '<div class="guide-detail-actions">'
        +         '<button type="button" class="pri" data-guide-action="feature-tour">' + htmlEsc(pick(lang, '在界面上带我走一遍', 'Walk Me Through UI')) + '</button>'
        +         '<button type="button" data-guide-action="deep-action">' + htmlEsc(pick(lang, currentMod.deepAction.label, currentMod.deepAction.labelEn)) + '</button>'
        +         (curState !== 'completed' ? '<button type="button" data-guide-action="mark-done">' + htmlEsc(pick(lang, '标记已完成', 'Mark Complete')) + '</button>' : '')
        +         (curState !== 'skipped' && curState !== 'completed' ? '<button type="button" class="subtle" data-guide-action="mark-skip">' + htmlEsc(pick(lang, '跳过本节', 'Skip')) + '</button>' : '')
        +       '</div>'
        +     '</div>'
        +     '<div class="guide-stage" id="guideStage">'
        +       '<div class="guide-stage-steps" role="tablist">' + stepsPillsHtml + '</div>'
        +       '<div class="guide-stage-canvas" id="guideStageCanvas"></div>'
        +       '<div class="guide-stage-bar">'
        +         '<div class="guide-stage-progress"><div id="guideProgressFill" class="guide-stage-progress-fill"></div></div>'
        +         '<div class="guide-stage-footer">'
        +           '<div class="guide-step-caption" id="guideStepCaption"></div>'
        +           '<div class="guide-stage-controls">'
        +             '<button type="button" data-demo-ctrl="prev">' + htmlEsc(pick(lang, '上一步', 'Prev')) + '</button>'
        +             '<button type="button" data-demo-ctrl="toggle">' + htmlEsc(pick(lang, '暂停', 'Pause')) + '</button>'
        +             '<button type="button" data-demo-ctrl="next">' + htmlEsc(pick(lang, '下一步', 'Next')) + '</button>'
        +             '<button type="button" class="subtle" data-demo-ctrl="replay">' + htmlEsc(pick(lang, '重播', 'Replay')) + '</button>'
        +           '</div>'
        +         '</div>'
        +       '</div>'
        +     '</div>'
        +     '<div class="guide-tutorial">'
        +       '<div class="guide-tut-block"><h5>' + htmlEsc(pick(lang, '操作步骤', 'How to Use')) + '</h5>'
        +         '<ol class="guide-tut-steps">' + tutSteps.map(s => '<li>' + formatInlineCode(s) + '</li>').join('') + '</ol>'
        +       '</div>'
        +       '<div class="guide-tut-grid">'
        +         '<div class="guide-tut-card"><h5>' + htmlEsc(pick(lang, '要点与边界', 'Key Notes')) + '</h5>'
        +           '<ul>' + tutTips.map(s => '<li>' + formatInlineCode(s) + '</li>').join('') + '</ul>'
        +         '</div>'
        +         '<div class="guide-tut-card"><h5>' + htmlEsc(pick(lang, '关联命令与快捷键', 'Commands & Shortcuts')) + '</h5>'
        +           '<div class="guide-chip-list">'
        +             tutCommands.map(c => '<code class="guide-cmd-chip">' + htmlEsc(c) + '</code>').join('')
        +             tutShortcuts.map(k => '<span class="guide-kbd-chip">' + htmlEsc(k) + '</span>').join('')
        +           '</div>'
        +         '</div>'
        +       '</div>'
        +       (currentMod.id === 'quickstart'
          ? '<div class="guide-live-check"><h5>' + htmlEsc(pick(lang, '当前会话就绪自检', 'Live Room Readiness Check')) + '</h5><div id="guideLiveOnboardMount"></div></div>'
          : '')
        +       glossaryHtml
        +     '</div>'
        +   '</section>'
        + '</div></div>';

      // Mount live onboarding card inside Module 1 if callback provided
      if (currentMod.id === 'quickstart' && typeof opts.renderLiveOnboarding === 'function') {
        const liveMount = container.querySelector('#guideLiveOnboardMount');
        if (liveMount) opts.renderLiveOnboarding(liveMount);
      }

      // Restore saved demo step for this module if any
      const savedStep = getModuleLastStep(currentMod.id);
      demoCtrl = createDemoController({
        stepCount: currentMod.demoSteps.length,
        reducedMotion,
        intervalMs: 3400,
        onChange: st => {
          const modalEl = typeof container.closest === 'function' ? container.closest('#modal') : null;
          if (container.isConnected === false || (modalEl && modalEl.classList && !modalEl.classList.contains('show'))) {
            destroyDemo();
            return;
          }
          if (st.step > 0 && getModuleState(progress, currentMod.id) === 'viewed') {
            progress = setModuleState(currentMod.id, 'in_progress');
          }
          setModuleLastStep(currentMod.id, st.step);
          renderStageAndCaption(currentMod, st);
        },
      });
      if (savedStep > 0 && savedStep < currentMod.demoSteps.length) demoCtrl.goTo(savedStep);
      else renderStageAndCaption(currentMod, demoCtrl.getState());

      // Keyboard ArrowUp / ArrowDown navigation on sidebar list
      const sidebarEl = container.querySelector('.guide-sidebar');
      if (sidebarEl && typeof sidebarEl.addEventListener === 'function') {
        sidebarEl.addEventListener('keydown', e => {
          if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
          if (!filtered.length) return;
          e.preventDefault();
          const curIdx = filtered.findIndex(m => m.id === selectedId);
          const nextIdx = (curIdx + (e.key === 'ArrowDown' ? 1 : -1) + filtered.length) % filtered.length;
          selectModule(filtered[nextIdx].id);
          const nextBtn = container.querySelector('[data-guide-mod="' + filtered[nextIdx].id + '"]');
          if (nextBtn && typeof nextBtn.focus === 'function') nextBtn.focus();
        });
      }

      // Pause auto-play while hovering stage so users can read calmly
      const stageEl = container.querySelector('#guideStage');
      if (stageEl) {
        stageEl.addEventListener('mouseenter', () => {
          if (demoCtrl && demoCtrl.getState().playing) demoCtrl.pause();
        });
      }

      const searchInput = container.querySelector('#guideSearchInput');
      if (searchInput) {
        searchInput.addEventListener('input', () => {
          searchQuery = searchInput.value;
          const pos = searchInput.selectionStart;
          renderAll();
          const nextInput = container.querySelector('#guideSearchInput');
          if (nextInput) {
            nextInput.focus();
            try { nextInput.setSelectionRange(pos, pos); } catch (e) {}
          }
        });
      }

      container.onclick = e => {
        const sugBtn = e.target.closest('[data-guide-suggest]');
        if (sugBtn) {
          searchQuery = sugBtn.dataset.guideSuggest || '';
          renderAll();
          return;
        }
        const modBtn = e.target.closest('[data-guide-mod]');
        if (modBtn) {
          selectModule(modBtn.dataset.guideMod);
          return;
        }
        const stepBtn = e.target.closest('[data-demo-step-btn]');
        if (stepBtn && demoCtrl) {
          demoCtrl.goTo(Number(stepBtn.dataset.demoStepBtn));
          return;
        }
        const ctrlBtn = e.target.closest('[data-demo-ctrl]');
        if (ctrlBtn && demoCtrl) {
          const c = ctrlBtn.dataset.demoCtrl;
          if (c === 'prev') demoCtrl.prev();
          else if (c === 'next') demoCtrl.next();
          else if (c === 'toggle') demoCtrl.toggle();
          else if (c === 'replay') demoCtrl.replay();
          return;
        }
        const actBtn = e.target.closest('[data-guide-action]');
        if (!actBtn) return;
        const act = actBtn.dataset.guideAction;
        if (act === 'reset-progress') {
          progress = resetGuideProgress();
          renderAll();
        } else if (act === 'mark-done') {
          progress = setModuleState(currentMod.id, 'completed');
          renderAll();
        } else if (act === 'mark-skip') {
          progress = setModuleState(currentMod.id, 'skipped');
          renderAll();
        } else if (act === 'quick-tour') {
          startTour('quick', {
            lang,
            onCloseModal: opts.onCloseModal,
            onReturnToGuide: () => opts.openTab?.('tutorial'),
          });
        } else if (act === 'feature-tour') {
          if (getModuleState(progress, currentMod.id) !== 'completed') {
            progress = setModuleState(currentMod.id, 'in_progress');
          }
          startTour(currentMod.id, {
            lang,
            onCloseModal: opts.onCloseModal,
            onReturnToGuide: () => opts.openTab?.('tutorial'),
          });
        } else if (act === 'deep-action') {
          runDeepAction(currentMod.deepAction.id, opts);
        }
      };
    }

    renderAll();

    return {
      destroy() {
        destroyed = true;
        destroyDemo();
        container.onclick = null;
      },
    };
  }

  const api = {
    GUIDE_MODULES,
    GLOSSARY_TERMS,
    QUICK_TOUR_STEPS,
    filterGuideModules,
    filterGlossaryTerms,
    createDemoController,
    createSpotlightController,
    loadGuideProgress,
    saveGuideProgress,
    getModuleState,
    setModuleState,
    getModuleLastStep,
    setModuleLastStep,
    markModuleVisited,
    markTourCompleted,
    resetGuideProgress,
    renderDemoStageHtml,
    renderInSettings,
    startTour,
    stopTour,
  };

  root.anyGuideCenter = api;
})(typeof window !== 'undefined' ? window : globalThis);


export default (typeof window !== "undefined" ? window : globalThis).anyGuideCenter;
