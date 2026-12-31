(() => {
  const rootEl = document.documentElement;
  const darkMedia = typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;
  const effectiveTheme = () => {
    const explicit = rootEl.dataset.theme;
    if (explicit === 'dark' || explicit === 'light') return explicit;
    return darkMedia?.matches ? 'dark' : 'light';
  };
  const syncStartupTheme = () => {
    window.anyDesktop?.syncTheme?.(effectiveTheme());
  };
  syncStartupTheme();
  darkMedia?.addEventListener?.('change', syncStartupTheme);

  const statusLine = document.getElementById('status');
  const heading = document.getElementById('startupHeading');
  const subTitle = document.getElementById('startupSub');
  const phaseBadge = document.getElementById('phaseBadge');
  const bootSteps = document.getElementById('bootSteps');
  const diagnosisBox = document.getElementById('diagnosis');
  const diagnosisTitle = document.getElementById('diagnosisTitle');
  const diagnosisHint = document.getElementById('diagnosisHint');
  const inlineFeedback = document.getElementById('inlineFeedback');
  const actions = document.getElementById('actions');
  const retryBtn = document.getElementById('retry');
  const logsBtn = document.getElementById('logs');
  const copyDiagBtn = document.getElementById('copyDiag');
  const slowHint = document.getElementById('slowHint');
  const slowLogsBtn = document.getElementById('slowLogs');

  let currentStatus = { phase: 'starting', message: '正在连接本机核心…' };
  let slowTimer = null;
  let copyResetTimer = null;
  let retrying = false;

  function setStepState(stepName, state) {
    const item = bootSteps?.querySelector(`[data-step="${stepName}"]`);
    if (item) item.dataset.state = state;
  }

  function isReconnectMessage(message) {
    return /中断|重连/.test(String(message || ''));
  }

  function buildDiagnosis(message) {
    const text = String(message || '');
    if (/另一份\s*AnY/.test(text)) {
      return {
        title: '已有另一份 AnY 正在运行',
        hint: '请先退出已打开的旧窗口或后台进程。',
      };
    }
    if (/端口|占用/.test(text)) {
      return {
        title: '本地服务端口冲突',
        hint: '默认本地端口可能被其他进程占用。',
      };
    }
    if (/版本/.test(text)) {
      return {
        title: '核心版本不一致',
        hint: '请先完全退出后台旧版 AnY 进程。',
      };
    }
    if (/超时|无法启动|找不到/.test(text)) {
      return {
        title: '本机核心未能启动',
        hint: '可能受初始化耗时、杀软拦截或环境缺失影响。',
      };
    }
    return {
      title: '本机核心连接失败',
      hint: '可重试或查看日志排查。',
    };
  }

  function clearSlowTimer() {
    if (slowTimer !== null) {
      clearTimeout(slowTimer);
      slowTimer = null;
    }
  }

  function scheduleSlowHint() {
    clearSlowTimer();
    slowHint.hidden = true;
    slowTimer = setTimeout(() => {
      if (currentStatus.phase === 'starting') {
        slowHint.hidden = false;
      }
    }, 6000);
  }

  function showInlineFeedback(text) {
    if (!text) {
      inlineFeedback.hidden = true;
      inlineFeedback.textContent = '';
      return;
    }
    inlineFeedback.textContent = text;
    inlineFeedback.hidden = false;
  }

  function render(status) {
    const phase = status?.phase === 'ready' || status?.phase === 'error' ? status.phase : 'starting';
    const message = String(status?.message || (phase === 'ready' ? '本机核心已连接' : '正在连接本机核心…'));
    currentStatus = { phase, message };

    document.body.dataset.phase = phase;
    phaseBadge.dataset.phase = phase;
    statusLine.textContent = message;
    showInlineFeedback('');

    if (phase === 'starting') {
      const reconnecting = isReconnectMessage(message);
      phaseBadge.textContent = reconnecting ? '重连中' : '启动中';
      heading.textContent = reconnecting ? '正在重新连接本机核心' : '正在启动 AnY 工作台';
      subTitle.textContent = reconnecting ? '正在自动恢复连接' : '';
      setStepState('env', reconnecting ? 'done' : 'active');
      setStepState('auth', reconnecting ? 'active' : 'pending');
      setStepState('ui', 'pending');
      diagnosisBox.hidden = true;
      actions.hidden = true;
      retryBtn.disabled = false;
      retrying = false;
      scheduleSlowHint();
      return;
    }

    clearSlowTimer();
    slowHint.hidden = true;

    if (phase === 'ready') {
      phaseBadge.textContent = '已就绪';
      heading.textContent = '本机核心已连接';
      subTitle.textContent = '正在进入桌面工作区…';
      setStepState('env', 'done');
      setStepState('auth', 'done');
      setStepState('ui', 'active');
      diagnosisBox.hidden = true;
      actions.hidden = true;
      return;
    }

    // phase === 'error'
    phaseBadge.textContent = '连接异常';
    heading.textContent = '无法连接 AnY 本机核心';
    subTitle.textContent = '';
    const isAuthOrVerifyError = /版本|身份|另一份/.test(message);
    setStepState('env', isAuthOrVerifyError ? 'done' : 'error');
    setStepState('auth', isAuthOrVerifyError ? 'error' : 'pending');
    setStepState('ui', 'pending');

    const diag = buildDiagnosis(message);
    diagnosisTitle.textContent = diag.title;
    diagnosisHint.textContent = diag.hint;
    diagnosisBox.hidden = false;
    actions.hidden = false;
    retryBtn.disabled = false;
    retrying = false;
  }

  async function triggerRetry() {
    if (retrying || !window.anyDesktop?.retry) return;
    retrying = true;
    retryBtn.disabled = true;
    showInlineFeedback('');
    try {
      const next = await window.anyDesktop.retry();
      if (next && next.phase) render(next);
    } catch (err) {
      showInlineFeedback(err?.message || '重试请求失败，请再试一次。');
    } finally {
      retrying = false;
      if (currentStatus.phase === 'error') retryBtn.disabled = false;
    }
  }

  async function triggerOpenLogs() {
    if (!window.anyDesktop?.openLogs) return;
    showInlineFeedback('');
    try {
      const opened = await window.anyDesktop.openLogs();
      if (opened === false) {
        showInlineFeedback('暂时没有找到可打开的本机日志文件。');
      }
    } catch {
      showInlineFeedback('无法打开本机日志文件。');
    }
  }

  async function triggerCopyDiagnosis() {
    const safeMsg = String(currentStatus.message || '')
      .replace(/\b(?:dev|ws|inv|dinv|any_acct|ashare)_[A-Za-z0-9._-]{6,}/g, '[已脱敏]')
      .replace(/https?:\/\/[a-z0-9.-]+\.sslip\.io(?::\d+)?/gi, '[官方云中继]');
    const payload = [
      'AnY Desktop 脱敏诊断信息',
      `时间: ${new Date().toISOString()}`,
      `状态: ${currentStatus.phase}`,
      `详情: ${safeMsg}`,
      `建议: ${diagnosisTitle.textContent} - ${diagnosisHint.textContent}`,
    ].join('\n');
    try {
      await navigator.clipboard.writeText(payload);
      copyDiagBtn.textContent = '已复制';
      clearTimeout(copyResetTimer);
      copyResetTimer = setTimeout(() => {
        copyDiagBtn.textContent = '复制诊断信息';
      }, 1800);
    } catch {
      showInlineFeedback('无法自动复制到剪贴板，请直接选中上方文字复制。');
    }
  }

  retryBtn?.addEventListener('click', triggerRetry);
  logsBtn?.addEventListener('click', triggerOpenLogs);
  slowLogsBtn?.addEventListener('click', triggerOpenLogs);
  copyDiagBtn?.addEventListener('click', triggerCopyDiagnosis);

  window.addEventListener('keydown', event => {
    if (currentStatus.phase !== 'error') return;
    if (event.key === 'Enter' && document.activeElement?.tagName !== 'BUTTON') {
      event.preventDefault();
      triggerRetry();
    } else if ((event.key === 'r' || event.key === 'R') && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      triggerRetry();
    }
  });

  const unsubscribe = window.anyDesktop?.onStatus?.(render);
  window.addEventListener('beforeunload', () => {
    clearSlowTimer();
    clearTimeout(copyResetTimer);
    if (typeof unsubscribe === 'function') unsubscribe();
  });

  if (window.anyDesktop?.getStatus) {
    window.anyDesktop.getStatus().then(render).catch(() => {});
  }
})();
