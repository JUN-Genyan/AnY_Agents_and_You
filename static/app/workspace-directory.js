// Unified cross-host workspace directory and remote room viewer for Desktop & Portable Web.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const escHtml = value => (typeof window.esc === 'function'
    ? window.esc(value)
    : String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])));

  const EXPANDED_HOSTS_KEY = 'any.ws.expanded_hosts.v1';
  const HOST_ALIASES_KEY = 'any.ws.host_aliases.v1';
  const loadJsonSet = key => {
    try {
      const arr = JSON.parse(localStorage.getItem(key) || '[]');
      return new Set(Array.isArray(arr) ? arr.filter(x => typeof x === 'string') : []);
    } catch (_) { return new Set(); }
  };
  const saveJsonSet = (key, set) => {
    try { localStorage.setItem(key, JSON.stringify([...set])); } catch (_) {}
  };
  const loadHostAliases = () => {
    try {
      const obj = JSON.parse(localStorage.getItem(HOST_ALIASES_KEY) || '{}');
      return obj && typeof obj === 'object' ? obj : {};
    } catch (_) { return {}; }
  };
  const saveHostAliases = map => {
    try { localStorage.setItem(HOST_ALIASES_KEY, JSON.stringify(map)); } catch (_) {}
  };

  let directoryData = null;
  let activeRemote = null; // { hostId, hostLabel, roomId, roomTitle, scope, accountScope, cursor, earliest, hasMore, loading, revoked, running, queued, gen, pendingRequestId, pendingText }
  let remoteGen = 0;
  let remotePollTimer = 0;
  let dirPollTimer = 0;
  let loadingDir = false;
  let restoredHashOnce = false;
  const expandedHosts = loadJsonSet(EXPANDED_HOSTS_KEY);
  const hostAliases = loadHostAliases();
  const hostCatalogLoading = new Set();
  const hostCatalogErrors = new Map();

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

  function displayHostName(host) {
    if (!host) return '';
    const custom = hostAliases[host.host_id];
    if (custom && String(custom).trim()) return String(custom).trim();
    return host.label || host.host_id;
  }

  function formatRelativeTime(ts) {
    const n = Number(ts || 0);
    if (!n) return '';
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - n));
    if (diff < 60) return tr('刚刚活跃', 'Active just now');
    if (diff < 3600) return tr(Math.floor(diff / 60) + ' 分钟前', Math.floor(diff / 60) + 'm ago');
    if (diff < 86400) return tr(Math.floor(diff / 3600) + ' 小时前', Math.floor(diff / 3600) + 'h ago');
    return tr(Math.floor(diff / 86400) + ' 天前', Math.floor(diff / 86400) + 'd ago');
  }

  function syncSidebarHeaderLabels(section) {
    if (!section) return;
    const titleSpan = section.querySelector('.rh > span:first-child');
    if (titleSpan) titleSpan.textContent = tr('其他设备', 'Other Devices');
    const refreshBtn = section.querySelector('#remoteDirRefresh');
    if (refreshBtn) {
      refreshBtn.title = tr('刷新同账号设备列表', 'Refresh devices on this account');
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
      '<div class="rh"><span>' + escHtml(tr('其他设备', 'Other Devices')) + '</span>'
      + '<span class="project-actions"><button type="button" id="remoteDirRefresh" title="' + escHtml(tr('刷新同账号设备列表', 'Refresh devices on this account')) + '">' + escHtml(tr('刷新', 'Refresh')) + '</button></span></div>'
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
    const modeLabel = activeRemote.revoked
      ? tr('访问已撤销', 'Access revoked')
      : mode === 'view_post'
        ? (activeRemote.scope?.allow_ai ? tr('实时远程 · 可发言与唤起 AI', 'Live remote · Post & AI') : tr('实时远程 · 仅人类发言', 'Live remote · Human posts'))
        : tr('实时远程 · 仅查看', 'Live remote · View only');
    banner.hidden = false;
    banner.innerHTML =
      '<div class="remote-banner-main">'
      + '<strong>' + escHtml(activeRemote.hostLabel) + '</strong>'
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
      '<h3>' + escHtml(tr('验证设备信任 · ', 'Verify Device Trust · ') + displayHostName(host)) + '</h3>'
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
        expandedHosts.add(host.host_id);
        saveJsonSet(EXPANDED_HOSTS_KEY, expandedHosts);
        await fetchDirectory(true);
      } finally {
        verifyBtn.disabled = false;
      }
    };
  }

  async function loadHostCatalog(hostId, force = false) {
    const host = (directoryData?.hosts || []).find(h => h.host_id === hostId);
    if (!host) return;
    if (hostCatalogLoading.has(hostId)) return;
    if (!force && host.catalog_loaded && Array.isArray(host.rooms) && host.rooms.length) return;
    hostCatalogLoading.add(hostId);
    hostCatalogErrors.delete(hostId);
    renderDirectory();
    try {
      const resp = await fetch('/api/workspace/remote/' + encodeURIComponent(hostId) + '/catalog', { cache: 'no-store' });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        hostCatalogErrors.set(hostId, data.error || tr('无法加载该设备的会话列表，请稍后重试。', 'Unable to load sessions from this device.'));
        if (data.error_code === 'TRUST_REQUIRED') host.status = 'trust_required';
        else if (resp.status === 503 || resp.status === 502) host.status = 'unreachable';
      } else {
        host.status = data.status || 'online';
        host.projects = Array.isArray(data.projects) ? data.projects : [];
        host.rooms = Array.isArray(data.rooms) ? data.rooms : [];
        if (data.scope) host.scope = data.scope;
        host.catalog_loaded = true;
      }
    } catch (_) {
      hostCatalogErrors.set(hostId, tr('连接超时，请检查该设备是否在线。', 'Connection timed out — check if this device is online.'));
    } finally {
      hostCatalogLoading.delete(hostId);
      renderDirectory();
    }
  }

  function openHostDetailsModal(host) {
    if (typeof window.showModal !== 'function') return;
    const statusMap = {
      online: tr('在线', 'Online'),
      offline: tr('离线', 'Offline'),
      trust_required: tr('需要信任验证', 'Trust verification required'),
      sharing_disabled: tr('未开启跨设备共享', 'Sharing disabled'),
      unreachable: tr('暂时无法连接', 'Temporarily unreachable'),
      frozen: tr('访问已冻结', 'Access frozen'),
      revoked: tr('访问已撤销', 'Access revoked'),
    };
    const routeLabel = host.is_official_relay
      ? tr('官方云中继（托管安全连接）', 'Official Cloud Relay (managed)')
      : (host.route_source === 'self_hosted' ? tr('自建地址', 'Self-hosted endpoint') : tr('同账号路由', 'Account route'));
    const scopeText = host.sharing_mode === 'view_post'
      ? (host.allow_ai ? tr('允许查看、发言与唤起 AI', 'View, post & trigger AI') : tr('允许查看与发言（不唤起 AI）', 'View & post (no AI)'))
      : host.sharing_mode === 'view_only'
        ? tr('仅允许查看历史', 'View history only')
        : tr('未开放跨设备访问', 'Cross-device access off');
    window.showModal(
      '<div class="connection-heading"><h3>' + escHtml(displayHostName(host)) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<div class="settings-group">'
      + '<p><b>' + escHtml(tr('状态：', 'Status: ')) + '</b>' + escHtml(statusMap[host.status] || host.status) + '</p>'
      + (host.platform ? '<p><b>' + escHtml(tr('系统类型：', 'Platform: ')) + '</b>' + escHtml(host.platform) + '</p>' : '')
      + (host.last_seen_at ? '<p><b>' + escHtml(tr('最近活跃：', 'Last active: ')) + '</b>' + escHtml(formatRelativeTime(host.last_seen_at)) + '</p>' : '')
      + '<p><b>' + escHtml(tr('连接方式：', 'Route: ')) + '</b>' + escHtml(routeLabel) + '</p>'
      + '<p><b>' + escHtml(tr('授权范围：', 'Access Scope: ')) + '</b>' + escHtml(scopeText) + '</p>'
      + '<p class="hint">' + escHtml(tr('说明：跨设备访问为实时在线连接；该设备离线时不会在本地自动同步完整工作区文件。', 'Note: Cross-device sessions use live remote access. Offline devices are not mirrored locally.')) + '</p>'
      + '</div>'
      + '<div class="btns">'
      + '<button type="button" id="hostDetRefresh">' + escHtml(tr('重新检查连接', 'Check Connection')) + '</button>'
      + '<button type="button" id="hostDetDevices">' + escHtml(tr('打开设备管理', 'Device Management')) + '</button>'
      + '<button type="button" class="pri" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '</div>'
    );
    document.getElementById('hostDetRefresh').onclick = async () => {
      window.hideModal?.();
      await fetchDirectory(true);
      if (host.status === 'online') void loadHostCatalog(host.host_id, true);
    };
    document.getElementById('hostDetDevices').onclick = () => {
      window.hideModal?.();
      window.AnYHarness?.openAppSettings?.('personal');
    };
  }

  function openHostMenu(host, anchorBtn) {
    const menu = document.getElementById('cmenu');
    if (!menu) return;
    menu.innerHTML = '';
    const close = () => { menu.classList.remove('on'); };
    const addBtn = (label, fn) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'menuitem');
      b.textContent = label;
      b.onclick = () => { close(); void fn(); };
      menu.appendChild(b);
    };
    addBtn(tr('刷新该设备', 'Refresh Device'), async () => {
      await fetchDirectory(true);
      if (expandedHosts.has(host.host_id)) await loadHostCatalog(host.host_id, true);
    });
    addBtn(tr('设置本地备注', 'Set Local Nickname'), async () => {
      const current = hostAliases[host.host_id] || host.label || '';
      const next = await window.uiPrompt?.(tr('为这台设备设置仅在本机显示的备注名（留空恢复原名）：', 'Set a local nickname for this device (leave blank to reset):'), {
        title: tr('设备备注', 'Device Nickname'),
        defaultValue: current,
      });
      if (next === null || next === undefined) return;
      const trimmed = String(next).trim().slice(0, 40);
      if (trimmed && trimmed !== host.label) hostAliases[host.host_id] = trimmed;
      else delete hostAliases[host.host_id];
      saveHostAliases(hostAliases);
      renderDirectory();
    });
    addBtn(tr('查看设备详情', 'Device Details'), () => openHostDetailsModal(host));
    if (host.status === 'trust_required') {
      addBtn(tr('验证设备信任', 'Verify Device Trust'), () => openTrustModal(host));
    }
    const sep = document.createElement('div');
    sep.className = 'cm-sep';
    menu.appendChild(sep);
    addBtn(tr('管理访问权限', 'Manage Access Permissions'), () => window.AnYHarness?.openAppSettings?.('personal'));
    addBtn(tr('打开设备管理', 'Open Device Management'), () => window.AnYHarness?.openAppSettings?.('personal'));

    const rect = anchorBtn.getBoundingClientRect();
    menu.classList.add('on');
    if (typeof window.placeMessageTools === 'function') {
      window.placeMessageTools(menu, rect.right, rect.bottom + 4);
    } else {
      menu.style.left = Math.max(8, Math.min(rect.left, (window.innerWidth || 800) - 180)) + 'px';
      menu.style.top = Math.max(8, Math.min(rect.bottom + 4, (window.innerHeight || 600) - 180)) + 'px';
    }
  }

  function renderDirectory() {
    const section = ensureSidebarSection();
    if (!section) return;
    const remoteHosts = (directoryData?.hosts || []).filter(h => h && !h.is_local);
    const cloudError = String(directoryData?.cloud_error || '').trim();
    // Section 7.2: when there are 0 remote devices, do not show an empty split area.
    if (!remoteHosts.length && !cloudError) {
      section.hidden = true;
      return;
    }
    section.hidden = false;
    const listEl = document.getElementById('remoteRoomList');
    const hintEl = document.getElementById('remoteSearchHint');
    const searchVal = (document.getElementById('navSearch')?.value || '').trim().toLowerCase();
    if (!remoteHosts.length) {
      if (hintEl) hintEl.hidden = true;
      if (listEl) {
        listEl.innerHTML = '<li class="remote-host-offline-note"><span>' + escHtml(cloudError) + '</span></li>';
      }
      return;
    }

    // Count duplicate display names to append non-sensitive disambiguators (platform / recent activity).
    const nameCounts = new Map();
    for (const h of remoteHosts) {
      const nm = displayHostName(h);
      nameCounts.set(nm, (nameCounts.get(nm) || 0) + 1);
    }

    // Sort: online hosts first, then recently seen.
    const ordered = [...remoteHosts].sort((a, b) => {
      const ao = a.status === 'online' ? 0 : 1;
      const bo = b.status === 'online' ? 0 : 1;
      if (ao !== bo) return ao - bo;
      return (Number(b.last_seen_at) || 0) - (Number(a.last_seen_at) || 0);
    });

    const hasOffline = ordered.some(h => h.status !== 'online');
    if (hintEl) {
      hintEl.hidden = !(searchVal && hasOffline);
      if (searchVal && hasOffline) {
        hintEl.textContent = tr('离线或未授权设备的会话不在当前搜索范围内。', 'Sessions on offline or unauthorized devices are excluded from search.');
      }
    }

    if (!listEl) return;
    const statusInfo = st => {
      if (st === 'online') return ['is-online', tr('在线', 'Online')];
      if (st === 'trust_required') return ['is-warn', tr('待验证', 'Verify')];
      if (st === 'sharing_disabled') return ['', tr('未共享', 'Off')];
      if (st === 'unreachable') return ['is-warn', tr('暂不可达', 'Unreachable')];
      if (st === 'revoked' || st === 'frozen') return ['is-warn', tr('已撤权', 'Revoked')];
      return ['', tr('离线', 'Offline')];
    };

    const chunks = [];
    for (const host of ordered) {
      const name = displayHostName(host);
      const isDup = (nameCounts.get(name) || 0) > 1;
      const disambig = isDup ? (host.platform || formatRelativeTime(host.last_seen_at) || '') : '';
      const [pillCls, pillText] = statusInfo(host.status);
      const isActiveHost = Boolean(activeRemote && activeRemote.hostId === host.host_id);
      const projMap = new Map((host.projects || []).map(p => [p.id, p.name || p.id]));
      const allRooms = (host.rooms || []).filter(r => !r.archived);
      const matchedRooms = searchVal
        ? allRooms.filter(r => (String(r.title || '') + ' ' + String(projMap.get(r.project) || '') + ' ' + name).toLowerCase().includes(searchVal))
        : allRooms;
      const hostNameMatch = searchVal && name.toLowerCase().includes(searchVal);
      if (searchVal && !hostNameMatch && !matchedRooms.length) continue;

      const isExpanded = isActiveHost || (searchVal && matchedRooms.length > 0) || expandedHosts.has(host.host_id);
      const chevron = isExpanded ? '⌄' : '›';

      chunks.push(
        '<li class="remote-host-group" data-remote-host-group="' + escHtml(host.host_id) + '">'
        + '<div class="remote-host-row">'
        + '<button type="button" class="remote-host-toggle" data-host-toggle="' + escHtml(host.host_id) + '" aria-expanded="' + String(isExpanded) + '" title="' + escHtml(name) + '">'
        + '<span class="remote-host-chevron" aria-hidden="true">' + chevron + '</span>'
        + '<span class="remote-host-name">' + escHtml(name) + '</span>'
        + (disambig ? '<span class="remote-host-sub">' + escHtml(disambig) + '</span>' : '')
        + '<span class="remote-host-pill ' + pillCls + '"><span class="dot" aria-hidden="true"></span>' + escHtml(pillText) + '</span>'
        + '</button>'
        + '<button type="button" class="remote-host-more" data-host-more="' + escHtml(host.host_id) + '" aria-label="' + escHtml(tr('更多操作：', 'More actions: ') + name) + '" title="' + escHtml(tr('更多操作', 'More actions')) + '">⋯</button>'
        + '</div>'
      );

      if (isExpanded) {
        chunks.push('<div class="remote-host-body">');
        if (host.status === 'trust_required') {
          chunks.push(
            '<div class="remote-host-offline-note"><span>' + escHtml(tr('首次访问需验证信任', 'Verify device trust first')) + '</span>'
            + '<button type="button" class="pri" data-trust-host="' + escHtml(host.host_id) + '">' + escHtml(tr('验证', 'Verify')) + '</button></div>'
          );
        } else if (host.status !== 'online') {
          const seenTxt = formatRelativeTime(host.last_seen_at);
          const brief = seenTxt ? tr('最近在线：' + seenTxt, 'Last online: ' + seenTxt) : (host.status === 'sharing_disabled' ? tr('未开启跨设备共享', 'Cross-device sharing off') : tr('设备当前离线', 'Device currently offline'));
          chunks.push(
            '<div class="remote-host-offline-note"><span>' + escHtml(brief) + '</span>'
            + '<button type="button" data-host-check="' + escHtml(host.host_id) + '">' + escHtml(tr('检查连接', 'Check')) + '</button></div>'
          );
        } else if (hostCatalogLoading.has(host.host_id)) {
          chunks.push('<div class="remote-host-offline-note"><span>' + escHtml(tr('正在加载会话…', 'Loading sessions…')) + '</span></div>');
        } else if (hostCatalogErrors.has(host.host_id)) {
          chunks.push(
            '<div class="remote-host-offline-note"><span>' + escHtml(hostCatalogErrors.get(host.host_id)) + '</span>'
            + '<button type="button" data-host-retry="' + escHtml(host.host_id) + '">' + escHtml(tr('重试', 'Retry')) + '</button></div>'
          );
        } else if (!matchedRooms.length) {
          chunks.push('<div class="remote-host-offline-note"><span>' + escHtml(searchVal ? tr('无匹配会话', 'No matching sessions') : tr('暂无已授权会话', 'No authorized sessions')) + '</span></div>');
        } else {
          const grouped = new Map();
          for (const r of matchedRooms) {
            const pName = projMap.get(r.project) || tr('独立会话', 'Standalone');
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
        chunks.push('</div>');
      }
      chunks.push('</li>');
    }

    listEl.innerHTML = chunks.join('') || (searchVal ? '<li class="remote-host-offline-note"><span>' + escHtml(tr('无匹配的远程设备或会话', 'No matching remote devices or sessions')) + '</span></li>' : '');

    listEl.querySelectorAll('button[data-host-toggle]').forEach(btn => {
      btn.onclick = () => {
        const hid = btn.dataset.hostToggle;
        const host = ordered.find(h => h.host_id === hid);
        if (expandedHosts.has(hid)) {
          expandedHosts.delete(hid);
        } else {
          expandedHosts.add(hid);
          if (host && host.status === 'online' && (!host.catalog_loaded || !(host.rooms || []).length)) {
            void loadHostCatalog(hid, false);
          }
        }
        saveJsonSet(EXPANDED_HOSTS_KEY, expandedHosts);
        renderDirectory();
      };
    });
    listEl.querySelectorAll('button[data-host-more]').forEach(btn => {
      btn.onclick = event => {
        event.stopPropagation();
        const host = ordered.find(h => h.host_id === btn.dataset.hostMore);
        if (host) openHostMenu(host, btn);
      };
    });
    listEl.querySelectorAll('[data-remote-host-group]').forEach(li => {
      li.addEventListener('contextmenu', event => {
        if (event.target.closest('a[data-remote-room]')) return;
        const host = ordered.find(h => h.host_id === li.dataset.remoteHostGroup);
        const btn = li.querySelector('button[data-host-more]');
        if (host && btn) {
          event.preventDefault();
          openHostMenu(host, btn);
        }
      });
    });
    listEl.querySelectorAll('button[data-trust-host]').forEach(btn => {
      const host = ordered.find(h => h.host_id === btn.dataset.trustHost);
      if (host) btn.onclick = () => openTrustModal(host);
    });
    listEl.querySelectorAll('button[data-host-check]').forEach(btn => {
      btn.onclick = async () => {
        btn.disabled = true;
        await fetchDirectory(true);
      };
    });
    listEl.querySelectorAll('button[data-host-retry]').forEach(btn => {
      btn.onclick = () => void loadHostCatalog(btn.dataset.hostRetry, true);
    });
    listEl.querySelectorAll('a[data-remote-host]').forEach(a => {
      a.onclick = event => {
        event.preventDefault();
        document.body.classList.remove('nav-open');
        openRemoteRoom(a.dataset.remoteHost, a.dataset.remoteRoom);
      };
    });
  }

  function focusHost(idOrLabel) {
    const query = String(idOrLabel || '').trim().toLowerCase();
    const hosts = (directoryData?.hosts || []).filter(h => h && !h.is_local);
    const target = hosts.find(h =>
      String(h.host_id || '').toLowerCase() === query ||
      String(h.label || '').toLowerCase() === query ||
      displayHostName(h).toLowerCase() === query
    );
    if (!target) return false;
    if (typeof window.showContactsNav === 'function') window.showContactsNav(false);
    expandedHosts.add(target.host_id);
    saveJsonSet(EXPANDED_HOSTS_KEY, expandedHosts);
    renderDirectory();
    if (target.status === 'online') void loadHostCatalog(target.host_id, false);
    const el = document.querySelector('[data-remote-host-group="' + CSS.escape(target.host_id) + '"]');
    el?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    return true;
  }

  function getSearchItems() {
    const hosts = (directoryData?.hosts || []).filter(h => h && !h.is_local);
    const items = [];
    let offlineCount = 0;
    for (const h of hosts) {
      const hName = displayHostName(h);
      if (h.status !== 'online') offlineCount++;
      items.push({
        id: 'host:' + h.host_id,
        kind: 'host',
        label: tr('设备 · ', 'Device · ') + hName,
        hint: h.status === 'online' ? tr('在线', 'Online') : tr('离线', 'Offline'),
        run: () => { window.hideModal?.(); focusHost(h.host_id); },
      });
      if (h.status === 'online' && Array.isArray(h.rooms)) {
        const pMap = new Map((h.projects || []).map(p => [p.id, p.name || p.id]));
        for (const r of h.rooms) {
          if (r.archived) continue;
          const pName = pMap.get(r.project) || tr('独立会话', 'Standalone');
          items.push({
            id: 'remote:' + h.host_id + ':' + r.id,
            kind: 'remote-room',
            label: (r.title || r.id) + ' · ' + pName,
            hint: hName,
            run: () => { window.hideModal?.(); openRemoteRoom(h.host_id, r.id); },
          });
        }
      }
    }
    return { items, offlineCount };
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
      const resp = await fetch('/api/workspace/directory' + (force ? '?refresh=1' : '?lazy=1'), { cache: 'no-store' });
      if (!resp.ok) return directoryData;
      const data = await resp.json();
      const prevScope = directoryData?.account_scope;
      directoryData = data;
      if (prevScope && prevScope !== data.account_scope && activeRemote) {
        closeRemoteRoom();
      }
      renderDirectory();
      if (!restoredHashOnce && location.hash.startsWith('#remote/')) {
        restoredHashOnce = true;
        const parts = location.hash.slice('#remote/'.length).split('/');
        if (parts.length >= 2) {
          const hid = decodeURIComponent(parts[0]);
          const rid = decodeURIComponent(parts.slice(1).join('/'));
          const host = (data.hosts || []).find(h => h.host_id === hid);
          if (host && host.status === 'online') {
            expandedHosts.add(hid);
            void loadHostCatalog(hid, false);
            openRemoteRoom(hid, rid);
          }
        }
      }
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

  let remoteFetchAbort = null;

  async function pollRemoteRoom() {
    const state = activeRemote;
    if (!state) return;
    const gen = state.gen;
    if (remoteFetchAbort) { try { remoteFetchAbort.abort(); } catch (_) {} }
    const ac = new AbortController();
    remoteFetchAbort = ac;
    const url = '/api/workspace/remote/' + encodeURIComponent(state.hostId)
      + '/rooms/' + encodeURIComponent(state.roomId)
      + '/messages?' + (state.cursor > 0 ? 'since=' + state.cursor + '&limit=50' : 'limit=50');
    try {
      const resp = await fetch(url, { cache: 'no-store', signal: ac.signal });
      const data = await resp.json().catch(() => ({}));
      if (!activeRemote || activeRemote.gen !== gen || ac.signal.aborted) return;
      if (!resp.ok) {
        state.loading = false;
        if (resp.status === 403 || data.error_code === 'ROOM_FORBIDDEN' || data.error_code === 'REVOKED') {
          state.revoked = true;
          state.scope = { sharing_mode: 'revoked', allow_ai: false };
          syncRemoteComposerState();
          renderRemoteBanner(data.error || tr('这台设备的访问权限已被收回，无法继续查看或发言。', 'Access to this remote workspace has been revoked.'));
          void refreshDirectory();
        } else {
          renderRemoteBanner(data.error || tr('远程主机不可用（HTTP ' + resp.status + '）', 'Remote host unavailable (HTTP ' + resp.status + ')'));
        }
        return;
      }
      state.loading = false;
      state.revoked = false;
      if (data.scope) state.scope = data.scope;
      if (data.capabilities) state.capabilities = data.capabilities;
      if (data.room?.title || data.title) {
        state.roomTitle = data.room?.title || data.title;
        const titleEl = document.getElementById('title');
        if (titleEl) titleEl.textContent = state.roomTitle;
      }
      state.running = Array.isArray(data.running) ? data.running : [];
      state.queued = Number(data.queued || 0);
      const msgs = Array.isArray(data.messages) ? data.messages : [];
      if (state.earliest === null && msgs.length) {
        state.earliest = Number(msgs[0].id || 0);
        state.hasMore = Boolean(data.has_more);
      }
      const wasInitial = state.cursor === 0;
      renderRemoteMessageList(msgs, { prepend: false });
      if (typeof data.next === 'number' && data.next > state.cursor) state.cursor = data.next;
      if (wasInitial && typeof window.restoreRoomScroll === 'function') {
        window.restoreRoomScroll('remote:' + state.hostId + ':' + state.roomId);
      }
      syncRemoteComposerState();
      const runningNote = state.running.length
        ? tr('远端成员正在处理：', 'Remote members active: ') + state.running.join(tr('、', ', ')) + (state.queued ? tr(' · 排队 ' + state.queued + ' 条', ' · ' + state.queued + ' queued') : '')
        : (state.queued ? tr('远端排队 ' + state.queued + ' 条', state.queued + ' queued on remote host') : '');
      renderRemoteBanner(runningNote);
    } catch (err) {
      if (err?.name === 'AbortError' || !activeRemote || activeRemote.gen !== gen) return;
      state.loading = false;
      syncRemoteComposerState();
      renderRemoteBanner(tr('远程主机连接中断，本机服务仍正常运行。', 'Connection to remote host interrupted. Local service is still running.'));
    } finally {
      if (remoteFetchAbort === ac) remoteFetchAbort = null;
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
    'sideToggleBtn', 'status', 'composerTargetHint', 'nonGitBanner',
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
      document.body?.classList?.remove('work');
      const pop = document.getElementById('headerRosterPopover');
      if (pop) pop.hidden = true;
      const cpop = document.getElementById('composerPopover');
      if (cpop) cpop.hidden = true;
      if (typeof window.closeComposerSlashMenu === 'function') window.closeComposerSlashMenu();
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
    const canPost = !activeRemote.revoked && !activeRemote.loading && activeRemote.scope?.sharing_mode === 'view_post';
    const allowAi = canPost && Boolean(activeRemote.scope?.allow_ai || activeRemote.capabilities?.ai);
    taEl.disabled = activeRemote.revoked || activeRemote.scope?.sharing_mode !== 'view_post';
    taEl.placeholder = activeRemote.loading
      ? tr('正在打开远程会话…', 'Opening remote session…')
      : activeRemote.revoked
        ? tr('访问权限已被收回', 'Access revoked')
        : canPost
          ? (allowAi
            ? tr('向 ' + activeRemote.hostLabel + ' 发言（允许触发 AI 回复）…', 'Post to ' + activeRemote.hostLabel + ' (AI replies enabled)…')
            : tr('向 ' + activeRemote.hostLabel + ' 发言（仅记录人类消息）…', 'Post to ' + activeRemote.hostLabel + ' (human message only)…'))
          : tr('当前仅查看，无法发言', 'View-only mode');
    if (sendBtn) sendBtn.disabled = !canPost;
  }

  function openRemoteRoom(hostId, roomId) {
    const host = (directoryData?.hosts || []).find(h => h.host_id === hostId);
    const room = (host?.rooms || []).find(r => r.id === roomId);
    if (activeRemote) {
      const curTa = document.getElementById('ta');
      if (curTa) saveRemoteDraft(activeRemote, curTa.value);
      if (typeof window.saveRoomScroll === 'function') {
        window.saveRoomScroll('remote:' + activeRemote.hostId + ':' + activeRemote.roomId);
      }
    } else {
      if (typeof window.saveDraft === 'function') window.saveDraft();
      if (window.RID && typeof window.saveRoomScroll === 'function') {
        window.saveRoomScroll('local:' + window.RID);
      }
    }
    if (remoteFetchAbort) { try { remoteFetchAbort.abort(); } catch (_) {} remoteFetchAbort = null; }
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
      loading: true,
      revoked: false,
      running: [],
      queued: 0,
      gen: ++remoteGen,
      pendingRequestId: '',
      pendingText: '',
    };
    try {
      const targetHash = '#remote/' + encodeURIComponent(hostId) + '/' + encodeURIComponent(roomId);
      if (location.hash !== targetHash) history.replaceState(history.state, '', location.pathname + location.search + targetHash);
    } catch (_) {}
    document.body?.classList?.remove('no-room');
    const titleEl = document.getElementById('title');
    if (titleEl) titleEl.textContent = activeRemote.roomTitle;
    const ctxEl = document.getElementById('roomContext');
    if (ctxEl) { ctxEl.hidden = false; ctxEl.textContent = activeRemote.hostLabel + tr(' · 跨设备实时访问', ' · Live Remote Access'); }
    const feedEl = document.getElementById('feed');
    if (feedEl) feedEl.innerHTML = '<div class="workspace-empty" role="status"><p>' + escHtml(tr('正在打开「' + activeRemote.hostLabel + ' · ' + activeRemote.roomTitle + '」…', 'Opening "' + activeRemote.hostLabel + ' · ' + activeRemote.roomTitle + '"…')) + '</p></div>';
    const pendEl = document.getElementById('pend');
    if (pendEl) pendEl.style.display = 'none';
    const quoteEl = document.getElementById('quote');
    if (quoteEl) quoteEl.classList.remove('on');
    const taEl = document.getElementById('ta');
    if (taEl) taEl.value = loadRemoteDraft(activeRemote);
    syncRemoteComposerState();
    renderRemoteBanner(tr('正在建立远程会话连接…', 'Connecting to remote session…'));
    renderDirectory();
    void pollRemoteRoom();
    remotePollTimer = setInterval(() => {
      if (!document.hidden && activeRemote && !activeRemote.revoked) void pollRemoteRoom();
    }, 2200);
  }

  function closeRemoteRoom(opts) {
    if (!activeRemote) return;
    const taEl = document.getElementById('ta');
    if (taEl) saveRemoteDraft(activeRemote, taEl.value);
    if (typeof window.saveRoomScroll === 'function') {
      window.saveRoomScroll('remote:' + activeRemote.hostId + ':' + activeRemote.roomId);
    }
    if (remoteFetchAbort) { try { remoteFetchAbort.abort(); } catch (_) {} remoteFetchAbort = null; }
    clearInterval(remotePollTimer);
    remotePollTimer = 0;
    activeRemote = null;
    remoteGen++;
    try {
      if (location.hash.startsWith('#remote/')) {
        history.replaceState(history.state, '', location.pathname + location.search);
      }
    } catch (_) {}
    if (taEl) {
      taEl.disabled = false;
      taEl.placeholder = tr('有什么新想法？@ 指定成员，/ 命令与技能…', 'Type a message… @ to mention, / for commands & skills');
    }
    const sendBtn = document.getElementById('send');
    if (sendBtn) sendBtn.disabled = false;
    syncRemoteChrome(false);
    renderRemoteBanner('');
    renderDirectory();
    if (opts && opts.skipLocalSwitch) return;
    if (typeof window.switchRoom === 'function' && window.RID) {
      window.switchRoom(window.RID, true, false, { forceReset: true });
    } else if (typeof window.restoreDraft === 'function') {
      window.restoreDraft();
    }
  }

  async function sendRemoteMessage() {
    const state = activeRemote;
    const taEl = document.getElementById('ta');
    if (!state || !taEl || state.loading || state.revoked) return;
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
    const triggerAi = Boolean(state.scope?.allow_ai || state.capabilities?.ai);
    try {
      const [ok, res] = await window.post(
        '/api/workspace/remote/' + encodeURIComponent(state.hostId) + '/rooms/' + encodeURIComponent(state.roomId) + '/send',
        { text, request_id: reqId, trigger_ai: triggerAi }
      );
      if (!activeRemote || activeRemote.gen !== state.gen) return;
      if (!ok) {
        if (res?.status === 403 || res?.error_code === 'ROOM_FORBIDDEN' || res?.error_code === 'REVOKED') {
          state.revoked = true;
          state.scope = { sharing_mode: 'revoked', allow_ai: false };
          syncRemoteComposerState();
          renderRemoteBanner(res?.error || tr('访问权限已被收回，无法发送消息。草稿已保留。', 'Access revoked — message not sent; draft kept.'));
          void refreshDirectory();
          return;
        }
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
      renderRemoteBanner(triggerAi ? tr('消息已发送，正在等待远程主机成员回复…', 'Sent — waiting for remote host reply…') : '');
      setTimeout(() => { if (activeRemote === state) void pollRemoteRoom(); }, 400);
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
    renderDirectory,
    focusHost,
    getSearchItems,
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
