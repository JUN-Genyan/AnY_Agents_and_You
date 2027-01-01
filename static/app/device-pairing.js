import { DEVICE_LINK_DURATIONS, connConfirm, connectionBaseWarning, connectionBrowserOrigin, connectionDeviceName, connectionGet, connectionLeaveModal, hostFromUrl, isLoopbackHost, restoreConnectionWizard, snapshotConnectionWizard, startConnectionWizard, wizardCurrent, wizardError } from '../connections.js';
import { setConnectionBusy } from './contacts.js';
import { tr } from './theme-i18n.js';

const DURATION_LABEL_EN = {
  '300': '5 minutes', '900': '15 minutes', '3600': '1 hour', '86400': '24 hours',
  '604800': '7 days', '1209600': '14 days', '2592000': '30 days',
  '5184000': '60 days', '7776000': '90 days', 'never': 'Never expires',
};

function findDuplicateActiveDevice(devices, name) {
  const needle = String(name || '').trim().toLowerCase();
  if (!needle) return null;
  return (Array.isArray(devices) ? devices : []).find(
    d => d && !d.expired && String(d.label || '').trim().toLowerCase() === needle
  ) || null;
}
function nextUniqueDeviceLabel(devices, name) {
  const base = String(name || '').trim() || tr('我的设备', 'My Device');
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
  hintEl.textContent = tr(
    '已存在名为「' + dup.label + '」的设备。连接时可选择替换并重连旧设备（保留权限），或自动命名为「' + suggested + '」。',
    'A device named "' + dup.label + '" already exists. When connecting, you can replace and reconnect it (keeping permissions) or add it as "' + suggested + '".'
  );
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
  box.innerHTML = '<div class="pending-login-section"><h4>' + esc(tr('待确认的设备登录请求（' + list.length + '）', 'Pending Device Sign-in Requests (' + list.length + ')')) + '</h4>'
    + '<p class="hint">' + esc(tr('核对新设备上的 6 位验证码。', 'Verify the 6-digit code shown on the new device.')) + '</p>'
    + list.map(req => {
      const dup = req.duplicate_device;
      const source = (req.kind === 'pair' ? tr('配对链接', 'Pairing link') : tr('地址登录', 'URL sign-in') + (req.source ? ' · ' + req.source : ''))
        + (req.expires ? tr(' · ' + new Date(req.expires * 1000).toLocaleTimeString() + ' 到期', ' · Expires ' + new Date(req.expires * 1000).toLocaleTimeString()) : '');
      const dupHtml = dup
        ? '<div class="pending-dup-choices" data-pending-dup="' + esc(req.id) + '">'
          + '<label><input type="radio" name="dup_' + esc(req.id) + '" value="replace"><span>' + esc(tr('替换已有「' + dup.label + '」（保留权限）', 'Replace "' + dup.label + '" (keep permissions)')) + '</span></label>'
          + '<label><input type="radio" name="dup_' + esc(req.id) + '" value="new" checked><span>' + esc(tr('作为新设备「' + (req.suggested_label || (req.label + ' (2)')) + '」', 'Add as "' + (req.suggested_label || (req.label + ' (2)')) + '"')) + '</span></label>'
          + '</div>'
        : '';
      return '<div class="pending-login-card" data-pending-card="' + esc(req.id) + '">'
        + '<div class="pending-login-head"><b>' + esc(tr('「' + req.label + '」正在请求设备用户登录', '"' + req.label + '" is requesting device access')) + '</b><small>' + esc(source.replace(/^ · /, '')) + '</small></div>'
        + dupHtml
        + '<div class="pending-login-form">'
        + '<input type="text" inputmode="numeric" maxlength="7" placeholder="' + esc(tr('输入 6 位验证码', 'Enter 6-digit code')) + '" data-pending-code="' + esc(req.id) + '">'
        + (local ? '' : '<input type="password" placeholder="' + esc(tr('远程审批密钥', 'Remote approval key')) + '" autocomplete="off" data-pending-key="' + esc(req.id) + '">')
        + '<button type="button" class="pri" data-pending-approve="' + esc(req.id) + '"' + (dup ? ' data-dup-id="' + esc(dup.id) + '"' : '') + '>' + esc(tr('允许登录', 'Approve')) + '</button>'
        + '<button type="button" data-pending-reject="' + esc(req.id) + '">' + esc(tr('拒绝', 'Decline')) + '</button>'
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
      if (!code) { if (errEl) errEl.textContent = tr('请输入新设备上显示的 6 位验证码', 'Enter the 6-digit code shown on the new device'); if (codeInput) codeInput.focus(); return; }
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
        if (errEl) errEl.textContent = (result && result.error) || tr('确认失败，请核对 6 位验证码', 'Approval failed. Please verify the 6-digit code.');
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
        box.querySelector('[data-pending-err="' + reqId + '"]').textContent = result?.error || tr('拒绝失败，请刷新后重试', 'Failed to decline. Please refresh and try again.');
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
  const primaryOptions = [];
  const managed = w.info && w.info.network_mode === 'cloud_relay';
  const customMode = w.info && w.info.network_mode === 'custom_domain';
  if (managed) {
    primaryOptions.push(['', tr('官方云中继（云账号远程）', 'AnY Cloud Relay (Cloud Account)')]);
  } else if (customMode && w.info.custom_base_url) {
    primaryOptions.push([w.info.custom_base_url, tr('自定义域名', 'Custom domain')]);
  }
  if (w.info && w.info.tailscale_serve_url) options.push([w.info.tailscale_serve_url, tr('Tailscale HTTPS', 'Tailscale HTTPS')]);
  if (w.info && w.info.lan_url) {
    const label = w.info.lan_url.startsWith('https://')
      ? tr('局域网 HTTPS', 'LAN HTTPS')
      : tr('局域网 HTTP（未加密）', 'LAN HTTP (unencrypted)');
    options.push([w.info.lan_url, label]);
  }
  if (w.info && w.info.tailscale_url) {
    const label = w.info.tailscale_url.startsWith('https://')
      ? tr('Tailscale HTTPS', 'Tailscale HTTPS')
      : tr('Tailscale', 'Tailscale');
    options.push([w.info.tailscale_url, label]);
  }
  options.sort((a, b) => (b[0].startsWith('https://') ? 1 : 0) - (a[0].startsWith('https://') ? 1 : 0));
  if (!managed) options.push([connectionBrowserOrigin(), tr('当前地址', 'Current address')]);
  const deduped = [];
  const seenBase = new Set();
  for (const item of [...primaryOptions, ...options]) {
    if (!seenBase.has(item[0])) { seenBase.add(item[0]); deduped.push(item); }
  }
  AnyDOM.options(select, [...deduped, ['__custom__', tr('自定义 HTTPS 地址', 'Custom HTTPS URL')]]);
  const known = deduped.some(([value]) => value === w.base);
  select.value = known ? w.base : '__custom__';
  custom.value = known ? '' : w.base;
  custom.hidden = known;
  const localOpen = isLoopbackHost(hostFromUrl(connectionBrowserOrigin()));
  const hasHttps = deduped.some(([value]) => value.startsWith('https://'));
  const showHint = () => {
    const issue = connectionBaseWarning(w.base, w.info);
    const httpNonLoopback = w.base && w.base.startsWith('http://') && !isLoopbackHost(hostFromUrl(w.base));
    const hostHint = (w.info && w.info.hostname_hint && w.base && w.base.includes(w.info.hostname_hint.hostname))
      ? ' ' + w.info.hostname_hint.message : '';
    if (managed && select.value === '') {
      hint.textContent = w.info.cloud_relay?.share_available
        ? tr('使用限时一次性链接。', 'Uses a time-limited, one-time link.')
        : tr('将生成云账号配对码：手机扫码登录同一 AnY 云账号即可访问此主机（10 分钟有效）。', 'Generates a cloud account pairing QR: scan on mobile and sign in with the same AnY account (valid 10 min).');
      hint.classList.remove('warn');
      return;
    }
    hint.textContent = (issue || (httpNonLoopback && hasHttps
      ? tr('建议优先使用 HTTPS 地址。', 'Prefer an HTTPS address above.')
      : (localOpen
        ? tr('移动设备请固定使用同一个远程或局域网地址。', 'Stick to one remote or LAN URL on mobile devices.')
        : ''))) + hostHint;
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
    if (!ok) throw Error(data.error || tr('读取设备失败', 'Failed to load devices'));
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
        if (!await connConfirm(tr('暂停所有已连接设备的派活，并停止它们发起的任务？', 'Pause remote dispatching for all connected devices and stop their running tasks?'), {title:tr('暂停远程派活', 'Pause Remote Dispatch')})) return;
        const [pOk, result] = await post('/api/devices/pause', {});
        if (!pOk) return wizardError(result.error || tr('暂停失败', 'Failed to pause'));
        await refreshDevicesState();
      };
    }
    const resume = document.getElementById('connDeviceResume');
    if (resume) {
      resume.hidden = !data.dispatch_frozen;
      resume.onclick = async () => {
        if (!await connConfirm(tr('重新允许已确认的设备在这台电脑上派活？', 'Allow approved devices to dispatch tasks on this computer again?'), {title:tr('恢复远程派活', 'Resume Remote Dispatch')})) return;
        const [rOk, result] = await post('/api/devices/resume', {});
        if (!rOk) return wizardError(result.error || tr('恢复失败', 'Failed to resume'));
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
  info.textContent = state?.linked
    ? (state.online ? tr('已登记，恢复状态已同步', 'Registered; recovery state synced') : tr('已登记，正在等待云端验证', 'Registered; waiting for cloud verification'))
    : tr('此主机尚未登记', 'This host is not registered yet');
  const bind = document.getElementById('connCloudHostBind');
  bind.disabled = !!state?.linked;
  bind.onclick = async () => {
    const approval = document.getElementById('connCloudHostApproval').value.trim();
    const [ok,result] = await post('/api/devices/cloud/bind', {approval});
    if (!ok) return wizardError(result.error || tr('登记失败', 'Registration failed'));
    if (!wizardCurrent(w)) return;
    info.textContent = tr('已登记，恢复状态已同步', 'Registered; recovery state synced');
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
    if (!ok) throw Error(result.error || tr('无法读取云账号设置', 'Unable to load cloud account settings'));
    return {email:recoveryEmail(), consent:result.consent_version};
  };
  document.getElementById('connCloudHostSendCode').onclick = async () => {
    try {
      const [ok,result] = await post('/api/cloud/account', {...await emailPayload(), action:'host_recovery_send'});
      if (!ok) throw Error(result.error || tr('发送失败', 'Failed to send'));
      info.textContent = tr('验证码已发送，请检查原账号邮箱。', 'Code sent. Check your account email.');
    } catch (error) { wizardError(error.message); }
  };
  document.getElementById('connCloudHostRecover').onclick = async () => {
    const recovery = document.getElementById('connCloudHostRecovery').value.trim();
    const new_recovery = document.getElementById('connCloudHostNewRecovery').value;
    const new_approval = document.getElementById('connCloudHostNewApproval').value;
    if (!recovery || !new_recovery || !new_approval) return wizardError(tr('请输入旧恢复密钥，并生成和保存新密钥。', 'Enter the previous recovery key and generate & save new keys first.'));
    if (!await connConfirm(tr('确认已保存新密钥，并撤销其他设备和冻结各已登记主机的远程派活？', 'Confirm you have saved the new keys, revoke other devices, and freeze remote dispatch across registered hosts?'), {title:tr('云账号恢复', 'Cloud Account Recovery'),danger:true})) return;
    try {
      const payload = {recovery,new_recovery,new_approval};
      const [ok,result] = recoveryEmail() ? await post('/api/cloud/account', {...payload,...await emailPayload(),
        action:'host_recovery_login',code:document.getElementById('connCloudHostEmailCode').value.trim()})
        : await post('/api/devices/cloud/recover', payload);
      if (!ok || result.error) throw Error(result.error || tr('恢复失败', 'Recovery failed'));
      if (wizardCurrent(w)) info.textContent = tr('已恢复。各主机同步后会冻结远程派活，须分别在本机恢复。', 'Recovered. Each host will freeze remote dispatch upon syncing and must be resumed locally.');
    } catch (error) { wizardError(error.message); }
  };
}
function renderWorkerDevices(w, workers) {
  const box = document.getElementById('connWorkerDevices');
  if (!box) return;
  const assigned = new Set(workers.flatMap(row => row.agents));
  const options = (typeof CONTACTS === 'undefined' ? [] : CONTACTS).filter(a => a.kind !== 'user'
    && a.driver === 'external' && a.enabled && !assigned.has(a.id));
  box.innerHTML = workers.map(row => '<div class="connection-device"><span>' + esc(row.label + ' · ' + row.agents.join(tr('、', ', ')))
    + '</span><button type="button" data-worker-revoke="' + esc(row.id) + '">' + esc(tr('撤销', 'Revoke')) + '</button></div>').join('')
    + (options.length ? '<label>' + esc(tr('执行设备名称', 'Worker Device Name')) + '<input id="connWorkerName" maxlength="40"></label><div class="perm-grid">'
      + options.map(agent => '<label><input type="checkbox" data-worker-agent="' + esc(agent.id) + '">'
        + esc(agent.label) + '</label>').join('') + '</div><button type="button" id="connWorkerCreate">' + esc(tr('生成执行设备凭证', 'Generate Worker Credentials')) + '</button>'
      : '<p class="hint">' + esc(tr('添加外部 Agent 联系人后，可在此为执行设备选择要挂载的成员。', 'Add an external agent contact first to assign it to a worker device here.')) + '</p>')
    + '<div id="connWorkerKey"></div>';
  async function refreshWorkers() {
    const [ok, result] = await connectionGet('/api/devices');
    if (ok && wizardCurrent(w)) renderWorkerDevices(w, result.workers || []);
  }
  const create = document.getElementById('connWorkerCreate');
  if (create) create.onclick = async () => {
    const agents = [...box.querySelectorAll('[data-worker-agent]:checked')].map(input => input.dataset.workerAgent);
    if (!agents.length) return wizardError(tr('至少选择一个 Agent', 'Select at least one agent'));
    if (!await connConfirm(tr('绑定后，这些联系人的旧连接端将停止领取任务。', 'After binding, previous connectors for these contacts will stop receiving tasks.'), {title:tr('绑定执行设备', 'Bind Worker Device')})) return;
    const [ok, result] = await post('/api/devices/workers/create', {label: document.getElementById('connWorkerName').value, agents});
    if (!ok) return wizardError(result.error || tr('生成失败', 'Generation failed'));
    await refreshWorkers();
    const key = document.getElementById('connWorkerKey');
    if (!wizardCurrent(w) || !key) return;
    key.innerHTML = '<label>' + esc(tr('执行设备凭证', 'Worker Credentials')) + '<input readonly></label><p class="hint">' + esc(tr('请在执行设备的成员连接端使用此凭证，并填写会议联系人 ID 与本机 Agent ID 的对应关系。', 'Use this token in the member connector on the worker device, and map room contact IDs to local agent IDs.')) + '</p>';
    key.querySelector('input').value = result.token;
  };
  box.querySelectorAll('[data-worker-revoke]').forEach(button => button.onclick = async () => {
    if (!await connConfirm(tr('撤销会让这台设备上的所有已挂载 Agent停止接单。', 'Revoking stops all agents mounted on this worker device from accepting tasks.'), {title:tr('撤销执行设备', 'Revoke Worker Device')})) return;
    const [ok, result] = await post('/api/devices/workers/revoke', {id: button.dataset.workerRevoke});
    if (!ok) return wizardError(result.error || tr('撤销失败', 'Revoke failed'));
    await refreshWorkers();
  });
}
function deviceCanManageLocally() {
  return typeof agCat === 'undefined' || !agCat || agCat.local_workspace !== false;
}
function deviceStatusText(device) {
  const seen = (device.last_seen || device.created || 0) * 1000;
  const online = device.online ? tr('在线', 'Online') : (seen ? tr('最近在线 ', 'Last seen ') + new Date(seen).toLocaleString() : tr('尚未接入', 'Not connected yet'));
  const expires = device.expires_at === null ? tr(' · 永不过期', ' · Never expires')
    : device.expires_at ? tr(' · 到期时间 ', ' · Expires ') + new Date(device.expires_at * 1000).toLocaleString() : '';
  return (device.expired ? tr('凭证已过期', 'Credentials expired') : online) + expires + ' · @' + device.id;
}
function renderOwnerDevicesList(box, devices, rooms, options) {
  if (!box) return;
  const opts = options || {};
  const list = Array.isArray(devices) ? devices : [];
  const local = deviceCanManageLocally();
  const manage = local || (typeof agCat !== 'undefined' && agCat?.manage_collaboration === true);
  const roomHint = count => count ? tr('已授权 ' + count + ' 个会话派活', 'Dispatch allowed in ' + count + ' session(s)') : tr('未授权已有会话派活', 'No existing sessions authorized');
  const badge = (text, accent) => '<span class="ext-badge' + (accent ? ' on' : '') + '">' + esc(text) + '</span>';
  const banner = local ? '' : '<p class="hint connection-base-warning">' + esc(tr('修改设备配置请在运行 AnY 的电脑上进行。', 'Change device settings from the computer running AnY.')) + '</p>';
  const dupCounts = new Map();
  for (const d of list) {
    const k = String(d?.label || '').trim().toLowerCase();
    dupCounts.set(k, (dupCounts.get(k) || 0) + 1);
  }
  box.innerHTML = banner + (list.map(device => {
    const isDup = (dupCounts.get(String(device?.label || '').trim().toLowerCase()) || 0) > 1;
    const shortDev = device?.id ? String(device.id).slice(0, 8) : '';
    const displayLabel = device.label + (isDup && shortDev ? ' (' + shortDev + ')' : '');
    const grantedCount = Array.isArray(device.dispatch_rooms) ? device.dispatch_rooms.length : 0;
    const badges = [
      device.current ? badge(tr('当前设备', 'This device'), true) : '',
      device.personal ? badge(tr('受信任个人设备', 'Trusted personal device'), true) : '',
      device.read_only ? badge(tr('只读', 'Read-only')) : badge(device.default_dispatch ? tr('新会话默认派活', 'Auto-dispatch new sessions') : tr('新会话需授权', 'Approval needed for new sessions'), !!device.default_dispatch),
      device.read_only ? '' : badge(roomHint(grantedCount), grantedCount > 0),
    ].filter(Boolean).join('');
    const actions = '<button type="button" data-device-config="' + esc(device.id) + '">' + esc(tr('配置', 'Configure')) + '</button>'
      + (device.current ? '' : '<button type="button" data-device-revoke="' + esc(device.id) + '"' + (manage ? '' : ' disabled title="' + esc(tr('需要设备管理权限', 'Requires device management permission')) + '"') + '>' + esc(tr('撤销', 'Revoke')) + '</button>');
    return '<div class="connection-device"><div class="connection-device-main"><div class="connection-device-title"><b>' + esc(displayLabel) + '</b><div class="connection-device-badges">' + badges + '</div></div><small>'
      + esc(deviceStatusText(device)) + '</small></div><div class="connection-device-actions">' + actions + '</div></div>';
  }).join('') || '<p class="hint">' + esc(tr('还没有接入其他设备。', 'No other devices connected yet.')) + '</p>');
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
    const tags = [room.standalone ? tr('独立会话', 'Standalone') : '', room.archived ? tr('已归档', 'Archived') : ''].filter(Boolean).join(' · ');
    return '<label><input type="checkbox" data-device-room="' + esc(room.id) + '"' + (granted.has(room.id) ? ' checked' : '') + (local ? '' : ' disabled') + '><span>' + esc(room.title || room.id) + (tags ? ' <small>(' + esc(tags) + ')</small>' : '') + '</span></label>';
  }).join('');
  const currentExpiryLabel = device.expires_at === null
    ? tr('永不过期', 'Never expires')
    : (device.expires_at ? tr('至 ', 'Until ') + new Date(device.expires_at * 1000).toLocaleString() : tr('默认 30 天', 'Default 30 days'));
  const ttlOptions = '<option value="keep" selected>' + esc(tr('保持当前（' + currentExpiryLabel + '）', 'Keep current (' + currentExpiryLabel + ')')) + '</option>'
    + DEVICE_LINK_DURATIONS.map(([val, label]) => '<option value="' + esc(val) + '">' + esc(tr(label, DURATION_LABEL_EN[val] || label)) + '</option>').join('');
  showModal(
    '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="devCfgBack">' + esc(tr('← 返回', '← Back')) + '</button>' : '')
    + '<h3>' + esc(tr('配置设备 · ', 'Configure Device · ') + device.label) + '</h3>'
    + '<button type="button" id="devCfgClose" aria-label="' + esc(tr('关闭', 'Close')) + '">&times;</button></div>'
    + '<p class="hint">' + esc(deviceStatusText(device)) + '</p>'
    + (local ? '' : '<p class="hint connection-base-warning">' + esc(tr('请在运行 AnY 的电脑上修改设备名称、有效期与派活权限。', 'Edit device name, expiration, and dispatch permissions from the computer running AnY.')) + '</p>')
    + '<div class="device-config-section"><label>' + esc(tr('设备名称', 'Device Name')) + '<input id="devCfgLabel" maxlength="40" value="' + esc(device.label) + '"' + (local ? '' : ' disabled') + '></label>'
    + '<label>' + esc(tr('连接有效期', 'Authorization Duration')) + '<select id="devCfgTtl"' + (local ? '' : ' disabled') + '>' + ttlOptions + '</select></label>'
    + '<label class="contact-pick"><input type="checkbox" id="devCfgDefaultDispatch"' + (device.default_dispatch ? ' checked' : '') + (local ? '' : ' disabled') + '><span>' + esc(device.personal ? tr('允许在所有会话派活与审批', 'Allow dispatching & approvals in all sessions') : tr('新会话默认允许派活与审批', 'Allow dispatching in new sessions by default')) + '</span></label>'
    + (device.personal ? '<label class="contact-pick"><input type="checkbox" id="devCfgRestrict"' + (local ? '' : ' disabled') + '><span>' + esc(tr('取消此设备的管理权限', 'Remove management permissions from this device')) + '</span></label>' : '')
    + '<label class="contact-pick"><input type="checkbox" id="devCfgReadOnly"' + (device.read_only ? ' checked' : '') + (local ? '' : ' disabled') + '><span>' + esc(tr('只允许查看', 'Read-only access')) + '</span></label></div>'
    + '<div class="device-config-section" id="devCfgScope"><div class="device-rooms-head"><h4>' + esc(tr('指定会话的派活权限', 'Per-Session Dispatch Permissions')) + '</h4>'
    + (availableRooms.length && local ? '<button type="button" class="perm-bulk-btn" id="devCfgRoomsToggle"></button>' : '')
    + '</div>'
    + '<div class="perm-grid" id="devCfgRooms">' + (roomRows || '<p class="hint">' + esc(tr('暂无可配置会话', 'No sessions available')) + '</p>') + '</div></div>'
    + '<p id="devCfgError" class="ext-error" role="alert"></p>'
    + '<div class="btns"><button type="button" id="devCfgCancel">' + esc(local ? tr('取消', 'Cancel') : tr('关闭', 'Close')) + '</button>'
    + (local ? '<button type="button" class="pri" id="devCfgSave">' + esc(tr('保存配置', 'Save Settings')) + '</button>' : '') + '</div>'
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
    toggleBtn.textContent = allOn
      ? tr('✓ 已全选', '✓ All selected')
      : tr('全选 ' + inputs.filter(i => i.checked).length + '/' + inputs.length, 'Select all ' + inputs.filter(i => i.checked).length + '/' + inputs.length);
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
        if (errEl) errEl.textContent = tr('请填写设备名称', 'Enter a device name');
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
        if (errEl) errEl.textContent = (res && res.error) || tr('保存失败', 'Failed to save');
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
  if (!await connConfirm(tr('撤销后，这台设备下次请求就会失去完整界面。继续？', 'Once revoked, this device will lose access on its next request. Continue?'), {title:tr('撤销设备', 'Revoke Device'),confirmText:tr('撤销设备', 'Revoke Device'),danger:true})) return;
  const [ok, data] = await post('/api/devices/revoke', {id});
  if (!ok) return wizardError(data.error || tr('撤销失败', 'Revoke failed'));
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
  const managed = w.info?.network_mode === 'cloud_relay' && baseSelect?.value === '';
  const cloudAccountPair = managed && !w.info?.cloud_relay?.share_available;
  if (!managed) try {
    const url = new URL(w.base);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash || url.pathname !== '/') throw 0;
  } catch (e) { wizardError(tr('请填写完整的服务根地址，例如 https://example.ts.net', 'Enter a full root service URL, e.g. https://example.ts.net')); return; }
  setConnectionBusy(w, true);
  try {
    if (cloudAccountPair) {
      const [ok, data] = await post('/api/cloud/account', { action: 'pair_create' });
      if (!ok || !data?.url) throw Error(data?.error || tr('暂时无法生成云账号配对码，请检查云账号登录状态与网络。', 'Unable to generate cloud pairing code. Check your cloud sign-in and network.'));
      if (!wizardCurrent(w)) return;
      const box = document.getElementById('connDeviceResult');
      box.innerHTML = '<p id="connDeviceLinkStatus">' + esc(tr('用手机扫码并登录同一 AnY 云账号，即可通过官方云中继访问此主机（10 分钟内有效）。', 'Scan on mobile and sign in with the same AnY cloud account to reach this host via Cloud Relay (valid 10 min).')) + '</p>'
        + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="' + esc(tr('云账号配对链接', 'Cloud account pairing link')) + '"><button id="connDeviceCopy">' + esc(tr('复制配对链接', 'Copy Pairing Link')) + '</button></div>'
        + '<div id="connQr" class="connection-qr" aria-label="' + esc(tr('云账号配对二维码', 'Cloud account pairing QR code')) + '"></div>';
      document.getElementById('connDeviceUrl').value = data.url;
      document.getElementById('connDeviceCopy').onclick = async event => {
        await copyText(data.url); event.target.textContent = tr('已复制', 'Copied');
      };
      renderConnectionQrUrl('connQr', data.url);
      return;
    }
    const [ok, data] = await post(personal ? '/api/devices/code' : '/api/devices/link', {
      label: connectionDeviceName(w.form.deviceName), base: w.base,
      personal,
      ...(quick ? {quick: true} : {}),
      ttl_seconds: duration === 'never' ? null : Number(duration),
      default_dispatch: Boolean(document.getElementById('connDeviceDefaultDispatch')?.checked),
    });
    if (!ok) throw Error(data.error || tr('生成失败', 'Generation failed'));
    if (!wizardCurrent(w)) return;
    const issue = connectionBaseWarning(w.base, w.info);
    const box = document.getElementById('connDeviceResult');
    box.innerHTML = quick ? '<p id="connDeviceLinkStatus">' + esc(tr('10 分钟内扫码即可直接进入 AnY，免确认。上一个直连码已作废。', 'Scan within 10 minutes to enter AnY directly without confirmation. Any previous quick code has been invalidated.')) + '</p>'
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="' + esc(tr('设备接入链接', 'Device connection link')) + '"><button id="connDeviceCopy">' + esc(tr('复制接入链接', 'Copy Link')) + '</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + '</p>' : '<div id="connQr" class="connection-qr" aria-label="' + esc(tr('设备接入二维码', 'Device connection QR code')) + '"></div>')
      : personal ? '<p id="connDeviceLinkStatus">' + esc(tr('用新设备扫码或打开链接，然后在本页输入新设备显示的 6 位验证码。', 'Scan the QR code or open the link on the new device, then enter the 6-digit code shown there.')) + '</p>'
      + '<div id="connDeviceApproval" hidden>'
      + '<div id="connDeviceApprovalDup"></div>'
      + '<label>' + esc(tr('新设备上的 6 位验证码', '6-Digit Code on New Device')) + '<input id="connDeviceCheck" inputmode="numeric" maxlength="7"></label>'
      + (deviceCanManageLocally() ? '' : '<label>' + esc(tr('远程审批密钥', 'Remote Approval Key')) + '<input id="connDeviceApprovalKey" type="password" autocomplete="off"></label>')
      + '<button id="connDeviceApprove" class="pri">' + esc(tr('允许登录并添加设备', 'Approve & Add Device')) + '</button></div>'
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="' + esc(tr('设备接入链接', 'Device connection link')) + '"><button id="connDeviceCopy">' + esc(tr('复制接入链接', 'Copy Link')) + '</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + '</p>' : '<div id="connQr" class="connection-qr" aria-label="' + esc(tr('设备接入二维码', 'Device connection QR code')) + '"></div>')
      : '<div class="connection-evidence success"><b>' + esc(tr('✓ 受限直连链接已生成', '✓ Restricted Direct Link Created')) + '</b>'
      + (data.expires_at === null ? '<p>' + esc(tr('永久有效，随时可撤销。', 'Never expires; revocable anytime.')) + '</p>'
        : '<p>' + esc(tr('有效期至 ' + new Date(data.expires_at * 1000).toLocaleString(), 'Valid until ' + new Date(data.expires_at * 1000).toLocaleString())) + '</p>')
      + '<p id="connDeviceLinkStatus">' + esc(data.one_time ? tr('一次有效，连接后按所选授权期限生效。', 'One use. The selected duration starts on enrollment.') : tr('请妥善保管此链接。', 'Store this link safely.')) + '</p></div>'
      + '<div class="connection-link-row"><input id="connDeviceUrl" readonly aria-label="' + esc(tr('设备接入链接', 'Device connection link')) + '"><button id="connDeviceCopy">' + esc(tr('复制接入链接', 'Copy Link')) + '</button></div>'
      + (issue ? '<p class="hint connection-base-warning">' + esc(issue) + tr(' 先换一个设备能打开的地址。', ' Switch to an address the device can reach first.') + '</p>'
               : '<div id="connQr" class="connection-qr" aria-label="' + esc(tr('设备接入二维码', 'Device connection QR code')) + '"></div>');
    if (quick || data.one_time) {
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.textContent = tr('作废此码', 'Invalidate Code');
      cancel.onclick = async () => {
        const [ok, result] = await post('/api/devices/code/cancel', {id: data.id});
        if (!ok) return wizardError(result?.error || tr('作废失败', 'Failed to invalidate'));
        if (cancel.isConnected) { clearInterval(w.timer); box.textContent = tr('直连码已作废。', 'Quick connect code invalidated.'); }
      };
      box.append(cancel);
    }
    document.getElementById('connDeviceUrl').value = data.url || '';
    w.deviceCopied = false;
    document.getElementById('connDeviceCopy').onclick = async event => {
      await copyText(data.url || ''); w.deviceCopied = true; event.target.textContent = tr('已复制', 'Copied');
    };
    if (!issue) renderConnectionQrUrl('connQr', data.url || '');
    clearInterval(w.timer);
    w.timer = setInterval(() => personal || data.one_time ? pollPersonalEnrollment(w, data.id) : pollDeviceEnrollment(w, data.id), 2000);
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
      if (!approved) return wizardError(result.error || tr('确认失败', 'Approval failed'));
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
    if (status?.error === '接入码不存在' || status?.error === 'Pairing code not found') {
      clearInterval(w.timer);
      document.getElementById('connDeviceResult').textContent = tr('配对码已作废，请重新生成。', 'Pairing code invalidated. Generate a new one.');
    }
    return;
  }
  if (approval) approval.hidden = !status.pending;
  if (status.used || status.expired) {
    clearInterval(w.timer);
    document.getElementById('connDeviceResult').textContent = status.used
      ? tr('设备已接入，可在设备管理中更改权限。', 'Device connected. Manage permissions in Devices.')
      : tr('配对码已过期，请重新生成。', 'Pairing code expired. Generate a new one.');
    if (status.used) {
      const [loaded, listing] = await connectionGet('/api/devices');
      if (loaded && wizardCurrent(w)) { w.devices = listing.devices; w.rooms = listing.rooms; renderDeviceList(w); }
    }
  } else if (status.pending) {
    message.textContent = tr('「' + status.pending.label + '」正在等待确认。', '"' + status.pending.label + '" is waiting for approval.');
    const dupBox = document.getElementById('connDeviceApprovalDup');
    const dup = status.pending.duplicate_device;
    if (dupBox) {
      if (dup && w.pendingPairDupId !== dup.id) {
        w.pendingPairDupId = dup.id;
        dupBox.innerHTML = '<div class="pending-dup-choices">'
          + '<label><input type="radio" name="pair_dup_' + esc(id) + '" value="replace"><span>' + esc(tr('替换已有「' + dup.label + '」（保留权限）', 'Replace "' + dup.label + '" (keep permissions)')) + '</span></label>'
          + '<label><input type="radio" name="pair_dup_' + esc(id) + '" value="new" checked><span>' + esc(tr('作为新设备「' + (status.pending.suggested_label || (status.pending.label + ' (2)')) + '」', 'Add as "' + (status.pending.suggested_label || (status.pending.label + ' (2)')) + '"')) + '</span></label>'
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
      if (message) message.textContent = tr('此链接已过期，请生成新链接。', 'This link has expired. Generate a new one.');
      const copy = document.getElementById('connDeviceCopy');
      if (copy) copy.disabled = true;
    } else if (device.last_seen) {
      if (w.deviceCopied) {
        clearInterval(w.timer);
        try { await refreshContacts(); } finally { if (wizardCurrent(w)) connectionLeaveModal(); }
      } else {
        const message = document.getElementById('connDeviceLinkStatus');
        if (message) message.textContent = tr('设备已接入。请复制并保存这个链接，关闭后不会再次显示。', 'Device connected. Copy and save this link now; it will not be shown again.');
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
  } catch (error) { box.textContent = tr('二维码没生成出来，请直接用链接。', 'Could not render QR code. Use the link directly instead.'); }
}

export { deviceCanManageLocally, renderConnectionQrUrl, renderDeviceSetup };

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    renderPendingLoginRequests, bindCloudHostControls, renderWorkerDevices, renderOwnerDevicesList, openOwnerDeviceConfig, renderConnectionQrUrl
  });
}
