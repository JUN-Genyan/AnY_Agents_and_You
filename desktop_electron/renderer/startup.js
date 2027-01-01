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

  let currentLang = (() => {
    try {
      const pref = localStorage.getItem('any_lang') || localStorage.getItem('cojam_lang') || 'auto';
      if (pref === 'en' || pref === 'zh-CN') return pref;
    } catch {}
    return String(navigator.language || '').toLowerCase().startsWith('zh') ? 'zh-CN' : 'en';
  })();
  const tr = (zh, en) => (currentLang === 'en' ? en : zh);

  function applyStaticLang() {
    rootEl.lang = currentLang;
    const isEn = currentLang === 'en';
    document.querySelectorAll('[data-i18n-en]').forEach(el => {
      if (el.dataset.i18nZh === undefined) el.dataset.i18nZh = el.textContent;
      el.textContent = isEn ? el.dataset.i18nEn : el.dataset.i18nZh;
    });
    document.querySelectorAll('[data-i18n-aria-en]').forEach(el => {
      if (el.dataset.i18nAriaZh === undefined) el.dataset.i18nAriaZh = el.getAttribute('aria-label') || '';
      el.setAttribute('aria-label', isEn ? el.dataset.i18nAriaEn : el.dataset.i18nAriaZh);
    });
  }
  applyStaticLang();

  let currentStatus = { phase: 'starting', message: tr('正在连接本机核心…', 'Connecting to local core…') };
  let slowTimer = null;
  let copyResetTimer = null;
  let retrying = false;

  function setStepState(stepName, state) {
    const item = bootSteps?.querySelector(`[data-step="${stepName}"]`);
    if (item) item.dataset.state = state;
  }

  function isReconnectMessage(status) {
    if (status?.reconnecting) return true;
    return /中断|重连|reconnect|disconnect/i.test(String(status?.message || ''));
  }

  function buildDiagnosis(message) {
    const text = String(message || '');
    if (/C101|另一份\s*AnY|another AnY/i.test(text)) {
      return {
        title: tr('已有另一份 AnY 正在运行', 'Another AnY instance is running'),
        hint: tr('请先退出已打开的旧窗口或后台进程。', 'Close any existing AnY window or background process first.'),
      };
    }
    if (/C102|端口|占用|port/i.test(text)) {
      return {
        title: tr('本地服务端口冲突', 'Local service port conflict'),
        hint: tr('默认本地端口可能被其他进程占用。', 'The default local port may be in use by another process.'),
      };
    }
    if (/C103|版本|version/i.test(text)) {
      return {
        title: tr('核心版本不一致', 'Core version mismatch'),
        hint: tr('请先完全退出后台旧版 AnY 进程。', 'Quit any older AnY background process and retry.'),
      };
    }
    if (/C105|超时|无法启动|找不到|timed out|failed to start/i.test(text)) {
      return {
        title: tr('本机核心未能启动', 'Local core failed to start'),
        hint: tr('可能受初始化耗时、杀软拦截或环境缺失影响。', 'This may be caused by slow initialization, security software, or a missing runtime.'),
      };
    }
    return {
      title: tr('本机核心连接失败', 'Unable to connect to local core'),
      hint: tr('可重试或查看日志排查。', 'Try reconnecting or open the logs for details.'),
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
    if (status?.lang === 'en' || status?.lang === 'zh-CN') {
      if (status.lang !== currentLang) {
        currentLang = status.lang;
        applyStaticLang();
      }
    }
    const phase = status?.phase === 'ready' || status?.phase === 'error' ? status.phase : 'starting';
    const message = String(status?.message || (phase === 'ready' ? tr('本机核心已连接', 'Local core connected') : tr('正在连接本机核心…', 'Connecting to local core…')));
    currentStatus = { phase, message, reconnecting: Boolean(status?.reconnecting) };

    document.body.dataset.phase = phase;
    phaseBadge.dataset.phase = phase;
    statusLine.textContent = message;
    showInlineFeedback('');

    if (phase === 'starting') {
      const reconnecting = isReconnectMessage(currentStatus);
      phaseBadge.textContent = reconnecting ? tr('重连中', 'Reconnecting') : tr('启动中', 'Starting');
      heading.textContent = reconnecting ? tr('正在重新连接本机核心', 'Reconnecting to Local Core') : tr('正在启动 AnY 工作台', 'Starting AnY Workbench');
      subTitle.textContent = reconnecting ? tr('正在自动恢复连接', 'Restoring connection automatically') : '';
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
      phaseBadge.textContent = tr('已就绪', 'Ready');
      heading.textContent = tr('本机核心已连接', 'Local Core Connected');
      subTitle.textContent = tr('正在进入桌面工作区…', 'Opening desktop workbench…');
      setStepState('env', 'done');
      setStepState('auth', 'done');
      setStepState('ui', 'active');
      diagnosisBox.hidden = true;
      actions.hidden = true;
      return;
    }

    // phase === 'error'
    phaseBadge.textContent = tr('连接异常', 'Error');
    heading.textContent = tr('无法连接 AnY 本机核心', 'Cannot Connect to AnY Local Core');
    subTitle.textContent = '';
    const isAuthOrVerifyError = /C101|C103|C104|版本|身份|另一份|version|identity|another/i.test(message);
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
    if (retrying || currentStatus.phase !== 'error' || !window.anyDesktop?.retry) return;
    retrying = true;
    retryBtn.disabled = true;
    showInlineFeedback('');
    try {
      await window.anyDesktop.retry();
    } catch (err) {
      retrying = false;
      retryBtn.disabled = false;
      showInlineFeedback(err?.message || tr('重试请求失败，请再试一次。', 'Retry failed. Please try again.'));
    }
  }

  async function triggerOpenLogs() {
    if (!window.anyDesktop?.openLogs) return;
    showInlineFeedback('');
    try {
      const opened = await window.anyDesktop.openLogs();
      if (opened === false) {
        showInlineFeedback(tr('暂时没有找到可打开的本机日志文件。', 'No local log file is available to open yet.'));
      }
    } catch {
      showInlineFeedback(tr('无法打开本机日志文件。', 'Unable to open local log file.'));
    }
  }

  async function triggerCopyDiagnosis() {
    const payload = [
      tr('AnY Desktop 诊断信息', 'AnY Desktop Diagnostics'),
      `${tr('时间', 'Time')}: ${new Date().toISOString()}`,
      `${tr('状态', 'Phase')}: ${currentStatus.phase}`,
      `${tr('建议', 'Suggestion')}: ${diagnosisTitle.textContent} - ${diagnosisHint.textContent}`,
    ].join('\n');
    try {
      await navigator.clipboard.writeText(payload);
      copyDiagBtn.textContent = tr('已复制', 'Copied');
      clearTimeout(copyResetTimer);
      copyResetTimer = setTimeout(() => {
        copyDiagBtn.textContent = tr('复制诊断信息', 'Copy Diagnostics');
      }, 1800);
    } catch {
      showInlineFeedback(tr('无法自动复制到剪贴板，请直接选中上方文字复制。', 'Unable to copy automatically. Select and copy the text above.'));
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

  if (window.anyDesktop?.getLang) {
    window.anyDesktop.getLang().then(info => {
      if (info && (info.lang === 'en' || info.lang === 'zh-CN') && info.lang !== currentLang) {
        currentLang = info.lang;
        applyStaticLang();
        render(currentStatus);
      }
    }).catch(() => {});
  }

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
