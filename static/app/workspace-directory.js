// Unified cross-host workspace directory and remote room viewer for Desktop & Portable Web.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const escHtml = value => (typeof window.esc === 'function'
    ? window.esc(value)
    : String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])));

  let directoryData = null;
  let activeFilterHost = 'all';
  let activeRemote = null; // { hostId, hostLabel, roomId, roomTitle, scope, accountScope, cursor, earliest, hasMore, gen, pendingRequestId, pendingText }
  let remoteGen = 0;
  let remotePollTimer = 0;
  let dirPollTimer = 0;
  let loadingDir = false;

  const draftStorageKey = (accountScope, hostId, roomId) =>
    `any.ws.draft.${encodeURIComponent(accountScope || 'local')}.${encodeURIComponent(hostId)}.${encodeURIComponent(roomId)}`;

  function saveRemoteDraft(state, value) {
    if (!state) return;
    const key = draftStorageKey(state.accountScope, state.hostId, state.roomId);
    try {
      if (value) localStorage.setItem(key, value);
      else localStorage.removeItem(key);
    } catch (_) {}
  }

  function loadRemoteDraft(state) {
    if (!state) return '';
    try {
      return localStorage.getItem(draftStorageKey(state.accountScope, state.hostId, state.roomId)) || '';
    } catch (_) {
      return '';
    }
  }

  function syncSidebarHeaderLabels(section) {
    if (!section) return;
    const titleSpan = section.querySelector('.rh > span:first-child');
    if (titleSpan) titleSpan.textContent = tr('其他设备上的会话', 'Sessions on Other Devices');
    const refreshBtn = section.querySelector('#remoteDirRefresh');
    if (refreshBtn) {
      refreshBtn.title = tr('刷新同账号主机', 'Refresh hosts on this account');
      refreshBtn.textContent = loadingDir ? tr('刷新中…', 'Refreshing…') : tr('刷新', 'Refresh');
    }
  }

  function ensureSidebarSection() {
    let section = document.getElementById('remoteHostsSection');
    if (section) {
      syncSidebarHeaderLabels(section);
      return section;
    }
    const navSessions = document.getElementById('navSessions');
    if (!navSessions) return null;
    section = document.createElement('section');
    section.id = 'remoteHostsSection';
    section.className = 'projects-section remote-hosts-section';
    section.hidden = true;
    section.innerHTML =
      '<div class="rh"><span>' + escHtml(tr('其他设备上的会话', 'Sessions on Other Devices')) + '</span>'
      + '<span class="project-actions"><button type="button" id="remoteDirRefresh" title="' + escHtml(tr('刷新同账号主机', 'Refresh hosts on this account')) + '">' + escHtml(tr('刷新', 'Refresh')) + '</button></span></div>'
      + '<div id="remoteHostFilter" class="remote-host-filter" hidden></div>'
      + '<div id="remoteSearchHint" class="hint remote-search-hint" hidden></div>'
      + '<ul class="rl" id="remoteRoomList"></ul>';
    navSessions.appendChild(section);
    const refreshBtn = section.querySelector('#remoteDirRefresh');
    if (refreshBtn) refreshBtn.onclick = () => fetchDirectory(true);
    return section;
  }

  function ensureRemoteBanner() {
    let banner = document.getElementById('remoteWorkspaceBanner');
    if (banner) return banner;
    const topBanners = document.getElementById('topBanners');
    if (!topBanners) return null;
    banner = document.createElement('div');
    banner.id = 'remoteWorkspaceBanner';
    banner.className = 'remote-workspace-banner';
    banner.setAttribute('role', 'status');
    banner.hidden = true;
    topBanners.prepend(banner);
    return banner;
  }

  function renderRemoteBanner(errorText = '') {
    const banner = ensureRemoteBanner();
    if (!banner) return;
    if (!activeRemote) {
      banner.hidden = true;
      banner.innerHTML = '';
      document.body.classList.remove('is-remote-workspace');
      return;
    }
    document.body.classList.add('is-remote-workspace');
    const mode = activeRemote.scope?.sharing_mode || 'view_only';
    const modeLabel = mode === 'view_post'
      ? (activeRemote.scope?.allow_ai ? tr('可发言 · 允许唤起 AI', 'Can post · AI mentions enabled') : tr('可发言（不自动触发 AI）', 'Can post (no auto AI trigger)'))
      : tr('仅查看历史', 'View history only');
    banner.hidden = false;
    banner.innerHTML =
      '<div class="remote-banner-main">'
      + '<strong>' + escHtml(tr('跨设备会话 · ', 'Remote Session · ') + activeRemote.hostLabel) + '</strong>'
      + '<span class="remote-scope-pill">' + escHtml(modeLabel) + '</span>'
      + (errorText ? '<span class="remote-banner-err">' + escHtml(errorText) + '</span>' : '')
      + '</div>'
      + '<div class="remote-banner-actions">'
      + (activeRemote.hasMore ? '<button type="button" id="remoteLoadMoreBtn">' + escHtml(tr('加载更早消息', 'Load Earlier Messages')) + '</button>' : '')
      + '<button type="button" id="remoteBackLocalBtn">' + escHtml(tr('返回本机', 'Back to Local')) + '</button>'
      + '</div>';
    const backBtn = document.getElementById('remoteBackLocalBtn');
    if (backBtn) backBtn.onclick = () => closeRemoteRoom();
    const moreBtn = document.getElementById('remoteLoadMoreBtn');
    if (moreBtn) moreBtn.onclick = () => loadOlderRemoteMessages();
  }

  function openTrustModal(host) {
    if (typeof window.showModal !== 'function') return;
    window.showModal(
      '<h3>' + escHtml(tr('验证设备信任 · ', 'Verify Device Trust · ') + (host.label || host.host_id)) + '</h3>'
      + '<p class="hint">' + escHtml(tr('首次跨设备访问这台同账号主机的会话前，需要通过账号邮箱验证码建立设备信任（与下线设备的 10 分钟校验独立）。', 'Before accessing sessions on this host across devices for the first time, verify device trust with an email verification code (separate from the 10-minute device revocation check).')) + '</p>'
      + '<div class="field-row"><label for="wsTrustCode">' + escHtml(tr('邮箱验证码', 'Email Verification Code')) + '</label><input id="wsTrustCode" inputmode="numeric" autocomplete="one-time-code" placeholder="' + escHtml(tr('点击发送后输入验证码', 'Click Send, then enter the code')) + '"></div>'
      + '<p id="wsTrustStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="wsTrustCancel">' + escHtml(tr('取消', 'Cancel')) + '</button>'
      + '<button type="button" id="wsTrustSend">' + escHtml(tr('发送验证码', 'Send Code')) + '</button>'
      + '<button type="button" class="pri" id="wsTrustVerify">' + escHtml(tr('验证并查看会话', 'Verify & View Sessions')) + '</button>'
      + '</div>'
    );
    const st = document.getElementById('wsTrustStatus');
    const codeInput = document.getElementById('wsTrustCode');
    const sendBtn = document.getElementById('wsTrustSend');
    const verifyBtn = document.getElementById('wsTrustVerify');
    document.getElementById('wsTrustCancel').onclick = () => window.hideModal?.();
    sendBtn.onclick = async () => {
      sendBtn.disabled = true;
      st.textContent = tr('正在发送验证邮件…', 'Sending verification email…');
      try {
        const [ok, res] = await window.post('/api/workspace/trust/send', { host_id: host.host_id });
        if (ok && res?.trusted) {
          window.hideModal?.();
          await fetchDirectory(true);
          return;
        }
        st.textContent = ok ? tr('验证码已发送，请查收账号邮箱。', 'Code sent. Check your account email.') : (res?.error || tr('发送失败，请稍后重试。', 'Failed to send. Please try again.'));
        if (ok) codeInput?.focus();
      } finally {
        sendBtn.disabled = false;
      }
    };
    verifyBtn.onclick = async () => {
      const code = (codeInput?.value || '').trim();
      if (!code) { st.textContent = tr('请输入验证码。', 'Enter the verification code.'); return; }
      verifyBtn.disabled = true;
      st.textContent = tr('正在验证…', 'Verifying…');
      try {
        const [ok, res] = await window.post('/api/workspace/trust/verify', { host_id: host.host_id, code });
        if (!ok) {
          st.textContent = res?.error || tr('验证失败，请核对验证码。', 'Verification failed. Check the code and try again.');
          return;
        }
        window.hideModal?.();
        await fetchDirectory(true);
      } finally {
        verifyBtn.disabled = false;
      }
    };
  }

  function renderDirectory() {
    const section = ensureSidebarSection();
    if (!section) return;
    const remoteHosts = (directoryData?.hosts || []).filter(h => h && !h.is_local);
    const signedIn = Boolean(directoryData?.signed_in);
    const cloudError = String(directoryData?.cloud_error || '').trim();
    if (!remoteHosts.length && !signedIn && !cloudError) {
      section.hidden = true;
      return;
    }
    section.hidden = false;
    const filterEl = document.getElementById('remoteHostFilter');
    const listEl = document.getElementById('remoteRoomList');
    const hintEl = document.getElementById('remoteSearchHint');
    const searchVal = (document.getElementById('navSearch')?.value || '').trim().toLowerCase();
    if (!remoteHosts.length) {
      if (filterEl) filterEl.hidden = true;
      if (hintEl) hintEl.hidden = true;
      if (listEl) {
        listEl.innerHTML = '<li class="remote-host-empty hint">'
          + escHtml(cloudError || tr('暂无其他同账号在线设备，点右上角「刷新」重新检查。', 'No other online devices on this account. Click "Refresh" to check again.'))
          + '</li>';
      }
      return;
    }

    if (filterEl) {
      if (remoteHosts.length > 1) {
        filterEl.hidden = false;
        const buttons = [['all', tr('全部设备', 'All Devices')], ...remoteHosts.map(h => [h.host_id, h.label || h.host_id])];
        filterEl.innerHTML = buttons.map(([id, label]) =>
          '<button type="button" data-remote-filter="' + escHtml(id) + '" aria-pressed="' + String(activeFilterHost === id) + '">' + escHtml(label) + '</button>'
        ).join('');
        filterEl.querySelectorAll('button[data-remote-filter]').forEach(btn => {
          btn.onclick = () => { activeFilterHost = btn.dataset.remoteFilter; renderDirectory(); };
        });
      } else {
        filterEl.hidden = true;
        activeFilterHost = 'all';
      }
    }

    const visibleHosts = activeFilterHost === 'all' ? remoteHosts : remoteHosts.filter(h => h.host_id === activeFilterHost);
    const hasOffline = visibleHosts.some(h => h.status !== 'online');
    if (hintEl) {
      hintEl.hidden = !(searchVal && hasOffline);
      if (searchVal && hasOffline) {
        hintEl.textContent = tr('部分主机当前离线、未验证或未开启共享，搜索结果不含其会话。', 'Some hosts are offline, unverified, or not sharing, so their sessions are excluded from search results.');
      }
    }

    if (!listEl) return;
    const statusMap = {
      online: tr('在线', 'Online'),
      offline: tr('离线', 'Offline'),
      trust_required: tr('需信任验证', 'Trust required'),
      sharing_disabled: tr('未开启共享', 'Sharing off'),
      client_too_old: tr('电脑端需更新', 'Update required'),
      frozen: tr('访问已冻结', 'Access frozen'),
      revoked: tr('访问已撤销', 'Access revoked'),
      unreachable: tr('暂不可达', 'Unreachable'),
    };

    const chunks = [];
    for (const host of visibleHosts) {
      const badge = statusMap[host.status] || host.status;
      const scopeTag = host.status === 'online'
        ? (host.sharing_mode === 'view_only' ? tr(' · 只读', ' · Read-only') : tr(' · 可发言', ' · Can post'))
        : '';
      chunks.push(
        '<li class="remote-host-group">'
        + '<div class="remote-host-head"><strong>' + escHtml(host.label || host.host_id) + '</strong>'
        + '<span class="remote-host-badge is-' + escHtml(host.status) + '">' + escHtml(badge + scopeTag) + '</span></div>'
      );
      if (host.status === 'trust_required') {
        chunks.push(
          '<div class="remote-host-note"><p class="hint">' + escHtml(tr('首次跨设备访问需要验证这台设备。', 'Verify this device before accessing its sessions remotely.')) + '</p>'
          + '<button type="button" class="pri remote-trust-btn" data-trust-host="' + escHtml(host.host_id) + '">' + escHtml(tr('验证信任', 'Verify Trust')) + '</button></div>'
        );
      } else if (host.status !== 'online') {
        chunks.push('<p class="hint remote-host-note">' + escHtml(host.error || tr('暂不可查看会话', 'Sessions unavailable')) + '</p>');
      } else {
        const projMap = new Map((host.projects || []).map(p => [p.id, p.name || p.id]));
        const rooms = (host.rooms || []).filter(r => {
          if (r.archived) return false;
          if (!searchVal) return true;
          const hay = (String(r.title || '') + ' ' + String(projMap.get(r.project) || '') + ' ' + String(host.label || '')).toLowerCase();
          return hay.includes(searchVal);
        });
        if (!rooms.length) {
          chunks.push('<p class="hint remote-host-note">' + escHtml(searchVal ? tr('无匹配会话', 'No matching sessions') : tr('暂无可见会话', 'No visible sessions')) + '</p>');
        } else {
          const grouped = new Map();
          for (const r of rooms) {
            const pName = projMap.get(r.project) || tr('独立会话', 'Standalone Sessions');
            if (!grouped.has(pName)) grouped.set(pName, []);
            grouped.get(pName).push(r);
          }
          for (const [pName, rows] of grouped.entries()) {
            chunks.push('<div class="remote-proj-label">' + escHtml(pName) + '</div>');
            for (const r of rows) {
              const isCur = activeRemote && activeRemote.hostId === host.host_id && activeRemote.roomId === r.id;
              chunks.push(
                '<a href="#remote/' + escHtml(encodeURIComponent(host.host_id)) + '/' + escHtml(encodeURIComponent(r.id))
                + '" class="remote-room-link' + (isCur ? ' active' : '') + '" data-remote-host="' + escHtml(host.host_id)
                + '" data-remote-room="' + escHtml(r.id) + '">'
                + '<span class="remote-room-title">' + escHtml(r.title || r.id) + '</span>'
                + '</a>'
              );
            }
          }
        }
      }
      chunks.push('</li>');
    }
    listEl.innerHTML = chunks.join('');
    listEl.querySelectorAll('button[data-trust-host]').forEach(btn => {
      const host = visibleHosts.find(h => h.host_id === btn.dataset.trustHost);
      if (host) btn.onclick = () => openTrustModal(host);
    });
    listEl.querySelectorAll('a[data-remote-host]').forEach(a => {
      a.onclick = event => {
        event.preventDefault();
        openRemoteRoom(a.dataset.remoteHost, a.dataset.remoteRoom);
      };
    });
  }

  async function fetchDirectory(force = false) {
    if (loadingDir) return directoryData;
    loadingDir = true;
    const refreshBtn = document.getElementById('remoteDirRefresh');
    if (force && refreshBtn) {
      refreshBtn.disabled = true;
      refreshBtn.textContent = tr('刷新中…', 'Refreshing…');
    }
    try {
      const resp = await fetch('/api/workspace/directory' + (force ? '?refresh=1' : ''), { cache: 'no-store' });
      if (!resp.ok) return directoryData;
      const data = await resp.json();
      const prevScope = directoryData?.account_scope;
      directoryData = data;
      if (prevScope && prevScope !== data.account_scope && activeRemote) {
        closeRemoteRoom();
      }
      renderDirectory();
      return data;
    } catch (_) {
      return directoryData;
    } finally {
      loadingDir = false;
      if (refreshBtn) {
        refreshBtn.disabled = false;
        refreshBtn.textContent = tr('刷新', 'Refresh');
      }
    }
  }

  function renderRemoteMessageList(messages, { prepend = false } = {}) {
    const feedEl = document.getElementById('feed');
    if (!feedEl) return;
    if (!prepend && activeRemote && activeRemote.cursor === 0) {
      feedEl.innerHTML = '';
    }
    const buildNode = m => {
      const div = document.createElement('div');
      const cls = m.speaker === '你' ? 'me' : m.speaker === '系统' ? 'sys' : 'ai';
      div.className = 'msg ' + cls;
      div.dataset.id = String(m.id ?? '');
      const src = m.source_device && m.source_device.label
        ? '<span class="speaker-kind">' + escHtml(tr('来自 ', 'From ') + m.source_device.label) + '</span>'
        : '';
      const who = cls === 'sys' ? '' : '<div class="who"><span class="nm">' + escHtml(m.speaker || '') + '</span>' + src + '<span class="tm">' + escHtml(m.time || '') + '</span></div>';
      const body = typeof window.render === 'function' ? window.render(m.text || '', cls !== 'sys') : escHtml(m.text || '');
      div.innerHTML = who + '<div class="body' + (cls !== 'sys' ? ' md' : '') + '">' + body + '</div>';
      return div;
    };
    if (prepend) {
      const frag = document.createDocumentFragment();
      for (const m of messages) {
        if (!feedEl.querySelector('.msg[data-id="' + m.id + '"]')) frag.appendChild(buildNode(m));
      }
      feedEl.prepend(frag);
    } else {
      const atBottom = feedEl.scrollHeight - feedEl.scrollTop - feedEl.clientHeight < 80;
      for (const m of messages) {
        if (!feedEl.querySelector('.msg[data-id="' + m.id + '"]')) feedEl.appendChild(buildNode(m));
      }
      if (atBottom) feedEl.scrollTop = feedEl.scrollHeight;
    }
  }

  async function pollRemoteRoom() {
    const state = activeRemote;
    if (!state) return;
    const gen = state.gen;
    const url = '/api/workspace/remote/' + encodeURIComponent(state.hostId)
      + '/rooms/' + encodeURIComponent(state.roomId)
      + '/messages?' + (state.cursor > 0 ? 'since=' + state.cursor + '&limit=50' : 'limit=50');
    try {
      const resp = await fetch(url, { cache: 'no-store' });
      const data = await resp.json().catch(() => ({}));
      if (!activeRemote || activeRemote.gen !== gen) return;
      if (!resp.ok) {
        renderRemoteBanner(data.error || tr('远程主机不可用（HTTP ' + resp.status + '）', 'Remote host unavailable (HTTP ' + resp.status + ')'));
        return;
      }
      if (data.scope) state.scope = data.scope;
      if (data.room?.title) {
        state.roomTitle = data.room.title;
        const titleEl = document.getElementById('title');
        if (titleEl) titleEl.textContent = state.roomTitle;
      }
      const msgs = Array.isArray(data.messages) ? data.messages : [];
      if (state.earliest === null && msgs.length) {
        state.earliest = Number(msgs[0].id || 0);
        state.hasMore = Boolean(data.has_more);
      }
      renderRemoteMessageList(msgs, { prepend: false });
      if (typeof data.next === 'number' && data.next > state.cursor) state.cursor = data.next;
      syncRemoteComposerState();
      renderRemoteBanner('');
    } catch (_) {
      if (activeRemote && activeRemote.gen === gen) {
        renderRemoteBanner(tr('远程主机连接中断，本机服务仍正常运行。', 'Connection to remote host interrupted. Local service is still running.'));
      }
    }
  }

  async function loadOlderRemoteMessages() {
    const state = activeRemote;
    if (!state || !state.hasMore || state.earliest === null) return;
    const gen = state.gen;
    const url = '/api/workspace/remote/' + encodeURIComponent(state.hostId)
      + '/rooms/' + encodeURIComponent(state.roomId)
      + '/messages?before=' + state.earliest + '&limit=50';
    try {
      const resp = await fetch(url, { cache: 'no-store' });
      const data = await resp.json().catch(() => ({}));
      if (!activeRemote || activeRemote.gen !== gen || !resp.ok) return;
      const msgs = Array.isArray(data.messages) ? data.messages : [];
      if (msgs.length) {
        state.earliest = Number(msgs[0].id || state.earliest);
        renderRemoteMessageList(msgs, { prepend: true });
      }
      state.hasMore = Boolean(data.has_more);
      renderRemoteBanner('');
    } catch (_) {}
  }

  const REMOTE_HIDDEN_IDS = [
    'headerRosterPills', 'quick', 'replyTargets', 'modeTag',
    'sideToggleBtn', 'status', 'composerTargetHint',
    'clip', 'composerModeBtn', 'composerExtBtn', 'debateBtn', 'composerModelBtn',
  ];

  function syncRemoteChrome(active) {
    if (typeof document === 'undefined') return;
    document.body?.classList?.toggle('is-remote-workspace', active);
    for (const id of REMOTE_HIDDEN_IDS) {
      const el = document.getElementById(id);
      if (!el) continue;
      if (active) {
        if (el.dataset.remotePrevHidden === undefined) {
          el.dataset.remotePrevHidden = el.hidden ? '1' : '0';
        }
        el.hidden = true;
      } else if (el.dataset.remotePrevHidden !== undefined) {
        el.hidden = el.dataset.remotePrevHidden === '1';
        delete el.dataset.remotePrevHidden;
      }
    }
    if (active) {
      const pop = document.getElementById('headerRosterPopover');
      if (pop) pop.hidden = true;
      const side = document.getElementById('side');
      if (side && side.classList?.contains('open') && typeof window.setMeetingSide === 'function') {
        window.setMeetingSide(false);
      }
    }
  }

  function syncRemoteComposerState() {
    const taEl = document.getElementById('ta');
    const sendBtn = document.getElementById('send');
    if (!activeRemote || !taEl) return;
    syncRemoteChrome(true);
    const canPost = activeRemote.scope?.sharing_mode === 'view_post';
    taEl.disabled = !canPost;
    taEl.placeholder = canPost
      ? tr('向 ' + activeRemote.hostLabel + ' 的会话发言（默认不自动唤起 AI）…', 'Post to session on ' + activeRemote.hostLabel + ' (AIs are not triggered automatically)…')
      : tr('此远程主机当前设为「仅查看」，无法发言', 'This remote host is set to view-only; posting is disabled');
    if (sendBtn) sendBtn.disabled = !canPost;
  }

  function openRemoteRoom(hostId, roomId) {
    const host = (directoryData?.hosts || []).find(h => h.host_id === hostId);
    const room = (host?.rooms || []).find(r => r.id === roomId);
    if (typeof window.saveDraft === 'function' && !activeRemote) window.saveDraft();
    clearInterval(remotePollTimer);
    activeRemote = {
      hostId,
      hostLabel: host?.label || hostId,
      roomId,
      roomTitle: room?.title || roomId,
      scope: host?.scope || { sharing_mode: host?.sharing_mode || 'view_only', allow_ai: Boolean(host?.allow_ai) },
      accountScope: directoryData?.account_scope || 'local',
      cursor: 0,
      earliest: null,
      hasMore: false,
      gen: ++remoteGen,
      pendingRequestId: '',
      pendingText: '',
    };
    const titleEl = document.getElementById('title');
    if (titleEl) titleEl.textContent = activeRemote.roomTitle;
    const ctxEl = document.getElementById('roomContext');
    if (ctxEl) { ctxEl.hidden = false; ctxEl.textContent = activeRemote.hostLabel + tr(' · 跨设备会话', ' · Remote Session'); }
    const taEl = document.getElementById('ta');
    if (taEl) taEl.value = loadRemoteDraft(activeRemote);
    syncRemoteComposerState();
    renderRemoteBanner('');
    renderDirectory();
    void pollRemoteRoom();
    remotePollTimer = setInterval(() => {
      if (!document.hidden && activeRemote) void pollRemoteRoom();
    }, 2200);
  }

  function closeRemoteRoom() {
    if (!activeRemote) return;
    const taEl = document.getElementById('ta');
    if (taEl) saveRemoteDraft(activeRemote, taEl.value);
    clearInterval(remotePollTimer);
    remotePollTimer = 0;
    activeRemote = null;
    remoteGen++;
    if (taEl) {
      taEl.disabled = false;
      taEl.placeholder = tr('有什么新想法？@ 指定成员，/ 命令与技能…', 'Type a message… @ to mention, / for commands & skills');
    }
    const sendBtn = document.getElementById('send');
    if (sendBtn) sendBtn.disabled = false;
    syncRemoteChrome(false);
    renderRemoteBanner('');
    renderDirectory();
    if (typeof window.switchRoom === 'function' && window.RID) {
      window.switchRoom(window.RID, true);
    } else if (typeof window.restoreDraft === 'function') {
      window.restoreDraft();
    }
  }

  async function sendRemoteMessage() {
    const state = activeRemote;
    const taEl = document.getElementById('ta');
    if (!state || !taEl) return;
    const text = taEl.value.trim();
    if (!text) return;
    if (state.scope?.sharing_mode !== 'view_post') {
      renderRemoteBanner(tr('此远程主机当前为「仅查看」模式，无法发言。', 'This remote host is in view-only mode; posting is disabled.'));
      return;
    }
    const reqId = (state.pendingRequestId && state.pendingText === text)
      ? state.pendingRequestId
      : ('wsmsg_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10));
    state.pendingRequestId = reqId;
    state.pendingText = text;
    const sendBtn = document.getElementById('send');
    if (sendBtn) sendBtn.disabled = true;
    try {
      const [ok, res] = await window.post(
        '/api/workspace/remote/' + encodeURIComponent(state.hostId) + '/rooms/' + encodeURIComponent(state.roomId) + '/send',
        { text, request_id: reqId }
      );
      if (!activeRemote || activeRemote.gen !== state.gen) return;
      if (!ok) {
        renderRemoteBanner(res?.error || tr('发送结果未确认，保留草稿以便安全重试。', 'Delivery unconfirmed; draft kept so you can safely retry.'));
        return;
      }
      state.pendingRequestId = '';
      state.pendingText = '';
      taEl.value = '';
      saveRemoteDraft(state, '');
      if (res?.message) {
        renderRemoteMessageList([res.message], { prepend: false });
        if (typeof res.message.id === 'number') state.cursor = Math.max(state.cursor, res.message.id + 1);
      }
      renderRemoteBanner('');
    } finally {
      if (sendBtn && activeRemote === state) syncRemoteComposerState();
    }
  }

  // Intercept send button & Enter when viewing a remote workspace room (without altering local rooms)
  const sendBtn = document.getElementById('send');
  if (sendBtn) {
    sendBtn.addEventListener('click', event => {
      if (!activeRemote) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      void sendRemoteMessage();
    }, true);
  }
  const taEl = document.getElementById('ta');
  if (taEl) {
    taEl.addEventListener('input', () => {
      if (activeRemote) saveRemoteDraft(activeRemote, taEl.value);
    });
    taEl.addEventListener('keydown', event => {
      if (!activeRemote) return;
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        event.stopImmediatePropagation();
        void sendRemoteMessage();
      }
    }, true);
  }
  const localRoomList = document.getElementById('roomList');
  if (localRoomList) {
    localRoomList.addEventListener('click', event => {
      if (activeRemote && event.target.closest('a[data-id]')) {
        closeRemoteRoom();
      }
    }, true);
  }
  const navSearch = document.getElementById('navSearch');
  if (navSearch) navSearch.addEventListener('input', () => renderDirectory());
  window.addEventListener('any:cloud-account-changed', () => { void fetchDirectory(true); });
  window.addEventListener('any:lang-changed', () => {
    renderDirectory();
    if (activeRemote) {
      const ctxEl = document.getElementById('roomContext');
      if (ctxEl) ctxEl.textContent = activeRemote.hostLabel + tr(' · 跨设备会话', ' · Remote Session');
      renderRemoteBanner('');
      syncRemoteComposerState();
    }
  });

  window.anyWorkspaceDir = {
    refresh: (force = true) => fetchDirectory(force),
    openRemoteRoom,
    closeRemoteRoom,
    isRemoteActive: () => Boolean(activeRemote),
    getDirectory: () => directoryData,
  };

  setTimeout(() => { void fetchDirectory(false); }, 600);
  dirPollTimer = setInterval(() => {
    if (!document.hidden) void fetchDirectory(false);
  }, 15000);
  void dirPollTimer;
})();
