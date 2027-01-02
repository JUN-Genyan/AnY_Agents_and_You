/* Optional account and preference synchronization. Cloud credentials stay in the local backend. */
(() => {
  const tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const fields = ['theme', 'language'];
  const fieldLabel = key => ({
    theme: tr('外观主题', 'Appearance'),
    language: tr('界面语言', 'Language'),
  }[key] || key);
  const oauthLabels = { google: 'Google', azure: 'Microsoft', github: 'GitHub' };
  const oauthIcons = {
    google: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.3h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.08 3.56-5.15 3.56-8.65z"/><path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.93-2.91l-3.87-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.71-4.95H1.29v3.1A12 12 0 0 0 12 24z"/><path fill="#FBBC05" d="M5.29 14.29A7.2 7.2 0 0 1 4.91 12c0-.79.14-1.56.38-2.29V6.61H1.29A12 12 0 0 0 0 12c0 1.94.46 3.77 1.29 5.39l4-3.1z"/><path fill="#EA4335" d="M12 4.76c1.76 0 3.34.61 4.59 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.61l4 3.1C6.23 6.87 8.88 4.76 12 4.76z"/></svg>',
    azure: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
    github: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5A11.5 11.5 0 0 0 .5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56v-2c-3.2.7-3.87-1.54-3.87-1.54-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.68 0-1.26.45-2.29 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11.02 11.02 0 0 1 5.78 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.8 1.19 1.83 1.19 3.09 0 4.41-2.69 5.38-5.26 5.67.42.36.79 1.07.79 2.16v3.2c0 .31.21.68.8.56A11.5 11.5 0 0 0 23.5 12 11.5 11.5 0 0 0 12 .5z"/></svg>',
  };
  function errMsg(code) {
    const map = {
      device_limit: tr('登录设备已达上限。请在已登录的设备上移除一台，再试一次。', 'Signed-in device limit reached. Sign out a device first, then try again.'),
      invalid_code: tr('验证码有误或已过期，请核对后再试。', 'Verification code is invalid or expired. Please check and try again.'),
      phone_taken: tr('这个手机号已绑定到其他测试账号。', 'This phone number is already linked to another test account.'),
      sms_wait: tr('验证码已发送，请等待 60 秒后重试。', 'Code sent. Please wait 60 seconds before requesting another.'),
      sms_failed: tr('测试短信暂时未能发送。', 'Unable to send test SMS right now.'),
      email_failed: tr('邮件暂时未能发送，请核对邮箱地址后重试。', 'Unable to send email right now. Check the address and try again.'),
      auth_wait: tr('尝试次数过多，请稍后重试。', 'Too many attempts. Please try again shortly.'),
      already_signed_in: tr('此设备已登录云账号。', 'This device is already signed in.'),
      session_changed: tr('登录账号已变更，请核对当前账号后重试。', 'Sign-in changed. Check the current account and try again.'),
      browser_unavailable: tr('无法打开系统浏览器，请检查默认浏览器设置后重试。', 'Unable to open your system browser. Check your default browser settings and try again.'),
      oauth_cancelled: tr('已取消浏览器授权。', 'Browser sign-in cancelled.'),
      oauth_expired: tr('本次授权已过期，请重新发起登录。', 'Sign-in session expired. Please try again.'),
      oauth_failed: tr('浏览器授权失败，请重新发起登录。', 'Browser sign-in failed. Please try again.'),
      invalid_callback: tr('无法验证浏览器授权结果，请重新发起登录。', 'Could not verify browser authorization. Please try again.'),
      channel_unavailable: tr('该登录通道暂未开放。', 'This sign-in method is currently unavailable.'),
      pair_account_unsupported: tr('请使用 Google、Microsoft、GitHub 或邮箱登录后，再添加设备。', 'Sign in with Google, Microsoft, GitHub, or email before adding devices.'),
      reauth_required: tr('请先获取账号邮箱验证码。', 'Request an email verification code first.'),
      reauth_unavailable: tr('此账号暂时无法通过邮箱验证，未下线设备。', 'Email verification is unavailable for this account; device was not signed out.'),
      device_unavailable: tr('目标设备已下线，或已不在设备列表中。', 'Target device is already signed out or no longer listed.'),
      invalid_request: tr('请核对填写的内容。', 'Please check your input.'),
      cloud_unavailable: tr('暂时无法连接云服务，稍后会重试。', 'Cloud service temporarily unreachable. Will retry shortly.'),
    };
    return map[code] || '';
  }
  let pane, hooks, caps, session, socket, socketKey, heartbeat, topicRef = 0;
  let qrTimer, qrGeneration = 0, syncTimer, syncRunning = false;
  const codeUntil = { sms: 0, email: 0 };
  let oauth;
  let protocolReturnEnabled = false;
  let protocolReturnReady = Promise.resolve(false);
  let selected = 'wechat', snapshot, profile, conflict, status = '';
  let signedOutMessage = '';
  let sessionGeneration = 0, sessionProbe = null, deviceRequest = 0;
  let lastSessionAt = 0, devicesCache = null, devicesCacheAt = 0;

  function resetAccount() {
    sessionGeneration++;
    sessionProbe = null;
    lastSessionAt = 0;
    devicesCache = null;
    devicesCacheAt = 0;
    clearTimeout(syncTimer);
    closeSocket();
    session = snapshot = conflict = profile = null;
    status = signedOutMessage = '';
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  function currentView() {
    return pane?.isConnected && pane.closest('#modal')?.classList.contains('show');
  }

  function say(message) {
    status = message;
    const output = currentView() && pane.querySelector('[role="status"]');
    if (output) output.textContent = message;
  }

  function closeSocket() {
    clearInterval(heartbeat);
    socket?.close();
    socket = null;
    socketKey = null;
  }

  function signedOut(message) {
    resetAccount();
    caps && (caps.signed_in = false);
    status = signedOutMessage = message;
    updateAccountMenu();
    if (currentView()) render();
  }

  function accountDisplayLabel() {
    if (!session) return tr('本机用户', 'Local User');
    const raw = session.display_name || session.email || session.name || session.phone || session.account_label || '';
    const cleaned = String(raw).trim();
    return cleaned || tr('AnY 账号', 'AnY Account');
  }

  function accountSecondaryEmail() {
    if (!session) return '';
    const email = String(session.email || '').trim();
    const primary = accountDisplayLabel();
    return email && email.toLowerCase() !== primary.toLowerCase() ? email : '';
  }

  function accountPrefix() {
    return String(session?.account || '').slice(0, 8);
  }

  function accountHint() {
    const id = accountPrefix();
    return id ? tr('账号 ID 前 8 位 ', 'Account ID prefix ') + id : '';
  }

  function getStatus() {
    return {
      enabled: Boolean(caps?.enabled),
      signed_in: Boolean(session),
      generation: sessionGeneration,
      account_prefix: accountPrefix(),
      label: accountDisplayLabel(),
      email: String(session?.email || '').trim(),
      display_name: String(session?.display_name || '').trim(),
    };
  }

  function getSessionGeneration() {
    return sessionGeneration;
  }

  function getSessionRef() {
    return String(session?.session_ref || '');
  }

  function notifyStatusChange() {
    if (typeof window.dispatchEvent !== 'function') return;
    try {
      const event = typeof CustomEvent === 'function'
        ? new CustomEvent('any:cloud-account-changed', { detail: getStatus() })
        : new Event('any:cloud-account-changed');
      window.dispatchEvent(event);
    } catch (_) {}
  }

  function updateAccountMenu() {
    const enabled = Boolean(caps?.enabled);
    const active = Boolean(session);
    const navLogin = document.getElementById('navCloudLoginBtn');
    if (navLogin) navLogin.hidden = !enabled || active;
    const entry = document.getElementById('openCloudAccountBtn');
    if (entry) entry.hidden = !enabled && !active;
    const label = accountDisplayLabel();
    const secondary = accountSecondaryEmail();
    const avatarEl = document.getElementById('accountAvatar');
    if (avatarEl && !active) {
      avatarEl.textContent = tr('本', 'L');
    }
    if (!enabled && !active) {
      notifyStatusChange();
      return;
    }
    if (entry) {
      const labelSpan = typeof entry.querySelector === 'function' ? entry.querySelector('.account-menu-label') : null;
      const entryText = active ? tr('账号与同步', 'Account & Sync') : tr('登录 AnY 账号', 'Sign in to AnY');
      if (labelSpan) labelSpan.textContent = entryText;
      else entry.textContent = entryText;
    }
    const nameEl = document.getElementById('accountName');
    if (nameEl) {
      nameEl.textContent = label;
      nameEl.title = active
        ? (tr('当前云账号：', 'Signed in as: ') + label + (secondary ? ' (' + secondary + ')' : ''))
        : tr('未登录云账号（本地协作模式）', 'Not signed in (local mode)');
    }
    if (avatarEl) {
      avatarEl.textContent = active ? (label.slice(0, 1).toUpperCase() || 'A') : tr('本', 'L');
    }
    notifyStatusChange();
  }

  async function api(action, data = {}) {
    const generation = sessionGeneration;
    const ref = action !== 'session' && action !== 'capabilities' && session?.session_ref;
    let result;
    try {
      const fetchOpts = {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...data, action, session_ref: ref || undefined }),
      };
      if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
        fetchOpts.signal = AbortSignal.timeout(12000);
      }
      const response = await fetch('/api/cloud/account', fetchOpts);
      result = await response.json();
    } catch (_) {
      result = { error: 'cloud_unavailable' };
    }
    if (generation !== sessionGeneration) return { error: 'session_changed' };
    if (result.error === 'session_changed') {
      signedOut(errMsg(result.error));
      if (action !== 'session') void verifySession();
    } else if (result.error === 'signed_out' && (session || caps?.signed_in)) {
      signedOut(tr('此设备的云账号已退出，可以继续使用本地功能。', 'Signed out of cloud account on this device. Local features remain available.'));
    }
    return result;
  }

  function watchSession(next) {
    if (!next.realtime || !next.topic || !next.realtime.startsWith('wss://')) return;
    const key = next.realtime + '|' + next.topic;
    if (key === socketKey) return;
    closeSocket();
    try {
      const channel = 'realtime:' + next.topic;
      const ws = new WebSocket(next.realtime);
      socket = ws;
      socketKey = key;
      function send(topic, event, payload) {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ topic, event, payload, ref: String(++topicRef) }));
      }
      ws.addEventListener('open', () => {
        send(channel, 'phx_join', { config: { broadcast: { self: false, ack: false }, private: false } });
        heartbeat = setInterval(() => send('phoenix', 'heartbeat', {}), 25000);
        void verifySession();
      });
      ws.addEventListener('message', ({ data }) => {
        try {
          const msg = JSON.parse(data);
          if (msg.topic === channel && msg.event === 'broadcast' && msg.payload?.event === 'session_changed') {
            void verifySession();
          }
        } catch (_) {}
      });
      ws.addEventListener('close', () => {
        if (socket === ws) closeSocket();
      });
    } catch (_) {
      closeSocket();
    }
  }

  function profileKey(account) { return 'any-cloud-preferences:' + account; }

  function readProfile(account) {
    try {
      const saved = JSON.parse(localStorage.getItem(profileKey(account)));
      if (saved?.enabled && saved.pending && saved.baseline) return saved;
    } catch (_) {}
    return { enabled: false, pending: {}, baseline: {} };
  }

  function saveProfile() {
    if (!session || !profile) return;
    try { localStorage.setItem(profileKey(session.account), JSON.stringify(profile)); } catch (_) {}
  }

  function verifySession() {
    if (!sessionProbe) {
      const probe = readSession().finally(() => {
        if (sessionProbe === probe) sessionProbe = null;
      });
      sessionProbe = probe;
    }
    return sessionProbe;
  }

  async function readSession() {
    const next = await api('session');
    if (next.error || !next.account) return false;
    const changed = !session || session.account !== next.account || session.session_ref !== next.session_ref;
    const repaint = changed || session.display_name !== next.display_name || session.email !== next.email;
    if (changed) {
      resetAccount();
      profile = readProfile(next.account);
    }
    session = next;
    lastSessionAt = Date.now();
    if (caps) caps.signed_in = true;
    updateAccountMenu();
    watchSession(next);
    if (repaint && currentView()) render();
    return true;
  }

  function applySnapshot(remote) {
    snapshot = remote;
    profile.baseline = remote.preferences;
    saveProfile();
    for (const key of fields) {
      // Reapplying the current language rebuilds the open settings dialog, losing device feedback.
      if (!(key in profile.pending) && key in remote.preferences && hooks.read(key) !== remote.preferences[key]) {
        hooks.apply(key, remote.preferences[key]);
      }
    }
  }

  function scheduleSync(delay = 400) {
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => void sync(), delay);
  }

  async function sync() {
    if (!session || !profile?.enabled || syncRunning || conflict) return;
    const owner = session.account;
    const local = profile;
    syncRunning = true;
    const changes = { ...local.pending };
    try {
      const remote = await api('preferences');
      if (owner !== session?.account || local !== profile) return;
      if (remote.error) {
        say(errMsg(remote.error) || tr('同步暂时中断。', 'Sync temporarily interrupted.'));
        scheduleSync(15000);
        return;
      }
      // Rebase edits to different fields. Keep same-field conflicts for the user to resolve.
      const colliding = fields.filter(key => changes[key] &&
        (remote.preferences[key] ?? null) !== changes[key].base &&
        remote.preferences[key] !== changes[key].value);
      if (colliding.length) {
        conflict = { remote, fields: colliding };
        say(tr(
          '另一台设备也修改了' + colliding.map(key => fieldLabel(key)).join('、') + '。请选择保留哪一份。',
          'Another device also changed ' + colliding.map(key => fieldLabel(key)).join(', ') + '. Choose which version to keep.'
        ));
        if (currentView()) showSyncControls();
        return;
      }
      const patch = Object.fromEntries(Object.entries(changes).map(([key, change]) => [key, change.value]));
      const result = Object.keys(patch).length
        ? await api('sync', { version: remote.version, preferences: patch })
        : remote;
      if (owner !== session?.account || local !== profile) return;
      if (result.error) {
        if (result.error !== 'conflict') say(errMsg(result.error) || tr('同步暂时中断。', 'Sync temporarily interrupted.'));
        scheduleSync(result.error === 'conflict' ? 500 : 15000);
        return;
      }
      for (const key of Object.keys(changes)) {
        if (profile.pending[key] === changes[key]) delete profile.pending[key];
        else if (profile.pending[key]) profile.pending[key].base = result.preferences[key] ?? null;
      }
      applySnapshot(result);
      if (Object.keys(profile.pending).length) scheduleSync();
      else if (Object.keys(changes).length) say(tr('偏好已同步。', 'Preferences synced.'));
    } finally {
      syncRunning = false;
    }
  }

  function enqueue(key, value) {
    if (!session || !profile?.enabled || !fields.includes(key)) return;
    const previous = profile.pending[key];
    profile.pending[key] = { value, base: previous ? previous.base : profile.baseline[key] ?? null };
    saveProfile();
    scheduleSync();
  }

  function permission() {
    const checkbox = pane.querySelector('[data-consent]');
    if (!checkbox?.checked) {
      const msg = tr('请先阅读并勾选用户协议和隐私政策，再继续登录。', 'Please read and accept the Terms of Service and Privacy Policy before signing in.');
      say(msg);
      const label = checkbox?.closest('.cloud-consent');
      if (label) {
        label.style.outline = '2px solid var(--danger, #d94e28)';
        label.style.borderRadius = '6px';
        label.style.padding = '4px 6px';
        let tip = label.parentElement?.querySelector('.cloud-consent-warn');
        if (!tip) {
          tip = document.createElement('p');
          tip.className = 'hint cloud-consent-warn';
          tip.style.color = 'var(--danger, #d94e28)';
          tip.style.margin = '4px 0 8px';
          label.after(tip);
        }
        tip.textContent = msg;
        if (typeof label.scrollIntoView === 'function') label.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
      checkbox?.focus();
      return null;
    }
    const label = checkbox.closest('.cloud-consent');
    if (label) {
      label.style.outline = '';
      label.parentElement?.querySelector('.cloud-consent-warn')?.remove();
    }
    return { consent: caps.consent_version };
  }

  async function beginQR() {
    const accepted = permission();
    if (!accepted) return;
    const generation = ++qrGeneration;
    clearTimeout(qrTimer);
    say(tr('正在生成微信二维码…', 'Generating WeChat QR code…'));
    const res = await api('qr_create', accepted);
    if (!currentView() || generation !== qrGeneration) return;
    if (!res.attempt) return say(errMsg(res.error) || tr('二维码暂时无法生成，请刷新重试。', 'Unable to generate QR code. Please refresh and try again.'));
    const qr = pane.querySelector('[data-qr]');
    const image = qr.querySelector('img');
    if (res.image?.startsWith('https://mp.weixin.qq.com/cgi-bin/showqrcode?')) {
      image.src = res.image;
      image.hidden = false;
    } else {
      image.removeAttribute('src');
      image.hidden = true;
    }
    say(tr('请用微信扫描二维码。', 'Scan the QR code with WeChat.'));
    async function poll() {
      if (!currentView() || generation !== qrGeneration) return;
      if (Date.now() >= Date.parse(res.expires)) return say(tr('二维码已过期，请点击刷新。', 'QR code expired. Click Refresh to try again.'));
      const result = await api('qr_poll', { attempt: res.attempt });
      if (generation !== qrGeneration) return;
      if (result.signed_in) return await loginComplete();
      if (result.status === 'expired') return say(tr('二维码已过期，请点击刷新。', 'QR code expired. Click Refresh to try again.'));
      if (result.error && result.error !== 'cloud_unavailable') return say(errMsg(result.error) || tr('登录未完成，请刷新重试。', 'Sign-in did not complete. Please refresh and try again.'));
      if (result.status === 'scanned') say(tr('已扫码，请在微信中确认登录。', 'Scanned. Confirm sign-in in WeChat.'));
      if (result.error) say(tr('暂时无法获取扫码状态，正在重试。', 'Unable to check scan status, retrying…'));
      qrTimer = setTimeout(poll, 1800);
    }
    qrTimer = setTimeout(poll, 1000);
  }

  async function loginComplete() {
    resetAccount();
    if (caps) caps.signed_in = true;
    if (await verifySession()) {
      if (profile?.enabled) scheduleSync(0);
    }
  }

  function showOAuthControls() {
    const box = currentView() && pane.querySelector('[data-supabase-login]');
    if (!box) return;
    box.querySelectorAll('[data-oauth-provider], [data-email-toggle]').forEach(button => {
      button.disabled = Boolean(oauth);
      if (button.dataset?.oauthProvider) {
        const waiting = Boolean(oauth && oauth.provider === button.dataset.oauthProvider);
        button.classList?.toggle('is-waiting', waiting);
        button.setAttribute?.('aria-busy', String(waiting));
      }
    });
    const emailFields = box.querySelector('[data-email-fields]');
    if (emailFields) emailFields.disabled = Boolean(oauth);
    const cancel = box.querySelector('[data-oauth-cancel]');
    if (cancel) {
      cancel.hidden = !oauth;
      cancel.disabled = !oauth?.id;
    }
  }

  async function beginOAuth(provider) {
    if (oauth) return;
    const accepted = permission();
    if (!accepted) return;
    await protocolReturnReady;
    const attempt = oauth = { provider, timer: null, polling: false, portWarning: false, pollNow: null };
    showOAuthControls();
    say(tr('正在打开系统浏览器…', 'Opening system browser…'));
    const start = await api('oauth_start', {
      ...accepted,
      provider,
      client: protocolReturnEnabled ? 'desktop' : 'web',
    });
    if (!start.attempt) return endOAuth(attempt, start);
    attempt.id = start.attempt;
    attempt.portWarning = Boolean(start.port_warning);
    showOAuthControls();
    say(protocolReturnEnabled
      ? tr('请在打开的浏览器中完成授权，完成后将自动返回 AnY。', 'Complete authorization in your browser; you will be returned to AnY automatically.')
      : tr('请在系统浏览器中完成授权，然后返回 AnY。', 'Complete authorization in your browser, then return to AnY.'));
    async function poll() {
      if (oauth !== attempt || attempt.polling) return;
      clearTimeout(attempt.timer);
      attempt.timer = null;
      attempt.polling = true;
      let result;
      try {
        result = await api('oauth_poll', { attempt: attempt.id });
      } finally {
        attempt.polling = false;
      }
      if (oauth !== attempt) return;
      if (result.status === 'pending') {
        attempt.timer = setTimeout(poll, 1000);
      } else {
        await endOAuth(attempt, result);
      }
    }
    attempt.pollNow = () => {
      clearTimeout(attempt.timer);
      attempt.timer = null;
      void poll();
    };
    attempt.timer = setTimeout(poll, 750);
  }

  async function endOAuth(attempt, result) {
    if (oauth !== attempt) return;
    clearTimeout(attempt.timer);
    oauth = null;
    showOAuthControls();
    if (result.signed_in) {
      await loginComplete();
      say(tr('已登录 AnY 云账号。', 'Signed in to AnY Cloud.'));
    } else {
      let msg = errMsg(result.error) || errMsg('oauth_failed');
      if (attempt.portWarning && (result.error === 'oauth_expired' || result.error === 'oauth_failed')) {
        msg += tr('（当前本机端口非默认 8765，请确认没有其他 AnY 实例占用端口）', ' (Local port is not the default 8765; check if another AnY instance is using that port.)');
      }
      say(msg);
    }
  }

  async function handleAuthReturn(payload) {
    const attemptId = typeof payload?.attempt === 'string' ? payload.attempt : '';
    if (oauth && oauth.id && (!attemptId || oauth.id === attemptId)) {
      oauth.pollNow?.();
      return;
    }
    if (!oauth && !session && attemptId) {
      const result = await api('oauth_poll', { attempt: attemptId });
      if (result.signed_in) {
        if (!caps) {
          const ready = await api('capabilities');
          if (!ready.error) caps = ready;
        }
        await loginComplete();
        say(tr('已登录 AnY 云账号。', 'Signed in to AnY Cloud.'));
      } else if (result.error) {
        say(errMsg(result.error) || errMsg('oauth_failed'));
      }
    }
  }

  function showCodeForm(channel, bind = false) {
    const email = channel === 'email';
    const form = pane.querySelector(email ? '[data-email-form]' : '[data-sms-form]');
    form.hidden = false;
    const address = email
      ? '<label>' + escapeHtml(tr('邮箱地址', 'Email Address')) + '<input name="address" type="email" autocomplete="email" maxlength="254" required></label>'
      : '<label>' + escapeHtml(tr('手机号', 'Phone Number')) + '<input name="phone" type="tel" autocomplete="tel" placeholder="' + escapeHtml(tr('+86 及手机号', '+1 and phone number')) + '" required></label>';
    form.innerHTML = (email ? '<fieldset class="cloud-actions" data-email-fields>' : '') + address
      + '<label>' + escapeHtml(tr('验证码', 'Verification Code')) + '<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="' + (email ? '[0-9]{6,10}' : '[0-9]{6}') + '" maxlength="' + (email ? '10' : '6') + '"></label>'
      + '<button type="button" data-send-code>' + escapeHtml(tr('获取验证码', 'Send Code')) + '</button>'
      + '<button type="submit" class="pri">' + escapeHtml(bind ? tr('绑定手机号', 'Link Phone') : tr('登录', 'Sign In')) + '</button>'
      + (email ? '</fieldset>' : '');
    const send = form.querySelector('[data-send-code]');
    const submit = form.querySelector('[type="submit"]');
    const input = form.elements[email ? 'address' : 'phone'];
    let busy = false;
    let timer;
    function countdown() {
      clearTimeout(timer);
      if (!send.isConnected || !currentView()) return;
      const remaining = Math.max(0, Math.ceil((codeUntil[channel] - Date.now()) / 1000));
      send.disabled = busy || remaining > 0;
      send.textContent = remaining ? tr(remaining + ' 秒后重发', 'Resend in ' + remaining + 's') : tr('获取验证码', 'Send Code');
      if (remaining) timer = setTimeout(countdown, 250);
    }
    const destination = () => {
      const value = input.value;
      return email ? { email: value.trim() } : { phone: value.replace(/[ -]/g, '') };
    };
    send.onclick = async () => {
      if (busy || oauth) return;
      const accepted = permission();
      if (!accepted) return;
      if (!input.reportValidity()) return;
      busy = send.disabled = submit.disabled = true;
      const result = await api(channel + '_send', { ...accepted, ...destination() });
      if (result.retry_after || result.error === 'sms_wait') codeUntil[channel] = Date.now() + (result.retry_after || 60) * 1000;
      busy = submit.disabled = false;
      countdown();
      if (form.isConnected && !oauth) say(result.ok ? tr('验证码已发送。', 'Verification code sent.') : (errMsg(result.error) || tr('发送失败。', 'Failed to send.')));
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (busy || oauth) return;
      const accepted = permission();
      if (!accepted) return;
      const code = form.elements.code.value.trim();
      if (!(email ? /^\d{6,10}$/ : /^\d{6}$/).test(code)) return say(email ? tr('请输入 6 至 10 位邮箱验证码。', 'Enter the 6 to 10-digit email code.') : tr('请输入 6 位验证码。', 'Enter the 6-digit code.'));
      busy = send.disabled = submit.disabled = true;
      const result = await api(bind ? 'sms_bind' : channel + '_verify', { ...accepted, ...destination(), code });
      if (result.signed_in || result.ok) await loginComplete();
      else if (form.isConnected && !oauth) say(errMsg(result.error) || tr('验证码校验失败。', 'Code verification failed.'));
      busy = submit.disabled = false;
      countdown();
    };
    countdown();
  }

  const consentOrigin = document.querySelector('meta[name="any-browser-origin"]')?.content || '';
  function consentHtml() {
    return '<label class="cloud-consent"><input type="checkbox" data-consent>'
      + tr('我已阅读并同意', 'I have read and agree to the')
      + ' <a href="' + consentOrigin + '/static/cloud-terms.html" target="_blank" rel="noopener">' + tr('用户协议', 'Terms of Service') + '</a>'
      + tr('及', ' and ')
      + ' <a href="' + consentOrigin + '/static/cloud-privacy.html" target="_blank" rel="noopener">' + tr('隐私政策', 'Privacy Policy') + '</a></label>';
  }

  function showSyncControls() {
    const box = currentView() && pane.querySelector('[data-sync]');
    if (!box || !profile) return;
    box.innerHTML = profile.enabled
      ? '<button type="button" data-pause-sync>' + escapeHtml(tr('暂停同步', 'Pause Sync')) + '</button>'
      : '<button type="button" class="pri" data-enable-sync>' + escapeHtml(tr('同意同步偏好', 'Enable Preference Sync')) + '</button>';
    if (!profile.enabled) {
      box.querySelector('button').onclick = async () => {
        const localProfile = profile;
        const remote = await api('preferences');
        if (remote.error || profile !== localProfile || !profile) {
          if (remote.error !== 'signed_out') say(errMsg(remote.error) || tr('暂时无法读取云偏好。', 'Unable to fetch cloud preferences right now.'));
          return;
        }
        profile.enabled = true;
        applySnapshot(remote);
        if (remote.version === 0) for (const key of fields) enqueue(key, hooks.read(key));
        say(remote.version ? tr('已恢复云端偏好。', 'Cloud preferences restored.') : tr('正在同步当前偏好。', 'Syncing current preferences.'));
        showSyncControls();
      };
    } else {
      box.querySelector('button').onclick = () => {
        profile = { enabled: false, pending: {}, baseline: {} };
        conflict = null;
        saveProfile();
        showSyncControls();
        say(tr('已暂停同步。', 'Sync paused.'));
      };
    }
    if (!conflict) return;
    box.insertAdjacentHTML('beforeend', '<div class="cloud-actions"><button type="button" data-keep>' + escapeHtml(tr('保留此设备的修改', 'Keep This Device\'s Changes')) + '</button>'
      + '<button type="button" data-use-cloud>' + escapeHtml(tr('使用云端修改', 'Use Cloud Version')) + '</button></div>');
    function resolve(keep) {
      const pending = conflict;
      for (const key of pending.fields) {
        if (keep) profile.pending[key].base = pending.remote.preferences[key] ?? null;
        else delete profile.pending[key];
      }
      conflict = null;
      saveProfile();
      say(tr('正在同步…', 'Syncing…'));
      showSyncControls();
      scheduleSync(0);
    }
    box.querySelector('[data-keep]').onclick = () => resolve(true);
    box.querySelector('[data-use-cloud]').onclick = () => resolve(false);
  }

  function paintDevices(list, available) {
    const owner = sessionGeneration;
    list.replaceChildren();
    pane.querySelector('[data-device-limit]').textContent = tr(
      '已占用 ' + available.devices.length + ' / ' + available.limit + ' 个登录名额（不代表当前在线台数）',
      available.devices.length + ' / ' + available.limit + ' sign-in slots used (not live online count)'
    );
    for (const row of [...available.devices].sort((a,b)=>Number(!!b.current)-Number(!!a.current))) {
      const item = document.createElement('li');
      const name = document.createElement('span');
      const shortId = typeof row.id === 'string' && row.id ? row.id.slice(0, 8) : '';
      const meta = [
        row.current ? tr('当前设备', 'This device') : '',
        row.platform ? String(row.platform) : '',
        shortId ? tr('ID ', 'ID ') + shortId : '',
      ].filter(Boolean).join(' · ');
      name.textContent = row.name + (meta ? '（' + meta + '）' : '');
      item.append(name);
      if (row.last_seen) {
        const seen = document.createElement('small');
        seen.textContent = tr('最近活跃 ', 'Last active ') + new Date(row.last_seen).toLocaleString();
        item.append(seen);
      }
      if (row.current) pane.querySelector('[data-device-name]').elements.name.value = row.name;
      else {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.textContent = tr('下线', 'Sign Out');
        remove.setAttribute('aria-label', tr('下线 ' + row.name, 'Sign out ' + row.name));
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            const target = [accountDisplayLabel(), accountSecondaryEmail(), row.last_seen && tr('最近活跃 ', 'Last active ') + new Date(row.last_seen).toLocaleString()].filter(Boolean).join(' · ');
            const ok = await window.uiConfirm(target + '\n' + tr('不影响单独授予的本机访问权限。', 'Separately granted local access is unaffected. ') + tr('首次下线需要邮箱验证，10 分钟内可免重复验证。设备「' + row.name + '」需要重新登录云账号。', 'Email verification is required the first time (valid for 10 minutes). "' + row.name + '" will need to sign in again.'), {
              title: tr('下线云账号设备', 'Sign Out Device'), confirmText: tr('确认下线', 'Sign Out'), danger: true,
            });
            if (!ok || owner !== sessionGeneration) return;
            const sent = await api('revoke_prepare', { id: row.id });
            if (owner !== sessionGeneration) return;
            if (!sent.ok) return say(errMsg(sent.error) || tr('暂时无法发送验证邮件。', 'Unable to send verification email.'));
            const code = sent.verified ? '' : await window.uiPrompt(tr('请输入账号邮箱中的验证码。', 'Enter the verification code sent to your account email.'), {
              title: tr('验证并下线「' + row.name + '」', 'Verify & Sign Out "' + row.name + '"'), confirmText: tr('验证并下线', 'Verify & Sign Out'),
            });
            if (typeof code !== 'string' || owner !== sessionGeneration) return;
            const result = await api('revoke', { id: row.id, code: code.trim() });
            if (owner !== sessionGeneration) return;
            if (!result.ok) return say(errMsg(result.error) || tr('下线失败。', 'Failed to sign out device.'));
            devicesCache = null;
            devicesCacheAt = 0;
            await showDevices(true);
            say(tr('设备已下线。', 'Device signed out.'));
          } finally {
            remove.disabled = false;
          }
        };
        item.append(remove);
      }
      list.append(item);
    }
  }

  async function showDevices(force = false) {
    const list = currentView() && pane.querySelector('[data-devices]');
    if (!list || !session) return;
    if (!force && devicesCache && Date.now() - devicesCacheAt < 30000) {
      paintDevices(list, devicesCache);
      if (Date.now() - devicesCacheAt < 8000) return;
    }
    const request = ++deviceRequest;
    const owner = sessionGeneration;
    list.setAttribute?.('aria-busy', 'true');
    const available = await api('devices');
    if (request !== deviceRequest || owner !== sessionGeneration || !list.isConnected || !currentView()) return;
    list.setAttribute?.('aria-busy', 'false');
    if (!Array.isArray(available.devices)) {
      if (available.error !== 'signed_out' && !devicesCache) say(errMsg(available.error) || tr('无法读取登录设备，请点击刷新重试。', 'Unable to load signed-in devices. Click Refresh to retry.'));
      return;
    }
    devicesCache = available;
    devicesCacheAt = Date.now();
    paintDevices(list, available);
  }

  function bindDevicePairing() {
    const button = pane.querySelector('[data-pair-create]');
    if (!button) return;
    const output = pane.querySelector('[data-pair-output]');
    let expiry;
    pane.querySelector('[data-refresh-devices]').onclick = () => void showDevices(true);
    button.onclick = async () => {
      const owner = sessionGeneration;
      clearTimeout(expiry);
      output.replaceChildren();
      button.disabled = true;
      const result = await api('pair_create');
      if (!button.isConnected || owner !== sessionGeneration) return;
      button.disabled = false;
      if (!result.url) return say(errMsg(result.error) || tr('暂时无法生成设备配对码。', 'Unable to generate pairing code right now.'));
      const instructions = document.createElement('p');
      instructions.textContent = tr('手机扫码登录同一 AnY 账号（10 分钟内有效）。', 'Scan and sign in with the same AnY account (valid 10 min).');
      const qr = document.createElement('div');
      qr.className = 'connection-qr';
      qr.setAttribute('aria-label', tr('账号设备配对二维码', 'Account device pairing QR code'));
      if (typeof QRCode === 'function') {
        try {
          new QRCode(qr, { text: result.url, width: 200, height: 200, correctLevel: QRCode.CorrectLevel.M });
        } catch (_) { qr.textContent = tr('二维码生成失败，请复制下面的链接。', 'Could not render QR code. Copy the link below instead.'); }
      }
      const link = document.createElement('input');
      link.readOnly = true;
      link.value = result.url;
      link.setAttribute('aria-label', tr('账号设备配对链接', 'Account device pairing link'));
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.textContent = tr('复制链接', 'Copy Link');
      copy.onclick = async () => {
        if (owner !== sessionGeneration || !copy.isConnected) return;
        try {
          await copyText(result.url);
          if (owner === sessionGeneration && copy.isConnected) copy.textContent = tr('已复制', 'Copied');
        } catch (_) { link.select(); }
      };
      output.append(instructions, qr, link, copy);
      button.textContent = tr('生成新配对码', 'Generate New Code');
      say('');
      expiry = setTimeout(() => {
        if (output.isConnected && owner === sessionGeneration) output.textContent = tr('配对码已过期，请生成新码。', 'Pairing code expired. Generate a new one.');
      }, Math.max(0, Date.parse(result.expires) - Date.now()));
    };
  }

  function render() {
    clearTimeout(qrTimer);
    qrGeneration += 1;
    if (!caps?.enabled) {
      pane.innerHTML = '<section class="settings-group"><p class="hint">' + escapeHtml(tr('云账号暂未开放。你可以直接使用本地协作。', 'Cloud accounts are not enabled yet. You can continue using local collaboration.')) + '</p></section>';
      return;
    }
    if (pane.id === 'settingsLoginDevices') {
      if (!session) {
        pane.innerHTML = '<section class="settings-group"><p>' + escapeHtml(tr('登录后可查看在哪些设备上使用了 AnY 账号。', 'Sign in to see all devices using your AnY account.')) + '</p>'
          + '<button type="button" data-login>' + escapeHtml(tr('登录 AnY 账号', 'Sign in to AnY')) + '</button><p role="status"></p></section>';
        pane.querySelector('[data-login]').onclick = () => {
          if (typeof window.pushModalBack === 'function') window.pushModalBack(() => window.openAppSettings('personal', 'logins'));
          window.openAppSettings('cloud');
        };
        say(signedOutMessage);
        return;
      }
      pane.innerHTML = '<section class="settings-group"><h4>' + escapeHtml(tr('账号登录设备', 'Signed-in Devices')) + '</h4>'
        + '<p class="hint" data-device-account>' + escapeHtml([accountDisplayLabel(), accountHint()].filter(Boolean).join(' · ')) + '</p>'
        + '<p data-device-limit></p>'
        + (caps.pairing ? '<div class="cloud-actions"><button type="button" data-pair-create>' + escapeHtml(tr('添加登录设备', 'Add Signed-in Device')) + '</button>'
          + '<button type="button" data-refresh-devices>' + escapeHtml(tr('刷新设备列表', 'Refresh List')) + '</button></div><div class="cloud-pairing" data-pair-output></div>' : '')
        + '<form class="cloud-actions" data-device-name><label>' + escapeHtml(tr('此设备名称', 'This Device Name')) + '<input name="name" maxlength="60" required></label>'
        + '<button type="submit">' + escapeHtml(tr('保存名称', 'Save Name')) + '</button></form><ul class="cloud-devices" data-devices></ul><p class="hint" role="status"></p></section>';
      const nameForm = pane.querySelector('[data-device-name]');
      nameForm.onsubmit = async event => {
        event.preventDefault();
        const owner = sessionGeneration;
        const result = await api('rename', { name: nameForm.elements.name.value });
        if (!nameForm.isConnected || owner !== sessionGeneration) return;
        if (result.ok) {
          devicesCache = null;
          devicesCacheAt = 0;
          await showDevices(true);
        }
        if (owner !== sessionGeneration || !nameForm.isConnected) return;
        if (result.error !== 'signed_out') say(result.ok ? tr('设备名称已保存。', 'Device name saved.') : errMsg(result.error) || tr('名称未保存。', 'Could not save name.'));
      };
      bindDevicePairing();
      void showDevices();
      return;
    }
    if (session) {
      const displayLabel = accountDisplayLabel();
      const secondaryEmail = accountSecondaryEmail();
      const avatarChar = displayLabel.slice(0, 1).toUpperCase() || 'A';
      pane.innerHTML = (caps.test ? '<p class="hint">' + escapeHtml(tr('测试环境', 'Test environment')) + '</p>' : '')
        + '<section class="cloud-profile-card" aria-label="' + escapeHtml(tr('当前云账号', 'Current cloud account')) + '">'
        + '<div class="cloud-profile-avatar" aria-hidden="true">' + escapeHtml(avatarChar) + '</div>'
        + '<div class="cloud-profile-meta">'
        + '<div class="cloud-profile-name">' + escapeHtml(displayLabel) + '</div>'
        + (secondaryEmail ? '<div class="cloud-profile-sub">' + escapeHtml(secondaryEmail) + '</div>' : '')
        + '<div class="cloud-profile-sub">' + escapeHtml(accountHint()) + '</div>'
        + '<span class="cloud-profile-badge">' + escapeHtml(tr('已登录', 'Signed in')) + '</span>'
        + '</div></section>'
        + '<section class="settings-group"><button type="button" data-manage-logins>' + escapeHtml(tr('管理账号登录设备', 'Manage Signed-in Devices')) + '</button></section>'
        + '<section class="settings-group"><h4>' + escapeHtml(tr('偏好同步', 'Preference Sync')) + '</h4><p class="hint">' + escapeHtml(tr('同步主题与界面语言。', 'Syncs theme and language.')) + '</p>'
        + '<div data-sync></div></section>'
        + (!caps.email && caps.sms && !session.phone_bound ? '<details class="settings-group"><summary>' + escapeHtml(tr('绑定手机号', 'Link Phone Number')) + '</summary>'
          + consentHtml() + '<form class="cloud-actions" data-sms-form></form></details>' : '')
        + '<button type="button" data-logout>' + escapeHtml(tr('退出云账号', 'Sign Out')) + '</button><p class="hint" role="status"></p>';
      pane.querySelector('[data-manage-logins]').onclick = () => window.openAppSettings('personal', 'logins');
      pane.querySelector('[data-logout]').onclick = async () => {
        const owner = sessionGeneration;
        const result = await api('logout');
        if (owner !== sessionGeneration) return;
        if (result.ok) signedOut(tr('已退出云账号。', 'Signed out of cloud account.'));
        else if (result.error !== 'signed_out') say(errMsg(result.error) || tr('暂时无法退出，请重试。', 'Unable to sign out right now. Please try again.'));
      };
      if (!caps.email && caps.sms && !session.phone_bound) showCodeForm('sms', true);
      showSyncControls();
      say(status);
      return;
    }
    if (caps.email) {
      const buttons = Object.entries(oauthLabels).filter(([provider]) => caps.oauth?.includes(provider))
        .map(([provider, label]) => '<button type="button" class="cloud-oauth-btn" data-oauth-provider="' + provider + '">'
          + (oauthIcons[provider] || '') + '<span>' + escapeHtml(tr('使用 ' + label + ' 登录', 'Continue with ' + label)) + '</span></button>').join('');
      pane.innerHTML = '<section class="settings-group" data-supabase-login>'
        + '<p class="hint">' + escapeHtml(tr('用于多设备管理、偏好同步与加密云中继（本地协作免登录）。', 'For device management, sync, and Cloud Relay (local use needs no account).')) + '</p>' + consentHtml()
        + '<div class="cloud-oauth-grid">' + buttons + '</div>'
        + '<div class="cloud-actions">'
        + '<button type="button" data-email-toggle aria-expanded="false">' + escapeHtml(tr('邮箱验证码', 'Email Code')) + '</button>'
        + '<button type="button" data-oauth-cancel hidden>' + escapeHtml(tr('取消浏览器授权', 'Cancel Browser Sign-in')) + '</button></div>'
        + '<form data-email-form hidden></form>'
        + '<p class="hint" role="status"></p></section>';
      showCodeForm('email');
      const form = pane.querySelector('[data-email-form]');
      form.hidden = selected !== 'email';
      const emailToggle = pane.querySelector('[data-email-toggle]');
      emailToggle.setAttribute('aria-expanded', String(!form.hidden));
      emailToggle.onclick = () => {
        selected = 'email';
        form.hidden = false;
        emailToggle.setAttribute('aria-expanded', 'true');
        form.elements.address.focus();
      };
      pane.querySelectorAll('[data-oauth-provider]').forEach(button => {
        button.onclick = () => void beginOAuth(button.dataset.oauthProvider);
      });
      pane.querySelector('[data-oauth-cancel]').onclick = async () => {
        const attempt = oauth;
        const result = await api('oauth_cancel', { attempt: attempt.id });
        if (result.ok) await endOAuth(attempt, { error: 'oauth_cancelled' });
        else if (result.error !== 'oauth_expired' && oauth === attempt) say(errMsg(result.error) || errMsg('oauth_failed'));
      };
      showOAuthControls();
      say(status || signedOutMessage);
      return;
    }
    pane.innerHTML = '<section class="settings-group"><div class="settings-segmented" data-channels>'
      + '<button type="button" data-channel="wechat">' + escapeHtml(tr('微信扫码', 'WeChat QR')) + '</button>'
      + (caps.sms ? '<button type="button" data-channel="sms">' + escapeHtml(tr('手机号登录', 'Phone')) + '</button>' : '')
      + '</div><p class="hint">' + escapeHtml(tr('测试环境', 'Test environment')) + '</p>' + consentHtml()
      + '<div class="cloud-qr" data-qr hidden><img alt="' + escapeHtml(tr('微信登录二维码', 'WeChat sign-in QR code')) + '" width="176" height="176" hidden>'
      + '<button type="button" data-refresh-qr>' + escapeHtml(tr('获取二维码 / 刷新', 'Get / Refresh QR')) + '</button></div>'
      + '<form class="cloud-actions" data-sms-form hidden></form><p class="hint" role="status"></p></section>';
    const qr = pane.querySelector('[data-qr]');
    qr.hidden = selected !== 'wechat' || !caps.wechat;
    pane.querySelectorAll('[data-channel]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.channel === selected));
      button.onclick = () => {
        selected = button.dataset.channel;
        render();
      };
    });
    if (!qr.hidden) pane.querySelector('[data-refresh-qr]').onclick = beginQR;
    if (selected === 'sms') showCodeForm('sms');
    say(signedOutMessage || (selected === 'wechat' && !caps.wechat ? tr('微信扫码暂未开放。', 'WeChat QR sign-in is not available yet.') : ''));
  }

  let capabilitiesAt = 0;

  async function mount(element) {
    pane = element;
    selected = 'wechat';
    const capsFresh = Boolean(caps && Date.now() - capabilitiesAt < 120000);
    // Stale-while-revalidate: render cached account/login state immediately instead of blocking on a cloud roundtrip.
    if (capsFresh && (session || !caps.signed_in)) {
      render();
      if (caps.enabled && (session || caps.signed_in) && Date.now() - lastSessionAt >= 20000) {
        void verifySession();
      }
      return;
    }
    pane.innerHTML = '<p class="hint" role="status" data-account-loading>' + escapeHtml(tr('正在加载账号设置…', 'Loading account settings…')) + '</p>';
    const showMountError = message => {
      pane.innerHTML = '<section class="settings-group"><p class="hint" role="status">' + escapeHtml(message) + '</p>'
        + '<div class="btns" style="justify-content:flex-start"><button type="button" data-account-retry>' + escapeHtml(tr('重试', 'Retry')) + '</button></div></section>';
      const retryBtn = pane.querySelector('[data-account-retry]');
      if (retryBtn) retryBtn.onclick = () => void mount(element);
    };
    // Only cache provider availability. A CLI or another tab can switch the shared login.
    if (!capsFresh) {
      const ready = await api('capabilities');
      if (pane !== element || !currentView()) return;
      if (ready.error) {
        showMountError(errMsg(ready.error) || tr('请在运行 AnY 的设备上打开账号设置。', 'Open account settings on the computer running AnY.'));
        return;
      }
      caps = ready;
      capabilitiesAt = Date.now();
      if (!ready.signed_in && session) return signedOut('');
      updateAccountMenu();
    }
    if (!caps.enabled || (!session && !caps.signed_in)) {
      render();
      return;
    }
    const verified = await verifySession();
    if (pane !== element || !currentView()) return;
    if (!verified && (session || caps.signed_in)) return showMountError(errMsg('cloud_unavailable'));
    if (!verified || pane.querySelector('[data-account-loading]')) render();
  }

  async function tick(force = false) {
    if (!caps?.enabled || oauth) return;
    if (!force && session && Date.now() - lastSessionAt < 25000) return;
    if (await verifySession()) {
      if (profile?.enabled) scheduleSync(0);
    }
  }

  window.addEventListener('any:lang-changed', () => {
    updateAccountMenu();
    if (currentView()) render();
  });

  window.anyCloudAccount = {
    mount,
    listHosts: () => api('hosts'),
    resolveHost: host_ref => api('resolve_host', {host_ref}),
    getStatus,
    getSessionGeneration,
    getSessionRef,
    verifySession,
    setPreference: enqueue,
    start(integration) {
      hooks = integration;
      if (typeof window.anyDesktop?.getProtocolReturnEnabled === 'function') {
        protocolReturnReady = Promise.resolve(window.anyDesktop.getProtocolReturnEnabled())
          .then(enabled => {
            protocolReturnEnabled = Boolean(enabled);
            return protocolReturnEnabled;
          })
          .catch(() => false);
      }
      if (typeof window.anyDesktop?.onAuthReturn === 'function') {
        window.anyDesktop.onAuthReturn(payload => void handleAuthReturn(payload));
      }
      void api('capabilities').then(result => {
        if (result.enabled && !caps) {
          caps = result;
          capabilitiesAt = Date.now();
          updateAccountMenu();
          void tick();
        }
      });
      setInterval(() => void tick(), 30000);
      window.addEventListener('online', () => void tick());
      window.addEventListener('focus', () => void tick());
    },
  };
})();
