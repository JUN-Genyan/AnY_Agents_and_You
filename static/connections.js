// Guided onboarding. Credentials stay in this modal's memory and never in localStorage.
let connectionWizard = null, connectionSequence = 0;
const connConfirm = (m, o) => typeof uiConfirm === 'function' ? uiConfirm(m, o) : Promise.resolve(confirm(m));
function connectionBrowserOrigin(){return document.querySelector('meta[name=any-browser-origin]')?.content||location.origin;}
async function checkConnectionBackend(signal) {
  let info;
  try {
    const response = await fetch('/api/server/info', {signal});
    if (!response.ok) throw Error();
    info = await response.json();
  } catch (e) { if (signal && signal.aborted) throw e; throw Error('无法连接 AnY 后台，请重新打开 AnY 后重试。'); }
  const expectedVersion = typeof document !== 'undefined' ? (document.querySelector('meta[name=rt-version]')?.content || '') : '';
  const expectedRevRaw = typeof document !== 'undefined' ? (document.querySelector('meta[name=rt-api-rev]')?.content || '') : '';
  const expectedRev = /^\d+$/.test(expectedRevRaw) ? Number(expectedRevRaw) : 3;
  const validApp = info.app === 'AI Bridge' || info.brand === 'AnY';
  const validSemver = /^\d+\.\d+\.\d+/.test(String(info.version || ''));
  const versionMismatch = !validSemver || (expectedVersion && expectedVersion !== '__RT_VERSION__' && info.version !== expectedVersion);
  if (!validApp || info.api_revision !== expectedRev || versionMismatch)
    throw Error('界面与后台版本不一致。请重新打开最新的 AnY，再刷新此页面。');
  return info;
}
function hostFromUrl(value) {
  try { return new URL(value).hostname.replace(/^\[|\]$/g, '').toLowerCase(); } catch (e) { return ''; }
}
function isLoopbackHost(host) {
  return ['127.0.0.1', 'localhost', '::1'].includes(host);
}
function connectionDefaultBase(type, info, origin) {
  if (!['user', 'external', 'mydevice'].includes(type)) return origin;
  const host = hostFromUrl(origin);
  if (!host) return origin;
  // When already using a remote address, it is the only address known to
  // work from this device; replacing it with the server's LAN breaks tunnels.
  if (!isLoopbackHost(host)) return origin;
  const preferred = info && info.preferred_public_base;
  if (preferred) return preferred;
  const serve = info && info.tailscale_serve_url;
  const ts = info && info.tailscale_url;
  const lan = info && info.lan_url;
  // 优先自动选择 HTTPS 入口（如 Tailscale HTTPS），不再默认走明文 HTTP。
  for (const candidate of [serve, ts, lan]) {
    if (candidate && candidate.startsWith('https://')) return candidate;
  }
  // 都没有 HTTPS 时：同 WiFi 默认局域网，没有局域网才用 Tailscale。
  if (type === 'mydevice') return lan || ts || origin;
  return lan || ts || origin;
}
function connectionBaseWarning(base) {
  try {
    const host = new URL(base).hostname.replace(/^\[|\]$/g, '');
    if (['127.0.0.1', 'localhost', '::1'].includes(host)) return '这是本机地址，只有这台电脑能打开；手机和别的设备连不上。';
  } catch (e) { return '地址格式不对，请填写完整地址，例如 http://192.168.1.5:8766。'; }
  return '';
}
const CONNECTION_TYPES = {
  mydevice: ['我的设备', '管理已连接的手机、平板和远程电脑，或通过二维码与 6 位验证码接入新设备。', uiIcon('device')],
  local: ['本机 Harness', '接入运行在这台设备上的 CLI 或桌面软件。', uiIcon('terminal')],
  external: ['其他设备上的 Harness', '先填写对方能打开的 AnY 地址，再选择那台设备上的 CLI 或桌面端。', uiIcon('device')],
  http: ['HTTP 服务', '填写你自己的 Harness 服务地址，由本应用主动调用并测试回复。', uiIcon('link')],
  user: ['邀请加入会话', '生成邀请链接或二维码，让其他人加入指定会话。', uiIcon('user')]
};
const DEVICE_LINK_DURATIONS = [
  ['300', '5 分钟'], ['900', '15 分钟'], ['3600', '1 小时'], ['86400', '24 小时'],
  ['604800', '7 天'], ['1209600', '14 天'], ['2592000', '30 天'],
  ['5184000', '60 天'], ['7776000', '90 天'], ['never', '永不过期'],
];
function deviceDurationOptions(network) {
  const selected = String(network?.device_ttl_seconds || 2592000);
  const allowed = network?.device_ttl_options;
  return DEVICE_LINK_DURATIONS.filter(([value]) => !allowed || value === 'never' || allowed.includes(Number(value)))
    .map(([value, label]) => '<option value="' + value + '"' + (value === selected ? ' selected' : '') + '>' + label + '</option>').join('');
}
function stopConnectionWizard() {
  if (connectionWizard) {
    clearInterval(connectionWizard.timer);
    clearInterval(connectionWizard.pendingTimer);
    if (connectionWizard.controller) connectionWizard.controller.abort();
    connectionWizard.token = '';
    connectionWizard.form.serviceKey = '';
  }
  connectionWizard = null;
}
function connectionModalChanged() {
  const box = document.getElementById('connectionWizard');
  if (connectionWizard && (!box || box.dataset.flow !== String(connectionWizard.seq))) stopConnectionWizard();
}
function snapshotConnectionWizard(w) {
  captureConnectionForm(w);
  return {
    step: w.step,
    type: w.type,
    page: w.page,
    device: w.device,
    detected: w.detected,
    initialContact: w.initialContact,
    legacyDirect: w.legacyDirect,
    id: w.id,
    base: w.base,
    localChoice: w.localChoice,
    saved: w.saved,
    memberMode: w.memberMode,
    target: w.target,
    project: w.project,
    info: w.info,
    status: w.status,
    member: w.member,
    token: w.token,
    form: {...w.form, serviceKey: ''},
    permissions: {...w.permissions},
  };
}
function restoreConnectionWizard(snapshot) {
  stopConnectionWizard();
  const w = {
    ...snapshot,
    seq: ++connectionSequence,
    form: {...(snapshot.form || {})},
    permissions: {...(snapshot.permissions || {})},
    controller: new AbortController(),
    busy: false,
  };
  connectionWizard = w;
  renderConnectionWizard();
}
async function connectionGet(url) {
  const response = await fetch(url);
  let data = {};
  try { data = await response.json(); } catch (e) {}
  return [response.ok, data];
}
function findDuplicateActiveDevice(devices, name) {
  const needle = String(name || '').trim().toLowerCase();
  if (!needle) return null;
  return (Array.isArray(devices) ? devices : []).find(
    d => d && !d.expired && String(d.label || '').trim().toLowerCase() === needle
  ) || null;
}
function nextUniqueDeviceLabel(devices, name) {
  const base = String(name || '').trim() || '我的设备';
  const used = new Set((Array.isArray(devices) ? devices : []).filter(d => d && !d.expired).map(d => String(d.label || '').trim().toLowerCase()));
  if (!used.has(base.toLowerCase())) return base;
  for (let i = 2; i < 100; i++) {
    const candidate = base.slice(0, Math.max(1, 40 - (' (' + i + ')').length)).trimEnd() + ' (' + i + ')';
    if (!used.has(candidate.toLowerCase())) return candidate;
  }
  return base;
}
function updateDeviceDuplicateHint(w) {
  const hintEl = document.getElementById('connDeviceDupHint');
  const input = document.getElementById('connDeviceName');
  if (!hintEl || !input) return;
  const name = input.value.trim();
  const dup = findDuplicateActiveDevice(w.devices || [], name);
  if (!dup) {
    hintEl.hidden = true;
    hintEl.textContent = '';
    return;
  }
  const suggested = nextUniqueDeviceLabel(w.devices || [], name);
  hintEl.hidden = false;
  hintEl.textContent = '已存在名为「' + dup.label + '」的设备。连接时可选择替换并重连旧设备（保留权限），或自动命名为「' + suggested + '」。';
}
function renderPendingLoginRequests(box, requests, options) {
  if (!box) return;
  const opts = options || {};
  const list = Array.isArray(requests) ? requests : [];
  const local = deviceCanManageLocally();
  if (!list.length) {
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  box.hidden = false;
  box.innerHTML = '<div class="pending-login-section"><h4>待确认的设备登录请求（' + list.length + '）</h4>'
    + '<p class="hint">请核对新设备屏幕上显示的 6 位验证码。陌生设备的请求直接点「拒绝」即可。</p>'
    + list.map(req => {
      const dup = req.duplicate_device;
      const source = (req.kind === 'pair' ? '配对链接' : '地址登录' + (req.source ? ' · ' + req.source : ''))
        + (req.expires ? ' · ' + new Date(req.expires * 1000).toLocaleTimeString() + ' 到期' : '');
      const dupHtml = dup
        ? '<div class="pending-dup-choices" data-pending-dup="' + esc(req.id) + '">'
          + '<label><input type="radio" name="dup_' + esc(req.id) + '" value="replace"><span>替换并重连已有的「' + esc(dup.label) + '」（' + esc(dup.id) + '，保留原权限，旧凭证失效）</span></label>'
          + '<label><input type="radio" name="dup_' + esc(req.id) + '" value="new" checked><span>作为新设备添加（自动命名为「' + esc(req.suggested_label || (req.label + ' (2)')) + '」）</span></label>'
          + '</div>'
        : '';
      return '<div class="pending-login-card" data-pending-card="' + esc(req.id) + '">'
        + '<div class="pending-login-head"><b>「' + esc(req.label) + '」正在请求设备用户登录</b><small>' + esc(source.replace(/^ · /, '')) + '</small></div>'
        + dupHtml
        + '<div class="pending-login-form">'
        + '<input type="text" inputmode="numeric" maxlength="7" placeholder="输入 6 位验证码" data-pending-code="' + esc(req.id) + '">'
        + (local ? '' : '<input type="password" placeholder="远程审批密钥" autocomplete="off" data-pending-key="' + esc(req.id) + '">')
        + '<button type="button" class="pri" data-pending-approve="' + esc(req.id) + '"' + (dup ? ' data-dup-id="' + esc(dup.id) + '"' : '') + '>允许登录</button>'
        + '<button type="button" data-pending-reject="' + esc(req.id) + '">拒绝</button>'
        + '</div>'
        + '<p class="ext-error pending-login-err" data-pending-err="' + esc(req.id) + '" role="alert"></p>'
        + '</div>';
    }).join('')
    + '</div>';
  if (typeof box.querySelectorAll !== 'function') return;
  box.querySelectorAll('[data-pending-approve]').forEach(btn => {
    btn.onclick = async () => {
      const reqId = btn.dataset.pendingApprove;
      const codeInput = box.querySelector('[data-pending-code="' + reqId + '"]');
      const keyInput = box.querySelector('[data-pending-key="' + reqId + '"]');
      const errEl = box.querySelector('[data-pending-err="' + reqId + '"]');
      const code = (codeInput ? codeInput.value : '').trim();
      if (!code) { if (errEl) errEl.textContent = '请输入新设备上显示的 6 位验证码'; if (codeInput) codeInput.focus(); return; }
      const dupChoice = box.querySelector('input[name="dup_' + reqId + '"]:checked')?.value || 'new';
      const replaceId = (dupChoice === 'replace' && btn.dataset.dupId) ? btn.dataset.dupId : '';
      btn.disabled = true;
      if (errEl) errEl.textContent = '';
      const [ok, result] = await post('/api/devices/pending/approve', {
        id: reqId,
        check: code,
        ...(replaceId ? {replace_device_id: replaceId} : {}),
        ...(keyInput && keyInput.value.trim() ? {approval_key: keyInput.value.trim()} : {}),
      });
      if (!ok) {
        if (errEl) errEl.textContent = (result && result.error) || '确认失败，请核对 6 位验证码';
        btn.disabled = false;
        return;
      }
      if (typeof opts.onChanged === 'function') await opts.onChanged();
    };
  });
  box.querySelectorAll('[data-pending-reject]').forEach(btn => {
    btn.onclick = async () => {
      const reqId = btn.dataset.pendingReject;
      btn.disabled = true;
      const [ok, result] = await post('/api/devices/pending/reject', {id: reqId});
      if (!ok) {
        btn.disabled = false;
        box.querySelector('[data-pending-err="' + reqId + '"]').textContent = result?.error || '拒绝失败，请刷新后重试';
        return;
      }
      if (typeof opts.onChanged === 'function') await opts.onChanged();
    };
  });
}
async function renderDeviceSetup(w) {
  const select = document.getElementById('connDeviceBase');
  const custom = document.getElementById('connDeviceCustomBase');
  const hint = document.getElementById('connDeviceBaseHint');
  const options = [];
  if (w.info && w.info.custom_base_url && w.info.network_mode === 'custom_domain') {
    options.push([w.info.custom_base_url, '自定义域名（当前首选主入口）']);
  }
  if (w.info && w.info.tailscale_serve_url) options.push([w.info.tailscale_serve_url, 'Tailscale HTTPS（推荐，免端口加密直连）']);
  if (w.info && w.info.lan_url) {
    const label = w.info.lan_url.startsWith('https://')
      ? '局域网 HTTPS（同一个 WiFi）'
      : '局域网 HTTP（同一个 WiFi，未加密）';
    options.push([w.info.lan_url, label]);
  }
  if (w.info && w.info.tailscale_url) {
    const label = w.info.tailscale_url.startsWith('https://')
      ? 'Tailscale HTTPS（加密访问）'
      : 'Tailscale（对方也登录同一 Tailscale）';
    options.push([w.info.tailscale_url, label]);
  }
  options.sort((a, b) => (b[0].startsWith('https://') ? 1 : 0) - (a[0].startsWith('https://') ? 1 : 0));
  options.push([connectionBrowserOrigin(), '当前地址（仅这台电脑）']);
  const deduped = [];
  const seenBase = new Set();
  for (const item of options) {
    if (!seenBase.has(item[0])) { seenBase.add(item[0]); deduped.push(item); }
  }
  select.innerHTML = deduped.map(([value, label]) => '<option value="' + esc(value) + '">' + esc(label) + '</option>').join('')
    + '<option value="__custom__">自定义 HTTPS 地址</option>';
  const known = deduped.some(([value]) => value === w.base);
  select.value = known ? w.base : '__custom__';
  custom.value = known ? '' : w.base;
  custom.hidden = known;
  const localOpen = isLoopbackHost(hostFromUrl(connectionBrowserOrigin()));
  const hasHttps = deduped.some(([value]) => value.startsWith('https://'));
  const showHint = () => {
    const issue = connectionBaseWarning(w.base);
    const httpNonLoopback = w.base && w.base.startsWith('http://') && !isLoopbackHost(hostFromUrl(w.base));
    const hostHint = (w.info && w.info.hostname_hint && w.base && w.base.includes(w.info.hostname_hint.hostname))
      ? ' ' + w.info.hostname_hint.message : '';
    hint.textContent = (issue || (httpNonLoopback && hasHttps
      ? '当前选的是明文 HTTP 地址；建议改用上方的 HTTPS 地址，可避免浏览器提示「不安全」并保护凭证。'
      : (localOpen
        ? '本机界面用的 ' + new URL(connectionBrowserOrigin()).host + ' 只有这台电脑能打开；手机 / 其他设备请尽量固定用同一个 HTTPS 或局域网地址打开，混用端口或 HTTP/HTTPS 会导致手机要求重新登录。'
        : '用要接入的设备扫描二维码或打开链接；以后尽量固定用同一个地址访问。'))) + hostHint;
    hint.classList.toggle('warn', !!issue);
  };
  select.onchange = () => {
    custom.hidden = select.value !== '__custom__';
    w.base = select.value === '__custom__' ? custom.value.trim().replace(/\/+$/, '') : select.value;
    showHint();
  };
  custom.oninput = () => { w.base = custom.value.trim().replace(/\/+$/, ''); showHint(); };
  showHint();
  const nameInput = document.getElementById('connDeviceName');
  if (nameInput) nameInput.oninput = () => { w.form.deviceName = nameInput.value; updateDeviceDuplicateHint(w); };
  document.getElementById('connDeviceCreate').onclick = () => generateDeviceCode(w);
  const openNetBtn = document.getElementById('connOpenNetworkSettings');
  if (openNetBtn && typeof openAppSettings === 'function') {
    openNetBtn.onclick = () => {
      if (typeof pushModalBack === 'function') pushModalBack(() => startConnectionWizard('', 'mydevice'));
      openAppSettings('network');
    };
  }
  const openRecoveryBtn = document.getElementById('connOpenRecoverySettings');
  if (openRecoveryBtn && typeof openAppSettings === 'function') {
    openRecoveryBtn.onclick = () => {
      if (typeof pushModalBack === 'function') pushModalBack(() => startConnectionWizard('', 'mydevice'));
      openAppSettings('cloud');
    };
  }

  const refreshDevicesState = async () => {
    const [ok, data] = await connectionGet('/api/devices');
    if (!ok) throw Error(data.error || '读取设备失败');
    if (!wizardCurrent(w) || w.type !== 'mydevice' || w.step !== 2) return;
    w.account = data.account;
    w.devices = data.devices || [];
    w.rooms = data.rooms || [];
    w.pendingRequests = data.pending_requests || [];
    renderPendingLoginRequests(document.getElementById('connPendingRequests'), w.pendingRequests, {
      onChanged: async () => {
        await refreshDevicesState();
        if (typeof refreshContacts === 'function') await refreshContacts();
      },
    });
    updateDeviceDuplicateHint(w);
    const pause = document.getElementById('connDevicePause');
    if (pause) {
      pause.hidden = !(data.can_manage && !data.dispatch_frozen);
      pause.onclick = async () => {
        if (!await connConfirm('暂停所有已连接设备的派活，并停止它们发起的任务？', {title:'暂停远程派活'})) return;
        const [pOk, result] = await post('/api/devices/pause', {});
        if (!pOk) return wizardError(result.error || '暂停失败');
        await refreshDevicesState();
      };
    }
    const resume = document.getElementById('connDeviceResume');
    if (resume) {
      resume.hidden = !data.dispatch_frozen;
      resume.onclick = async () => {
        if (!await connConfirm('重新允许已确认的设备在这台电脑上派活？', {title:'恢复远程派活'})) return;
        const [rOk, result] = await post('/api/devices/resume', {});
        if (!rOk) return wizardError(result.error || '恢复失败');
        await refreshDevicesState();
      };
    }
    renderDeviceList(w);
  };

  try {
    await refreshDevicesState();
    clearInterval(w.pendingTimer);
    w.pendingTimer = setInterval(async () => {
      if (!wizardCurrent(w) || w.type !== 'mydevice' || w.step !== 2) { clearInterval(w.pendingTimer); return; }
      const box = document.getElementById('connPendingRequests');
      if (box && box.contains(document.activeElement)) return;
      try {
        const [ok, res] = await connectionGet('/api/devices/pending');
        if (!ok || !wizardCurrent(w)) return;
        const nextReqs = res.requests || [];
        const sig = JSON.stringify(nextReqs.map(r => [r.id, r.label, r.duplicate_device?.id || '']));
        if (sig !== w.pendingSig) {
          w.pendingSig = sig;
          w.pendingRequests = nextReqs;
          renderPendingLoginRequests(box, nextReqs, {
            onChanged: async () => {
              w.pendingSig = '';
              await refreshDevicesState();
              if (typeof refreshContacts === 'function') await refreshContacts();
            },
          });
        }
      } catch (e) {}
    }, 3000);
  } catch (error) {
    const list = document.getElementById('connDeviceList');
    if (wizardCurrent(w) && list) list.textContent = error.message;
  }
}
function bindCloudHostControls(w, state) {
  const info = document.getElementById('connCloudHostStatus');
  if (!info) return;
  info.textContent = state?.linked ? (state.online ? '已登记，恢复状态已同步' : '已登记，正在等待云端验证') : '此主机尚未登记';
  const bind = document.getElementById('connCloudHostBind');
  bind.disabled = !!state?.linked;
  bind.onclick = async () => {
    const approval = document.getElementById('connCloudHostApproval').value.trim();
    const [ok,result] = await post('/api/devices/cloud/bind', {approval});
    if (!ok) return wizardError(result.error || '登记失败');
    if (!wizardCurrent(w)) return;
    info.textContent = '已登记，恢复状态已同步';
    bind.disabled = true;
    if (result.recovery) {
      document.getElementById('connCloudHostNewRecovery').value = result.recovery;
      document.getElementById('connCloudHostNewApproval').value = result.approval;
    }
  };
  const generate = document.getElementById('connCloudHostGenerate');
  generate.onclick = () => {
    const makeKey = () => Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, '0')).join('');
    document.getElementById('connCloudHostNewRecovery').value = makeKey();
    document.getElementById('connCloudHostNewApproval').value = makeKey();
  };
  const recoveryEmail = () => document.getElementById('connCloudHostEmail').value.trim();
  const emailPayload = async () => {
    const [ok,result] = await post('/api/cloud/account', {action:'capabilities'});
    if (!ok) throw Error(result.error || '无法读取云账号设置');
    return {email:recoveryEmail(), consent:result.consent_version};
  };
  document.getElementById('connCloudHostSendCode').onclick = async () => {
    try {
      const [ok,result] = await post('/api/cloud/account', {...await emailPayload(), action:'host_recovery_send'});
      if (!ok) throw Error(result.error || '发送失败');
      info.textContent = '验证码已发送，请检查原账号邮箱。';
    } catch (error) { wizardError(error.message); }
  };
  document.getElementById('connCloudHostRecover').onclick = async () => {
    const recovery = document.getElementById('connCloudHostRecovery').value.trim();
    const new_recovery = document.getElementById('connCloudHostNewRecovery').value;
    const new_approval = document.getElementById('connCloudHostNewApproval').value;
    if (!recovery || !new_recovery || !new_approval) return wizardError('请输入旧恢复密钥，并生成和保存新密钥。');
    if (!await connConfirm('确认已保存新密钥，并撤销其他设备和冻结各已登记主机的远程派活？', {title:'云账号恢复',danger:true})) return;
    try {
      const payload = {recovery,new_recovery,new_approval};
      const [ok,result] = recoveryEmail() ? await post('/api/cloud/account', {...payload,...await emailPayload(),
        action:'host_recovery_login',code:document.getElementById('connCloudHostEmailCode').value.trim()})
        : await post('/api/devices/cloud/recover', payload);
      if (!ok || result.error) throw Error(result.error || '恢复失败');
      if (wizardCurrent(w)) info.textContent = '已恢复。各主机同步后会冻结远程派活，须分别在本机恢复。';
    } catch (error) { wizardError(error.message); }
  };
}
function renderWorkerDevices(w, workers) {
  const box = document.getElementById('connWorkerDevices');
  if (!box) return;
  const assigned = new Set(workers.flatMap(row => row.agents));
  const options = (typeof CONTACTS === 'undefined' ? [] : CONTACTS).filter(a => a.kind !== 'user'
    && a.driver === 'external' && a.enabled && !assigned.has(a.id));
  box.innerHTML = workers.map(row => '<div class="connection-device"><span>' + esc(row.label + ' · ' + row.agents.join('、'))
    + '</span><button type="button" data-worker-revoke="' + esc(row.id) + '">撤销</button></div>').join('')
    + (options.length ? '<label>执行设备名称<input id="connWorkerName" maxlength="40"></label><div class="perm-grid">'
      + options.map(agent => '<label><input type="checkbox" data-worker-agent="' + esc(agent.id) + '">'
        + esc(agent.label) + '</label>').join('') + '</div><button type="button" id="connWorkerCreate">生成执行设备凭证</button>'
      : '<p class="hint">添加外部 Agent 联系人后，可在此为执行设备选择要挂载的成员。</p>')
    + '<div id="connWorkerKey"></div>';
  async function refreshWorkers() {
    const [ok, result] = await connectionGet('/api/devices');
    if (ok && wizardCurrent(w)) renderWorkerDevices(w, result.workers || []);
  }
  const create = document.getElementById('connWorkerCreate');
  if (create) create.onclick = async () => {
    const agents = [...box.querySelectorAll('[data-worker-agent]:checked')].map(input => input.dataset.workerAgent);
    if (!agents.length) return wizardError('至少选择一个 Agent');
    if (!await connConfirm('绑定后，这些联系人的旧连接端将停止领取任务。', {title:'绑定执行设备'})) return;
    const [ok, result] = await post('/api/devices/workers/create', {label: document.getElementById('connWorkerName').value, agents});
    if (!ok) return wizardError(result.error || '生成失败');
    await refreshWorkers();
    const key = document.getElementById('connWorkerKey');
    if (!wizardCurrent(w) || !key) return;
    key.innerHTML = '<label>执行设备凭证<input readonly></label><p class="hint">请在执行设备的成员连接端使用此凭证，并填写会议联系人 ID 与本机 Agent ID 的对应关系。</p>';
    key.querySelector('input').value = result.token;
  };
  box.querySelectorAll('[data-worker-revoke]').forEach(button => button.onclick = async () => {
    if (!await connConfirm('撤销会让这台设备上的所有已挂载 Agent停止接单。', {title:'撤销执行设备'})) return;
    const [ok, result] = await post('/api/devices/workers/revoke', {id: button.dataset.workerRevoke});
    if (!ok) return wizardError(result.error || '撤销失败');
    await refreshWorkers();
  });
}
function deviceCanManageLocally() {
  return typeof agCat === 'undefined' || !agCat || agCat.local_workspace !== false;
}
function deviceStatusText(device) {
  const seen = (device.last_seen || device.created || 0) * 1000;
  const online = device.online ? '在线' : (seen ? '最近在线 ' + new Date(seen).toLocaleString() : '尚未接入');
  const expires = device.expires_at === null ? ' · 永不过期'
    : device.expires_at ? ' · 到期时间 ' + new Date(device.expires_at * 1000).toLocaleString() : '';
  return (device.expired ? '凭证已过期' : online) + expires + ' · @' + device.id;
}
function renderOwnerDevicesList(box, devices, rooms, options) {
  if (!box) return;
  const opts = options || {};
  const list = Array.isArray(devices) ? devices : [];
  const local = deviceCanManageLocally();
  const manage = local || (typeof agCat !== 'undefined' && agCat?.manage_collaboration === true);
  const roomHint = count => count ? '已授权 ' + count + ' 个会话派活' : '未授权已有会话派活';
  const badge = (text, accent) => '<span class="ext-badge' + (accent ? ' on' : '') + '">' + esc(text) + '</span>';
  const banner = local ? '' : '<p class="hint connection-base-warning">修改设备配置请在运行 AnY 的电脑上进行。</p>';
  box.innerHTML = banner + (list.map(device => {
    const grantedCount = Array.isArray(device.dispatch_rooms) ? device.dispatch_rooms.length : 0;
    const badges = [
      device.current ? badge('当前设备', true) : '',
      device.personal ? badge('受信任个人设备', true) : '',
      device.read_only ? badge('只读') : badge(device.default_dispatch ? '新会话默认派活' : '新会话需授权', !!device.default_dispatch),
      device.read_only ? '' : badge(roomHint(grantedCount), grantedCount > 0),
    ].filter(Boolean).join('');
    const actions = '<button type="button" data-device-config="' + esc(device.id) + '">配置</button>'
      + (device.current ? '' : '<button type="button" data-device-revoke="' + esc(device.id) + '"' + (manage ? '' : ' disabled title="需要设备管理权限"') + '>撤销</button>');
    return '<div class="connection-device"><div class="connection-device-main"><div class="connection-device-title"><b>' + esc(device.label) + '</b><div class="connection-device-badges">' + badges + '</div></div><small>'
      + esc(deviceStatusText(device)) + '</small></div><div class="connection-device-actions">' + actions + '</div></div>';
  }).join('') || '<p class="hint">还没有接入其他设备。</p>');
  if (typeof box.querySelectorAll !== 'function') return;
  box.querySelectorAll('[data-device-config]').forEach(button => {
    button.onclick = () => {
      const target = list.find(item => item.id === button.dataset.deviceConfig);
      if (!target) return;
      if (typeof opts.onConfigure === 'function') opts.onConfigure(target, rooms || []);
      else openOwnerDeviceConfig(target, rooms || [], opts);
    };
  });
  box.querySelectorAll('[data-device-revoke]').forEach(button => {
    button.onclick = () => {
      if (typeof opts.onRevoke === 'function') opts.onRevoke(button.dataset.deviceRevoke);
    };
  });
}
function openOwnerDeviceConfig(device, rooms, options) {
  if (!device) return;
  const opts = options || {};
  const local = deviceCanManageLocally();
  const granted = new Set(device.configured_dispatch_rooms || device.dispatch_rooms || []);
  const availableRooms = (Array.isArray(rooms) ? rooms : []).filter(r => !r.archived || granted.has(r.id));
  const canBack = typeof opts.onBack === 'function' || (typeof hasModalBack === 'function' && hasModalBack());
  const goBack = () => {
    if (typeof opts.onBack === 'function') opts.onBack();
    else if (typeof popModalBack === 'function' && hasModalBack()) popModalBack();
    else hideModal();
  };
  const roomRows = availableRooms.map(room => {
    const tags = [room.standalone ? '独立会话' : '', room.archived ? '已归档' : ''].filter(Boolean).join(' · ');
    return '<label><input type="checkbox" data-device-room="' + esc(room.id) + '"' + (granted.has(room.id) ? ' checked' : '') + (local ? '' : ' disabled') + '><span>' + esc(room.title || room.id) + (tags ? ' <small>(' + esc(tags) + ')</small>' : '') + '</span></label>';
  }).join('');
  const currentExpiryLabel = device.expires_at === null
    ? '永不过期'
    : (device.expires_at ? '至 ' + new Date(device.expires_at * 1000).toLocaleString() : '默认 30 天');
  const ttlOptions = '<option value="keep" selected>保持当前（' + esc(currentExpiryLabel) + '）</option>'
    + DEVICE_LINK_DURATIONS.map(([val, label]) => '<option value="' + esc(val) + '">' + esc(label) + '</option>').join('');
  showModal(
    '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="devCfgBack">← 返回</button>' : '')
    + '<h3>配置设备 · ' + esc(device.label) + '</h3>'
    + '<button type="button" id="devCfgClose" aria-label="关闭">&times;</button></div>'
    + '<p class="hint">' + esc(deviceStatusText(device)) + '</p>'
    + (local ? '' : '<p class="hint connection-base-warning">请在运行 AnY 的电脑上修改设备名称、有效期与派活权限。</p>')
    + '<div class="device-config-section"><label>设备名称<input id="devCfgLabel" maxlength="40" value="' + esc(device.label) + '"' + (local ? '' : ' disabled') + '></label>'
    + '<label>连接有效期<select id="devCfgTtl"' + (local ? '' : ' disabled') + '>' + ttlOptions + '</select></label>'
    + '<p class="hint">修改后从保存时重新计时，到期后该设备需重新连接。</p>'
    + '<label class="contact-pick"><input type="checkbox" id="devCfgDefaultDispatch"' + (device.default_dispatch ? ' checked' : '') + (local ? '' : ' disabled') + '><span>' + (device.personal ? '允许在所有会话派活和审批（取消勾选可指定会话）' : '新建会话时默认允许这台设备派活和审批') + '</span></label>'
    + (device.personal ? '<label class="contact-pick"><input type="checkbox" id="devCfgRestrict"' + (local ? '' : ' disabled') + '><span>取消此设备的管理权限</span></label>' : '')
    + '<label class="contact-pick"><input type="checkbox" id="devCfgReadOnly"' + (device.read_only ? ' checked' : '') + (local ? '' : ' disabled') + '><span>只允许查看</span></label></div>'
    + '<div class="device-config-section" id="devCfgScope"><div class="device-rooms-head"><h4>指定会话的派活权限</h4>'
    + (availableRooms.length && local ? '<button type="button" class="perm-bulk-btn" id="devCfgRoomsToggle"></button>' : '')
    + '</div><p class="hint">勾选这台设备可直接派活和审批的已有会话；未勾选的会话只可查看和发普通消息。</p>'
    + '<div class="perm-grid" id="devCfgRooms">' + (roomRows || '<p class="hint">当前没有可配置的会话。</p>') + '</div></div>'
    + '<p id="devCfgError" class="ext-error" role="alert"></p>'
    + '<div class="btns"><button type="button" id="devCfgCancel">' + (local ? '取消' : '关闭') + '</button>'
    + (local ? '<button type="button" class="pri" id="devCfgSave">保存配置</button>' : '') + '</div>'
  );
  if (document.getElementById('devCfgBack')) document.getElementById('devCfgBack').onclick = goBack;
  if (document.getElementById('devCfgClose')) document.getElementById('devCfgClose').onclick = hideModal;
  if (document.getElementById('devCfgCancel')) document.getElementById('devCfgCancel').onclick = goBack;
  const roomChecks = () => [...document.querySelectorAll('#devCfgRooms input[data-device-room]')];
  const defEl = document.getElementById('devCfgDefaultDispatch');
  const restrictEl = document.getElementById('devCfgRestrict');
  const syncScope = () => {
    if (!device.personal) return;
    defEl.disabled = !local || restrictEl.checked;
    const all = !restrictEl.checked && defEl.checked;
    document.getElementById('devCfgScope').hidden = all;
    roomChecks().forEach(input => { input.disabled = !local || all; });
  };
  if (device.personal) {
    defEl.onchange = restrictEl.onchange = syncScope;
    syncScope();
  }
  const toggleBtn = document.getElementById('devCfgRoomsToggle');
  const syncToggle = () => {
    if (!toggleBtn) return;
    const inputs = roomChecks();
    const allOn = inputs.length > 0 && inputs.every(input => input.checked);
    toggleBtn.classList.toggle('on', allOn);
    toggleBtn.setAttribute('aria-pressed', String(allOn));
    toggleBtn.textContent = allOn ? '✓ 已全选（点击全取消）' : '一键全选（' + inputs.filter(i => i.checked).length + '/' + inputs.length + '）';
  };
  if (toggleBtn) {
    syncToggle();
    toggleBtn.onclick = () => {
      const inputs = roomChecks();
      const allOn = inputs.length > 0 && inputs.every(input => input.checked);
      inputs.forEach(input => { input.checked = !allOn; });
      syncToggle();
    };
    roomChecks().forEach(input => { input.onchange = syncToggle; });
  }
  const saveBtn = document.getElementById('devCfgSave');
  if (saveBtn) {
    saveBtn.onclick = async () => {
      const errEl = document.getElementById('devCfgError');
      const labelEl = document.getElementById('devCfgLabel');
      const label = (labelEl ? labelEl.value : '').trim();
      if (!label) {
        if (errEl) errEl.textContent = '请填写设备名称';
        if (labelEl) labelEl.focus();
        return;
      }
      if (errEl) errEl.textContent = '';
      saveBtn.disabled = true;
      const ttlEl = document.getElementById('devCfgTtl');
      const ttlVal = ttlEl ? ttlEl.value : 'keep';
      const ttlPatch = ttlVal && ttlVal !== 'keep'
        ? {ttl_seconds: ttlVal === 'never' ? null : Number(ttlVal)}
        : {};
      const restrict = !!restrictEl?.checked;
      const defaultDispatch = !restrict && !!defEl?.checked;
      const selected = roomChecks().filter(input => input.checked).map(input => input.dataset.deviceRoom);
      const scopeChanged = restrict || defaultDispatch !== !!device.default_dispatch
        || roomChecks().some(input => input.checked !== granted.has(input.dataset.deviceRoom));
      const [ok, res] = await post('/api/devices/config', {
        id: device.id,
        label,
        ...ttlPatch,
        ...(scopeChanged ? {default_dispatch: defaultDispatch,
          dispatch_rooms: device.personal && defaultDispatch ? [] : selected} : {}),
        ...(restrict ? {restrict: true} : {}),
        ...(Boolean(document.getElementById('devCfgReadOnly')?.checked) !== !!device.read_only ? {read_only: !!document.getElementById('devCfgReadOnly')?.checked} : {}),
      });
      if (!ok) {
        if (errEl) errEl.textContent = (res && res.error) || '保存失败';
        saveBtn.disabled = false;
        return;
      }
      if (typeof refreshContacts === 'function') await refreshContacts();
      if (typeof loadState === 'function') await loadState();
      if (typeof opts.onSaved === 'function') await opts.onSaved(res.device);
      else goBack();
    };
  }
}
function renderDeviceList(w) {
  const box = document.getElementById('connDeviceList');
  if (!box) return;
  renderOwnerDevicesList(box, w.devices || [], w.rooms || [], {
    onConfigure: device => {
      const snapshot = snapshotConnectionWizard(w);
      if (typeof pushModalBack === 'function') pushModalBack(() => restoreConnectionWizard(snapshot));
      openOwnerDeviceConfig(device, w.rooms || []);
    },
    onRevoke: id => revokeDevice(w, id),
  });
}
async function revokeDevice(w, id) {
  if (!await connConfirm('撤销后，这台设备下次请求就会失去完整界面。继续？', {title:'撤销设备',confirmText:'撤销设备',danger:true})) return;
  const [ok, data] = await post('/api/devices/revoke', {id});
  if (!ok) return wizardError(data.error || '撤销失败');
  const [listOk, listing] = await connectionGet('/api/devices');
  if (listOk) { w.devices = listing.devices || []; w.rooms = listing.rooms || []; renderDeviceList(w); }
  if (typeof refreshContacts === 'function') await refreshContacts();
}
async function generateDeviceCode(w) {
  if (w.busy) return;
  wizardError('');
  const nameInput = document.getElementById('connDeviceName');
  const baseSelect = document.getElementById('connDeviceBase');
  const duration = document.getElementById('connDeviceDuration').value;
  const modeVal = document.getElementById('connDeviceType').value;
  const quick = modeVal === 'quick';
  const personal = modeVal === 'personal' || quick;
  if (nameInput) w.form.deviceName = nameInput.value;
  if (baseSelect) w.base = baseSelect.value === '__custom__'
    ? document.getElementById('connDeviceCustomBase').value.trim().replace(/\/+$/, '') : baseSelect.value;
  try {
    const url = new URL(w.base);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash || url.pathname !== '/') throw 0;
  } catch (e) { wizardError('请填写完整的服务根地址，例如 https://example.ts.net'); return; }
  setConnectionBusy(w, true);
  try {
    const [ok, data] = await post(personal ? '/api/devices/code' : '/api/devices/link', {
      label: connectionDeviceName(w.form.deviceName), base: w.base,
      personal,
      ...(quick ? {quick: true} : {}),
      ttl_seconds: duration === 'never' ? null : Number(duration),
      default_dispatch: Boolean(document.getElementById('connDeviceDefaultDispatch')?.checked),
    });
    if (!ok) throw Error(data.error || '生成失败');
    const issue = connectionBaseWarning(w.base);
    const box = document.getElementById('connDeviceResult');
    box.innerHTML = quick ? '<p id="connDeviceLinkStatus">10 分钟内扫码即可直接进入 AnY，免确认。上一个直连码已作废。</p>'
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="设备接入链接"><button id="connDeviceCopy">复制接入链接</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + '</p>' : '<div id="connQr" class="connection-qr" aria-label="设备接入二维码"></div>')
      : personal ? '<p id="connDeviceLinkStatus">用新设备扫码或打开链接，然后在本页输入新设备显示的 6 位验证码。</p>'
      + '<div id="connDeviceApproval" hidden>'
      + '<div id="connDeviceApprovalDup"></div>'
      + '<label>新设备上的 6 位验证码<input id="connDeviceCheck" inputmode="numeric" maxlength="7"></label>'
      + (deviceCanManageLocally() ? '' : '<label>远程审批密钥<input id="connDeviceApprovalKey" type="password" autocomplete="off"></label>')
      + '<button id="connDeviceApprove" class="pri">允许登录并添加设备</button></div>'
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="设备接入链接"><button id="connDeviceCopy">复制接入链接</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + '</p>' : '<div id="connQr" class="connection-qr" aria-label="设备接入二维码"></div>')
      : '<div class="connection-evidence success"><b>✓ 受限直连链接已生成</b>'
      + (data.expires_at === null ? '<p>此链接永不过期，可重复使用，也可随时撤销。</p>'
        : '<p>有效期至 ' + esc(new Date(data.expires_at * 1000).toLocaleString()) + '。到期前可重复使用，也可随时撤销。</p>')
      + '<p id="connDeviceLinkStatus">请复制并妥善保存。持有链接的人可使用你的身份。</p></div>'
      + (isLoopbackHost(hostFromUrl(connectionBrowserOrigin()))
        ? '<p class="hint">链接里的地址和你在本机用的 ' + esc(new URL(connectionBrowserOrigin()).host) + ' 不同是正常的：本机入口只给这台电脑用，其他设备走局域网或 Tailscale 入口。</p>'
        : '')
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="设备接入链接"><button id="connDeviceCopy">复制接入链接</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + ' 先换一个设备能打开的地址。</p>'
               : '<div id="connQr" class="connection-qr" aria-label="设备接入二维码"></div>');
    if (quick) {
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.textContent = '作废此码';
      cancel.onclick = async () => {
        const [ok, result] = await post('/api/devices/code/cancel', {id: data.id});
        if (!ok) return wizardError(result?.error || '作废失败');
        if (cancel.isConnected) { clearInterval(w.timer); box.textContent = '直连码已作废。'; }
      };
      box.append(cancel);
    }
    document.getElementById('connDeviceUrl').value = data.url || '';
    w.deviceCopied = false;
    document.getElementById('connDeviceCopy').onclick = async event => {
      await copyText(data.url || ''); w.deviceCopied = true; event.target.textContent = '已复制';
    };
    if (!issue) renderConnectionQrUrl('connQr', data.url || '');
    clearInterval(w.timer);
    w.timer = setInterval(() => personal ? pollPersonalEnrollment(w, data.id) : pollDeviceEnrollment(w, data.id), 2000);
    if (personal && !quick) document.getElementById('connDeviceApprove').onclick = async event => {
      const button = event.currentTarget;
      button.disabled = true;
      const dupChoice = document.querySelector('input[name="pair_dup_' + data.id + '"]:checked')?.value || 'new';
      const replaceId = (dupChoice === 'replace' && w.pendingPairDupId) ? w.pendingPairDupId : '';
      const [approved, result] = await post('/api/devices/approve', {
        id: data.id, check: document.getElementById('connDeviceCheck').value.trim(),
        ...(replaceId ? {replace_device_id: replaceId} : {}),
        approval_key: document.getElementById('connDeviceApprovalKey')?.value.trim(),
      });
      if (!wizardCurrent(w)) return;
      button.disabled = false;
      if (!approved) return wizardError(result.error || '确认失败');
      await pollPersonalEnrollment(w, data.id);
    };
  } catch (error) {
    wizardError(error.message);
  } finally {
    if (wizardCurrent(w)) setConnectionBusy(w, false);
  }
}
async function pollPersonalEnrollment(w, id) {
  if (!wizardCurrent(w) || w.type !== 'mydevice' || w.step !== 2) { clearInterval(w.timer); return; }
  const [ok, status] = await connectionGet('/api/devices/code/status?id=' + encodeURIComponent(id));
  if (!wizardCurrent(w)) return;
  const approval = document.getElementById('connDeviceApproval');
  const message = document.getElementById('connDeviceLinkStatus');
  if (!message) return;
  if (!ok) {
    if (status?.error === '接入码不存在') {
      clearInterval(w.timer);
      document.getElementById('connDeviceResult').textContent = '配对码已作废，请重新生成。';
    }
    return;
  }
  if (approval) approval.hidden = !status.pending;
  if (status.used || status.expired) {
    clearInterval(w.timer);
    document.getElementById('connDeviceResult').textContent = status.used ? '个人设备已确认，可直接进入 AnY。' : '配对码已过期，请重新生成。';
    if (status.used) {
      const [loaded, listing] = await connectionGet('/api/devices');
      if (loaded && wizardCurrent(w)) { w.devices = listing.devices; w.rooms = listing.rooms; renderDeviceList(w); }
    }
  } else if (status.pending) {
    message.textContent = '「' + status.pending.label + '」正在等待确认。';
    const dupBox = document.getElementById('connDeviceApprovalDup');
    const dup = status.pending.duplicate_device;
    if (dupBox) {
      if (dup && w.pendingPairDupId !== dup.id) {
        w.pendingPairDupId = dup.id;
        dupBox.innerHTML = '<div class="pending-dup-choices">'
          + '<label><input type="radio" name="pair_dup_' + esc(id) + '" value="replace"><span>替换并重连已有的「' + esc(dup.label) + '」（' + esc(dup.id) + '，保留原权限，旧凭证失效）</span></label>'
          + '<label><input type="radio" name="pair_dup_' + esc(id) + '" value="new" checked><span>作为新设备添加（自动命名为「' + esc(status.pending.suggested_label || (status.pending.label + ' (2)')) + '」）</span></label>'
          + '</div>';
      } else if (!dup) {
        w.pendingPairDupId = '';
        dupBox.innerHTML = '';
      }
    }
  }
}
async function pollDeviceEnrollment(w, id) {
  if (!wizardCurrent(w) || w.type !== 'mydevice' || w.step !== 2) { clearInterval(w.timer); return; }
  if (w.devicePolling) return;
  w.devicePolling = true;
  try {
    const [ok, status] = await connectionGet('/api/devices');
    const device = ok && (status.devices || []).find(item => item.id === id);
    if (!device || !wizardCurrent(w)) return;
    if (device.expired) {
      clearInterval(w.timer);
      const message = document.getElementById('connDeviceLinkStatus');
      if (message) message.textContent = '此链接已过期，请生成新链接。';
      const copy = document.getElementById('connDeviceCopy');
      if (copy) copy.disabled = true;
    } else if (device.last_seen) {
      if (w.deviceCopied) {
        clearInterval(w.timer);
        try { await refreshContacts(); } finally { if (wizardCurrent(w)) connectionLeaveModal(); }
      } else {
        const message = document.getElementById('connDeviceLinkStatus');
        if (message) message.textContent = '设备已接入。请复制并保存这个链接，关闭后不会再次显示。';
      }
    }
  } catch (e) { /* Retry while the code remains valid. */ }
  finally { w.devicePolling = false; }
}
function renderConnectionQrUrl(id, text) {
  const box = document.getElementById(id);
  if (!box || typeof QRCode !== 'function') return;
  try {
    new QRCode(box, {text, width: 168, height: 168, correctLevel: QRCode.CorrectLevel.M});
  } catch (error) { box.textContent = '二维码没生成出来，请直接用链接。'; }
}
async function startConnectionWizard(id, type) {
  stopConnectionWizard();
  document.body.classList.remove('nav-open');
  if (!id && type === 'ai') {
    return openDiscoveryModal(false);
  }
  const directCustomLocal = !id && type === 'local_custom';
  const directAssign = !!id && type === 'assign';
  const normalizedType = directCustomLocal ? 'local'
    : directAssign ? ''
    : ['ai', 'external'].includes(type) ? '' : type || '';
  const w = {seq: ++connectionSequence, step: 1, type: normalizedType,
    page: type === 'external' ? 'device' : 'entry', device: type === 'external' ? 'remote' : 'local',
    id: id || '', token: '', base: connectionBrowserOrigin(),
    localChoice: directCustomLocal ? '__custom__' : '',
    directCustomLocal,
    form: {}, status: null, busy: false, inviteExpiryDays: 7, permissions: connectionDefaultPermissions()};
  connectionWizard = w;
  w.controller = new AbortController();
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  showModal('<div id="connectionWizard" data-flow="' + w.seq + '"><h3>正在准备接入…</h3><p class="hint" role="status">正在读取联系人和连接信息。</p><div class="btns">' + (canBack ? '<button type="button" id="connLoadingBack">返回</button>' : '') + '<button onclick="hideModal()">取消</button></div></div>');
  const loadingBack = canBack && document.getElementById('connLoadingBack');
  if (loadingBack) loadingBack.onclick = () => { stopConnectionWizard(); popModalBack(); };
  const timeout = setTimeout(() => w.controller.abort(), 15000);
  try {
    const [info] = await Promise.all([checkConnectionBackend(w.controller.signal), refreshContacts(w.controller.signal, true)]);
    if (connectionWizard !== w) return;
    const contact = CONTACTS.find(a => a.id === id);
    if (contact) {
      w.initialContact = true;
      w.legacyDirect = contact.http_protocol === 'openai_chat';
      w.type = contact.kind === 'user' ? 'user' : contact.driver === 'external' ? 'external' : contact.driver === 'http' ? 'http' : 'local';
      w.status = (agCat.connections || {})[id] || null;
      if (w.legacyDirect) {
        w.status = {state:'unsupported', label:'API Key 直连已停用', detail:'这个旧联系人使用已取消的 API Key 直连。已有会话和历史消息保留，但不能再验证或新建这种连接。'};
      }
      w.localChoice = id; w.saved = true; w.step = directAssign ? 3 : 2;
      w.permissions = {...w.permissions, ...(contact.default_permissions || {})};
      if (directAssign) {
        await pollRooms();
        if (connectionWizard !== w) return;
        w.target = (typeof RID !== 'undefined' && RID) || (ROOMS.find(r => !r.archived) || {}).id || '__new__';
        w.project = (PROJECTS[0] || {}).id || '__new__';
      }
    } else if (w.type) w.step = 2;
    w.info = info;
    w.base = connectionDefaultBase(w.page === 'device' ? 'external' : w.type, info, connectionBrowserOrigin());
    renderConnectionWizard();
  } catch (e) {
    if (connectionWizard !== w) return;
    const message = w.controller.signal.aborted ? '读取接入信息超时，请检查后台是否仍在运行后重试。' : (e.message || '无法读取联系人');
    stopConnectionWizard(); showModal('<h3>接入暂不可用</h3><p role="alert">' + esc(message) + '</p><div class="btns">' + (canBack ? '<button type="button" id="connErrBack">返回</button>' : '') + '<button id="connErrRetry">重试</button><button onclick="hideModal()">关闭</button></div>');
    const errBack = canBack && document.getElementById('connErrBack');
    if (errBack) errBack.onclick = () => popModalBack();
    const errRetry = document.getElementById('connErrRetry');
    if (errRetry) errRetry.onclick = () => startConnectionWizard(id, type);
  } finally { clearTimeout(timeout); }
}
function addContact() { return startConnectionWizard(); }
function openConnection(id) {
  const contact = CONTACTS.find(a => a.id === id);
  return contact && contact.kind !== 'user' && typeof openAgentSettings === 'function' ? openAgentSettings(id) : startConnectionWizard(id);
}
function connectionContact(w) { return CONTACTS.find(a => a.id === w.id); }
function wizardCurrent(w) { return connectionWizard === w && !!document.getElementById('connectionWizard'); }
function wizardError(message) { const e = document.getElementById('connError'); if (e) e.textContent = message || ''; }
function connectionLeaveModal() {
  if (typeof hasModalBack === 'function' && hasModalBack()) { stopConnectionWizard(); popModalBack(); }
  else hideModal();
}
function connectionBack(w) {
  if (w.busy) return;
  if (w.step > 2) {
    if (w.step === 3 && w.initialContact && typeof hasModalBack === 'function' && hasModalBack()) {
      connectionLeaveModal();
      return;
    }
    w.step = w.step === 3 ? 2 : 3;
    renderConnectionWizard();
    return;
  }
  if (w.step === 2 && !w.initialContact && w.type !== 'mydevice') {
    if (w.directCustomLocal || (w.type === 'http' && typeof hasModalBack === 'function' && hasModalBack())) {
      connectionLeaveModal();
      return;
    }
    const page = w.type === 'user' ? 'entry' : w.device === 'remote' ? 'kind' : 'entry';
    const {info, base, device, detected} = w;
    stopConnectionWizard();
    connectionWizard = {
      seq: ++connectionSequence, step: 1, type: '', page, device, info, base, detected,
      form: {}, controller: new AbortController(), permissions: connectionDefaultPermissions(),
    };
    renderConnectionWizard();
    return;
  }
  const previous = {join:'entry', kind:w.device === 'remote' ? 'device' : ''}[w.page];
  if (w.step === 1 && previous) { w.page = previous; renderConnectionWizard(); }
  else connectionLeaveModal();
}
function connectionDefaultPermissions() {
  return {read:true, post:true, trigger:true, board:false, files:false, work:false};
}
function wizardFrame(w, content) {
  const personal = w.type === 'mydevice';
  const steps = ['选择方式', '配置与验证', '会话与权限', '完成'];
  const canBack = w.step > 1 || w.page !== 'entry' || (typeof hasModalBack === 'function' && hasModalBack());
  const pageKey = [w.seq, w.step, w.page, w.type].join('/');
  const scroll = w.renderedPage === pageKey ? document.getElementById('connBody')?.scrollTop || 0 : 0;
  w.renderedPage = pageKey;
  showModal('<div id="connectionWizard" data-flow="' + w.seq + '"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="connWizardBack">← 返回</button>' : '') + (personal ? '' : '<span class="eyebrow">添加联系人 / 接入</span>') + '<button id="connClose" aria-label="关闭接入引导">×</button></div>'
    + (personal || w.type === 'user' || w.page === 'join' ? '' : '<ol class="connection-steps">' + steps.map((s, i) => '<li class="' + (i + 1 === w.step ? 'active' : i + 1 < w.step ? 'done' : '') + '"><span>' + (i + 1) + '</span>' + s + '</li>').join('') + '</ol>')
    + '<div id="connBody" tabindex="0" aria-label="接入设置">' + content + '<p id="connError" role="alert"></p></div></div>');
  document.getElementById('connBody').scrollTop = scroll;
  if (canBack) document.getElementById('connWizardBack').onclick = () => connectionBack(w);
  document.getElementById('connClose').onclick = hideModal;
}
function connectionChoices(w, title, hint, choices, select) {
  wizardFrame(w, '<h3>' + title + '</h3><p class="hint">' + hint + '</p><div class="connection-choices">'
    + choices.map(([id, [label, detail, icon]]) => '<button type="button" class="connection-choice" data-connection-type="' + id + '"><span class="connection-symbol">' + icon + '</span><span><b>' + label + '</b><small>' + detail + '</small></span><span aria-hidden="true">›</span></button>').join('') + '</div>');
  mbox.querySelectorAll('[data-connection-type]').forEach(button => { button.onclick = () => select(button.dataset.connectionType); });
}
function connectionGo(w, page) { w.page = page; renderConnectionWizard(); }
function connectionSetup(w, type, memberMode) {
  w.type = type; w.memberMode = memberMode; w.step = 2;
  if (type === 'user' || w.device !== 'remote') w.base = connectionDefaultBase(type === 'external' ? '' : type, w.info, connectionBrowserOrigin());
  renderConnectionWizard();
}
function remoteRoomUrl(value) {
  const url = new URL(value.trim());
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search
      || !['/', '/join'].includes(url.pathname) || (url.hash && !/^#(?:invite|key)=[^&]+$/.test(url.hash))) {
    throw Error('请输入 AnY 服务地址或会议邀请链接。');
  }
  url.pathname = '/join';
  return url.href;
}
function renderJoinRemoteRoom(w) {
  wizardFrame(w, '<h3>加入其他 AnY 会议室</h3>'
    + '<p class="hint">填写主机发来的邀请链接，或输入这台设备能访问的 AnY 地址，再在浏览器里输入接入密钥。</p>'
    + '<form id="connJoinRoom"><label>邀请链接或 AnY 地址<input name="address" type="url" required autocomplete="off" spellcheck="false" placeholder="http://192.168.1.5:8766"></label>'
    + '<div class="btns connection-actions"><button type="submit" class="pri">在浏览器中加入</button></div></form>');
  const form = document.getElementById('connJoinRoom');
  form.onsubmit = event => {
    event.preventDefault();
    const input = form.elements.address;
    try {
      const url = remoteRoomUrl(input.value);
      window.open(url, '_blank', 'noopener,noreferrer');
      input.value = '';
      wizardError('');
    } catch (error) {
      wizardError(error instanceof TypeError ? '请输入以 http:// 或 https:// 开头的完整地址。' : error.message);
    }
  };
}
function renderConnectionDevice(w) {
  wizardFrame(w, '<h3>配置其他设备</h3><p class="hint">先在那台设备的浏览器里打开下方地址，确认能访问这台电脑上的 AnY。</p>'
    + '<label>其他设备能访问的 AnY 地址<input id="connRemoteBase" type="url" value="' + esc(w.base) + '"></label>'
    + '<p class="hint">在同一个局域网，使用 AnY 的局域网地址。跨网络请填写双方可访问的私有网络或 HTTPS 地址。</p>'
    + '<div class="btns connection-actions"><button id="connDeviceNext" class="pri">下一步：选择 Harness 类型</button></div>');
  const input = document.getElementById('connRemoteBase');
  input.oninput = () => { w.base = input.value.trim().replace(/\/+$/, ''); wizardError(''); };
  document.getElementById('connDeviceNext').onclick = () => {
    const warning = connectionBaseWarning(w.base);
    if (warning || !validConnectionBase(w.base)) { wizardError(warning || '请填写对方设备能打开的 AnY 根地址。'); return; }
    connectionGo(w, 'kind');
  };
}
function renderConnectionWizard() {
  const w = connectionWizard; if (!w) return;
  clearInterval(w.timer);
  if (w.step === 1) {
    if (w.page === 'join') renderJoinRemoteRoom(w);
    else if (w.page === 'device') renderConnectionDevice(w);
    else if (w.page === 'desktop') renderDesktopHarness(w);
    else if (w.page === 'kind') {
      const remote = w.device === 'remote';
      connectionChoices(w, remote ? '其他设备上的 Harness' : '本机 Harness', '选择 Harness 的运行方式。', [
        ['cli', ['CLI 端', remote ? '在那台设备运行成员连接端，让 CLI 自动接收任务并回复。' : '选择已检索到的命令行程序，直接配置并验证。', uiIcon('terminal')]],
        ['desktop', ['桌面端', '下载并配置 AnY MCP，让桌面 Harness 加入会话。', uiIcon('device')]],
      ], type => {
        if (type === 'cli') connectionSetup(w, remote ? 'external' : 'local', remote ? 'auto' : undefined);
        else if (remote) connectionSetup(w, 'external', 'manual');
        else connectionGo(w, 'desktop');
      });
    } else if (w.page === 'harness') {
      connectionChoices(w, 'Harness 在哪里运行？', '选择运行 Harness 的设备。', ['local', 'external'].map(id => [id, CONNECTION_TYPES[id]]), type => {
        w.device = type === 'external' ? 'remote' : 'local';
        w.base = connectionDefaultBase(type, w.info, connectionBrowserOrigin());
        connectionGo(w, w.device === 'remote' ? 'device' : 'kind');
      });
    } else {
      connectionChoices(w, '连接 AnY 会话', '接入本机或远程 Harness，邀请成员进入本机，或加入其他主机的会议室。', [
        ['harness', ['Harness 接入', '一键扫描并接入桌面端、CLI 端或自定义 Harness。', uiIcon('terminal')]],
        ['user', CONNECTION_TYPES.user],
        ['join', ['加入其他 AnY 会议室', '粘贴邀请链接或 AnY 地址。', uiIcon('link')]],
      ], type => {
        if (type === 'harness') {
          if (typeof pushModalBack === 'function') pushModalBack(() => startConnectionWizard());
          openDiscoveryModal(false);
        } else if (type === 'user') {
          connectionSetup(w, 'user');
        } else {
          connectionGo(w, type);
        }
      });
    }
  } else if (w.step === 2) renderConnectionSetup(w);
  else if (w.step === 3) renderConnectionAssignment(w);
  else renderConnectionComplete(w);
}
const ANY_MCP_PAGE = 'https://lugen4570-hash.github.io/AnY_Agents_and_You/mcp.html';
function connectionProgramRows(items, selected, customLabel) {
  return '<div class="connection-programs">' + [...items, {id:'__custom__', label:customLabel}].map(item =>
    '<button type="button" data-conn-program="' + esc(item.id) + '"'
    + (selected ? ' aria-pressed="' + (selected === item.id) + '"' : '')
    + '><b>' + esc(item.label) + '</b>' + (item.id === '__custom__' ? '' : '<small>已检索到</small>') + '</button>').join('') + '</div>';
}
function renderDesktopHarness(w) {
  const items = (w.detected || []).filter(item => ['desktop', 'both'].includes(item.kind) || item.level === 'mcp');
  wizardFrame(w, '<h3>本机 Harness · 桌面端</h3><p class="hint">选择要配置 MCP 的桌面软件。</p>'
    + '<button id="connDesktopScan"' + (w.scanning ? ' disabled' : '') + '>' + (w.scanning ? '正在检索…' : '重新检索已安装程序') + '</button>'
    + connectionProgramRows(items, '', '其他支持 MCP 的桌面软件'));
  mbox.querySelectorAll('[data-conn-program]').forEach(button => {
    button.onclick = () => {
      const item = items.find(item => item.id === button.dataset.connProgram);
      w.form.label = item ? item.label : '';
      connectionSetup(w, 'external', 'manual');
    };
  });
  document.getElementById('connDesktopScan').onclick = () => scanDesktopHarness(w, true);
  if (!w.detected && !w.scanning) scanDesktopHarness(w, false);
}
async function scanDesktopHarness(w, force) {
  if (w.scanning) return;
  w.scanning = true;
  const button = document.getElementById('connDesktopScan');
  button.disabled = true;
  button.textContent = '正在检索…';
  try {
    const [ok, result] = force ? await post('/api/discovery/scan', {}) : await connectionGet('/api/discovery');
    if (!ok) throw Error(result.error || '检索失败，请重试。');
    w.detected = result.detected || [];
    if (wizardCurrent(w) && w.step === 1 && w.page === 'desktop') {
      w.scanning = false;
      renderDesktopHarness(w);
    }
  } catch (error) {
    w.detected ||= [];
    if (wizardCurrent(w) && button === document.getElementById('connDesktopScan')) wizardError(error.message);
  } finally {
    w.scanning = false;
    const current = wizardCurrent(w) && document.getElementById('connDesktopScan');
    if (current) { current.disabled = false; current.textContent = '重新检索已安装程序'; }
  }
}
function connectionNameFields(w) {
  if (w.saved) return '<div class="connection-identity"><b>' + esc((connectionContact(w) || {}).label || w.id) + '</b><small>@' + esc(w.id) + '</small></div>';
  return '<label>联系人名称<input id="connName" maxlength="40" placeholder="例如：我的 Harness" value="' + esc(w.form.label || '') + '"></label><details class="connection-advanced"><summary>高级：自定义联系人 ID</summary><input id="connId" maxlength="24" placeholder="留空自动生成，小写英文和数字" value="' + esc(w.form.id || '') + '"></details>';
}
function connectionArgsMarkup(w) {
  const values = Array.isArray(w.form.args) ? w.form.args : w.form.localDriver === 'acp' ? ['acp'] : ['-p','{prompt}'];
  return agentListEditor('wizard-args', values);
}
function renderConnectionSetup(w) {
  const title = w.type === 'local' ? '本机 Harness · CLI 端' : w.type === 'external' && !w.initialContact
    ? (w.device === 'remote' ? '其他设备上的 Harness' : '本机 Harness') + (w.memberMode === 'manual' ? ' · 桌面端' : ' · CLI 端')
    : w.legacyDirect ? '旧版 API 直连（已停用）' : CONNECTION_TYPES[w.type][0];
  let content = '<h3>' + title + '</h3>';
  if (w.type === 'mydevice') {
    content += '<p class="hint">手机、平板或远程电脑打开主机地址后，点击「设备用户登录」即可发起 6 位验证码登录，也可以在下方生成二维码直接扫码接入。</p>'
      + '<div id="connPendingRequests" hidden></div>'
      + '<div class="device-add-card">'
      + '<h4>扫码 / 链接添加设备</h4>'
      + '<label>设备名称<input id="connDeviceName" maxlength="40" placeholder="例如：我的 iPhone" value="' + esc(w.form.deviceName || '') + '"></label>'
      + '<p id="connDeviceDupHint" class="hint device-dup-hint" hidden></p>'
      + '<label>接入地址<select id="connDeviceBase"></select></label><input id="connDeviceCustomBase" type="url" placeholder="https://example.ts.net" aria-label="自定义接入地址" hidden>'
      + '<p class="hint" id="connDeviceBaseHint"></p>'
      + '<label>连接有效期<select id="connDeviceDuration">' + deviceDurationOptions(w.info) + '</select></label>'
      + '<details class="connection-advanced"><summary>高级：切换接入方式</summary>'
      + '<label>接入方式<select id="connDeviceType">'
      + (deviceCanManageLocally() ? '<option value="quick" selected>扫码直连（免确认，替代上一张直连码）</option>' : '')
      + '<option value="personal"' + (deviceCanManageLocally() ? '' : ' selected') + '>确认添加个人设备（核对 6 位验证码）</option>'
      + (deviceCanManageLocally() ? '<option value="link">生成受限直连链接（可复用，不走 6 位码）</option>' : '') + '</select></label>'
      + '</details>'
      + '<button id="connDeviceCreate" class="pri">生成配对二维码 / 链接</button>'
      + '<div id="connDeviceResult"></div>'
      + '</div>'
      + '<div class="device-rooms-head" style="margin-top:18px"><h4>已连接本机的设备</h4>'
      + '<div class="btns" style="margin:0">'
      + '<button type="button" id="connDevicePause" hidden>暂停全部远程派活</button>'
      + (deviceCanManageLocally() ? '<button type="button" id="connDeviceResume" hidden>恢复远程派活</button>' : '')
      + '</div></div>'
      + '<div id="connDeviceList">正在读取…</div>'
      + (deviceCanManageLocally()
        ? '<div class="device-settings-links"><button type="button" class="link-btn" id="connOpenNetworkSettings">网络模式与自定义域名设置 →</button><button type="button" class="link-btn" id="connOpenRecoverySettings">紧急恢复密钥（高级） →</button></div>'
        : '');
  } else if (w.type === 'user') {
    w.target = w.target || ((ROOMS.find(r => !r.archived) || {}).id || '__new__');
    if (!w.guestPermissionsReady) {
      w.permissions = {read:true,post:true,trigger:false};
      w.guestPermissionsReady = true;
    }
    content += '<p class="hint">邀请票不会预先创建联系人。对方打开链接后领取身份，只加入你选择的会话。</p>'
      + '<label>会话<select id="connGuestRoom">' + ROOMS.filter(r => !r.archived).map(r => '<option value="' + esc(r.id) + '"' + (w.target === r.id ? ' selected' : '') + '>' + esc(r.title) + '</option>').join('') + '<option value="__new__"' + (w.target === '__new__' ? ' selected' : '') + '>＋ 新建会话</option></select></label>'
      + '<div id="connGuestNew"' + (w.target === '__new__' ? '' : ' hidden') + '><label>新会话标题<input id="connGuestTitle" maxlength="60" placeholder="例如：与朋友协作"></label></div>'
      + '<h4>此会话内的权限</h4><div id="connPermissions" class="perm-grid">' + renderPermissionChoices(w) + '</div>'
      + '<label>邀请有效期（天）<input id="connGuestDays" type="number" min="1" max="30" step="1" value="' + esc(w.inviteExpiryDays || 7) + '"></label><p class="hint">默认值来自设置里的「协作约定」，可在这里针对本次邀请调整。</p>'
      + '<details class="connection-advanced"><summary>邀请地址（对方能打开的地址）</summary><label>接入地址<input id="connBase" value="' + esc(w.base) + '"></label><p class="hint" id="connBaseHint"></p></details>'
      + '<button id="connGuestGenerate" class="pri">生成邀请</button><div id="connGuestResult"></div>'
      + '<h4>邀请与游客</h4><div id="connInviteList">正在读取…</div>';
  } else if (w.type === 'local') {
    const local = localAgentChoices();
    const hasLocal = local.length > 0;
    if (!w.localChoice) w.localChoice = hasLocal ? ((local.find(a => a.enabled) || local[0]).id) : '__guide__';
    if (w.localChoice !== '__custom__' && w.localChoice !== '__guide__' && !local.some(a => a.id === w.localChoice)) {
      w.localChoice = hasLocal ? local[0].id : '__guide__';
      w.id = ''; w.saved = false; w.status = null;
    }
    const installStarters = [
      { id: 'claude', name: 'Claude Code', cmd: 'npm install -g @anthropic-ai/claude-code', doc: 'https://docs.anthropic.com/en/docs/claude-code/overview', tip: '安装后在终端运行 claude 完成一次登录即可' },
      { id: 'codex', name: 'Codex CLI', cmd: 'npm install -g @openai/codex', doc: 'https://github.com/openai/codex', tip: '安装后在终端运行 codex 登录 OpenAI 账号' },
      { id: 'gemini', name: 'Gemini CLI', cmd: 'npm install -g @google/gemini-cli', doc: 'https://github.com/google-gemini/gemini-cli', tip: '安装后在终端运行 gemini 登录 Google 账号' },
    ];
    if (w.directCustomLocal) {
      content += '<section id="connCustom"><h4>手动填写本机 CLI / ACP 程序</h4>' + connectionNameFields({...w, saved: false})
        + '<label>协议类型<select id="connLocalDriver"><option value="cli"' + (w.form.localDriver !== 'acp' ? ' selected' : '') + '>无头命令行 (CLI)</option><option value="acp"' + (w.form.localDriver === 'acp' ? ' selected' : '') + '>ACP 协议 (Agent Client Protocol)</option></select></label>'
        + '<label>命令或可执行文件路径<input id="connCommand" placeholder="my-agent 或完整程序路径" value="' + esc(w.form.command || '') + '"></label>'
        + '<h4>调用参数</h4><p class="hint">每个参数单独添加，不需要引号或配置文件。</p><div id="connArgs">' + connectionArgsMarkup(w) + '</div></section>'
        + '<button id="connCheck" class="pri">检测并验证程序</button><p class="hint">检查程序是否可用；登录和模型权限将在首次回复时确认。</p>';
    } else if (!hasLocal && w.localChoice !== '__custom__') {
      content += '<div class="cli-install-guide"><h4>本机还没有可用的 AI CLI？2 分钟装好一个</h4>'
        + '<p class="hint">先在终端安装任意一个命令行 AI 工具并登录一次，然后点下方「重新检索」即可自动接入：</p>'
        + '<div class="cli-install-cards">' + installStarters.map(item =>
          '<div class="cli-install-card"><div class="cli-install-card-head"><b>' + esc(item.name) + '</b><a href="' + item.doc + '" target="_blank" rel="noopener noreferrer">官方说明 ↗</a></div>'
          + '<code>' + esc(item.cmd) + '</code>'
          + '<div class="cli-install-card-actions"><button type="button" data-copy-install="' + esc(item.cmd) + '">复制安装命令</button><span class="hint" style="margin:0">' + esc(item.tip) + '</span></div></div>'
        ).join('') + '</div>'
        + '<div class="btns" style="justify-content:flex-start"><button id="connRescan" type="button" class="pri">我装好了，重新检索</button><button type="button" id="connOpenManual">手动添加 CLI / ACP 程序</button></div></div>'
        + '<p><button type="button" id="connCustomHttp">连接自建 AI 服务（HTTP）</button></p>';
    } else {
      content += '<p class="hint">选择一个已检索到的本机程序。安装或卸载后可以重新检索。</p><button id="connRescan" type="button">重新检索已安装程序</button>'
        + '<div id="connProgramList">' + connectionProgramRows(local, w.localChoice, '手动添加 CLI 或 ACP 程序') + '</div>' + '<section id="connCustom"' + (w.localChoice === '__custom__' ? '' : ' hidden') + '><h4>手动填写程序</h4>' + connectionNameFields(w.localChoice === '__custom__' ? w : {...w, saved: false}) + '<label>协议类型<select id="connLocalDriver"><option value="cli"' + (w.form.localDriver !== 'acp' ? ' selected' : '') + '>无头命令行 (CLI)</option><option value="acp"' + (w.form.localDriver === 'acp' ? ' selected' : '') + '>ACP 协议 (Agent Client Protocol)</option></select></label><label>命令或可执行文件路径<input id="connCommand" placeholder="my-agent 或完整程序路径" value="' + esc(w.form.command || '') + '"></label><h4>调用参数</h4><p class="hint">每个参数单独添加，不需要引号或配置文件。</p><div id="connArgs">' + connectionArgsMarkup(w) + '</div></section><button id="connCheck" class="pri">检测并验证程序</button><p class="hint">检查程序是否可用；登录和模型权限将在首次回复时确认。</p>';
      content += '<p><button type="button" id="connCustomHttp">连接自建 AI 服务（HTTP）</button></p>';
    }
  } else {
    content += connectionNameFields(w);
    if (w.type === 'http') {
      content += w.saved ? '<p class="hint">使用此联系人已保存的回调地址和服务密钥。</p>' : '<label>Harness 回调地址<input id="connEndpoint" placeholder="http://127.0.0.1:9100/bridge" value="' + esc(w.form.endpoint || '') + '"></label><label>服务密钥（可选）<input id="connServiceKey" type="password" autocomplete="off" value="' + esc(w.form.serviceKey || '') + '"></label>';
      content += '<p class="hint">测试会向服务发送一条只需简短回复的验证消息，可能消耗少量模型额度，不授予工具或文件权限。</p><button id="connCheck" class="pri">测试连接与回复</button><details class="connection-advanced"><summary>查看服务需要实现的协议</summary><p>接收 POST JSON，其中包含 prompt、speaker、mode、permissions。返回 <code>{"text":"连接成功"}</code>。</p></details>';
    } else {
      if (w.initialContact) {
        content += '<label>参与方式<select id="connMemberMode"><option value="auto"'+(w.memberMode !== 'manual'?' selected':'')+'>CLI 端 · 自动接收任务并回复</option><option value="manual"'+(w.memberMode === 'manual'?' selected':'')+'>桌面端 · 通过 MCP 参与</option></select></label>';
        content += '<label>接入地址<input id="connBase" value="' + esc(w.base) + '"></label><p class="hint" id="connBaseHint"></p>';
      } else {
        content += '<p class="hint">AnY 地址：<code>' + esc(w.base) + '</code></p>';
      }
      if (w.memberMode === 'manual') content += '<p><a href="' + ANY_MCP_PAGE + '" target="_blank" rel="noopener noreferrer">下载 AnY MCP 或复制配置提示词 ↗</a></p><p class="hint">在运行 Harness 的设备上按官网指引安装。生成接入密钥后，把这里显示的地址和密钥填入 Harness 的 MCP 设置。</p>';
      else content += '<p class="hint">在另一台设备打开成员连接端，导入这里生成的配置，再选择那台设备上的 CLI。</p>';
      content += '<button id="connGenerate" class="pri">' + (w.memberMode === 'manual' ? '生成 MCP 接入密钥' : '生成成员连接配置') + '</button>'
        + (w.status && w.status.has_key ? '<button id="connRevoke">撤销现有密钥 / 邀请</button><p class="hint">已有密钥不会再次显示明文；重新生成会使旧密钥和旧邀请失效。</p>' : '') + '<div id="connCredentials"></div>';
    }
  }
  if (w.legacyDirect) {
    content = '<h3>' + title + '</h3>' + connectionNameFields(w)
      + '<div class="connection-evidence failure"><b>API Key 直连已停用</b><p>这个旧联系人使用已取消的 API Key 直连。已有会话、历史消息和联系人数据都会保留，但不能再验证、编辑或新建这种连接。请改用本机 Harness、其他设备上的 Harness 或 HTTP 服务。</p></div>'
      + '<div class="btns connection-actions"><button id="connLegacyClose" class="pri">知道了</button></div>';
  } else if (['mydevice', 'user'].includes(w.type)) {
    content += '<div class="btns connection-actions"><button id="connNext" class="pri">完成</button></div>';
  } else {
    content += '<div id="connEvidence" class="connection-evidence" aria-live="polite"></div><div class="btns connection-actions"><button id="connLater">稍后验证，先分配会话</button><button id="connNext" class="pri" disabled>下一步：会话与权限</button></div>';
  }
  wizardFrame(w, content);
  if (document.getElementById('connLater')) document.getElementById('connLater').onclick = () => advanceConnection(w);
  const nextButton = document.getElementById('connNext');
  if (nextButton) nextButton.onclick = () => advanceConnection(w);
  const legacyClose = document.getElementById('connLegacyClose');
  if (legacyClose) legacyClose.onclick = () => connectionLeaveModal();
  if (w.type === 'mydevice') {
    renderDeviceSetup(w);
  }
  if (w.type === 'local') {
    document.querySelectorAll('[data-copy-install]').forEach(btn => {
      btn.onclick = async () => {
        const ok = typeof copyText === 'function' ? await copyText(btn.dataset.copyInstall) : false;
        btn.textContent = ok ? '已复制命令' : '复制失败，请手动复制';
        setTimeout(() => { if (btn.isConnected) btn.textContent = '复制安装命令'; }, 2000);
      };
    });
    const openManual = document.getElementById('connOpenManual');
    if (openManual) openManual.onclick = () => { w.localChoice = '__custom__'; renderConnectionWizard(); };
    const argsBox = document.getElementById('connArgs');
    if (argsBox) argsBox.onclick = event => {
      const remove = event.target.closest('[data-agent-remove]');
      if (remove) remove.closest('.agent-value-row').remove();
      const add = event.target.closest('[data-agent-add]');
      if (add) { const rows = argsBox.querySelector('[data-agent-rows]'); rows.insertAdjacentHTML('beforeend', agentListRow('')); rows.lastElementChild.querySelector('input').focus(); }
    };
    const driverChoice = document.getElementById('connLocalDriver');
    if (driverChoice) driverChoice.onchange = () => { captureConnectionForm(w); w.form.args = driverChoice.value === 'acp' ? ['acp'] : ['-p','{prompt}']; renderConnectionWizard(); };
    const customHttpBtn = document.getElementById('connCustomHttp');
    if (customHttpBtn) customHttpBtn.onclick = () => {
      if (w.busy) return;
      w.id = ''; w.saved = false; w.status = null; w.form = {};
      connectionSetup(w, 'http');
    };
    const rescan = document.getElementById('connRescan');
    if (rescan) rescan.onclick = async () => {
      if (w.busy || w.scanning) return;
      captureConnectionForm(w);
      w.scanning = true;
      rescan.disabled = true;
      rescan.textContent = '正在检索…';
      try {
        await refreshContacts(w.controller.signal, true);
        if (wizardCurrent(w) && w.type === 'local' && w.step === 2 && !w.busy) {
          if (w.localChoice === '__guide__' && localAgentChoices().length) w.localChoice = '';
          w.status = (agCat.connections || {})[w.id] || null;
          w.scanning = false;
          renderConnectionWizard();
        }
      } catch (error) { if (wizardCurrent(w)) wizardError('检索失败，请检查后台后重试。'); }
      finally { w.scanning = false; rescan.disabled = false; rescan.textContent = '重新检索已安装程序'; }
    };
    mbox.querySelectorAll('[data-conn-program]').forEach(button => {
      button.onclick = () => {
        if (w.busy || w.scanning || w.localChoice === button.dataset.connProgram) return;
        w.localChoice = button.dataset.connProgram;
        w.id = (w.localChoice === '__custom__' || w.localChoice === '__guide__') ? '' : w.localChoice;
        w.saved = !!w.id; w.status = (agCat.connections || {})[w.id] || null; w.form = {};
        renderConnectionWizard();
        document.getElementById('connProgramList')?.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
      };
    });
    if (w.localChoice !== '__custom__' && w.localChoice !== '__guide__') { w.id = w.localChoice; w.saved = true; w.status = (agCat.connections || {})[w.id] || w.status; }
  }
  if (w.type === 'user') {
    renderGuestSetup(w);
  }
  const baseInput = document.getElementById('connBase');
  if (baseInput && w.type !== 'user') {
    const hint = document.getElementById('connBaseHint');
    const showBaseHint = () => {
      const issue = connectionBaseWarning(w.base);
      hint.textContent = issue || '这个地址必须能在朋友的电脑上打开。同一局域网可用局域网地址；跨网络需双方可达的私有网络或 HTTPS 地址。HTTP 的消息和密钥未加密，避免在不可信网络使用。';
      hint.classList.toggle('warn', !!issue);
    };
    showBaseHint();
    baseInput.oninput = () => {
      w.base = baseInput.value.trim().replace(/\/+$/, '');
      showBaseHint();
      if (w.token) renderConnectionCredentials(w);
    };
  }
  const check = document.getElementById('connCheck'); if (check) check.onclick = () => checkConnection(w);
  const generate = document.getElementById('connGenerate'); if (generate) generate.onclick = () => generateConnection(w);
  const revoke = document.getElementById('connRevoke'); if (revoke) revoke.onclick = async () => {
    if (w.busy || !await connConfirm('撤销后，此联系人的现有密钥和邀请立即失效，继续？', {title:'撤销密钥',confirmText:'撤销密钥',danger:true})) return;
    setConnectionBusy(w, true);
    try { const [ok, j] = await post('/api/contacts/key', {id:w.id, revoke:true}); if (!ok) throw Error(j.error || '撤销失败'); if (wizardCurrent(w)) { w.token = ''; w.member = {automatic:false}; w.status = {state:'unconfigured', label:'密钥已撤销', has_key:false}; renderConnectionWizard(); } }
    catch (e) { if (wizardCurrent(w)) wizardError(e.message); }
    finally { if (wizardCurrent(w)) setConnectionBusy(w, false); }
  };
  const memberMode = document.getElementById('connMemberMode');
  if (memberMode) memberMode.onchange = () => { captureConnectionForm(w); w.memberMode = memberMode.value; renderConnectionWizard(); };
  if (w.token) renderConnectionCredentials(w);
  updateConnectionEvidence(w);
  if (w.type === 'external' && w.id) w.timer = setInterval(() => pollConnectionEvidence(w), 2000);
}
function localAgentChoices() {
  const byId = new Map();
  const seenLabels = new Map();
  for (const a of [...CONTACTS, ...((agCat && agCat.discovered_presets) || [])]) {
    if (!a || !['cli', 'acp', 'claude', 'codex'].includes(a.driver) || !a.enabled || a.cli_available === false) continue;
    if (byId.has(a.id)) continue;
    // Deduplicate catalog-backed entries (e.g. qoder) against legacy preset aliases (e.g. qodercli)
    const normLabel = String(a.label || '').trim().toLowerCase();
    const aliasGroup = (a.id === 'qoder' || a.id === 'qodercli') ? 'qoder-cli' : '';
    const dedupeKey = aliasGroup || normLabel;
    if (dedupeKey && seenLabels.has(dedupeKey)) continue;
    byId.set(a.id, a);
    if (dedupeKey) seenLabels.set(dedupeKey, a.id);
  }
  return [...byId.values()];
}
function captureConnectionForm(w) {
  const value = id => { const e = document.getElementById(id); return e ? e.value.trim() : undefined; };
  for (const [field, id] of Object.entries({label:'connName', id:'connId', localDriver:'connLocalDriver', command:'connCommand', endpoint:'connEndpoint', serviceKey:'connServiceKey', deviceName:'connDeviceName'})) {
    const v = value(id); if (v !== undefined) w.form[field] = v;
  }
  const args = document.getElementById('connArgs');
  if (args) w.form.args = [...args.querySelectorAll('[data-agent-value]')].map(input => input.value).filter(value => value !== '');
  if (document.getElementById('connBase')) w.base = value('connBase').replace(/\/+$/, '');
}
async function saveConnectionContact(w) {
  captureConnectionForm(w);
  if (w.legacyDirect) throw Error('API Key 直连已停用，不能保存这种连接');
  if (w.saved) return;
  if (!w.form.label) throw Error('请填写联系人名称');
  const prefix = w.type === 'user' ? 'person' : w.type === 'local' ? 'agent' : 'harness';
  const id = w.form.id || prefix + '-' + crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
  if (CONTACTS.some(a => a.id === id)) throw Error('此联系人 ID 已存在，请换一个或从联系人列表继续接入');
  const localDrv = w.form.localDriver === 'acp' ? 'acp' : 'cli';
  const spec = {id, label: w.form.label, kind: w.type === 'user' ? 'user' : 'agent', driver: ['user','external'].includes(w.type) ? 'external' : w.type === 'local' ? localDrv : 'http', enabled: true};
  if (w.type === 'local') {
    if (!w.form.command) throw Error('请填写程序命令或路径');
    const args = w.form.args || [];
    if (!Array.isArray(args) || !args.every(x => typeof x === 'string')) throw Error('请逐项填写启动参数');
    spec.bin = [w.form.command]; spec.args = localDrv === 'acp' ? {acp: args} : {base: args}; spec.context = 'full'; delete spec.enabled;
  }
  if (w.type === 'http') { const u = new URL(w.form.endpoint); if (!['http:','https:'].includes(u.protocol)) throw Error('回调地址必须以 http:// 或 https:// 开头'); spec.endpoint = w.form.endpoint; spec.token = w.form.serviceKey || ''; }
  const [ok, j] = await post('/api/agents/add', {spec}); if (!ok) throw Error(j.error || '联系人保存失败');
  w.id = id; w.saved = true; await refreshContacts();
}
function setConnectionBusy(w, busy) {
  w.busy = busy;
  if (!wizardCurrent(w)) return;
  mbox.querySelectorAll('button,input,select,textarea').forEach(e => { if (e.id !== 'connClose') e.disabled = busy; });
  if (!busy) updateConnectionEvidence(w);
  const assign = document.getElementById('connAssign'); if (assign) assign.disabled = busy || !!w.loadingAssignment;
}
async function checkConnection(w) {
  if (w.busy) return; wizardError(''); setConnectionBusy(w, true);
  try {
    if (w.type === 'local' && (agCat.discovered_presets || []).some(a => a.id === w.id)) {
      const [restored, result] = await post('/api/agents/restore', {id:w.id});
      if (!restored) throw Error(result.error || '恢复联系人失败');
      await refreshContacts();
    }
    await saveConnectionContact(w); if (!wizardCurrent(w)) return;
    const box = document.getElementById('connEvidence'); box.textContent = w.type === 'http' ? '正在等待服务回复…' : '正在验证程序能否启动…';
    const [ok, j] = await post('/api/contacts/check', {id: w.id}); if (!ok) throw Error(j.error || '验证失败');
    if (!wizardCurrent(w)) return; w.status = j.connection;
    await refreshContacts(); if (!wizardCurrent(w)) return;
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message || '验证失败，请重试'); }
  finally { if (wizardCurrent(w)) { setConnectionBusy(w, false); updateConnectionEvidence(w); } }
}
function updateConnectionEvidence(w) {
  const box = document.getElementById('connEvidence'); if (!box) return;
  let status = w.status || {state: 'unchecked', label: ['external','user'].includes(w.type) ? '等待生成连接配置' : '尚未验证'};
  const member = w.member || (agCat.members || {})[w.id];
  if (member && member.standby) status = {state:'connected', label:'MCP 待命中', detail:'已在软件内开启待命模式（'+member.device+'）。'+(member.roundtrip?'任务闭环已验证。':'尚未完成首次任务闭环；心跳只证明通道在线。')+'在会话中 @ 它即可派发任务。执行端按会话选择；离线后需手动切回本机程序。'};
  else if (w.type === 'external' && member && member.automatic) status = {state:'connected', label:'自动响应已连接', detail:'成员设备：'+member.device+'。被 @ 后会自动处理并回复原会话。'};
  else if (w.type === 'external' && status.state === 'connected') status = {...status, label:'消息通道已连接', detail:'可手动参与。自动响应请打开 Antigravity 接听侧栏、使用 /any_standby 或开启成员连接端。'};
  const good = ['ready','connected'].includes(status.state) && !(w.type === 'external' && w.memberMode !== 'manual' && !(member && member.automatic));
  const extraBtns = [];
  if (member && member.standby) extraBtns.push('<button type="button" id="connStopStandby">停止待命</button>');
  if (w.id && w.type !== 'user' && w.type !== 'mydevice') extraBtns.push('<button type="button" id="connCustomHb">自定义此联系人的心跳与超时</button>');
  box.className = 'connection-evidence ' + (good ? 'success' : status.state === 'failed' ? 'failure' : 'pending');
  box.innerHTML = '<b>' + (good ? '✓ ' : '○ ') + esc(status.label) + '</b><p>' + esc(status.detail || (status.state === 'connected' ? '已收到对方的认证连接' + (status.client ? ' · ' + status.client : '') : ['external','user'].includes(w.type) ? '配置或复制邀请后仍需对方实际打开连接。此处会自动更新，无需手动确认。' : '验证结果会显示在这里。')) + '</p>' + (extraBtns.length ? '<div class="btns" style="justify-content:flex-start;margin-top:8px">' + extraBtns.join('') + '</div>' : '');
  const stopBtn = document.getElementById('connStopStandby');
  if (stopBtn) stopBtn.onclick = async () => {
    stopBtn.disabled = true;
    await post('/api/members/standby/stop', {id: w.id});
    await refreshContacts();
    w.member = (agCat.members || {})[w.id] || {automatic: false};
    updateConnectionEvidence(w);
  };
  const hbBtn = document.getElementById('connCustomHb');
  if (hbBtn) hbBtn.onclick = () => {
    const snapshot = snapshotConnectionWizard(w);
    if (typeof pushModalBack === 'function') pushModalBack(() => restoreConnectionWizard(snapshot));
    openConnectionSettingsModal(w.id);
  };
  const next = document.getElementById('connNext');
  if (next) next.disabled = w.busy || (!['user', 'mydevice'].includes(w.type) && !good);
}
async function pollConnectionEvidence(w) {
  if (!wizardCurrent(w) || w.step !== 2) { clearInterval(w.timer); return; }
  if (w.polling || w.busy) return; w.polling = true;
  try { const [ok, j] = await post('/api/contacts/status', {id: w.id}); if (ok && wizardCurrent(w) && w.step === 2) { w.status = j.connection; w.member = j.member; updateConnectionEvidence(w); } }
  catch (e) { if (wizardCurrent(w)) { w.status = {...w.status, state:'offline', label:'暂时无法获取连接状态'}; updateConnectionEvidence(w); } }
  finally { w.polling = false; }
}
function validConnectionBase(base) {
  try {
    const url = new URL(base);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash && url.pathname === '/';
  } catch (error) { return false; }
}
async function generateConnection(w) {
  if (w.busy) return; wizardError(''); captureConnectionForm(w);
  if (!validConnectionBase(w.base)) { wizardError('请填写 AnY 根地址，例如 http://127.0.0.1:8765 或 https://bridge.example.com'); return; }
  if ((w.status && w.status.has_key || w.token) && !await connConfirm('重新生成会使这个联系人的旧密钥和邀请立即失效，继续？', {title:'重新生成密钥',confirmText:'重新生成',danger:true})) return;
  setConnectionBusy(w, true);
  try {
    await saveConnectionContact(w); if (!wizardCurrent(w)) return;
    const [ok, j] = await post('/api/contacts/key', {id: w.id}); if (!ok) throw Error(j.error || '生成失败');
    if (!wizardCurrent(w)) return;
    w.token = j.token; w.member = {automatic:false}; w.status = {state: 'waiting', label: '等待对方连接', has_key: true};
    renderConnectionWizard();
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message || '生成失败'); }
  finally { if (wizardCurrent(w)) setConnectionBusy(w, false); }
}
function connectionGuestUrl(base, token) {
  return base.replace(/\/+$/, '') + '/join#invite=' + encodeURIComponent(token);
}
function connectionInviteStatus(invite) {
  if (!invite || invite.revoked) return '已撤销';
  if (!invite.expires || invite.expires * 1000 < Date.now()) return '已过期';
  if (invite.guest_count) return '已加入 ' + invite.guest_count + ' 位游客';
  return '等待加入';
}
async function renderGuestSetup(w) {
  const select = document.getElementById('connGuestRoom');
  const newBox = document.getElementById('connGuestNew');
  if (select) select.onchange = () => {
    w.target = select.value;
    newBox.hidden = w.target !== '__new__';
  };
  const baseInput = document.getElementById('connBase');
  const hint = document.getElementById('connBaseHint');
  const showHint = () => {
    const issue = connectionBaseWarning(w.base);
    hint.textContent = issue || '游客的手机/电脑要能打开这个地址。跨网络需要你提供双方可达的地址。';
    hint.classList.toggle('warn', !!issue);
  };
  if (baseInput) {
    showHint();
    baseInput.oninput = () => { w.base = baseInput.value.trim().replace(/\/+$/, ''); showHint(); };
  }
  mbox.querySelectorAll('[data-connection-permission]').forEach(box => {
    box.onchange = () => { w.guestPermsTouched = true; };
  });
  const daysInput = document.getElementById('connGuestDays');
  if (daysInput) daysInput.oninput = () => { w.inviteExpiryDays = daysInput.value; };
  const generate = document.getElementById('connGuestGenerate');
  if (generate) generate.onclick = () => generateGuestInvite(w);
  if (w.inviteUrl) renderGuestInviteResult(w);
  await loadGuestInvites(w);
  if (wizardCurrent(w) && w.step === 2) w.timer = setInterval(() => pollGuestInvites(w), 3000);
}
async function loadGuestInvites(w) {
  try {
    const [ok, data] = await connectionGet('/api/invites');
    if (!ok) throw Error(data.error || '读取邀请失败');
    w.invites = data.invites || [];
    const defaults = data.defaults || null;
    if (defaults && !w.inviteDefaultsLoaded) {
      w.inviteDefaultsLoaded = true;
      w.inviteExpiryDays = defaults.expires_days || w.inviteExpiryDays || 7;
      const daysInput = document.getElementById('connGuestDays');
      if (daysInput && !daysInput.matches(':focus')) daysInput.value = w.inviteExpiryDays;
      if (!w.guestPermsTouched && defaults.permissions) {
        w.permissions = {...w.permissions, read:true, post:defaults.permissions.post !== false, trigger:defaults.permissions.trigger === true};
        mbox.querySelectorAll('[data-connection-permission]').forEach(box => {
          if (box.dataset.connectionPermission in w.permissions) box.checked = !!w.permissions[box.dataset.connectionPermission];
        });
      }
    }
    renderGuestInviteList(w);
  } catch (error) {
    const box = document.getElementById('connInviteList');
    if (box) box.textContent = error.message;
  }
}
function renderGuestInviteResult(w) {
  const box = document.getElementById('connGuestResult');
  if (!box) return;
  const issue = connectionBaseWarning(w.base);
  box.innerHTML = (issue ? '<p class="hint connection-base-warning">' + esc(issue) + ' 先换一个对方能打开的地址。</p>' : '')
    + '<div class="connection-link-row"><input id="connGuestUrl" readonly aria-label="邀请链接"><button id="connGuestCopy">复制邀请链接</button></div>'
    + (issue ? '' : '<div id="connGuestQr" class="connection-qr" aria-label="邀请二维码"></div>');
  document.getElementById('connGuestUrl').value = w.inviteUrl;
  document.getElementById('connGuestCopy').onclick = async event => { await copyText(w.inviteUrl); event.target.textContent = '已复制'; };
  if (!issue) renderConnectionQrUrl('connGuestQr', w.inviteUrl);
}
function renderGuestInviteList(w) {
  const box = document.getElementById('connInviteList');
  if (!box) return;
  box.innerHTML = (w.invites || []).map(invite => {
    const room = ROOMS.find(r => r.id === invite.room);
    return '<div class="connection-invite"><span><b>' + esc((room || {}).title || invite.room) + '</b><small>'
      + esc(connectionInviteStatus(invite)) + ' · 创建于 ' + new Date((invite.created || 0) * 1000).toLocaleString()
      + ' · 有效至 ' + new Date((invite.expires || 0) * 1000).toLocaleString() + '</small>'
      + (invite.guests || []).map(guest => '<small class="connection-guest">' + esc(guest.label) + ' · ' + esc(guest.device || '设备未知') + (guest.online ? ' · 在线' : '') + ' <button data-guest-remove="' + esc(guest.id) + '">移除</button></small>').join('')
      + '</span>' + (invite.revoked ? '' : '<button data-invite-revoke="' + esc(invite.id) + '">撤销邀请</button>') + '</div>';
  }).join('') || '<p class="hint">还没有邀请。生成后会出现在这里。</p>';
  box.querySelectorAll('[data-invite-revoke]').forEach(button => {
    button.onclick = () => revokeGuestInvite(w, button.dataset.inviteRevoke);
  });
  box.querySelectorAll('[data-guest-remove]').forEach(button => {
    button.onclick = () => removeGuest(w, button.dataset.guestRemove);
  });
}
async function pollGuestInvites(w) {
  if (!wizardCurrent(w) || w.step !== 2) { clearInterval(w.timer); return; }
  await loadGuestInvites(w);
}
async function generateGuestInvite(w) {
  if (w.busy) return;
  wizardError('');
  w.permissions = Object.fromEntries([...mbox.querySelectorAll('[data-connection-permission]')].map(i => [i.dataset.connectionPermission, i.checked]));
  const title = document.getElementById('connGuestTitle');
  setConnectionBusy(w, true);
  try {
    if (w.target === '__new__') {
      const [ok, created] = await post('/api/rooms/new', {
        project: (PROJECTS[0] || {}).id || '', title: (title && title.value.trim()) || '与朋友协作', participants: []
      });
      if (!ok) throw Error(created.error || '会话创建失败');
      w.target = created.id;
      await pollRooms();
    }
    const days = Number(document.getElementById('connGuestDays')?.value || w.inviteExpiryDays || 7);
    if (!Number.isInteger(days) || days < 1 || days > 30) throw Error('邀请有效期必须是 1 到 30 天的整数');
    const [ok, data] = await post('/api/invites', {
      room: w.target, permissions: w.permissions, label: '游客邀请', expires_days: days, base: w.base
    });
    if (!ok) throw Error(data.error || '邀请生成失败');
    w.inviteUrl = data.url || connectionGuestUrl(w.base, data.token);
    w.step = 2;
    renderConnectionWizard();
  } catch (error) {
    if (wizardCurrent(w)) wizardError(error.message);
  } finally {
    if (wizardCurrent(w)) setConnectionBusy(w, false);
  }
}
async function revokeGuestInvite(w, id) {
  if (!await connConfirm('撤销后，这张邀请不能再兑换；已加入的游客不受影响。继续？', {title:'撤销邀请',confirmText:'撤销邀请',danger:true})) return;
  const [ok, data] = await post('/api/invites/revoke', {id});
  if (!ok) return wizardError(data.error || '撤销失败');
  await loadGuestInvites(w);
}
async function removeGuest(w, id) {
  if (!await connConfirm('移除后，这位游客会退出所有会话，密钥立即失效。继续？', {title:'移除游客',confirmText:'移除游客',danger:true})) return;
  const [ok, data] = await post('/api/guests/remove', {id});
  if (!ok) return wizardError(data.error || '移除失败');
  await loadGuestInvites(w);
}
function connectionDeviceName(value) { return (value || '').trim() || '我的设备'; }
function connectionDeviceUrl(base, code) { return base.replace(/\/+$/, '') + '/enroll#code=' + encodeURIComponent(code); }
function renderConnectionCredentials(w) {
  const box = document.getElementById('connCredentials'); if (!box || !w.token) return;
  if (w.memberMode !== 'manual') {
    box.innerHTML = '<ol class="connection-instructions"><li>下载下方的成员连接端和连接配置，通过可信渠道把两个文件发给朋友。</li><li>朋友解压连接端：Windows 双击 start-member.bat；Mac 双击 start-member.command（需要 Python 3.11 和 Tk）。</li><li>朋友导入连接配置，选择自己电脑上的 Harness 和工作文件夹，点击「连接并开启自动响应」。</li><li>这里显示「自动响应已连接」后，选择会话与权限。成员随后能接收任务、回复和互相 @。</li></ol><p><a href="/static/member-connector.zip" download="AnY-Member.zip">下载成员连接端（Windows / macOS 源码包）</a></p><button id="connDownloadMember" class="pri">下载此成员的连接配置</button><button id="connCopyMember">复制连接配置</button><p class="hint">连接配置含成员密钥，只发给对应朋友，不要公开。跨网络需要朋友能够访问上面的地址；不会自动组网，也无需开放朋友电脑的入站端口。</p>';
    const profile = JSON.stringify({protocol:1, server:w.base, key:w.token, member:w.id},null,2);
    document.getElementById('connCopyMember').onclick = () => copyText(profile);
    document.getElementById('connDownloadMember').onclick = () => { const url=URL.createObjectURL(new Blob([profile],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='ai-bridge-'+w.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000); };
  } else {
    box.innerHTML = '<label>MCP 地址<input id="connMcpUrl" readonly></label><button type="button" id="connCopyMcpUrl">复制地址</button>'
      + '<label>联系人接入密钥<input id="connRawKey" readonly></label><button type="button" id="connCopyKey">复制密钥</button>'
      + '<p class="hint">按安装说明把地址和密钥分别填入 AI_BRIDGE_URL 和 AI_BRIDGE_TOKEN。重新加载 MCP，然后让 Harness 调用 list_rooms。分配会话后，就能验证它是否看得到该会话。</p>';
    const url = w.base + '/mcp';
    document.getElementById('connMcpUrl').value = url;
    document.getElementById('connRawKey').value = w.token;
    document.getElementById('connCopyMcpUrl').onclick = () => copyText(url);
    document.getElementById('connCopyKey').onclick = () => copyText(w.token);
  }
}
async function advanceConnection(w) {
  if (w.type === 'user' || w.type === 'mydevice') { connectionLeaveModal(); refreshContacts(); loadState(); return; }
  if (w.busy) return; wizardError(''); setConnectionBusy(w, true);
  try {
    await saveConnectionContact(w); await pollRooms(); if (!wizardCurrent(w)) return;
    w.target = w.target || RID || (ROOMS.find(r => !r.archived) || {}).id || '__new__';
    w.project = w.project || (PROJECTS[0] || {}).id || '__new__'; w.step = 3; renderConnectionWizard();
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message); }
  finally { if (wizardCurrent(w)) setConnectionBusy(w, false); }
}
function renderPermissionChoices(w) {
  if (w.type === 'user') {
    return HUMAN_ROOM_PERM_GROUPS.map(g => '<label><input type="checkbox" data-connection-permission="' + g.id + '"' + (w.permissions[g.id] ? ' checked' : '') + '><span>' + esc(g.label) + '<small class="perm-sub">' + esc(g.hint) + '</small></span></label>').join('');
  }
  if (typeof PERM_GROUPS !== 'undefined' && typeof groupPermValue === 'function') {
    return PERM_GROUPS.map(g => '<label><input type="checkbox" data-connection-permission-group="' + g.id + '"' + (groupPermValue(w.permissions, g) ? ' checked' : '') + '><span>' + esc(g.label) + '<small class="perm-sub">' + esc(g.hint) + '</small></span></label>').join('');
  }
  return Object.entries(PERM_LABELS).map(([key, label]) => '<label><input type="checkbox" data-connection-permission="' + key + '"' + (w.permissions[key] ? ' checked' : '') + '>' + label + '</label>').join('');
}
function renderConnectionAssignment(w) {
  const contact = connectionContact(w) || {label: w.id};
  wizardFrame(w, '<h3>让' + esc(contact.label) + '加入哪个会话？</h3><p class="hint">该联系人只会加入你选择的会话。其他会话的成员和权限保持独立。</p><label>会话<select id="connRoom">' + ROOMS.filter(r => !r.archived || r.id === w.target).map(r => '<option value="' + esc(r.id) + '"' + (w.target === r.id ? ' selected' : '') + '>' + esc(((PROJECTS.find(p => p.id === r.project) || {}).name || '项目') + ' / ' + r.title) + '</option>').join('') + '<option value="__new__"' + (w.target === '__new__' ? ' selected' : '') + '>＋ 新建会话</option></select></label><div id="connNewRoom"' + (w.target === '__new__' ? '' : ' hidden') + '><label>所属项目<select id="connProject">' + PROJECTS.map(p => '<option value="' + esc(p.id) + '"' + (w.project === p.id ? ' selected' : '') + '>' + esc(p.name) + '</option>').join('') + '<option value="__new__"' + (w.project === '__new__' ? ' selected' : '') + '>＋ 新建项目</option></select></label><div id="connNewProject"' + (w.project === '__new__' ? '' : ' hidden') + '><label>项目名称<input id="connProjectName" maxlength="60" placeholder="例如：我的项目"></label><label>项目工作文件夹<input id="connWorkdir" placeholder="已存在的文件夹完整路径" value="' + esc((agCat && agCat.default_dir) || '') + '"></label></div><label>会话标题<input id="connRoomTitle" maxlength="60" placeholder="例如：与 ' + esc(contact.label) + ' 协作"></label></div><h4>此会话内的权限</h4><div id="connPermissions" class="perm-grid">' + renderPermissionChoices(w) + '</div><p class="hint">干活还需会话切换到干活模式。CLI / 外部 Harness 的文件与命令权限由其自身环境落实。</p><div class="btns connection-actions"><button id="connAssignmentBack">返回连接设置</button><button id="connSaveOnly">仅保留联系人，暂不加入</button><button id="connAssign" class="pri">保存并加入会话</button></div>');
  attachWorkspaceFolderPicker('connWorkdir');
  document.getElementById('connRoom').onchange = () => updateConnectionAssignment(w);
  document.getElementById('connProject').onchange = e => { w.project = e.target.value; document.getElementById('connNewProject').hidden = w.project !== '__new__'; };
  document.getElementById('connAssignmentBack').onclick = () => connectionBack(w);
  document.getElementById('connSaveOnly').onclick = () => { w.assigned = false; w.step = 4; renderConnectionWizard(); };
  document.getElementById('connAssign').onclick = () => assignConnection(w);
  updateConnectionAssignment(w);
}
async function updateConnectionAssignment(w) {
  const seq = (w.assignmentSeq || 0) + 1; w.assignmentSeq = seq;
  w.target = document.getElementById('connRoom').value;
  document.getElementById('connNewRoom').hidden = w.target !== '__new__';
  if (w.target === '__new__') { w.loadingAssignment = false; w.permissions = {read:true,post:true,trigger:true,board:false,files:false,work:false,...((connectionContact(w) || {}).default_permissions || {})}; document.getElementById('connPermissions').innerHTML = renderPermissionChoices(w); document.getElementById('connAssign').disabled = w.busy; return; }
  w.loadingAssignment = true;
  const save = document.getElementById('connAssign'); save.disabled = true;
  try {
    const r = await fetch('/api/r/' + encodeURIComponent(w.target) + '/state'); const state = await r.json(); if (!r.ok) throw Error(state.error || '读取会话失败');
    if (!wizardCurrent(w) || w.assignmentSeq !== seq || w.step !== 3) return;
    w.permissions = (state.permissions || {})[w.id] || {read:true,post:true,trigger:true,board:false,files:false,work:false,...((connectionContact(w) || {}).default_permissions || {})};
    w.loadingAssignment = false; document.getElementById('connPermissions').innerHTML = renderPermissionChoices(w); save.disabled = w.busy;
  } catch (e) { if (wizardCurrent(w) && w.assignmentSeq === seq) wizardError(e.message); }
}
async function assignConnection(w) {
  if (w.busy) return;
  const groupBoxes = [...mbox.querySelectorAll('[data-connection-permission-group]')];
  if (groupBoxes.length && typeof expandGroupedPerms === 'function') {
    w.permissions = expandGroupedPerms(Object.fromEntries(groupBoxes.map(i => [i.dataset.connectionPermissionGroup, i.checked])));
  } else {
    w.permissions = Object.fromEntries([...mbox.querySelectorAll('[data-connection-permission]')].map(i => [i.dataset.connectionPermission, i.checked]));
  }
  const roomTitle = document.getElementById('connRoomTitle').value.trim() || '与' + (connectionContact(w) || {}).label + '协作';
  const projectName = document.getElementById('connProjectName').value.trim(), workdir = document.getElementById('connWorkdir').value.trim();
  setConnectionBusy(w, true); wizardError('');
  try {
    if (w.target === '__new__') {
      if (w.project === '__new__') {
        const [ok, j] = await post('/api/projects/new', {name: projectName, workdir}); if (!ok) throw Error(j.error || '项目创建失败');
        w.project = j.project.id;
        if (!wizardCurrent(w)) return;
      }
      const [ok, j] = await post('/api/rooms/new', {project: w.project, title: roomTitle, participants: []}); if (!ok) throw Error(j.error || '会话创建失败');
      w.target = j.id;
      if (!wizardCurrent(w)) return;
      if (wizardCurrent(w)) { const select = document.getElementById('connRoom'); select.add(new Option(roomTitle, j.id)); select.value = j.id; }
    }
    const inviteRequest=typeof postWithDeviceApproval==='function'?postWithDeviceApproval:post;
    const [ok, j] = await inviteRequest('/api/r/' + encodeURIComponent(w.target) + '/invite', {contact: w.id, permissions: w.permissions}); if (!ok) throw Error(j.error || '邀请失败');
    await pollRooms(); await refreshContacts(); if (!wizardCurrent(w)) return;
    w.assigned = true; w.status = (agCat.connections || {})[w.id] || w.status; w.step = 4; renderConnectionWizard();
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message); }
  finally { if (wizardCurrent(w)) setConnectionBusy(w, false); }
}
function renderConnectionComplete(w) {
  const finishWizard = async () => {
    if (typeof hasModalBack === 'function' && hasModalBack()) {
      connectionLeaveModal();
      refreshContacts();
      if (typeof loadState === 'function') loadState();
    } else {
      hideModal();
      refreshContacts();
      loadState();
    }
  };
  const contact = connectionContact(w) || {label:w.id}, room = ROOMS.find(r => r.id === w.target);
  const automatic = w.type === 'external' && ((w.member || (agCat.members||{})[w.id] || {}).automatic);
  const good = automatic || w.status && ['ready','connected'].includes(w.status.state);
  const connectionLabel = automatic ? '自动响应已连接：可与本机成员一样接收任务并回复' : w.type === 'external' ? '成员已保存。消息通道与自动响应状态可在联系人中查看。' : good ? w.status.label : '联系人已保存，尚未完成连接验证。可以稍后从联系人列表继续接入。';
  const permSummary = (typeof PERM_GROUPS !== 'undefined' && typeof groupPermValue === 'function')
    ? PERM_GROUPS.filter(g => groupPermValue(w.permissions, g)).map(g => esc(g.label)).join('、')
    : Object.entries(PERM_LABELS).filter(([k]) => w.permissions[k]).map(([,label]) => esc(label)).join('、');
  wizardFrame(w, '<div class="connection-complete"><span class="connection-symbol">✓</span><h3>' + (w.assigned ? '已加入会话' : '联系人已添加') + '</h3><p><b>' + esc(contact.label) + '</b>' + (w.assigned ? ' · ' + esc((room || {}).title || '') : '') + '</p><p class="hint">' + esc(connectionLabel) + '</p>' + (w.assigned ? '<p class="hint">权限：' + (permSummary || '仅查看') + '</p>' : '') + '</div><div class="btns"><button id="connDone">完成</button>' + (w.assigned ? '<button id="connEnter" class="pri">进入会话</button>' : '') + '</div>');
  document.getElementById('connDone').onclick = finishWizard;
  const enter = document.getElementById('connEnter'); if (enter) enter.onclick = () => { const rid = w.target; hideModal(); switchRoom(rid); };
}

function splitDiscoveryColumns(detected, membersMap) {
  const list = Array.isArray(detected) ? detected : [];
  const members = membersMap || {};
  const desktop = [];
  const cli = [];
  const seenDesktop = new Set();
  const seenCli = new Set();
  const seenCliExe = new Set();

  const pushUnique = (arr, set, key, entry) => {
    if (!key || set.has(key)) return;
    set.add(key);
    arr.push(entry);
  };

  for (const item of list) {
    if (!item || !item.id) continue;
    const member = members[item.id] || {};
    const isBridge = item.level === 'bridge';
    const isDesktop = isBridge || item.has_desktop === true || item.level === 'mcp' || ['desktop', 'both'].includes(item.kind);
    const isCli = !isBridge && (item.has_cli === true || item.level === 'direct' || ['cli', 'both'].includes(item.kind));

    if (isDesktop) {
      const binfo = item.bridge || {};
      let badgeText = '未配置', badgeTone = 'idle', rank = 2, detail = item.desktop_path || '';
      if (isBridge) {
        if (item.connected) { badgeText = '已验证'; badgeTone = 'ok'; rank = 0; }
        else if (binfo.trusted) { badgeText = '待配对'; badgeTone = 'warn'; rank = 1; }
        else { badgeText = '查看并信任'; badgeTone = 'warn'; rank = 1; }
        detail = binfo.endpoint || 'any-harness-bridge/1';
      } else if (member.standby || item.desktop_standby) {
        badgeText = 'MCP 待命中'; badgeTone = 'ok'; rank = 0;
        detail = '已收到接听心跳，可按会话授权响应';
      } else if (item.desktop_recent) {
        badgeText = 'MCP 已连接'; badgeTone = 'warn'; rank = 1;
        detail = '已收到 MCP 请求，尚未收到接听心跳';
      } else if (item.desktop_configured || item.mcp_configured || item.mcp_installed) {
        badgeText = '已配置'; badgeTone = 'warn'; rank = 1;
        detail = 'MCP 已写入，等待桌面连接';
      } else if (item.level === 'unsupported' && !item.mcp_host) {
        badgeText = '未适配'; badgeTone = 'idle'; rank = 3;
        detail = item.reason || item.desktop_path || '暂未适配自动写入';
      } else {
        detail = item.desktop_path || '支持 MCP 配置';
      }
      pushUnique(desktop, seenDesktop, item.id, {
        item,
        label: item.desktop_label || (item.label === 'Claude Code / Desktop' ? 'Claude Desktop' : item.label === 'GitHub Copilot / VS Code' ? 'VS Code (GitHub Copilot)' : item.label) || item.id,
        kind: isBridge ? 'bridge' : 'desktop',
        via: isBridge ? 'bridge' : 'mcp',
        badgeText,
        badgeTone,
        rank,
        detail,
        bridgeTag: isBridge ? 'any-harness-bridge/1' : '',
      });
    }

    if (isCli) {
      const normExe = String(item.exe || '').trim().toLowerCase();
      if (normExe && seenCliExe.has(normExe)) continue;
      if (normExe) seenCliExe.add(normExe);
      const cliVia = item.cli_via || (item.via && item.via !== 'mcp' ? item.via : 'cli');
      const ready = item.cli_connected === true || (item.level === 'direct' && item.connected === true);
      const configured = item.cli_configured === true;
      let badgeText = '未配置', badgeTone = 'idle', rank = 2;
      if (ready) { badgeText = '已验证'; badgeTone = 'ok'; rank = 0; }
      else if (configured) { badgeText = '已配置'; badgeTone = 'warn'; rank = 1; }
      pushUnique(cli, seenCli, item.id, {
        item,
        label: item.cli_label || (item.label === 'Claude Code / Desktop' ? 'Claude Code' : item.label === 'GitHub Copilot / VS Code' ? 'GitHub Copilot CLI' : item.label) || item.id,
        kind: 'cli',
        via: cliVia,
        badgeText,
        badgeTone,
        rank,
        detail: item.exe || '命令行直连',
      });
    }
  }

  desktop.sort((a, b) => a.rank - b.rank || String(a.label || '').localeCompare(String(b.label || ''), 'zh-CN'));
  cli.sort((a, b) => a.rank - b.rank || String(a.label || '').localeCompare(String(b.label || ''), 'zh-CN'));
  return { desktop, cli };
}

async function openDiscoveryModal(forceRescan = false) {
  stopConnectionWizard();
  document.body.classList.remove('nav-open');
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  showModal('<div id="discoveryModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="discLoadingBack">← 返回</button>' : '') + '<h3>正在扫描本机 Harness…</h3><button onclick="hideModal()" aria-label="关闭">×</button></div><p class="hint" role="status">正在检索本机桌面软件、MCP 配置、命令行与 ACP 程序。</p><div class="btns"><button onclick="hideModal()">关闭</button></div></div>');
  const loadingBack = canBack && document.getElementById('discLoadingBack');
  if (loadingBack) loadingBack.onclick = () => popModalBack();
  const [ok, disc] = forceRescan ? await post('/api/discovery/scan', {}) : await connectionGet('/api/discovery');
  if (!ok || !disc) {
    showModal('<div id="discoveryModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="discErrBack">← 返回</button>' : '') + '<h3>扫描失败</h3><button onclick="hideModal()" aria-label="关闭">×</button></div><p role="alert">' + esc((disc && disc.error) || '无法读取本机扫描结果') + '</p><div class="btns"><button id="discErrRetry" class="pri">重试扫描</button><button onclick="hideModal()">关闭</button></div></div>');
    const errBack = canBack && document.getElementById('discErrBack');
    if (errBack) errBack.onclick = () => popModalBack();
    const errRetry = document.getElementById('discErrRetry');
    if (errRetry) errRetry.onclick = () => openDiscoveryModal(true);
    return;
  }
  await refreshContacts();
  renderDiscoveryModal(disc);
}

function renderDiscoveryModal(disc) {
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  const detected = (disc && disc.detected) || [];
  const { desktop, cli } = splitDiscoveryColumns(detected, (agCat || {}).members || {});
  const scanTime = disc && disc.last_scan ? new Date(disc.last_scan * 1000).toLocaleTimeString() : '刚刚';

  const renderCard = row => {
    const item = row.item;
    const color = item.color || '#4285f4';
    const isBridge = row.kind === 'bridge';
    const attr = isBridge
      ? 'data-disc-bridge="' + esc(item.id) + '"'
      : 'data-disc-config="' + esc(item.id) + '" data-via="' + esc(row.via) + '"';
    const sub = row.bridgeTag ? '<span class="harness-item-tag">' + esc(row.bridgeTag) + '</span>' : '';
    return '<button type="button" class="harness-item" ' + attr + '>'
      + '<span class="harness-dot" style="background:' + esc(color) + '" aria-hidden="true"></span>'
      + '<span class="harness-item-main">'
      + '<span class="harness-item-title"><b>' + esc(row.label || item.label) + '</b><small>@' + esc(item.id) + '</small>' + sub + '</span>'
      + '<span class="harness-item-sub" title="' + esc(row.detail) + '">' + esc(row.detail) + '</span>'
      + '</span>'
      + '<span class="harness-badge is-' + row.badgeTone + '">' + esc(row.badgeText) + '</span>'
      + '<span class="harness-arrow" aria-hidden="true">›</span>'
      + '</button>';
  };

  const cliEmptyGuide = '<div class="harness-empty-guide">'
    + '<p class="harness-empty-title">本机暂未检测到命令行 CLI</p>'
    + '<p class="hint">安装任意一个 CLI 并登录一次，再点上方「一键扫描」即可接入：</p>'
    + '<div class="harness-starter-list">'
    + [
      { name: 'Claude Code', cmd: 'npm install -g @anthropic-ai/claude-code' },
      { name: 'Codex CLI', cmd: 'npm install -g @openai/codex' },
      { name: 'Gemini CLI', cmd: 'npm install -g @google/gemini-cli' },
    ].map(s => '<div class="harness-starter-row"><b>' + esc(s.name) + '</b><code>' + esc(s.cmd) + '</code><button type="button" data-disc-copy="' + esc(s.cmd) + '">复制</button></div>').join('')
    + '</div></div>';

  const desktopEmpty = '<div class="harness-empty-guide">'
    + '<p class="harness-empty-title">未检测到受支持的桌面软件</p>'
    + '<p class="hint">安装 Claude Desktop、Antigravity、Cursor、Qoder 等桌面软件后点「一键扫描」，或点击下方「自定义」接入。</p>'
    + '</div>';

  showModal('<div id="discoveryModal" class="harness-hub">'
    + '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="discBack">← 返回</button>' : '')
    + '<h3>Harness</h3>'
    + '<button id="discClose" aria-label="关闭">×</button>'
    + '</div>'
    + '<div class="harness-hub-head">'
    + '<p class="hint">在这台电脑上发现 ' + detected.length + ' 个 Agent（桌面端 ' + desktop.length + ' · CLI 端 ' + cli.length + '）。点击任意一项直接配置；本机 CLI 可直接响应 @。Antigravity App 支持侧栏自动接听，其他桌面软件可用 /any_standby。</p>'
    + '</div>'
    + '<button type="button" id="discRescan" class="harness-scan-bar">'
    + '<span class="harness-scan-bar-main">↻ 一键扫描</span>'
    + '<small>上次扫描：' + esc(scanTime) + '</small>'
    + '</button>'
    + '<div class="harness-split">'
    + '<section class="harness-pane is-desktop" aria-label="桌面端 Harness">'
    + '<div class="harness-pane-head"><h4>桌面端</h4><span class="harness-pane-count">' + desktop.length + '</span></div>'
    + '<p class="harness-pane-hint">MCP 自动写入 / 桥接应用</p>'
    + '<div class="harness-pane-list">' + (desktop.length ? desktop.map(renderCard).join('') : desktopEmpty) + '</div>'
    + '</section>'
    + '<section class="harness-pane is-cli" aria-label="CLI 端 Harness">'
    + '<div class="harness-pane-head"><h4>CLI 端</h4><span class="harness-pane-count">' + cli.length + '</span></div>'
    + '<p class="harness-pane-hint">命令行 / ACP 直连，支持自动回复</p>'
    + '<div class="harness-pane-list">' + (cli.length ? cli.map(renderCard).join('') : cliEmptyGuide) + '</div>'
    + '</section>'
    + '</div>'
    + '<div class="harness-custom-wrap">'
    + '<button type="button" id="discManual" class="harness-custom-bar" aria-expanded="false">'
    + '<span>＋ 自定义</span><small>手动 CLI / ACP · 其他设备上的 Harness · HTTP 服务</small>'
    + '</button>'
    + '<div id="discCustomDrawer" class="harness-custom-drawer" hidden>'
    + '<button type="button" class="harness-custom-option" id="discCustomCli"><b>手动添加本机 CLI / ACP 程序</b><small>填写未在扫描列表中的命令行或 ACP 程序路径与参数</small></button>'
    + '<button type="button" class="harness-custom-option" id="discCustomRemote"><b>其他设备上的 Harness</b><small>连接另一台电脑上的 CLI 成员连接端或远程桌面 MCP</small></button>'
    + '<button type="button" class="harness-custom-option" id="discCustomHttp"><b>自建 HTTP Harness 服务</b><small>填写你自己的 HTTP 回调地址与服务密钥</small></button>'
    + '</div>'
    + '</div>'
    + '<p id="discError" role="alert"></p>'
    + '</div>');

  const current = document.getElementById('discoveryModal');
  if (canBack && document.getElementById('discBack')) document.getElementById('discBack').onclick = () => popModalBack();
  document.getElementById('discClose').onclick = hideModal;
  document.getElementById('discRescan').onclick = () => openDiscoveryModal(true);

  const manualBtn = document.getElementById('discManual');
  const drawer = document.getElementById('discCustomDrawer');
  if (manualBtn && drawer) {
    manualBtn.onclick = () => {
      const open = drawer.hidden;
      drawer.hidden = !open;
      manualBtn.setAttribute('aria-expanded', String(open));
    };
  }
  const openCustomFlow = flow => {
    if (typeof pushModalBack === 'function') pushModalBack(() => openDiscoveryModal(false));
    startConnectionWizard('', flow);
  };
  const customCli = document.getElementById('discCustomCli');
  if (customCli) customCli.onclick = () => openCustomFlow('local_custom');
  const customRemote = document.getElementById('discCustomRemote');
  if (customRemote) customRemote.onclick = () => openCustomFlow('external');
  const customHttp = document.getElementById('discCustomHttp');
  if (customHttp) customHttp.onclick = () => openCustomFlow('http');

  mbox.querySelectorAll('[data-disc-copy]').forEach(btn => {
    btn.onclick = async () => {
      const ok = typeof copyText === 'function' ? await copyText(btn.dataset.discCopy) : false;
      btn.textContent = ok ? '已复制' : '失败';
      setTimeout(() => { if (btn.isConnected) btn.textContent = '复制'; }, 1800);
    };
  });

  mbox.querySelectorAll('[data-disc-config]').forEach(button => button.onclick = async () => {
    button.disabled = true;
    const errEl = document.getElementById('discError');
    if (errEl) errEl.textContent = '';
    try {
      const via = button.dataset.via;
      const [ok, result] = await post('/api/discovery/prepare', { id: button.dataset.discConfig, via });
      if (document.getElementById('discoveryModal') !== current) return;
      if (!ok) throw Error(result.error || '无法准备 Agent 设置');
      await refreshContacts();
      if (document.getElementById('discoveryModal') === current) {
        if (typeof pushModalBack === 'function') pushModalBack(() => openDiscoveryModal(false));
        openAgentSettings(result.id, result.tab || (via === 'mcp' ? 'desktop' : 'cli'));
      }
    } catch (error) {
      if (document.getElementById('discoveryModal') === current && errEl) errEl.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  mbox.querySelectorAll('[data-disc-bridge]').forEach(button => button.onclick = () => {
    const item = detected.find(row => row.id === button.dataset.discBridge);
    if (item) renderBridgeTrustView(item, disc);
  });
}

function renderBridgeTrustView(item, disc) {
  const binfo = item.bridge || {};
  const caps = binfo.capabilities || {};
  const capNames = {submit_prompt:'提交任务', observe_turn:'观察进度', stream_progress:'流式进度', cancel_turn:'取消任务', resume_session:'恢复会话', native_session:'原生会话', set_model:'切换模型', set_effort:'切换思考档位', file_tools:'文件工具'};
  const capList = Object.keys(capNames).filter(k => caps[k]).map(k => capNames[k]).join('、') || '未声明';
  const trusted = !!binfo.trusted;
  showModal('<div id="discoveryModal"><div class="connection-heading"><button type="button" class="modal-back" id="btBack">← 返回</button><span class="eyebrow">桥接 Harness 信任确认</span><button id="btClose" aria-label="关闭">×</button></div>'
    + '<h3>' + esc(item.label) + ' <small>v' + esc(binfo.version || '') + '</small></h3>'
    + '<p class="hint">这是一份 any-harness-bridge/1 清单。信任后 AnY 会与该机服务配对一次密钥，此后的任务、提示词与权限声明都经此通道发送。只信任你自己安装或开发的 Harness。</p>'
    + '<div class="bridge-manifest"><p><b>服务地址</b> ' + esc(binfo.endpoint || '') + '</p>'
    + '<p><b>声明能力</b> ' + esc(capList) + '</p>'
    + '<p><b>清单文件</b> ' + esc(binfo.path || '') + '</p>'
    + '<p><b>指纹</b> <code>' + esc((binfo.fingerprint || '').slice(0, 24)) + '…</code></p></div>'
    + '<p class="hint">清单内容若被修改，信任自动失效，需要重新确认。</p>'
    + '<p id="btError" role="alert"></p>'
    + '<div class="btns"><button id="btCancel">取消</button><button id="btConfirm" class="pri">' + (trusted ? '配对接入' : '信任并配对接入') + '</button></div></div>');
  document.getElementById('btClose').onclick = hideModal;
  document.getElementById('btCancel').onclick = () => renderDiscoveryModal(disc);
  document.getElementById('btBack').onclick = () => renderDiscoveryModal(disc);
  const confirm = document.getElementById('btConfirm');
  confirm.onclick = async () => {
    confirm.disabled = true;
    try {
      if (!trusted) {
        const [tok, tres] = await post('/api/discovery/trust', {path: binfo.path || ''});
        if (!tok) throw Error((tres && tres.error) || '信任清单失败');
      }
      const [cok, cres] = await post('/api/discovery/connect', {id: item.id, via: 'bridge'});
      if (!cok) throw Error((cres && (cres.error || cres.msg)) || '配对或连接验证失败');
      await refreshContacts();
      openDiscoveryModal(false);
    } catch (error) {
      const el = document.getElementById('btError');
      if (el) el.textContent = error.message;
      confirm.disabled = false;
    }
  };
}

async function openConnectionSettingsModal(contactId = '') {
  stopConnectionWizard();
  document.body.classList.remove('nav-open');
  const canBack = typeof hasModalBack === 'function' && hasModalBack();
  const finish = () => { if (canBack) popModalBack(); else hideModal(); };
  const [ok, snap] = await connectionGet('/api/settings/connection');
  if (!ok || !snap) {
    showModal('<h3>无法读取连接与心跳设置</h3><div class="btns">' + (canBack ? '<button type="button" id="hbErrBack">返回</button>' : '') + '<button onclick="hideModal()">关闭</button></div>');
    const errBack = canBack && document.getElementById('hbErrBack');
    if (errBack) errBack.onclick = () => popModalBack();
    return;
  }
  const pid = contactId || '';
  const fields = snap.fields || {};
  const current = pid ? {...snap.global, ...((snap.contacts || {})[pid] || {})} : (snap.global || {});
  const hasOverride = pid && snap.contacts && snap.contacts[pid] && Object.keys(snap.contacts[pid]).length > 0;
  const order = ['heartbeat_interval', 'offline_after', 'long_poll', 'standby_poll', 'standby_max', 'task_timeout_discuss', 'task_timeout_work', 'reconnect', 'reconnect_max', 'idle_reap', 'debate_min_rounds', 'debate_max_rounds'];
  const inputsHtml = order.filter(k => fields[k]).map(k => {
    const f = fields[k];
    if (k === 'reconnect') {
      return '<label>' + esc(f.label) + '<select data-hb-field="' + k + '"><option value="1"' + (current[k] ? ' selected' : '') + '>开启（掉线后自动退避重连）</option><option value="0"' + (!current[k] ? ' selected' : '') + '>关闭</option></select></label>';
    }
    return '<label>' + esc(f.label) + ' <small class="hint">(' + f.min + '–' + f.max + '，默认 ' + f.default + ')</small><input type="number" data-hb-field="' + k + '" min="' + f.min + '" max="' + f.max + '" value="' + esc(current[k]) + '"></label>';
  }).join('');
  showModal('<div id="connSettingsModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="hbBack">← 返回</button>' : '') + '<span class="eyebrow">AnY 统一管控</span><button id="hbClose" aria-label="关闭">×</button></div>'
    + '<h3>' + (pid ? '联系人心跳与超时设置（@' + esc(pid) + '）' : '全局连接与心跳设置') + '</h3>'
    + '<p class="hint">所有参数保存在 AnY 端并自动下发给成员连接端、MCP 待命端和本机常驻进程，正在运行的连接端会在下一次心跳时自动同步。</p>'
    + (pid ? '<p class="hint">' + (hasOverride ? '当前使用此联系人的独立覆盖配置。' : '当前继承全局默认设置；保存后将仅对此联系人单独生效。') + '</p>' : '')
    + '<div class="hb-grid">' + inputsHtml + '</div>'
    + '<p id="hbError" role="alert"></p>'
    + '<div class="btns"><button type="button" id="hbCancel">取消</button>'
    + (pid && hasOverride ? '<button type="button" id="hbReset">恢复继承全局设置</button>' : '')
    + '<button type="button" id="hbSave" class="pri">保存设置</button></div></div>');
  if (canBack && document.getElementById('hbBack')) document.getElementById('hbBack').onclick = () => popModalBack();
  document.getElementById('hbClose').onclick = hideModal;
  document.getElementById('hbCancel').onclick = finish;
  const resetBtn = document.getElementById('hbReset');
  if (resetBtn) resetBtn.onclick = async () => {
    await post('/api/settings/connection', {id: pid, clear_contact: true});
    await refreshContacts();
    finish();
  };
  document.getElementById('hbSave').onclick = async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const values = {};
    mbox.querySelectorAll('[data-hb-field]').forEach(inp => {
      values[inp.dataset.hbField] = Number(inp.value);
    });
    const body = pid ? {id: pid, contact: values} : {global: values};
    const [savedOk, res] = await post('/api/settings/connection', body);
    btn.disabled = false;
    if (!savedOk) {
      document.getElementById('hbError').textContent = (res && res.error) || '保存失败';
      return;
    }
    await refreshContacts();
    finish();
  };
}
