import { SIDE_TAB_KEY, getLangPref, notifyAlert, notifyConfirm, resolveLang, safeStorageGet, safeStorageSet, t, tr } from './theme-i18n.js';
import { HR_RING_C, HR_RING_R, agentDisplayName, buildHeaderRosterPillModel, buildOnboardingState, buildVerificationTrackerState, getRoomAiIds, isDesktopManaged } from './harness-models.js';
import { toolsCache, toolsRequests } from './composer-bar.js';
import { openAppSettings } from './settings-center.js';

let currentSideTab = safeStorageGet(SIDE_TAB_KEY, 'agents');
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
        const okSend = await notifyConfirm(
          tr(
            '将向当前会话的 AI 发送一条真实测试消息（可能消耗对应服务的额度或订阅配额）。\n如暂不想发起模型调用，可先取消并点「仅填入输入框」。',
            'This sends a real test message to the AI(s) in this session (which may use model credits/quota).\nCancel and use "Fill Composer Only" if you prefer not to call a model yet.'
          ),
          { title: tr('确认发送测试消息', 'Confirm Test Message'), confirmText: tr('确认发送', 'Send Test'), cancelText: tr('取消', 'Cancel') }
        );
        if (!okSend || S?.meeting !== state.meeting) return;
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
        const [ok, data] = await post(roomApi(state.meeting, 'send'), {text:model.testPrompt});
        if (verifyTracker !== attempt || S?.meeting !== state.meeting) return;
        if (!ok) {
          verifyTracker = null;
          actionBtn.disabled = false;
          await notifyAlert(data.error || tr('发送失败，请重试。', 'Send failed. Please retry.'), { title: tr('发送失败', 'Send Failed') });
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

const BLANK_WELCOME_DISMISSED_KEY = 'any_first_run_welcome_done';
function renderBlankWelcome() {
  const feedEl = document.getElementById('feed');
  if (!feedEl) return;
  const old = document.getElementById('blankWelcomeCard');
  if (old) old.remove();
  const hasRooms = typeof ROOMS !== 'undefined' && Array.isArray(ROOMS) && ROOMS.length > 0;
  if (hasRooms) {
    safeStorageSet(BLANK_WELCOME_DISMISSED_KEY, '1');
    return;
  }
  const alreadyCompleted = safeStorageGet(BLANK_WELCOME_DISMISSED_KEY, '') === '1';
  const card = document.createElement('section');
  card.id = 'blankWelcomeCard';
  card.className = 'room-onboarding blank-welcome-card';
  card.setAttribute('aria-label', tr('欢迎使用 AnY', 'Welcome to AnY'));
  card.innerHTML =
    '<div class="onboard-head">'
    + '<h2>' + htmlEsc(tr('欢迎使用 AnY', 'Welcome to AnY')) + '</h2>'
    + '<p>' + htmlEsc(alreadyCompleted
      ? tr('当前没有打开的会话，随时新建一场对话或切换其他设备。', 'No active sessions right now. Start a new session or open another device anytime.')
      : tr('在一个工作台里协作多个 AI 与成员：先用「仅讨论」开始第一场对话，本地数据留在你自己的设备上。', 'Collaborate with multiple AIs and teammates in one controllable workbench — start safely in Discuss mode with local-first data.')) + '</p>'
    + '</div>'
    + '<div class="onboard-actions" style="justify-content:center;margin:14px 0">'
    + '<button type="button" class="pri" data-welcome-act="first-chat">' + htmlEsc(tr('开始第一次对话', 'Start Your First Conversation')) + '</button>'
    + '</div>'
    + '<div class="onboard-starters" style="display:flex;flex-wrap:wrap;gap:8px;justify-content:center">'
    + '<button type="button" class="onboard-starter" data-welcome-act="connect-ai">' + htmlEsc(tr('接入已有 AI', 'Connect Existing AI')) + '</button>'
    + '<button type="button" class="onboard-starter" data-welcome-act="new-project">' + htmlEsc(tr('创建项目', 'Create Project')) + '</button>'
    + '<button type="button" class="onboard-starter" data-welcome-act="join-room">' + htmlEsc(tr('加入会议室', 'Join Room')) + '</button>'
    + '<button type="button" class="onboard-starter" data-welcome-act="connect-device">' + htmlEsc(tr('连接其他设备', 'Connect Another Device')) + '</button>'
    + '<button type="button" class="onboard-starter" data-welcome-act="tutorial">' + htmlEsc(tr('查看快速教程', 'Quick Tutorial & Glossary')) + '</button>'
    + '</div>'
    + (alreadyCompleted ? '' : '<div style="text-align:center;margin-top:12px"><button type="button" class="link-btn" data-welcome-act="skip">' + htmlEsc(tr('稍后引导，不再重复提示', 'Skip onboarding for now')) + '</button></div>');
  card.onclick = e => {
    const btn = e.target.closest('[data-welcome-act]');
    if (!btn) return;
    const act = btn.dataset.welcomeAct;
    if (act === 'first-chat') {
      if (typeof window.openNew === 'function') window.openNew(false);
    } else if (act === 'connect-ai') {
      if (typeof window.startConnectionWizard === 'function') window.startConnectionWizard('', 'ai');
      else openAppSettings('agents');
    } else if (act === 'new-project') {
      if (typeof window.openProject === 'function') window.openProject();
      else if (typeof window.openNew === 'function') window.openNew(true);
    } else if (act === 'join-room') {
      openAppSettings('hosts');
    } else if (act === 'connect-device') {
      openAppSettings('personal');
    } else if (act === 'tutorial') {
      openAppSettings('tutorial');
    } else if (act === 'skip') {
      safeStorageSet(BLANK_WELCOME_DISMISSED_KEY, '1');
      renderBlankWelcome();
    }
  };
  if (typeof feedEl.replaceChildren === 'function') {
    feedEl.replaceChildren(card);
  } else {
    feedEl.innerHTML = '';
    if (typeof feedEl.appendChild === 'function') feedEl.appendChild(card);
  }
}
if (typeof window !== 'undefined') {
  window.renderBlankWelcome = renderBlankWelcome;
  if (typeof document !== 'undefined' && !window.RID && !(Array.isArray(window.ROOMS) && window.ROOMS.length)
      && document.body?.classList?.contains('no-room')
      && !document.getElementById('blankWelcomeCard')
      && !document.getElementById('retryRooms')) {
    renderBlankWelcome();
  }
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
  const lang = resolveLang(getLangPref());
  const signature = JSON.stringify([lang, room, rows, step?.seq, S?.steps_undone]);
  if (signature === changesPaneSignature) return;
  changesPaneSignature = signature;
  if (!step) {
    pane.innerHTML = '<p class="hint">' + tr('这场会话还没有记录到文件改动。', 'No file changes recorded in this session yet.') + '</p>';
    return;
  }
  const undone = (S?.steps_undone || []).includes(step.seq);
  pane.innerHTML = '<label class="change-step-label">' + tr('改动步骤', 'Edit Step') + '<select data-change-step>' + rows.map(row =>
    '<option value="' + esc(String(row.seq)) + '"' + (row.seq === step.seq ? ' selected' : '') + '>' + tr('第 ', 'Step ') + esc(String(row.seq)) + tr(' 步 · ', ' · ') + esc(row.ai) + ' · ' + esc(row.time || '') + '</option>').join('')
    + '</select></label><div class="change-files">' + step.files.map(file => '<button type="button" data-change-file="' + esc(file.path) + '" aria-pressed="false"><span>' + esc(file.st) + '</span>' + esc(file.path) + '</button>').join('')
    + '</div><div class="change-diff" aria-live="polite"></div>'
    + (undone ? '<p class="hint">' + tr('这一步已撤回。', 'This step has been undone.') + '</p>' : '<button type="button" data-change-undo>' + tr('预览撤回这一步', 'Preview Undo Step') + '</button>');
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
      output.textContent = tr('正在读取差异…', 'Loading diff…');
      const [ok, data] = await post(api('step/diff'), {step:step.seq, path:button.dataset.changeFile});
      if (room !== S?.meeting || diffRequest !== request || !output.isConnected) return;
      if (!ok || !data.diff) {
        output.textContent = data.reason || data.error || tr('这份文件没有可显示的差异。', 'No diff available for this file.');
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
      bar.innerHTML = '<span><b class="diff-add-n">+' + addCount + '</b> <b class="diff-del-n">-' + delCount + '</b></span><button type="button" class="diff-expand-btn">' + tr('放大查看', 'Expand') + '</button>';
      bar.querySelector('.diff-expand-btn').onclick = () => {
        if (typeof showModal === 'function') {
          showModal('<h3>' + esc(button.dataset.changeFile) + tr('（+', ' (+') + addCount + ' -' + delCount + tr('）', ')') + '</h3><div class="change-diff change-diff-modal"></div><div class="btns"><button type="button" id="diffModalClose">' + tr('关闭', 'Close') + '</button></div>');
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
    if (!ok) return await notifyAlert(tr('这一步的改动记录已不可用。', 'The edit record for this step is no longer available.'), { title: tr('记录不可用', 'Record Unavailable') });
    request.archived = data.step;
  }
  openInspectorTab('changes');
}

function attachRoomFeedback(message, element) {
  if (message.step != null) {
    const inspect = document.createElement('button');
    inspect.type = 'button';
    inspect.className = 'inspect-step';
    inspect.textContent = tr('查看改动', 'View Changes');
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
      note.textContent = tr('这次操作需要你确认（剩余 ', 'Approval required (') + secs + tr(' 秒，超时将自动拒绝）。', 's left; auto-denies on timeout).');
    } else {
      note.textContent = tr('确认已超时，正在刷新状态…', 'Approval timed out — refreshing…');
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
    const lang = resolveLang(getLangPref());
    const signature = JSON.stringify([lang, active, S.mode, S.running, S.queued, S.steps_undone, (S.claims || []).map(claim => claim.key)]);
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
        if (confirmText && !await notifyConfirm(confirmText, { title: tr('请确认', 'Confirm'), confirmText: tr('继续', 'Continue'), cancelText: tr('取消', 'Cancel') })) return;
        submitting = true;
        actions.querySelectorAll('button').forEach(action => { action.disabled = true; });
        error.hidden = true;
        const [ok, data] = await post(api(url), payload);
        if (room !== S?.meeting || !card.isConnected) return;
        if (!ok) {
          submitting = false;
          error.textContent = data.error || tr('操作失败，请重试。', 'Action failed. Please retry.');
          error.hidden = false;
          actions.querySelectorAll('button').forEach(action => { action.disabled = false; });
        } else {
          delete card.dataset.approvalDeadline;
          actions.replaceChildren();
          note.textContent = approval ? tr('确认已提交。', 'Decision submitted.') : tr('已安排重试。', 'Retry queued.');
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
          ? tr('这次操作需要你确认（剩余 ', 'Approval required (') + secs + tr(' 秒，超时将自动拒绝）。', 's left; auto-denies on timeout).')
          : tr('这次操作需要你确认。', 'Approval required for this action.');
        addAction(tr('仅允许这次', 'Allow Once'), 'turn/approval', {id:approval.id, decision:'allow'});
        addAction(tr('拒绝', 'Deny'), 'turn/approval', {id:approval.id, decision:'deny'});
      } else {
        note.textContent = tr('确认已结束。', 'Approval closed.');
      }
      return;
    }
    note.textContent = failure.changes === 'recorded' ? tr('这一步有已记录的文件改动。', 'This step recorded file changes.')
      : failure.changes === 'unknown' ? tr('这一步的改动无法确认，请先检查工作区。', 'Changes from this step could not be verified — check your workspace first.') : tr('这一步在讨论模式下失败。', 'This step failed in Discuss mode.');
    if (failure.step != null) {
      const inspect = document.createElement('button');
      inspect.type = 'button';
      inspect.textContent = tr('查看改动', 'View Changes');
      inspect.onclick = () => openStepChanges(failure.step);
      actions.appendChild(inspect);
    }
    if (!active) return;
    addAction(failure.mode === 'work' ? tr('保留现状并重试', 'Keep Changes & Retry') : tr('重试', 'Retry'), 'turn/retry', {id, action:'continue'},
      failure.changes === 'unknown' ? tr('这一步可能已修改文件。确认按当前工作区状态重试？', 'This step may have modified files. Retry using the current workspace state?') : '');
    if (failure.undo_possible) {
      post(api('turn/retry/preview'), {id}).then(([ok, data]) => {
        if (submitting || room !== S?.meeting || !card.isConnected || card.dataset.state !== signature) return;
        if (ok) addAction(tr('撤回后重试', 'Undo & Retry'), 'turn/retry', {id, action:'undo'}, tr('撤回这一步的 ', 'Undo ') + data.plan.items.length + tr(' 个文件改动后重试？', ' file change(s) from this step and retry?'));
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

function buildHonestContextMetrics(x) {
  const c = x && x.ctx;
  if (!c || (!c.used && !(c.ratio > 0) && !c.total_tokens && !c.cumulative)) {
    return {
      pct: null,
      barSummary: tr('暂无实测数据', 'No measured data'),
      rows: [[tr('上下文状态', 'Context'), tr('暂无实测数据', 'No measured data yet')]],
    };
  }
  const fmt = n => (typeof fmtK === 'function' ? fmtK(n) : String(n));
  const pct = (c.used && c.window)
    ? Math.min(100, Math.round((c.used * 100) / c.window))
    : (c.ratio > 0 ? Math.min(100, Math.round(c.ratio * 100)) : null);
  const isEstimated = Boolean(c.estimated || c.source === 'estimated');
  const measureTag = isEstimated ? tr('估算值', 'Estimated') : tr('实测值', 'Measured');
  const windowLabel = c.window_source === 'reference'
    ? tr('模型参考上限', 'Model reference limit')
    : c.window_source === 'custom'
      ? tr('自定义上限', 'Custom limit')
      : tr('上下文上限', 'Context limit');
  const barSummary = pct != null
    ? pct + '%' + (isEstimated ? tr('（估算）', ' (est.)') : '')
    : (c.used ? fmt(c.used) + ' tokens' : tr('暂无实测数据', 'No measured data'));
  const rows = [];
  if (c.used) rows.push([tr('当前上下文', 'Current context'), fmt(c.used) + ' tokens · ' + measureTag]);
  if (c.window) rows.push([windowLabel, fmt(c.window) + ' tokens']);
  else if (c.used) rows.push([tr('上下文上限', 'Context limit'), tr('未提供（上限未知）', 'Unknown')]);
  const cumulative = c.total_tokens || c.cumulative || c.cumulative_tokens;
  if (cumulative) rows.push([tr('累计 Token', 'Cumulative tokens'), fmt(cumulative)]);
  if (c.quota_remaining != null) rows.push([tr('实际额度', 'Quota'), String(c.quota_remaining)]);
  if (c.time) rows.push([tr('最近更新', 'Updated'), String(c.time)]);
  return { pct, barSummary, rows };
}

function drawSideAgentsPane() {
  const pane = document.getElementById('sideAgentsPane');
  if (!pane) return;
  const state = typeof S !== 'undefined' ? S : null;
  const contacts = typeof CONTACTS !== 'undefined' ? CONTACTS : [];
  const aiIds = getRoomAiIds(state);
  const allParts = (state && Array.isArray(state.participants)) ? state.participants : [];
  const humanParts = allParts.filter(id => !aiIds.includes(id));
  const openIds = new Set([...pane.querySelectorAll('details.side-agent-card[open]')].map(el => el.dataset.sideAgent));
  if (!state || !state.meeting || (!aiIds.length && !humanParts.length)) {
    pane.innerHTML = '<div class="side-pane-head"><span>' + esc(tr('成员与权限', 'Members & Permissions')) + '</span><button type="button" data-open-members-add title="' + esc(tr('管理会话成员', 'Manage room members')) + '">' + esc(tr('添加成员', 'Add Member')) + '</button></div>'
      + '<p class="hint">' + esc(tr('当前会话暂无成员', 'No members in this session yet')) + '</p>';
    const addEmpty = pane.querySelector('[data-open-members-add]');
    if (addEmpty) addEmpty.onclick = () => { if (typeof openAgents === 'function') openAgents(); };
    return;
  }
  const headHtml = '<div class="side-pane-head"><span>' + esc(tr('成员与权限', 'Members & Permissions')) + '</span>'
    + '<button type="button" data-open-members-add aria-label="' + esc(tr('管理会话成员', 'Manage room members')) + '" title="' + esc(tr('添加或管理会话成员', 'Add or manage session members')) + '">＋ ' + esc(tr('管理', 'Manage')) + '</button></div>';

  const aiHtml = aiIds.map(id => {
    const x = (state.ais && state.ais[id]) || {};
    const mo = x.model || {};
    const spec = (state.agents || contacts || []).find(a => a && a.id === id) || {};
    const desktop = isDesktopManaged(state, id);
    const name = agentDisplayName(state, contacts, id);
    const color = typeof agentColor === 'function' ? agentColor(id) : '#888';
    const legacyDirect = Boolean(typeof isLegacyDirectContact === 'function' && isLegacyDirectContact(spec));
    const isExternal = spec.driver === 'external' || spec.identity_kind === 'external_agent';
    const memberInfo = (state.members && state.members[id]) || null;
    const isOffline = Boolean(isExternal && memberInfo && !memberInfo.automatic && !memberInfo.standby);
    const sourceLabel = legacyDirect ? tr('已停用', 'Discontinued')
      : isExternal ? tr('远程', 'Remote')
      : desktop ? tr('桌面托管', 'Desktop App')
      : tr('本机', 'Local');
    const endpointLabel = legacyDirect ? tr('API Key 直连已停用', 'Discontinued')
      : desktop ? t('composer.desktopManaged')
      : ((state.execution && state.execution[id] && state.execution[id].endpoint) || (isExternal ? tr('外部连接端', 'External connector') : 'CLI'));
    const modelShort = legacyDirect
      ? tr('已停用', 'Discontinued')
      : desktop
        ? (mo.observed && mo.observed.model ? mo.observed.model : t('composer.desktopManaged'))
        : ((mo.label && mo.label !== '未获取模型索引') ? mo.label : inheritModelText(mo));
    const effortText = inheritEffortText(mo);
    const ctx = buildHonestContextMetrics(x);
    const perm = (state.permissions && state.permissions[id]) || {};
    const permBlocked = state.mode === 'work' && perm.work === false;
    const permPill = legacyDirect
      ? tr('仅历史', 'History only')
      : state.mode === 'work'
        ? (perm.work === false ? tr('仅讨论（只读）', 'Discuss only') : tr('干活', 'Work'))
        : (perm.post === false ? tr('只读', 'Read-only') : tr('仅讨论', 'Discuss'));
    const [activity, activityClass] = x.approval ? [tr('等待确认', 'Awaiting approval'), 'is-approval']
      : x.busy ? [tr('执行中', 'Running'), 'is-running']
      : x.failure != null ? [tr('上轮失败', 'Last turn failed'), 'is-failed']
      : isOffline ? [tr('未连接', 'Disconnected'), 'is-offline'] : [];
    const levelCls = ctx.pct != null ? (ctx.pct >= 80 ? ' is-hi' : ctx.pct >= 60 ? ' is-med' : '') : '';
    const ctxBarHtml = '<div class="side-ctx-row"><span class="side-ctx-label">' + esc(tr('上下文', 'Context')) + '</span>'
      + (ctx.pct != null
        ? '<span class="side-ctx-pct' + levelCls + '">' + esc(ctx.barSummary) + '</span><span class="side-ctx-track"><span class="side-ctx-fill' + levelCls + '" style="width:' + ctx.pct + '%"></span></span>'
        : '<span class="side-ctx-empty">' + esc(ctx.barSummary) + '</span>')
      + '</div>';
    const detailRows = [
      [tr('执行端', 'Endpoint'), endpointLabel],
      [tr('模型', 'Model'), modelShort],
      effortText ? [tr('思考强度', 'Effort'), effortText] : null,
      ...ctx.rows,
      [tr('会话权限', 'Permissions'), [perm.read !== false ? tr('读', 'Read') : '', perm.post !== false ? tr('发言', 'Post') : '', perm.work !== false ? tr('干活', 'Work') : tr('不改文件', 'No edits')].filter(Boolean).join(' · ')],
      isExternal ? [tr('连接状态', 'Connection'), isOffline ? tr('未连接', 'Offline') : tr('在线', 'Online')] : null,
    ].filter(Boolean);

    return '<details class="side-agent-card" data-side-agent="' + esc(id) + '"' + (openIds.has(id) ? ' open' : '') + '>'
      + '<summary class="side-agent-summary">'
      + '<div class="side-agent-head"><span class="side-agent-dot' + (isOffline ? ' is-offline' : x.busy ? ' is-busy' : '') + '" style="--c:' + esc(color) + '"></span>'
      + '<span class="side-agent-name">' + esc(name) + '</span>'
      + '<span class="side-agent-perm' + (permBlocked ? ' is-warn' : '') + '">' + esc(permPill) + '</span></div>'
      + '<div class="side-agent-sub">' + esc(modelShort + ' · ' + sourceLabel)
      + (activity ? ' · <strong class="side-agent-activity ' + activityClass + '">' + esc(activity) + '</strong>' : '') + '</div>'
      + (legacyDirect ? '<div class="side-agent-sub">' + esc(tr('API Key 直连已取消，仅保留历史记录', 'Direct API Key discontinued; history preserved')) + '</div>' : ctxBarHtml)
      + '</summary>'
      + '<div class="side-agent-body">'
      + '<div class="side-agent-kv">' + detailRows.map(([k, v]) => '<div class="side-kv-row"><span>' + esc(k) + '</span><strong>' + esc(v) + '</strong></div>').join('') + '</div>'
      + '<div class="side-agent-actions">'
      + (permBlocked ? '<button type="button" data-open-perms="' + esc(id) + '">' + esc(tr('开启干活权限', 'Allow Work')) + '</button>' : '')
      + '<button type="button" data-open-ai="' + esc(id) + '">' + esc(tr('模型与执行端', 'Model & Endpoint')) + '</button>'
      + '<button type="button" data-open-members-add>' + esc(tr('更多设置', 'More Settings')) + '</button>'
      + '</div></div></details>';
  }).join('');

  const humanHtml = humanParts.length
    ? '<div class="side-human-group"><div class="side-pane-subhead">' + esc(tr('其他参与成员', 'Other Participants')) + '</div>'
      + humanParts.map(id => {
        const spec = (state.agents || contacts || []).find(a => a && a.id === id) || {};
        const name = agentDisplayName(state, contacts, id);
        const perm = (state.permissions && state.permissions[id]) || {};
        const role = spec.identity_kind === 'guest' ? tr('访客', 'Guest') : tr('联系人', 'Contact');
        return '<div class="side-human-row"><span>' + esc(name) + '</span><small>' + esc(role + ' · ' + (perm.post !== false ? tr('可发言', 'Can post') : tr('只读', 'Read-only'))) + '</small></div>';
      }).join('') + '</div>'
    : '';

  pane.innerHTML = headHtml + aiHtml + humanHtml;
  pane.querySelectorAll('[data-open-members-add]').forEach(btn => {
    btn.onclick = () => { if (typeof openAgents === 'function') openAgents(); };
  });
}

// 具体生效的模型 / 强度文案：直接显示实际生效值，不再用「跟随接入设置」占位
function inheritModelText(mo) {
  const v = (mo && (mo.model || mo.effective_model || mo.default_model || (mo.observed && mo.observed.model) || (mo.models && mo.models[0]))) || '';
  if (!v) return tr('未获取模型索引', 'Model catalog unavailable');
  return typeof modelOptionLabel === 'function' ? modelOptionLabel(mo, v) : v;
}
function inheritEffortText(mo) {
  const e = (mo && (mo.effort || mo.effective_effort || mo.default_effort || (mo.observed && mo.observed.effort))) || '';
  return e ? (typeof effortLabel === 'function' ? effortLabel(e) : (EFFORT_LABELS[e] || e)) : '';
}

// ---- Wire DOM Events ----
const dismissedNonGitRooms = new Set();
function openNonGitGuideModal() {
  if (typeof showModal !== 'function') return;
  showModal(
    '<div class="connection-heading"><h3>' + htmlEsc(tr('如何为文件夹开启版本记录（Git）', 'How to Enable Version History (Git)')) + '</h3>'
    + '<button type="button" data-modal-close aria-label="' + htmlEsc(tr('关闭', 'Close')) + '">×</button></div>'
    + '<p class="hint">' + htmlEsc(tr('AnY 不会在未经确认的情况下自动初始化 Git 仓库。如果你希望在干活模式中支持按步撤回，可在终端中进入该文件夹手动执行：', 'AnY never runs git init automatically. To enable step-by-step undo in Work mode, run these commands in your terminal inside that folder:')) + '</p>'
    + '<pre class="message-text">git init\ngit add .\ngit commit -m "Initial commit"</pre>'
    + '<p class="hint">' + htmlEsc(tr('完成后重新打开会话或刷新状态，AnY 就会自动启用按步快照与撤回。', 'Afterward, refresh the session and AnY will automatically enable step snapshots and undo.')) + '</p>'
    + '<div class="btns"><button type="button" class="pri" data-modal-close>' + htmlEsc(tr('知道了', 'Got it')) + '</button></div>'
  );
}
async function openSandboxExperienceModal() {
  if (typeof showModal !== 'function') return;
  const [ok, res] = await post('/api/workspace/sandbox-dir', {});
  if (!ok || !res?.path) {
    await notifyAlert(res?.error || tr('暂时无法创建安全测试目录。', 'Unable to prepare sandbox folder right now.'), { title: tr('创建失败', 'Sandbox Unavailable') });
    return;
  }
  const sandboxPath = res.path;
  const hasDesktop = Boolean(window.anyDesktop && typeof window.anyDesktop.openPath === 'function');
  showModal(
    '<div class="connection-heading"><h3>' + htmlEsc(tr('安全测试目录已就绪', 'Safe Sandbox Folder Ready')) + '</h3>'
    + '<button type="button" data-modal-close aria-label="' + htmlEsc(tr('关闭', 'Close')) + '">×</button></div>'
    + '<p>' + htmlEsc(tr('这个测试目录与你的真实项目完全隔离，不会覆盖已有文件，也不会在真实项目中创建示例文件。', 'This folder is isolated from your real projects. Existing files are never overwritten, and no demo files are created in your real projects.')) + '</p>'
    + '<p class="hint">' + htmlEsc(tr('实际目录路径：', 'Sandbox path:')) + '</p>'
    + '<pre class="message-text">' + htmlEsc(sandboxPath) + '</pre>'
    + '<p class="hint">' + htmlEsc(tr('测试过程中产生的文件都会保存在这里，随时可自行清理。', 'All test files created during your trial stay inside this folder and can be cleaned up anytime.')) + '</p>'
    + '<div class="btns">'
    + (hasDesktop ? '<button type="button" id="sandboxOpenFolder">' + htmlEsc(tr('打开目录', 'Open Folder')) + '</button>' : '')
    + '<button type="button" class="pri" id="sandboxStartRoom">' + htmlEsc(tr('在测试目录新建会话', 'New Session in Sandbox')) + '</button>'
    + '<button type="button" data-modal-close>' + htmlEsc(tr('关闭', 'Close')) + '</button>'
    + '</div>'
  );
  const openBtn = document.getElementById('sandboxOpenFolder');
  if (openBtn) openBtn.onclick = () => window.anyDesktop?.openPath?.(sandboxPath).catch(() => {});
  const startBtn = document.getElementById('sandboxStartRoom');
  if (startBtn) startBtn.onclick = async () => {
    startBtn.disabled = true;
    const [rOk, room] = await post('/api/rooms/new', {
      title: tr('安全测试体验', 'Sandbox Trial'),
      workdir: sandboxPath,
      mode: 'work',
      client_request_id: 'sandbox_' + Date.now().toString(36),
    });
    startBtn.disabled = false;
    if (!rOk || !room?.id) {
      await notifyAlert(room?.error || tr('创建测试会话失败', 'Failed to create sandbox session'), { title: tr('创建失败', 'Failed') });
      return;
    }
    hideModal();
    if (typeof pollRooms === 'function') await pollRooms();
    if (typeof switchRoom === 'function') await switchRoom(room.id);
  };
}
function syncNonGitBanner() {
  const feedEl = document.getElementById('feed');
  if (!feedEl || !feedEl.parentNode) return;
  let banner = document.getElementById('nonGitBanner');
  const shouldShow = Boolean(S && S.meeting && S.workdir && !S.git && !dismissedNonGitRooms.has(S.meeting) && !(window.anyWorkspaceDir?.isRemoteActive?.()));
  if (!shouldShow) {
    if (banner) banner.hidden = true;
    return;
  }
  const lang = resolveLang(getLangPref());
  if (!banner) {
    banner = document.createElement('div');
    banner.id = 'nonGitBanner';
    banner.className = 'non-git-banner';
    banner.setAttribute('role', 'status');
    feedEl.parentNode.insertBefore(banner, feedEl);
  }
  if (banner.dataset.lang !== lang) {
    banner.dataset.lang = lang;
    banner.innerHTML =
      '<span>' + htmlEsc(tr('这个文件夹尚未启用版本记录。AI 可以修改其中的文件，但部分改动可能无法自动撤回。', 'This folder does not have version history enabled yet. AIs can edit files here, but some changes cannot be undone automatically.')) + '</span>'
      + '<div class="non-git-banner-actions">'
      + '<button type="button" id="nonGitContinue">' + htmlEsc(tr('继续使用', 'Continue')) + '</button>'
      + '<button type="button" id="nonGitChangeDir">' + htmlEsc(tr('更换文件夹', 'Change Folder')) + '</button>'
      + '<button type="button" id="nonGitLearn">' + htmlEsc(tr('了解如何开启版本记录', 'Learn Git Setup')) + '</button>'
      + '<button type="button" class="pri" id="nonGitSandbox">' + htmlEsc(tr('在安全测试目录中体验', 'Try Safe Sandbox')) + '</button>'
      + '</div>';
    banner.querySelector('#nonGitContinue').onclick = () => {
      if (S && S.meeting) dismissedNonGitRooms.add(S.meeting);
      banner.hidden = true;
    };
    banner.querySelector('#nonGitChangeDir').onclick = () => {
      const pid = activeProjectId();
      const proj = pid && typeof PROJECTS !== 'undefined' ? PROJECTS.find(p => p.id === pid) : null;
      if (proj && typeof window.openProject === 'function') window.openProject(proj);
      else openAppSettings('execution');
    };
    banner.querySelector('#nonGitLearn').onclick = () => openNonGitGuideModal();
    banner.querySelector('#nonGitSandbox').onclick = () => { void openSandboxExperienceModal(); };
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
    ? '<div class="hr-pop-note">' + tr('连接已断开', 'Disconnected') + '</div>'
    : m.hasFailure
      ? '<div class="hr-pop-note">' + tr('上一轮失败', 'Last turn failed') + '</div>'
      : m.hasApproval
        ? '<div class="hr-pop-note">' + tr('等待确认', 'Awaiting approval') + '</div>'
        : '';
  pop.innerHTML =
    '<div class="hr-pop-head">'
    + '<span class="hr-pop-title"><span class="hr-pop-brand" style="background:' + htmlEsc(m.color) + '"></span><span>' + htmlEsc(m.label) + '</span></span>'
    + '<span class="hr-pop-badge is-' + m.status + '">' + htmlEsc(m.statusText) + '</span>'
    + '</div>'
    + '<div class="hr-pop-rows">'
    + '<div class="hr-pop-row"><span class="hr-pop-k">' + tr('模型', 'Model') + '</span><span class="hr-pop-v">' + htmlEsc(m.modelLabel) + '</span></div>'
    + '<div class="hr-pop-row"><span class="hr-pop-k">' + tr('执行端', 'Endpoint') + '</span><span class="hr-pop-v">' + htmlEsc(m.endpointLabel) + '</span></div>'
    + '</div>'
    + '<div class="hr-pop-ctx">'
    + '<div class="hr-pop-ctx-top"><span class="hr-pop-k">' + tr('上下文使用', 'Context Usage') + '</span><span class="hr-pop-ctx-pct' + levelCls + '">' + htmlEsc(m.ctxSummary) + '</span></div>'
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
  if (typeof window !== 'undefined' && window.anyWorkspaceDir?.isRemoteActive?.()) {
    if (box) box.hidden = true;
    hideHeaderRosterPopover(true);
    return;
  }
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


export { activeProjectId, attachRoomFeedback, currentSideTab, drawSideAgentsPane, ensureRoomTools, isLocalWorkspace, openInspectorTab, renderOnboarding, setSideTab, syncHeaderRosterPills, syncNonGitBanner, syncRoomFeedback, syncVerificationBanner };
