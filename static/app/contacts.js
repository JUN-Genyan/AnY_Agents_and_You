import { CONNECTION_TYPES, advanceConnection, connConfirm, connectionBaseWarning, connectionBrowserOrigin, connectionChoices, connectionContact, connectionDefaultBase, connectionGet, connectionGo, connectionLeaveModal, connectionTypeInfo, connectionWizard, deviceDurationOptions, renderConnectionAssignment, renderConnectionComplete, renderConnectionCredentials, renderPermissionChoices, restoreConnectionWizard, snapshotConnectionWizard, startConnectionWizard, stopConnectionWizard, wizardCurrent, wizardError, wizardFrame } from '../connections.js';
import { deviceCanManageLocally, renderDeviceSetup } from './device-pairing.js';
import { generateConnection, renderGuestSetup, validConnectionBase } from './host-connections.js';

var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));

function connectionSetup(w, type, memberMode) {
  w.type = type; w.memberMode = memberMode; w.step = 2;
  if (type === 'user' || w.device !== 'remote') w.base = connectionDefaultBase(type === 'external' ? '' : type, w.info, connectionBrowserOrigin());
  renderConnectionWizard();
}
function remoteRoomUrl(value) {
  const url = new URL(value.trim());
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search
      || !['/', '/join'].includes(url.pathname) || (url.hash && !/^#(?:invite|key)=[^&]+$/.test(url.hash))) {
    throw Error(tr('请输入 AnY 服务地址或会议邀请链接。', 'Enter an AnY server URL or session invite link.'));
  }
  url.pathname = '/join';
  return url.href;
}
function renderJoinRemoteRoom(w) {
  wizardFrame(w, '<h3>' + tr('加入其他 AnY 会议室', 'Join Another AnY Room') + '</h3>'
    + '<p class="hint">' + tr('填写主机发来的邀请链接，或输入这台设备能访问的 AnY 地址，再在浏览器里输入接入密钥。', 'Paste the invite link from the host, or enter a reachable AnY URL and sign in with your access token in the browser.') + '</p>'
    + '<form id="connJoinRoom"><label>' + tr('邀请链接或 AnY 地址', 'Invite Link or AnY URL') + '<input name="address" type="url" required autocomplete="off" spellcheck="false" placeholder="http://192.168.1.5:8766"></label>'
    + '<div class="btns connection-actions"><button type="submit" class="pri">' + tr('在浏览器中加入', 'Open in Browser') + '</button></div></form>');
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
      wizardError(error instanceof TypeError ? tr('请输入以 http:// 或 https:// 开头的完整地址。', 'Enter a full URL starting with http:// or https://.') : error.message);
    }
  };
}
function renderConnectionDevice(w) {
  wizardFrame(w, '<h3>' + tr('配置其他设备', 'Configure Remote Device') + '</h3><p class="hint">' + tr('先在那台设备的浏览器里打开下方地址，确认能访问这台电脑上的 AnY。', 'First open the URL below in that device’s browser to confirm it can reach AnY on this computer.') + '</p>'
    + '<label>' + tr('其他设备能访问的 AnY 地址', 'Reachable AnY URL for Remote Device') + '<input id="connRemoteBase" type="url" value="' + esc(w.base) + '"></label>'
    + '<p class="hint">' + tr('在同一个局域网，使用 AnY 的局域网地址。跨网络请填写双方可访问的私有网络或 HTTPS 地址。', 'On the same Wi-Fi/LAN, use your LAN URL. Across networks, enter a mutually reachable private network or HTTPS URL.') + '</p>'
    + '<div class="btns connection-actions"><button id="connDeviceNext" class="pri">' + tr('下一步：选择 Harness 类型', 'Next: Choose Harness Type') + '</button></div>');
  const input = document.getElementById('connRemoteBase');
  input.oninput = () => { w.base = input.value.trim().replace(/\/+$/, ''); wizardError(''); };
  document.getElementById('connDeviceNext').onclick = () => {
    const warning = connectionBaseWarning(w.base);
    if (warning || !validConnectionBase(w.base)) { wizardError(warning || tr('请填写对方设备能打开的 AnY 根地址。', 'Enter a root AnY URL reachable from the other device.')); return; }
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
      connectionChoices(w, remote ? tr('其他设备上的 Harness', 'Remote Device Harness') : tr('本机 Harness', 'Local Harness'), tr('选择 Harness 的运行方式。', 'Choose how the Harness runs.'), [
        ['cli', [tr('CLI 端', 'CLI'), remote ? tr('在那台设备运行成员连接端，让 CLI 自动接收任务并回复。', 'Run the Member Connector on that device so its CLI receives tasks and replies automatically.') : tr('选择已检索到的命令行程序，直接配置并验证。', 'Pick a detected CLI program to configure and verify directly.'), uiIcon('terminal')]],
        ['desktop', [tr('桌面端', 'Desktop App'), tr('下载并配置 AnY MCP，让桌面 Harness 加入会话。', 'Configure AnY MCP so a desktop Harness can join sessions.'), uiIcon('device')]],
      ], type => {
        if (type === 'cli') connectionSetup(w, remote ? 'external' : 'local', remote ? 'auto' : undefined);
        else if (remote) connectionSetup(w, 'external', 'manual');
        else connectionGo(w, 'desktop');
      });
    } else if (w.page === 'harness') {
      connectionChoices(w, tr('Harness 在哪里运行？', 'Where does the Harness run?'), tr('选择运行 Harness 的设备。', 'Choose the device running the Harness.'), ['local', 'external'].map(id => [id, connectionTypeInfo(id)]), type => {
        w.device = type === 'external' ? 'remote' : 'local';
        w.base = connectionDefaultBase(type, w.info, connectionBrowserOrigin());
        connectionGo(w, w.device === 'remote' ? 'device' : 'kind');
      });
    } else {
      connectionChoices(w, tr('连接 AnY 会话', 'Connect to AnY'), tr('接入本机或远程 Harness，邀请成员进入本机，或加入其他主机的会议室。', 'Connect a local or remote Harness, invite teammates to this computer, or join another host’s room.'), [
        ['harness', [tr('Harness 接入', 'Connect Harness'), tr('一键扫描并接入桌面端、CLI 端或自定义 Harness。', 'Scan and connect desktop apps, CLI tools, or custom Harnesses in one click.'), uiIcon('terminal')]],
        ['user', connectionTypeInfo('user')],
        ['join', [tr('加入其他 AnY 会议室', 'Join Another AnY Room'), tr('粘贴邀请链接或 AnY 地址。', 'Paste an invite link or AnY server URL.'), uiIcon('link')]],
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
const ANY_MCP_PAGE = 'https://jun-genyan.github.io/AnY_Agents_and_You/mcp.html';
function connectionProgramRows(items, selected, customLabel) {
  return '<div class="connection-programs">' + [...items, {id:'__custom__', label:customLabel}].map(item =>
    '<button type="button" data-conn-program="' + esc(item.id) + '"'
    + (selected ? ' aria-pressed="' + (selected === item.id) + '"' : '')
    + '><b>' + esc(item.label) + '</b>' + (item.id === '__custom__' ? '' : '<small>' + tr('已检索到', 'Detected') + '</small>') + '</button>').join('') + '</div>';
}
function renderDesktopHarness(w) {
  const items = (w.detected || []).filter(item => ['desktop', 'both'].includes(item.kind) || item.level === 'mcp');
  wizardFrame(w, '<h3>' + tr('本机 Harness · 桌面端', 'Local Harness · Desktop') + '</h3><p class="hint">' + tr('选择要配置 MCP 的桌面软件。', 'Choose the desktop app to configure with MCP.') + '</p>'
    + '<button id="connDesktopScan"' + (w.scanning ? ' disabled' : '') + '>' + (w.scanning ? tr('正在检索…', 'Scanning…') : tr('重新检索已安装程序', 'Re-scan Installed Apps')) + '</button>'
    + connectionProgramRows(items, '', tr('其他支持 MCP 的桌面软件', 'Other MCP-compatible Desktop App')));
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
  button.textContent = tr('正在检索…', 'Scanning…');
  try {
    const [ok, result] = force ? await post('/api/discovery/scan', {}) : await connectionGet('/api/discovery');
    if (!ok) throw Error(result.error || tr('检索失败，请重试。', 'Scan failed. Please retry.'));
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
    if (current) { current.disabled = false; current.textContent = tr('重新检索已安装程序', 'Re-scan Installed Apps'); }
  }
}
function connectionNameFields(w) {
  if (w.saved) return '<div class="connection-identity"><b>' + esc((connectionContact(w) || {}).label || w.id) + '</b><small>@' + esc(w.id) + '</small></div>';
  return '<label>' + tr('联系人名称', 'Contact Name') + '<input id="connName" maxlength="40" placeholder="' + esc(tr('例如：我的 Harness', 'e.g. My Harness')) + '" value="' + esc(w.form.label || '') + '"></label><details class="connection-advanced"><summary>' + tr('高级：自定义联系人 ID', 'Advanced: Custom Contact ID') + '</summary><input id="connId" maxlength="24" placeholder="' + esc(tr('留空自动生成，小写英文和数字', 'Auto-generated if blank (lowercase letters & digits)')) + '" value="' + esc(w.form.id || '') + '"></details>';
}
function connectionArgsMarkup(w) {
  const values = Array.isArray(w.form.args) ? w.form.args : w.form.localDriver === 'acp' ? ['acp'] : ['-p','{prompt}'];
  return agentListEditor('wizard-args', values);
}
function renderConnectionSetup(w) {
  const title = w.type === 'local' ? tr('本机 Harness · CLI 端', 'Local Harness · CLI') : w.type === 'external' && !w.initialContact
    ? (w.device === 'remote' ? tr('其他设备上的 Harness', 'Remote Device Harness') : tr('本机 Harness', 'Local Harness')) + (w.memberMode === 'manual' ? tr(' · 桌面端', ' · Desktop') : tr(' · CLI 端', ' · CLI'))
    : w.legacyDirect ? tr('旧版 API 直连（已停用）', 'Legacy Direct API (Discontinued)') : connectionTypeInfo(w.type)[0];
  let content = '<h3>' + title + '</h3>';
  if (w.type === 'mydevice') {
    content += '<p class="hint">' + tr('手机、平板或远程电脑打开主机地址后，点击「设备用户登录」即可发起 6 位验证码登录，也可以在下方生成二维码直接扫码接入。', 'Open the host URL on your phone, tablet, or remote computer and tap "Device Login" to pair with a 6-digit code, or generate a QR code below.') + '</p>'
      + '<div id="connPendingRequests" hidden></div>'
      + '<div class="device-add-card">'
      + '<h4>' + tr('扫码 / 链接添加设备', 'Pair Device via QR / Link') + '</h4>'
      + '<label>' + tr('设备名称', 'Device Name') + '<input id="connDeviceName" maxlength="40" placeholder="' + esc(tr('例如：我的 iPhone', 'e.g. My iPhone')) + '" value="' + esc(w.form.deviceName || '') + '"></label>'
      + '<p id="connDeviceDupHint" class="hint device-dup-hint" hidden></p>'
      + '<label>' + tr('接入地址', 'Access URL') + '<select id="connDeviceBase"></select></label><input id="connDeviceCustomBase" type="url" placeholder="https://example.ts.net" aria-label="' + esc(tr('自定义接入地址', 'Custom access URL')) + '" hidden>'
      + '<p class="hint" id="connDeviceBaseHint"></p>'
      + '<label>' + tr('连接有效期', 'Session Validity') + '<select id="connDeviceDuration">' + deviceDurationOptions(w.info) + '</select></label>'
      + '<details class="connection-advanced"><summary>' + tr('高级：切换接入方式', 'Advanced: Pairing Mode') + '</summary>'
      + '<label>' + tr('接入方式', 'Pairing Mode') + '<select id="connDeviceType">'
      + (deviceCanManageLocally() ? '<option value="quick" selected>' + tr('扫码直连（免确认，替代上一张直连码）', 'Direct QR Connect (no code confirmation; replaces previous QR)') + '</option>' : '')
      + '<option value="personal"' + (deviceCanManageLocally() ? '' : ' selected') + '>' + tr('确认添加个人设备（核对 6 位验证码）', 'Verified Personal Device (verify 6-digit code)') + '</option>'
      + (deviceCanManageLocally() ? '<option value="link">' + tr('生成受限直连链接（可复用，不走 6 位码）', 'Reusable Direct Link (restricted, no 6-digit code)') + '</option>' : '') + '</select></label>'
      + '</details>'
      + '<button id="connDeviceCreate" class="pri">' + tr('生成配对二维码 / 链接', 'Generate Pairing QR / Link') + '</button>'
      + '<div id="connDeviceResult"></div>'
      + '</div>'
      + '<div class="device-rooms-head" style="margin-top:18px"><h4>' + tr('已连接本机的设备', 'Connected Devices') + '</h4>'
      + '<div class="btns" style="margin:0">'
      + '<button type="button" id="connDevicePause" hidden>' + tr('暂停全部远程派活', 'Pause Remote Dispatch') + '</button>'
      + (deviceCanManageLocally() ? '<button type="button" id="connDeviceResume" hidden>' + tr('恢复远程派活', 'Resume Remote Dispatch') + '</button>' : '')
      + '</div></div>'
      + '<div id="connDeviceList">' + tr('正在读取…', 'Loading…') + '</div>'
      + (deviceCanManageLocally()
        ? '<div class="device-settings-links"><button type="button" class="link-btn" id="connOpenNetworkSettings">' + tr('网络模式与自定义域名设置 →', 'Network Mode & Custom Domain →') + '</button><button type="button" class="link-btn" id="connOpenRecoverySettings">' + tr('紧急恢复密钥（高级） →', 'Emergency Recovery Key (Advanced) →') + '</button></div>'
        : '');
  } else if (w.type === 'user') {
    w.target = w.target || ((ROOMS.find(r => !r.archived) || {}).id || '__new__');
    if (!w.guestPermissionsReady) {
      w.permissions = {read:true,post:true,trigger:false};
      w.guestPermissionsReady = true;
    }
    content += '<p class="hint">' + tr('邀请票不会预先创建联系人。对方打开链接后领取身份，只加入你选择的会话。', 'Invite tickets do not pre-create contacts. Guests claim an identity when they open the link and join only the session you pick.') + '</p>'
      + '<label>' + tr('会话', 'Session') + '<select id="connGuestRoom">' + ROOMS.filter(r => !r.archived).map(r => '<option value="' + esc(r.id) + '"' + (w.target === r.id ? ' selected' : '') + '>' + esc(r.title) + '</option>').join('') + '<option value="__new__"' + (w.target === '__new__' ? ' selected' : '') + '>' + tr('＋ 新建会话', '+ New Session') + '</option></select></label>'
      + '<div id="connGuestNew"' + (w.target === '__new__' ? '' : ' hidden') + '><label>' + tr('新会话标题', 'New Session Title') + '<input id="connGuestTitle" maxlength="60" placeholder="' + esc(tr('例如：与朋友协作', 'e.g. Collaborating with teammate')) + '"></label></div>'
      + '<h4>' + tr('此会话内的权限', 'Session Permissions') + '</h4><div id="connPermissions" class="perm-grid">' + renderPermissionChoices(w) + '</div>'
      + '<label>' + tr('邀请有效期（天）', 'Invite Expiration (days)') + '<input id="connGuestDays" type="number" min="1" max="30" step="1" value="' + esc(w.inviteExpiryDays || 7) + '"></label><p class="hint">' + tr('默认值来自设置里的「协作约定」，可在这里针对本次邀请调整。', 'Default comes from Collaboration settings; you can adjust it for this invite.') + '</p>'
      + '<details class="connection-advanced"><summary>' + tr('邀请地址（对方能打开的地址）', 'Invite URL (reachable by guest)') + '</summary><label>' + tr('接入地址', 'Access URL') + '<input id="connBase" value="' + esc(w.base) + '"></label><p class="hint" id="connBaseHint"></p></details>'
      + '<button id="connGuestGenerate" class="pri">' + tr('生成邀请', 'Generate Invite') + '</button><div id="connGuestResult"></div>'
      + '<h4>' + tr('邀请与游客', 'Invites & Guests') + '</h4><div id="connInviteList">' + tr('正在读取…', 'Loading…') + '</div>';
  } else if (w.type === 'local') {
    const local = localAgentChoices();
    const hasLocal = local.length > 0;
    if (!w.localChoice) w.localChoice = hasLocal ? ((local.find(a => a.enabled) || local[0]).id) : '__guide__';
    if (w.localChoice !== '__custom__' && w.localChoice !== '__guide__' && !local.some(a => a.id === w.localChoice)) {
      w.localChoice = hasLocal ? local[0].id : '__guide__';
      w.id = ''; w.saved = false; w.status = null;
    }
    const installStarters = [
      { id: 'claude', name: 'Claude Code', cmd: 'npm install -g @anthropic-ai/claude-code', doc: 'https://docs.anthropic.com/en/docs/claude-code/overview', tip: tr('安装后在终端运行 claude 完成一次登录即可', 'Run claude once in your terminal to sign in') },
      { id: 'codex', name: 'Codex CLI', cmd: 'npm install -g @openai/codex', doc: 'https://github.com/openai/codex', tip: tr('安装后在终端运行 codex 登录 OpenAI 账号', 'Run codex in your terminal to sign in with OpenAI') },
      { id: 'gemini', name: 'Gemini CLI', cmd: 'npm install -g @google/gemini-cli', doc: 'https://github.com/google-gemini/gemini-cli', tip: tr('安装后在终端运行 gemini 登录 Google 账号', 'Run gemini in your terminal to sign in with Google') },
    ];
    if (w.directCustomLocal) {
      content += '<section id="connCustom"><h4>' + tr('手动填写本机 CLI / ACP 程序', 'Configure Custom Local CLI / ACP') + '</h4>' + connectionNameFields({...w, saved: false})
        + '<label>' + tr('协议类型', 'Protocol') + '<select id="connLocalDriver"><option value="cli"' + (w.form.localDriver !== 'acp' ? ' selected' : '') + '>' + tr('无头命令行 (CLI)', 'Headless CLI') + '</option><option value="acp"' + (w.form.localDriver === 'acp' ? ' selected' : '') + '>' + tr('ACP 协议 (Agent Client Protocol)', 'ACP (Agent Client Protocol)') + '</option></select></label>'
        + '<label>' + tr('命令或可执行文件路径', 'Command or Executable Path') + '<input id="connCommand" placeholder="' + esc(tr('my-agent 或完整程序路径', 'my-agent or full executable path')) + '" value="' + esc(w.form.command || '') + '"></label>'
        + '<h4>' + tr('调用参数', 'Arguments') + '</h4><p class="hint">' + tr('每个参数单独添加，不需要引号或配置文件。', 'Add one argument per row — no quotes or config files needed.') + '</p><div id="connArgs">' + connectionArgsMarkup(w) + '</div></section>'
        + '<button id="connCheck" class="pri">' + tr('检测并验证程序', 'Check & Verify Program') + '</button><p class="hint">' + tr('检查程序是否可用；登录和模型权限将在首次回复时确认。', 'Verifies the binary can launch; account login and model access are confirmed on first reply.') + '</p>';
    } else if (!hasLocal && w.localChoice !== '__custom__') {
      content += '<div class="cli-install-guide"><h4>' + tr('本机还没有可用的 AI CLI？2 分钟装好一个', 'No local AI CLI detected yet? Install one in 2 minutes') + '</h4>'
        + '<p class="hint">' + tr('先在终端安装任意一个命令行 AI 工具并登录一次，然后点下方「重新检索」即可自动接入：', 'Install any CLI agent below and sign in once, then click Re-scan:') + '</p>'
        + '<div class="cli-install-cards">' + installStarters.map(item =>
          '<div class="cli-install-card"><div class="cli-install-card-head"><b>' + esc(item.name) + '</b><a href="' + item.doc + '" target="_blank" rel="noopener noreferrer">' + tr('官方说明 ↗', 'Docs ↗') + '</a></div>'
          + '<code>' + esc(item.cmd) + '</code>'
          + '<div class="cli-install-card-actions"><button type="button" data-copy-install="' + esc(item.cmd) + '">' + tr('复制安装命令', 'Copy Install Command') + '</button><span class="hint" style="margin:0">' + esc(item.tip) + '</span></div></div>'
        ).join('') + '</div>'
        + '<div class="btns" style="justify-content:flex-start"><button id="connRescan" type="button" class="pri">' + tr('我装好了，重新检索', 'Installed — Re-scan Now') + '</button><button type="button" id="connOpenManual">' + tr('手动添加 CLI / ACP 程序', 'Add Custom CLI / ACP') + '</button></div></div>'
        + '<p><button type="button" id="connCustomHttp">' + tr('连接自建 AI 服务（HTTP）', 'Connect Custom HTTP Service') + '</button></p>';
    } else {
      content += '<p class="hint">' + tr('选择一个已检索到的本机程序。安装或卸载后可以重新检索。', 'Select a detected local program, or re-scan after installing new tools.') + '</p><button id="connRescan" type="button">' + tr('重新检索已安装程序', 'Re-scan Installed Programs') + '</button>'
        + '<div id="connProgramList">' + connectionProgramRows(local, w.localChoice, tr('手动添加 CLI 或 ACP 程序', 'Add Custom CLI or ACP Program')) + '</div>' + '<section id="connCustom"' + (w.localChoice === '__custom__' ? '' : ' hidden') + '><h4>' + tr('手动填写程序', 'Manual Program Setup') + '</h4>' + connectionNameFields(w.localChoice === '__custom__' ? w : {...w, saved: false}) + '<label>' + tr('协议类型', 'Protocol') + '<select id="connLocalDriver"><option value="cli"' + (w.form.localDriver !== 'acp' ? ' selected' : '') + '>' + tr('无头命令行 (CLI)', 'Headless CLI') + '</option><option value="acp"' + (w.form.localDriver === 'acp' ? ' selected' : '') + '>' + tr('ACP 协议 (Agent Client Protocol)', 'ACP (Agent Client Protocol)') + '</option></select></label><label>' + tr('命令或可执行文件路径', 'Command or Executable Path') + '<input id="connCommand" placeholder="' + esc(tr('my-agent 或完整程序路径', 'my-agent or full executable path')) + '" value="' + esc(w.form.command || '') + '"></label><h4>' + tr('调用参数', 'Arguments') + '</h4><p class="hint">' + tr('每个参数单独添加，不需要引号或配置文件。', 'Add one argument per row — no quotes or config files needed.') + '</p><div id="connArgs">' + connectionArgsMarkup(w) + '</div></section><button id="connCheck" class="pri">' + tr('检测并验证程序', 'Check & Verify Program') + '</button><p class="hint">' + tr('检查程序是否可用；登录和模型权限将在首次回复时确认。', 'Verifies the binary can launch; account login and model access are confirmed on first reply.') + '</p>';
      content += '<p><button type="button" id="connCustomHttp">' + tr('连接自建 AI 服务（HTTP）', 'Connect Custom HTTP Service') + '</button></p>';
    }
  } else {
    content += connectionNameFields(w);
    if (w.type === 'http') {
      content += w.saved ? '<p class="hint">' + tr('使用此联系人已保存的回调地址和服务密钥。', 'Uses the saved callback URL and service key for this contact.') + '</p>' : '<label>' + tr('Harness 回调地址', 'Harness Callback URL') + '<input id="connEndpoint" placeholder="http://127.0.0.1:9100/bridge" value="' + esc(w.form.endpoint || '') + '"></label><label>' + tr('服务密钥（可选）', 'Service Key (optional)') + '<input id="connServiceKey" type="password" autocomplete="off" value="' + esc(w.form.serviceKey || '') + '"></label>';
      content += '<p class="hint">' + tr('测试会向服务发送一条只需简短回复的验证消息，可能消耗少量模型额度，不授予工具或文件权限。', 'The test sends a short verification prompt (may use minimal tokens) with no tool or file permissions.') + '</p><button id="connCheck" class="pri">' + tr('测试连接与回复', 'Test Connection & Reply') + '</button><details class="connection-advanced"><summary>' + tr('查看服务需要实现的协议', 'View Expected HTTP Protocol') + '</summary><p>' + tr('接收 POST JSON，其中包含 prompt、speaker、mode、permissions。返回 <code>{"text":"连接成功"}</code>。', 'Accepts POST JSON containing prompt, speaker, mode, and permissions. Respond with <code>{"text":"ok"}</code>.') + '</p></details>';
    } else {
      if (w.initialContact) {
        content += '<label>' + tr('参与方式', 'Connection Mode') + '<select id="connMemberMode"><option value="auto"'+(w.memberMode !== 'manual'?' selected':'')+'>' + tr('CLI 端 · 自动接收任务并回复', 'CLI · Auto-receive tasks and reply') + '</option><option value="manual"'+(w.memberMode === 'manual'?' selected':'')+'>' + tr('桌面端 · 通过 MCP 参与', 'Desktop · Join via MCP') + '</option></select></label>';
        content += '<label>' + tr('接入地址', 'Access URL') + '<input id="connBase" value="' + esc(w.base) + '"></label><p class="hint" id="connBaseHint"></p>';
      } else {
        content += '<p class="hint">' + tr('AnY 地址：', 'AnY URL: ') + '<code>' + esc(w.base) + '</code></p>';
      }
      if (w.memberMode === 'manual') content += '<p><a href="' + ANY_MCP_PAGE + '" target="_blank" rel="noopener noreferrer">' + tr('下载 AnY MCP 或复制配置提示词 ↗', 'Download AnY MCP or copy setup prompt ↗') + '</a></p><p class="hint">' + tr('在运行 Harness 的设备上按官网指引安装。生成接入密钥后，把这里显示的地址和密钥填入 Harness 的 MCP 设置。', 'Follow the MCP setup guide on the device running the Harness, then enter the generated URL and token into its MCP settings.') + '</p>';
      else content += '<p class="hint">' + tr('在另一台设备打开成员连接端，导入这里生成的配置，再选择那台设备上的 CLI。', 'Open the Member Connector on the remote device, import the generated profile, and select its local CLI.') + '</p>';
      content += '<button id="connGenerate" class="pri">' + (w.memberMode === 'manual' ? tr('生成 MCP 接入密钥', 'Generate MCP Access Token') : tr('生成成员连接配置', 'Generate Member Profile')) + '</button>'
        + (w.status && w.status.has_key ? '<button id="connRevoke">' + tr('撤销现有密钥 / 邀请', 'Revoke Existing Key / Invite') + '</button><p class="hint">' + tr('已有密钥不会再次显示明文；重新生成会使旧密钥和旧邀请失效。', 'Existing keys are not shown again; regenerating revokes previous keys and invites.') + '</p>' : '') + '<div id="connCredentials"></div>';
    }
  }
  if (w.legacyDirect) {
    content = '<h3>' + title + '</h3>' + connectionNameFields(w)
      + '<div class="connection-evidence failure"><b>' + tr('API Key 直连已停用', 'Direct API Key Discontinued') + '</b><p>' + tr('这个旧联系人使用已取消的 API Key 直连。已有会话、历史消息和联系人数据都会保留，但不能再验证、编辑或新建这种连接。请改用本机 Harness、其他设备上的 Harness 或 HTTP 服务。', 'This legacy contact used the discontinued Direct API Key mode. Sessions, messages, and contact data are preserved, but it can no longer be verified, edited, or recreated. Use a Local Harness, Remote Harness, or HTTP service instead.') + '</p></div>'
      + '<div class="btns connection-actions"><button id="connLegacyClose" class="pri">' + tr('知道了', 'Got It') + '</button></div>';
  } else if (['mydevice', 'user'].includes(w.type)) {
    content += '<div class="btns connection-actions"><button id="connNext" class="pri">' + tr('完成', 'Done') + '</button></div>';
  } else {
    content += '<div id="connEvidence" class="connection-evidence" aria-live="polite"></div><div class="btns connection-actions"><button id="connLater">' + tr('稍后验证，先分配会话', 'Skip Verification & Assign Session') + '</button><button id="connNext" class="pri" disabled>' + tr('下一步：会话与权限', 'Next: Session & Permissions') + '</button></div>';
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
        btn.textContent = ok ? tr('已复制命令', 'Command Copied') : tr('复制失败，请手动复制', 'Copy failed — copy manually');
        setTimeout(() => { if (btn.isConnected) btn.textContent = tr('复制安装命令', 'Copy Install Command'); }, 2000);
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
      rescan.textContent = tr('正在检索…', 'Scanning…');
      try {
        await refreshContacts(w.controller.signal, true);
        if (wizardCurrent(w) && w.type === 'local' && w.step === 2 && !w.busy) {
          if (w.localChoice === '__guide__' && localAgentChoices().length) w.localChoice = '';
          w.status = (agCat.connections || {})[w.id] || null;
          w.scanning = false;
          renderConnectionWizard();
        }
      } catch (error) { if (wizardCurrent(w)) wizardError(tr('检索失败，请检查后台后重试。', 'Scan failed. Check the backend and retry.')); }
      finally { w.scanning = false; rescan.disabled = false; rescan.textContent = tr('重新检索已安装程序', 'Re-scan Installed Programs'); }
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
      hint.textContent = issue || tr('这个地址必须能在朋友的电脑上打开。同一局域网可用局域网地址；跨网络需双方可达的私有网络或 HTTPS 地址。HTTP 的消息和密钥未加密，避免在不可信网络使用。', 'This URL must be reachable from your teammate’s computer (LAN URL on same Wi-Fi, or a reachable private network / HTTPS URL across networks). Avoid plain HTTP on untrusted networks.');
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
    if (w.busy || !await connConfirm(tr('撤销后，此联系人的现有密钥和邀请立即失效，继续？', 'Revoking immediately invalidates this contact’s current keys and invites. Continue?'), {title:tr('撤销密钥', 'Revoke Key'),confirmText:tr('撤销密钥', 'Revoke Key'),danger:true})) return;
    setConnectionBusy(w, true);
    try { const [ok, j] = await post('/api/contacts/key', {id:w.id, revoke:true}); if (!ok) throw Error(j.error || tr('撤销失败', 'Revoke failed')); if (wizardCurrent(w)) { w.token = ''; w.member = {automatic:false}; w.status = {state:'unconfigured', label:tr('密钥已撤销', 'Key revoked'), has_key:false}; renderConnectionWizard(); } }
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
  if (w.legacyDirect) throw Error(tr('API Key 直连已停用，不能保存这种连接', 'Direct API Key mode is discontinued and cannot be saved'));
  if (w.saved) return;
  if (!w.form.label) throw Error(tr('请填写联系人名称', 'Please enter a contact name'));
  const prefix = w.type === 'user' ? 'person' : w.type === 'local' ? 'agent' : 'harness';
  const id = w.form.id || prefix + '-' + crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
  if (CONTACTS.some(a => a.id === id)) throw Error(tr('此联系人 ID 已存在，请换一个或从联系人列表继续接入', 'This contact ID already exists. Choose another ID or configure it from Contacts'));
  const localDrv = w.form.localDriver === 'acp' ? 'acp' : 'cli';
  const spec = {id, label: w.form.label, kind: w.type === 'user' ? 'user' : 'agent', driver: ['user','external'].includes(w.type) ? 'external' : w.type === 'local' ? localDrv : 'http', enabled: true};
  if (w.type === 'local') {
    if (!w.form.command) throw Error(tr('请填写程序命令或路径', 'Please enter a command or executable path'));
    const args = w.form.args || [];
    if (!Array.isArray(args) || !args.every(x => typeof x === 'string')) throw Error(tr('请逐项填写启动参数', 'Enter launch arguments one per row'));
    spec.bin = [w.form.command]; spec.args = localDrv === 'acp' ? {acp: args} : {base: args}; spec.context = 'full'; delete spec.enabled;
  }
  if (w.type === 'http') { const u = new URL(w.form.endpoint); if (!['http:','https:'].includes(u.protocol)) throw Error(tr('回调地址必须以 http:// 或 https:// 开头', 'Callback URL must start with http:// or https://')); spec.endpoint = w.form.endpoint; spec.token = w.form.serviceKey || ''; }
  const [ok, j] = await post('/api/agents/add', {spec}); if (!ok) throw Error(j.error || tr('联系人保存失败', 'Failed to save contact'));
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
      if (!restored) throw Error(result.error || tr('恢复联系人失败', 'Failed to restore contact'));
      await refreshContacts();
    }
    await saveConnectionContact(w); if (!wizardCurrent(w)) return;
    const box = document.getElementById('connEvidence'); box.textContent = w.type === 'http' ? tr('正在等待服务回复…', 'Waiting for service reply…') : tr('正在验证程序能否启动…', 'Checking if the program launches…');
    const [ok, j] = await post('/api/contacts/check', {id: w.id}); if (!ok) throw Error(j.error || tr('验证失败', 'Verification failed'));
    if (!wizardCurrent(w)) return; w.status = j.connection;
    await refreshContacts(); if (!wizardCurrent(w)) return;
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message || tr('验证失败，请重试', 'Verification failed. Please retry.')); }
  finally { if (wizardCurrent(w)) { setConnectionBusy(w, false); updateConnectionEvidence(w); } }
}
function updateConnectionEvidence(w) {
  const box = document.getElementById('connEvidence'); if (!box) return;
  let status = w.status || {state: 'unchecked', label: ['external','user'].includes(w.type) ? tr('等待生成连接配置', 'Waiting to generate connection config') : tr('尚未验证', 'Not verified yet')};
  const member = w.member || (agCat.members || {})[w.id];
  if (member && member.standby) status = {state:'connected', label:tr('MCP 待命中', 'MCP Standing By'), detail:tr('已在软件内开启待命模式（', 'Standby mode active in app (') + member.device + tr('）。', '). ') + (member.roundtrip ? tr('任务闭环已验证。', 'Task roundtrip verified. ') : tr('尚未完成首次任务闭环；心跳只证明通道在线。', 'First task roundtrip not yet verified; heartbeat confirms channel only. ')) + tr('在会话中 @ 它即可派发任务。执行端按会话选择；离线后需手动切回本机程序。', 'Mention @ it in a session to assign tasks. Execution endpoints are per-session.')};
  else if (w.type === 'external' && member && member.automatic) status = {state:'connected', label:tr('自动响应已连接', 'Auto-Reply Connected'), detail:tr('成员设备：', 'Device: ') + member.device + tr('。被 @ 后会自动处理并回复原会话。', '. Automatically handles @mentions and replies to the room.')};
  else if (w.type === 'external' && status.state === 'connected') status = {...status, label:tr('消息通道已连接', 'Channel Connected'), detail:tr('可手动参与。自动响应请打开 Antigravity 接听侧栏、使用 /any_standby 或开启成员连接端。', 'Manual participation active. For auto-reply, open the Antigravity listener panel, run /any_standby, or start the Member Connector.')};
  const good = ['ready','connected'].includes(status.state) && !(w.type === 'external' && w.memberMode !== 'manual' && !(member && member.automatic));
  const extraBtns = [];
  if (member && member.standby) extraBtns.push('<button type="button" id="connStopStandby">' + tr('停止待命', 'Stop Standby') + '</button>');
  if (w.id && w.type !== 'user' && w.type !== 'mydevice') extraBtns.push('<button type="button" id="connCustomHb">' + tr('自定义此联系人的心跳与超时', 'Custom Heartbeat & Timeout') + '</button>');
  box.className = 'connection-evidence ' + (good ? 'success' : status.state === 'failed' ? 'failure' : 'pending');
  box.innerHTML = '<b>' + (good ? '✓ ' : '○ ') + esc(status.label) + '</b><p>' + esc(status.detail || (status.state === 'connected' ? tr('已收到对方的认证连接', 'Authenticated connection received') + (status.client ? ' · ' + status.client : '') : ['external','user'].includes(w.type) ? tr('配置或复制邀请后仍需对方实际打开连接。此处会自动更新，无需手动确认。', 'After sharing the config or invite, wait for the remote side to connect. Status updates automatically.') : tr('验证结果会显示在这里。', 'Verification results will appear here.'))) + '</p>' + (extraBtns.length ? '<div class="btns" style="justify-content:flex-start;margin-top:8px">' + extraBtns.join('') + '</div>' : '');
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
  catch (e) { if (wizardCurrent(w)) { w.status = {...w.status, state:'offline', label:tr('暂时无法获取连接状态', 'Unable to fetch connection status')}; updateConnectionEvidence(w); } }
  finally { w.polling = false; }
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
      let badgeText = tr('未配置', 'Not Configured'), badgeTone = 'idle', rank = 2, detail = item.desktop_path || '';
      if (isBridge) {
        if (item.connected) { badgeText = tr('已验证', 'Verified'); badgeTone = 'ok'; rank = 0; }
        else if (binfo.trusted) { badgeText = tr('待配对', 'Pair Ready'); badgeTone = 'warn'; rank = 1; }
        else { badgeText = tr('查看并信任', 'Review & Trust'); badgeTone = 'warn'; rank = 1; }
        detail = binfo.endpoint || 'any-harness-bridge/1';
      } else if (member.standby || item.desktop_standby) {
        badgeText = tr('MCP 待命中', 'MCP Standby'); badgeTone = 'ok'; rank = 0;
        detail = tr('已收到接听心跳，可按会话授权响应', 'Listener heartbeat active; ready to respond in authorized rooms');
      } else if (item.desktop_recent) {
        badgeText = tr('MCP 已连接', 'MCP Connected'); badgeTone = 'warn'; rank = 1;
        detail = tr('已收到 MCP 请求，尚未收到接听心跳', 'MCP requests seen; waiting for listener heartbeat');
      } else if (item.desktop_configured || item.mcp_configured || item.mcp_installed) {
        badgeText = tr('已配置', 'Configured'); badgeTone = 'warn'; rank = 1;
        detail = tr('MCP 已写入，等待桌面连接', 'MCP config written; waiting for desktop app to connect');
      } else if (item.level === 'unsupported' && !item.mcp_host) {
        badgeText = tr('未适配', 'Unsupported'); badgeTone = 'idle'; rank = 3;
        detail = item.reason || item.desktop_path || tr('暂未适配自动写入', 'Auto-config not supported yet');
      } else {
        detail = item.desktop_path || tr('支持 MCP 配置', 'Supports MCP configuration');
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
      let badgeText = tr('未配置', 'Not Configured'), badgeTone = 'idle', rank = 2;
      if (ready) { badgeText = tr('已验证', 'Verified'); badgeTone = 'ok'; rank = 0; }
      else if (configured) { badgeText = tr('已配置', 'Configured'); badgeTone = 'warn'; rank = 1; }
      pushUnique(cli, seenCli, item.id, {
        item,
        label: item.cli_label || (item.label === 'Claude Code / Desktop' ? 'Claude Code' : item.label === 'GitHub Copilot / VS Code' ? 'GitHub Copilot CLI' : item.label) || item.id,
        kind: 'cli',
        via: cliVia,
        badgeText,
        badgeTone,
        rank,
        detail: item.exe || tr('命令行直连', 'Direct CLI'),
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
  showModal('<div id="discoveryModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="discLoadingBack">' + tr('← 返回', '← Back') + '</button>' : '') + '<h3>' + tr('正在扫描本机 Harness…', 'Scanning Local Harnesses…') + '</h3><button data-modal-close aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div><p class="hint" role="status">' + tr('正在检索本机桌面软件、MCP 配置、命令行与 ACP 程序。', 'Detecting installed desktop apps, MCP configs, CLIs, and ACP tools.') + '</p><div class="btns"><button data-modal-close>' + tr('关闭', 'Close') + '</button></div></div>');
  const loadingBack = canBack && document.getElementById('discLoadingBack');
  if (loadingBack) loadingBack.onclick = () => popModalBack();
  const [ok, disc] = forceRescan ? await post('/api/discovery/scan', {}) : await connectionGet('/api/discovery');
  if (!ok || !disc) {
    showModal('<div id="discoveryModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="discErrBack">' + tr('← 返回', '← Back') + '</button>' : '') + '<h3>' + tr('扫描失败', 'Scan Failed') + '</h3><button data-modal-close aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div><p role="alert">' + esc((disc && disc.error) || tr('无法读取本机扫描结果', 'Failed to load local scan results')) + '</p><div class="btns"><button id="discErrRetry" class="pri">' + tr('重试扫描', 'Retry Scan') + '</button><button data-modal-close>' + tr('关闭', 'Close') + '</button></div></div>');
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
  const scanTime = disc && disc.last_scan ? new Date(disc.last_scan * 1000).toLocaleTimeString() : tr('刚刚', 'Just now');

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
    + '<p class="harness-empty-title">' + tr('本机暂未检测到命令行 CLI', 'No local CLI agents detected') + '</p>'
    + '<p class="hint">' + tr('安装任意一个 CLI 并登录一次，再点上方「一键扫描」即可接入：', 'Install any CLI below, sign in once, and click Scan Now above:') + '</p>'
    + '<div class="harness-starter-list">'
    + [
      { name: 'Claude Code', cmd: 'npm install -g @anthropic-ai/claude-code' },
      { name: 'Codex CLI', cmd: 'npm install -g @openai/codex' },
      { name: 'Gemini CLI', cmd: 'npm install -g @google/gemini-cli' },
    ].map(s => '<div class="harness-starter-row"><b>' + esc(s.name) + '</b><code>' + esc(s.cmd) + '</code><button type="button" data-disc-copy="' + esc(s.cmd) + '">' + tr('复制', 'Copy') + '</button></div>').join('')
    + '</div></div>';

  const desktopEmpty = '<div class="harness-empty-guide">'
    + '<p class="harness-empty-title">' + tr('未检测到受支持的桌面软件', 'No supported desktop apps detected') + '</p>'
    + '<p class="hint">' + tr('安装 Claude Desktop、Antigravity、Cursor、Qoder 等桌面软件后点「一键扫描」，或点击下方「自定义」接入。', 'Install Claude Desktop, Antigravity, Cursor, or Qoder and click Scan Now, or use Custom below.') + '</p>'
    + '</div>';

  showModal('<div id="discoveryModal" class="harness-hub">'
    + '<div class="connection-heading">'
    + (canBack ? '<button type="button" class="modal-back" id="discBack">' + tr('← 返回', '← Back') + '</button>' : '')
    + '<h3>Harness</h3>'
    + '<button id="discClose" aria-label="' + esc(tr('关闭', 'Close')) + '">×</button>'
    + '</div>'
    + '<div class="harness-hub-head">'
    + '<p class="hint">' + tr('在这台电脑上发现 ', 'Found ') + detected.length + tr(' 个 Agent（桌面端 ', ' agent(s) on this computer (Desktop: ') + desktop.length + tr(' · CLI 端 ', ' · CLI: ') + cli.length + tr('）。点击任意一项直接配置；本机 CLI 可直接响应 @。Antigravity App 支持侧栏自动接听，其他桌面软件可用 /any_standby。', '). Click any item to configure. Local CLIs reply to @mentions directly; Antigravity supports sidebar auto-listen and other desktop apps use /any_standby.') + '</p>'
    + '</div>'
    + '<button type="button" id="discRescan" class="harness-scan-bar">'
    + '<span class="harness-scan-bar-main">' + tr('↻ 一键扫描', '↻ Scan Now') + '</span>'
    + '<small>' + tr('上次扫描：', 'Last scan: ') + esc(scanTime) + '</small>'
    + '</button>'
    + '<div class="harness-split">'
    + '<section class="harness-pane is-desktop" aria-label="' + esc(tr('桌面端 Harness', 'Desktop Harnesses')) + '">'
    + '<div class="harness-pane-head"><h4>' + tr('桌面端', 'Desktop Apps') + '</h4><span class="harness-pane-count">' + desktop.length + '</span></div>'
    + '<p class="harness-pane-hint">' + tr('MCP 自动写入 / 桥接应用', 'Auto MCP config / bridge apps') + '</p>'
    + '<div class="harness-pane-list">' + (desktop.length ? desktop.map(renderCard).join('') : desktopEmpty) + '</div>'
    + '</section>'
    + '<section class="harness-pane is-cli" aria-label="' + esc(tr('CLI 端 Harness', 'CLI Harnesses')) + '">'
    + '<div class="harness-pane-head"><h4>' + tr('CLI 端', 'CLI Tools') + '</h4><span class="harness-pane-count">' + cli.length + '</span></div>'
    + '<p class="harness-pane-hint">' + tr('命令行 / ACP 直连，支持自动回复', 'Direct CLI / ACP with auto-reply') + '</p>'
    + '<div class="harness-pane-list">' + (cli.length ? cli.map(renderCard).join('') : cliEmptyGuide) + '</div>'
    + '</section>'
    + '</div>'
    + '<div class="harness-custom-wrap">'
    + '<button type="button" id="discManual" class="harness-custom-bar" aria-expanded="false">'
    + '<span>' + tr('＋ 自定义', '+ Custom') + '</span><small>' + tr('手动 CLI / ACP · 其他设备上的 Harness · HTTP 服务', 'Manual CLI / ACP · Remote Device Harness · HTTP Service') + '</small>'
    + '</button>'
    + '<div id="discCustomDrawer" class="harness-custom-drawer" hidden>'
    + '<button type="button" class="harness-custom-option" id="discCustomCli"><b>' + tr('手动添加本机 CLI / ACP 程序', 'Add Local CLI / ACP Manually') + '</b><small>' + tr('填写未在扫描列表中的命令行或 ACP 程序路径与参数', 'Specify command path and arguments for an unlisted CLI or ACP tool') + '</small></button>'
    + '<button type="button" class="harness-custom-option" id="discCustomRemote"><b>' + tr('其他设备上的 Harness', 'Remote Device Harness') + '</b><small>' + tr('连接另一台电脑上的 CLI 成员连接端或远程桌面 MCP', 'Connect a CLI Member Connector or remote desktop MCP on another machine') + '</small></button>'
    + '<button type="button" class="harness-custom-option" id="discCustomHttp"><b>' + tr('自建 HTTP Harness 服务', 'Custom HTTP Harness Service') + '</b><small>' + tr('填写你自己的 HTTP 回调地址与服务密钥', 'Configure your own HTTP callback endpoint and optional secret') + '</small></button>'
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
      btn.textContent = ok ? tr('已复制', 'Copied') : tr('失败', 'Failed');
      setTimeout(() => { if (btn.isConnected) btn.textContent = tr('复制', 'Copy'); }, 1800);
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
      if (!ok) throw Error(result.error || tr('无法准备 Agent 设置', 'Failed to prepare agent settings'));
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
  const capNames = {
    submit_prompt: tr('提交任务', 'Submit tasks'),
    observe_turn: tr('观察进度', 'Observe progress'),
    stream_progress: tr('流式进度', 'Stream progress'),
    cancel_turn: tr('取消任务', 'Cancel tasks'),
    resume_session: tr('恢复会话', 'Resume session'),
    native_session: tr('原生会话', 'Native session'),
    set_model: tr('切换模型', 'Switch model'),
    set_effort: tr('切换思考档位', 'Switch effort'),
    file_tools: tr('文件工具', 'File tools'),
  };
  const capList = Object.keys(capNames).filter(k => caps[k]).map(k => capNames[k]).join(tr('、', ', ')) || tr('未声明', 'None declared');
  const trusted = !!binfo.trusted;
  showModal('<div id="discoveryModal"><div class="connection-heading"><button type="button" class="modal-back" id="btBack">' + tr('← 返回', '← Back') + '</button><span class="eyebrow">' + tr('桥接 Harness 信任确认', 'Bridge Harness Trust') + '</span><button id="btClose" aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div>'
    + '<h3>' + esc(item.label) + ' <small>v' + esc(binfo.version || '') + '</small></h3>'
    + '<p class="hint">' + tr('这是一份 any-harness-bridge/1 清单。信任后 AnY 会与该机服务配对一次密钥，此后的任务、提示词与权限声明都经此通道发送。只信任你自己安装或开发的 Harness。', 'This is an any-harness-bridge/1 manifest. Trusting pairs a secret with this local service and routes tasks, prompts, and permission declarations over it. Only trust Harnesses you installed or built yourself.') + '</p>'
    + '<div class="bridge-manifest"><p><b>' + tr('服务地址', 'Endpoint') + '</b> ' + esc(binfo.endpoint || '') + '</p>'
    + '<p><b>' + tr('声明能力', 'Capabilities') + '</b> ' + esc(capList) + '</p>'
    + '<p><b>' + tr('清单文件', 'Manifest') + '</b> ' + esc(binfo.path || '') + '</p>'
    + '<p><b>' + tr('指纹', 'Fingerprint') + '</b> <code>' + esc((binfo.fingerprint || '').slice(0, 24)) + '…</code></p></div>'
    + '<p class="hint">' + tr('清单内容若被修改，信任自动失效，需要重新确认。', 'If the manifest changes, trust is automatically revoked and must be reconfirmed.') + '</p>'
    + '<p id="btError" role="alert"></p>'
    + '<div class="btns"><button id="btCancel">' + tr('取消', 'Cancel') + '</button><button id="btConfirm" class="pri">' + (trusted ? tr('配对接入', 'Pair & Connect') : tr('信任并配对接入', 'Trust & Pair')) + '</button></div></div>');
  document.getElementById('btClose').onclick = hideModal;
  document.getElementById('btCancel').onclick = () => renderDiscoveryModal(disc);
  document.getElementById('btBack').onclick = () => renderDiscoveryModal(disc);
  const confirm = document.getElementById('btConfirm');
  confirm.onclick = async () => {
    confirm.disabled = true;
    try {
      if (!trusted) {
        const [tok, tres] = await post('/api/discovery/trust', {path: binfo.path || ''});
        if (!tok) throw Error((tres && tres.error) || tr('信任清单失败', 'Failed to trust manifest'));
      }
      const [cok, cres] = await post('/api/discovery/connect', {id: item.id, via: 'bridge'});
      if (!cok) throw Error((cres && (cres.error || cres.msg)) || tr('配对或连接验证失败', 'Pairing or connection check failed'));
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
    showModal('<h3>' + tr('无法读取连接与心跳设置', 'Failed to load connection & heartbeat settings') + '</h3><div class="btns">' + (canBack ? '<button type="button" id="hbErrBack">' + tr('返回', 'Back') + '</button>' : '') + '<button data-modal-close>' + tr('关闭', 'Close') + '</button></div>');
    const errBack = canBack && document.getElementById('hbErrBack');
    if (errBack) errBack.onclick = () => popModalBack();
    return;
  }
  const pid = contactId || '';
  const fields = snap.fields || {};
  const fieldEnLabels = {
    heartbeat_interval: 'Heartbeat interval (s)',
    offline_after: 'Offline threshold (s)',
    long_poll: 'Long-poll timeout (s)',
    standby_poll: 'Standby poll interval (s)',
    standby_max: 'Standby max duration (s)',
    task_timeout_discuss: 'Discuss mode task timeout (s)',
    task_timeout_work: 'Work mode task timeout (s)',
    reconnect: 'Auto-reconnect on disconnect',
    reconnect_max: 'Max reconnect backoff (s)',
    idle_reap: 'Idle session reap timeout (s)',
    debate_min_rounds: 'Default debate min rounds',
    debate_max_rounds: 'Default debate max rounds',
  };
  const current = pid ? {...snap.global, ...((snap.contacts || {})[pid] || {})} : (snap.global || {});
  const hasOverride = pid && snap.contacts && snap.contacts[pid] && Object.keys(snap.contacts[pid]).length > 0;
  const order = ['heartbeat_interval', 'offline_after', 'long_poll', 'standby_poll', 'standby_max', 'task_timeout_discuss', 'task_timeout_work', 'reconnect', 'reconnect_max', 'idle_reap', 'debate_min_rounds', 'debate_max_rounds'];
  const inputsHtml = order.filter(k => fields[k]).map(k => {
    const f = fields[k];
    const lbl = fieldEnLabels[k] ? tr(f.label, fieldEnLabels[k]) : f.label;
    if (k === 'reconnect') {
      return '<label>' + esc(lbl) + '<select data-hb-field="' + k + '"><option value="1"' + (current[k] ? ' selected' : '') + '>' + tr('开启（掉线后自动退避重连）', 'Enabled (auto backoff & reconnect)') + '</option><option value="0"' + (!current[k] ? ' selected' : '') + '>' + tr('关闭', 'Disabled') + '</option></select></label>';
    }
    return '<label>' + esc(lbl) + ' <small class="hint">(' + f.min + '–' + f.max + tr('，默认 ', ', default ') + f.default + ')</small><input type="number" data-hb-field="' + k + '" min="' + f.min + '" max="' + f.max + '" value="' + esc(current[k]) + '"></label>';
  }).join('');
  showModal('<div id="connSettingsModal"><div class="connection-heading">' + (canBack ? '<button type="button" class="modal-back" id="hbBack">' + tr('← 返回', '← Back') + '</button>' : '') + '<span class="eyebrow">' + tr('AnY 统一管控', 'AnY Control Plane') + '</span><button id="hbClose" aria-label="' + esc(tr('关闭', 'Close')) + '">×</button></div>'
    + '<h3>' + (pid ? tr('联系人心跳与超时设置（@', 'Contact Heartbeat & Timeouts (@') + esc(pid) + tr('）', ')') : tr('全局连接与心跳设置', 'Global Connection & Heartbeat Settings')) + '</h3>'
    + '<p class="hint">' + tr('所有参数保存在 AnY 端并自动下发给成员连接端、MCP 待命端和本机常驻进程，正在运行的连接端会在下一次心跳时自动同步。', 'All settings are stored in AnY and synced automatically to member connectors, MCP standby listeners, and local daemons on their next heartbeat.') + '</p>'
    + (pid ? '<p class="hint">' + (hasOverride ? tr('当前使用此联系人的独立覆盖配置。', 'Using custom per-contact overrides.') : tr('当前继承全局默认设置；保存后将仅对此联系人单独生效。', 'Inheriting global defaults; saving creates overrides for this contact only.')) + '</p>' : '')
    + '<div class="hb-grid">' + inputsHtml + '</div>'
    + '<p id="hbError" role="alert"></p>'
    + '<div class="btns"><button type="button" id="hbCancel">' + tr('取消', 'Cancel') + '</button>'
    + (pid && hasOverride ? '<button type="button" id="hbReset">' + tr('恢复继承全局设置', 'Reset to Global Defaults') + '</button>' : '')
    + '<button type="button" id="hbSave" class="pri">' + tr('保存设置', 'Save') + '</button></div></div>');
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
      document.getElementById('hbError').textContent = (res && res.error) || tr('保存失败', 'Save failed');
      return;
    }
    await refreshContacts();
    finish();
  };
}


export { captureConnectionForm, openDiscoveryModal, renderConnectionWizard, saveConnectionContact, setConnectionBusy };

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    openDiscoveryModal, openConnectionSettingsModal
  });
}
