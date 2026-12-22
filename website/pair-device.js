(() => {
  const endpoint = document.querySelector('meta[name="any-cloud-endpoint"]').content;
  let consent = '2026-12-relay';
  const keys = {
    pairing: 'any-pairing-code', oauth: 'any-pairing-oauth',
    token: 'any-mobile-session', installation: 'any-mobile-installation',
    workspace: 'any-mobile-workspace-origin', recent: 'any-mobile-recent-hosts',
  };
  const messages = {
    pair_expired: '配对码已过期或已使用。请在电脑上生成新码后再扫码。',
    pair_account_mismatch: '这个账号与电脑上的账号不同。请改用与电脑相同的登录账号。',
    pair_same_device: '请在另一台设备上打开这条链接。',
    device_limit: '已达到登录设备上限。请先在电脑上将一台设备下线。',
    invalid_code: '验证码错误或已过期，请核对后再试。',
    invalid_callback: '登录授权已失效，请重新选择登录方式。',
    email_failed: '验证码未发送，请核对邮箱后再试。',
    auth_wait: '请求过于频繁，请稍后再试。',
    channel_unavailable: '设备配对暂未开放，请稍后再试。',
    cloud_unavailable: '暂时无法连接 AnY，请检查网络后重试。',
    reauth_required: '请先获取账号邮箱验证码。',
    reauth_unavailable: '此账号暂时无法通过邮箱验证，未下线设备。',
    device_unavailable: '目标设备已下线，或已不在设备列表中。',
    signed_out: '当前设备已退出云账号，请重新登录。',
  };
  const get = id => document.getElementById(id);
  const output = get('status');
  const signIn = get('sign-in');
  const methods = get('methods');
  const sessionActions = get('session-actions');
  const switchAccount = get('switch-account');
  const logout = get('logout');
  const accountRooms = get('account-rooms');
  const workspace = get('open-workspace');
  const workspaceInput = get('workspace-link');
  const accountDevices = get('account-devices');
  const list = get('devices');
  const cloudHostsList = get('cloud-hosts');
  const hostsStatus = get('cloud-hosts-status');
  const refreshHosts = get('refresh-hosts');
  const refresh = get('refresh-devices');
  const name = get('device-name');
  const agreed = get('consent');
  const email = get('email');
  const revokeDialog = get('revoke-dialog');
  const revokeCode = get('revoke-code');
  const revokeSend = get('revoke-send');
  const revokeSubmit = get('revoke-submit');
  const revokeStatus = get('revoke-status');
  const revokeCancel = get('revoke-cancel');
  let revokeAttempt = null;
  const cliLogin = location.hash === '#cli';
  const pairingFromLink = new URLSearchParams(location.hash.slice(1)).get('pairing');
  const callback = new URLSearchParams(location.search);
  history.replaceState(null, '', location.pathname);
  let pairing;
  let installation;
  let token;

  async function api(action, data = {}, sessionToken = '') {
    try {
      const headers = { 'Content-Type': 'application/json' };
      if (sessionToken) headers.Authorization = 'Bearer ' + sessionToken;
      const response = await fetch(endpoint, {
        method: 'POST', headers, cache: 'no-store', redirect: 'error',
        body: JSON.stringify({ action: 'pair_' + action, ...data }),
        signal: AbortSignal.timeout(20000),
      });
      return await response.json();
    } catch (_) {
      return { error: 'cloud_unavailable' };
    }
  }

  function showError(error) {
    output.textContent = messages[error] || '无法完成登录，请核对资料后再试。';
    if (error === 'pair_expired') {
      signIn.hidden = true;
      sessionStorage.removeItem(keys.pairing);
    }
  }

  async function check() {
    if (pairing) {
      const result = await api('check', { pairing });
      if (!result.ok) return showError(result.error);
    }
    const caps = await api('capabilities');
    if (caps.error) return showError(caps.error);
    if (typeof caps.consent_version === 'string' && caps.consent_version) {
      consent = caps.consent_version;
    }
    for (const button of methods.querySelectorAll('[data-provider]')) {
      button.hidden = !caps.oauth?.includes(button.dataset.provider);
    }
    get('email-form').closest('details').hidden = !caps.email;
    signIn.hidden = !caps.email && !caps.oauth?.length;
    output.textContent = signIn.hidden ? messages.channel_unavailable
      : pairing ? '配对码有效，请选择登录方式。' : '请选择登录方式。';
  }

  const wsViewer = get('mobile-workspace-viewer');
  const wsTitle = get('mobile-ws-title');
  const wsStatus = get('mobile-ws-status');
  const wsRoomsEl = get('mobile-ws-rooms');
  const wsChat = get('mobile-ws-chat');
  const wsMessagesEl = get('mobile-ws-messages');
  const wsMoreBtn = get('mobile-ws-more');
  const wsForm = get('mobile-ws-form');
  const wsInput = get('mobile-ws-input');
  const wsSendBtn = get('mobile-ws-send');
  const trustDialog = get('trust-dialog');
  const trustTarget = get('trust-target');
  const trustSendBtn = get('trust-send');
  const trustCode = get('trust-code');
  const trustSubmit = get('trust-submit');
  const trustCancel = get('trust-cancel');
  const trustStatus = get('trust-status');
  let trustHost = null;
  let activeMobileWs = null; // { host, wsToken, base, scope, roomId, cursor, earliest, hasMore, pendingReqId, pendingText }

  async function hostWsJson(base, path, { method = 'GET', body = null, wsToken = '' } = {}) {
    const headers = { Accept: 'application/json' };
    if (wsToken) headers['X-AnY-Workspace-Token'] = wsToken;
    if (body !== null) headers['Content-Type'] = 'application/json';
    const resp = await fetch(base.replace(/\/$/, '') + path, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      signal: AbortSignal.timeout(12000),
    });
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok, status: resp.status, data };
  }

  function closeMobileWs() {
    if (activeMobileWs?.wsToken && activeMobileWs?.base) {
      void hostWsJson(activeMobileWs.base, '/api/workspace/session/logout', { method: 'POST', body: {}, wsToken: activeMobileWs.wsToken }).catch(() => {});
    }
    activeMobileWs = null;
    if (wsViewer) wsViewer.hidden = true;
    if (wsChat) wsChat.hidden = true;
    if (wsRoomsEl) wsRoomsEl.replaceChildren();
    if (wsMessagesEl) wsMessagesEl.replaceChildren();
  }
  if (get('mobile-ws-back')) get('mobile-ws-back').onclick = closeMobileWs;

  async function openMobileWorkspaceHost(host) {
    const target = workspaceUrl(host && (host.route_url || host.relay_url || host.public_url));
    if (!target || target.protocol !== 'https:') return;
    closeMobileWs();
    if (wsViewer) wsViewer.hidden = false;
    if (wsTitle) wsTitle.textContent = String(host.label || 'AnY 主机');
    if (wsStatus) wsStatus.textContent = '正在建立临时会话…';
    const issued = await api('workspace_access_issue', { host_id: host.host_id }, token);
    if (!issued.ok || !issued.ticket) {
      if (wsStatus) wsStatus.textContent = issued.message || messages[issued.error] || '无法签发临时访问票据。';
      return;
    }
    try {
      const redeemed = await hostWsJson(target.origin, '/api/workspace/session', { method: 'POST', body: { ticket: issued.ticket } });
      if (!redeemed.ok || !redeemed.data?.token) {
        if (wsStatus) wsStatus.textContent = redeemed.data?.error || '主机拒绝了临时会话请求。';
        return;
      }
      const rawScope = redeemed.data.scope;
      const scopeObj = typeof rawScope === 'object' && rawScope ? rawScope : {
        sharing_mode: String(rawScope || 'view_only'),
        allow_ai: Boolean(redeemed.data.allow_ai),
        allow_create: Boolean(redeemed.data.allow_create),
      };
      activeMobileWs = {
        host,
        base: target.origin,
        wsToken: redeemed.data.token,
        scope: scopeObj,
        roomId: '',
        cursor: 0,
        earliest: null,
        hasMore: false,
        pendingReqId: '',
        pendingText: '',
      };
      const cat = await hostWsJson(target.origin, '/api/workspace/rooms?limit=100', { wsToken: activeMobileWs.wsToken });
      if (!cat.ok) {
        if (wsStatus) wsStatus.textContent = cat.data?.error || '读取会话列表失败。';
        return;
      }
      const rooms = (cat.data.rooms || []).map(r => ({ ...r, id: r.id || r.room_id, project: r.project ?? r.project_id ?? '' }));
      const projMap = new Map((cat.data.projects || []).map(p => [p.id || p.project_id, p.name || p.id || p.project_id]));
      wsRoomsEl.replaceChildren();
      if (!rooms.length) {
        if (wsStatus) wsStatus.textContent = '这台主机暂无可见会话。';
        return;
      }
      if (wsStatus) wsStatus.textContent = (activeMobileWs.scope.sharing_mode === 'view_post' ? '可查看并发言' : '仅查看历史') + ' · 点击会话进入：';
      for (const r of rooms) {
        const li = document.createElement('li');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = (projMap.get(r.project) ? projMap.get(r.project) + ' / ' : '') + (r.title || r.id);
        btn.onclick = () => void openMobileRoom(r);
        li.append(btn);
        wsRoomsEl.append(li);
      }
    } catch (_) {
      if (wsStatus) wsStatus.textContent = '无法连接主机，请确认电脑在线并已开启云中继。';
    }
  }

  function appendMobileMessages(rows, prepend = false) {
    const build = m => {
      const li = document.createElement('li');
      const src = m.source_device?.label ? '（来自 ' + m.source_device.label + '）' : '';
      li.textContent = `${m.speaker || ''}${src} [${m.time || ''}]: ${m.text || ''}`;
      return li;
    };
    if (prepend) {
      const frag = document.createDocumentFragment();
      rows.forEach(m => frag.append(build(m)));
      wsMessagesEl.prepend(frag);
    } else {
      rows.forEach(m => wsMessagesEl.append(build(m)));
    }
  }

  async function openMobileRoom(room) {
    if (!activeMobileWs) return;
    activeMobileWs.roomId = room.id;
    activeMobileWs.cursor = 0;
    activeMobileWs.earliest = null;
    activeMobileWs.hasMore = false;
    wsMessagesEl.replaceChildren();
    wsChat.hidden = false;
    wsStatus.textContent = '正在加载「' + (room.title || room.id) + '」…';
    const res = await hostWsJson(activeMobileWs.base, `/api/workspace/rooms/${encodeURIComponent(room.id)}/messages?limit=50`, { wsToken: activeMobileWs.wsToken });
    if (!res.ok) {
      wsStatus.textContent = res.data?.error || '读取消息失败。';
      return;
    }
    const msgs = res.data.messages || [];
    if (msgs.length) activeMobileWs.earliest = Number(msgs[0].id || 0);
    activeMobileWs.cursor = Number(res.data.next || 0);
    activeMobileWs.hasMore = Boolean(res.data.has_more);
    appendMobileMessages(msgs, false);
    wsMoreBtn.hidden = !activeMobileWs.hasMore;
    const canPost = Boolean(res.data.capabilities ? res.data.capabilities.post : (activeMobileWs.scope.sharing_mode === 'view_post'));
    wsForm.hidden = !canPost;
    wsStatus.textContent = (room.title || room.id) + (canPost ? ' · 可发言' : ' · 只读');
  }

  if (wsMoreBtn) wsMoreBtn.onclick = async () => {
    if (!activeMobileWs || !activeMobileWs.roomId || activeMobileWs.earliest === null) return;
    const res = await hostWsJson(activeMobileWs.base, `/api/workspace/rooms/${encodeURIComponent(activeMobileWs.roomId)}/messages?before=${activeMobileWs.earliest}&limit=50`, { wsToken: activeMobileWs.wsToken });
    if (!res.ok) return;
    const msgs = res.data.messages || [];
    if (msgs.length) {
      activeMobileWs.earliest = Number(msgs[0].id || activeMobileWs.earliest);
      appendMobileMessages(msgs, true);
    }
    activeMobileWs.hasMore = Boolean(res.data.has_more);
    wsMoreBtn.hidden = !activeMobileWs.hasMore;
  };

  if (wsForm) wsForm.onsubmit = async event => {
    event.preventDefault();
    if (!activeMobileWs || !activeMobileWs.roomId) return;
    const text = wsInput.value.trim();
    if (!text) return;
    const reqId = (activeMobileWs.pendingReqId && activeMobileWs.pendingText === text)
      ? activeMobileWs.pendingReqId
      : ('wsmsg_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10));
    activeMobileWs.pendingReqId = reqId;
    activeMobileWs.pendingText = text;
    wsSendBtn.disabled = true;
    try {
      const res = await hostWsJson(activeMobileWs.base, `/api/workspace/rooms/${encodeURIComponent(activeMobileWs.roomId)}/send`, {
        method: 'POST', body: { text, request_id: reqId }, wsToken: activeMobileWs.wsToken,
      });
      if (!res.ok) {
        wsStatus.textContent = res.data?.error || '发送结果未确认，可重试（不会重复发送）。';
        return;
      }
      activeMobileWs.pendingReqId = '';
      activeMobileWs.pendingText = '';
      wsInput.value = '';
      if (res.data.message) appendMobileMessages([res.data.message], false);
    } catch (_) {
      wsStatus.textContent = '网络波动，发送结果未确认，请点击发送重试。';
    } finally {
      wsSendBtn.disabled = false;
    }
  };

  if (trustCancel) trustCancel.onclick = () => trustDialog.close();
  if (trustSendBtn) trustSendBtn.onclick = async () => {
    if (!trustHost) return;
    trustSendBtn.disabled = true;
    trustStatus.textContent = '正在发送验证邮件…';
    const res = await api('workspace_trust_send', { host_id: trustHost.host_id }, token);
    trustSendBtn.disabled = false;
    if (res.trusted) { trustDialog.close(); await loadHosts(); return; }
    trustStatus.textContent = res.ok ? '验证码已发送，请查收邮箱。' : (res.message || messages[res.error] || '发送失败。');
  };
  if (get('trust-form')) get('trust-form').onsubmit = async event => {
    event.preventDefault();
    if (!trustHost) return;
    const code = trustCode.value.trim();
    if (!code) { trustStatus.textContent = '请输入验证码。'; return; }
    trustSubmit.disabled = true;
    const res = await api('workspace_trust_verify', { host_id: trustHost.host_id, code }, token);
    trustSubmit.disabled = false;
    if (!res.ok) { trustStatus.textContent = res.message || messages[res.error] || '验证失败。'; return; }
    trustDialog.close();
    await loadHosts();
  };

  async function loadHosts() {
    if (!token || refreshHosts.disabled) return;
    const requestedToken = token;
    refreshHosts.disabled = true;
    hostsStatus.textContent = '正在查找同账号的主机…';
    let result;
    try {
      result = await api('workspace_hosts', {}, requestedToken);
      if (result.error === 'invalid_action') result = await api('hosts', {}, requestedToken);
    }
    finally { refreshHosts.disabled = false; }
    if (requestedToken !== localStorage.getItem(keys.token)) return;
    if (result.error === 'signed_out') return;
    if (!Array.isArray(result.hosts)) {
      hostsStatus.textContent = '暂时无法查询主机，请检查网络后重新查找。';
      return;
    }
    cloudHostsList.replaceChildren();
    let online = false;
    const deviceTrusted = Boolean(result.trusted);
    for (const host of result.hosts) {
      if (host.current) continue;
      const target = workspaceUrl(host && (host.route_url || host.relay_url || host.public_url));
      online ||= Boolean(host.online);
      const item = document.createElement('li');
      const meta = document.createElement('div');
      meta.className = 'host-meta';
      const title = document.createElement('strong');
      title.textContent = String(host.label || 'AnY 主机');
      const state = document.createElement('span');
      const cloudSt = String(host.status || '').toUpperCase();
      const tooOld = Boolean(host.client_too_old || host.error_code === 'CLIENT_TOO_OLD' || cloudSt === 'CLIENT_TOO_OLD');
      const isTrusted = Boolean('trusted' in host ? host.trusted : (deviceTrusted || cloudSt === 'AUTHORIZED'));
      const sharing = String(host.sharing_mode || 'local_only');
      state.className = host.online ? 'host-badge is-online' : 'host-badge';
      state.textContent = tooOld ? '电脑端需更新'
        : !host.online ? '离线'
        : sharing === 'local_only' ? '在线 · 未开启共享'
        : !isTrusted ? '在线 · 需验证信任'
        : (sharing === 'view_post' ? '在线 · 可发言' : '在线 · 仅查看');
      meta.append(title, state);
      item.append(meta);
      if (host.online && !tooOld && sharing !== 'local_only') {
        if (!isTrusted) {
          const trustBtn = document.createElement('button');
          trustBtn.type = 'button';
          trustBtn.className = 'primary';
          trustBtn.textContent = '验证信任';
          trustBtn.onclick = () => {
            trustHost = host;
            if (trustTarget) trustTarget.textContent = String(host.label || host.host_id);
            if (trustCode) trustCode.value = '';
            if (trustStatus) trustStatus.textContent = '';
            trustDialog?.showModal();
          };
          item.append(trustBtn);
        } else if (target && target.protocol === 'https:') {
          const browseBtn = document.createElement('button');
          browseBtn.type = 'button';
          browseBtn.className = 'primary';
          browseBtn.textContent = '查看会话';
          browseBtn.onclick = () => void openMobileWorkspaceHost(host);
          item.append(browseBtn);
        }
      }
      if (host.online && target && target.protocol === 'https:') {
        const link = document.createElement('a');
        link.className = 'host-open';
        link.href = target.origin + '/';
        link.rel = 'noreferrer';
        link.textContent = '进入完整主机';
        link.onclick = () => saveOrigins([target.origin, ...savedOrigins().filter(entry => entry !== target.origin)]);
        item.append(link);
      }
      cloudHostsList.append(item);
    }
    hostsStatus.textContent = online
      ? '选择在线主机查看同账号会话；未开启共享的主机需先在电脑端开启共享。'
      : cloudHostsList.childElementCount
        ? '主机当前离线。请打开主机上的 AnY，然后重新查找。'
        : '暂无通过云中继连接的主机。请确认电脑端登录了同一账号并已开启云中继。';
  }

  async function loadDevices() {
    const requestedToken = token;
    const result = await api('devices', {}, requestedToken);
    if (requestedToken !== localStorage.getItem(keys.token)) return;
    if (result.error === 'signed_out') {
      clearSession();
      return check();
    }
    if (!Array.isArray(result.devices)) return showError(result.error);
    list.replaceChildren();
    for (const device of result.devices) {
      const item = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = device.name + (device.current ? '（当前设备）' : '');
      item.append(label);
      if (!device.current) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = '下线';
        button.setAttribute('aria-label', '下线 ' + device.name);
        button.onclick = () => {
          revokeAttempt = { id: device.id, token };
          get('revoke-target').textContent = device.name;
          revokeStatus.textContent = '';
          revokeCode.value = '';
          revokeCode.hidden = true;
          revokeCode.required = false;
          get('revoke-form').querySelector('label').hidden = true;
          revokeSubmit.hidden = true;
          revokeSend.textContent = '确认下线';
          revokeSend.disabled = false;
          revokeSubmit.disabled = true;
          revokeDialog.showModal();
        };
        item.append(button);
      }
      list.append(item);
    }
  }

  revokeDialog.onclose = () => {
    revokeAttempt = null;
    revokeCode.value = '';
  };
  revokeDialog.oncancel = event => {
    if (revokeCancel.disabled) event.preventDefault();
  };
  revokeCancel.onclick = () => revokeDialog.close();
  revokeSend.onclick = async () => {
    const attempt = revokeAttempt;
    if (!attempt) return;
    revokeSend.disabled = true;
    revokeSubmit.disabled = true;
    revokeStatus.textContent = '正在检查验证状态…';
    const result = await api('revoke_prepare', { id: attempt.id }, attempt.token);
    if (revokeAttempt !== attempt || !revokeDialog.open) return;
    revokeSend.disabled = false;
    if (!result.ok) {
      revokeStatus.textContent = messages[result.error] || '暂时无法发送验证邮件。';
      return;
    }
    if (result.verified) {
      revokeSubmit.disabled = false;
      get('revoke-form').requestSubmit();
      return;
    }
    revokeCode.required = true;
    revokeCode.hidden = false;
    get('revoke-form').querySelector('label').hidden = false;
    revokeSend.textContent = '重新发送';
    revokeSubmit.hidden = false;
    revokeSubmit.disabled = false;
    revokeStatus.textContent = '验证码已发送，请查收邮件。';
    revokeCode.focus();
  };
  get('revoke-form').onsubmit = async event => {
    event.preventDefault();
    const attempt = revokeAttempt;
    if (!attempt || revokeSubmit.disabled || attempt.token !== localStorage.getItem(keys.token)) return;
    revokeSubmit.disabled = true;
    revokeSend.disabled = true;
    revokeCancel.disabled = true;
    revokeStatus.textContent = '正在验证并下线设备…';
    const result = await api('revoke', { id: attempt.id, code: revokeCode.value }, attempt.token);
    revokeCancel.disabled = false;
    if (revokeAttempt !== attempt || !revokeDialog.open) return;
    if (!result.ok) {
      revokeStatus.textContent = messages[result.error] || '下线失败，请稍后重试。';
      revokeSubmit.disabled = false;
      revokeSend.disabled = false;
      return;
    }
    revokeDialog.close();
    output.textContent = '设备已下线。';
    await loadDevices();
  };

  function workspaceUrl(value) {
    try {
      const url = new URL(value);
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search) return null;
      if (url.pathname === '/' && !url.hash) return url;
      if (url.pathname === '/enroll' && /^#(?:device=[\w.-]+|code=[\w.-]+(?:&quick=1)?)$/.test(url.hash)) return url;
      if (url.pathname === '/join' && /^#(?:invite|key)=[\w.-]+$/.test(url.hash)) return url;
    } catch (_) { /* Treat malformed input as an invalid link. */ }
    return null;
  }

  function savedOrigins() {
    let origins;
    try { origins = JSON.parse(localStorage.getItem(keys.recent)); } catch (_) { origins = []; }
    const all = [localStorage.getItem(keys.workspace), ...(Array.isArray(origins) ? origins : [])];
    return [...new Set(all.filter(item => typeof item === 'string' && workspaceUrl(item)?.origin === item))].slice(0, 16);
  }

  function saveOrigins(origins) {
    if (!token || token !== localStorage.getItem(keys.token)) return;
    if (origins.length) localStorage.setItem(keys.workspace, origins[0]);
    else localStorage.removeItem(keys.workspace);
    localStorage.setItem(keys.recent, JSON.stringify(origins.slice(0, 16)));
  }

  function showWorkspace() {
    const origins = savedOrigins();
    const saved = workspaceUrl(origins[0]);
    const history = get('workspace-history');
    history.replaceChildren();
    get('recent-workspaces').hidden = !saved;
    for (const origin of origins) {
      const row = document.createElement('li');
      const link = document.createElement('a');
      link.href = origin;
      link.rel = 'noreferrer';
      link.textContent = origin;
      link.onclick = () => saveOrigins([origin, ...savedOrigins().filter(item => item !== origin)]);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '移除';
      remove.setAttribute('aria-label', '移除 ' + origin);
      remove.onclick = () => {
        saveOrigins(savedOrigins().filter(item => item !== origin));
        showWorkspace();
      };
      row.append(link, remove);
      history.append(row);
    }
    workspace.hidden = !saved;
    if (saved) workspace.href = saved.href;
    else workspace.removeAttribute('href');
    get('workspace-link-summary').textContent = saved ? '使用其他连接链接' : '使用连接链接';
    accountRooms.hidden = false;
  }

  workspaceInput.oninput = () => workspaceInput.setCustomValidity('');
  get('workspace-link-form').onsubmit = event => {
    event.preventDefault();
    if (accountRooms.hidden) return;
    const target = workspaceUrl(workspaceInput.value.trim());
    if (!target) {
      workspaceInput.setCustomValidity('请粘贴 AnY 主机连接链接、主机地址或会议室邀请。');
      workspaceInput.reportValidity();
      return;
    }
    if (target.pathname !== '/join') saveOrigins([target.origin, ...savedOrigins().filter(item => item !== target.origin)]);
    workspaceInput.value = '';
    location.assign(target.href);
  };

  function clearSession() {
    if (token === localStorage.getItem(keys.token)) {
      localStorage.removeItem(keys.token);
      localStorage.removeItem(keys.workspace);
      localStorage.removeItem(keys.recent);
    }
    token = '';
    hideSession();
  }

  function hideSession() {
    if (revokeDialog.open) revokeDialog.close();
    sessionActions.hidden = true;
    accountRooms.hidden = true;
    workspaceInput.value = '';
    get('workspace-history').replaceChildren();
    workspace.removeAttribute('href');
    accountDevices.hidden = true;
    list.replaceChildren();
    cloudHostsList.replaceChildren();
    hostsStatus.textContent = '';
  }

  async function finish(result) {
    if (!result.token) return showError(result.error);
    localStorage.removeItem(keys.workspace);
    localStorage.removeItem(keys.recent);
    localStorage.setItem(keys.token, result.token);
    token = result.token;
    const paired = Boolean(pairing);
    sessionStorage.removeItem(keys.pairing);
    pairing = '';
    signIn.hidden = true;
    sessionActions.hidden = false;
    showWorkspace();
    accountDevices.hidden = false;
    output.textContent = paired ? '此设备已添加。回到电脑可刷新设备列表。' : '此设备已登录 AnY 云账号。';
    await Promise.all([loadDevices(), loadHosts()]);
  }

  function enrollment() {
    name.setCustomValidity(name.value.trim() ? '' : '请输入设备名称。');
    if (!name.reportValidity() || !agreed.reportValidity()) return null;
    return { consent, pairing, installation, name: name.value.trim() };
  }

  async function run(task) {
    methods.disabled = true;
    logout.disabled = true;
    switchAccount.disabled = true;
    refresh.disabled = true;
    try { await task(); }
    catch (_) { output.textContent = '无法保存登录状态。请在允许网站存储数据的浏览器中重试。'; }
    finally { methods.disabled = false; logout.disabled = false; switchAccount.disabled = false; refresh.disabled = false; }
  }

  const hex = bytes => Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  for (const button of document.querySelectorAll('[data-provider]')) {
    button.onclick = () => {
      const data = enrollment();
      if (!data) return;
      void run(async () => {
        const verifier = hex(crypto.getRandomValues(new Uint8Array(32)));
        const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
        const challenge = btoa(String.fromCharCode(...new Uint8Array(digest)))
          .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
        const result = await api('oauth_start', {
          pairing, consent, provider: button.dataset.provider,
          redirect_to: location.origin + location.pathname, code_challenge: challenge,
        });
        if (!result.authorize) return showError(result.error);
        sessionStorage.setItem(keys.oauth, JSON.stringify({ verifier, name: data.name, pairing }));
        location.assign(result.authorize);
      });
    };
  }

  get('send-code').onclick = () => {
    const data = enrollment();
    if (!data || !email.reportValidity()) return;
    void run(async () => {
      const result = await api('email_send', { consent, pairing, email: email.value });
      if (result.ok) {
        output.textContent = '验证码已发送，请查收邮件。';
        get('code').focus();
      } else showError(result.error);
    });
  };
  get('email-form').onsubmit = event => {
    event.preventDefault();
    const data = enrollment();
    if (!data) return;
    void run(async () => finish(await api('email_verify', {
      ...data, email: email.value, code: get('code').value,
    })));
  };

  refresh.onclick = () => void run(loadDevices);
  refreshHosts.onclick = () => void loadHosts();
  async function leaveAccount(switching) {
    const result = await api('logout', {}, token);
    if (!result.ok && result.error !== 'signed_out') return showError(result.error);
    clearSession();
    await check();
    if (!signIn.hidden && !pairing) {
      output.textContent = switching ? '请选择要登录的账号。' : '已退出此设备的云账号。';
    }
  }
  logout.onclick = () => void run(() => leaveAccount(false));
  switchAccount.onclick = () => void run(() => leaveAccount(true));

  window.addEventListener('storage', event => {
    if (event.key !== keys.token && event.key !== null) return;
    if ((event.newValue || '') === (token || '')) return;
    hideSession();
    location.reload();
  });

  function startCliLogin() {
    get('account-intro').textContent = '授权 AnY 命令行登录';
    output.textContent = '请输入自己终端显示的设备码。';
    const form = get('cli-form');
    const confirm = get('cli-confirm');
    const submit = form.querySelector('button');
    get('cli-login').hidden = false;
    get('cli-back').onclick = () => {
      confirm.hidden = true;
      form.hidden = false;
      get('cli-code').focus();
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const user_code = get('cli-code').value.toUpperCase().replace(/[-\s]/g, '');
      if (!/^[0-9A-F]{12}$/.test(user_code)) {
        output.textContent = '请核对 12 位设备码。';
        return;
      }
      submit.disabled = true;
      const device = await api('cli_check', { user_code });
      submit.disabled = false;
      if (!device.challenge) {
        output.textContent = messages[device.error] || '设备码无效或已过期，请在终端重新登录。';
        return;
      }
      form.hidden = true;
      confirm.hidden = false;
      output.textContent = '请核对设备名称和登录方式。';
      get('cli-device').textContent = device.name + ' · ' +
        ({ google: 'Google', azure: 'Microsoft', github: 'GitHub' })[device.provider];
      get('cli-authorize').onclick = () => run(async () => {
        const auth = await api('oauth_start', {
          provider: device.provider, code_challenge: device.challenge,
          consent, redirect_to: location.origin + location.pathname,
        });
        if (!auth.authorize) return showError(auth.error);
        sessionStorage.setItem('any-cli-approval', user_code);
        location.assign(auth.authorize);
      });
    };
  }

  void run(async () => {
    const pending = sessionStorage.getItem('any-cli-approval');
    sessionStorage.removeItem('any-cli-approval');
    if (cliLogin) return startCliLogin();
    if (pending && (callback.has('code') || callback.has('error'))) {
      get('account-intro').textContent = 'AnY 命令行登录';
      const result = callback.has('code') && await api('cli_complete', {
        user_code: pending, code: callback.get('code'),
      });
      output.textContent = result?.ok ? '已提交授权，请回到终端查看登录结果。' : '授权未完成，请在终端重新登录。';
      return;
    }
    installation = localStorage.getItem(keys.installation) || crypto.randomUUID();
    localStorage.setItem(keys.installation, installation);
    token = localStorage.getItem(keys.token);
    if (pairingFromLink) sessionStorage.setItem(keys.pairing, pairingFromLink);
    pairing = sessionStorage.getItem(keys.pairing) || '';
    if (pairing) get('account-intro').textContent = '请登录与电脑相同的 AnY 账号。';
    const attempt = JSON.parse(sessionStorage.getItem(keys.oauth) || 'null');
    sessionStorage.removeItem(keys.oauth);
    const hasCallback = (callback.has('code') || callback.has('error')) && attempt?.pairing === pairing;
    if (token && !hasCallback) {
      const result = await api('session', {}, token);
      if (result.error !== 'signed_out') {
        sessionActions.hidden = false;
        if (result.ok && pairing) {
          output.textContent = '当前浏览器已有账号登录。切换账号后可继续扫码。';
          return;
        }
        if (result.ok) {
          output.textContent = '此设备已登录 AnY 云账号。';
          showWorkspace();
          accountDevices.hidden = false;
          await Promise.all([loadDevices(), loadHosts()]);
        } else showError(result.error);
        return;
      }
      clearSession();
    }
    if (hasCallback) {
      name.value = attempt.name;
      agreed.checked = true;
      if (callback.has('code')) {
        const result = await api('oauth_exchange', {
          pairing, consent, installation, name: attempt.name,
          verifier: attempt.verifier, code: callback.get('code'),
        });
        signIn.hidden = false;
        return finish(result);
      }
      await check();
      if (!signIn.hidden) output.textContent = '登录授权未完成，请重新选择登录方式。';
      return;
    }
    await check();
  });
})();
