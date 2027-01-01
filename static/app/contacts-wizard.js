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
        ? (trStage(info.identity_badge) + ' · ' + trStage(info.stage_label) + (info.historical_verified ? tr('（历史已验证）', ' (previously verified)') : ''))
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
      '<div id="extAgentWizardModal">'
      + '<h3>' + tr('远程 AI（成员连接端）接入向导', 'Remote AI (Member Connector) Wizard') + (typeof helpTip === 'function' ? helpTip('harness-connect') : '') + '</h3>'
      + '<ol class="hint" style="margin:6px 0 12px;padding-left:20px">'
      + '<li>' + tr('【本机】填写名称并点击「生成接入命令」（含一次性凭据，仅在当前弹窗展示，关闭即清空）。', '[This PC] Enter a name and click Generate Connect Command (cleared when you close this dialog).') + '</li>'
      + '<li>' + tr('【另一台电脑】运行命令并用 --workdir 指定那台电脑的工作目录。', '[Other PC] Run the command and set --workdir to the folder on that machine.') + '</li>'
      + '<li>' + tr('【本机】将该联系人加入会话并设置权限，确认显示在线后点击「发送环回探针测试」。', '[This PC] Add the contact to a session, check online status, then run the loopback probe.') + '</li>'
      + '<li>' + tr('随时可点击「撤销凭据」让旧命令和连接立即失效。', 'Click Revoke Credentials anytime to invalidate the old command immediately.') + '</li>'
      + '</ol>'
      + '<div class="field-row"><label for="extWizName">' + tr('Agent 名称或已有 ID', 'Agent Name or Existing ID') + '</label>'
      + '<input id="extWizName" value="' + escHtml(prefillId) + '" placeholder="' + escHtml(tr('例如：办公室 Codex', 'e.g. Office Codex')) + '"></div>'
      + '<div class="btns" style="justify-content:flex-start">'
      + '<button type="button" class="pri" id="extWizOnboard">' + tr('生成接入命令', 'Generate Connect Command') + '</button>'
      + '<button type="button" id="extWizProbe">' + tr('发送环回探针测试', 'Run Loopback Probe') + '</button>'
      + '<button type="button" class="danger" id="extWizRevoke">' + tr('撤销凭据', 'Revoke Credentials') + '</button>'
      + '</div>'
      + '<div id="extWizCmdWrap" hidden><pre id="extWizCmd" class="message-text"></pre>'
      + '<button type="button" id="extWizCopyCmd">' + tr('复制含凭据命令（请勿发进公开群聊）', 'Copy Command (contains credential)') + '</button></div>'
      + '<p id="extWizStatus" class="hint" role="status"></p>'
      + (agents.length
        ? '<div class="settings-group"><h4>' + tr('已有外部 Agent 状态', 'Existing External Agents') + '</h4>'
          + agents.map(a => '<div class="ext-item"><div class="ext-item-top"><b>' + escHtml(a.label) + '</b>'
            + '<span class="ext-badge">' + escHtml(a.id) + '</span>'
            + '<span class="ext-badge">' + escHtml(trStage(a.stage_label) + (a.historical_verified ? tr('（历史已验证）', ' (previously verified)') : '')) + '</span>'
            + '<button type="button" data-wiz-pick="' + escHtml(a.id) + '">' + tr('选中', 'Select') + '</button></div></div>').join('')
          + '</div>'
        : '')
      + '<div class="btns"><button type="button" data-modal-close>' + tr('关闭并清理命令', 'Close & Clear Command') + '</button></div>'
      + '</div>'
    );
    const nameEl = document.getElementById('extWizName');
    const cmdWrap = document.getElementById('extWizCmdWrap');
    const cmdEl = document.getElementById('extWizCmd');
    const copyCmdBtn = document.getElementById('extWizCopyCmd');
    const stEl = document.getElementById('extWizStatus');
    const clearCmd = () => {
      if (cmdEl) cmdEl.textContent = '';
      if (cmdWrap) cmdWrap.hidden = true;
    };
    window.setModalBeforeClose?.(() => { clearCmd(); return true; });
    if (copyCmdBtn) {
      copyCmdBtn.onclick = async () => {
        if (!cmdEl?.textContent) return;
        const ok = typeof window.copyText === 'function' ? await window.copyText(cmdEl.textContent) : false;
        copyCmdBtn.textContent = ok ? tr('已复制（离开后请妥善保管）', 'Copied') : tr('请手动复制', 'Copy manually');
      };
    }
    document.querySelectorAll('[data-wiz-pick]').forEach(btn => {
      btn.onclick = () => { if (nameEl) nameEl.value = btn.dataset.wizPick; clearCmd(); };
    });
    document.getElementById('extWizOnboard').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = tr('请填写外部 Agent 名称或 ID。', 'Enter an external Agent name or ID.'); return; }
      clearCmd();
      stEl.textContent = tr('正在生成执行端凭据…', 'Generating endpoint credentials…');
      const [ok, res] = await window.post('/api/contacts/onboard', { id: target, room: window.RID || '' });
      if (!ok) { stEl.textContent = res?.error || tr('生成失败', 'Generation failed'); return; }
      if (!cmdEl?.isConnected) return;
      if (nameEl) nameEl.value = res.id;
      if (cmdWrap && cmdEl) { cmdWrap.hidden = false; cmdEl.textContent = res.command || ''; }
      stEl.textContent = tr('阶段：', 'Stage: ') + trStage(res.stage_label || '等待对方接入') + tr('（请勿将含凭据命令写入日志或截图）', ' (do not share in screenshots or logs)');
      void refreshContactStatuses();
    };
    document.getElementById('extWizProbe').onclick = async () => {
      const target = (nameEl?.value || '').trim();
      if (!target) { stEl.textContent = tr('请先输入或选中外部 Agent ID。', 'Enter or select an external Agent ID first.'); return; }
      stEl.textContent = tr('正在发送环回探针并等待对方真实回复…', 'Sending loopback probe and waiting for a live reply…');
      const [ok, res] = await window.post('/api/contacts/probe', { id: target, room: window.RID || '', timeout: 8, ui_lang: tr('zh', 'en') });
      const error = res?.error_en ? tr(res.error, res.error_en) : res?.error;
      stEl.textContent = ok && res?.verified
        ? (tr('探针通过！阶段：测试回复成功（耗时 ', 'Probe passed! Stage: Test reply verified (') + (res.latency_ms || 0) + tr(' ms）。', ' ms).'))
        : (tr('未通过（阶段：', 'Probe failed (stage: ') + trStage(res?.stage_label || '未连接') + tr('）：', '): ') + (error || tr('未收到回复', 'No reply received')));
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
