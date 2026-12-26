import { isEn, notifyAlert, root, t, tr } from './theme-i18n.js';
import { SLASH_COMMANDS, agentDisplayName, applySlashSelection, blockedWorkTargets, buildMentionItems, buildModelChipState, buildSlashMenuModel, composerMention, getRoomAiIds, isDesktopManaged, parseComposerSlashCommand, parseMentionQuery, parseSlashQuery, resolveComposerTarget } from './harness-models.js';
import { ensureRoomTools } from './inspector-tabs.js';
import { openAppSettings } from './settings-center.js';

const toolsCache = new Map(); // key: rid + ':' + aiId -> tools payload
const toolsRequests = new Map();
let slashRevision = 0;
let slashActiveIndex = 0;
let slashState = null;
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
    modeBtn.title = restricted.length ? tr('仅只读：', 'Read-only: ') + restricted.map(id=>agentDisplayName(state,contacts,id)).join(tr('、', ', ')) : tr('切换讨论 / 干活模式', 'Switch Discuss / Work mode');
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
      if (!has) modelBtn.title = tr('请先新建或打开一个会话', 'Create or open a session first');
      else if (!getRoomAiIds(state).length) modelBtn.title = tr('当前会话暂无 AI 成员，请先在「成员与权限」中邀请 AI', 'No AI members in this session yet — invite one in Members & Permissions');
      else modelBtn.title = tr('当前仅 @ 人类成员，无需切换 AI 模型', 'Only human members are @mentioned — no AI model to switch');
    } else {
      modelBtn.title = tr('查看或切换当前会话模型', 'View or switch session models');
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
        const bNames = blocked.map(id => agentDisplayName(state, contacts, id)).join(tr('、', ', '));
        targetHint.innerHTML = '<button type="button" data-composer-perms style="border:0;background:none;padding:0;color:var(--work);font:inherit;cursor:pointer" title="' + esc(tr('点击打开成员与权限设置', 'Open Members & Permissions')) + '">'
          + esc(bNames) + tr(' 仅只读（点此开启允许干活）', ' read-only (click to allow work)') + '</button>';
      } else if (chip.target.explicit && !state.reply_policy) {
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
      : '<option value="" disabled selected>' + tr('未获取到模型索引（点刷新）', 'Catalog unavailable (click Refresh)') + '</option>';
    const effortOptions = efforts.length
      ? '<label class="pop-agent-field"><span>' + esc(t('composer.effortField')) + '</span><select data-pop-effort="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>'
        + efforts.map(e => '<option value="' + esc(e) + '"' + (e === curEffort ? ' selected' : '') + '>' + esc(typeof effortLabel === 'function' ? effortLabel(e) : (EFFORT_LABELS[e] || e)) + '</option>').join('') + '</select></label>'
      : '';
    return '<div class="pop-agent-row" data-pop-ai="' + esc(id) + '">'
      + '<div class="pop-agent-top"><b>' + esc(name) + '</b><span class="pop-agent-status">' + esc(statusText) + '</span></div>'
      + '<div class="pop-agent-controls"><label class="pop-agent-field"><span>' + esc(t('composer.modelField')) + '</span><select data-pop-model="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + modelOptions + '</select></label>' + effortOptions + '</div>'
      + '<div class="pop-agent-foot"><button type="button" data-pop-refresh="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + tr('刷新索引', 'Refresh') + '</button><button type="button" data-pop-open="' + esc(id) + '">' + esc(t('composer.openFull')) + '</button>'
      + '<button type="button" class="pri" data-pop-save="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' + esc(t('composer.save')) + '</button></div></div>';
  }).join('');

  pop.innerHTML = '<div class="composer-popover-head"><strong>' + esc(t('composer.model')) + '</strong><button type="button" id="popCloseBtn" aria-label="' + esc(tr('关闭', 'Close')) + '">&times;</button></div>' + rows;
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
    + (canBack ? '<div class="connection-heading"><button type="button" class="modal-back" id="skillsBackBtn">' + tr('← 返回', '← Back') + '</button><h3>' + tr('技能与工具配置（当前会话）', 'Skills & Tools (Current Session)') + '</h3><button type="button" id="skillsHeaderClose" aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div>' : '<h3>' + tr('技能与工具配置（当前会话）', 'Skills & Tools (Current Session)') + '</h3>');
  if (preferredAi && isDesktopManaged(S, preferredAi)) {
    html += '<p class="hint">' + esc(agentDisplayName(S, CONTACTS, preferredAi)) + tr(' 为桌面端接入，技能与扩展由原软件管理，请在原软件中使用。', ' is connected via desktop app. Manage its skills and extensions in the host app.') + '</p>';
  }
  if (configurable.length > 1) {
    html += '<div class="ext-subtabs" role="tablist" style="margin-bottom:10px">'
      + configurable.map(id => '<button type="button" role="tab" data-skills-ai="' + esc(id) + '" aria-selected="' + String(id === activeAi) + '">' + esc(agentDisplayName(S, CONTACTS, id)) + '</button>').join('')
      + '</div>';
  }
  if (activeAi) {
    html += '<div id="toolsBox"><div class="hint">' + tr('读取中…', 'Loading…') + '</div></div>';
  } else {
    html += '<p class="hint">' + (desktopIds.length ? tr('当前会话的成员均为桌面端管理，请在原软件中管理技能与工具。', 'All members in this session are managed by their desktop apps. Manage skills and tools in each host app.') : tr('当前会话没有可配置的 Agent 成员。', 'No configurable agent members in this session.')) + '</p>';
  }
  html += '<div class="btns" style="margin-top:14px"><button type="button" id="skillsOpenExt">' + tr('全局扩展与导入', 'Global Extensions & Import') + '</button><button type="button" id="skillsCloseBtn">' + tr('关闭', 'Close') + '</button></div></div>';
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
        await notifyAlert(name + tr(' 当前不由 CLI 执行，请在当前执行端压缩。', ' is not running via CLI. Compact it in its current endpoint.'), { title: tr('无法压缩', 'Cannot Compact') });
        return false;
      }
      if (x.handed_off) {
        await notifyAlert(name + tr(' 在终端里，收回来再压。', ' is handed off to terminal. Return it first to compact.'), { title: tr('无法压缩', 'Cannot Compact') });
        return false;
      }
      if (x.compacting) {
        await notifyAlert(name + tr(' 正在压缩中。', ' is already compacting.'), { title: tr('正在压缩', 'Compacting') });
        return false;
      }
      if (x.can_compact === false) {
        await notifyAlert(name + tr(' 还没建会话，或暂无可压缩的新记录。', ' has no session yet or no new turns to compact.'), { title: tr('暂无可压缩内容', 'Nothing to Compact') });
        return false;
      }
    }
    for (const id of ids) {
      const [ok, j] = await post(api('compact'), { ai: id });
      if (!ok) { await notifyAlert((j && j.error) || tr('压缩失败', 'Compact failed'), { title: tr('压缩失败', 'Compact Failed') }); return false; }
    }
  } else {
    const compressible = ids.filter(id => {
      const x = (S.ais && S.ais[id]) || {};
      return !isDesktopManaged(S, id) && !x.handed_off && !x.compacting && x.can_compact !== false;
    });
    if (!compressible.length) {
      await notifyAlert(tr('当前没有可压缩的成员（可能尚未建立会话、无可压缩新记录或由桌面端管理）。', 'No members can be compacted right now (no active session, no new turns, or desktop-managed).'), { title: tr('无法压缩', 'Cannot Compact') });
      return false;
    }
    if (compressible.length === aiIds.length) {
      const [ok, j] = await post(api('compact'), {});
      if (!ok) { await notifyAlert((j && j.error) || tr('压缩失败', 'Compact failed'), { title: tr('压缩失败', 'Compact Failed') }); return false; }
    } else {
      for (const id of compressible) {
        const [ok, j] = await post(api('compact'), { ai: id });
        if (!ok) { await notifyAlert((j && j.error) || tr('压缩失败', 'Compact failed'), { title: tr('压缩失败', 'Compact Failed') }); return false; }
      }
    }
  }
  await loadState();
  if (typeof poll === 'function') poll();
  return true;
}

function showSlashHelpModal() {
  if (typeof showModal !== 'function') return;
  const en = isEn();
  const rows = SLASH_COMMANDS.map(cmd => {
    const hint = en ? (cmd.argsHintEn ?? cmd.argsHint) : cmd.argsHint;
    const desc = en ? (cmd.descEn || cmd.desc) : cmd.desc;
    return '<tr><td><code>/' + esc(cmd.name) + (hint ? ' ' + esc(hint) : '') + '</code></td><td>' + esc(desc) + '</td></tr>';
  }).join('');
  showModal(
    '<div id="slashHelpModal">'
    + '<div class="connection-heading"><h3>' + tr('全部内置命令', 'All Built-in Commands') + '</h3><button type="button" id="slashHelpClose" aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div>'
    + '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px">'
    + '<p class="hint" style="margin:0;flex:1 1 260px">' + tr('在输入框输入 <code>/</code> 可同时检索内置命令与各 Agent 技能；发送以斜杠开头的普通文字可用 <code>//</code> 开头。', 'Type <code>/</code> in the composer to search built-in commands and agent skills; start with <code>//</code> to send plain text beginning with a slash.') + '</p>'
    + '<button type="button" class="pri" id="slashHelpOpenGuide">' + tr('使用教学与动态演示', 'Interactive Guide & Demos') + '</button>'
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
      if (!want) { await notifyAlert(tr('用法：/mode discuss 或 /mode work', 'Usage: /mode discuss or /mode work'), { title: tr('命令用法', 'Command Usage') }); return false; }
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
    case 'debate-resume': {
      if (typeof canResumeDebate !== 'function' || !canResumeDebate()) {
        await notifyAlert(tr('当前没有可从断点恢复的论道。', 'No interrupted debate available to resume.'), { title: tr('无法恢复论道', 'Cannot Resume Debate') });
        return false;
      }
      openDebateResume();
      return true;
    }
    case 'debate-continue': {
      if (typeof canContinueDebate !== 'function' || !canContinueDebate()) {
        await notifyAlert(tr('当前没有可继续的论道。', 'No finished debate available to continue.'), { title: tr('无法继续论道', 'Cannot Continue Debate') });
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
      if (!ok) { await notifyAlert((j && j.error) || tr('当前没有可结束的论道', 'No active debate to finish'), { title: tr('操作失败', 'Action Failed') }); return false; }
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
      if (!ai) { await notifyAlert(tr('请指定要操作的 @成员，例如：/', 'Specify a target @member, e.g. /') + command + ' claude', { title: tr('缺少成员', 'Member Required') }); return false; }
      const [ok, j] = await post(api('handoff'), { ai, on: command === 'handoff' });
      if (!ok) { await notifyAlert((j && j.error) || tr('操作失败', 'Action failed'), { title: tr('操作失败', 'Action Failed') }); return false; }
      await loadState();
      if (typeof poll === 'function') poll();
      if (command === 'handoff' && typeof openAi === 'function') openAi(ai);
      return true;
    }
    case 'announce':
      if (argText) {
        const [ok, j] = await post(api('announcement'), { text: argText });
        if (!ok) { await notifyAlert((j && j.error) || tr('公告保存失败', 'Failed to save goal'), { title: tr('保存失败', 'Save Failed') }); return false; }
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
      if (!m) { await notifyAlert(tr('用法：/done #待办编号', 'Usage: /done #<id>'), { title: tr('命令用法', 'Command Usage') }); return false; }
      if (typeof boardPost === 'function') await boardPost({ op: 'done', id: Number(m[0]) });
      return true;
    }
    case 'undo': {
      const steps = ((S && S.steps) || []).filter(st => !st.undone);
      if (!steps.length) {
        if (typeof setMeetingSide === 'function') setMeetingSide(true);
        await notifyAlert(tr('当前会话暂无可撤回的文件修改步骤。', 'No file-edit steps to undo in this session.'), { title: tr('暂无可撤回步骤', 'Nothing to Undo') });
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
        if (!ok) { await notifyAlert((j && j.error) || tr('重命名失败', 'Rename failed'), { title: tr('重命名失败', 'Rename Failed') }); return false; }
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
    await notifyAlert(parsed.error, { title: tr('命令提示', 'Command Notice') });
    return { handled: true, clear: false };
  }
  const ok = await executeSlashCommand(parsed.command, parsed.targetIds, parsed.explicitTarget, parsed.argText);
  return { handled: true, clear: Boolean(ok) };
}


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
    menu.innerHTML = '<div class="slash-section-head"><span>' + tr('@ 提及成员', '@ Mention Member') + '</span><span class="slash-section-meta">' + items.length + tr(' 位', '') + '</span></div>'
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
      html += '<div class="slash-section-head"><span>' + tr('内置命令 · Harness 与会话', 'Built-in Commands · Harness & Session') + '</span><span class="slash-section-meta">' + model.commandItems.length + tr(' 项', '') + '</span></div>';
      html += model.commandItems.map(item => renderSlashItem(item, cursorIdx++, false)).join('');
    }
    if (model.skillItems.length) {
      const ownerMeta = model.singleSkillOwnerLabel
        ? esc(model.singleSkillOwnerLabel) + ' · ' + model.skillItems.length + tr(' 项', '')
        : tr('多成员 · ', 'Multiple · ') + model.skillItems.length + tr(' 项', '');
      html += '<div class="slash-section-head"><span>' + tr('Agent 技能', 'Agent Skills') + '</span><span class="slash-section-meta">' + ownerMeta + '</span></div>';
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

function prewarmRoomTools() {
  if (typeof fetch !== 'function' || typeof api !== 'function' || !RID || !S || S.meeting !== RID) return;
  (S.participants || []).filter(id => !isDesktopManaged(S, id)).forEach(id => {
    if (!toolsCache.has(RID + ':' + id)) ensureRoomTools(id);
  });
}


export { handleComposerSlashCommand, invalidateRoomTools, closeComposerPopover, closeSlashMenu, moveSlashSelection, openSlashSkillsModal, pickSlashItem, prewarmRoomTools, renderComposerModelPopover, slashActiveIndex, slashState, syncComposerBar, toolsCache, toolsRequests, updateSlashMenu };
