import { captureConnectionForm, openDiscoveryModal, renderConnectionWizard, saveConnectionContact, setConnectionBusy } from './app/contacts.js';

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
  showModal('<div id="connectionWizard" data-flow="' + w.seq + '"><h3>正在准备接入…</h3><p class="hint" role="status">正在读取联系人和连接信息。</p><div class="btns">' + (canBack ? '<button type="button" id="connLoadingBack">返回</button>' : '') + '<button data-modal-close>取消</button></div></div>');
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
    stopConnectionWizard(); showModal('<h3>接入暂不可用</h3><p role="alert">' + esc(message) + '</p><div class="btns">' + (canBack ? '<button type="button" id="connErrBack">返回</button>' : '') + '<button id="connErrRetry">重试</button><button data-modal-close>关闭</button></div>');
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


export { CONNECTION_TYPES, DEVICE_LINK_DURATIONS, advanceConnection, connConfirm, connectionBaseWarning, connectionBrowserOrigin, connectionChoices, connectionContact, connectionDefaultBase, connectionDeviceName, connectionGet, connectionGo, connectionLeaveModal, connectionWizard, deviceDurationOptions, hostFromUrl, isLoopbackHost, renderConnectionAssignment, renderConnectionComplete, renderConnectionCredentials, renderPermissionChoices, restoreConnectionWizard, snapshotConnectionWizard, startConnectionWizard, stopConnectionWizard, wizardCurrent, wizardError, wizardFrame };

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    connectionBrowserOrigin, checkConnectionBackend, deviceDurationOptions, stopConnectionWizard, connectionModalChanged, connectionGet, startConnectionWizard, openConnection, wizardCurrent, wizardError
  });
}
