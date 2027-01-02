// Inline "?" Help Popover with compact animated demo loop (toggleable in Settings)
(function (root) {
  'use strict';

  const UI_PREF_KEY = 'any_ui_preferences';

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function isEn() {
    return typeof root.anyIsEn === 'function' && root.anyIsEn();
  }

  function tr(zh, en) {
    return isEn() ? (en || zh) : zh;
  }

  function isReducedMotion() {
    if (typeof document !== 'undefined' && document.body && document.body.classList.contains('ui-reduce-motion')) {
      return true;
    }
    try {
      return typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch (e) {
      return false;
    }
  }

  function isEnabled() {
    try {
      const raw = localStorage.getItem(UI_PREF_KEY);
      if (!raw) return true;
      const parsed = JSON.parse(raw);
      return parsed.showHelpTips !== false;
    } catch (e) {
      return true;
    }
  }

  function setEnabled(on) {
    const val = Boolean(on);
    try {
      const raw = localStorage.getItem(UI_PREF_KEY);
      const parsed = raw ? JSON.parse(raw) : {};
      parsed.showHelpTips = val;
      localStorage.setItem(UI_PREF_KEY, JSON.stringify(parsed));
    } catch (e) {}
    if (typeof document !== 'undefined' && document.body) {
      document.body.classList.toggle('ui-hide-help-tips', !val);
    }
    if (!val) closePopover();
    const cb = typeof document !== 'undefined' ? document.getElementById('prefShowHelpTips') : null;
    if (cb) cb.checked = val;
  }

  // ===== Topic Definitions (short summary + looping visual demo) =====
  const HELP_TOPICS = {
    'members-permissions': {
      title: '成员角色与细项权限',
      titleEn: 'Roles & Granular Permissions',
      body: '先选角色预设快速授权，展开细项可按成员微调对话、看板、附件与干活权限；干活还需会话处于干活模式。',
      bodyEn: 'Assign a role preset first, then expand granular permissions per member. Editing files also requires Work mode.',
      demo: { module: 'safety', steps: [1, 0, 2] },
    },
    'network-access': {
      title: '远程接入模式',
      titleEn: 'Remote Access Modes',
      body: '统一二维码、邀请链接与 CLI 的主入口：仅本机只限 127.0.0.1；私有网络支持局域网/组网/反代域名；云中继免配置 TLS 加密转发且不保存会话与文件。',
      bodyEn: 'Sets the unified host endpoint for QR codes, invites, and CLI. Cloud Relay provides zero-config TLS forwarding without storing chats or files.',
      demo: { custom: 'network', steps: [0, 1, 2] },
    },
    'debate': {
      title: '多 AI 论道机制',
      titleEn: 'Multi-AI Debate',
      body: '首轮盲答避免从众，第 2 轮起交叉反驳。最少有效轮数确保达标前持续提出新反例，达标且无新异议后由主持人汇总结论。',
      bodyEn: 'Blind Round 1 prevents anchoring; agents cross-critique from Round 2 until thresholds are met and the chair synthesizes.',
      demo: { module: 'debate', steps: [0, 1, 2, 3] },
    },
    'reply-routing': {
      title: '回复路由与接力',
      titleEn: 'Reply Routing & Relay',
      body: '自由群聊同时问本机 AI；主答协作指定主答与离线替补；严格点名仅响应 @。也可按单条消息临时覆盖。',
      bodyEn: 'Free Chat asks all local AIs; Lead Mode assigns a primary agent with fallback; Mention Only requires @mentions.',
      demo: { module: 'collab', steps: [1, 2, 3] },
    },
    'execution-safety': {
      title: '执行护栏与 Git 快照',
      titleEn: 'Safety Guard & Git Snapshots',
      body: '高风险文件与命令需你确认，超时自动拒绝；文件锁防多 AI 互相覆盖；Git 项目自动拍快照支持按步撤回。',
      bodyEn: 'High-risk actions require confirmation; file locks stop concurrent overwrites; Git folders get step-by-step undo snapshots.',
      demo: { module: 'safety', steps: [0, 2, 3] },
    },
    'file-guard': {
      title: '文件护栏与手动占用',
      titleEn: 'File Guard & Manual Locks',
      body: 'AI 修改文件时自动加锁、完成后释放；标记「我在改…」后，AI 会避开这些文件或目录。',
      bodyEn: 'AIs lock files automatically while editing. Lock files you edit manually so AIs skip them.',
      demo: { module: 'safety', steps: [2, 3] },
    },
    'task-branch': {
      title: '任务分支与增量复核',
      titleEn: 'Task Branches & Checks',
      body: '在隔离分支并行探索，聊天与看板仍共享；合并后把确认结论发回主线。增量复核仅比对声明文件与环境，不执行命令。',
      bodyEn: 'Explore work in isolated branches while sharing chat and board; merge posts the conclusion back to Main.',
      demo: { custom: 'branch', steps: [0, 1, 2] },
    },
    'cross-device-share': {
      title: '同账号跨设备共享',
      titleEn: 'Cross-Device Sharing',
      body: '默认仅本机。开启后同账号设备可按设定查看历史或发言；是否允许远程发言直接唤起 AI 可单独控制。',
      bodyEn: 'Off by default. Allow your other signed-in devices to view or post; triggering AI remotely stays separately controlled.',
      demo: { module: 'remote-invite', steps: [0, 3] },
    },
    'device-pairing': {
      title: '设备配对与授权',
      titleEn: 'Device Pairing & Trust',
      body: '手机或远程电脑通过扫码或 6 位验证码接入，可按会话限制派活审批权限，随时一键撤销。',
      bodyEn: 'Pair phones or remote computers via QR or 6-digit code, scope task permissions per session, and revoke anytime.',
      demo: { module: 'remote-invite', steps: [3, 1] },
    },
    'harness-connect': {
      title: '接入本机与远程 Harness',
      titleEn: 'Connect Local & Remote Harnesses',
      body: '本机 CLI 扫描即用；桌面软件一键写入 MCP（Antigravity 用接听侧栏，其他用 /any_standby）；跨电脑通过成员连接端无入站端口直连。',
      bodyEn: 'Local CLIs work right after scan; desktop apps connect via MCP; remote machines link via Member Connector with no inbound ports.',
      demo: { module: 'quickstart', steps: [0, 1, 2] },
    },
    'models-skills': {
      title: '模型、思考强度与扩展',
      titleEn: 'Models, Effort & Extensions',
      body: '按成员独立切换模型与思考强度，不阻塞忙成员。MCP 与插件按当前会话隔离，带钩子插件默认关闭，修改后下一轮生效。',
      bodyEn: 'Switch model and effort per agent without blocking busy members. Session plugins and MCP changes apply on the next turn.',
      demo: { module: 'models-skills', steps: [0, 1, 2] },
    },
    'collaboration-rules': {
      title: '全局协作约定与邀请默认',
      titleEn: 'Global Rules & Invite Defaults',
      body: '长期规则自动注入所有 AI 上下文；单场会议目标与单条消息指令优先级更高。游客邀请默认仅开放读消息。',
      bodyEn: 'Global rules inject into all AI contexts; room goals and per-message instructions take precedence.',
      demo: { module: 'board-shortcuts', steps: [0, 1] },
    },
    'privacy-data': {
      title: '本地数据、导出与回收站',
      titleEn: 'Local Data, Export & Trash',
      body: '会话与配置默认留在当前电脑。导出包自动剔除设备密钥、邀请票与云凭据；回收站可按天自动清理。',
      bodyEn: 'All transcripts and configs stay local by default. Exports strip keys and credentials automatically.',
      demo: { custom: 'privacy', steps: [0, 1] },
    },
    'agent-shares': {
      title: '共享 Agent 与按次审批',
      titleEn: 'Agent Sharing & Approvals',
      body: '好友通过共享卡调用你本机沙箱中的 Agent，不可见你的本机路径与私有会话，读取文件或出补丁需你按次审批，可随时撤权。',
      bodyEn: 'Friends invoke your sandboxed agent via a share card without seeing local paths. File reads and patches require per-request approval.',
      demo: { custom: 'shares', steps: [0, 1, 2] },
    },
    'cloud-recovery': {
      title: '紧急恢复密钥',
      titleEn: 'Emergency Recovery Key',
      body: '日常重连只需 6 位验证码；仅在所有已授权设备丢失且不在主机旁时，用于远程冻结派活并撤销旧凭证。',
      bodyEn: 'Normal reconnects only need a 6-digit code. Use the recovery key only if all authorized devices are lost.',
      demo: { module: 'remote-invite', steps: [3] },
    },
    'notifications': {
      title: '本机协作提醒',
      titleEn: 'Collaboration Alerts',
      body: '提醒开关仅作用于当前设备；关闭后审批请求与完成记录仍会保留在会话里。',
      bodyEn: 'Alert toggles apply only to this device; all approvals and task events stay saved in session history.',
      demo: { custom: 'notifications', steps: [0, 1, 2] },
    },
  };

  function renderCustomScene(kind, stepIdx) {
    const s = Number(stepIdx) || 0;
    if (kind === 'network') {
      return (
        '<div class="gd-scene gd-scene-remote" data-demo-module="network" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col"><div class="gd-remote-body">'
        + '<div class="gd-card-pop is-enter"><div class="gd-card-title">' + esc(tr('主机入口模式切换', 'Host Access Mode')) + '</div>'
        + '<div class="gd-grid-3">'
        +   '<div class="gd-tile' + (s === 0 ? ' is-selected' : '') + '"><b>' + esc(tr('仅本机', 'Local')) + '</b><small>127.0.0.1</small></div>'
        +   '<div class="gd-tile' + (s === 1 ? ' is-selected' : '') + '"><b>' + esc(tr('私有网络', 'Private')) + '</b><small>' + esc(tr('局域网 / 反代', 'LAN / Proxy')) + '</small></div>'
        +   '<div class="gd-tile' + (s === 2 ? ' is-selected' : '') + '"><b>' + esc(tr('加密云中继', 'Cloud Relay')) + '</b><small>' + esc(tr('TLS 公网直连', 'TLS Direct')) + '</small></div>'
        + '</div>'
        + '<div class="gd-sub-note">' + esc(
          s === 0 ? tr('仅当前电脑可用，对外端口关闭。', 'Accessible only on this computer.')
          : s === 1 ? tr('同局域网、Tailscale 或自建域名统一入口。', 'Unified URL for LAN, Tailscale, or custom reverse proxy.')
          : tr('已授权设备可通过互联网访问在线的主机。', 'Authorized devices can access your online host over the internet.')
        ) + '</div></div>'
        + '</div></div></div>'
      );
    }
    if (kind === 'branch') {
      return (
        '<div class="gd-scene" data-demo-module="branch" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col"><div class="gd-safety-body">'
        + '<div class="gd-card-pop is-enter">'
        + '<div class="gd-card-title">' + esc(s === 0 ? tr('1. 切到任务分支探索', '1. Work in Task Branch') : s === 1 ? tr('2. 登记增量复核基准', '2. Record Check Baseline') : tr('3. 合并结论回主线', '3. Merge Conclusion to Main')) + '</div>'
        + '<div class="gd-safe-row"><span>' + esc(s === 2 ? 'main' : 'branch/fix-auth') + '</span><span class="gd-ok-pill">' + esc(s === 0 ? tr('共享聊天与看板', 'Shared Chat & Board') : s === 1 ? tr('只比对文件与环境', 'Files & Env Only') : tr('已合并 ✓', 'Merged ✓')) + '</span></div>'
        + '</div></div></div></div>'
      );
    }
    if (kind === 'privacy') {
      return (
        '<div class="gd-scene" data-demo-module="privacy" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col"><div class="gd-safety-body">'
        + '<div class="gd-card-pop is-enter">'
        + '<div class="gd-card-title">' + esc(s === 0 ? tr('本地数据目录', 'Local Data Folder') : tr('安全导出包', 'Safe Export Archive')) + '</div>'
        + '<div class="gd-safe-row"><span>' + esc(tr('会话记录 · 附件 · 设置', 'Sessions · Files · Config')) + '</span><span class="gd-ok-pill">' + esc(tr('已包含', 'Included')) + '</span></div>'
        + '<div class="gd-safe-row"><span>' + esc(tr('设备密钥 · 邀请票 · 云凭据', 'Device Keys · Tokens')) + '</span><span class="gd-tag">' + esc(tr('自动剔除', 'Stripped')) + '</span></div>'
        + '</div></div></div></div>'
      );
    }
    if (kind === 'notifications') {
      return (
        '<div class="gd-scene" data-demo-module="notifications" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col"><div class="gd-safety-body">'
        + '<div class="gd-card-pop is-enter">'
        + '<div class="gd-card-title">' + esc(s === 0 ? tr('1. 高风险操作待确认', '1. Tool Approval Needed') : s === 1 ? tr('2. 后台长任务已完成', '2. Background Task Done') : tr('3. 任务失败立即告知', '3. Task Failure Notice')) + '</div>'
        + '<div class="gd-safe-row"><span>' + esc(s === 0 ? tr('AI 请求运行高风险命令', 'AI requests confirmation') : s === 1 ? tr('后台分析已输出完整回复', 'Reply ready in session') : tr('执行中断，支持一键重试', 'Run failed — retry anytime')) + '</span><span class="gd-ok-pill">' + esc(s === 2 ? tr('及时提醒', 'Alert') : tr('本机通知', 'Local Alert')) + '</span></div>'
        + '</div></div></div></div>'
      );
    }
    if (kind === 'shares') {
      return (
        '<div class="gd-scene" data-demo-module="shares" data-demo-step="' + s + '">'
        + '<div class="gd-window gd-window-col"><div class="gd-remote-body">'
        + '<div class="gd-card-pop is-enter">'
        + '<div class="gd-card-title">' + esc(s === 0 ? tr('1. 生成共享卡发给好友', '1. Share Card with Friend') : s === 1 ? tr('2. 沙箱执行 · 按次审批', '2. Sandboxed · Per-Request Approval') : tr('3. 随时一键撤权', '3. Instant Revoke')) + '</div>'
        + '<div class="gd-safe-row"><span>@codex</span><span class="gd-ok-pill">' + esc(s === 0 ? tr('不暴露本机路径', 'Paths Hidden') : s === 1 ? tr('批准读取指定文件', 'Approve File Scope') : tr('已停用', 'Revoked')) + '</span></div>'
        + '</div></div></div></div>'
      );
    }
    return '';
  }

  function renderDemoFrame(topic, frameIdx) {
    if (!topic || !topic.demo) return '';
    if (topic.demo.videoUrl) {
      return '<video class="any-help-video" src="' + esc(topic.demo.videoUrl) + '" autoplay loop muted playsinline controls></video>';
    }
    const steps = Array.isArray(topic.demo.steps) && topic.demo.steps.length ? topic.demo.steps : [0];
    const targetStep = steps[frameIdx % steps.length];
    if (topic.demo.custom) {
      return renderCustomScene(topic.demo.custom, targetStep);
    }
    if (topic.demo.module && root.anyGuideCenter && typeof root.anyGuideCenter.renderDemoStageHtml === 'function') {
      return root.anyGuideCenter.renderDemoStageHtml(topic.demo.module, targetStep, isEn() ? 'en' : 'zh-CN');
    }
    return '';
  }

  // ===== Floating Popover Lifecycle =====
  let activeEl = null;
  let activeAnchor = null;
  let activeTimer = null;
  let activeTopicId = '';
  let activeFrame = 0;
  let activePlaying = false;

  function clearTimer() {
    if (activeTimer) {
      clearInterval(activeTimer);
      activeTimer = null;
    }
  }

  function closePopover() {
    clearTimer();
    if (activeAnchor) {
      activeAnchor.setAttribute('aria-expanded', 'false');
      activeAnchor = null;
    }
    if (activeEl) {
      activeEl.remove();
      activeEl = null;
    }
    activeTopicId = '';
    activePlaying = false;
  }

  function positionPopover(pop, anchor) {
    if (!pop || !anchor || typeof window === 'undefined') return;
    const rect = anchor.getBoundingClientRect();
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const margin = 12;
    const popW = Math.min(368, vw - margin * 2);
    pop.style.width = popW + 'px';
    const popRect = pop.getBoundingClientRect();
    const popH = popRect.height || 260;

    let left = rect.left + rect.width / 2 - popW / 2;
    if (left + popW > vw - margin) left = vw - margin - popW;
    if (left < margin) left = margin;

    let top = rect.bottom + 8;
    if (top + popH > vh - margin) {
      const above = rect.top - popH - 8;
      top = above >= margin ? above : Math.max(margin, vh - popH - margin);
    }
    pop.style.left = Math.round(left) + 'px';
    pop.style.top = Math.round(top) + 'px';
  }

  function renderPopoverBody(pop, topic) {
    const steps = (topic.demo && Array.isArray(topic.demo.steps) && topic.demo.steps.length) ? topic.demo.steps : [0];
    const total = steps.length;
    const stageHtml = renderDemoFrame(topic, activeFrame);
    const pct = Math.round(((activeFrame + 1) / total) * 100);
    pop.innerHTML = ''
      + '<div class="any-help-pop-head">'
      +   '<b>' + esc(tr(topic.title, topic.titleEn)) + '</b>'
      +   '<button type="button" class="any-help-pop-close" data-help-close aria-label="' + esc(tr('关闭', 'Close')) + '">&times;</button>'
      + '</div>'
      + '<p class="any-help-pop-body">' + esc(tr(topic.body, topic.bodyEn)) + '</p>'
      + (stageHtml ? (
          '<div class="any-help-pop-player">'
          + '<div class="any-help-pop-stage">' + stageHtml + '</div>'
          + (total > 1 ? (
              '<div class="any-help-pop-controls">'
              + '<button type="button" class="any-help-pop-play" data-help-toggle-play aria-label="' + esc(activePlaying ? tr('暂停演示', 'Pause demo') : tr('播放演示', 'Play demo')) + '">' + (activePlaying ? '❚❚' : '▶') + '</button>'
              + '<div class="any-help-pop-progress"><span style="width:' + pct + '%"></span></div>'
              + '<div class="any-help-pop-dots">'
              + steps.map((_, idx) => '<button type="button" class="any-help-pop-dot' + (idx === activeFrame ? ' is-on' : '') + '" data-help-step="' + idx + '" aria-label="' + (idx + 1) + '"></button>').join('')
              + '</div>'
              + '</div>'
            ) : '')
          + '</div>'
        ) : '')
      + '<div class="any-help-pop-foot">'
      +   '<button type="button" class="any-help-pop-mute" data-help-disable>' + esc(tr('隐藏 ? 提示', 'Hide ? tips')) + '</button>'
      + '</div>';
  }

  function startTimer(pop, topic) {
    clearTimer();
    const steps = (topic.demo && Array.isArray(topic.demo.steps)) ? topic.demo.steps : [];
    if (!activePlaying || steps.length <= 1) return;
    activeTimer = setInterval(() => {
      if (!activeEl || activeEl !== pop) {
        clearTimer();
        return;
      }
      activeFrame = (activeFrame + 1) % steps.length;
      renderPopoverBody(pop, topic);
    }, 2600);
  }

  function openPopover(topicId, anchorEl) {
    if (!isEnabled()) return false;
    const topic = HELP_TOPICS[topicId];
    if (!topic || typeof document === 'undefined') return false;
    if (activeTopicId === topicId && activeAnchor === anchorEl) {
      closePopover();
      return false;
    }
    closePopover();
    activeTopicId = topicId;
    activeAnchor = anchorEl || null;
    activeFrame = 0;
    activePlaying = !isReducedMotion() && Boolean(topic.demo && Array.isArray(topic.demo.steps) && topic.demo.steps.length > 1);

    const pop = document.createElement('div');
    pop.className = 'any-help-popover';
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', tr(topic.title, topic.titleEn));
    pop.dataset.helpTopic = topicId;
    renderPopoverBody(pop, topic);
    document.body.appendChild(pop);
    activeEl = pop;
    if (activeAnchor) {
      activeAnchor.setAttribute('aria-expanded', 'true');
      positionPopover(pop, activeAnchor);
    }
    startTimer(pop, topic);

    pop.addEventListener('click', e => {
      e.stopPropagation();
      if (e.target.closest('[data-help-close]')) {
        closePopover();
        return;
      }
      if (e.target.closest('[data-help-disable]')) {
        setEnabled(false);
        return;
      }
      if (e.target.closest('[data-help-toggle-play]')) {
        activePlaying = !activePlaying;
        renderPopoverBody(pop, topic);
        startTimer(pop, topic);
        return;
      }
      const stepBtn = e.target.closest('[data-help-step]');
      if (stepBtn) {
        activeFrame = Number(stepBtn.dataset.helpStep) || 0;
        activePlaying = false;
        clearTimer();
        renderPopoverBody(pop, topic);
      }
    });
    return true;
  }

  function helpTip(topicId, extraClass) {
    if (!topicId || !HELP_TOPICS[topicId]) return '';
    const cls = extraClass ? 'any-help-tip-btn ' + extraClass : 'any-help-tip-btn';
    return '<button type="button" class="' + esc(cls) + '" data-help-tip="' + esc(topicId) + '" aria-haspopup="dialog" aria-expanded="false" aria-label="' + esc(tr('查看说明与演示', 'Help & demo')) + '">?</button>';
  }

  // Global delegation so dynamically rendered modals/settings work automatically
  if (typeof document !== 'undefined') {
    document.addEventListener('click', e => {
      const btn = e.target && e.target.closest ? e.target.closest('[data-help-tip]') : null;
      if (btn) {
        e.preventDefault();
        e.stopPropagation();
        openPopover(btn.dataset.helpTip, btn);
        return;
      }
      if (activeEl && !activeEl.contains(e.target)) {
        closePopover();
      }
    }, true);

    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && activeEl) {
        closePopover();
      }
    });

    if (typeof window !== 'undefined') {
      window.addEventListener('resize', () => {
        if (activeEl && activeAnchor) positionPopover(activeEl, activeAnchor);
      });
    }
  }

  const api = {
    TOPICS: HELP_TOPICS,
    btn: helpTip,
    open: openPopover,
    close: closePopover,
    isEnabled,
    setEnabled,
    renderDemoFrame,
  };

  root.anyHelpTip = api;
  root.helpTip = helpTip;
})(typeof window !== 'undefined' ? window : globalThis);

export const helpTip = (typeof window !== 'undefined' ? window : globalThis).helpTip;
export const anyHelpTip = (typeof window !== 'undefined' ? window : globalThis).anyHelpTip;
export default anyHelpTip;
