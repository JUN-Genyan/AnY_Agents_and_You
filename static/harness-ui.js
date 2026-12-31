import { applyLang, applyTheme, getLangPref, getThemePref, notifyAlert, resolveLang, root, tr } from './app/theme-i18n.js';
import { applySlashSelection, blockedWorkTargets, buildHeaderRosterPillModel, buildMentionItems, buildModelChipState, buildOnboardingState, buildSlashMenuModel, buildVerificationTrackerState, classifyExtensionBadges, composerMention, extractExplicitMentions, filterSlashCommands, filterSlashSkills, getRoomAiIds, isDesktopManaged, parseComposerSlashCommand, parseMentionQuery, parseSlashQuery, resolveComposerTarget, validateImportPayload } from './app/harness-models.js';
import { attachRoomFeedback, currentSideTab, drawSideAgentsPane, openInspectorTab, setSideTab, syncHeaderRosterPills, syncNonGitBanner, syncRoomFeedback, syncVerificationBanner } from './app/inspector-tabs.js';
import { handleComposerSlashCommand, invalidateRoomTools, closeComposerPopover, closeSlashMenu, moveSlashSelection, openSlashSkillsModal, pickSlashItem, prewarmRoomTools, renderComposerModelPopover, slashActiveIndex, slashState, syncComposerBar, updateSlashMenu } from './app/composer-bar.js';
import { applyInterfacePrefs, mountHostNavigation, openAppSettings } from './app/settings-center.js';

// AnY Harness UI (M2 + M3):
// - Theme (system / light / dark) and Language (auto / zh-CN / en)
// - Composer bar (mode, target-aware model chip + popover, extensions shortcut, / skill menu)
// - Right inspector 3-tab controller (Agents / Board / Output) with inline session tools
// - Global Settings center (General / Agents & Connections / Extensions / About & Updates)
// ===== Export pure API for Node unit tests =====
const exported = {
  handleComposerSlashCommand, invalidateRoomTools,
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
export default exported;

function syncHarnessUi() {
  syncComposerBar();
  setSideTab(currentSideTab);
  prewarmRoomTools();
  syncVerificationBanner();
  syncRoomFeedback();
  syncHeaderRosterPills();
  syncNonGitBanner();
}

if (typeof document !== 'undefined') {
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
  const navCloudLoginBtn = document.getElementById('navCloudLoginBtn');
  if (navCloudLoginBtn) navCloudLoginBtn.onclick = () => openAppSettings('cloud');
  const openCloudAccountBtn = document.getElementById('openCloudAccountBtn');
  if (openCloudAccountBtn) openCloudAccountBtn.onclick = () => openAppSettings('cloud');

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
      const extra = visible.length > 1 ? tr(' 等 ' + visible.length + ' 台设备', ' and ' + (visible.length - 1) + ' more') : '';
      banner.hidden = false;
      banner.innerHTML = '<span>' + tr('设备「', 'Device "') + esc(first.label) + tr('」', '"') + esc(extra) + tr('正在请求设备用户登录', ' is requesting device login approval') + '</span>'
        + '<span class="device-pending-actions"><button type="button" class="pri" id="devicePendingOpen">' + tr('去输入 6 位码批准', 'Enter 6-Digit Code') + '</button>'
        + '<button type="button" id="devicePendingDismiss">' + tr('稍后', 'Later') + '</button></span>';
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
        effSel.innerHTML = choices.map(c => '<option value="' + esc(c) + '"' + (c === picked ? ' selected' : '') + '>' + esc(typeof effortLabel === 'function' ? effortLabel(c) : (EFFORT_LABELS[c] || c)) + '</option>').join('');
        effSel.value = picked;
        effSel.disabled = false;
      } else {
        effSel.innerHTML = '<option value="">' + tr('不支持思考强度', 'Effort not supported') + '</option>';
        effSel.value = '';
        effSel.disabled = true;
      }
    });
    composerPopover.addEventListener('click', async e => {
      const rid = RID;
      const refreshBtn = e.target.closest('[data-pop-refresh]');
      if (refreshBtn && rid) {
        const aiId = refreshBtn.dataset.popRefresh;
        refreshBtn.disabled = true;
        refreshBtn.textContent = tr('刷新中…', 'Refreshing…');
        try {
          const [ok, j] = await post(roomApi(rid, 'models/refresh'), { ai: aiId });
          if (rid !== RID) return;
          if (!ok) throw Error((j && j.error) || tr('刷新模型索引失败', 'Failed to refresh model catalog'));
          await loadState();
          if (rid === RID) renderComposerModelPopover();
        } catch (err) {
          if (rid === RID) {
            await notifyAlert((err && err.message) || tr('刷新模型索引失败', 'Failed to refresh model catalog'), { title: tr('刷新失败', 'Refresh Failed') });
            refreshBtn.disabled = false;
            refreshBtn.textContent = tr('刷新索引', 'Refresh Catalog');
          }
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
      if (saveBtn && rid) {
        const aiId = saveBtn.dataset.popSave;
        const modelSel = composerPopover.querySelector('[data-pop-model="' + aiId + '"]');
        const effSel = composerPopover.querySelector('[data-pop-effort="' + aiId + '"]');
        saveBtn.disabled = true;
        const [ok, j] = await post(roomApi(rid, 'models'), {
          ai: aiId,
          model: modelSel ? modelSel.value : '',
          effort: effSel ? effSel.value : '',
        });
        if (rid !== RID) return;
        if (!ok) {
          await notifyAlert((j && j.error) || tr('保存失败', 'Save failed'), { title: tr('保存失败', 'Save Failed') });
          saveBtn.disabled = false;
          return;
        }
        await loadState();
        if (rid === RID) renderComposerModelPopover();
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
      const empty=feedEl&&!feedEl.querySelector('.msg,.agent-progress,#blankWelcomeCard');
      document.body.classList.toggle('chat-empty',!!empty);
      let noRoom=true;
      try{noRoom=(typeof RID==='undefined')||!RID}catch(e){}
      document.body.classList.toggle('no-room',noRoom);
    };
    if(feedEl&&typeof MutationObserver==='function')new MutationObserver(syncEmpty).observe(feedEl,{childList:true,subtree:true});
    if(typeof setInterval==='function'){const gui2Timer=setInterval(syncEmpty,700);if(gui2Timer&&typeof gui2Timer.unref==='function')gui2Timer.unref()}
    syncEmpty();
  })();
}

export { exported, syncHarnessUi };
