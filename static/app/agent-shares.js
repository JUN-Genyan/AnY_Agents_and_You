// Desktop Web UI for cross-account Agent sharing, friends/directed invites, approvals, diff review and audit.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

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
      + '<div class="connection-heading"><h3>共享我的 Agent 给好友</h3><button type="button" data-modal-close aria-label="关闭">×</button></div>'
      + '<p class="hint">由你的本机在隔离沙箱中执行，对方看不到你的本机路径与私有会话，模型额度由你承担且可随时一键撤权。</p>'
      + '<label>1. 要共享的本机 Agent<select id="shAgent">' + (agentOptions || '<option value="">暂无可用本机 Agent</option>') + '</select></label>'
      + '<label>2. 共享给哪位好友（用户名或账号 ID）<input id="shTarget" list="shFriendList" placeholder="例如：xiaoli 或好友账号 ID"><datalist id="shFriendList">' + friendDatalist + '</datalist></label>'
      + '<label>3. 开放能力预设<select id="shPreset">'
      + '<option value="qa_and_approve" selected>纯会话问答 + 按次审批读资料/出补丁（推荐）</option>'
      + '<option value="qa_only">仅纯会话问答（零本机文件访问）</option>'
      + '</select></label>'
      + '<div class="hc-two-col">'
      + '<div><label>有效期（天）<input id="shDays" type="number" min="1" max="30" value="7"></label></div>'
      + '<div><label>每日调用上限（防刷）<input id="shLimit" type="number" min="1" max="500" value="20"></label></div>'
      + '</div>'
      + '<label class="agent-check"><input type="checkbox" id="shHandoff"> 允许对方房间内其他 AI 自动转派（默认关闭，防提示词注入）</label>'
      + '<div id="shResult" hidden><label>已生成共享卡（可复制发给好友，对方在「接收共享卡」粘贴即可挂载）</label><textarea id="shCardJson" rows="4" readonly></textarea></div>'
      + '<p id="shStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="shAcceptEntry">接收好友的共享卡…</button>'
      + '<button type="button" data-modal-close>关闭</button>'
      + '<button type="button" class="pri" id="shCreate"' + (localAgents.length ? '' : ' disabled') + '>生成共享卡</button>'
      + '</div></div>'
    );

    document.getElementById('shAcceptEntry').onclick = () => openAcceptShare();
    document.getElementById('shCreate').onclick = async () => {
      const stEl = document.getElementById('shStatus');
      const agent = document.getElementById('shAgent')?.value || '';
      const target = (document.getElementById('shTarget')?.value || '').trim();
      if (!agent || !target) { stEl.textContent = '请选择本机 Agent 并填写好友用户名或账号 ID。'; return; }
      stEl.textContent = '正在生成共享卡…';
      const [ok, res] = await window.post('/api/shares/create', {
        agent_id: agent,
        target,
        preset: document.getElementById('shPreset')?.value || 'qa_and_approve',
        expires_days: Number(document.getElementById('shDays')?.value || 7),
        daily_limit: Number(document.getElementById('shLimit')?.value || 20),
        allow_handoff: !!document.getElementById('shHandoff')?.checked,
      });
      if (!ok) { stEl.textContent = res?.error || '创建共享卡失败'; return; }
      const box = document.getElementById('shResult');
      const ta = document.getElementById('shCardJson');
      if (box && ta) {
        box.hidden = false;
        ta.value = JSON.stringify(res.share_card);
        ta.select();
      }
      stEl.textContent = '共享卡已创建（ID: ' + (res.share?.id || '') + '）。';
    };
  }

  async function openAcceptShare() {
    if (typeof window.showModal !== 'function') return;
    window.showModal(
      '<div id="acceptShareModal">'
      + '<div class="connection-heading"><h3>接收好友的 Agent 共享卡</h3><button type="button" data-modal-close aria-label="关闭">×</button></div>'
      + '<p class="hint">粘贴好友发来的共享卡 JSON，接收后可直接挂载到当前会话并 @ 它调用。</p>'
      + '<label>共享卡内容<textarea id="accCardInput" rows="5" placeholder=\'{"id":"ashare_...","token":"...","owner_route_url":"..."}\'></textarea></label>'
      + '<label class="agent-check"><input type="checkbox" id="accJoinCurrent"' + (window.RID ? ' checked' : ' disabled') + '> 接收后立即加入当前会话</label>'
      + '<p id="accStatus" class="hint" role="status"></p>'
      + '<div class="btns"><button type="button" data-modal-close>取消</button><button type="button" class="pri" id="accSubmit">确认接收</button></div>'
      + '</div>'
    );
    document.getElementById('accSubmit').onclick = async () => {
      const stEl = document.getElementById('accStatus');
      let card;
      try { card = JSON.parse((document.getElementById('accCardInput')?.value || '').trim()); }
      catch (_) { stEl.textContent = '共享卡 JSON 格式无效，请完整复制后再粘贴。'; return; }
      const joinCurrent = !!document.getElementById('accJoinCurrent')?.checked && window.RID;
      const [ok, res] = await window.post('/api/shares/accept', {
        share_card: card,
        room_id: joinCurrent ? window.RID : '',
      });
      if (!ok) { stEl.textContent = res?.error || '接收失败'; return; }
      stEl.textContent = '已接收并注册共享 Agent：@' + (res.contact_id || '');
      if (typeof window.refreshContacts === 'function') await window.refreshContacts();
      if (joinCurrent && typeof window.loadState === 'function') await window.loadState();
    };
  }

  async function openApprovals() {
    if (typeof window.showModal !== 'function') return;
    const [ok, data] = await apiGet('/api/shares');
    if (!ok) {
      window.showModal('<h3>跨账号审批与共享</h3><p class="hint">' + escHtml(data?.error || '无法读取共享状态') + '</p><div class="btns"><button type="button" data-modal-close>关闭</button></div>');
      return;
    }
    const approvals = data.approvals || [];
    const issued = data.issued || [];
    const received = data.received || [];

    const renderApprovalCard = t => {
      if (t.state === 'pending_approval') {
        const stageLabel = t.stage === 'propose_patch' ? '阶段 3 · 生成可审核补丁' : '阶段 2 · 读取指定资料';
        return '<div class="share-card-item">'
          + '<div class="share-card-head"><b>' + escHtml(stageLabel) + ' · 来自 ' + escHtml(t.caller_label || t.caller_account) + '</b><span class="perm-pill is-warn">待审批</span></div>'
          + '<p class="hint">来源会话：' + escHtml(t.room_title || t.room_id) + ' → 本机 @' + escHtml(t.agent_id) + '（消耗你的额度）</p>'
          + '<pre class="message-text">' + escHtml(t.prompt || '') + '</pre>'
          + '<label>本次允许读取的本机文件/目录路径（每行一条，自动排除 .env / 密钥 / .git）<textarea data-app-paths="' + escHtml(t.id) + '" rows="2" placeholder="例如：D:/project/docs/spec.md"></textarea></label>'
          + '<div class="btns" style="justify-content:flex-start">'
          + '<button type="button" class="pri" data-app-allow="' + escHtml(t.id) + '">批准并在沙箱运行</button>'
          + '<button type="button" data-app-deny="' + escHtml(t.id) + '">拒绝此次</button>'
          + '<button type="button" class="danger" data-share-revoke="' + escHtml(t.share_id) + '">撤销对方全部共享</button>'
          + '</div></div>';
      }
      if (t.state === 'pending_review') {
        const res = t.result || {};
        const leaks = res.leak_warnings || [];
        const patches = res.patches || [];
        const leakBanner = leaks.length
          ? '<p class="share-leak-warn">⚠ 敏感内容扫描提示：' + leaks.map(l => escHtml(l.label + '(' + l.snippet + ')')).join('、') + '</p>'
          : '<p class="hint">✓ 敏感扫描通过：未发现常见密钥或本机绝对路径。</p>';
        const patchHtml = patches.map(p =>
          '<label class="agent-check"><input type="checkbox" data-deliv-file="' + escHtml(t.id) + '" value="' + escHtml(p.path) + '" checked>'
          + escHtml(p.path) + ' (+' + Number(p.added || 0) + '/-' + Number(p.removed || 0) + ')</label>'
          + '<pre class="message-text">' + escHtml(p.diff || '') + '</pre>'
        ).join('');
        return '<div class="share-card-item">'
          + '<div class="share-card-head"><b>审核并发送结果 · 发给 ' + escHtml(t.caller_label || t.caller_account) + '</b><span class="perm-pill is-accent">待审核外发</span></div>'
          + leakBanner
          + (res.text ? '<details open><summary>文字说明</summary><pre class="message-text">' + escHtml(res.text) + '</pre></details>' : '')
          + patchHtml
          + '<div class="btns" style="justify-content:flex-start">'
          + '<button type="button" class="pri" data-deliv-ok="' + escHtml(t.id) + '">确认发给对方</button>'
          + '<button type="button" class="danger" data-deliv-drop="' + escHtml(t.id) + '">丢弃结果</button>'
          + '</div></div>';
      }
      return '<div class="share-card-item"><b>' + escHtml(t.id) + '</b> · ' + escHtml(t.state) + '</div>';
    };

    const renderIssued = s =>
      '<div class="agent-room-row"><span><b>' + escHtml(s.agent_label || s.agent_id) + ' → ' + escHtml(s.grantee_label || s.grantee_account) + '</b>'
      + '<small>' + escHtml(s.preset_label || s.preset) + ' · 今日 ' + Number(s.today_used || 0) + '/' + Number(s.daily_limit || 20)
      + ' · ' + (s.revoked ? '已撤销' : (s.expired ? '已过期' : '生效至 ' + fmtTime(s.expires_at))) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" class="danger" data-share-revoke="' + escHtml(s.id) + '">立即撤权</button>')
      + '</div>';

    const renderReceived = s =>
      '<div class="agent-room-row"><span><b>' + escHtml(s.display_label || s.agent_label) + '</b>'
      + '<small>归属：' + escHtml(s.owner_label || s.owner_account) + ' · @' + escHtml(s.contact_id || '') + ' · '
      + (s.revoked ? '已撤销' : (s.expired ? '已过期' : '有效')) + '</small></span>'
      + (s.revoked ? '' : '<button type="button" data-share-revoke="' + escHtml(s.id) + '">断开共享</button>')
      + '</div>';

    window.showModal(
      '<div id="shareApprovalsModal">'
      + '<div class="connection-heading"><h3>跨账号共享与审批中心</h3><button type="button" data-modal-close aria-label="关闭">×</button></div>'
      + '<div class="btns" style="justify-content:flex-start;margin-bottom:10px">'
      + '<button type="button" class="pri" id="apNewShare">+ 共享我的 Agent</button>'
      + '<button type="button" id="apAcceptShare">接收共享卡</button>'
      + '<button type="button" id="apFriends">好友管理</button>'
      + '<button type="button" id="apAudit">查看审计日志</button>'
      + '</div>'
      + '<h4>待审批 / 待审核外发（' + approvals.length + '）</h4>'
      + (approvals.length ? approvals.map(renderApprovalCard).join('') : '<p class="hint">当前没有待处理的跨账号审批或待审核补丁。</p>')
      + '<h4>我共享出去的 Agent（' + issued.length + '）</h4>'
      + (issued.length ? issued.map(renderIssued).join('') : '<p class="hint">尚未向好友共享任何本机 Agent。</p>')
      + '<h4>我收到的共享 Agent（' + received.length + '）</h4>'
      + (received.length ? received.map(renderReceived).join('') : '<p class="hint">尚未接收好友共享的 Agent。</p>')
      + '<p id="apStatus" class="hint" role="status"></p>'
      + '<div class="btns"><button type="button" data-modal-close>关闭</button></div>'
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
        '<h3>跨账号共享审计日志</h3>'
        + (rows.length
          ? '<pre class="message-text">' + escHtml(rows.map(r => `[${r.time || ''}] ${r.event} · share=${r.share_id || ''} task=${r.task_id || ''}`).join('\n')) + '</pre>'
          : '<p class="hint">暂无审计记录。</p>')
        + '<div class="btns"><button type="button" id="audBack">返回</button><button type="button" data-modal-close>关闭</button></div>'
      );
      document.getElementById('audBack').onclick = () => openApprovals();
    };

    document.querySelectorAll('[data-app-allow]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.appAllow;
        const rawPaths = (document.querySelector('[data-app-paths="' + tid + '"]')?.value || '')
          .split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        const [aOk, res] = await window.post('/api/shares/approve', { id: tid, allow: true, approved_paths: rawPaths });
        if (!aOk) { statusEl.textContent = res?.error || '批准失败'; return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-app-deny]').forEach(btn => {
      btn.onclick = async () => {
        const [aOk, res] = await window.post('/api/shares/approve', { id: btn.dataset.appDeny, allow: false });
        if (!aOk) { statusEl.textContent = res?.error || '操作失败'; return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-ok]').forEach(btn => {
      btn.onclick = async () => {
        const tid = btn.dataset.delivOk;
        const files = [...document.querySelectorAll('[data-deliv-file="' + tid + '"]:checked')].map(i => i.value);
        const [dOk, res] = await window.post('/api/shares/deliver', { id: tid, deliver: true, selected_files: files, include_text: true });
        if (!dOk) { statusEl.textContent = res?.error || '发送失败'; return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-deliv-drop]').forEach(btn => {
      btn.onclick = async () => {
        const [dOk, res] = await window.post('/api/shares/deliver', { id: btn.dataset.delivDrop, deliver: false });
        if (!dOk) { statusEl.textContent = res?.error || '操作失败'; return; }
        openApprovals();
      };
    });
    document.querySelectorAll('[data-share-revoke]').forEach(btn => {
      btn.onclick = async () => {
        const [rOk, res] = await window.post('/api/shares/revoke', { id: btn.dataset.shareRevoke });
        if (!rOk) { statusEl.textContent = res?.error || '撤权失败'; return; }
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
    const errHint = ok ? '' : '<p class="hint">' + escHtml(res?.error || '请先登录 AnY 云账号以管理好友。') + '</p>';

    window.showModal(
      '<div id="friendsModal">'
      + '<div class="connection-heading"><h3>云账号好友与定向邀请</h3><button type="button" data-modal-close aria-label="关闭">×</button></div>'
      + errHint
      + '<div class="hc-input-inline"><input id="frAddTarget" placeholder="输入对方用户名 (@handle) 或账号 ID"><button type="button" class="pri" id="frSendBtn">发送好友申请</button></div>'
      + (incoming.length
        ? '<h4>待处理好友申请（' + incoming.length + '）</h4>'
          + incoming.map(r => '<div class="agent-room-row"><span><b>' + escHtml(r.display_name || r.handle || r.from_account) + '</b><small>' + escHtml(r.message || '请求加为好友') + '</small></span>'
            + '<div class="btns" style="margin:0"><button type="button" class="pri" data-fr-acc="' + escHtml(r.id) + '">同意</button><button type="button" data-fr-rej="' + escHtml(r.id) + '">拒绝</button></div></div>').join('')
        : '')
      + '<h4>我的好友（' + friends.length + '）</h4>'
      + (friends.length
        ? friends.map(f => '<div class="agent-room-row"><span><b>' + escHtml(f.display_name || f.handle || f.account_id) + '</b><small>@' + escHtml(f.handle || f.account_id) + '</small></span>'
          + '<div class="btns" style="margin:0">'
          + '<button type="button" data-fr-share="' + escHtml(f.handle || f.account_id) + '">共享 Agent</button>'
          + (window.RID ? '<button type="button" data-fr-inv="' + escHtml(f.handle || f.account_id) + '">邀请进本房</button>' : '')
          + '</div></div>').join('')
        : '<p class="hint">暂无好友。</p>')
      + '<details style="margin-top:12px"><summary>兑换好友发来的定向房间邀请码（dinv_…）</summary>'
      + '<div class="hc-input-inline" style="margin-top:8px"><input id="frRedeemCode" placeholder="粘贴 dinv_ 邀请码"><button type="button" id="frRedeemBtn">兑换</button></div></details>'
      + '<p id="frStatus" class="hint" role="status"></p>'
      + '<div class="btns">'
      + '<button type="button" id="frExtWizard">外部 Agent 接入向导</button>'
      + '<button type="button" data-modal-close>关闭</button>'
      + '</div></div>'
    );

    const stEl = document.getElementById('frStatus');
    document.getElementById('frSendBtn').onclick = async () => {
      const target = (document.getElementById('frAddTarget')?.value || '').trim();
      if (!target) return;
      const [sOk, sRes] = await window.post('/api/social/friends/request', { target });
      stEl.textContent = sOk ? '已发送好友申请。' : (sRes?.error || '发送失败');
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
        stEl.textContent = iOk ? ('已生成定向邀请码：' + (iRes.code || '')) : (iRes?.error || '邀请失败');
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
        stEl.textContent = rOk ? ('兑换成功，已加入会话：' + (rRes.room_title || rRes.room || '')) : (rRes?.error || '兑换失败');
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
