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
  let lastLocalRoom = null;
  let restoreRequest = null;
  let accountRevision = 0;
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
    const mode = activeRemote.scope?.can_post === false ? 'view_only' : activeRemote.scope?.sharing_mode || 'view_only';
    const modeLabel = !activeRemote.view.ready ? (activeRemote.revoked ? tr('需重新验证', 'Verification required') : tr('尚未确认权限', 'Access pending')) : mode === 'view_post'
      ? (activeRemote.scope?.allow_ai ? tr('可发言 · 可唤起 AI', 'Can post · AI enabled') : tr('可发言 · 仅人工', 'Can post · No AI trigger'))
      : tr('仅查看历史', 'View history only');
    banner.hidden = false;
    banner.innerHTML =
      '<div class="remote-banner-main">'
      + '<strong>' + escHtml(tr('跨设备会话 · ', 'Remote Session · ') + activeRemote.hostLabel) + '</strong>'
      + '<span class="remote-scope-pill">' + escHtml(modeLabel) + '</span>'
      + (errorText ? '<span class="remote-banner-err">' + escHtml(errorText) + '</span>' : '')
      + '</div>'
      + '<div class="remote-banner-actions">'
      + (mode === 'view_post' && activeRemote.scope.allow_ai && activeRemote.view.ready
        ? '<label><input type="checkbox" id="remoteAskAI"' + (activeRemote.askAI ? ' checked' : '') + '>' + escHtml(tr('请 AI 回复', 'Ask AI')) + '</label>' : '')
      + (activeRemote.hasMore ? '<button type="button" id="remoteLoadMoreBtn">' + escHtml(tr('加载更早消息', 'Load Earlier Messages')) + '</button>' : '')
      + '<button type="button" id="remoteBackLocalBtn">' + escHtml(tr('返回本机', 'Back to Local')) + '</button>'
      + '</div>';
    const askAI = document.getElementById('remoteAskAI');
    if (askAI) askAI.onchange = () => { activeRemote.askAI = askAI.checked; };
    const backBtn = document.getElementById('remoteBackLocalBtn');
    if (backBtn) backBtn.onclick = () => closeRemoteRoom();
    const moreBtn = document.getElementById('remoteLoadMoreBtn');
    if (moreBtn) moreBtn.onclick = () => loadOlderRemoteMessages();
  }

  function openTrustModal(host) {
    if (typeof window.showModal !== 'function') return;
    window.showModal(
      '<h3>' + escHtml(tr('验证设备信任 · ', 'Verify Device Trust · ') + (host.label || host.host_id)) + '</h3>'
      + '<p class="hint">' + escHtml(tr('首次跨设备访问需通过邮箱验证码确认设备信任。', 'Verify device trust via email code for first-time access.')) + '</p>'
      + '<div class="field-row"><label for="wsTrustCode">' + escHtml(tr('邮箱验证码', 'Email Verification Code')) + '</label><input id="wsTrustCode" inputmode="numeric" autocomplete="one-time-code" placeholder="' + escHtml(tr('输入验证码', 'Verification code')) + '"></div>'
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

  function openRemoteCreate(host) {
    const scope = directoryData.account_scope;
    const key = 'any.pending.remote.' + encodeURIComponent(scope) + '/' + encodeURIComponent(host.host_id);
    const prior = window.pendingCreation(key)?.body;
    const options = (host.projects || []).map(project =>
      '<option value="' + escHtml(project.id) + '"' + (project.id === prior?.project_id ? ' selected' : '') + '>'
      + escHtml(project.name) + '</option>'
    ).join('');
    window.showModal(
      '<h3>' + escHtml(tr('新建会话 · ', 'New session · ') + host.label) + '</h3>'
      + '<p class="hint">' + escHtml(tr('在此主机创建仅讨论会话。成员和执行权限由主机管理。', 'Create a discussion on this host. The host manages members and work permissions.')) + '</p>'
      + '<label>' + escHtml(tr('所属项目', 'Project')) + '<select id="nProject"><option value="">'
      + escHtml(tr('独立会话', 'Standalone')) + '</option>' + options + '</select></label>'
      + '<label>' + escHtml(tr('会话标题', 'Session title')) + '<input id="nTitle" maxlength="60" required></label>'
      + window.creationFooter(tr)
    );
    const project = document.getElementById('nProject'), title = document.getElementById('nTitle');
    title.value = prior?.title || '';
    title.focus();
    window.bindCreationForm({
      remote: true, key, path: '/api/workspace/remote/' + encodeURIComponent(host.host_id) + '/rooms/new',
      body: () => ({title: title.value.trim(), project_id: project.value, account_scope: scope}),
      opened: async id => {
        window.hideModal();
        const previous = window.roomNavigation.current;
        if (loadingDir) await directoryRequest;
        const directory = await fetchDirectory(true);
        if (previous !== window.roomNavigation.current || directory?.account_scope !== scope) return;
        if (!openRemoteRoom(host.host_id, id)) {
          window.uiAlert?.(tr('会话已创建。暂时无法打开，请刷新设备后重试。', 'Session created. Refresh the device to open it.'));
        }
      }
    });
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
          + escHtml(cloudError || tr('暂无其他在线设备', 'No other online devices'))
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
        + '<span class="remote-host-badge is-' + escHtml(host.status) + '">' + escHtml(badge + scopeTag) + '</span>'
        + (host.status === 'online' && (host.scope?.allow_create ?? host.allow_create)
          ? '<button type="button" data-remote-create="' + escHtml(host.host_id) + '" title="' + escHtml(tr('新建会话', 'New session')) + '" aria-label="' + escHtml(tr('新建会话', 'New session')) + '">＋</button>' : '')
        + '</div>'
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
    listEl.querySelectorAll('button[data-remote-create]').forEach(btn => {
      const host = visibleHosts.find(h => h.host_id === btn.dataset.remoteCreate);
      if (host) btn.onclick = () => openRemoteCreate(host);
    });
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

  let directoryRequest;
  function fetchDirectory(force = false) {
    if (loadingDir) return directoryRequest;
    directoryRequest = loadDirectory(force);
    return directoryRequest;
  }

  async function loadDirectory(force) {
    const revision = accountRevision;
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
      if (revision !== accountRevision) return null;
      const prevScope = directoryData?.account_scope;
      directoryData = data;
      if (prevScope && prevScope !== data.account_scope && activeRemote) {
        closeRemoteRoom();
      } else if (activeRemote && data.signed_in && !data.cloud_error) {
        const host = data.hosts?.find(row => row.host_id === activeRemote.hostId);
        if (!host || ['revoked','frozen','sharing_disabled','trust_required'].includes(host.status)) {
          remoteFailure(activeRemote, true);
        }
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
    if (!prepend && activeRemote && !activeRemote.initialized) {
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
      const oldHeight = feedEl.scrollHeight;
      feedEl.prepend(frag);
      feedEl.scrollTop += feedEl.scrollHeight - oldHeight;
    } else {
      const atBottom = feedEl.scrollHeight - feedEl.scrollTop - feedEl.clientHeight < 80;
      for (const m of messages) {
        if (!feedEl.querySelector('.msg[data-id="' + m.id + '"]')) feedEl.appendChild(buildNode(m));
      }
      if (atBottom) feedEl.scrollTop = feedEl.scrollHeight;
    }
  }

  function remoteFailure(state, revoked = false) {
    if (state !== activeRemote) return;
    if (state.view.ready) window.roomNavigation.remember();
    if (revoked) {
      state.revoked = true;
      state.view.controller.abort();
      state.scope = {};
      state.hasMore = false;
      document.getElementById('feed').replaceChildren();
      document.getElementById('ta').value = '';
      clearInterval(remotePollTimer);
    }
    state.askAI = false;
    const reason = revoked
      ? tr('访问权限已变化，请重新验证设备。', 'Access changed. Verify this device again.')
      : tr('暂时无法连接这台设备，可重试或返回本机。', 'Device unavailable. Retry or return to this computer.');
    window.roomNavigation.block(state.view, reason);
    syncRemoteComposerState();
    renderRemoteBanner();
  }

  async function pollRemoteRoom(older = false) {
    const state = activeRemote;
    if (!state || state.reading || state.revoked || (older && (!state.hasMore || state.earliest === null))) return;
    state.reading = true;
    const params = new URLSearchParams({ limit: '50' });
    if (older) params.set('before', state.earliest);
    else if (state.initialized) params.set('since', state.cursor);
    try {
      const resp = await fetch(state.base + '/messages?' + params, {
        cache: 'no-store', signal: window.roomNavigation.signal()
      });
      const data = await resp.json().catch(() => ({}));
      if (activeRemote !== state || state.revoked) return;
      if (!resp.ok) return remoteFailure(state, [401,403,404].includes(resp.status));
      if (data.host_id !== state.hostId || data.account_scope !== state.accountScope ||
          (data.room_id || data.room?.id) !== state.roomId || !Array.isArray(data.messages) ||
          data.capabilities?.read === false) return remoteFailure(state, true);
      state.scope = data.scope || {};
      if (data.capabilities?.post === false || data.archived) state.scope.can_post = false;
      if (!state.scope.allow_ai || data.capabilities?.ai === false || data.mode !== state.mode) state.askAI = false;
      if (data.capabilities?.ai === false) state.scope.allow_ai = false;
      state.mode = data.mode;
      state.previewRev = data.preview_rev;
      state.roomTitle = data.room?.title || data.title || state.roomTitle;
      document.getElementById('title').textContent = state.roomTitle;
      document.title = state.roomTitle + ' · ' + state.hostLabel + ' · AnY';
      const msgs = data.messages.filter(m => Number.isSafeInteger(m.id) && m.id >= 0);
      if (older || state.earliest === null) {
        if (msgs.length) state.earliest = msgs[0].id;
        state.hasMore = Boolean(data.has_more && state.earliest > 0);
      }
      renderRemoteMessageList(msgs, { prepend: older });
      if (!older) {
        // Older hosts return the total count even for a partial page.
        state.cursor = msgs.length ? msgs[msgs.length - 1].id + 1 : Number(data.next ?? state.cursor);
        state.initialized = true;
      }
      for (const id of data.recalled || []) {
        if (Number.isSafeInteger(id)) document.querySelector('#feed .msg[data-id="' + id + '"]')?.remove();
      }
      window.roomNavigation.finish(state.view);
      syncRemoteComposerState();
      renderRemoteBanner();
      if (!older && data.has_more && state.cursor > 0 && params.has('since') && msgs.length) {
        setTimeout(() => { if (state === activeRemote) void pollRemoteRoom(); }, 0);
      }
    } catch (_) {
      if (!state.revoked) remoteFailure(state);
    } finally {
      state.reading = false;
    }
  }

  function loadOlderRemoteMessages() { return pollRemoteRoom(true); }

  const REMOTE_HIDDEN_IDS = [
    'hostSwitcher', 'headerRosterPills', 'quick', 'replyTargets', 'modeTag',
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
    const canPost = activeRemote.view.ready && !activeRemote.revoked && activeRemote.scope?.sharing_mode === 'view_post' && activeRemote.scope?.can_post !== false;
    taEl.disabled = !canPost;
    taEl.placeholder = !activeRemote.view.ready ? tr('连接确认后可继续', 'Waiting for connection') : canPost
      ? tr('向 ' + activeRemote.hostLabel + ' 发言…', 'Post to ' + activeRemote.hostLabel + '…')
      : tr('当前仅查看，无法发言', 'View-only mode');
    if (sendBtn) sendBtn.disabled = !canPost || activeRemote.sending;
  }

  function openRemoteRoom(hostId, roomId, replace = false) {
    restoreRequest = null;
    const host = directoryData?.hosts?.find(h => h.host_id === hostId && !h.is_local);
    const room = host?.rooms?.find(r => r.id === roomId);
    if (!directoryData?.signed_in || !host || !room || room.archived) return false;
    if (!activeRemote) lastLocalRoom = window.RID || lastLocalRoom;
    leaveRemoteRoom();
    const state = activeRemote = {
      hostId, hostLabel: host.label || tr('其他设备', 'Other device'),
      roomId, roomTitle: room.title || tr('会话', 'Session'), scope: {},
      accountScope: directoryData.account_scope, cursor: 0, earliest: null,
      hasMore: false, sending: false, askAI: false,
      base: '/api/workspace/remote/' + encodeURIComponent(hostId) + '/rooms/' + encodeURIComponent(roomId),
    };
    state.view = window.roomNavigation.start(roomId, {
      host: hostId, scope: state.accountScope, title: state.roomTitle,
      retry: () => openRemoteRoom(hostId, roomId, true)
    });
    const params = new URLSearchParams(location.search);
    params.delete('r');
    history[replace ? 'replaceState' : 'pushState']({
      remote: { hostId, roomId, accountScope: state.accountScope, lastLocalRoom }
    }, '', location.pathname + (params.size ? '?' + params : ''));
    const ctxEl = document.getElementById('roomContext');
    ctxEl.hidden = false;
    ctxEl.textContent = state.hostLabel + tr(' · 跨设备会话', ' · Remote Session');
    document.getElementById('ta').value = loadRemoteDraft(state);
    window.resizeComposer?.();
    syncRemoteComposerState();
    renderRemoteBanner();
    renderDirectory();
    void pollRemoteRoom();
    remotePollTimer = setInterval(() => {
      if (!document.hidden && activeRemote === state) void pollRemoteRoom();
    }, 2200);
    return true;
  }

  async function restoreRemoteRoom(target) {
    if (!target) return;
    const request = restoreRequest = {};
    const directory = await fetchDirectory();
    if (restoreRequest !== request) return;
    restoreRequest = null;
    lastLocalRoom = target.lastLocalRoom;
    if (!directory || target.accountScope !== directory.account_scope || !openRemoteRoom(target.hostId, target.roomId, true)) {
      closeRemoteRoom();
    }
  }

  function leaveRemoteRoom() {
    restoreRequest = null;
    if (!activeRemote) return;
    clearInterval(remotePollTimer);
    activeRemote = null;
    const taEl = document.getElementById('ta');
    taEl.placeholder = tr('输入消息…（@ 成员，/ 命令）', 'Message… (@ mention, / commands)');
    syncRemoteChrome(false);
    renderRemoteBanner();
    renderDirectory();
  }

  function closeRemoteRoom() {
    leaveRemoteRoom();
    if (lastLocalRoom) return window.switchRoom(lastLocalRoom, true);
    window.roomNavigation.clear();
    history.replaceState({}, '', location.pathname + location.search);
    window.resetRoomView();
    window.drawState();
    return window.pickRoom();
  }

  async function sendRemoteMessage() {
    const state = activeRemote;
    const taEl = document.getElementById('ta');
    if (!state || state.revoked || !state.view.ready || state.sending || taEl.disabled || state.scope.can_post === false ||
        state.scope.sharing_mode !== 'view_post') return;
    const original = taEl.value;
    const text = original.trim();
    if (!text) return;
    const payload = { text, trigger_ai: Boolean(state.askAI && state.scope.allow_ai),
      account_scope: state.accountScope, expected_mode: state.mode, preview_rev: state.previewRev };
    const key = draftStorageKey(state.accountScope, state.hostId, state.roomId) + '.attempt';
    let attempt = state.attempt;
    try { attempt ||= JSON.parse(sessionStorage.getItem(key)); } catch {}
    if (attempt?.payload !== JSON.stringify(payload)) {
      attempt = { payload: JSON.stringify(payload), id: 'wsmsg_' + (crypto.randomUUID?.() || crypto.getRandomValues(new Uint32Array(4)).join('-')) };
    }
    state.attempt = attempt;
    try { sessionStorage.setItem(key, JSON.stringify(attempt)); } catch {}
    state.sending = true;
    syncRemoteComposerState();
    try {
      const [ok, res] = await window.post(state.base + '/send', { ...payload, request_id: attempt.id });
      if (state !== activeRemote || state.revoked) return;
      if (!ok || res?.host_id !== state.hostId || res?.room_id !== state.roomId || res?.request_id !== attempt.id) {
        if (['ACCOUNT_SIGNED_OUT','ROOM_FORBIDDEN','ACCESS_REVOKED','SHARING_DISABLED'].includes(res?.error_code)) return remoteFailure(state, true);
        if (res?.error_code === 'ROOM_CHANGED') {
          state.attempt = null;
          try { sessionStorage.removeItem(key); } catch {}
          await pollRemoteRoom();
          if (activeRemote === state) renderRemoteBanner(tr('会话模式或成员已变化，请确认后再发。', 'Mode or members changed. Confirm before sending.'));
          return;
        }
        renderRemoteBanner(tr('发送结果未确认，草稿已保留，请核对记录后再试。', 'Delivery unconfirmed. Check the history before retrying.'));
        return;
      }
      state.attempt = null;
      try { sessionStorage.removeItem(key); } catch {}
      if (taEl.value === original) {
        taEl.value = '';
        saveRemoteDraft(state, '');
        window.resizeComposer?.();
      }
      // Catch up from the previous cursor, including other replies that raced our send.
      await pollRemoteRoom();
    } finally {
      state.sending = false;
      if (activeRemote === state) syncRemoteComposerState();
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
  const navSearch = document.getElementById('navSearch');
  if (navSearch) navSearch.addEventListener('input', () => renderDirectory());
  let signedIn = null;
  window.addEventListener('any:cloud-account-changed', event => {
    const next = Boolean(event.detail?.signed_in);
    if (next === signedIn) return;
    signedIn = next;
    accountRevision++;
    if (!next && directoryData?.signed_in) {
      directoryData = null;
      if (activeRemote) closeRemoteRoom();
      renderDirectory();
    }
    if (loadingDir) directoryRequest.finally(() => fetchDirectory(true));
    else void fetchDirectory(true);
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && activeRemote) void pollRemoteRoom(); });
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
    retryRemote: () => pollRemoteRoom(),
    openRemoteRoom,
    closeRemoteRoom, leaveRemoteRoom, restoreRemoteRoom,
    isRemoteActive: () => Boolean(activeRemote),
    getDirectory: () => directoryData,
  };

  setTimeout(() => { void fetchDirectory(false); }, 600);
  dirPollTimer = setInterval(() => {
    if (!document.hidden) void fetchDirectory(false);
  }, 15000);
  void dirPollTimer;
})();
