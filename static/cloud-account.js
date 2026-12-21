/* Optional account and preference synchronization. Cloud credentials stay in the local backend. */
(() => {
  const fields = ['theme', 'language'];
  const labels = { theme: '外观主题', language: '界面语言' };
  const oauthLabels = { google: 'Google', azure: 'Microsoft', github: 'GitHub' };
  const oauthIcons = {
    google: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.3h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.08 3.56-5.15 3.56-8.65z"/><path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.93-2.91l-3.87-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.71-4.95H1.29v3.1A12 12 0 0 0 12 24z"/><path fill="#FBBC05" d="M5.29 14.29A7.2 7.2 0 0 1 4.91 12c0-.79.14-1.56.38-2.29V6.61H1.29A12 12 0 0 0 0 12c0 1.94.46 3.77 1.29 5.39l4-3.1z"/><path fill="#EA4335" d="M12 4.76c1.76 0 3.34.61 4.59 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.61l4 3.1C6.23 6.87 8.88 4.76 12 4.76z"/></svg>',
    azure: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
    github: '<svg class="cloud-oauth-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5A11.5 11.5 0 0 0 .5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56v-2c-3.2.7-3.87-1.54-3.87-1.54-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.68 0-1.26.45-2.29 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11.02 11.02 0 0 1 5.78 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.8 1.19 1.83 1.19 3.09 0 4.41-2.69 5.38-5.26 5.67.42.36.79 1.07.79 2.16v3.2c0 .31.21.68.8.56A11.5 11.5 0 0 0 23.5 12 11.5 11.5 0 0 0 12 .5z"/></svg>',
  };
  const messages = {
    device_limit: '登录设备已达上限。请在已登录的设备上移除一台，再试一次。',
    invalid_code: '验证码有误或已过期，请核对后再试。',
    phone_taken: '这个手机号已绑定到其他测试账号。',
    sms_wait: '验证码已发送，请等待 60 秒后重试。',
    sms_failed: '测试短信暂时未能发送。',
    email_failed: '邮件暂时未能发送，请核对邮箱地址后重试。',
    auth_wait: '尝试次数过多，请稍后重试。',
    already_signed_in: '此设备已登录云账号。',
    browser_unavailable: '无法打开系统浏览器，请检查默认浏览器设置后重试。',
    oauth_cancelled: '已取消浏览器授权。',
    oauth_expired: '本次授权已过期，请重新发起登录。',
    oauth_failed: '浏览器授权失败，请重新发起登录。',
    invalid_callback: '无法验证浏览器授权结果，请重新发起登录。',
    channel_unavailable: '该登录通道暂未开放。',
    pair_account_unsupported: '请使用 Google、Microsoft、GitHub 或邮箱登录后，再添加设备。',
    reauth_required: '请先获取账号邮箱验证码。',
    reauth_unavailable: '此账号暂时无法通过邮箱验证，未下线设备。',
    device_unavailable: '目标设备已下线，或已不在设备列表中。',
    invalid_request: '请核对填写的内容。',
    cloud_unavailable: '暂时无法连接云服务，稍后会重试。',
  };
  let pane, hooks, caps, session, socket, socketKey, heartbeat, topicRef = 0;
  let qrTimer, qrGeneration = 0, syncTimer, syncRunning = false;
  const codeUntil = { sms: 0, email: 0 };
  let oauth;
  let protocolReturnEnabled = false;
  let protocolReturnReady = Promise.resolve(false);
  let selected = 'wechat', snapshot, profile, conflict, status = '';
  let signedOutMessage = '';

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
    session = null;
    snapshot = null;
    conflict = null;
    profile = null;
    lastMountAt = 0;
    devicesCache = null;
    devicesCacheAt = 0;
    caps && (caps.signed_in = false);
    status = signedOutMessage = message;
    closeSocket();
    updateAccountMenu();
    if (currentView()) render();
  }

  function accountDisplayLabel() {
    if (!session) return '本机用户';
    const raw = session.display_name || session.email || session.name || session.phone || session.account_label || '';
    const cleaned = String(raw).trim();
    return cleaned || 'AnY 账号';
  }

  function accountSecondaryEmail() {
    if (!session) return '';
    const email = String(session.email || '').trim();
    const primary = accountDisplayLabel();
    return email && email.toLowerCase() !== primary.toLowerCase() ? email : '';
  }

  function getStatus() {
    return {
      enabled: Boolean(caps?.enabled),
      signed_in: Boolean(session),
      label: accountDisplayLabel(),
      email: String(session?.email || '').trim(),
      display_name: String(session?.display_name || '').trim(),
    };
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
    if (!enabled && !active) {
      notifyStatusChange();
      return;
    }
    const label = accountDisplayLabel();
    const secondary = accountSecondaryEmail();
    if (entry) {
      const labelSpan = typeof entry.querySelector === 'function' ? entry.querySelector('.account-menu-label') : null;
      const entryText = active ? '账号与同步' : '登录 AnY 账号';
      if (labelSpan) labelSpan.textContent = entryText;
      else entry.textContent = entryText;
    }
    const nameEl = document.getElementById('accountName');
    const avatarEl = document.getElementById('accountAvatar');
    if (nameEl) {
      nameEl.textContent = label;
      nameEl.title = active
        ? ('当前云账号：' + label + (secondary ? ' (' + secondary + ')' : ''))
        : '未登录云账号（本地协作模式）';
    }
    if (avatarEl) {
      avatarEl.textContent = active ? (label.slice(0, 1).toUpperCase() || 'A') : '本';
    }
    notifyStatusChange();
  }

  async function api(action, data = {}) {
    let result;
    try {
      const response = await fetch('/api/cloud/account', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...data, action }),
      });
      result = await response.json();
    } catch (_) {
      result = { error: 'cloud_unavailable' };
    }
    if (result.error === 'signed_out' && (session || caps?.signed_in)) {
      signedOut('此设备的云账号已退出，可以继续使用本地功能。');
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

  async function verifySession() {
    const next = await api('session');
    if (next.error) return false;
    if (!session || session.account !== next.account) {
      profile = readProfile(next.account);
      snapshot = null;
      conflict = null;
    }
    session = next;
    if (caps) caps.signed_in = true;
    updateAccountMenu();
    watchSession(next);
    return true;
  }

  function applySnapshot(remote) {
    snapshot = remote;
    profile.baseline = remote.preferences;
    saveProfile();
    for (const key of fields) {
      if (!(key in profile.pending) && key in remote.preferences) hooks.apply(key, remote.preferences[key]);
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
        say(messages[remote.error] || '同步暂时中断。');
        scheduleSync(15000);
        return;
      }
      // Rebase edits to different fields. Keep same-field conflicts for the user to resolve.
      const colliding = fields.filter(key => changes[key] &&
        (remote.preferences[key] ?? null) !== changes[key].base &&
        remote.preferences[key] !== changes[key].value);
      if (colliding.length) {
        conflict = { remote, fields: colliding };
        say('另一台设备也修改了' + colliding.map(key => labels[key]).join('、') + '。请选择保留哪一份。');
        if (currentView()) showSyncControls();
        return;
      }
      const patch = Object.fromEntries(Object.entries(changes).map(([key, change]) => [key, change.value]));
      const result = Object.keys(patch).length
        ? await api('sync', { version: remote.version, preferences: patch })
        : remote;
      if (owner !== session?.account || local !== profile) return;
      if (result.error) {
        if (result.error !== 'conflict') say(messages[result.error] || '同步暂时中断。');
        scheduleSync(result.error === 'conflict' ? 500 : 15000);
        return;
      }
      for (const key of Object.keys(changes)) {
        if (profile.pending[key] === changes[key]) delete profile.pending[key];
        else if (profile.pending[key]) profile.pending[key].base = result.preferences[key] ?? null;
      }
      applySnapshot(result);
      if (Object.keys(profile.pending).length) scheduleSync();
      else if (Object.keys(changes).length) say('偏好已同步。');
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
      const msg = '请先阅读并勾选用户协议和隐私政策，再继续登录。';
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
    say('正在生成微信二维码…');
    const res = await api('qr_create', accepted);
    if (!currentView() || generation !== qrGeneration) return;
    if (!res.attempt) return say(messages[res.error] || '二维码暂时无法生成，请刷新重试。');
    const qr = pane.querySelector('[data-qr]');
    const image = qr.querySelector('img');
    if (res.image?.startsWith('https://mp.weixin.qq.com/cgi-bin/showqrcode?')) {
      image.src = res.image;
      image.hidden = false;
    } else {
      image.removeAttribute('src');
      image.hidden = true;
    }
    say('请用微信扫描二维码。');
    async function poll() {
      if (!currentView() || generation !== qrGeneration) return;
      if (Date.now() >= Date.parse(res.expires)) return say('二维码已过期，请点击刷新。');
      const result = await api('qr_poll', { attempt: res.attempt });
      if (generation !== qrGeneration) return;
      if (result.signed_in) return await loginComplete();
      if (result.status === 'expired') return say('二维码已过期，请点击刷新。');
      if (result.error && result.error !== 'cloud_unavailable') return say(messages[result.error] || '登录未完成，请刷新重试。');
      if (result.status === 'scanned') say('已扫码，请在微信中确认登录。');
      if (result.error) say('暂时无法获取扫码状态，正在重试。');
      qrTimer = setTimeout(poll, 1800);
    }
    qrTimer = setTimeout(poll, 1000);
  }

  async function loginComplete() {
    if (caps) caps.signed_in = true;
    signedOutMessage = '';
    status = '';
    if (await verifySession()) {
      if (currentView()) render();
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
    say('正在打开系统浏览器…');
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
      ? '请在打开的浏览器中完成授权，完成后将自动返回 AnY。'
      : '请在系统浏览器中完成授权，然后返回 AnY。');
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
      say('已登录 AnY 云账号。');
    } else {
      let msg = messages[result.error] || messages.oauth_failed;
      if (attempt.portWarning && (result.error === 'oauth_expired' || result.error === 'oauth_failed')) {
        msg += '（当前本机端口非默认 8765，请确认没有其他 AnY 实例占用端口）';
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
        say('已登录 AnY 云账号。');
      } else if (result.error) {
        say(messages[result.error] || messages.oauth_failed);
      }
    }
  }

  function showCodeForm(channel, bind = false) {
    const email = channel === 'email';
    const form = pane.querySelector(email ? '[data-email-form]' : '[data-sms-form]');
    form.hidden = false;
    const address = email
      ? '<label>邮箱地址<input name="address" type="email" autocomplete="email" maxlength="254" required></label>'
      : '<label>手机号<input name="phone" type="tel" autocomplete="tel" placeholder="+86 及手机号" required></label>';
    form.innerHTML = (email ? '<fieldset class="cloud-actions" data-email-fields>' : '') + address
      + '<label>验证码<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="' + (email ? '[0-9]{6,10}' : '[0-9]{6}') + '" maxlength="' + (email ? '10' : '6') + '"></label>'
      + '<button type="button" data-send-code>获取验证码</button>'
      + '<button type="submit" class="pri">' + (bind ? '绑定手机号' : '登录') + '</button>'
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
      send.textContent = remaining ? remaining + ' 秒后重发' : '获取验证码';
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
      if (form.isConnected && !oauth) say(result.ok ? '验证码已发送。' : (messages[result.error] || '发送失败。'));
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (busy || oauth) return;
      const accepted = permission();
      if (!accepted) return;
      const code = form.elements.code.value.trim();
      if (!(email ? /^\d{6,10}$/ : /^\d{6}$/).test(code)) return say(email ? '请输入 6 至 10 位邮箱验证码。' : '请输入 6 位验证码。');
      busy = send.disabled = submit.disabled = true;
      const result = await api(bind ? 'sms_bind' : channel + '_verify', { ...accepted, ...destination(), code });
      if (result.signed_in || result.ok) await loginComplete();
      else if (form.isConnected && !oauth) say(messages[result.error] || '验证码校验失败。');
      busy = submit.disabled = false;
      countdown();
    };
    countdown();
  }

  const consentOrigin = document.querySelector('meta[name="any-browser-origin"]')?.content || '';
  const consent = '<label class="cloud-consent"><input type="checkbox" data-consent>我已阅读并同意'
    + ' <a href="' + consentOrigin + '/static/cloud-terms.html" target="_blank" rel="noopener">用户协议</a>及'
    + ' <a href="' + consentOrigin + '/static/cloud-privacy.html" target="_blank" rel="noopener">隐私政策</a></label>';

  function showSyncControls() {
    const box = currentView() && pane.querySelector('[data-sync]');
    if (!box || !profile) return;
    box.innerHTML = profile.enabled
      ? '<button type="button" data-pause-sync>暂停同步</button>'
      : '<button type="button" class="pri" data-enable-sync>同意同步偏好</button>';
    if (!profile.enabled) {
      box.querySelector('button').onclick = async () => {
        const localProfile = profile;
        const remote = await api('preferences');
        if (remote.error || profile !== localProfile || !profile) {
          if (remote.error !== 'signed_out') say(messages[remote.error] || '暂时无法读取云偏好。');
          return;
        }
        profile.enabled = true;
        applySnapshot(remote);
        if (remote.version === 0) for (const key of fields) enqueue(key, hooks.read(key));
        say(remote.version ? '已恢复云端偏好。' : '正在同步当前偏好。');
        showSyncControls();
      };
    } else {
      box.querySelector('button').onclick = () => {
        profile = { enabled: false, pending: {}, baseline: {} };
        conflict = null;
        saveProfile();
        showSyncControls();
        say('已暂停同步。');
      };
    }
    if (!conflict) return;
    box.insertAdjacentHTML('beforeend', '<div class="cloud-actions"><button type="button" data-keep>保留此设备的修改</button>'
      + '<button type="button" data-use-cloud>使用云端修改</button></div>');
    function resolve(keep) {
      const pending = conflict;
      for (const key of pending.fields) {
        if (keep) profile.pending[key].base = pending.remote.preferences[key] ?? null;
        else delete profile.pending[key];
      }
      conflict = null;
      saveProfile();
      say('正在同步…');
      showSyncControls();
      scheduleSync(0);
    }
    box.querySelector('[data-keep]').onclick = () => resolve(true);
    box.querySelector('[data-use-cloud]').onclick = () => resolve(false);
  }

  let devicesCache = null;
  let devicesCacheAt = 0;
  const DEVICES_TTL = 180000;   // 设备列表 3 分钟内重开不重新拉取；刷新按钮与变更操作强制更新

  function paintDevices(list, available) {
    list.replaceChildren();
    pane.querySelector('[data-device-limit]').textContent = '已登录 ' + available.devices.length + ' / ' + available.limit + ' 台设备';
    for (const row of available.devices) {
      const item = document.createElement('li');
      const name = document.createElement('span');
      name.textContent = row.name + (row.current ? '（当前设备）' : '');
      item.append(name);
      if (row.last_seen) {
        const seen = document.createElement('small');
        seen.textContent = '最近活跃 ' + new Date(row.last_seen).toLocaleString();
        item.append(seen);
      }
      if (row.current) pane.querySelector('[data-device-name]').elements.name.value = row.name;
      else {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.textContent = '下线';
        remove.setAttribute('aria-label', '下线 ' + row.name);
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            const ok = await window.uiConfirm('首次下线需要邮箱验证，10 分钟内可免重复验证。设备「' + row.name + '」需要重新登录云账号。', {
              title: '下线云账号设备', confirmText: '确认下线', danger: true,
            });
            if (!ok) return;
            const sent = await api('revoke_prepare', { id: row.id });
            if (!sent.ok) return say(messages[sent.error] || '暂时无法发送验证邮件。');
            const code = sent.verified ? '' : await window.uiPrompt('请输入账号邮箱中的验证码。', {
              title: '验证并下线「' + row.name + '」', confirmText: '验证并下线',
            });
            if (typeof code !== 'string') return;
            const result = await api('revoke', { id: row.id, code: code.trim() });
            if (!result.ok) return say(messages[result.error] || '下线失败。');
            await showDevices(true);
            say('设备已下线。');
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
    if (!list) return;
    if (!force && devicesCache && Date.now() - devicesCacheAt < DEVICES_TTL) {
      paintDevices(list, devicesCache);
      return;
    }
    const available = await api('devices');
    if (!list.isConnected || !currentView()) return;
    if (!Array.isArray(available.devices)) {
      if (available.error !== 'signed_out') say(messages[available.error] || '无法读取登录设备。');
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
      clearTimeout(expiry);
      output.replaceChildren();
      button.disabled = true;
      const result = await api('pair_create');
      if (!button.isConnected) return;
      button.disabled = false;
      if (!result.url) return say(messages[result.error] || '暂时无法生成设备配对码。');
      const instructions = document.createElement('p');
      instructions.textContent = '用手机相机扫码，再登录与这台电脑相同的 AnY 账号。配对码 10 分钟内可使用一次。连接主机还需要单独授权。';
      const qr = document.createElement('div');
      qr.className = 'connection-qr';
      qr.setAttribute('aria-label', '账号设备配对二维码');
      if (typeof QRCode === 'function') {
        try {
          new QRCode(qr, { text: result.url, width: 200, height: 200, correctLevel: QRCode.CorrectLevel.M });
        } catch (_) { qr.textContent = '二维码生成失败，请复制下面的链接。'; }
      }
      const link = document.createElement('input');
      link.readOnly = true;
      link.value = result.url;
      link.setAttribute('aria-label', '账号设备配对链接');
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.textContent = '复制链接';
      copy.onclick = async () => {
        try {
          await copyText(result.url);
          copy.textContent = '已复制';
        } catch (_) { link.select(); }
      };
      output.append(instructions, qr, link, copy);
      button.textContent = '生成新配对码';
      say('');
      expiry = setTimeout(() => {
        if (output.isConnected) output.textContent = '配对码已过期，请生成新码。';
      }, Math.max(0, Date.parse(result.expires) - Date.now()));
    };
  }

  function render() {
    clearTimeout(qrTimer);
    qrGeneration += 1;
    if (!caps?.enabled) {
      pane.innerHTML = '<section class="settings-group"><p class="hint">云账号暂未开放。你可以直接使用本地协作。</p></section>';
      return;
    }
    if (pane.id === 'settingsLoginDevices') {
      if (!session) {
        pane.innerHTML = '<section class="settings-group"><p>登录后可查看在哪些设备上使用了 AnY 账号。</p>'
          + '<button type="button" data-login>登录 AnY 账号</button><p role="status"></p></section>';
        pane.querySelector('[data-login]').onclick = () => window.openAppSettings('cloud');
        say(signedOutMessage);
        return;
      }
      pane.innerHTML = '<section class="settings-group"><h4>账号登录设备</h4>'
        + '<p class="hint">退出账号会停止这台设备的同步。若要断开它与本机的连接，请在「本机访问」中撤销授权。</p><p data-device-limit></p>'
        + (caps.pairing ? '<div class="cloud-actions"><button type="button" data-pair-create>添加登录设备</button>'
          + '<button type="button" data-refresh-devices>刷新设备列表</button></div><div class="cloud-pairing" data-pair-output></div>' : '')
        + '<form class="cloud-actions" data-device-name><label>此设备名称<input name="name" maxlength="60" required></label>'
        + '<button type="submit">保存名称</button></form><ul class="cloud-devices" data-devices></ul><p class="hint" role="status"></p></section>';
      const nameForm = pane.querySelector('[data-device-name]');
      nameForm.onsubmit = async event => {
        event.preventDefault();
        const result = await api('rename', { name: nameForm.elements.name.value });
        if (result.ok) await showDevices(true);
        if (result.error !== 'signed_out') say(result.ok ? '设备名称已保存。' : messages[result.error] || '名称未保存。');
      };
      bindDevicePairing();
      void showDevices();
      return;
    }
    if (session) {
      const displayLabel = accountDisplayLabel();
      const secondaryEmail = accountSecondaryEmail();
      const avatarChar = displayLabel.slice(0, 1).toUpperCase() || 'A';
      pane.innerHTML = (caps.test ? '<p class="hint">测试环境</p>' : '')
        + '<section class="cloud-profile-card" aria-label="当前云账号">'
        + '<div class="cloud-profile-avatar" aria-hidden="true">' + escapeHtml(avatarChar) + '</div>'
        + '<div class="cloud-profile-meta">'
        + '<div class="cloud-profile-name">' + escapeHtml(displayLabel) + '</div>'
        + (secondaryEmail ? '<div class="cloud-profile-sub">' + escapeHtml(secondaryEmail) + '</div>' : '')
        + '<span class="cloud-profile-badge">已登录</span>'
        + '</div></section>'
        + '<section class="settings-group"><button type="button" data-manage-logins>管理账号登录设备</button></section>'
        + '<section class="settings-group"><h4>偏好同步</h4><p class="hint">同步外观主题与界面语言。云端已有偏好时，本机将采用云端设置。</p>'
        + '<div data-sync></div></section>'
        + (!caps.email && caps.sms && !session.phone_bound ? '<details class="settings-group"><summary>绑定手机号</summary>'
          + consent + '<form class="cloud-actions" data-sms-form></form></details>' : '')
        + '<button type="button" data-logout>退出云账号</button><p class="hint" role="status"></p>';
      pane.querySelector('[data-manage-logins]').onclick = () => window.openAppSettings('personal', 'logins');
      pane.querySelector('[data-logout]').onclick = async () => {
        const result = await api('logout');
        if (result.ok) signedOut('已退出云账号。');
        else if (result.error !== 'signed_out') say(messages[result.error] || '暂时无法退出，请重试。');
      };
      if (!caps.email && caps.sms && !session.phone_bound) showCodeForm('sms', true);
      showSyncControls();
      say(status);
      return;
    }
    if (caps.email) {
      const buttons = Object.entries(oauthLabels).filter(([provider]) => caps.oauth?.includes(provider))
        .map(([provider, label]) => '<button type="button" class="cloud-oauth-btn" data-oauth-provider="' + provider + '">'
          + (oauthIcons[provider] || '') + '<span>使用 ' + label + ' 登录</span></button>').join('');
      pane.innerHTML = '<section class="settings-group" data-supabase-login>'
        + '<p class="hint">登录 AnY 云账号，用于多设备管理、偏好同步及即将开放的 AnY 加密云中继。本地多 AI 协作仍可免登录使用。</p>' + consent
        + '<div class="cloud-oauth-grid">' + buttons + '</div>'
        + '<div class="cloud-actions">'
        + '<button type="button" data-email-toggle aria-expanded="false">邮箱验证码</button>'
        + '<button type="button" data-oauth-cancel hidden>取消浏览器授权</button></div>'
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
        else if (result.error !== 'oauth_expired' && oauth === attempt) say(messages[result.error] || messages.oauth_failed);
      };
      showOAuthControls();
      say(status || signedOutMessage);
      return;
    }
    pane.innerHTML = '<section class="settings-group"><div class="settings-segmented" data-channels>'
      + '<button type="button" data-channel="wechat">微信扫码</button>'
      + (caps.sms ? '<button type="button" data-channel="sms">手机号登录</button>' : '')
      + '</div><p class="hint">测试环境 · 也可继续免登录使用 AnY。</p>' + consent
      + '<div class="cloud-qr" data-qr hidden><img alt="微信登录二维码" width="176" height="176" hidden>'
      + '<button type="button" data-refresh-qr>获取二维码 / 刷新</button></div>'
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
    say(signedOutMessage || (selected === 'wechat' && !caps.wechat ? '微信扫码暂未开放。' : ''));
  }

  let lastMountAt = 0;
  const MOUNT_TTL = 120000;   // 2 分钟内重复打开直接用已验证状态渲染，不再闪加载

  async function mount(element) {
    pane = element;
    selected = 'wechat';
    if (caps && Date.now() - lastMountAt < MOUNT_TTL) {
      lastMountAt = Date.now();
      render();
      return;
    }
    pane.innerHTML = '<p class="hint" role="status">正在加载账号设置…</p>';
    const ready = await api('capabilities');
    if (pane !== element || !currentView()) return;
    if (ready.error) {
      say(messages[ready.error] || '请在运行 AnY 的设备上打开账号设置。');
      return;
    }
    caps = ready;
    updateAccountMenu();
    if (ready.signed_in) await verifySession();
    lastMountAt = Date.now();
    if (pane === element && currentView()) render();
  }

  async function tick() {
    if (caps?.signed_in && await verifySession()) {
      if (profile?.enabled) scheduleSync(0);
    }
  }

  window.anyCloudAccount = {
    mount,
    listHosts: () => api('hosts'),
    getStatus,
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
