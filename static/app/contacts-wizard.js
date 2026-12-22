// Desktop Web enhancement: distinguish account contacts vs guests vs external Agent onboarding stages,
// and expose real loopback connectivity probe for external Agents.
(() => {
  if (typeof document === 'undefined' || typeof window === 'undefined') return;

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
        ? (info.identity_badge + ' · ' + info.stage_label)
        : info.identity_badge;
      badge.textContent = label;
      badge.dataset.identityKind = info.identity_kind;
    });
  }

  async function openExternalAgentWizard(prefillId = '') {
    if (typeof window.showModal !== 'function') return;
    await refreshContactStatuses();
    const agents = [...statusMap.values()].filter(c => c.identity_kind === 'external_agent');
    window.showModal(
      '<h3>外部 Agent 接入向导</h3>'
      + '<p class="hint">分阶段真实检测：已保存 → 等待对方接入 → 已连接 → 自动接收已启动 → 测试回复成功。</p>'
      + '<div class="field-row"><label for="extWizName">Agent 名称或已有 ID</label>'
      + '<input id="extWizName" value="' + escHtml(prefillId) + '" placeholder="例如：办公室 Codex"></div>'
      + '<div class="btns" style="justify-content:flex-start">'
      + '<button type="button" class="pri" id="extWizOnboard">生成接入命令</button>'
      + '<button type="button" id="extWizProbe">发送环回探针测试</button>'
      + '<button type="button" class="danger" id="extWizRevoke">撤销凭据</button>'
      + '</div>'
      + '<pre id="extWizCmd" class="message-text" hidden></pre>'
      + '<p id="extWizStatus" class="hint" role="status"></p>'
      + (agents.length
        ? '<div class="settings-group"><h4>已有外部 Agent 状态</h4>'
          + agents.map(a => '<div class="ext-item"><div class="ext-item-top"><b>' + escHtml(a.label) + '</b>'
            + '<span class="ext-badge">' + escHtml(a.id) + '</span>'
            + '<span class="ext-badge">' + escHtml(a.stage_label) + '</span>'
            + '<button type="button" data-wiz-pick="' + escHtml(a.id) + '">选中</button></div></div>').join('')
          + '</div>'
        : '')
      + '<div class="btns"><button type="button" data-modal-close>关闭</button></div>'
    );
    const nameEl = document.getElementById('extWizName');
    const cmdEl = document.getElementById('extWizCmd');
    const stEl = document.getElementById('extWizStatus');
    document.querySelectorAll('[data-wiz-pick]').forEach(btn => {
      btn.onclick = () => { if (nameEl) nameEl.value = btn.dataset.wizPick; };
    });
    document.getElementById('extWizOnboard').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = '请填写外部 Agent 名称或 ID。'; return; }
      stEl.textContent = '正在生成执行端凭据…';
      const [ok, res] = await window.post('/api/contacts/onboard', { id: target, room: window.RID || '' });
      if (!ok) { stEl.textContent = res?.error || '生成失败'; return; }
      if (nameEl) nameEl.value = res.id;
      if (cmdEl) { cmdEl.hidden = false; cmdEl.textContent = res.command || ''; }
      stEl.textContent = '当前阶段：' + (res.stage_label || '等待对方接入') + '。请在对方设备运行上方命令后点击「发送环回探针测试」。';
      void refreshContactStatuses();
    };
    document.getElementById('extWizProbe').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = '请先输入或选中外部 Agent ID。'; return; }
      stEl.textContent = '正在发送环回探针并等待对方真实回复…';
      const [ok, res] = await window.post('/api/contacts/probe', { id: target, room: window.RID || '', timeout: 8 });
      stEl.textContent = ok && res?.verified
        ? ('探针通过！阶段：测试回复成功（耗时 ' + (res.latency_ms || 0) + ' ms）。')
        : ('未通过（阶段：' + (res?.stage_label || '未连接') + '）：' + (res?.error || '未收到回复'));
      void refreshContactStatuses();
    };
    document.getElementById('extWizRevoke').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = '请先输入或选中外部 Agent ID。'; return; }
      const [ok, res] = await window.post('/api/contacts/revoke', { id: target });
      stEl.textContent = ok ? ('已撤销凭据，当前阶段重置为「' + (res?.stage_label || '已保存') + '」。') : (res?.error || '撤销失败');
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
