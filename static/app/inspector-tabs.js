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
    ? '<div class="onboard-ai-chips">' + model.roomAis.map(a => {
        const pill = buildHeaderRosterPillModel(
          a.id,
          a,
          (state && state.ais && state.ais[a.id]) || {},
          (state && state.members && state.members[a.id]) || null,
          (state && state.execution && state.execution[a.id]) || null,
          new Set((state && state.running) || [])
        );
        const dotColor = pill.status === 'working' ? '#e59423' : pill.status === 'disconnected' ? '#9ca3af' : pill.status === 'failed' ? '#d97706' : '#2f9e5b';
        const suffix = pill.status === 'disconnected' ? ' <small style="color:var(--mut)">(' + htmlEsc(pill.statusText) + ')</small>' : '';
        return '<span class="onboard-ai-chip" style="--c:' + dotColor + '"><span class="onboard-ai-dot"></span>' + htmlEsc(a.label) + suffix + '</span>';
      }).join('') + '</div>'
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
  const observed = globalThis.observedFiles?.(S || {}) || '';
  const signature = JSON.stringify([lang, room, rows, step?.seq, S?.steps_undone, observed]);
  if (signature === changesPaneSignature) return;
  changesPaneSignature = signature;
  if (!step) {
    pane.innerHTML = observed || '<p class="hint">' + tr('这场会话还没有记录到文件改动。', 'No file changes recorded in this session yet.') + '</p>';
    return;
  }
  const undone = (S?.steps_undone || []).includes(step.seq);
  pane.innerHTML = observed + '<label class="change-step-label">' + tr('改动步骤', 'Edit Step') + '<select data-change-step>' + rows.map(row =>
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

function drawSideAgentsPane() {
  const pane = document.getElementById('sideAgentsPane');
  if (!pane) return;
  const state = typeof S !== 'undefined' ? S : null;
  const contacts = typeof CONTACTS !== 'undefined' ? CONTACTS : [];
  const aiIds = getRoomAiIds(state);
  if (!state || !state.meeting || !aiIds.length) {
    pane.innerHTML = '<p class="hint">' + tr('暂无 AI 成员', 'No AI members yet') + '</p>';
    return;
  }
  const markup = aiIds.map(id => {
    const x = (state.ais && state.ais[id]) || {};
    const mo = x.model || {};
    const desktop = isDesktopManaged(state, id);
    const name = agentDisplayName(state, contacts, id);
    const color = typeof agentColor === 'function' ? agentColor(id) : '#888';
    const legacyDirect = state.agents?.some(agent => agent.id === id && typeof isLegacyDirectContact === 'function' && isLegacyDirectContact(agent));
    const endpointLabel = legacyDirect ? tr('已停用', 'Discontinued') : desktop ? t('composer.desktopManaged') : ((state.execution && state.execution[id] && state.execution[id].endpoint) || 'CLI').toUpperCase();
    const modelDesc = legacyDirect
      ? tr('API Key 直连已停用', 'Direct API Key discontinued')
      : desktop
        ? (mo.observed && mo.observed.model ? tr('实际回报：', 'Reported: ') + mo.observed.model : t('composer.desktopManaged'))
        : ((mo.label && mo.label !== '未获取模型索引') ? mo.label : inheritModelText(mo));
    const ctxDesc = typeof ctxTitle === 'function' ? ctxTitle(x) : '';
    const permission = state.mode !== 'work' ? tr('仅讨论', 'Discussion')
      : state.permissions?.[id]?.work === true ? tr('允许干活', 'Work allowed') : tr('查看权限', 'Check permissions');
    const permBlocked = state.mode === 'work' && state.permissions && state.permissions[id] && state.permissions[id].work === false;
    const [activity, activityClass] = x.approval ? [tr('等你确认', 'Awaiting approval'), 'is-approval']
      : x.busy ? [tr('运行中', 'Running'), 'is-running'] : x.failure != null ? [tr('执行失败', 'Failed'), 'is-failed'] : [];
    return '<div class="side-agent-card" data-side-agent="' + esc(id) + '">'
      + '<div class="side-agent-head"><span class="side-agent-dot" style="--c:' + esc(color) + '"></span>'
      + '<span class="side-agent-name">' + esc(name) + '</span>'
      + '<span class="side-agent-badge' + (desktop ? ' desktop' : '') + '">' + esc(endpointLabel) + '</span></div>'
      + (activity ? '<p class="side-agent-meta side-agent-activity ' + activityClass + '">' + esc(activity) + '</p>' : '')
      + (permBlocked ? '<p class="side-agent-meta" style="color:var(--work)">' + tr('未开启干活权限（只读）', 'Read-only (Work off)') + '</p>' : '')
      + '<p class="side-agent-meta">' + esc(modelDesc) + (legacyDirect ? '<br>' + tr('仅保留历史数据，不能再参与讨论', 'History preserved only; can no longer reply') : ctxDesc ? '<br>' + esc(ctxDesc) : '') + '</p>'
      + (legacyDirect || permBlocked ? '' : '<p class="side-agent-meta">'+esc(permission)+'</p>')
      + '<div class="side-agent-actions">'
      + (permBlocked ? '<button type="button" data-open-perms="' + esc(id) + '">' + tr('开启允许干活', 'Allow Work') + '</button>' : '')
      + '<button type="button" data-open-ai="' + esc(id) + '">' + tr('模型与执行端', 'Model & Endpoint') + '</button>'
      + '</div></div>';
  }).join('');
  if (pane.innerHTML !== markup) pane.innerHTML = markup;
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
function syncNonGitBanner() {
  const feedEl = document.getElementById('feed');
  if (!feedEl || !feedEl.parentNode) return;
  let banner = document.getElementById('nonGitBanner');
  const shouldShow = Boolean(S && S.meeting && S.mode === 'work' && S.workdir && !S.git && !dismissedNonGitRooms.has(S.meeting));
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
    banner.innerHTML = '<span>' + tr('这个文件夹未检测到 Git 版本记录。AI 可以修改文件，部分改动可能无法自动撤回。', 'No Git history detected. AI edits may not be reversible.') + '</span>'
      + '<button type="button" id="nonGitHelp">' + tr('开启版本记录说明','About version history') + '</button>'
      + '<button type="button" id="nonGitFolder">' + tr('换目录或新建体验会话','Choose another folder or practice') + '</button>'
      + '<button type="button" id="nonGitDismiss">' + tr('继续使用', 'Continue') + '</button>';
    banner.querySelector('#nonGitHelp').onclick = () => uiAlert(tr(
      '请先备份重要文件。可在 Git 工具中选择这个文件夹，初始化仓库，检查要加入的文件并创建第一次提交。不要加入密钥或账号资料。AnY 不会自动初始化仓库。',
      'Back up important files. In a Git client, initialize this folder, review files and create a first commit. Exclude secrets. AnY never initializes it automatically.'));
    banner.querySelector('#nonGitFolder').onclick = () => openNew(false,'');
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
    ? '<div class="hr-pop-note">' + tr('连接已断开（待命或连接端未在线）', 'Disconnected (listener or connector offline)') + '</div>'
    : m.hasFailure
      ? '<div class="hr-pop-note">' + tr('上一轮执行失败，本机仍在线，再次 @ 即可重试', 'Last turn failed; still online — mention again to retry') + '</div>'
      : m.hasApproval
        ? '<div class="hr-pop-note">' + tr('等待确认', 'Awaiting approval') + '</div>'
        : '';
  const letter = htmlEsc((meta.letter || m.label.slice(0, 1) || '?').toUpperCase());
  pop.innerHTML =
    '<div class="hr-pop-head">'
    + '<span class="hr-pop-title"><span class="hr-pop-avatar" style="--c:' + htmlEsc(m.color) + '">' + letter + '</span><span>' + htmlEsc(m.label) + '</span></span>'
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
    + noteHtml
    + '<div class="hr-pop-actions">'
    + '<button type="button" data-hr-pop-open="' + htmlEsc(ai) + '">' + tr('模型与详情', 'Model & Details') + '</button>'
    + '<button type="button" data-hr-pop-members>' + tr('成员与权限', 'Members') + '</button>'
    + '</div>';
  const openBtn = pop.querySelector('[data-hr-pop-open]');
  if (openBtn) openBtn.onclick = () => {
    hideHeaderRosterPopover(true);
    if (typeof openAi === 'function') openAi(ai);
  };
  const membersBtn = pop.querySelector('[data-hr-pop-members]');
  if (membersBtn) membersBtn.onclick = () => {
    hideHeaderRosterPopover(true);
    if (typeof openAgents === 'function') openAgents();
  };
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
    // Click toggles/pins the lightweight floating card, or opens Members on "+".
    box.addEventListener('click', e => {
      if (e.target.closest('[data-header-add-member]')) {
        hideHeaderRosterPopover(true);
        if (typeof openAgents === 'function') openAgents();
        return;
      }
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
  }).join('') + '<button type="button" class="header-roster-add" data-header-add-member aria-label="' + htmlEsc(tr('管理或添加 AI 成员', 'Manage or add AI members')) + '" title="' + htmlEsc(tr('管理或添加 AI 成员', 'Manage or add AI members')) + '">+</button>';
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
