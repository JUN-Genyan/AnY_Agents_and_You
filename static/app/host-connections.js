import { createWizardRoom, connConfirm, connectionBaseWarning, connectionGet, wizardCurrent, wizardError } from '../connections.js';
import { renderConnectionQrUrl } from './device-pairing.js';
import { captureConnectionForm, renderConnectionWizard, saveConnectionContact, setConnectionBusy } from './contacts.js';
import { tr } from './theme-i18n.js';

function validConnectionBase(base) {
  try {
    const url = new URL(base);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash && url.pathname === '/';
  } catch (error) { return false; }
}
async function generateConnection(w) {
  if (w.busy) return; wizardError(''); captureConnectionForm(w);
  const managed = !w.base && w.info?.network_mode === 'cloud_relay';
  if (!managed && !validConnectionBase(w.base)) { wizardError(tr('请填写 AnY 根地址，例如 http://127.0.0.1:8765 或 https://bridge.example.com', 'Enter a valid AnY root URL, e.g. http://127.0.0.1:8765 or https://bridge.example.com')); return; }
  if ((w.status && w.status.has_key || w.token) && !await connConfirm(tr('重新生成会使这个联系人的旧密钥和邀请立即失效，继续？', 'Regenerating will immediately revoke this contact\'s previous key and invites. Continue?'), {title:tr('重新生成密钥', 'Regenerate Key'),confirmText:tr('重新生成', 'Regenerate'),danger:true})) return;
  setConnectionBusy(w, true);
  try {
    await saveConnectionContact(w); if (!wizardCurrent(w)) return;
    const [ok, j] = await post('/api/contacts/key', {id: w.id, ...(managed ? {managed: true} : {})}); if (!ok) throw Error(j.error || tr('生成失败', 'Generation failed'));
    if (!wizardCurrent(w)) return;
    w.shareBase = managed ? j.gateway : ''; w.token = j.token; w.member = {automatic:false}; w.status = {state: 'waiting', label: tr('等待对方连接', 'Waiting for connection'), has_key: true};
    renderConnectionWizard();
  } catch (e) { if (wizardCurrent(w)) wizardError(e.message || tr('生成失败', 'Generation failed')); }
  finally { if (wizardCurrent(w)) setConnectionBusy(w, false); }
}
// The service chooses the public sharing origin. Never rebuild it from a
// transport route or copy a malformed credential into the invitation field.
function connectionGuestUrl(issuedUrl) {
  try {
    const url = new URL(issuedUrl);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search ||
        url.pathname !== '/join' || !/^#invite=inv_[A-Za-z0-9_.-]+$/.test(url.hash)) return '';
    return url.href;
  } catch { return ''; }
}
function connectionInviteStatus(invite) {
  if (!invite || invite.revoked) return tr('已撤销', 'Revoked');
  if (!invite.expires || invite.expires * 1000 < Date.now()) return tr('已过期', 'Expired');
  if (invite.guest_count) return tr('已加入 ' + invite.guest_count + ' 位游客', invite.guest_count + ' guest(s) joined');
  return tr('等待加入', 'Waiting to join');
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
    const issue = connectionBaseWarning(w.base, w.info);
    hint.textContent = issue || (!w.base && w.info?.network_mode === 'cloud_relay'
      ? tr('留空使用官方云中继，也可填写自建或局域网地址。', 'Leave blank for AnY Cloud Relay or enter a custom or LAN address.') : '');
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
    if (!ok) throw Error(data.error || tr('读取邀请失败', 'Failed to load invites'));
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
  const issue = connectionBaseWarning(w.base, w.info);
  box.innerHTML = (issue ? '<p class="hint connection-base-warning">' + esc(issue) + tr(' 先换一个对方能打开的地址。', ' Switch to an address the guest can reach first.') + '</p>' : '')
    + '<div class="connection-link-row"><input id="connGuestUrl" readonly aria-label="' + esc(tr('邀请链接', 'Invite link')) + '"><button id="connGuestCopy">' + esc(tr('复制邀请链接', 'Copy Invite Link')) + '</button></div>'
    + (issue ? '' : '<div id="connGuestQr" class="connection-qr" aria-label="' + esc(tr('邀请二维码', 'Invite QR code')) + '"></div>');
  document.getElementById('connGuestUrl').value = w.inviteUrl;
  document.getElementById('connGuestCopy').onclick = async event => { await copyText(w.inviteUrl); event.target.textContent = tr('已复制', 'Copied'); };
  if (!issue) renderConnectionQrUrl('connGuestQr', w.inviteUrl);
}
function renderGuestInviteList(w) {
  const box = document.getElementById('connInviteList');
  if (!box) return;
  box.innerHTML = (w.invites || []).map(invite => {
    const room = ROOMS.find(r => r.id === invite.room);
    return '<div class="connection-invite"><span><b>' + esc((room || {}).title || invite.room) + '</b><small>'
      + esc(connectionInviteStatus(invite)) + tr(' · 创建于 ', ' · Created ') + new Date((invite.created || 0) * 1000).toLocaleString()
      + tr(' · 有效至 ', ' · Expires ') + new Date((invite.expires || 0) * 1000).toLocaleString() + '</small>'
      + (invite.guests || []).map(guest => '<small class="connection-guest">' + esc(guest.label) + ' · ' + esc(guest.device || tr('设备未知', 'Unknown device')) + (guest.online ? tr(' · 在线', ' · Online') : '') + ' <button data-guest-remove="' + esc(guest.id) + '">' + esc(tr('移除', 'Remove')) + '</button></small>').join('')
      + '</span>' + (invite.revoked ? '' : '<button data-invite-revoke="' + esc(invite.id) + '">' + esc(tr('撤销邀请', 'Revoke Invite')) + '</button>') + '</div>';
  }).join('') || '<p class="hint">' + esc(tr('还没有邀请。生成后会出现在这里。', 'No invites yet. Generated invites will appear here.')) + '</p>';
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
      w.target = await createWizardRoom(w, {
        project: (PROJECTS[0] || {}).id || '', title: (title && title.value.trim()) || tr('与朋友协作', 'Guest Collaboration'), participants: []
      });
      if (!wizardCurrent(w)) return;
      await pollRooms();
      if (!wizardCurrent(w)) return;
      const choice = document.getElementById('connGuestRoom');
      if (choice) {
        choice.add(new Option((ROOMS.find(room => room.id === w.target) || {}).title || w.target, w.target));
        choice.value = w.target;
        document.getElementById('connGuestNew').hidden = true;
      }
    }
    const days = Number(document.getElementById('connGuestDays')?.value || w.inviteExpiryDays || 7);
    if (!Number.isInteger(days) || days < 1 || days > 30) throw Error(tr('邀请有效期必须是 1 到 30 天的整数', 'Invite expiry must be a whole number between 1 and 30 days'));
    const [ok, data] = await post('/api/invites', {
      room: w.target, permissions: w.permissions, label: tr('游客邀请', 'Guest Invite'), expires_days: days, base: w.base
    });
    if (!ok) throw Error(data.error || tr('邀请生成失败', 'Failed to generate invite'));
    const inviteUrl = connectionGuestUrl(data.url);
    if (!inviteUrl) throw Error(tr('没有可用的分享入口，请检查网络设置。', 'No sharing endpoint. Check network settings.'));
    if (!wizardCurrent(w)) return;
    w.inviteUrl = inviteUrl;
    w.step = 2;
    renderConnectionWizard();
  } catch (error) {
    if (wizardCurrent(w)) wizardError(error.message);
  } finally {
    if (wizardCurrent(w)) setConnectionBusy(w, false);
  }
}
async function revokeGuestInvite(w, id) {
  if (!await connConfirm(tr('撤销后，这张邀请不能再兑换；已加入的游客不受影响。继续？', 'Once revoked, this invite link can no longer be redeemed. Guests who already joined are not affected. Continue?'), {title:tr('撤销邀请', 'Revoke Invite'),confirmText:tr('撤销邀请', 'Revoke Invite'),danger:true})) return;
  const [ok, data] = await post('/api/invites/revoke', {id});
  if (!ok) return wizardError(data.error || tr('撤销失败', 'Failed to revoke'));
  await loadGuestInvites(w);
}
async function removeGuest(w, id) {
  if (!await connConfirm(tr('移除后，这位游客会退出所有会话，密钥立即失效。继续？', 'This guest will be removed from all sessions and their key will be revoked immediately. Continue?'), {title:tr('移除游客', 'Remove Guest'),confirmText:tr('移除游客', 'Remove Guest'),danger:true})) return;
  const [ok, data] = await post('/api/guests/remove', {id});
  if (!ok) return wizardError(data.error || tr('移除失败', 'Failed to remove'));
  await loadGuestInvites(w);
}

export { generateConnection, renderGuestSetup, validConnectionBase };
