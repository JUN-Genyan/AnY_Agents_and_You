import { DEVICE_LINK_DURATIONS, connConfirm, connectionBaseWarning, connectionBrowserOrigin, connectionDeviceName, connectionGet, connectionLeaveModal, hostFromUrl, isLoopbackHost, restoreConnectionWizard, snapshotConnectionWizard, startConnectionWizard, wizardCurrent, wizardError } from '../connections.js';
import { setConnectionBusy } from './contacts.js';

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
  if (w.info && w.info.preferred_public_base && w.info.network_mode === 'cloud_relay') {
    options.push([w.info.preferred_public_base, 'AnY 加密云中继（当前首选主入口）']);
  }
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
  AnyDOM.options(select, [...deduped, ['__custom__', '自定义 HTTPS 地址']]);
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

export { deviceCanManageLocally, renderConnectionQrUrl, renderDeviceSetup };

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    renderPendingLoginRequests, bindCloudHostControls, renderWorkerDevices, renderOwnerDevicesList, openOwnerDeviceConfig, renderConnectionQrUrl
  });
}
