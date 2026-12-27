(() => {
  const endpoint = document.querySelector('meta[name="any-cloud-endpoint"]').content;
  const i18n = window.AnYI18n || {
    isEn: () => false,
    onChange: () => () => {},
  };
  const isEn = () => i18n.isEn();
  const tr = (zh, en) => (isEn() ? en : zh);

  let consent = '2026-12-relay';
  const keys = {
    pairing: 'any-pairing-code', oauth: 'any-pairing-oauth',
    token: 'any-mobile-session', installation: 'any-mobile-installation',
    workspace: 'any-mobile-workspace-origin', recent: 'any-mobile-recent-hosts',
  };
  const messagesByLang = {
    'zh-CN': {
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
    },
    en: {
      pair_expired: 'Pairing code expired or already used. Generate a new code on your computer and scan again.',
      pair_account_mismatch: 'This account does not match the account on your computer. Sign in with the same account.',
      pair_same_device: 'Please open this link on a different device.',
      device_limit: 'Maximum signed-in devices reached. Remove a device from your computer first.',
      invalid_code: 'Verification code is invalid or expired. Check and try again.',
      invalid_callback: 'Sign-in authorization expired. Please choose a sign-in method again.',
      email_failed: 'Verification code could not be sent. Check your email address and try again.',
      auth_wait: 'Too many requests. Please try again shortly.',
      channel_unavailable: 'Device pairing is currently unavailable. Please try again later.',
      cloud_unavailable: 'Unable to reach AnY right now. Check your connection and try again.',
      reauth_required: 'Please request an account email verification code first.',
      reauth_unavailable: 'Email verification is unavailable for this account; device was not removed.',
      device_unavailable: 'That device is already signed out or no longer in the list.',
      signed_out: 'This device has been signed out of the cloud account. Please sign in again.',
    },
  };
  const msg = code => (messagesByLang[isEn() ? 'en' : 'zh-CN'][code] || '');

  const get = id => document.getElementById(id);
  const output = get('status');
  const intro = get('account-intro');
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

  // Track dynamic renderers so live EN / 中文 toggles refresh rendered UI immediately.
  let renderOutputFn = null;
  let renderIntroFn = null;
  let lastHostsResult = null;
  let lastDevicesResult = null;
  function setStatus(fn) {
    renderOutputFn = fn;
    output.textContent = fn();
  }
  function setIntro(fn) {
    renderIntroFn = fn;
    intro.textContent = fn();
  }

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
    setStatus(() => msg(error) || tr('无法完成登录，请核对资料后再试。', 'Could not complete sign-in. Check your details and try again.'));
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
    setStatus(() => signIn.hidden
      ? msg('channel_unavailable')
      : pairing
        ? tr('配对码有效，请选择登录方式。', 'Pairing code verified. Choose a sign-in method.')
        : tr('请选择登录方式。', 'Choose a sign-in method.'));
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
  let activeMobileWs = null, mobileGeneration = 0, mobilePollTimer;
  const mobileDrafts = new Map();
  const currentMobile = state => state && activeMobileWs === state && state.generation === mobileGeneration
    && state.account === token && token === localStorage.getItem(keys.token);

  async function hostWsJson(base, path, { method = 'GET', body = null, wsToken = '', signal } = {}) {
    const headers = { Accept: 'application/json' };
    if (wsToken) headers['X-AnY-Workspace-Token'] = wsToken;
    if (body !== null) headers['Content-Type'] = 'application/json';
    const resp = await fetch(base.replace(/\/$/, '') + path, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      signal: signal && AbortSignal.any ? AbortSignal.any([signal, AbortSignal.timeout(12000)]) : AbortSignal.timeout(12000),
    });
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok, status: resp.status, data };
  }

  function closeMobileWs() {
    mobileGeneration++;
    clearInterval(mobilePollTimer);
    activeMobileWs?.controller?.abort();
    if (wsInput) wsInput.value = '';
    if (wsForm) wsForm.hidden = true;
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
    closeMobileWs();
    const generation = mobileGeneration, account = token;
    const selected = () => generation === mobileGeneration && account === token && account === localStorage.getItem(keys.token);
    if (wsViewer) wsViewer.hidden = false;
    if (wsTitle) wsTitle.textContent = String(host.label || tr('AnY 主机', 'AnY Host'));
    if (wsStatus) wsStatus.textContent = tr('正在建立临时会话…', 'Starting temporary session…');
    const issued = await api('workspace_access_issue', { host_id: host.host_id }, token);
    if (!selected()) return;
    const target = workspaceUrl(issued.route_url || host.route_url);
    if (!issued.ok || !issued.ticket || !target || target.protocol !== 'https:' || target.href !== target.origin + '/') {
      if (wsStatus) wsStatus.textContent = msg(issued.error) || tr('无法签发临时访问票据。', 'Could not issue a temporary access ticket.');
      return;
    }
    try {
      const redeemed = await hostWsJson(target.origin, '/api/workspace/session', { method: 'POST', body: { ticket: issued.ticket } });
      if (!selected() || (redeemed.data.host_id && redeemed.data.host_id !== host.host_id)) {
        if (redeemed.data.token) void hostWsJson(target.origin, '/api/workspace/session/logout', {
          method: 'POST', body: {}, wsToken: redeemed.data.token,
        }).catch(() => {});
        return;
      }
      if (!redeemed.ok || !redeemed.data?.token) {
        if (wsStatus) wsStatus.textContent = tr('主机拒绝了临时会话请求。', 'Host rejected the temporary session request.');
        return;
      }
      const rawScope = redeemed.data.scope;
      const scopeObj = typeof rawScope === 'object' && rawScope ? rawScope : {
        sharing_mode: String(rawScope || 'view_only'),
        allow_ai: Boolean(redeemed.data.allow_ai),
        allow_create: Boolean(redeemed.data.allow_create),
      };
      activeMobileWs = {
        host, generation, account, base: target.origin, wsToken: redeemed.data.token, scope: scopeObj,
        renewAt: Date.now() + 40000,
      };
      const cat = await hostWsJson(target.origin, '/api/workspace/rooms?limit=100', { wsToken: activeMobileWs.wsToken });
      if (!selected()) return;
      if (!cat.ok || cat.data.host_id !== host.host_id) {
        if (wsStatus) wsStatus.textContent = tr('读取会话列表失败。', 'Failed to load room list.');
        return;
      }
      const rooms = (cat.data.rooms || []).map(r => ({ ...r, id: r.id || r.room_id, project: r.project ?? r.project_id ?? '' }));
      const projMap = new Map((cat.data.projects || []).map(p => [p.id || p.project_id, p.name || p.id || p.project_id]));
      wsRoomsEl.replaceChildren();
      if (!rooms.length) {
        if (wsStatus) wsStatus.textContent = tr('这台主机暂无可见会话。', 'No visible rooms on this host yet.');
        return;
      }
      if (wsStatus) {
        wsStatus.textContent = activeMobileWs.scope.sharing_mode === 'view_post'
          ? tr('可查看并发言', 'View & post')
          : tr('仅查看历史', 'View history only');
      }
      for (const r of rooms) {
        const li = document.createElement('li');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = (projMap.get(r.project) ? projMap.get(r.project) + ' / ' : '') + (r.title || r.id);
        btn.onclick = () => { if (selected()) void openMobileRoom(r); };
        li.append(btn);
        wsRoomsEl.append(li);
      }
    } catch (_) {
      if (selected() && wsStatus) wsStatus.textContent = tr('无法连接主机，请确认电脑在线并已开启云中继。', 'Unable to reach host. Make sure your computer is online with Cloud Relay enabled.');
    }
  }

  function appendMobileMessages(rows, prepend = false) {
    const build = m => {
      const li = document.createElement('li');
      li.dataset.message = m.id;
      const src = m.source_device?.label
        ? tr('（来自 ' + m.source_device.label + '）', ' (from ' + m.source_device.label + ')')
        : '';
      li.textContent = `${m.speaker || ''}${src} [${m.time || ''}]: ${m.text || ''}`;
      return li;
    };
    rows = rows.filter(m => Number.isSafeInteger(m.id) && !wsMessagesEl.querySelector('[data-message="' + m.id + '"]'));
    if (prepend) {
      const frag = document.createDocumentFragment();
      rows.forEach(m => frag.append(build(m)));
      wsMessagesEl.prepend(frag);
    } else {
      rows.forEach(m => wsMessagesEl.append(build(m)));
    }
  }

  function openMobileRoom(room) {
    if (!currentMobile(activeMobileWs)) return;
    clearInterval(mobilePollTimer);
    activeMobileWs.controller?.abort();
    const key = JSON.stringify([activeMobileWs.host.host_id, room.id]);
    const draft = mobileDrafts.get(key) || { text: '' };
    mobileDrafts.set(key, draft);
    const state = activeMobileWs = {
      ...activeMobileWs, controller: new AbortController(), room, draft, cursor: null,
      earliest: null, reading: false, canPost: false, revoked: false, sending: false,
    };
    wsInput.value = draft.text;
    wsForm.hidden = true;
    wsMoreBtn.hidden = true;
    wsMessagesEl.replaceChildren();
    wsChat.hidden = false;
    wsStatus.textContent = tr('正在加载「' + room.title + '」…', 'Opening “' + room.title + '”…');
    mobilePollTimer = setInterval(() => {
      if (!document.hidden && currentMobile(state)) void readMobileRoom(state);
    }, 2500);
    void readMobileRoom(state);
  }

  function mobileFailure(state, revoked) {
    if (!currentMobile(state)) return;
    state.canPost = false;
    wsForm.hidden = true;
    wsMoreBtn.hidden = true;
    if (revoked) {
      state.revoked = true;
      clearInterval(mobilePollTimer);
      wsMessagesEl.replaceChildren();
      wsRoomsEl.replaceChildren();
      wsInput.value = '';
    }
    wsStatus.textContent = revoked
      ? tr('访问已失效，请返回主机列表重新连接。', 'Access expired. Return to the hosts list to reconnect.')
      : tr('暂时无法连接主机，将自动重试。', 'Host unavailable. Retrying automatically.');
  }

  async function readMobileRoom(state, older = false) {
    if (!currentMobile(state) || !state.room || state.reading || state.revoked) return;
    state.reading = true;
    const options = { wsToken: state.wsToken, signal: state.controller.signal };
    try {
      if (Date.now() >= state.renewAt) {
        const lease = await hostWsJson(state.base, '/api/workspace/session/renew', { ...options, method: 'POST', body: {} });
        if (!currentMobile(state)) return;
        if (!lease.ok) return mobileFailure(state, [401,403,404].includes(lease.status));
        state.renewAt = Date.now() + 40000;
      }
      const params = new URLSearchParams({ limit: '50' });
      if (older && state.earliest !== null) params.set('before', state.earliest);
      else if (state.cursor !== null) params.set('since', state.cursor);
      const path = '/api/workspace/rooms/' + encodeURIComponent(state.room.id) + '/messages?' + params;
      const res = await hostWsJson(state.base, path, options);
      if (!currentMobile(state) || state.revoked) return;
      if (!res.ok) return mobileFailure(state, [401,403,404].includes(res.status));
      const data = res.data;
      if (state.host.host_id !== data.host_id || state.room.id !== data.room_id || !data.capabilities?.read) return mobileFailure(state, true);
      const msgs = data.messages || [];
      if (older || state.earliest === null) {
        if (msgs.length) state.earliest = Number(msgs[0].id);
        wsMoreBtn.hidden = !(data.has_more && state.earliest > 0);
      }
      if (!older) state.cursor = msgs.length ? Number(msgs[msgs.length - 1].id) + 1 : Number(data.next || 0);
      appendMobileMessages(msgs, older);
      for (const id of data.recalled || []) {
        if (Number.isSafeInteger(id)) wsMessagesEl.querySelector('[data-message="' + id + '"]')?.remove();
      }
      state.mode = data.mode;
      state.previewRev = data.preview_rev;
      state.canPost = Boolean(data.capabilities.post && !data.archived);
      wsForm.hidden = !state.canPost;
      wsSendBtn.disabled = state.sending || !state.canPost;
      wsStatus.textContent = (data.title || state.room.title) + (state.canPost ? tr(' · 可发言', ' · Can post') : tr(' · 只读', ' · Read-only'));
      if (params.has('since') && data.has_more && msgs.length) setTimeout(() => void readMobileRoom(state), 0);
    } catch (_) { mobileFailure(state, false); }
    finally { state.reading = false; }
  }

  if (wsMoreBtn) wsMoreBtn.onclick = () => readMobileRoom(activeMobileWs, true);
  if (wsInput) wsInput.oninput = () => {
    if (currentMobile(activeMobileWs) && activeMobileWs.canPost) activeMobileWs.draft.text = wsInput.value;
  };
  if (wsForm) wsForm.onsubmit = async event => {
    event.preventDefault();
    const state = activeMobileWs;
    if (!currentMobile(state) || !state.canPost || state.sending || state.revoked) return;
    const original = wsInput.value, text = original.trim();
    if (!text) return;
    const { draft, room } = state;
    if (draft.pendingText !== text) {
      draft.requestId = 'wsmsg_' + crypto.randomUUID();
      draft.pendingText = text;
    }
    state.sending = wsSendBtn.disabled = true;
    try {
      const res = await hostWsJson(state.base, '/api/workspace/rooms/' + encodeURIComponent(room.id) + '/send', {
        method: 'POST', body: { text, request_id: draft.requestId, expected_mode: state.mode, preview_rev: state.previewRev },
        wsToken: state.wsToken,
      });
      if (!currentMobile(state) || state.revoked) return;
      if ([401,403,404].includes(res.status)) return mobileFailure(state, true);
      if (!res.ok || state.host.host_id !== res.data.host_id || room.id !== res.data.room_id) {
        wsStatus.textContent = tr('发送未确认，请核对记录后重试。', 'Delivery unconfirmed. Check the history before retrying.');
        return;
      }
      draft.pendingText = '';
      if (wsInput.value === original) wsInput.value = draft.text = '';
      await readMobileRoom(state);
    } catch (_) {
      if (currentMobile(state)) wsStatus.textContent = tr('网络波动，请核对记录后重试。', 'Connection interrupted. Check the history before retrying.');
    } finally {
      if (currentMobile(state)) { state.sending = false; wsSendBtn.disabled = !state.canPost; }
    }
  };

  if (trustCancel) trustCancel.onclick = () => trustDialog.close();
  if (trustSendBtn) trustSendBtn.onclick = async () => {
    if (!trustHost) return;
    trustSendBtn.disabled = true;
    trustStatus.textContent = tr('正在发送验证邮件…', 'Sending verification email…');
    const res = await api('workspace_trust_send', { host_id: trustHost.host_id }, token);
    trustSendBtn.disabled = false;
    if (res.trusted) { trustDialog.close(); await loadHosts(); return; }
    trustStatus.textContent = res.ok
      ? tr('验证码已发送，请查收邮箱。', 'Verification code sent. Check your inbox.')
      : (msg(res.error) || tr('发送失败。', 'Failed to send code.'));
  };
  if (get('trust-form')) get('trust-form').onsubmit = async event => {
    event.preventDefault();
    if (!trustHost) return;
    const code = trustCode.value.trim();
    if (!code) { trustStatus.textContent = tr('请输入验证码。', 'Please enter the verification code.'); return; }
    trustSubmit.disabled = true;
    const res = await api('workspace_trust_verify', { host_id: trustHost.host_id, code }, token);
    trustSubmit.disabled = false;
    if (!res.ok) { trustStatus.textContent = msg(res.error) || tr('验证失败。', 'Verification failed.'); return; }
    trustDialog.close();
    await loadHosts();
  };

  function renderHosts(result) {
    cloudHostsList.replaceChildren();
    let online = false;
    const deviceTrusted = Boolean(result.trusted);
    for (const host of result.hosts) {
      if (host.current) continue;
      online ||= Boolean(host.online);
      const item = document.createElement('li');
      const meta = document.createElement('div');
      meta.className = 'host-meta';
      const title = document.createElement('strong');
      title.textContent = String(host.label || tr('AnY 主机', 'AnY Host'));
      const state = document.createElement('span');
      const cloudSt = String(host.status || '').toUpperCase();
      const tooOld = Boolean(host.client_too_old || host.error_code === 'CLIENT_TOO_OLD' || cloudSt === 'CLIENT_TOO_OLD');
      const isTrusted = Boolean('trusted' in host ? host.trusted : (deviceTrusted || cloudSt === 'AUTHORIZED'));
      const sharing = String(host.sharing_mode || 'local_only');
      state.className = host.online ? 'host-badge is-online' : 'host-badge';
      state.textContent = tooOld ? tr('电脑端需更新', 'Update desktop app')
        : !host.online ? tr('离线', 'Offline')
        : sharing === 'local_only' ? tr('在线 · 未开启共享', 'Online · Sharing off')
        : !isTrusted ? tr('在线 · 需验证信任', 'Online · Verify trust')
        : (sharing === 'view_post' ? tr('在线 · 可发言', 'Online · Can post') : tr('在线 · 仅查看', 'Online · View only'));
      meta.append(title, state);
      item.append(meta);
      if (host.online && !tooOld && sharing !== 'local_only') {
        if (!isTrusted) {
          const trustBtn = document.createElement('button');
          trustBtn.type = 'button';
          trustBtn.className = 'primary';
          trustBtn.textContent = tr('验证信任', 'Verify trust');
          trustBtn.onclick = () => {
            trustHost = host;
            if (trustTarget) trustTarget.textContent = String(host.label || host.host_id);
            if (trustCode) trustCode.value = '';
            if (trustStatus) trustStatus.textContent = '';
            trustDialog?.showModal();
          };
          item.append(trustBtn);
        } else if (host.host_id) {
          const browseBtn = document.createElement('button');
          browseBtn.type = 'button';
          browseBtn.className = 'primary';
          browseBtn.textContent = tr('查看会话', 'View rooms');
          browseBtn.onclick = () => void openMobileWorkspaceHost(host);
          item.append(browseBtn);
        }
      }
      cloudHostsList.append(item);
    }
    hostsStatus.textContent = online
      ? tr('选择在线主机查看同账号会话；未开启共享的主机需先在电脑端开启共享。', 'Select an online host to browse rooms; enable sharing on desktop for hosts with sharing off.')
      : cloudHostsList.childElementCount
        ? tr('主机当前离线。请打开主机上的 AnY，然后重新查找。', 'Hosts are currently offline. Launch AnY on your computer, then refresh.')
        : tr('暂无通过云中继连接的主机。请确认电脑端登录了同一账号并已开启云中继。', 'No Cloud Relay hosts found yet. Sign into the same account on desktop and enable Cloud Relay.');
  }

  async function loadHosts() {
    if (!token || refreshHosts.disabled) return;
    const requestedToken = token;
    refreshHosts.disabled = true;
    hostsStatus.textContent = tr('正在查找同账号的主机…', 'Searching for hosts on this account…');
    let result;
    try {
      result = await api('workspace_hosts', {}, requestedToken);
      if (result.error === 'invalid_action') result = await api('hosts', {}, requestedToken);
    }
    finally { refreshHosts.disabled = false; }
    if (requestedToken !== localStorage.getItem(keys.token)) return;
    if (result.error === 'signed_out') return;
    if (!Array.isArray(result.hosts)) {
      lastHostsResult = null;
      hostsStatus.textContent = tr('暂时无法查询主机，请检查网络后重新查找。', 'Unable to query hosts right now. Check your network and try again.');
      return;
    }
    lastHostsResult = result;
    renderHosts(result);
  }

  function renderDevices(devices) {
    list.replaceChildren();
    for (const device of devices) {
      const item = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = device.name + (device.current ? tr('（当前设备）', ' (This device)') : '');
      item.append(label);
      if (!device.current) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = tr('下线', 'Sign out');
        button.setAttribute('aria-label', tr('下线 ', 'Sign out ') + device.name);
        button.onclick = () => {
          revokeAttempt = { id: device.id, token };
          get('revoke-target').textContent = device.name;
          revokeStatus.textContent = '';
          revokeCode.value = '';
          revokeCode.hidden = true;
          revokeCode.required = false;
          get('revoke-form').querySelector('label').hidden = true;
          revokeSubmit.hidden = true;
          revokeSend.textContent = tr('确认下线', 'Confirm sign-out');
          revokeSend.disabled = false;
          revokeSubmit.disabled = true;
          revokeDialog.showModal();
        };
        item.append(button);
      }
      list.append(item);
    }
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
    lastDevicesResult = result.devices;
    renderDevices(result.devices);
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
    revokeStatus.textContent = tr('正在检查验证状态…', 'Checking verification status…');
    const result = await api('revoke_prepare', { id: attempt.id }, attempt.token);
    if (revokeAttempt !== attempt || !revokeDialog.open) return;
    revokeSend.disabled = false;
    if (!result.ok) {
      revokeStatus.textContent = msg(result.error) || tr('暂时无法发送验证邮件。', 'Could not send verification email right now.');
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
    revokeSend.textContent = tr('重新发送', 'Resend');
    revokeSubmit.hidden = false;
    revokeSubmit.disabled = false;
    revokeStatus.textContent = tr('验证码已发送，请查收邮件。', 'Verification code sent. Check your inbox.');
    revokeCode.focus();
  };
  get('revoke-form').onsubmit = async event => {
    event.preventDefault();
    const attempt = revokeAttempt;
    if (!attempt || revokeSubmit.disabled || attempt.token !== localStorage.getItem(keys.token)) return;
    revokeSubmit.disabled = true;
    revokeSend.disabled = true;
    revokeCancel.disabled = true;
    revokeStatus.textContent = tr('正在验证并下线设备…', 'Verifying and signing out device…');
    const result = await api('revoke', { id: attempt.id, code: revokeCode.value }, attempt.token);
    revokeCancel.disabled = false;
    if (revokeAttempt !== attempt || !revokeDialog.open) return;
    if (!result.ok) {
      revokeStatus.textContent = msg(result.error) || tr('下线失败，请稍后重试。', 'Could not sign out device. Please try again later.');
      revokeSubmit.disabled = false;
      revokeSend.disabled = false;
      return;
    }
    revokeDialog.close();
    setStatus(() => tr('设备已下线。', 'Device signed out.'));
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
      remove.textContent = tr('移除', 'Remove');
      remove.setAttribute('aria-label', tr('移除 ', 'Remove ') + origin);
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
    get('workspace-link-summary').textContent = saved
      ? tr('使用其他连接链接', 'Use another connection link')
      : tr('使用连接链接', 'Use a connection link');
    accountRooms.hidden = false;
  }

  workspaceInput.oninput = () => workspaceInput.setCustomValidity('');
  get('workspace-link-form').onsubmit = event => {
    event.preventDefault();
    if (accountRooms.hidden) return;
    const target = workspaceUrl(workspaceInput.value.trim());
    if (!target) {
      workspaceInput.setCustomValidity(tr('请粘贴 AnY 主机连接链接、主机地址或会议室邀请。', 'Please paste an AnY host connection link, host URL, or room invite.'));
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
    lastHostsResult = null;
    lastDevicesResult = null;
    hideSession();
  }

  function hideSession() {
    closeMobileWs();
    mobileDrafts.clear();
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
    setStatus(() => paired
      ? tr('此设备已添加。回到电脑可刷新设备列表。', 'Device added. Return to your computer to refresh the device list.')
      : tr('此设备已登录 AnY 云账号。', 'Signed in to AnY Cloud on this device.'));
    await Promise.all([loadDevices(), loadHosts()]);
  }

  function enrollment() {
    name.setCustomValidity(name.value.trim() ? '' : tr('请输入设备名称。', 'Please enter a device name.'));
    if (!name.reportValidity() || !agreed.reportValidity()) return null;
    return { consent, pairing, installation, name: name.value.trim() };
  }

  async function run(task) {
    methods.disabled = true;
    logout.disabled = true;
    switchAccount.disabled = true;
    refresh.disabled = true;
    try { await task(); }
    catch (_) { setStatus(() => tr('无法保存登录状态。请在允许网站存储数据的浏览器中重试。', 'Unable to save session state. Try again in a browser that allows site storage.')); }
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
        setStatus(() => tr('验证码已发送，请查收邮件。', 'Verification code sent. Check your inbox.'));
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
      setStatus(() => switching
        ? tr('请选择要登录的账号。', 'Choose an account to sign in.')
        : tr('已退出此设备的云账号。', 'Signed out of AnY Cloud on this device.'));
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
    setIntro(() => tr('授权 AnY 命令行登录', 'Authorize AnY CLI sign-in'));
    setStatus(() => tr('请输入自己终端显示的设备码。', 'Enter the device code shown in your terminal.'));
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
        setStatus(() => tr('请核对 12 位设备码。', 'Please check the 12-character device code.'));
        return;
      }
      submit.disabled = true;
      const device = await api('cli_check', { user_code });
      submit.disabled = false;
      if (!device.challenge) {
        setStatus(() => msg(device.error) || tr('设备码无效或已过期，请在终端重新登录。', 'Device code is invalid or expired. Start sign-in again in your terminal.'));
        return;
      }
      form.hidden = true;
      confirm.hidden = false;
      setStatus(() => tr('请核对设备名称和登录方式。', 'Verify the device name and sign-in provider.'));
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

  i18n.onChange(() => {
    if (renderIntroFn) intro.textContent = renderIntroFn();
    if (renderOutputFn) output.textContent = renderOutputFn();
    if (!accountRooms.hidden) showWorkspace();
    if (lastHostsResult) renderHosts(lastHostsResult);
    if (lastDevicesResult) renderDevices(lastDevicesResult);
  });

  void run(async () => {
    const pending = sessionStorage.getItem('any-cli-approval');
    sessionStorage.removeItem('any-cli-approval');
    if (cliLogin) return startCliLogin();
    if (pending && (callback.has('code') || callback.has('error'))) {
      setIntro(() => tr('AnY 命令行登录', 'AnY CLI sign-in'));
      const result = callback.has('code') && await api('cli_complete', {
        user_code: pending, code: callback.get('code'),
      });
      setStatus(() => result?.ok
        ? tr('已提交授权，请回到终端查看登录结果。', 'Authorization submitted. Return to your terminal to finish sign-in.')
        : tr('授权未完成，请在终端重新登录。', 'Authorization did not complete. Start sign-in again in your terminal.'));
      return;
    }
    installation = localStorage.getItem(keys.installation) || crypto.randomUUID();
    localStorage.setItem(keys.installation, installation);
    token = localStorage.getItem(keys.token);
    if (pairingFromLink) sessionStorage.setItem(keys.pairing, pairingFromLink);
    pairing = sessionStorage.getItem(keys.pairing) || '';
    if (pairing) setIntro(() => tr('请登录与电脑相同的 AnY 账号。', 'Sign in with the same AnY account used on your computer.'));
    const attempt = JSON.parse(sessionStorage.getItem(keys.oauth) || 'null');
    sessionStorage.removeItem(keys.oauth);
    const hasCallback = (callback.has('code') || callback.has('error')) && attempt?.pairing === pairing;
    if (token && !hasCallback) {
      const result = await api('session', {}, token);
      if (result.error !== 'signed_out') {
        sessionActions.hidden = false;
        if (result.ok && pairing) {
          setStatus(() => tr('当前浏览器已有账号登录。切换账号后可继续扫码。', 'This browser is already signed in. Switch accounts to continue scanning.'));
          return;
        }
        if (result.ok) {
          setStatus(() => tr('此设备已登录 AnY 云账号。', 'Signed in to AnY Cloud on this device.'));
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
      if (!signIn.hidden) setStatus(() => tr('登录授权未完成，请重新选择登录方式。', 'Sign-in authorization did not complete. Please choose a sign-in method again.'));
      return;
    }
    await check();
  });
})();
