// Desktop Web enhancement: distinguish account contacts vs guests vs external Agent onboarding stages,
// and expose real loopback connectivity probe for external Agents.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

  const tr = (zh, en) => (typeof window.anyTr === 'function' ? window.anyTr(zh, en) : zh);
  const trStage = label => {
    const map = {
      '已保存': 'Saved',
      '等待对方接入': 'Waiting for connection',
      '已连接': 'Connected',
      '自动接收已启动': 'Auto-receive active',
      '测试回复成功': 'Test reply verified',
      '未连接': 'Not connected',
      '外部 Agent': 'External Agent',
      '本机 Agent': 'Local Agent',
      '云账号': 'Account',
      '账号联系人': 'Account',
      '访客': 'Guest',
    };
    return map[label] ? tr(label, map[label]) : (label || '');
  };
  const escHtml = value => (typeof window.esc === 'function'
    ? window.esc(value)
    : String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])));

  let statusMap = new Map();

  async function refreshContactStatuses() {
    try {
      const resp = await fetch('/api/contacts/status', { cache: 'no-store' });
      if (!resp.ok) return;
      const data = await resp.json();
      const next = new Map();
      for (const row of (data.contacts || [])) next.set(row.id, row);
      statusMap = next;
      decorateContactList();
    } catch (_) {}
  }

  function decorateContactList() {
    const list = document.getElementById('contactList');
    if (!list || !statusMap.size) return;
    list.querySelectorAll('li[data-id], button[data-id], [data-contact-id]').forEach(node => {
      const cid = node.dataset.id || node.dataset.contactId;
      const info = cid && statusMap.get(cid);
      if (!info) return;
      let badge = node.querySelector('.any-identity-badge');
      if (!badge) {
        badge = document.createElement('span');
        badge.className = 'any-identity-badge ext-badge';
        node.appendChild(badge);
      }
      const label = info.identity_kind === 'external_agent'
        ? (trStage(info.identity_badge) + ' · ' + trStage(info.stage_label))
        : trStage(info.identity_badge);
      badge.textContent = label;
      badge.dataset.identityKind = info.identity_kind;
    });
  }

  async function openExternalAgentWizard(prefillId = '') {
    if (typeof window.showModal !== 'function') return;
    await refreshContactStatuses();
    const agents = [...statusMap.values()].filter(c => c.identity_kind === 'external_agent');
    window.showModal(
      '<h3>' + tr('外部 Agent 接入向导', 'External Agent Connection Wizard') + '</h3>'
      + '<p class="hint">' + tr('分阶段真实检测：已保存 → 等待对方接入 → 已连接 → 自动接收已启动 → 测试回复成功。', 'Real staged verification: Saved → Waiting for connection → Connected → Auto-receive active → Test reply verified.') + '</p>'
      + '<div class="field-row"><label for="extWizName">' + tr('Agent 名称或已有 ID', 'Agent Name or Existing ID') + '</label>'
      + '<input id="extWizName" value="' + escHtml(prefillId) + '" placeholder="' + escHtml(tr('例如：办公室 Codex', 'e.g. Office Codex')) + '"></div>'
      + '<div class="btns" style="justify-content:flex-start">'
      + '<button type="button" class="pri" id="extWizOnboard">' + tr('生成接入命令', 'Generate Connect Command') + '</button>'
      + '<button type="button" id="extWizProbe">' + tr('发送环回探针测试', 'Run Loopback Probe') + '</button>'
      + '<button type="button" class="danger" id="extWizRevoke">' + tr('撤销凭据', 'Revoke Credentials') + '</button>'
      + '</div>'
      + '<pre id="extWizCmd" class="message-text" hidden></pre>'
      + '<p id="extWizStatus" class="hint" role="status"></p>'
      + (agents.length
        ? '<div class="settings-group"><h4>' + tr('已有外部 Agent 状态', 'Existing External Agents') + '</h4>'
          + agents.map(a => '<div class="ext-item"><div class="ext-item-top"><b>' + escHtml(a.label) + '</b>'
            + '<span class="ext-badge">' + escHtml(a.id) + '</span>'
            + '<span class="ext-badge">' + escHtml(trStage(a.stage_label)) + '</span>'
            + '<button type="button" data-wiz-pick="' + escHtml(a.id) + '">' + tr('选中', 'Select') + '</button></div></div>').join('')
          + '</div>'
        : '')
      + '<div class="btns"><button type="button" data-modal-close>' + tr('关闭', 'Close') + '</button></div>'
    );
    const nameEl = document.getElementById('extWizName');
    const cmdEl = document.getElementById('extWizCmd');
    const stEl = document.getElementById('extWizStatus');
    document.querySelectorAll('[data-wiz-pick]').forEach(btn => {
      btn.onclick = () => { if (nameEl) nameEl.value = btn.dataset.wizPick; };
    });
    document.getElementById('extWizOnboard').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = tr('请填写外部 Agent 名称或 ID。', 'Enter an external Agent name or ID.'); return; }
      stEl.textContent = tr('正在生成执行端凭据…', 'Generating endpoint credentials…');
      const [ok, res] = await window.post('/api/contacts/onboard', { id: target, room: window.RID || '' });
      if (!ok) { stEl.textContent = res?.error || tr('生成失败', 'Generation failed'); return; }
      if (nameEl) nameEl.value = res.id;
      if (cmdEl) { cmdEl.hidden = false; cmdEl.textContent = res.command || ''; }
      stEl.textContent = tr('当前阶段：', 'Stage: ') + trStage(res.stage_label || '等待对方接入') + tr('。请在对方设备运行上方命令后点击「发送环回探针测试」。', '. Run the command above on the remote device, then click "Run Loopback Probe".');
      void refreshContactStatuses();
    };
    document.getElementById('extWizProbe').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = tr('请先输入或选中外部 Agent ID。', 'Enter or select an external Agent ID first.'); return; }
      stEl.textContent = tr('正在发送环回探针并等待对方真实回复…', 'Sending loopback probe and waiting for a live reply…');
      const [ok, res] = await window.post('/api/contacts/probe', { id: target, room: window.RID || '', timeout: 8 });
      stEl.textContent = ok && res?.verified
        ? (tr('探针通过！阶段：测试回复成功（耗时 ', 'Probe passed! Stage: Test reply verified (') + (res.latency_ms || 0) + tr(' ms）。', ' ms).'))
        : (tr('未通过（阶段：', 'Probe failed (stage: ') + trStage(res?.stage_label || '未连接') + tr('）：', '): ') + (res?.error || tr('未收到回复', 'No reply received')));
      void refreshContactStatuses();
    };
    document.getElementById('extWizRevoke').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = tr('请先输入或选中外部 Agent ID。', 'Enter or select an external Agent ID first.'); return; }
      const [ok, res] = await window.post('/api/contacts/revoke', { id: target });
      stEl.textContent = ok ? (tr('已撤销凭据，当前阶段重置为「', 'Credentials revoked. Stage reset to "') + trStage(res?.stage_label || '已保存') + tr('」。', '".')) : (res?.error || tr('撤销失败', 'Revoke failed'));
      void refreshContactStatuses();
    };
  }

  window.anyContactsWizard = {
    refresh: refreshContactStatuses,
    open: openExternalAgentWizard,
    getStatus: id => statusMap.get(id) || null,
  };

  setTimeout(() => { void refreshContactStatuses(); }, 1000);
  setInterval(() => { if (!document.hidden) void refreshContactStatuses(); }, 15000);
})();
