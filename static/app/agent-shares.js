// Desktop & Portable Web UI for cross-account Agent sharing, friends/directed invites,
// safe backend-proxied directed remote rooms, approvals, diff review, and audit.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const escHtml = value => (typeof window.esc === 'function'
    ? window.esc(value)
    : String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])));

  const fmtTime = ts => {
    if (!ts) return '';
    try {
      const n = Number(ts);
      const d = Number.isFinite(n) ? new Date(n > 1e12 ? n : n * 1000) : new Date(ts);
      return Number.isFinite(d.getTime()) ? d.toLocaleString() : '';
    } catch (_) { return ''; }
  };
  const shortId = id => (typeof id === 'string' && id ? id.slice(0, 8) : '');

  // ---- Local session & modal context guards (never expose session_ref or tokens in DOM/events/storage) ----
  let modalSeq = 0;
  let reqSeq = 0;
  let activeModalKind = '';
  let activeAbort = null;
  let activePollTimer = 0;
  let lastKnownGen = null;
  let lastKnownSignedIn = null;
  // In-memory only: opaque backend session refs (no credentials), cleared on account switch/sign-out.
  let recentDirectedSessions = [];
  let savedLocalRoomId = null;

  const cloudStatus = () => (typeof window.anyCloudAccount?.getStatus === 'function'
    ? window.anyCloudAccount.getStatus()
    : { enabled: false, signed_in: false, generation: 0, account_prefix: '', label: '' });

  const currentGen = () => (typeof window.anyCloudAccount?.getSessionGeneration === 'function'
    ? window.anyCloudAccount.getSessionGeneration()
    : 0);

  const currentSessionRef = () => (typeof window.anyCloudAccount?.getSessionRef === 'function'
    ? window.anyCloudAccount.getSessionRef()
    : '');

  const isModalVisible = () => Boolean(document.getElementById('modal')?.classList?.contains('show'));

  function cancelActiveWork() {
    if (activeAbort) {
      try { activeAbort.abort(); } catch (_) {}
      activeAbort = null;
    }
    if (activePollTimer) {
      clearInterval(activePollTimer);
      activePollTimer = 0;
    }
  }

  function newContext(kind, roomId = '', hostId = '') {
    cancelActiveWork();
    const mSeq = ++modalSeq;
    const rSeq = ++reqSeq;
    activeModalKind = kind;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    activeAbort = controller;
    return {
      kind,
      modalId: mSeq,
      reqId: rSeq,
      gen: currentGen(),
      sessionRef: currentSessionRef(),
      roomId: roomId || '',
      hostId: hostId || '',
      signal: controller ? controller.signal : undefined,
    };
  }

  function isCtxAlive(ctx, { checkModal = true, checkRoom = false } = {}) {
    if (!ctx) return false;
    if (ctx.modalId !== modalSeq) return false;
    if (ctx.gen !== currentGen()) return false;
    if (ctx.sessionRef !== currentSessionRef()) return false;
    if (checkModal && !isModalVisible()) return false;
    if (checkRoom && ctx.roomId && window.RID !== ctx.roomId) return false;
    return true;
  }

  async function ensureFreshSession() {
    if (typeof window.anyCloudAccount?.verifySession === 'function') {
      try { await window.anyCloudAccount.verifySession(); } catch (_) {}
    }
  }

  function isSessionLostError(res) {
    const code = String(res?.error_code || res?.error || '').toLowerCase();
    return code === 'session_changed' || code === 'signed_out' || code === 'account_required';
  }

  async function handleSessionLost(res) {
    cancelActiveWork();
    recentDirectedSessions = [];
    if (String(res?.error_code || res?.error || '').toLowerCase() === 'session_changed') {
      await ensureFreshSession();
    }
  }

  async function apiGet(url, ctx) {
    const sep = url.includes('?') ? '&' : '?';
    const ref = ctx ? ctx.sessionRef : currentSessionRef();
    const fullUrl = ref ? (url + sep + 'session_ref=' + encodeURIComponent(ref)) : url;
    try {
      const resp = await fetch(fullUrl, { cache: 'no-store', signal: ctx?.signal });
      const data = await resp.json().catch(() => ({}));
      if (ctx && !isCtxAlive(ctx)) return [false, { error: tr('页面或账号已变更', 'Page or account changed'), error_code: 'stale_context' }];
      if (isSessionLostError(data)) {
        await handleSessionLost(data);
        return [false, data];
      }
      return [resp.ok, data];
    } catch (err) {
      if (err?.name === 'AbortError') return [false, { aborted: true, error_code: 'aborted' }];
      return [false, { unconfirmed: true, error: tr('无法连接 AnY 后台，请检查应用是否运行后重试。', 'Unable to reach AnY backend. Ensure the app is running and retry.'), error_code: 'network_error' }];
    }
  }

  async function apiPost(url, payload, ctx) {
    const body = { ...(payload || {}) };
    const ref = ctx ? ctx.sessionRef : currentSessionRef();
    if (ref && body.session_ref === undefined) body.session_ref = ref;
    const [ok, data] = await window.post(url, body, ctx?.signal);
    if (ctx && !isCtxAlive(ctx)) return [false, { error: tr('页面或账号已变更', 'Page or account changed'), error_code: 'stale_context' }];
    if (isSessionLostError(data)) {
      await handleSessionLost(data);
    }
    return [ok, data];
  }

  function accountBadgeHtml() {
    const st = cloudStatus();
    if (!st.signed_in) {
      return '<span class="perm-pill is-warn">' + escHtml(tr('未登录', 'Signed out')) + '</span>';
    }
    const parts = [st.label || tr('AnY 账号', 'AnY Account')];
    if (st.account_prefix) parts.push('ID ' + st.account_prefix);
    return '<span class="perm-pill is-accent">' + escHtml(parts.join(' · ')) + '</span>';
  }

  function goToSignIn(returnFn) {
    cancelActiveWork();
    if (typeof window.pushModalBack === 'function' && typeof returnFn === 'function') {
      window.pushModalBack(returnFn);
    }
    if (typeof window.openAppSettings === 'function') window.openAppSettings('cloud');
  }

  function showSignedOutPrompt(title, description, returnFn) {
    const ctx = newContext('signed_out');
    window.showModal(
      '<div id="socialSignedOutModal">'
      + '<div class="connection-heading"><h3>' + escHtml(title) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p>' + escHtml(description) + '</p>'
      + '<p class="hint">' + escHtml(tr('登录后会自动回到当前入口。本机协作与离线模式无需登录。', 'After signing in you can return right here. Local collaboration needs no account.')) + '</p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '<button type="button" class="pri" id="socialGoLoginBtn">' + escHtml(tr('前往登录 AnY 账号', 'Sign in to AnY Account')) + '</button></div>'
      + '</div>'
    );
    const btn = document.getElementById('socialGoLoginBtn');
    if (btn) btn.onclick = () => { if (isCtxAlive(ctx)) goToSignIn(returnFn); };
  }

  function clearAccountModalsOnSwitch() {
    if (!activeModalKind) return;
    const prevKind = activeModalKind;
    cancelActiveWork();
    recentDirectedSessions = [];
    const el = document.getElementById('friendsModal')
      || document.getElementById('shareAgentModal')
      || document.getElementById('acceptShareModal')
      || document.getElementById('shareApprovalsModal')
      || document.getElementById('shareAuditModal')
      || document.getElementById('directedInviteModal')
      || document.getElementById('directedRoomModal')
      || document.getElementById('socialSignedOutModal');
    if (!el || !isModalVisible()) {
      activeModalKind = '';
      return;
    }
    // Immediately wipe any stale account content, copyable cards, inputs, and buttons.
    el.querySelectorAll('input, textarea').forEach(node => { node.value = ''; });
    el.querySelectorAll('button').forEach(btn => { if (!btn.hasAttribute('data-modal-close')) btn.disabled = true; });
    const st = cloudStatus();
    const banner = tr('登录账号已变更，已清空上一账号的数据。', 'Account changed; previous account data has been cleared.');
    if (!st.signed_in) {
      el.innerHTML = '<div class="connection-heading"><h3>' + escHtml(tr('账号已退出或切换', 'Signed Out or Switched')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
        + '<p role="status">' + escHtml(banner) + '</p>'
        + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
        + '<button type="button" class="pri" id="switchedLoginBtn">' + escHtml(tr('重新登录 AnY 账号', 'Sign In Again')) + '</button></div>';
      const btn = document.getElementById('switchedLoginBtn');
      if (btn) btn.onclick = () => goToSignIn(() => reopenKind(prevKind));
    } else {
      el.innerHTML = '<p class="hint" role="status">' + escHtml(banner + tr(' 正在按新账号重新加载…', ' Reloading for the active account…')) + '</p>';
      reopenKind(prevKind);
    }
  }

  function reopenKind(kind) {
    if (kind === 'friends') return openFriends();
    if (kind === 'share') return openShareWizard();
    if (kind === 'accept') return openAcceptShare();
    if (kind === 'approvals' || kind === 'audit') return openApprovals();
    return openFriends();
  }

  function friendlyInviteError(code, fallback) {
    const c = String(code || '').toLowerCase();
    const map = {
      account_mismatch: tr('当前登录的账号与邀请指定的受邀账号不一致。请在本机「设置 → 账号与同步」切换到受邀账号后再兑换。', 'Your signed-in account does not match the invited account. Switch to the invited account in Settings → Account & Sync on this computer, then redeem again.'),
      invite_invalid: tr('邀请码无效或未完整复制。请让邀请方在好友页确认邀请码（dinv_…），不要粘贴普通访客链接或共享卡。', 'Invite code is invalid or incomplete. Ask your friend for the full dinv_… invite code (not a guest link or share card).'),
      invite_expired: tr('该邀请码已过期。请让邀请方在它的电脑上重新生成新的定向邀请码。', 'This invite code has expired. Ask the inviter to create a new directed invite on their computer.'),
      invite_used: tr('该邀请码已使用过（每张定向邀请仅限使用一次）。若你刚兑换成功，请直接点下方「重新打开」；否则请让邀请方重新邀请。', 'This invite code has already been used (single use). If you just redeemed it, click Reopen below; otherwise ask the inviter for a new invite.'),
      invite_revoked: tr('该邀请已被邀请方撤销。请联系对方确认是否需要重新邀请。', 'This invite was revoked by the sender. Contact them if you still need access.'),
      host_offline: tr('无法自动连上邀请方主机。请让邀请方在它的电脑上打开 AnY，并确认「网络与访问」已启用官方云中继（仅本机、离线或纯自建地址不支持自动兑换）。', 'Could not reach the inviter\'s host automatically. Ask them to keep AnY running with Cloud Relay enabled under Network & Access (local-only, offline, or self-hosted-only hosts cannot use auto-redeem).'),
      ticket_invalid: tr('本次 60 秒验证凭证已超时或失效。请直接用原邀请码重试（若仍失败，请确认双方电脑系统时间准确）。', 'The 60-second verification ticket expired or became invalid. Retry with the original code (check system clocks if this persists).'),
      room_gone: tr('目标会话已不存在或已归档。请让邀请方检查该会话，或新建会话后重新邀请。', 'The target session no longer exists or is archived. Ask the inviter to check or create a new session.'),
      blocked: tr('对方账号已限制接收或互发邀请。', 'Invites are restricted between these accounts.'),
      rate_limited: tr('尝试次数过于频繁，请稍等一分钟后再试。', 'Too many attempts. Please wait a minute and retry.'),
      account_required: tr('定向邀请必须登录受邀者的 AnY 云账号后兑换。请先在本机登录账号。', 'You must sign in to the invited AnY account on this computer before redeeming.'),
      signed_out: tr('本机云账号已退出，请重新登录后再兑换。', 'Your cloud account signed out on this computer. Sign in again to redeem.'),
      session_changed: tr('兑换期间本机登录账号发生了切换，已中止操作。请确认当前账号后重试。', 'The signed-in account changed during redemption. Confirm the active account and retry.'),
      cloud_unavailable: tr('暂时无法连接 AnY 云服务，请检查网络或稍后重试。', 'Unable to reach AnY Cloud right now. Check your network and retry.'),
      access_revoked: tr('权限已被撤销，无法继续进入。', 'Access has been revoked.'),
      incompatible: tr('双方 AnY 版本不兼容，请双方更新至同一大版本后重试。', 'AnY versions may be incompatible. Update AnY on both computers and retry.'),
    };
    if (map[c]) return map[c];
    return fallback || tr('兑换失败，请核对邀请码、当前账号和双方网络后重试。', 'Redemption failed. Check the invite code, active account, and network on both computers.');
  }

  function friendlyFriendError(code, fallback) {
    const c = String(code || '').toLowerCase();
    const map = {
      user_not_found: tr('未找到该用户。请确认对方已在 AnY 设置过用户名（支持 bob、@bob 或完整账号 ID）。', 'User not found. Confirm they have an AnY handle (accepts bob, @bob, or full account ID).'),
      self_request: tr('不能添加自己为好友。', 'You cannot send a friend request to yourself.'),
      blocked: tr('受对方隐私设置或黑名单限制，无法发送好友申请。', 'Unable to send request due to privacy or block settings.'),
      request_not_found: tr('该好友申请不存在、已被撤回或已处理，请刷新列表。', 'This friend request no longer exists or has already been handled. Refresh the list.'),
      request_expired: tr('该好友申请已过期，请重新发送。', 'This friend request has expired. Please send a new one.'),
      rate_limited: tr('操作过于频繁，请稍后重试。', 'Too many requests. Please try again shortly.'),
      signed_out: tr('请先登录 AnY 云账号。', 'Please sign in to your AnY Cloud account first.'),
      session_changed: tr('账号已切换，已取消本次操作。', 'Account switched; action cancelled.'),
      cloud_unavailable: tr('暂时无法连接云服务，请检查网络后重试。', 'Unable to reach cloud service. Check network and retry.'),
    };
    return map[c] || fallback || tr('操作失败，请稍后重试。', 'Action failed. Please retry.');
  }

  function permSummary(perms) {
    const p = perms || {};
    const parts = [];
    if (p.read !== false) parts.push(tr('查看', 'Read'));
    if (p.post) parts.push(tr('发言', 'Post'));
    if (p.trigger) parts.push(tr('唤醒 AI', 'Trigger AI'));
    return parts.length ? parts.join(' / ') : tr('仅查看', 'Read only');
  }

  function roomListCandidates() {
    const rooms = Array.isArray(window.ROOMS) ? window.ROOMS : [];
    return rooms.filter(r => r && r.id && !r.archived);
  }

  function eligibleShareAgents() {
    // Capability-based check ONLY (never infer from contact grouping or display name).
    return (window.CONTACTS || []).filter(a =>
      a && a.enabled && a.kind !== 'user' && a.driver !== 'external' && a.http_protocol !== 'openai_chat'
      && ['claude', 'codex', 'acp', 'cli', 'bridge', 'http'].includes(a.driver)
    );
  }

  // ---- Share Wizard ----
  async function openShareWizard(prefillAgent = '', prefillTarget = '') {
    if (typeof window.showModal !== 'function') return;
    await ensureFreshSession();
    const st = cloudStatus();
    const ctx = newContext('share');
    const localAgents = eligibleShareAgents();

    window.showModal(
      '<div id="shareAgentModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('共享我的 AI 给好友', 'Share My AI with a Friend')) + (typeof helpTip === 'function' ? helpTip('agent-shares') : '') + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + ' ' + escHtml(st.signed_in
        ? tr('经云端确认后生成账号共享卡；本机沙箱运行，随时可撤权。', 'Cloud-confirmed account share card; runs locally in a sandbox, revocable anytime.')
        : tr('当前未登录，仅可创建本机离线卡（推荐登录后创建账号共享卡）。', 'Not signed in — only local offline cards can be created (sign in recommended).')) + '</p>'
      + '<p class="hint" id="shFriendLoadState" role="status">' + escHtml(st.signed_in ? tr('正在读取好友列表…', 'Loading friends…') : '') + '</p>'
      + '<label>' + escHtml(tr('要共享的本机 AI', 'Local AI to Share')) + '<select id="shAgent">'
      + (localAgents.map(a =>
        '<option value="' + escHtml(a.id) + '"' + (a.id === prefillAgent ? ' selected' : '') + '>'
        + escHtml(a.label || a.id) + ' (@' + escHtml(a.id) + ')</option>'
      ).join('') || '<option value="">' + escHtml(tr('暂无可共享的本机可执行 AI', 'No eligible local executable AI available')) + '</option>')
      + '</select></label>'
      + '<label>' + escHtml(tr('接收好友（用户名、@用户名或账号 ID）', 'Recipient Friend (handle, @handle, or account ID)')) + '<input id="shTarget" list="shFriendList" autocomplete="off" placeholder="' + escHtml(tr('例如：bob 或 @bob', 'e.g. bob or @bob')) + '" value="' + escHtml(prefillTarget) + '"><datalist id="shFriendList"></datalist></label>'
      + '<p class="hint" id="shTargetMeta"></p>'
      + '<label>' + escHtml(tr('开放范围与审批规则', 'Scope & Approval Rules')) + '<select id="shPreset">'
      + '<option value="qa_and_approve" selected>' + escHtml(tr('问答 + 按次审批读资料/出补丁（需我批准并审核外发）', 'Q&A + Approved Files & Patches (requires my approval & review)')) + '</option>'
      + '<option value="qa_only">' + escHtml(tr('仅纯会话问答（不读取本机文件）', 'Chat Q&A Only (no local file access)')) + '</option>'
      + '</select></label>'
      + '<div class="hc-two-col">'
      + '<div><label>' + escHtml(tr('有效期（天）', 'Valid For (days)')) + '<input id="shDays" type="number" min="1" max="30" value="7"></label></div>'
      + '<div><label>' + escHtml(tr('每日调用上限', 'Daily Limit')) + '<input id="shLimit" type="number" min="1" max="500" value="20"></label></div>'
      + '</div>'
      + '<label class="agent-check"><input type="checkbox" id="shHandoff"> ' + escHtml(tr('允许对方会话内其他 AI 自动转派（默认关闭）', 'Allow auto-handoff from other AIs (off by default)')) + '</label>'
      + '<div id="shResult" hidden><div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px"><label for="shCardJson" style="margin:0">' + escHtml(tr('共享卡（已确认，仅发给目标好友）', 'Share Card (confirmed — send only to recipient)')) + '</label><button type="button" id="shCopyCard">' + escHtml(tr('复制共享卡', 'Copy Share Card')) + '</button></div><textarea id="shCardJson" rows="2" readonly></textarea></div>'
      + '<p id="shStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="shApprovalsEntry">' + escHtml(tr('共享与审批中心', 'Sharing & Approvals')) + '</button>'
      + '<button type="button" id="shAcceptEntry">' + escHtml(tr('接收好友的共享卡…', 'Accept Friend\'s Share Card…')) + '</button>'
      + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '<button type="button" class="pri" id="shCreate"' + (localAgents.length ? '' : ' disabled') + '>' + escHtml(tr('生成共享卡', 'Create Share Card')) + '</button>'
      + '</div></div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });

    let friends = [];
    const targetInput = document.getElementById('shTarget');
    const targetMeta = document.getElementById('shTargetMeta');
    const selectedFriend = val => {
      const clean = String(val || '').trim().replace(/^@/, '').toLowerCase();
      return friends.find(f =>
        String(f.account_id || '').toLowerCase() === clean
        || (f.handle && String(f.handle).toLowerCase() === clean)
      ) || null;
    };
    const updateTargetMeta = () => {
      const f = selectedFriend(targetInput?.value);
      if (!targetMeta) return;
      targetMeta.textContent = f
        ? tr('已匹配好友：', 'Matched friend: ') + (f.display_name || f.handle) + (f.handle ? ' (@' + f.handle + ')' : '') + ' · ID ' + shortId(f.account_id)
        : '';
    };
    if (targetInput) targetInput.oninput = updateTargetMeta;

    if (st.signed_in) {
      const [fOk, fRes] = await apiGet('/api/social/friends', ctx);
      if (!isCtxAlive(ctx)) return;
      const loadState = document.getElementById('shFriendLoadState');
      if (fOk && Array.isArray(fRes.friends)) {
        friends = fRes.friends;
        const dl = document.getElementById('shFriendList');
        if (dl) {
          dl.innerHTML = friends.map(f =>
            '<option value="' + escHtml(f.handle || f.account_id) + '">'
            + escHtml((f.display_name || f.handle || shortId(f.account_id)) + (f.handle ? ' (@' + f.handle + ')' : '') + ' · ID ' + shortId(f.account_id))
            + '</option>'
          ).join('');
        }
        if (loadState) loadState.textContent = friends.length ? '' : tr('暂无好友，也可直接输入对方用户名或账号 ID。', 'No friends yet. You can still enter a handle or account ID.');
        updateTargetMeta();
      } else if (loadState && !fRes?.aborted) {
        loadState.textContent = tr('好友列表加载失败，仍可直接输入用户名或账号 ID。', 'Could not load friends. You can still type a handle or account ID.');
      }
    }

    document.getElementById('shAcceptEntry').onclick = () => openAcceptShare();
    document.getElementById('shApprovalsEntry').onclick = () => openApprovals();
    const resultBox = document.getElementById('shResult');
    const cardTa = document.getElementById('shCardJson');
    const copyBtn = document.getElementById('shCopyCard');
    const clearCard = () => {
      if (resultBox) resultBox.hidden = true;
      if (cardTa) cardTa.value = '';
      if (copyBtn) copyBtn.disabled = true;
    };
    if (copyBtn) copyBtn.disabled = true;

    const createBtn = document.getElementById('shCreate');
    createBtn.onclick = async () => {
      if (!isCtxAlive(ctx)) return;
      const stEl = document.getElementById('shStatus');
      const agent = document.getElementById('shAgent')?.value || '';
      const rawTarget = (document.getElementById('shTarget')?.value || '').trim();
      if (!agent || !rawTarget) {
        stEl.textContent = tr('请选择本机 AI 并填写好友用户名或账号 ID。', 'Select a local AI and enter your friend\'s handle or account ID.');
        return;
      }
      const matched = selectedFriend(rawTarget);
      const submitTarget = matched ? matched.account_id : rawTarget.replace(/^@/, '');
      // Always wipe any previously displayed card before submitting a new request.
      clearCard();
      createBtn.disabled = true;
      stEl.textContent = tr('正在向云端确认并生成共享卡…', 'Confirming with cloud and creating share card…');
      try {
        const [ok, res] = await apiPost('/api/shares/create', {
          agent_id: agent,
          target: submitTarget,
          preset: document.getElementById('shPreset')?.value || 'qa_and_approve',
          expires_days: Number(document.getElementById('shDays')?.value || 7),
          daily_limit: Number(document.getElementById('shLimit')?.value || 20),
          allow_handoff: !!document.getElementById('shHandoff')?.checked,
        }, ctx);
        if (!isCtxAlive(ctx)) return;
        const signedInNow = cloudStatus().signed_in;
        const cloudConfirmed = !signedInNow || Boolean(res?.share_card?.cloud_share_id);
        if (!ok || !res?.share_card || !cloudConfirmed) {
          clearCard();
          stEl.textContent = !ok
            ? (res?.error || tr('创建共享卡失败，云端未确认。请检查网络后重试。', 'Failed to create share card — cloud did not confirm. Check network and retry.'))
            : tr('云端尚未确认该共享卡，未生成可复制卡片。请稍后重试。', 'Cloud did not confirm this share card. No copyable card was generated. Please retry.');
          return;
        }
        const cardOwnerGen = ctx.gen;
        if (resultBox && cardTa) {
          resultBox.hidden = false;
          cardTa.value = JSON.stringify(res.share_card);
        }
        if (copyBtn) {
          copyBtn.disabled = false;
          copyBtn.onclick = async () => {
            if (!isCtxAlive(ctx) || currentGen() !== cardOwnerGen || !cardTa?.value) {
              copyBtn.disabled = true;
              return;
            }
            const copied = typeof window.copyText === 'function' ? await window.copyText(cardTa.value) : false;
            if (copyBtn.isConnected && isCtxAlive(ctx)) {
              copyBtn.textContent = copied ? tr('已复制', 'Copied') : tr('请手动复制', 'Copy manually');
              setTimeout(() => { if (copyBtn.isConnected) copyBtn.textContent = tr('复制共享卡', 'Copy Share Card'); }, 1800);
            }
          };
        }
        const kindLabel = res.share_card.local_only ? tr('本机离线卡', 'Local offline card') : tr('账号共享卡（云端已确认）', 'Account share card (cloud confirmed)');
        stEl.textContent = kindLabel + ' · ' + tr('已创建，编号：', 'Created, ID: ') + (res.share?.id || '');
      } finally {
        if (isCtxAlive(ctx) && createBtn.isConnected) createBtn.disabled = !localAgents.length;
      }
    };
  }

  // ---- Accept Share Card ----
  async function openAcceptShare() {
    if (typeof window.showModal !== 'function') return;
    await ensureFreshSession();
    const st = cloudStatus();
    const capturedRoomId = window.RID || '';
    const ctx = newContext('accept', capturedRoomId);
    window.showModal(
      '<div id="acceptShareModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('接收好友的 AI 共享卡', 'Accept Friend\'s AI Share Card')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + ' ' + escHtml(tr('此处仅用于粘贴 AI 共享卡 JSON（ashare_…）。定向会话邀请码（dinv_…）请到「好友与邀请」输入。', 'Paste an AI Share Card JSON (ashare_…) here. For directed room invite codes (dinv_…), use Friends & Invites.')) + '</p>'
      + (st.signed_in ? '' : '<p class="hint">' + escHtml(tr('未登录时仅可接收明确标记的离线卡。接收好友账号卡请先登录。', 'Signed out: only local offline cards can be accepted. Sign in first for account share cards.')) + '</p>')
      + '<label>' + escHtml(tr('共享卡 JSON', 'Share Card JSON')) + '<textarea id="accCardInput" rows="5" placeholder=\'{"id":"ashare_...","token":"...","owner_route_url":"..."}\'></textarea></label>'
      + '<label class="agent-check"><input type="checkbox" id="accJoinCurrent"' + (capturedRoomId ? ' checked' : ' disabled') + '> ' + escHtml(tr('接收后立即加入当前会话', 'Add to current session immediately')) + (capturedRoomId ? ' (' + escHtml(window.S?.title || capturedRoomId) + ')' : '') + '</label>'
      + '<p id="accStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + (st.signed_in ? '' : '<button type="button" id="accGoLogin">' + escHtml(tr('前往登录', 'Sign In')) + '</button>')
      + '<button type="button" data-modal-close>' + escHtml(tr('取消', 'Cancel')) + '</button>'
      + '<button type="button" class="pri" id="accSubmit">' + escHtml(tr('确认接收', 'Accept Share')) + '</button></div>'
      + '</div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });
    const loginBtn = document.getElementById('accGoLogin');
    if (loginBtn) loginBtn.onclick = () => goToSignIn(() => openAcceptShare());
    const subBtn = document.getElementById('accSubmit');
    subBtn.onclick = async () => {
      if (!isCtxAlive(ctx)) return;
      const stEl = document.getElementById('accStatus');
      const raw = (document.getElementById('accCardInput')?.value || '').trim();
      if (raw.startsWith('dinv_')) {
        stEl.textContent = tr('这是定向会话邀请码（dinv_…），请点「好友与邀请」中的「输入邀请码」兑换。', 'This is a directed room invite code (dinv_…). Redeem it in Friends & Invites instead.');
        return;
      }
      let card;
      try { card = JSON.parse(raw); }
      catch (_) { stEl.textContent = tr('共享卡 JSON 格式无效，请完整复制后再粘贴。', 'Invalid share card JSON. Copy and paste the full payload.'); return; }
      const joinCurrent = !!document.getElementById('accJoinCurrent')?.checked && Boolean(capturedRoomId);
      subBtn.disabled = true;
      stEl.textContent = tr('正在校验并接收共享卡…', 'Verifying and accepting share card…');
      try {
        const [ok, res] = await apiPost('/api/shares/accept', {
          share_card: card,
          room_id: joinCurrent ? capturedRoomId : '',
        }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!ok) {
          stEl.textContent = res?.error || tr('接收失败，请核对共享卡归属账号和有效状态。', 'Failed to accept share card. Check the recipient account and validity.');
          return;
        }
        const input = document.getElementById('accCardInput');
        if (input) input.value = '';
        stEl.textContent = tr('已接收并注册共享 AI：@', 'Accepted and registered shared AI: @') + (res.contact_id || '');
        if (typeof window.refreshContacts === 'function') await window.refreshContacts();
        if (joinCurrent && capturedRoomId === window.RID && typeof window.loadState === 'function') await window.loadState();
      } finally {
        if (isCtxAlive(ctx) && subBtn.isConnected) subBtn.disabled = false;
      }
    };
  }

  // ---- Approvals, Issued/Received & Audit ----
  async function openApprovals() {
    if (typeof window.showModal !== 'function') return;
    await ensureFreshSession();
    const ctx = newContext('approvals');
    window.showModal(
      '<div id="shareApprovalsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享与审批中心', 'Cross-Account Sharing & Approvals')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint" role="status">' + accountBadgeHtml() + ' ' + escHtml(tr('正在读取共享与审批状态…', 'Loading sharing & approval status…')) + '</p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      + '</div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });

    const [ok, data] = await apiGet('/api/shares', ctx);
    if (!isCtxAlive(ctx)) return;
    if (!ok) {
      if (data?.aborted) return;
      window.showModal(
        '<div id="shareApprovalsModal">'
        + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享与审批中心', 'Cross-Account Sharing & Approvals')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
        + '<p class="ext-error" role="alert">' + escHtml(data?.error || tr('无法读取共享状态，请检查网络或登录后重试。', 'Unable to load sharing status.')) + '</p>'
        + '<div class="btns"><button type="button" id="apRetryBtn" class="pri">' + escHtml(tr('重试', 'Retry')) + '</button>'
        + (cloudStatus().signed_in ? '' : '<button type="button" id="apLoginBtn">' + escHtml(tr('前往登录', 'Sign In')) + '</button>')
        + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div></div>'
      );
      document.getElementById('apRetryBtn').onclick = () => openApprovals();
      const loginBtn = document.getElementById('apLoginBtn');
      if (loginBtn) loginBtn.onclick = () => goToSignIn(() => openApprovals());
      return;
    }
    const approvals = Array.isArray(data.approvals) ? data.approvals : [];
    const issued = Array.isArray(data.issued) ? data.issued : [];
    const received = Array.isArray(data.received) ? data.received : [];

    const shareStateLabel = s => {
      if (s.revoked) return s.cloud_unconfirmed ? tr('本机已撤销（云端未确认）', 'Revoked locally (cloud unconfirmed)') : tr('已撤销', 'Revoked');
      if (s.expired) return tr('已过期', 'Expired');
      const cardType = s.local_only ? tr('离线卡', 'Offline card') : tr('账号卡', 'Account card');
      return cardType + ' · ' + tr('生效至 ', 'Valid until ') + fmtTime(s.expires_at);
    };

    const renderApprovalCard = t => {
      if (t.state === 'pending_approval') {
        const stageLabel = t.stage === 'propose_patch'
          ? tr('申请执行 · 生成可审核补丁', 'Execution Request · Propose Reviewable Patch')
          : tr('申请读取 · 读取指定资料', 'Read Request · Read Selected Files');
        return '<div class="share-card-item">'
          + '<div class="share-card-head"><b>' + escHtml(stageLabel) + '</b><span class="perm-pill is-warn">' + escHtml(tr('待审批', 'Pending Approval')) + '</span></div>'
          + '<p class="hint">' + escHtml(tr('申请人：', 'Caller: ')) + escHtml(t.caller_label || t.caller_account)
          + ' · ' + escHtml(tr('来源会话：', 'Room: ')) + escHtml(t.room_title || t.room_id)
          + ' → @' + escHtml(t.agent_id) + '</p>'
          + '<pre class="message-text">' + escHtml(t.prompt || '') + '</pre>'
          + '<label>' + escHtml(tr('本次允许读取的本机路径', 'Allowed Local Paths')) + '<textarea data-app-paths="' + escHtml(t.id) + '" rows="2" placeholder="' + escHtml(tr('每行一条（自动排除 .env / .git）', 'One per line (.env / .git excluded)')) + '"></textarea></label>'
          + '<div class="btns" style="justify-content:flex-start">'
          + '<button type="button" class="pri" data-app-allow="' + escHtml(t.id) + '">' + escHtml(tr('批准并在沙箱运行', 'Approve & Run in Sandbox')) + '</button>'
          + '<button type="button" data-app-deny="' + escHtml(t.id) + '">' + escHtml(tr('拒绝此次', 'Deny Once')) + '</button>'
          + '<button type="button" class="danger" data-share-revoke="' + escHtml(t.share_id) + '">' + escHtml(tr('撤销对方全部共享', 'Revoke All Access')) + '</button>'
          + '</div></div>';
      }
      if (t.state === 'pending_review') {
        const res = t.result || {};
        const leaks = res.leak_warnings || [];
        const patches = res.patches || [];
        const leakBanner = leaks.length
          ? '<p class="share-leak-warn">' + escHtml(tr('⚠ 敏感内容扫描提示：', '⚠ Sensitive content warning: ')) + leaks.map(l => escHtml(l.label + '(' + l.snippet + ')')).join(tr('、', ', ')) + '</p>'
          : '<p class="hint">' + escHtml(tr('✓ 敏感扫描通过：未发现常见密钥或本机绝对路径。', '✓ Leak scan passed: no common secrets or local absolute paths detected.')) + '</p>';
        const patchHtml = patches.map(p =>
          '<label class="agent-check"><input type="checkbox" data-deliv-file="' + escHtml(t.id) + '" value="' + escHtml(p.path) + '" checked>'
          + escHtml(p.path) + ' (+' + Number(p.added || 0) + '/-' + Number(p.removed || 0) + ')</label>'
          + '<pre class="message-text">' + escHtml(p.diff || '') + '</pre>'
        ).join('');
        return '<div class="share-card-item">'
          + '<div class="share-card-head"><b>' + escHtml(tr('审核外发内容 · 发给 ', 'Review Outbound Content · To ')) + escHtml(t.caller_label || t.caller_account) + '</b><span class="perm-pill is-accent">' + escHtml(tr('待审核外发', 'Pending Review')) + '</span></div>'
          + leakBanner
          + (res.text ? '<details open><summary>' + escHtml(tr('将发送的文字说明', 'Summary to Send')) + '</summary><pre class="message-text">' + escHtml(res.text) + '</pre></details>' : '')
          + patchHtml
          + '<div class="btns" style="justify-content:flex-start">'
          + '<button type="button" class="pri" data-deliv-ok="' + escHtml(t.id) + '">' + escHtml(tr('确认发给对方', 'Confirm & Send')) + '</button>'
          + '<button type="button" class="danger" data-deliv-drop="' + escHtml(t.id) + '">' + escHtml(tr('丢弃结果', 'Discard Output')) + '</button>'
          + '</div></div>';
      }
      return '<div class="share-card-item"><b>' + escHtml(t.id) + '</b> · ' + escHtml(t.state) + '</div>';
    };

    const renderIssued = s =>
      '<div class="agent-room-row"><span><b>' + escHtml(s.agent_label || s.agent_id) + ' → ' + escHtml(s.grantee_label || s.grantee_account) + '</b>'
      + '<small>' + escHtml(s.preset_label || s.preset) + tr(' · 今日 ', ' · Today ') + Number(s.today_used || 0) + '/' + Number(s.daily_limit || 20)
      + ' · ' + escHtml(shareStateLabel(s)) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" class="danger" data-share-revoke="' + escHtml(s.id) + '">' + escHtml(tr('立即撤权', 'Revoke Now')) + '</button>')
      + '</div>';

    const renderReceived = s =>
      '<div class="agent-room-row"><span><b>' + escHtml(s.display_label || s.agent_label) + '</b>'
      + '<small>' + escHtml(tr('提供者：', 'Provider: ')) + escHtml(s.owner_label || s.owner_account) + ' · @' + escHtml(s.contact_id || '') + ' · '
      + escHtml(shareStateLabel(s)) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" data-share-revoke="' + escHtml(s.id) + '">' + escHtml(tr('断开共享', 'Disconnect')) + '</button>')
      + '</div>';

    window.showModal(
      '<div id="shareApprovalsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享与审批中心', 'Cross-Account Sharing & Approvals')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + ' ' + escHtml(tr('分别管理「共享给好友」「接收好友的 AI」「审批对方请求」。', 'Manage outgoing shares, received AIs, and incoming approval requests separately.')) + '</p>'
      + '<div class="btns" style="justify-content:flex-start;margin-bottom:10px">'
      + '<button type="button" class="pri" id="apNewShare">' + escHtml(tr('把我的 AI 共享给好友', 'Share My AI')) + '</button>'
      + '<button type="button" id="apAcceptShare">' + escHtml(tr('接收好友的 AI', 'Accept Friend\'s AI')) + '</button>'
      + '<button type="button" id="apFriends">' + escHtml(tr('好友与邀请', 'Friends & Invites')) + '</button>'
      + '<button type="button" id="apAudit">' + escHtml(tr('审计日志', 'Audit Log')) + '</button>'
      + '<button type="button" id="apRefresh">' + escHtml(tr('刷新', 'Refresh')) + '</button>'
      + '</div>'
      + '<h4>' + escHtml(tr('审批对方的请求（' + approvals.length + '）', 'Pending Approvals / Reviews (' + approvals.length + ')')) + '</h4>'
      + (approvals.length ? approvals.map(renderApprovalCard).join('') : '<p class="hint">' + escHtml(tr('当前没有待处理的审批或待审核外发结果。', 'No pending approvals or patch reviews.')) + '</p>')
      + '<h4>' + escHtml(tr('我共享出去的 AI（' + issued.length + '）', 'AIs I Shared (' + issued.length + ')')) + '</h4>'
      + (issued.length ? issued.map(renderIssued).join('') : '<p class="hint">' + escHtml(tr('尚未向好友共享任何本机 AI。', 'You haven\'t shared any local AIs yet.')) + '</p>')
      + '<h4>' + escHtml(tr('我收到的共享 AI（' + received.length + '）', 'Shared AIs Received (' + received.length + ')')) + '</h4>'
      + (received.length ? received.map(renderReceived).join('') : '<p class="hint">' + escHtml(tr('尚未接收好友共享的 AI。', 'No shared AIs received yet.')) + '</p>')
      + '<p id="apStatus" class="hint" role="status"></p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      + '</div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });

    const statusEl = document.getElementById('apStatus');
    document.getElementById('apNewShare').onclick = () => openShareWizard();
    document.getElementById('apAcceptShare').onclick = () => openAcceptShare();
    document.getElementById('apFriends').onclick = () => openFriends();
    document.getElementById('apRefresh').onclick = () => openApprovals();
    document.getElementById('apAudit').onclick = () => openAuditLog();

    document.querySelectorAll('[data-app-allow]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.appAllow;
        const rawPaths = (document.querySelector('[data-app-paths="' + tid + '"]')?.value || '')
          .split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        const okC = await window.uiConfirm(
          tr('确认批准此次请求并在本机沙箱运行？' + (rawPaths.length ? '\n将允许读取以下路径：\n' + rawPaths.join('\n') : '\n未填写额外路径。'),
            'Approve and run this request in the local sandbox?' + (rawPaths.length ? '\nAllowed paths:\n' + rawPaths.join('\n') : '')),
          { title: tr('批准沙箱执行', 'Approve Sandbox Run'), confirmText: tr('批准运行', 'Approve & Run') }
        );
        if (!okC || !isCtxAlive(ctx)) return;
        btn.disabled = true;
        const [aOk, res] = await apiPost('/api/shares/approve', { id: tid, allow: true, approved_paths: rawPaths }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!aOk) {
          btn.disabled = false;
          statusEl.textContent = res?.error || tr('批准失败，未自动重试。', 'Approval failed. Not retried automatically.');
          return;
        }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-app-deny]').forEach(btn => {
      btn.onclick = async () => {
        const okC = await window.uiConfirm(tr('确认拒绝此次请求？对方不会获得任何本机资料。', 'Decline this request? No local data will be shared.'), { title: tr('拒绝请求', 'Deny Request'), confirmText: tr('确认拒绝', 'Deny') });
        if (!okC || !isCtxAlive(ctx)) return;
        btn.disabled = true;
        const [aOk, res] = await apiPost('/api/shares/approve', { id: btn.dataset.appDeny, allow: false }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!aOk) { btn.disabled = false; statusEl.textContent = res?.error || tr('操作失败', 'Action failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-ok]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.delivOk;
        const files = [...document.querySelectorAll('[data-deliv-file="' + tid + '"]:checked')].map(i => i.value);
        const okC = await window.uiConfirm(tr('确认将当前展示的文字与已勾选的 ' + files.length + ' 个补丁发送给对方？', 'Send the summary and ' + files.length + ' selected patch(es) to the caller?'), { title: tr('放行外发结果', 'Confirm Delivery'), confirmText: tr('确认发送', 'Send') });
        if (!okC || !isCtxAlive(ctx)) return;
        btn.disabled = true;
        const [dOk, res] = await apiPost('/api/shares/deliver', { id: tid, deliver: true, selected_files: files, include_text: true }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!dOk) { btn.disabled = false; statusEl.textContent = res?.error || tr('发送失败，未自动重试。', 'Delivery failed. Not retried automatically.'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-drop]').forEach(btn => {
      btn.onclick = async () => {
        const okC = await window.uiConfirm(tr('确认丢弃此结果？内容不会发给对方。', 'Discard this output? Nothing will be sent.'), { title: tr('丢弃结果', 'Discard Output'), confirmText: tr('丢弃', 'Discard'), danger: true });
        if (!okC || !isCtxAlive(ctx)) return;
        btn.disabled = true;
        const [dOk, res] = await apiPost('/api/shares/deliver', { id: btn.dataset.delivDrop, deliver: false }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!dOk) { btn.disabled = false; statusEl.textContent = res?.error || tr('操作失败', 'Action failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-share-revoke]').forEach(btn => {
      btn.onclick = async () => {
        const okC = await window.uiConfirm(tr('确认立即撤销此共享授权？正在运行的任务会停止且结果丢弃。', 'Revoke this share immediately? Running tasks will stop and results will be discarded.'), { title: tr('撤销共享授权', 'Revoke Share'), confirmText: tr('立即撤权', 'Revoke'), danger: true });
        if (!okC || !isCtxAlive(ctx)) return;
        btn.disabled = true;
        const [rOk, res] = await apiPost('/api/shares/revoke', { id: btn.dataset.shareRevoke }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!rOk) {
          btn.disabled = false;
          if (res?.cloud_unconfirmed) {
            statusEl.textContent = tr('本机已撤销，云端尚未确认。请稍后点击刷新或重试撤销。', 'Revoked locally; cloud has not confirmed yet. Retry when online.');
          } else {
            statusEl.textContent = res?.error || tr('撤权失败', 'Revoke failed');
          }
          return;
        }
        if (typeof window.refreshContacts === 'function') await window.refreshContacts();
        if (isCtxAlive(ctx)) openApprovals();
      };
    });
  }

  async function openAuditLog() {
    const ctx = newContext('audit');
    window.showModal(
      '<div id="shareAuditModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享审计日志', 'Agent Sharing Audit Log')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint" role="status">' + accountBadgeHtml() + ' ' + escHtml(tr('正在加载审计记录…', 'Loading audit log…')) + '</p>'
      + '</div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });
    const [aOk, aRes] = await apiGet('/api/shares/audit?limit=30', ctx);
    if (!isCtxAlive(ctx)) return;
    if (aRes?.aborted) return;
    const rows = (aOk && Array.isArray(aRes.items)) ? aRes.items : [];
    window.showModal(
      '<div id="shareAuditModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享审计日志', 'Agent Sharing Audit Log')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + '</p>'
      + (!aOk
        ? '<p class="ext-error" role="alert">' + escHtml(aRes?.error || tr('读取审计日志失败', 'Failed to load audit log')) + '</p>'
        : rows.length
          ? '<pre class="message-text">' + escHtml(rows.map(r => `[${r.time || ''}] ${r.event} · share=${r.share_id || ''} task=${r.task_id || ''}`).join('\n')) + '</pre>'
          : '<p class="hint">' + escHtml(tr('当前账号暂无审计记录。', 'No audit entries for this account yet.')) + '</p>')
      + '<div class="btns"><button type="button" id="audBack">' + escHtml(tr('返回审批中心', 'Back to Approvals')) + '</button><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      + '</div>'
    );
    document.getElementById('audBack').onclick = () => openApprovals();
  }

  // ---- Directed Invite Creation Dialog (shows target, room picker, perms, expiry) ----
  async function openCreateDirectedInvite(friend, presetRoomId = '') {
    if (!friend || !friend.account_id) return;
    const rooms = roomListCandidates();
    const initialRoom = rooms.some(r => r.id === presetRoomId)
      ? presetRoomId
      : (rooms.some(r => r.id === window.RID) ? window.RID : (rooms[0]?.id || ''));
    const ctx = newContext('invite', initialRoom);

    window.showModal(
      '<div id="directedInviteModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('生成定向会话邀请', 'Create Directed Room Invite')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + '</p>'
      + '<div class="share-card-item">'
      + '<div><b>' + escHtml(tr('受邀好友：', 'Invitee: ')) + escHtml(friend.display_name || friend.handle || shortId(friend.account_id)) + '</b></div>'
      + '<small>' + escHtml([friend.handle ? '@' + friend.handle : '', 'ID ' + shortId(friend.account_id)].filter(Boolean).join(' · ')) + '</small>'
      + '</div>'
      + (rooms.length
        ? '<label>' + escHtml(tr('邀请进入哪个会话', 'Session to Invite Into')) + '<select id="dinvRoom">'
          + rooms.map(r => '<option value="' + escHtml(r.id) + '"' + (r.id === initialRoom ? ' selected' : '') + '>' + escHtml(r.title || r.id) + '</option>').join('')
          + '</select></label>'
        : '<p class="ext-error">' + escHtml(tr('当前没有可邀请的会话，请先创建一个会话。', 'No active session available. Create a session first.')) + '</p>'
          + '<button type="button" id="dinvCreateRoom">' + escHtml(tr('先新建一个会话', 'Create New Session')) + '</button>')
      + '<div class="perm-grid">'
      + '<label><input type="checkbox" id="dinvPermRead" checked disabled> ' + escHtml(tr('查看消息', 'Read messages')) + '</label>'
      + '<label><input type="checkbox" id="dinvPermPost" checked> ' + escHtml(tr('允许发言', 'Allow posting')) + '</label>'
      + '<label><input type="checkbox" id="dinvPermTrigger"> ' + escHtml(tr('允许唤醒 AI（默认关闭）', 'Allow triggering AI (off by default)')) + '</label>'
      + '</div>'
      + '<label>' + escHtml(tr('有效期（天，单次使用）', 'Expires in (days, single use)')) + '<input id="dinvDays" type="number" min="1" max="30" value="7"></label>'
      + '<p class="hint">' + escHtml(tr('提示：请让对方登录上述受邀账号兑换；本机需保持 AnY 在线并开启云中继。', 'Tip: Ask your friend to sign in to the invited account to redeem. Keep AnY running with Cloud Relay enabled on this computer.')) + '</p>'
      + '<div id="dinvResult" hidden><label>' + escHtml(tr('定向邀请码（仅限对方受邀账号使用一次）', 'Directed Invite Code (single use for target account)')) + '</label>'
      + '<div class="hc-input-inline"><input id="dinvCodeOut" readonly><button type="button" id="dinvCopyCode">' + escHtml(tr('复制邀请码', 'Copy Code')) + '</button></div></div>'
      + '<p id="dinvStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="dinvBack">' + escHtml(tr('返回好友', 'Back to Friends')) + '</button>'
      + '<button type="button" class="pri" id="dinvSubmit"' + (rooms.length ? '' : ' disabled') + '>' + escHtml(tr('生成邀请码', 'Generate Invite Code')) + '</button>'
      + '</div></div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });
    document.getElementById('dinvBack').onclick = () => openFriends();
    const createRoomBtn = document.getElementById('dinvCreateRoom');
    if (createRoomBtn) createRoomBtn.onclick = () => { window.hideModal?.(); window.openNew?.(false); };

    const submitBtn = document.getElementById('dinvSubmit');
    const copyBtn = document.getElementById('dinvCopyCode');
    const codeOut = document.getElementById('dinvCodeOut');
    const resBox = document.getElementById('dinvResult');
    if (copyBtn) copyBtn.disabled = true;

    submitBtn.onclick = async () => {
      if (!isCtxAlive(ctx)) return;
      const roomSel = document.getElementById('dinvRoom');
      const targetRoomId = roomSel ? roomSel.value : '';
      if (!targetRoomId) return;
      // Lock context roomId so any background navigation cannot retarget the invite.
      ctx.roomId = targetRoomId;
      const stEl = document.getElementById('dinvStatus');
      submitBtn.disabled = true;
      if (resBox) resBox.hidden = true;
      if (codeOut) codeOut.value = '';
      if (copyBtn) copyBtn.disabled = true;
      stEl.textContent = tr('正在生成定向邀请码…', 'Generating directed invite code…');
      try {
        const [iOk, iRes] = await apiPost('/api/social/invites/create', {
          room: targetRoomId,
          target: friend.account_id,
          label: friend.display_name || friend.handle || '',
          permissions: {
            read: true,
            post: !!document.getElementById('dinvPermPost')?.checked,
            trigger: !!document.getElementById('dinvPermTrigger')?.checked,
          },
          expires_days: Number(document.getElementById('dinvDays')?.value || 7),
        }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!iOk || !iRes?.code) {
          stEl.textContent = iRes?.error || friendlyInviteError(iRes?.error_code, tr('生成邀请失败', 'Failed to create invite'));
          return;
        }
        if (resBox && codeOut) {
          resBox.hidden = false;
          codeOut.value = iRes.code;
        }
        if (copyBtn) {
          copyBtn.disabled = false;
          copyBtn.onclick = async () => {
            if (!isCtxAlive(ctx) || !codeOut?.value) { copyBtn.disabled = true; return; }
            const ok = typeof window.copyText === 'function' ? await window.copyText(codeOut.value) : false;
            if (copyBtn.isConnected && isCtxAlive(ctx)) {
              copyBtn.textContent = ok ? tr('已复制', 'Copied') : tr('请手动复制', 'Copy manually');
              setTimeout(() => { if (copyBtn.isConnected) copyBtn.textContent = tr('复制邀请码', 'Copy Code'); }, 1800);
            }
          };
        }
        stEl.textContent = tr('已生成！把邀请码发给对方，并提醒对方登录受邀账号、你这边保持 AnY 在线。', 'Generated! Share the code with your friend and keep AnY online.');
      } finally {
        if (isCtxAlive(ctx) && submitBtn.isConnected) submitBtn.disabled = !rooms.length;
      }
    };
  }

  // ---- Safe Backend-Proxied Directed Remote Room Viewer ----
  async function openDirectedRoom(sessionInfo, { fallbackSessionId = '' } = {}) {
    await ensureFreshSession();
    const sid = String(sessionInfo?.id || fallbackSessionId || '').trim();
    if (!sid) return;
    if (savedLocalRoomId === null && window.RID) savedLocalRoomId = window.RID;
    const ctx = newContext('directed_room', sessionInfo?.room_id || '', sessionInfo?.origin_host || '');

    let selfContactId = sessionInfo?.contact_id || '';
    const paintShell = (meta, errorText = '', messages = [], canReopen = false) => {
      const perms = meta?.permissions || {};
      const canPost = Boolean(perms.post) && !errorText;
      const canTrigger = Boolean(perms.trigger);
      const roleDesc = perms.post
        ? (canTrigger ? tr('可发言 · 可唤醒 AI', 'Can post · Can trigger AI') : tr('可发言 · 不可唤醒 AI', 'Can post · No AI trigger'))
        : tr('只读成员（不能发言）', 'Read-only (cannot post)');
      const hostLabel = meta?.origin_host || tr('远端主机', 'Remote host');
      const identityLabel = [
        meta?.contact_label || tr('受邀身份', 'Invited member'),
        meta?.account_prefix ? 'ID ' + meta.account_prefix : '',
      ].filter(Boolean).join(' · ');

      window.showModal(
        '<div id="directedRoomModal">'
        + '<div class="connection-heading"><h3>' + escHtml(meta?.room_title || tr('远端受邀会话', 'Invited Remote Session')) + '</h3><button type="button" id="drCloseBtn" aria-label="' + escHtml(tr('返回本机', 'Back to Local')) + '">×</button></div>'
        + '<div class="share-card-item" style="margin-bottom:10px">'
        + '<div><b>' + escHtml(tr('远端主机：', 'Remote Host: ')) + escHtml(hostLabel) + '</b></div>'
        + '<small>' + escHtml(tr('加入身份：', 'Joined as: ')) + escHtml(identityLabel) + ' · ' + escHtml(tr('权限：', 'Permissions: ')) + escHtml(roleDesc) + '</small>'
        + '</div>'
        + (errorText
          ? '<p class="ext-error" role="alert">' + escHtml(errorText) + '</p>'
            + (canReopen ? '<button type="button" class="pri" id="drReopenBtn">' + escHtml(tr('重新打开', 'Reopen')) + '</button>' : '')
          : '')
        + '<div id="drMessages" class="directed-room-feed" role="log" aria-live="polite">'
        + (messages.length
          ? messages.map(m => {
            const speaker = (selfContactId && m.speaker === selfContactId)
              ? tr('你', 'You')
              : (m.speaker === '你' ? tr('房主', 'Host') : (m.speaker || ''));
            return '<div class="share-card-item"><b>' + escHtml(speaker) + '</b> <small>' + escHtml(m.time || '') + '</small>'
              + '<div style="white-space:pre-wrap;margin-top:4px">' + escHtml(m.text || '') + '</div></div>';
          }).join('')
          : (!errorText ? '<p class="hint">' + escHtml(tr('暂无消息。', 'No messages yet.')) + '</p>' : ''))
        + '</div>'
        + '<div class="hc-input-inline" style="margin-top:10px">'
        + '<input id="drComposer" placeholder="' + escHtml(canPost ? (canTrigger ? tr('向远端会话发言…', 'Post to remote session…') : tr('仅可发言，不会唤醒远端 AI…', 'Post only (will not trigger AI)…')) : tr('当前为只读权限，不能发言', 'Read-only — posting disabled')) + '"' + (canPost ? '' : ' disabled') + '>'
        + '<button type="button" class="pri" id="drSendBtn"' + (canPost ? '' : ' disabled') + '>' + escHtml(tr('发送', 'Send')) + '</button>'
        + '</div>'
        + '<p id="drStatus" class="hint" role="status"></p>'
        + '<div class="btns">'
        + '<button type="button" id="drRefreshBtn">' + escHtml(tr('刷新消息', 'Refresh')) + '</button>'
        + '<button type="button" id="drLeaveBtn" class="danger">' + escHtml(tr('退出该远端会话', 'Leave Remote Session')) + '</button>'
        + '<button type="button" id="drBackLocalBtn" class="pri">' + escHtml(tr('返回本机原会话', 'Return to Local Session')) + '</button>'
        + '</div></div>'
      );

      const backLocal = () => {
        cancelActiveWork();
        activeModalKind = '';
        const prevRoom = savedLocalRoomId;
        savedLocalRoomId = null;
        const mEl = document.getElementById('directedRoomModal');
        if (mEl) mEl.remove();
        window.hideModal?.();
        if (prevRoom && window.RID !== prevRoom && typeof window.switchRoom === 'function') {
          window.switchRoom(prevRoom, true);
        }
      };
      document.getElementById('drCloseBtn').onclick = backLocal;
      document.getElementById('drBackLocalBtn').onclick = backLocal;
      const reopenBtn = document.getElementById('drReopenBtn');
      if (reopenBtn) reopenBtn.onclick = () => openDirectedRoom(meta, { fallbackSessionId: sid });
      document.getElementById('drRefreshBtn').onclick = () => void fetchMsgs(meta);
      document.getElementById('drLeaveBtn').onclick = async () => {
        const okC = await window.uiConfirm(tr('退出后本机会清理这次远端访问引用（不会影响原主机上的消息）。继续？', 'Leave this remote session and clear the temporary local reference?'), { title: tr('退出远端会话', 'Leave Remote Session'), confirmText: tr('退出', 'Leave'), danger: true });
        if (!okC || !isCtxAlive(ctx)) return;
        await apiPost('/api/social/invites/sessions/' + encodeURIComponent(sid) + '/leave', {}, ctx);
        recentDirectedSessions = recentDirectedSessions.filter(s => s.id !== sid);
        backLocal();
      };
      const sendBtn = document.getElementById('drSendBtn');
      const input = document.getElementById('drComposer');
      if (sendBtn && input && canPost) {
        const doSend = async () => {
          const text = input.value.trim();
          if (!text || !isCtxAlive(ctx)) return;
          const stEl = document.getElementById('drStatus');
          sendBtn.disabled = true;
          stEl.textContent = tr('正在发送…', 'Sending…');
          const [sOk, sRes] = await apiPost('/api/social/invites/sessions/' + encodeURIComponent(sid) + '/send', { text }, ctx);
          if (!isCtxAlive(ctx)) return;
          if (!sOk) {
            if (['ACCESS_REVOKED', 'ROOM_GONE', 'SESSION_NOT_FOUND', 'SESSION_EXPIRED'].includes(sRes?.error_code)) {
              recentDirectedSessions = recentDirectedSessions.filter(s => s.id !== sid);
              cancelActiveWork();
              paintShell(meta, sRes?.error || tr('访问权限已撤销或会话已不可用。', 'Access revoked or session unavailable.'), [], false);
              return;
            }
            sendBtn.disabled = false;
            stEl.textContent = sRes?.error || tr('发送失败，输入已保留，请重试。', 'Send failed; draft kept. Please retry.');
            return;
          }
          input.value = '';
          stEl.textContent = tr('已发送。', 'Sent.');
          await fetchMsgs(meta);
        };
        sendBtn.onclick = doSend;
        input.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); void doSend(); } };
      }
    };

    let lastMeta = sessionInfo || { id: sid };
    let cursor = 0;
    let allMsgs = [];

    const fetchMsgs = async metaHint => {
      if (!isCtxAlive(ctx)) return;
      const [mOk, mRes] = await apiGet('/api/social/invites/sessions/' + encodeURIComponent(sid) + '/messages?since=' + cursor, ctx);
      if (!isCtxAlive(ctx)) return;
      if (mRes?.aborted) return;
      if (!mOk) {
        const revoked = ['ACCESS_REVOKED', 'ROOM_GONE', 'SESSION_NOT_FOUND', 'SESSION_EXPIRED', 'ACCOUNT_MISMATCH'].includes(mRes?.error_code);
        if (revoked) recentDirectedSessions = recentDirectedSessions.filter(s => s.id !== sid);
        cancelActiveWork();
        paintShell(metaHint || lastMeta, mRes?.error || friendlyInviteError(mRes?.error_code, tr('打开远端会话失败，可点击重新打开重试（不会重复消耗邀请码）。', 'Could not open remote session. Click Reopen to retry without re-consuming the invite code.')), allMsgs, !revoked);
        return;
      }
      lastMeta = mRes.session || lastMeta;
      if (mRes.self) selfContactId = String(mRes.self);
      recentDirectedSessions = [lastMeta, ...recentDirectedSessions.filter(s => s.id !== lastMeta.id)];
      const incoming = Array.isArray(mRes.messages) ? mRes.messages : [];
      const seen = new Set(allMsgs.map(x => x.id));
      for (const m of incoming) {
        if (!seen.has(m.id)) {
          allMsgs.push(m);
          seen.add(m.id);
        }
      }
      cursor = Number(mRes.next ?? cursor);
      const activeInput = document.getElementById('drComposer');
      const draft = activeInput ? activeInput.value : '';
      const hadFocus = activeInput && document.activeElement === activeInput;
      paintShell(lastMeta, '', allMsgs, false);
      if (draft) {
        const nextInput = document.getElementById('drComposer');
        if (nextInput) {
          nextInput.value = draft;
          if (hadFocus) nextInput.focus();
        }
      }
    };

    paintShell(lastMeta, '', [], false);
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });
    await fetchMsgs(lastMeta);
    if (isCtxAlive(ctx) && !activePollTimer) {
      activePollTimer = setInterval(() => {
        if (!document.hidden && isCtxAlive(ctx)) void fetchMsgs(lastMeta);
      }, 4000);
    }
  }

  // ---- Friends & Directed Invites Modal ----
  async function openFriends(preserveState = null) {
    if (typeof window.showModal !== 'function') return;
    const ctx = newContext('friends');
    const preSt = cloudStatus();
    if (!preSt.signed_in) {
      window.showModal(
        '<div id="friendsModal">'
        + '<div class="connection-heading"><h3>' + escHtml(tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
        + '<p class="hint" role="status">' + escHtml(tr('正在检查账号登录状态…', 'Checking cloud sign-in status…')) + '</p>'
        + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
        + '</div>'
      );
      window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });
    }
    try {
      await Promise.race([
        ensureFreshSession(),
        new Promise(resolve => setTimeout(resolve, 6000)),
      ]);
    } catch (_) {}
    if (!isCtxAlive(ctx)) return;
    const st = cloudStatus();
    if (!st.signed_in) {
      showSignedOutPrompt(
        tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites'),
        tr('登录后才能搜索好友、管理好友申请、生成和兑换定向会话邀请码（dinv_…）。', 'Sign in to find friends, manage requests, and create or redeem directed room invite codes (dinv_…).'),
        () => openFriends()
      );
      return;
    }

    window.showModal(
      '<div id="friendsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint" role="status">' + accountBadgeHtml() + ' ' + escHtml(tr('正在加载好友与邀请…', 'Loading friends & invites…')) + '</p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      + '</div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });

    const [[ok, res], [invOk, invRes], [dsOk, dsRes]] = await Promise.all([
      apiGet('/api/social/friends', ctx),
      apiGet('/api/social/invites', ctx),
      apiGet('/api/social/invites/sessions', ctx),
    ]);
    if (!isCtxAlive(ctx)) return;
    if (res?.aborted) return;

    if (!ok) {
      const lost = isSessionLostError(res);
      window.showModal(
        '<div id="friendsModal">'
        + '<div class="connection-heading"><h3>' + escHtml(tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
        + '<p class="ext-error" role="alert">' + escHtml(friendlyFriendError(res?.error_code, res?.error)) + '</p>'
        + '<div class="btns">'
        + (lost
          ? '<button type="button" class="pri" id="frLoginBtn">' + escHtml(tr('前往登录 AnY 账号', 'Sign in to AnY Account')) + '</button>'
          : '<button type="button" class="pri" id="frRetryBtn">' + escHtml(tr('重试', 'Retry')) + '</button>')
        + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
        + '</div></div>'
      );
      const retry = document.getElementById('frRetryBtn');
      if (retry) retry.onclick = () => openFriends(preserveState);
      const login = document.getElementById('frLoginBtn');
      if (login) login.onclick = () => goToSignIn(() => openFriends());
      return;
    }

    const friends = Array.isArray(res.friends) ? res.friends : [];
    const incoming = Array.isArray(res.incoming_requests) ? res.incoming_requests : [];
    const outgoing = Array.isArray(res.outgoing_requests) ? res.outgoing_requests : [];
    const sentInvites = (invOk && Array.isArray(invRes.sent)) ? invRes.sent : [];
    if (dsOk && Array.isArray(dsRes.sessions)) {
      const byId = new Map(dsRes.sessions.map(s => [s.id, s]));
      for (const s of recentDirectedSessions) if (!byId.has(s.id)) byId.set(s.id, s);
      recentDirectedSessions = [...byId.values()];
    }

    const inviteStatusLabel = inv => {
      if (inv.revoked_at) return tr('已撤销', 'Revoked');
      if (inv.redeemed_at) return tr('已使用', 'Used');
      if (inv.expires_at && Date.parse(inv.expires_at) <= Date.now()) return tr('已过期', 'Expired');
      return tr('待兑换', 'Pending');
    };

    const currentRooms = roomListCandidates();
    window.showModal(
      '<div id="friendsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + accountBadgeHtml() + ' ' + escHtml(tr('跨电脑核对时请比较双方「账号 ID 前 8 位」。', 'Compare the 8-char Account ID prefix across computers.')) + '</p>'

      // Prominent invite code redemption section
      + '<section class="share-card-item" style="margin-bottom:12px">'
      + '<h4 style="margin-top:0">' + escHtml(tr('输入好友发来的定向邀请码', 'Enter a Directed Invite Code')) + '</h4>'
      + '<div class="hc-input-inline">'
      + '<input id="frRedeemCode" autocomplete="off" spellcheck="false" placeholder="' + escHtml(tr('粘贴 dinv_… 定向邀请码（无需令牌或密钥）', 'Paste dinv_… invite code (no token needed)')) + '" value="' + escHtml(preserveState?.redeemCode || '') + '">'
      + '<button type="button" class="pri" id="frRedeemBtn">' + escHtml(tr('加入远端会话', 'Join Session')) + '</button>'
      + '</div>'
      + '<p class="hint" style="margin-bottom:4px">' + escHtml(tr('区分四种码：普通访客链接（/join）直接用浏览器打开；设备配对码去「设置 → 我的设备」；AI 共享卡（ashare_…）点「接收共享卡」；此处仅填定向邀请码（dinv_…）。', '4 types: guest links (/join) open in browser; device pairing codes go to Settings → My Devices; AI share cards (ashare_…) use Accept Share Card; enter dinv_… directed invite codes here.')) + '</p>'
      + (recentDirectedSessions.length
        ? '<div class="btns" style="justify-content:flex-start;margin-top:6px">'
          + recentDirectedSessions.map(ds =>
            '<button type="button" data-open-dsess="' + escHtml(ds.id) + '">'
            + escHtml(tr('重新打开：', 'Reopen: ') + (ds.room_title || ds.room_id) + ' (' + (ds.origin_host || '') + ')')
            + '</button>'
          ).join('') + '</div>'
        : '')
      + '</section>'

      // Add friend
      + '<div class="hc-input-inline">'
      + '<input id="frAddTarget" autocomplete="off" placeholder="' + escHtml(tr('添加好友：bob、@bob 或完整账号 ID', 'Add friend: bob, @bob, or full account ID')) + '" value="' + escHtml(preserveState?.addTarget || '') + '">'
      + '<button type="button" class="pri" id="frSendBtn">' + escHtml(tr('发送好友申请', 'Send Request')) + '</button>'
      + '</div>'

      + (incoming.length
        ? '<h4>' + escHtml(tr('收到的好友申请（' + incoming.length + '）', 'Incoming Requests (' + incoming.length + ')')) + '</h4>'
          + incoming.map(r =>
            '<div class="agent-room-row"><span><b>' + escHtml(r.display_name || r.handle || shortId(r.from_account)) + '</b>'
            + '<small>' + escHtml([r.handle ? '@' + r.handle : '', 'ID ' + shortId(r.from_account), r.message || tr('请求加为好友', 'Sent a friend request')].filter(Boolean).join(' · ')) + '</small></span>'
            + '<div class="btns" style="margin:0"><button type="button" class="pri" data-fr-acc="' + escHtml(r.id) + '">' + escHtml(tr('同意', 'Accept')) + '</button>'
            + '<button type="button" data-fr-rej="' + escHtml(r.id) + '">' + escHtml(tr('拒绝', 'Decline')) + '</button></div></div>'
          ).join('')
        : '')

      + (outgoing.length
        ? '<h4>' + escHtml(tr('已发出的好友申请（' + outgoing.length + '）', 'Outgoing Requests (' + outgoing.length + ')')) + '</h4>'
          + outgoing.map(r =>
            '<div class="agent-room-row"><span><b>' + escHtml(r.display_name || r.handle || shortId(r.to_account)) + '</b>'
            + '<small>' + escHtml([r.handle ? '@' + r.handle : '', 'ID ' + shortId(r.to_account), tr('等待对方同意', 'Pending')].filter(Boolean).join(' · ')) + '</small></span>'
            + '<div class="btns" style="margin:0"><button type="button" data-fr-wd="' + escHtml(r.id) + '">' + escHtml(tr('撤回', 'Withdraw')) + '</button></div></div>'
          ).join('')
        : '')

      + '<h4>' + escHtml(tr('我的好友（' + friends.length + '）', 'My Friends (' + friends.length + ')')) + '</h4>'
      + (friends.length
        ? friends.map(f =>
          '<div class="agent-room-row"><span><b>' + escHtml(f.display_name || f.handle || shortId(f.account_id)) + '</b>'
          + '<small>' + escHtml([f.handle ? '@' + f.handle : '', 'ID ' + shortId(f.account_id)].filter(Boolean).join(' · ')) + '</small></span>'
          + '<div class="btns" style="margin:0">'
          + '<button type="button" data-fr-share="' + escHtml(f.account_id) + '">' + escHtml(tr('共享 AI', 'Share AI')) + '</button>'
          + '<button type="button" data-fr-inv="' + escHtml(f.account_id) + '">' + escHtml(currentRooms.length ? tr('邀请进会话', 'Invite to Room') : tr('选择/新建会话', 'Pick/Create Room')) + '</button>'
          + '</div></div>'
        ).join('')
        : '<p class="hint">' + escHtml(tr('暂无好友。在上方输入对方用户名（如 bob 或 @bob）即可发送申请。', 'No friends yet. Enter a handle above (e.g. bob or @bob) to send a request.')) + '</p>')

      + (sentInvites.length
        ? '<h4>' + escHtml(tr('我发出的定向邀请（' + sentInvites.length + '）', 'Directed Invites Sent (' + sentInvites.length + ')')) + '</h4>'
          + sentInvites.map(inv =>
            '<div class="agent-room-row"><span><b>' + escHtml(inv.room_label || inv.room_id) + ' → ID ' + escHtml(shortId(inv.to_account)) + '</b>'
            + '<small>' + escHtml(inviteStatusLabel(inv) + ' · ' + permSummary(inv.scope) + (inv.expires_at ? ' · ' + fmtTime(inv.expires_at) : '')) + '</small></span>'
            + (!inv.revoked_at && !inv.redeemed_at
              ? '<button type="button" class="danger" data-inv-revoke="' + escHtml(inv.id) + '">' + escHtml(tr('撤销', 'Revoke')) + '</button>'
              : '')
            + '</div>'
          ).join('')
        : '')

      + '<p id="frStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="frApprovalsBtn">' + escHtml(tr('共享与审批中心', 'Sharing & Approvals')) + '</button>'
      + '<button type="button" id="frAcceptCardBtn">' + escHtml(tr('接收共享卡', 'Accept Share Card')) + '</button>'
      + '<button type="button" id="frExtWizard">' + escHtml(tr('远程 AI 向导', 'Remote AI Wizard')) + '</button>'
      + '<button type="button" id="frRefreshBtn">' + escHtml(tr('刷新', 'Refresh')) + '</button>'
      + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '</div></div>'
    );
    window.setModalBeforeClose?.(() => { cancelActiveWork(); return true; });

    const stEl = document.getElementById('frStatus');
    const keepInputs = () => ({
      addTarget: document.getElementById('frAddTarget')?.value || '',
      redeemCode: document.getElementById('frRedeemCode')?.value || '',
    });

    document.getElementById('frRefreshBtn').onclick = () => openFriends(keepInputs());
    document.getElementById('frApprovalsBtn').onclick = () => openApprovals();
    document.getElementById('frAcceptCardBtn').onclick = () => openAcceptShare();
    const extBtn = document.getElementById('frExtWizard');
    if (extBtn) extBtn.onclick = () => window.anyContactsWizard?.open?.();

    document.querySelectorAll('[data-open-dsess]').forEach(btn => {
      btn.onclick = () => {
        const ds = recentDirectedSessions.find(s => s.id === btn.dataset.openDsess);
        if (ds) void openDirectedRoom(ds);
      };
    });

    const sendBtn = document.getElementById('frSendBtn');
    sendBtn.onclick = async () => {
      if (!isCtxAlive(ctx)) return;
      const target = (document.getElementById('frAddTarget')?.value || '').trim();
      if (!target) { stEl.textContent = tr('请输入好友用户名或账号 ID。', 'Enter a friend handle or account ID.'); return; }
      sendBtn.disabled = true;
      stEl.textContent = tr('正在发送好友申请…', 'Sending friend request…');
      try {
        const [sOk, sRes] = await apiPost('/api/social/friends/request', { target }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!sOk) {
          stEl.textContent = friendlyFriendError(sRes?.error_code, sRes?.error);
          return;
        }
        if (sRes?.already_friends) {
          stEl.textContent = tr('你们已经是好友了。', 'You are already friends.');
        } else {
          stEl.textContent = tr('已发送好友申请，等待对方同意。', 'Friend request sent. Waiting for acceptance.');
          await openFriends({ redeemCode: keepInputs().redeemCode });
        }
      } finally {
        if (isCtxAlive(ctx) && sendBtn.isConnected) sendBtn.disabled = false;
      }
    };

    document.querySelectorAll('[data-fr-acc]').forEach(b => {
      b.onclick = async () => {
        if (!isCtxAlive(ctx)) return;
        b.disabled = true;
        const [aOk, aRes] = await apiPost('/api/social/friends/accept', { request_id: b.dataset.frAcc }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!aOk) {
          b.disabled = false;
          stEl.textContent = friendlyFriendError(aRes?.error_code, aRes?.error);
          return;
        }
        openFriends(keepInputs());
      };
    });
    document.querySelectorAll('[data-fr-rej]').forEach(b => {
      b.onclick = async () => {
        if (!isCtxAlive(ctx)) return;
        b.disabled = true;
        const [rOk, rRes] = await apiPost('/api/social/friends/reject', { request_id: b.dataset.frRej }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!rOk) {
          b.disabled = false;
          stEl.textContent = friendlyFriendError(rRes?.error_code, rRes?.error);
          return;
        }
        openFriends(keepInputs());
      };
    });
    document.querySelectorAll('[data-fr-wd]').forEach(b => {
      b.onclick = async () => {
        if (!isCtxAlive(ctx)) return;
        b.disabled = true;
        const [wOk, wRes] = await apiPost('/api/social/friends/withdraw', { request_id: b.dataset.frWd }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!wOk) {
          b.disabled = false;
          stEl.textContent = friendlyFriendError(wRes?.error_code, wRes?.error);
          return;
        }
        openFriends(keepInputs());
      };
    });
    document.querySelectorAll('[data-fr-share]').forEach(b => {
      b.onclick = () => {
        const f = friends.find(x => x.account_id === b.dataset.frShare);
        void openShareWizard('', f?.account_id || b.dataset.frShare);
      };
    });
    document.querySelectorAll('[data-fr-inv]').forEach(b => {
      b.onclick = () => {
        const f = friends.find(x => x.account_id === b.dataset.frInv);
        if (f) void openCreateDirectedInvite(f, window.RID || '');
      };
    });
    document.querySelectorAll('[data-inv-revoke]').forEach(b => {
      b.onclick = async () => {
        const okC = await window.uiConfirm(tr('撤销后，对方将不能再使用该邀请码加入会话。继续？', 'Revoking prevents the invite code from being redeemed. Continue?'), { title: tr('撤销定向邀请', 'Revoke Invite'), confirmText: tr('撤销', 'Revoke'), danger: true });
        if (!okC || !isCtxAlive(ctx)) return;
        b.disabled = true;
        const [rOk, rRes] = await apiPost('/api/social/invites/revoke', { id: b.dataset.invRevoke }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!rOk) {
          b.disabled = false;
          stEl.textContent = friendlyInviteError(rRes?.error_code, rRes?.error);
          return;
        }
        openFriends(keepInputs());
      };
    });

    const redeemBtn = document.getElementById('frRedeemBtn');
    redeemBtn.onclick = async () => {
      if (!isCtxAlive(ctx)) return;
      const code = (document.getElementById('frRedeemCode')?.value || '').trim();
      if (!code) { stEl.textContent = tr('请先粘贴好友发来的定向邀请码（dinv_…）。', 'Paste the directed invite code (dinv_…) first.'); return; }
      if (code.startsWith('http://') || code.startsWith('https://') || code.includes('/join#')) {
        stEl.textContent = tr('这是普通访客链接，请直接在浏览器打开，无需在这里兑换。', 'This is a guest link — open it directly in your browser.');
        return;
      }
      if (code.startsWith('{') || code.includes('ashare_')) {
        stEl.textContent = tr('这是 AI 共享卡，请点「接收共享卡」粘贴。', 'This looks like an AI Share Card — use Accept Share Card instead.');
        return;
      }
      redeemBtn.disabled = true;
      stEl.textContent = tr('正在核对邀请并连接邀请方主机…', 'Verifying invite and connecting to host…');
      try {
        const [rOk, rRes] = await apiPost('/api/social/invites/redeem', { code }, ctx);
        if (!isCtxAlive(ctx)) return;
        if (!rOk || !rRes?.directed_session?.id) {
          stEl.textContent = friendlyInviteError(rRes?.error_code, rRes?.error);
          return;
        }
        const ds = rRes.directed_session;
        recentDirectedSessions = [ds, ...recentDirectedSessions.filter(s => s.id !== ds.id)];
        const input = document.getElementById('frRedeemCode');
        if (input) input.value = '';
        await openDirectedRoom(ds);
      } finally {
        if (isCtxAlive(ctx) && redeemBtn.isConnected) redeemBtn.disabled = false;
      }
    };
  }

  // ---- Global account-change, focus & online listeners ----
  window.addEventListener('any:cloud-account-changed', event => {
    const nextGen = typeof event.detail?.generation === 'number' ? event.detail.generation : currentGen();
    const nextSignedIn = Boolean(event.detail?.signed_in);
    const changed = (lastKnownGen !== null && nextGen !== lastKnownGen)
      || (lastKnownSignedIn !== null && nextSignedIn !== lastKnownSignedIn);
    lastKnownGen = nextGen;
    lastKnownSignedIn = nextSignedIn;
    if (changed) clearAccountModalsOnSwitch();
  });
  window.addEventListener('focus', () => {
    if (activeModalKind) void ensureFreshSession();
  });
  window.addEventListener('online', () => {
    if (activeModalKind) void ensureFreshSession();
  });

  window.anyAgentShares = {
    openShareWizard,
    openAcceptShare,
    openApprovals,
    openFriends,
    openDirectedRoom,
  };
})();
