import { captureConnectionForm, openDiscoveryModal, renderConnectionWizard, saveConnectionContact, setConnectionBusy } from './app/contacts.js';

var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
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
  } catch (e) { if (signal && signal.aborted) throw e; throw Error(tr('无法连接 AnY 后台，请重新打开 AnY 后重试。', 'Cannot connect to the AnY backend. Reopen AnY and try again.')); }
  const expectedVersion = typeof document !== 'undefined' ? (document.querySelector('meta[name=rt-version]')?.content || '') : '';
  const expectedRevRaw = typeof document !== 'undefined' ? (document.querySelector('meta[name=rt-api-rev]')?.content || '') : '';
  const expectedRev = /^\d+$/.test(expectedRevRaw) ? Number(expectedRevRaw) : 3;
  const validApp = info.app === 'AI Bridge' || info.brand === 'AnY';
  const validSemver = /^\d+\.\d+\.\d+/.test(String(info.version || ''));
  const versionMismatch = !validSemver || (expectedVersion && expectedVersion !== '__RT_VERSION__' && info.version !== expectedVersion);
  if (!validApp || info.api_revision !== expectedRev || versionMismatch)
    throw Error(tr('界面与后台版本不一致。请重新打开最新的 AnY，再刷新此页面。', 'UI and backend versions do not match. Reopen the latest AnY and refresh this page.'));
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
  if (info?.network_mode === 'cloud_relay') return ''; // Server chooses the product gateway or cloud account pairing.
  if (info?.network_mode === 'custom_domain' && info?.custom_base_url) return info.custom_base_url;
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
function connectionBaseWarning(base, info) {
  if (!base && info?.network_mode === 'cloud_relay') return '';
  try {
    const host = new URL(base).hostname.replace(/^\[|\]$/g, '');
    if (['127.0.0.1', 'localhost', '::1'].includes(host)) return tr('这是本机地址，只有这台电脑能打开；手机和别的设备连不上。', 'This is a loopback address only reachable on this computer; phones and other devices cannot connect to it.');
  } catch (e) { return tr('地址格式不对，请填写完整地址，例如 http://192.168.1.5:8766。', 'Invalid URL format. Enter a full URL such as http://192.168.1.5:8766.'); }
  return '';
}
const CONNECTION_TYPES = {
  mydevice: ['我的设备', '扫码或 6 位验证码接入', uiIcon('device')],
  local: ['本机 Harness', '本机 CLI 或桌面软件', uiIcon('terminal')],
  external: ['其他设备上的 Harness', '远程设备上的 CLI 或桌面 MCP', uiIcon('device')],
  http: ['HTTP 服务', '自建 HTTP 回调服务', uiIcon('link')],
  user: ['邀请加入会话', '生成单会话邀请链接或二维码', uiIcon('user')]
};
function connectionTypeInfo(id) {
  const map = {
    mydevice: [tr('我的设备', 'My Devices'), tr('扫码或 6 位验证码接入', 'Pair via QR or 6-digit code'), uiIcon('device')],
    local: [tr('本机 Harness', 'Local Harness'), tr('本机 CLI 或桌面软件', 'Local CLI or desktop app'), uiIcon('terminal')],
    external: [tr('其他设备上的 Harness', 'Remote Device Harness'), tr('远程设备上的 CLI 或桌面 MCP', 'Remote CLI or desktop MCP'), uiIcon('device')],
    http: [tr('HTTP 服务', 'HTTP Service'), tr('自建 HTTP 回调服务', 'Custom HTTP callback endpoint'), uiIcon('link')],
    user: [tr('邀请加入会话', 'Invite to Session'), tr('生成单会话邀请链接或二维码', 'Create a session invite link or QR'), uiIcon('user')],
  };
  return map[id] || CONNECTION_TYPES[id];
}
const DEVICE_LINK_DURATIONS = [
  ['300', '5 分钟'], ['900', '15 分钟'], ['3600', '1 小时'], ['86400', '24 小时'],
  ['604800', '7 天'], ['1209600', '14 天'], ['2592000', '30 天'],
  ['5184000', '60 天'], ['7776000', '90 天'], ['never', '永不过期'],
];
const DEVICE_LINK_DURATION_EN = {
  '300': '5 minutes', '900': '15 minutes', '3600': '1 hour', '86400': '24 hours',
  '604800': '7 days', '1209600': '14 days', '2592000': '30 days',
  '5184000': '60 days', '7776000': '90 days', 'never': 'Never expires',
};
function deviceDurationOptions(network) {
  const selected = String(network?.device_ttl_seconds || 2592000);
  const allowed = network?.device_ttl_options;
  return DEVICE_LINK_DURATIONS.filter(([value]) => !allowed || value === 'never' || allowed.includes(Number(value)))
    .map(([value, label]) => '<option value="' + value + '"' + (value === selected ? ' selected' : '') + '>' + tr(label, DEVICE_LINK_DURATION_EN[value] || label) + '</option>').join('');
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
async function connectionGet(url, timeoutMs = 12000) {
  try {
    const opts = { cache: 'no-store' };
    if (timeoutMs && typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
      opts.signal = AbortSignal.timeout(timeoutMs);
    }
    const response = await fetch(url, opts);
    let data = {};
    try { data = await response.json(); } catch (e) {}
    return [response.ok, data];
  } catch (e) {
    const isTimeout = e && (e.name === 'TimeoutError' || e.name === 'AbortError');
    return [false, { error: isTimeout ? tr('请求超时，请检查后台连接后重试。', 'Request timed out. Check the host connection and try again.') : tr('网络请求失败，请重试。', 'Network request failed. Please try again.') }];
  }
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
  showModal('<div id="connectionWizard" data-flow="' + w.seq + '"><h3>' + tr('正在准备接入…', 'Preparing connection…') + '</h3><p class="hint" role="status">' + tr('正在读取联系人和连接信息。', 'Loading contacts and connection details.') + '</p><div class="btns">' + (canBack ? '<button type="button" id="connLoadingBack">' + tr('返回', 'Back') + '</button>' : '') + '<button data-modal-close>' + tr('取消', 'Cancel') + '</button></div></div>');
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
        w.status = {state:'unsupported', label:tr('API Key 直连已停用', 'Direct API Key Discontinued'), detail:tr('这个旧联系人使用已取消的 API Key 直连。已有会话和历史消息保留，但不能再验证或新建这种连接。', 'This legacy contact used the discontinued Direct API Key mode. Existing sessions and history are preserved, but it can no longer be verified or recreated.')};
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
    const message = w.controller.signal.aborted ? tr('读取接入信息超时，请检查后台是否仍在运行后重试。', 'Timed out loading connection details. Check that the backend is running and retry.') : (e.message || tr('无法读取联系人', 'Failed to load contacts'));
    stopConnectionWizard(); showModal('<h3>' + tr('接入暂不可用', 'Connection Unavailable') + '</h3><p role="alert">' + esc(message) + '</p><div class="btns">' + (canBack ? '<button type="button" id="connErrBack">' + tr('返回', 'Back') + '</button>' : '') + '<button id="connErrRetry">' + tr('重试', 'Retry') + '</button><button data-modal-close>' + tr('关闭', 'Close') + '</button></div>');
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
  const steps = [tr('选择方式', 'Method'), tr('配置与验证', 'Configure & Verify'), tr('会话与权限', 'Session & Permissions'), tr('完成', 'Done')];
  const canBack = w.step > 1 || w.page !== 'entry' || (typeof hasModalBack === 'function' && hasModalBack());
  const pageKey = [w.seq, w.step, w.page, w.type].join('/');
  const scroll = w.renderedPage === pageKey ? document.getElementById('connBody')?.scrollTop || 0 : 0;
  w.renderedPage = pageKey;
  showModal('<div id="connectionWizard" data-flow="' + w.seq + '"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="connWizardBack">' + tr('← 返回', '← Back') + '</button>' : '') + (personal ? '' : '<span class="eyebrow">' + tr('添加联系人 / 接入', 'Add Contact / Connect') + '</span>') + '<button id="connClose" aria-label="' + esc(tr('关闭接入引导', 'Close connection wizard')) + '">×</button></div>'
    + (personal || w.type === 'user' || w.page === 'join' ? '' : '<ol class="connection-steps">' + steps.map((s, i) => '<li class="' + (i + 1 === w.step ? 'active' : i + 1 < w.step ? 'done' : '') + '"><span>' + (i + 1) + '</span>' + s + '</li>').join('') + '</ol>')
    + '<div id="connBody" tabindex="0" aria-label="' + esc(tr('接入设置', 'Connection settings')) + '">' + content + '<p id="connError" role="alert"></p></div></div>');
  document.getElementById('connBody').scrollTop = scroll;
  if (canBack) document.getElementById('connWizardBack').onclick = () => connectionBack(w);
  document.getElementById('connClose').onclick = hideModal;
}
function connectionChoices(w, title, hint, choices, select) {
  wizardFrame(w, '<h3>' + title + '</h3>' + (hint ? '<p class="hint">' + hint + '</p>' : '') + '<div class="connection-choices">'
    + choices.map(([id, [label, detail, icon]]) => '<button type="button" class="connection-choice" data-connection-type="' + id + '"><span class="connection-symbol">' + icon + '</span><span><b>' + label + '</b><small>' + detail + '</small></span><span aria-hidden="true">›</span></button>').join('') + '</div>');
  mbox.querySelectorAll('[data-connection-type]').forEach(button => { button.onclick = () => select(button.dataset.connectionType); });
}
function connectionGo(w, page) { w.page = page; renderConnectionWizard(); }
function connectionDeviceName(value) { return (value || '').trim() || tr('我的设备', 'My Device'); }
function connectionDeviceUrl(base, code) { return base.replace(/\/+$/, '') + '/enroll#code=' + encodeURIComponent(code); }
function renderConnectionCredentials(w) {
  const box = document.getElementById('connCredentials'); if (!box || !w.token) return;
  if (w.memberMode !== 'manual') {
    box.innerHTML = '<p><a href="/static/member-connector.zip" download="AnY-Member.zip">' + tr('下载成员连接端', 'Download Member Connector') + '</a></p><button id="connDownloadMember" class="pri">' + tr('下载连接配置', 'Download Profile') + '</button><button id="connCopyMember">' + tr('复制配置 JSON', 'Copy Profile JSON') + '</button><p class="hint">' + tr('含成员密钥，请私密发送；对方无需开放入站端口。', 'Contains secret token — share privately. No inbound ports needed.') + '</p><details class="connection-advanced"><summary>' + tr('查看对方接入步骤', 'View Setup Steps') + '</summary><ol class="connection-instructions"><li>' + tr('解压连接端并运行 start-member.bat（Windows）或 start-member.command（macOS）。', 'Unzip and run start-member.bat (Windows) or start-member.command (macOS).') + '</li><li>' + tr('导入配置 JSON，选本机 Harness 与目录，点击连接。', 'Import the profile JSON, pick local Harness & folder, and connect.') + '</li></ol></details>';
    const profile = JSON.stringify({protocol:1, server:w.shareBase || w.base, key:w.token, member:w.id},null,2);
    document.getElementById('connCopyMember').onclick = () => copyText(profile);
    document.getElementById('connDownloadMember').onclick = () => { const url=URL.createObjectURL(new Blob([profile],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='ai-bridge-'+w.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000); };
  } else {
    box.innerHTML = '<label>' + tr('MCP 地址', 'MCP URL') + '<input id="connMcpUrl" readonly></label><button type="button" id="connCopyMcpUrl">' + tr('复制地址', 'Copy URL') + '</button>'
      + '<label>' + tr('联系人接入密钥', 'Contact Access Token') + '<input id="connRawKey" readonly></label><button type="button" id="connCopyKey">' + tr('复制密钥', 'Copy Token') + '</button>'
      + '<p class="hint">' + tr('填入 AI_BRIDGE_URL 与 AI_BRIDGE_TOKEN 并重载 MCP。', 'Set AI_BRIDGE_URL and AI_BRIDGE_TOKEN, then reload MCP.') + '</p>';
    const url = (w.shareBase || w.base) + '/mcp';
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
  const permGroups = typeof getPermGroups === 'function' ? getPermGroups() : (typeof PERM_GROUPS !== 'undefined' ? PERM_GROUPS : []);
  const humanGroups = typeof getHumanRoomPermGroups === 'function' ? getHumanRoomPermGroups() : (typeof HUMAN_ROOM_PERM_GROUPS !== 'undefined' ? HUMAN_ROOM_PERM_GROUPS : []);
  if (w.type === 'user') {
    return humanGroups.map(g => '<label><input type="checkbox" data-connection-permission="' + g.id + '"' + (w.permissions[g.id] ? ' checked' : '') + '><span>' + esc(g.label) + (g.hint ? '<small class="perm-sub">' + esc(g.hint) + '</small>' : '') + '</span></label>').join('');
  }
  if (permGroups.length && typeof groupPermValue === 'function') {
    return permGroups.map(g => '<label><input type="checkbox" data-connection-permission-group="' + g.id + '"' + (groupPermValue(w.permissions, g) ? ' checked' : '') + '><span>' + esc(g.label) + (g.hint ? '<small class="perm-sub">' + esc(g.hint) + '</small>' : '') + '</span></label>').join('');
  }
  return Object.entries(PERM_LABELS).map(([key, label]) => '<label><input type="checkbox" data-connection-permission="' + key + '"' + (w.permissions[key] ? ' checked' : '') + '>' + (typeof permLabel === 'function' ? permLabel(key) : label) + '</label>').join('');
}
function renderConnectionAssignment(w) {
  const contact = connectionContact(w) || {label: w.id};
  wizardFrame(w, '<h3>' + tr('让', 'Which session should ') + esc(contact.label) + tr('加入哪个会话？', ' join?') + '</h3><label>' + tr('会话', 'Session') + '<select id="connRoom">' + ROOMS.filter(r => !r.archived || r.id === w.target).map(r => '<option value="' + esc(r.id) + '"' + (w.target === r.id ? ' selected' : '') + '>' + esc(((PROJECTS.find(p => p.id === r.project) || {}).name || tr('项目', 'Project')) + ' / ' + r.title) + '</option>').join('') + '<option value="__new__"' + (w.target === '__new__' ? ' selected' : '') + '>' + tr('＋ 新建会话', '+ New Session') + '</option></select></label><div id="connNewRoom"' + (w.target === '__new__' ? '' : ' hidden') + '><label>' + tr('所属项目', 'Project') + '<select id="connProject">' + PROJECTS.map(p => '<option value="' + esc(p.id) + '"' + (w.project === p.id ? ' selected' : '') + '>' + esc(p.name) + '</option>').join('') + '<option value="__new__"' + (w.project === '__new__' ? ' selected' : '') + '>' + tr('＋ 新建项目', '+ New Project') + '</option></select></label><div id="connNewProject"' + (w.project === '__new__' ? '' : ' hidden') + '><label>' + tr('项目名称', 'Project Name') + '<input id="connProjectName" maxlength="60" placeholder="' + esc(tr('例如：我的项目', 'e.g. My Project')) + '"></label><label>' + tr('项目工作文件夹', 'Project Folder') + '<input id="connWorkdir" placeholder="' + esc(tr('已存在的文件夹完整路径', 'Full path to an existing folder')) + '" value="' + esc((agCat && agCat.default_dir) || '') + '"></label></div><label>' + tr('会话标题', 'Session Title') + '<input id="connRoomTitle" maxlength="60" placeholder="' + esc(tr('例如：与 ', 'e.g. Working with ') + contact.label + tr(' 协作', '')) + '"></label></div><h4>' + tr('此会话内的权限', 'Session Permissions') + '</h4><div id="connPermissions" class="perm-grid">' + renderPermissionChoices(w) + '</div><div class="btns connection-actions"><button id="connAssignmentBack">' + tr('返回连接设置', 'Back to Connection') + '</button><button id="connSaveOnly">' + tr('仅保留联系人', 'Save Contact Only') + '</button><button id="connAssign" class="pri">' + tr('保存并加入会话', 'Save & Join Session') + '</button></div>');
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
    const r = await fetch('/api/r/' + encodeURIComponent(w.target) + '/state'); const state = await r.json(); if (!r.ok) throw Error(state.error || tr('读取会话失败', 'Failed to load session'));
    if (!wizardCurrent(w) || w.assignmentSeq !== seq || w.step !== 3) return;
    w.permissions = (state.permissions || {})[w.id] || {read:true,post:true,trigger:true,board:false,files:false,work:false,...((connectionContact(w) || {}).default_permissions || {})};
    w.loadingAssignment = false; document.getElementById('connPermissions').innerHTML = renderPermissionChoices(w); save.disabled = w.busy;
  } catch (e) { if (wizardCurrent(w) && w.assignmentSeq === seq) wizardError(e.message); }
}
// Related flows also create rooms. Keep one request per set of inputs, including
// when the host committed the room before the connection was interrupted.
async function createWizardRoom(w, settings) {
  const fingerprint = JSON.stringify(settings);
  const check = async id => post('/api/rooms/new/status', {request_id: id}, AbortSignal.timeout(5000));
  const waiting = tr('创建结果尚未确认，请稍后原样重试。', 'Creation unconfirmed. Retry without changing the form.');
  if (w.creation?.fingerprint === fingerprint) {
    const [ok, status] = await check(w.creation.request_id);
    if (ok && status.state === 'created') return status.id;
    if (!ok || status.state !== 'unknown') throw Error(waiting);
  } else {
    w.creation = {fingerprint, request_id: crypto.randomUUID?.() || crypto.getRandomValues(new Uint32Array(4)).join('-')};
  }
  if (!wizardCurrent(w)) throw Error(waiting);
  const {request_id} = w.creation;
  const [ok, result] = await postWithDeviceApproval('/api/rooms/new', {...settings, request_id}, AbortSignal.timeout(30000));
  if (ok && result.id) return result.id;
  if (result.unconfirmed || ok) {
    const [confirmed, status] = await check(request_id);
    if (confirmed && status.state === 'created') return status.id;
    throw Error(waiting);
  }
  w.creation = null;
  throw Error(result.error || tr('会话创建失败', 'Failed to create session'));
}
async function assignConnection(w) {
  if (w.busy) return;
  const groupBoxes = [...mbox.querySelectorAll('[data-connection-permission-group]')];
  if (groupBoxes.length && typeof expandGroupedPerms === 'function') {
    w.permissions = expandGroupedPerms(Object.fromEntries(groupBoxes.map(i => [i.dataset.connectionPermissionGroup, i.checked])));
  } else {
    w.permissions = Object.fromEntries([...mbox.querySelectorAll('[data-connection-permission]')].map(i => [i.dataset.connectionPermission, i.checked]));
  }
  const roomTitle = document.getElementById('connRoomTitle').value.trim() || (tr('与', 'Session with ') + (connectionContact(w) || {}).label + tr('协作', ''));
  const projectName = document.getElementById('connProjectName').value.trim(), workdir = document.getElementById('connWorkdir').value.trim();
  setConnectionBusy(w, true); wizardError('');
  try {
    if (w.target === '__new__') {
      if (w.project === '__new__') {
        const [ok, j] = await post('/api/projects/new', {name: projectName, workdir}); if (!ok) throw Error(j.error || tr('项目创建失败', 'Failed to create project'));
        w.project = j.project.id;
        if (!wizardCurrent(w)) return;
      }
      w.target = await createWizardRoom(w, {
        project: w.project, title: roomTitle, participants: [w.id], permissions: {[w.id]: w.permissions}
      });
      if (!wizardCurrent(w)) return;
      const select = document.getElementById('connRoom');
      select.add(new Option(roomTitle, w.target));
      select.value = w.target;
    } else {
      const inviteRequest=typeof postWithDeviceApproval==='function'?postWithDeviceApproval:post;
      const [ok, j] = await inviteRequest('/api/r/' + encodeURIComponent(w.target) + '/invite', {contact: w.id, permissions: w.permissions});
      if (!ok) throw Error(j.error || tr('邀请失败', 'Invite failed'));
    }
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
  const connectionLabel = automatic ? tr('自动响应已连接：可与本机成员一样接收任务并回复', 'Auto-reply connected: can receive tasks and reply like a local member') : w.type === 'external' ? tr('成员已保存。消息通道与自动响应状态可在联系人中查看。', 'Member saved. Check message channel and auto-reply status in Contacts.') : good ? w.status.label : tr('联系人已保存，尚未完成连接验证。可以稍后从联系人列表继续接入。', 'Contact saved but not yet verified. You can finish setup from Contacts later.');
  const permGroups = typeof getPermGroups === 'function' ? getPermGroups() : (typeof PERM_GROUPS !== 'undefined' ? PERM_GROUPS : []);
  const permSummary = (permGroups.length && typeof groupPermValue === 'function')
    ? permGroups.filter(g => groupPermValue(w.permissions, g)).map(g => esc(g.label)).join(tr('、', ', '))
    : Object.entries(PERM_LABELS).filter(([k]) => w.permissions[k]).map(([k, label]) => esc(typeof permLabel === 'function' ? permLabel(k) : label)).join(tr('、', ', '));
  wizardFrame(w, '<div class="connection-complete"><span class="connection-symbol">✓</span><h3>' + (w.assigned ? tr('已加入会话', 'Added to Session') : tr('联系人已添加', 'Contact Added')) + '</h3><p><b>' + esc(contact.label) + '</b>' + (w.assigned ? ' · ' + esc((room || {}).title || '') : '') + '</p><p class="hint">' + esc(connectionLabel) + '</p>' + (w.assigned ? '<p class="hint">' + tr('权限：', 'Permissions: ') + (permSummary || tr('仅查看', 'View only')) + '</p>' : '') + '</div><div class="btns"><button id="connDone">' + tr('完成', 'Done') + '</button>' + (w.assigned ? '<button id="connEnter" class="pri">' + tr('进入会话', 'Open Session') + '</button>' : '') + '</div>');
  document.getElementById('connDone').onclick = finishWizard;
  const enter = document.getElementById('connEnter'); if (enter) enter.onclick = () => { const rid = w.target; hideModal(); switchRoom(rid); };
}


export { createWizardRoom, CONNECTION_TYPES, DEVICE_LINK_DURATIONS, advanceConnection, connConfirm, connectionBaseWarning, connectionBrowserOrigin, connectionChoices, connectionContact, connectionDefaultBase, connectionDeviceName, connectionGet, connectionGo, connectionLeaveModal, connectionTypeInfo, connectionWizard, deviceDurationOptions, hostFromUrl, isLoopbackHost, renderConnectionAssignment, renderConnectionComplete, renderConnectionCredentials, renderPermissionChoices, restoreConnectionWizard, snapshotConnectionWizard, startConnectionWizard, stopConnectionWizard, wizardCurrent, wizardError, wizardFrame };

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    connectionBrowserOrigin, checkConnectionBackend, deviceDurationOptions, stopConnectionWizard, connectionModalChanged, connectionGet, startConnectionWizard, openConnection, wizardCurrent, wizardError
  });
}
