// Desktop Web UI for cross-account Agent sharing, friends/directed invites, approvals, diff review and audit.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const escHtml = value => (typeof window.esc === 'function'
    ? window.esc(value)
    : String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])));

  const fmtTime = ts => {
    if (!ts) return '';
    try { return new Date(Number(ts) * 1000).toLocaleString(); } catch (_) { return ''; }
  };

  async function apiGet(url) {
    const resp = await fetch(url, { cache: 'no-store' });
    const data = await resp.json().catch(() => ({}));
    return [resp.ok, data];
  }

  async function openShareWizard(prefillAgent = '') {
    if (typeof window.showModal !== 'function') return;
    const localAgents = (window.CONTACTS || []).filter(a => a.enabled && a.kind !== 'user' && a.driver !== 'external');
    let friends = [];
    const [fOk, fRes] = await apiGet('/api/social/friends');
    if (fOk && Array.isArray(fRes.friends)) friends = fRes.friends;

    const agentOptions = localAgents.map(a =>
      '<option value="' + escHtml(a.id) + '"' + (a.id === prefillAgent ? ' selected' : '') + '>'
      + escHtml(a.label || a.id) + ' (@' + escHtml(a.id) + ')</option>'
    ).join('');
    const friendDatalist = friends.map(f =>
      '<option value="' + escHtml(f.handle || f.account_id) + '">'
      + escHtml((f.display_name || f.handle || f.account_id) + ' (@' + (f.handle || f.account_id) + ')') + '</option>'
    ).join('');

    window.showModal(
      '<div id="shareAgentModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('共享我的 Agent 给好友', 'Share My Agent with a Friend')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + escHtml(tr('由你的本机在隔离沙箱中执行，对方看不到你的本机路径与私有会话，模型额度由你承担且可随时一键撤权。', 'Runs locally in an isolated sandbox. Your friend cannot see your local paths or private sessions. Usage draws from your quota and can be revoked anytime.')) + '</p>'
      + '<label>' + escHtml(tr('1. 要共享的本机 Agent', '1. Local Agent to Share')) + '<select id="shAgent">' + (agentOptions || '<option value="">' + escHtml(tr('暂无可用本机 Agent', 'No local agents available')) + '</option>') + '</select></label>'
      + '<label>' + escHtml(tr('2. 共享给哪位好友（用户名或账号 ID）', '2. Friend to Share With (handle or account ID)')) + '<input id="shTarget" list="shFriendList" placeholder="' + escHtml(tr('例如：xiaoli 或好友账号 ID', 'e.g. alex or friend account ID')) + '"><datalist id="shFriendList">' + friendDatalist + '</datalist></label>'
      + '<label>' + escHtml(tr('3. 开放能力预设', '3. Capability Preset')) + '<select id="shPreset">'
      + '<option value="qa_and_approve" selected>' + escHtml(tr('纯会话问答 + 按次审批读资料/出补丁（推荐）', 'Chat Q&A + Per-request Approval for Files & Patches (Recommended)')) + '</option>'
      + '<option value="qa_only">' + escHtml(tr('仅纯会话问答（零本机文件访问）', 'Chat Q&A Only (No local file access)')) + '</option>'
      + '</select></label>'
      + '<div class="hc-two-col">'
      + '<div><label>' + escHtml(tr('有效期（天）', 'Valid For (days)')) + '<input id="shDays" type="number" min="1" max="30" value="7"></label></div>'
      + '<div><label>' + escHtml(tr('每日调用上限（防刷）', 'Daily Call Limit')) + '<input id="shLimit" type="number" min="1" max="500" value="20"></label></div>'
      + '</div>'
      + '<label class="agent-check"><input type="checkbox" id="shHandoff"> ' + escHtml(tr('允许对方房间内其他 AI 自动转派（默认关闭，防提示词注入）', 'Allow other AIs in their room to hand off automatically (off by default to prevent prompt injection)')) + '</label>'
      + '<div id="shResult" hidden><label>' + escHtml(tr('已生成共享卡（可复制发给好友，对方在「接收共享卡」粘贴即可挂载）', 'Share Card Created (copy and send to your friend to paste in "Accept Share Card")')) + '</label><textarea id="shCardJson" rows="4" readonly></textarea></div>'
      + '<p id="shStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="shAcceptEntry">' + escHtml(tr('接收好友的共享卡…', 'Accept Friend\'s Share Card…')) + '</button>'
      + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '<button type="button" class="pri" id="shCreate"' + (localAgents.length ? '' : ' disabled') + '>' + escHtml(tr('生成共享卡', 'Create Share Card')) + '</button>'
      + '</div></div>'
    );

    document.getElementById('shAcceptEntry').onclick = () => openAcceptShare();
    document.getElementById('shCreate').onclick = async () => {
      const stEl = document.getElementById('shStatus');
      const agent = document.getElementById('shAgent')?.value || '';
      const target = (document.getElementById('shTarget')?.value || '').trim();
      if (!agent || !target) { stEl.textContent = tr('请选择本机 Agent 并填写好友用户名或账号 ID。', 'Select a local agent and enter your friend\'s handle or account ID.'); return; }
      stEl.textContent = tr('正在生成共享卡…', 'Creating share card…');
      const [ok, res] = await window.post('/api/shares/create', {
        agent_id: agent,
        target,
        preset: document.getElementById('shPreset')?.value || 'qa_and_approve',
        expires_days: Number(document.getElementById('shDays')?.value || 7),
        daily_limit: Number(document.getElementById('shLimit')?.value || 20),
        allow_handoff: !!document.getElementById('shHandoff')?.checked,
      });
      if (!ok) { stEl.textContent = res?.error || tr('创建共享卡失败', 'Failed to create share card'); return; }
      const box = document.getElementById('shResult');
      const ta = document.getElementById('shCardJson');
      if (box && ta) {
        box.hidden = false;
        ta.value = JSON.stringify(res.share_card);
        ta.select();
      }
      stEl.textContent = tr('共享卡已创建（ID: ' + (res.share?.id || '') + '）。', 'Share card created (ID: ' + (res.share?.id || '') + ').');
    };
  }

  async function openAcceptShare() {
    if (typeof window.showModal !== 'function') return;
    window.showModal(
      '<div id="acceptShareModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('接收好友的 Agent 共享卡', 'Accept a Friend\'s Agent Share Card')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<p class="hint">' + escHtml(tr('粘贴好友发来的共享卡 JSON，接收后可直接挂载到当前会话并 @ 它调用。', 'Paste the share card JSON from your friend to add it to your session and invoke it with @mention.')) + '</p>'
      + '<label>' + escHtml(tr('共享卡内容', 'Share Card JSON')) + '<textarea id="accCardInput" rows="5" placeholder=\'{"id":"ashare_...","token":"...","owner_route_url":"..."}\'></textarea></label>'
      + '<label class="agent-check"><input type="checkbox" id="accJoinCurrent"' + (window.RID ? ' checked' : ' disabled') + '> ' + escHtml(tr('接收后立即加入当前会话', 'Add to current session immediately')) + '</label>'
      + '<p id="accStatus" class="hint" role="status"></p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('取消', 'Cancel')) + '</button><button type="button" class="pri" id="accSubmit">' + escHtml(tr('确认接收', 'Accept Share')) + '</button></div>'
      + '</div>'
    );
    document.getElementById('accSubmit').onclick = async () => {
      const stEl = document.getElementById('accStatus');
      let card;
      try { card = JSON.parse((document.getElementById('accCardInput')?.value || '').trim()); }
      catch (_) { stEl.textContent = tr('共享卡 JSON 格式无效，请完整复制后再粘贴。', 'Invalid share card JSON. Please copy and paste the full payload.'); return; }
      const joinCurrent = !!document.getElementById('accJoinCurrent')?.checked && window.RID;
      const [ok, res] = await window.post('/api/shares/accept', {
        share_card: card,
        room_id: joinCurrent ? window.RID : '',
      });
      if (!ok) { stEl.textContent = res?.error || tr('接收失败', 'Failed to accept share'); return; }
      stEl.textContent = tr('已接收并注册共享 Agent：@' + (res.contact_id || ''), 'Accepted and registered shared agent: @' + (res.contact_id || ''));
      if (typeof window.refreshContacts === 'function') await window.refreshContacts();
      if (joinCurrent && typeof window.loadState === 'function') await window.loadState();
    };
  }

  async function openApprovals() {
    if (typeof window.showModal !== 'function') return;
    const [ok, data] = await apiGet('/api/shares');
    if (!ok) {
      window.showModal('<h3>' + escHtml(tr('跨账号审批与共享', 'Cross-Account Sharing & Approvals')) + '</h3><p class="hint">' + escHtml(data?.error || tr('无法读取共享状态', 'Unable to load sharing status')) + '</p><div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>');
      return;
    }
    const approvals = data.approvals || [];
    const issued = data.issued || [];
    const received = data.received || [];

    const renderApprovalCard = t => {
      if (t.state === 'pending_approval') {
        const stageLabel = t.stage === 'propose_patch'
          ? tr('阶段 3 · 生成可审核补丁', 'Stage 3 · Propose Reviewable Patch')
          : tr('阶段 2 · 读取指定资料', 'Stage 2 · Read Selected Files');
        return '<div class="share-card-item">'
          + '<div class="share-card-head"><b>' + escHtml(stageLabel) + tr(' · 来自 ', ' · From ') + escHtml(t.caller_label || t.caller_account) + '</b><span class="perm-pill is-warn">' + escHtml(tr('待审批', 'Pending Approval')) + '</span></div>'
          + '<p class="hint">' + escHtml(tr('来源会话：', 'Source session: ')) + escHtml(t.room_title || t.room_id) + tr(' → 本机 @', ' → Local @') + escHtml(t.agent_id) + escHtml(tr('（消耗你的额度）', ' (uses your quota)')) + '</p>'
          + '<pre class="message-text">' + escHtml(t.prompt || '') + '</pre>'
          + '<label>' + escHtml(tr('本次允许读取的本机文件/目录路径（每行一条，自动排除 .env / 密钥 / .git）', 'Local files/folders allowed for this request (one per line; .env, keys, and .git are auto-excluded)')) + '<textarea data-app-paths="' + escHtml(t.id) + '" rows="2" placeholder="' + escHtml(tr('例如：D:/project/docs/spec.md', 'e.g. D:/project/docs/spec.md')) + '"></textarea></label>'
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
          + '<div class="share-card-head"><b>' + escHtml(tr('审核并发送结果 · 发给 ', 'Review & Deliver Output · To ')) + escHtml(t.caller_label || t.caller_account) + '</b><span class="perm-pill is-accent">' + escHtml(tr('待审核外发', 'Pending Review')) + '</span></div>'
          + leakBanner
          + (res.text ? '<details open><summary>' + escHtml(tr('文字说明', 'Summary')) + '</summary><pre class="message-text">' + escHtml(res.text) + '</pre></details>' : '')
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
      + ' · ' + (s.revoked ? tr('已撤销', 'Revoked') : (s.expired ? tr('已过期', 'Expired') : tr('生效至 ', 'Valid until ') + fmtTime(s.expires_at))) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" class="danger" data-share-revoke="' + escHtml(s.id) + '">' + escHtml(tr('立即撤权', 'Revoke Now')) + '</button>')
      + '</div>';

    const renderReceived = s =>
      '<div class="agent-room-row"><span><b>' + escHtml(s.display_label || s.agent_label) + '</b>'
      + '<small>' + escHtml(tr('归属：', 'Owner: ')) + escHtml(s.owner_label || s.owner_account) + ' · @' + escHtml(s.contact_id || '') + ' · '
      + (s.revoked ? tr('已撤销', 'Revoked') : (s.expired ? tr('已过期', 'Expired') : tr('有效', 'Active'))) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" data-share-revoke="' + escHtml(s.id) + '">' + escHtml(tr('断开共享', 'Disconnect')) + '</button>')
      + '</div>';

    window.showModal(
      '<div id="shareApprovalsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('跨账号共享与审批中心', 'Cross-Account Sharing & Approvals')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + '<div class="btns" style="justify-content:flex-start;margin-bottom:10px">'
      + '<button type="button" class="pri" id="apNewShare">' + escHtml(tr('+ 共享我的 Agent', '+ Share My Agent')) + '</button>'
      + '<button type="button" id="apAcceptShare">' + escHtml(tr('接收共享卡', 'Accept Share Card')) + '</button>'
      + '<button type="button" id="apFriends">' + escHtml(tr('好友管理', 'Friends')) + '</button>'
      + '<button type="button" id="apAudit">' + escHtml(tr('查看审计日志', 'Audit Log')) + '</button>'
      + '</div>'
      + '<h4>' + escHtml(tr('待审批 / 待审核外发（' + approvals.length + '）', 'Pending Approvals / Reviews (' + approvals.length + ')')) + '</h4>'
      + (approvals.length ? approvals.map(renderApprovalCard).join('') : '<p class="hint">' + escHtml(tr('当前没有待处理的跨账号审批或待审核补丁。', 'No pending cross-account approvals or patch reviews.')) + '</p>')
      + '<h4>' + escHtml(tr('我共享出去的 Agent（' + issued.length + '）', 'Agents I Shared (' + issued.length + ')')) + '</h4>'
      + (issued.length ? issued.map(renderIssued).join('') : '<p class="hint">' + escHtml(tr('尚未向好友共享任何本机 Agent。', 'You haven\'t shared any local agents yet.')) + '</p>')
      + '<h4>' + escHtml(tr('我收到的共享 Agent（' + received.length + '）', 'Shared Agents Received (' + received.length + ')')) + '</h4>'
      + (received.length ? received.map(renderReceived).join('') : '<p class="hint">' + escHtml(tr('尚未接收好友共享的 Agent。', 'No shared agents received yet.')) + '</p>')
      + '<p id="apStatus" class="hint" role="status"></p>'
      + '<div class="btns"><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      + '</div>'
    );

    const statusEl = document.getElementById('apStatus');
    document.getElementById('apNewShare').onclick = () => openShareWizard();
    document.getElementById('apAcceptShare').onclick = () => openAcceptShare();
    document.getElementById('apFriends').onclick = () => openFriends();
    document.getElementById('apAudit').onclick = async () => {
      const [aOk, aRes] = await apiGet('/api/shares/audit?limit=30');
      const rows = (aOk && aRes.items) || [];
      window.showModal(
        '<h3>' + escHtml(tr('跨账号共享审计日志', 'Agent Sharing Audit Log')) + '</h3>'
        + (rows.length
          ? '<pre class="message-text">' + escHtml(rows.map(r => `[${r.time || ''}] ${r.event} · share=${r.share_id || ''} task=${r.task_id || ''}`).join('\n')) + '</pre>'
          : '<p class="hint">' + escHtml(tr('暂无审计记录。', 'No audit entries yet.')) + '</p>')
        + '<div class="btns"><button type="button" id="audBack">' + escHtml(tr('返回', 'Back')) + '</button><button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button></div>'
      );
      document.getElementById('audBack').onclick = () => openApprovals();
    };

    document.querySelectorAll('[data-app-allow]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.appAllow;
        const rawPaths = (document.querySelector('[data-app-paths="' + tid + '"]')?.value || '')
          .split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        const [aOk, res] = await window.post('/api/shares/approve', { id: tid, allow: true, approved_paths: rawPaths });
        if (!aOk) { statusEl.textContent = res?.error || tr('批准失败', 'Approval failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-app-deny]').forEach(btn => {
      btn.onclick = async () => {
        const [aOk, res] = await window.post('/api/shares/approve', { id: btn.dataset.appDeny, allow: false });
        if (!aOk) { statusEl.textContent = res?.error || tr('操作失败', 'Action failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-ok]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.delivOk;
        const files = [...document.querySelectorAll('[data-deliv-file="' + tid + '"]:checked')].map(i => i.value);
        const [dOk, res] = await window.post('/api/shares/deliver', { id: tid, deliver: true, selected_files: files, include_text: true });
        if (!dOk) { statusEl.textContent = res?.error || tr('发送失败', 'Delivery failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-drop]').forEach(btn => {
      btn.onclick = async () => {
        const [dOk, res] = await window.post('/api/shares/deliver', { id: btn.dataset.delivDrop, deliver: false });
        if (!dOk) { statusEl.textContent = res?.error || tr('操作失败', 'Action failed'); return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-share-revoke]').forEach(btn => {
      btn.onclick = async () => {
        const [rOk, res] = await window.post('/api/shares/revoke', { id: btn.dataset.shareRevoke });
        if (!rOk) { statusEl.textContent = res?.error || tr('撤权失败', 'Revoke failed'); return; }
        if (typeof window.refreshContacts === 'function') await window.refreshContacts();
        openApprovals();
      };
    });
  }

  async function openFriends() {
    if (typeof window.showModal !== 'function') return;
    const [ok, res] = await apiGet('/api/social/friends');
    const friends = (ok && res.friends) || [];
    const incoming = (ok && res.incoming_requests) || [];
    const errHint = ok ? '' : '<p class="hint">' + escHtml(res?.error || tr('请先登录 AnY 云账号以管理好友。', 'Sign in to your AnY Cloud account to manage friends.')) + '</p>';

    window.showModal(
      '<div id="friendsModal">'
      + '<div class="connection-heading"><h3>' + escHtml(tr('云账号好友与定向邀请', 'Cloud Friends & Directed Invites')) + '</h3><button type="button" data-modal-close aria-label="' + escHtml(tr('关闭', 'Close')) + '">×</button></div>'
      + errHint
      + '<div class="hc-input-inline"><input id="frAddTarget" placeholder="' + escHtml(tr('输入对方用户名 (@handle) 或账号 ID', 'Enter handle (@handle) or account ID')) + '"><button type="button" class="pri" id="frSendBtn">' + escHtml(tr('发送好友申请', 'Send Request')) + '</button></div>'
      + (incoming.length
        ? '<h4>' + escHtml(tr('待处理好友申请（' + incoming.length + '）', 'Incoming Requests (' + incoming.length + ')')) + '</h4>'
          + incoming.map(r => '<div class="agent-room-row"><span><b>' + escHtml(r.display_name || r.handle || r.from_account) + '</b><small>' + escHtml(r.message || tr('请求加为好友', 'Sent a friend request')) + '</small></span>'
            + '<div class="btns" style="margin:0"><button type="button" class="pri" data-fr-acc="' + escHtml(r.id) + '">' + escHtml(tr('同意', 'Accept')) + '</button><button type="button" data-fr-rej="' + escHtml(r.id) + '">' + escHtml(tr('拒绝', 'Decline')) + '</button></div></div>').join('')
        : '')
      + '<h4>' + escHtml(tr('我的好友（' + friends.length + '）', 'My Friends (' + friends.length + ')')) + '</h4>'
      + (friends.length
        ? friends.map(f => '<div class="agent-room-row"><span><b>' + escHtml(f.display_name || f.handle || f.account_id) + '</b><small>@' + escHtml(f.handle || f.account_id) + '</small></span>'
          + '<div class="btns" style="margin:0">'
          + '<button type="button" data-fr-share="' + escHtml(f.handle || f.account_id) + '">' + escHtml(tr('共享 Agent', 'Share Agent')) + '</button>'
          + (window.RID ? '<button type="button" data-fr-inv="' + escHtml(f.handle || f.account_id) + '">' + escHtml(tr('邀请进本房', 'Invite to Room')) + '</button>' : '')
          + '</div></div>').join('')
        : '<p class="hint">' + escHtml(tr('暂无好友。', 'No friends yet.')) + '</p>')
      + '<details style="margin-top:12px"><summary>' + escHtml(tr('兑换好友发来的定向房间邀请码（dinv_…）', 'Redeem a directed room invite code (dinv_…)')) + '</summary>'
      + '<div class="hc-input-inline" style="margin-top:8px"><input id="frRedeemCode" placeholder="' + escHtml(tr('粘贴 dinv_ 邀请码', 'Paste dinv_ invite code')) + '"><button type="button" id="frRedeemBtn">' + escHtml(tr('兑换', 'Redeem')) + '</button></div></details>'
      + '<p id="frStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="frExtWizard">' + escHtml(tr('外部 Agent 接入向导', 'External Agent Wizard')) + '</button>'
      + '<button type="button" data-modal-close>' + escHtml(tr('关闭', 'Close')) + '</button>'
      + '</div></div>'
    );

    const stEl = document.getElementById('frStatus');
    document.getElementById('frSendBtn').onclick = async () => {
      const target = (document.getElementById('frAddTarget')?.value || '').trim();
      if (!target) return;
      const [sOk, sRes] = await window.post('/api/social/friends/request', { target });
      stEl.textContent = sOk ? tr('已发送好友申请。', 'Friend request sent.') : (sRes?.error || tr('发送失败', 'Failed to send'));
    };
    document.querySelectorAll('[data-fr-acc]').forEach(b => {
      b.onclick = async () => { await window.post('/api/social/friends/accept', { request_id: b.dataset.frAcc }); openFriends(); };
    });
    document.querySelectorAll('[data-fr-rej]').forEach(b => {
      b.onclick = async () => { await window.post('/api/social/friends/reject', { request_id: b.dataset.frRej }); openFriends(); };
    });
    document.querySelectorAll('[data-fr-share]').forEach(b => {
      b.onclick = async () => {
        await openShareWizard();
        const inp = document.getElementById('shTarget');
        if (inp) inp.value = b.dataset.frShare;
      };
    });
    document.querySelectorAll('[data-fr-inv]').forEach(b => {
      b.onclick = async () => {
        const [iOk, iRes] = await window.post('/api/social/invites/create', { room: window.RID, target: b.dataset.frInv });
        stEl.textContent = iOk ? (tr('已生成定向邀请码：', 'Directed invite code generated: ') + (iRes.code || '')) : (iRes?.error || tr('邀请失败', 'Failed to create invite'));
      };
    });
    const extBtn = document.getElementById('frExtWizard');
    if (extBtn) extBtn.onclick = () => window.anyContactsWizard?.open?.();
    const redeemBtn = document.getElementById('frRedeemBtn');
    if (redeemBtn) {
      redeemBtn.onclick = async () => {
        const code = (document.getElementById('frRedeemCode')?.value || '').trim();
        if (!code) return;
        const [rOk, rRes] = await window.post('/api/social/invites/redeem', { code });
        stEl.textContent = rOk ? (tr('兑换成功，已加入会话：', 'Redeemed! Joined session: ') + (rRes.room_title || rRes.room || '')) : (rRes?.error || tr('兑换失败', 'Redeem failed'));
      };
    }
  }

  window.anyAgentShares = {
    openShareWizard,
    openAcceptShare,
    openApprovals,
    openFriends,
  };
})();
