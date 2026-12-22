// Unified cross-host workspace directory and remote room viewer for Desktop & Portable Web.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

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

  function ensureSidebarSection() {
    let section = document.getElementById('remoteHostsSection');
    if (section) return section;
    const navSessions = document.getElementById('navSessions');
    if (!navSessions) return null;
    section = document.createElement('section');
    section.id = 'remoteHostsSection';
    section.className = 'projects-section remote-hosts-section';
    section.hidden = true;
    section.innerHTML =
      '<div class="rh"><span>其他设备上的会话</span>'
      + '<span class="project-actions"><button type="button" id="remoteDirRefresh" title="刷新同账号主机">刷新</button></span></div>'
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
      ? (activeRemote.scope?.allow_ai ? '可发言 · 允许唤起 AI' : '可发言（不自动触发 AI）')
      : '仅查看历史';
    banner.hidden = false;
    banner.innerHTML =
      '<div class="remote-banner-main">'
      + '<strong>跨设备会话 · ' + escHtml(activeRemote.hostLabel) + '</strong>'
      + '<span class="remote-scope-pill">' + escHtml(modeLabel) + '</span>'
      + (errorText ? '<span class="remote-banner-err">' + escHtml(errorText) + '</span>' : '')
      + '</div>'
      + '<div class="remote-banner-actions">'
      + (activeRemote.hasMore ? '<button type="button" id="remoteLoadMoreBtn">加载更早消息</button>' : '')
      + '<button type="button" id="remoteBackLocalBtn">返回本机</button>'
      + '</div>';
    const backBtn = document.getElementById('remoteBackLocalBtn');
    if (backBtn) backBtn.onclick = () => closeRemoteRoom();
    const moreBtn = document.getElementById('remoteLoadMoreBtn');
    if (moreBtn) moreBtn.onclick = () => loadOlderRemoteMessages();
  }

  function openTrustModal(host) {
    if (typeof window.showModal !== 'function') return;
    window.showModal(
      '<h3>验证设备信任 · ' + escHtml(host.label || host.host_id) + '</h3>'
      + '<p class="hint">首次跨设备访问这台同账号主机的会话前，需要通过账号邮箱验证码建立设备信任（与下线设备的 10 分钟校验独立）。</p>'
      + '<div class="field-row"><label for="wsTrustCode">邮箱验证码</label><input id="wsTrustCode" inputmode="numeric" autocomplete="one-time-code" placeholder="点击发送后输入验证码"></div>'
      + '<p id="wsTrustStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="wsTrustCancel">取消</button>'
      + '<button type="button" id="wsTrustSend">发送验证码</button>'
      + '<button type="button" class="pri" id="wsTrustVerify">验证并查看会话</button>'
      + '</div>'
    );
    const st = document.getElementById('wsTrustStatus');
    const codeInput = document.getElementById('wsTrustCode');
    const sendBtn = document.getElementById('wsTrustSend');
    const verifyBtn = document.getElementById('wsTrustVerify');
    document.getElementById('wsTrustCancel').onclick = () => window.hideModal?.();
    sendBtn.onclick = async () => {
      sendBtn.disabled = true;
      st.textContent = '正在发送验证邮件…';
      try {
        const [ok, res] = await window.post('/api/workspace/trust/send', { host_id: host.host_id });
        if (ok && res?.trusted) {
          window.hideModal?.();
          await fetchDirectory(true);
          return;
        }
        st.textContent = ok ? '验证码已发送，请查收账号邮箱。' : (res?.error || '发送失败，请稍后重试。');
        if (ok) codeInput?.focus();
      } finally {
        sendBtn.disabled = false;
      }
    };
    verifyBtn.onclick = async () => {
      const code = (codeInput?.value || '').trim();
      if (!code) { st.textContent = '请输入验证码。'; return; }
      verifyBtn.disabled = true;
      st.textContent = '正在验证…';
      try {
        const [ok, res] = await window.post('/api/workspace/trust/verify', { host_id: host.host_id, code });
        if (!ok) {
          st.textContent = res?.error || '验证失败，请核对验证码。';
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
          + escHtml(cloudError || '暂无其他同账号在线设备，点右上角「刷新」重新检查。')
          + '</li>';
      }
      return;
    }

    if (filterEl) {
      if (remoteHosts.length > 1) {
        filterEl.hidden = false;
        const buttons = [['all', '全部设备'], ...remoteHosts.map(h => [h.host_id, h.label || h.host_id])];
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
        hintEl.textContent = '部分主机当前离线、未验证或未开启共享，搜索结果不含其会话。';
      }
    }

    if (!listEl) return;
    const statusMap = {
      online: '在线',
      offline: '离线',
      trust_required: '需信任验证',
      sharing_disabled: '未开启共享',
      client_too_old: '电脑端需更新',
      frozen: '访问已冻结',
      revoked: '访问已撤销',
      unreachable: '暂不可达',
    };

    const chunks = [];
    for (const host of visibleHosts) {
      const badge = statusMap[host.status] || host.status;
      const scopeTag = host.status === 'online' ? (host.sharing_mode === 'view_only' ? ' · 只读' : ' · 可发言') : '';
      chunks.push(
        '<li class="remote-host-group">'
        + '<div class="remote-host-head"><strong>' + escHtml(host.label || host.host_id) + '</strong>'
        + '<span class="remote-host-badge is-' + escHtml(host.status) + '">' + escHtml(badge + scopeTag) + '</span></div>'
      );
      if (host.status === 'trust_required') {
        chunks.push(
          '<div class="remote-host-note"><p class="hint">首次跨设备访问需要验证这台设备。</p>'
          + '<button type="button" class="pri remote-trust-btn" data-trust-host="' + escHtml(host.host_id) + '">验证信任</button></div>'
        );
      } else if (host.status !== 'online') {
        chunks.push('<p class="hint remote-host-note">' + escHtml(host.error || '暂不可查看会话') + '</p>');
      } else {
        const projMap = new Map((host.projects || []).map(p => [p.id, p.name || p.id]));
        const rooms = (host.rooms || []).filter(r => {
          if (r.archived) return false;
          if (!searchVal) return true;
          const hay = (String(r.title || '') + ' ' + String(projMap.get(r.project) || '') + ' ' + String(host.label || '')).toLowerCase();
          return hay.includes(searchVal);
        });
        if (!rooms.length) {
          chunks.push('<p class="hint remote-host-note">' + (searchVal ? '无匹配会话' : '暂无可见会话') + '</p>');
        } else {
          const grouped = new Map();
          for (const r of rooms) {
            const pName = projMap.get(r.project) || '独立会话';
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
      refreshBtn.textContent = '刷新中…';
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
        refreshBtn.textContent = '刷新';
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
        ? '<span class="speaker-kind">来自 ' + escHtml(m.source_device.label) + '</span>'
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
        renderRemoteBanner(data.error || ('远程主机不可用（HTTP ' + resp.status + '）'));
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
        renderRemoteBanner('远程主机连接中断，本机服务仍正常运行。');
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

  function syncRemoteComposerState() {
    const taEl = document.getElementById('ta');
    const sendBtn = document.getElementById('send');
    if (!activeRemote || !taEl) return;
    const canPost = activeRemote.scope?.sharing_mode === 'view_post';
    taEl.disabled = !canPost;
    taEl.placeholder = canPost
      ? ('向 ' + activeRemote.hostLabel + ' 的会话发言（默认不自动唤起 AI）…')
      : '此远程主机当前设为「仅查看」，无法发言';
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
    if (ctxEl) { ctxEl.hidden = false; ctxEl.textContent = activeRemote.hostLabel + ' · 跨设备会话'; }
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
      taEl.placeholder = '有什么新想法？@ 指定成员，/ 命令与技能…';
    }
    const sendBtn = document.getElementById('send');
    if (sendBtn) sendBtn.disabled = false;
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
      renderRemoteBanner('此远程主机当前为「仅查看」模式，无法发言。');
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
        renderRemoteBanner(res?.error || '发送结果未确认，保留草稿以便安全重试。');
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
