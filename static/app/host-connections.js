import { connConfirm, connectionBaseWarning, connectionGet, wizardCurrent, wizardError } from '../connections.js';
import { renderConnectionQrUrl } from './device-pairing.js';
import { captureConnectionForm, renderConnectionWizard, saveConnectionContact, setConnectionBusy } from './contacts.js';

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

export { generateConnection, renderGuestSetup, validConnectionBase };
