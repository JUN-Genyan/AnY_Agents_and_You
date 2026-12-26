(() => {
  document.documentElement.classList.add('any-desktop-electron');

  const NAV_COLLAPSE_KEY = 'any_desktop_nav_collapsed';
  const LEGACY_NAV_KEY = 'any_nav_collapsed';
  const isDesktopWidth = () => typeof matchMedia === 'function' && matchMedia('(min-width: 850px)').matches;

  let toastStack = null;
  function ensureToastStack() {
    if (toastStack && toastStack.isConnected) return toastStack;
    if (!document.body) return null;
    toastStack = document.createElement('div');
    toastStack.className = 'any-desktop-toast-stack';
    toastStack.setAttribute('aria-live', 'polite');
    document.body.appendChild(toastStack);
    return toastStack;
  }

  function showToast(message, tone = 'info', duration = 2600) {
    const stack = ensureToastStack();
    if (!stack || !message) return;
    const item = document.createElement('div');
    item.className = 'any-desktop-toast';
    item.dataset.tone = tone;
    item.textContent = message;
    stack.appendChild(item);
    requestAnimationFrame(() => item.classList.add('show'));
    setTimeout(() => {
      item.classList.remove('show');
      setTimeout(() => item.remove(), 220);
    }, duration);
  }

  /* 1. Network vs local-core status pill */
  function initConnectionPill() {
    const actions = document.querySelector('.header-actions');
    const sideToggle = document.getElementById('sideToggleBtn');
    if (!actions || document.getElementById('anyDesktopConnPill')) return;

    const pill = document.createElement('button');
    pill.type = 'button';
    pill.id = 'anyDesktopConnPill';
    pill.className = 'any-desktop-conn-pill';
    pill.innerHTML = '<span class="any-desktop-conn-dot" aria-hidden="true"></span><span class="any-desktop-conn-label">本机核心</span>';
    const labelEl = pill.querySelector('.any-desktop-conn-label');

    let corePhase = 'ready';
    let coreMessage = '本机核心已连接';

    function syncPill() {
      const online = navigator.onLine !== false;
      pill.dataset.net = online ? 'online' : 'offline';
      pill.dataset.core = corePhase;
      if (corePhase === 'error') {
        labelEl.textContent = '核心异常';
        pill.title = `${coreMessage}（点击查看核心状态）`;
      } else if (corePhase === 'starting') {
        labelEl.textContent = '重连核心…';
        pill.title = `${coreMessage}（点击查看核心状态）`;
      } else if (!online) {
        labelEl.textContent = '网络离线 · 本机可用';
        pill.title = '系统报告网络离线，本机核心与本地会话仍可用（点击查看核心状态）';
      } else {
        labelEl.textContent = '本机核心';
        pill.title = '本机核心运行正常（点击查看核心状态）';
      }
    }

    let popover = null;
    function closePopover() {
      if (popover) {
        popover.remove();
        popover = null;
        pill.setAttribute('aria-expanded', 'false');
      }
    }

    async function toggleCorePopover() {
      if (popover && popover.isConnected) {
        closePopover();
        return;
      }
      const info = await window.anyDesktop?.getCoreInfo?.().catch(() => null) || {};
      const version = document.querySelector('meta[name="rt-version"]')?.content || '';
      const online = navigator.onLine !== false;
      const runningCount = typeof ROOMS !== 'undefined' && Array.isArray(ROOMS)
        ? ROOMS.reduce((sum, r) => sum + ((r.running || []).length || 0), 0)
        : 0;
      const box = document.createElement('div');
      box.id = 'anyDesktopCorePopover';
      box.className = 'any-core-popover';
      box.setAttribute('role', 'dialog');
      box.setAttribute('aria-label', '本机核心状态');
      const portText = info.port ? `127.0.0.1:${info.port}` : '连接中';
      box.innerHTML = `<div class="any-core-pop-head"><b>AnY 本机核心</b><span>${version ? 'v' + version : ''}</span></div>`
        + `<div class="any-core-pop-meta"><div>状态：${corePhase === 'ready' ? '运行正常' : corePhase === 'error' ? '异常' : '连接中'}</div>`
        + `<div>地址：${portText}</div>`
        + `<div>网络：${online ? '在线' : '离线（本地可用）'} · 运行中任务：${runningCount}</div></div>`
        + `<div class="any-core-pop-actions">`
        + `<button type="button" data-core-act="logs">打开日志</button>`
        + `<button type="button" data-core-act="datadir">数据目录</button>`
        + `<button type="button" data-core-act="copy">复制诊断</button>`
        + `</div>`;
      box.addEventListener('click', async ev => {
        const btn = ev.target.closest('[data-core-act]');
        if (!btn) return;
        const act = btn.dataset.coreAct;
        if (act === 'logs') {
          window.anyDesktop?.openLogs?.().catch(() => {});
          closePopover();
        } else if (act === 'datadir') {
          window.anyDesktop?.openDataDir?.().catch(() => {});
          closePopover();
        } else if (act === 'copy') {
          const diag = `AnY Desktop ${version}\nPhase: ${corePhase}\nAddress: ${portText}\nOnline: ${online}\nRunning: ${runningCount}\nData: ${info.dataDir || ''}\nLog: ${info.logPath || ''}`;
          try {
            await navigator.clipboard.writeText(diag);
            showToast('已复制诊断信息', 'ok', 1800);
          } catch {
            showToast('复制诊断信息失败', 'warn');
          }
          closePopover();
        }
      });
      document.body.appendChild(box);
      const rect = pill.getBoundingClientRect?.();
      if (rect && rect.right) {
        box.style.top = Math.round(rect.bottom + 8) + 'px';
        box.style.right = Math.max(12, Math.round((window.innerWidth || 1280) - rect.right)) + 'px';
      }
      popover = box;
      pill.setAttribute('aria-expanded', 'true');
    }

    pill.setAttribute('aria-haspopup', 'dialog');
    pill.setAttribute('aria-expanded', 'false');
    pill.addEventListener('click', ev => {
      ev.stopPropagation();
      toggleCorePopover();
    });
    document.addEventListener('pointerdown', ev => {
      if (popover && !popover.contains(ev.target) && !pill.contains(ev.target)) closePopover();
    });
    document.addEventListener('keydown', ev => {
      if (ev.key === 'Escape' && popover) closePopover();
    });

    if (sideToggle && sideToggle.parentNode === actions) {
      actions.insertBefore(pill, sideToggle);
    } else {
      actions.prepend(pill);
    }

    window.addEventListener('online', () => {
      syncPill();
      showToast('系统网络已连接', 'ok');
    });
    window.addEventListener('offline', () => {
      syncPill();
      if (corePhase === 'ready') showToast('系统网络离线，本机核心与本地会话仍可用', 'warn', 3600);
    });

    const unsubStatus = window.anyDesktop?.onStatus?.(status => {
      corePhase = status?.phase || 'ready';
      coreMessage = status?.message || '';
      syncPill();
    });
    window.anyDesktop?.getStatus?.().then(status => {
      if (!status) return;
      corePhase = status.phase || 'ready';
      coreMessage = status.message || '';
      syncPill();
    }).catch(() => {});

    window.addEventListener('beforeunload', () => {
      if (typeof unsubStatus === 'function') unsubStatus();
    });

    syncPill();
  }

  /* 2. Full-window drag-and-drop overlay (app-chat.js handles the actual upload) */
  function initDropOverlay() {
    if (!document.body || document.getElementById('anyDesktopDropOverlay')) return;
    const overlay = document.createElement('div');
    overlay.id = 'anyDesktopDropOverlay';
    overlay.setAttribute('aria-hidden', 'true');
    overlay.innerHTML = '<div class="any-drop-card"><div class="any-drop-title">松开鼠标，将文件添加到当前会话</div><div class="any-drop-sub">支持拖拽多份文件或图片直接上传</div></div>';
    document.body.appendChild(overlay);

    window.addEventListener('drop', () => {
      overlay.classList.remove('active');
    });

    window.addEventListener('any:upload-result', event => {
      const detail = event?.detail || {};
      if (detail.noRoom) {
        showToast('请先进入一个会话后再拖入附件', 'warn', 3200);
        return;
      }
      const ok = Number(detail.succeeded || 0);
      const fail = Number(detail.failed || 0);
      if (ok > 0 && fail === 0) {
        showToast(`已添加 ${ok} 个附件`, 'ok');
      } else if (ok > 0 && fail > 0) {
        showToast(`已添加 ${ok} 个附件，${fail} 个上传失败`, 'warn', 3400);
      }
    });
  }

  /* 3. Desktop keyboard shortcuts */
  function cycleRoom(delta) {
    const links = [...document.querySelectorAll('#roomList li a[data-id]')].filter(el => el.offsetParent !== null);
    if (!links.length) return;
    const curIndex = links.findIndex(el => el.closest('li')?.classList.contains('cur'));
    const nextIndex = curIndex === -1
      ? (delta > 0 ? 0 : links.length - 1)
      : (curIndex + delta + links.length) % links.length;
    links[nextIndex]?.click();
  }

  function initShortcuts() {
    window.addEventListener('keydown', event => {
      const mod = event.ctrlKey || event.metaKey;
      const key = event.key;

      // Ctrl/Cmd + Shift + L: open local core logs
      if (mod && event.shiftKey && !event.altKey && (key === 'l' || key === 'L')) {
        event.preventDefault();
        window.anyDesktop?.openLogs?.().catch(() => {});
        return;
      }

      // Alt + ArrowUp / ArrowDown: switch visible room when not inside modal
      if (event.altKey && !mod && !event.shiftKey && (key === 'ArrowUp' || key === 'ArrowDown')) {
        const modal = document.getElementById('modal');
        if (modal?.classList.contains('show')) return;
        event.preventDefault();
        cycleRoom(key === 'ArrowDown' ? 1 : -1);
        return;
      }

      if (key === 'Escape') {
        document.body.classList.remove('drag');
        document.getElementById('anyDesktopDropOverlay')?.classList.remove('active');
      }
    });
  }

  /* 4. Sidebar collapsed pane memory */
  function initPaneMemory() {
    const saveCollapsedState = () => {
      const collapsed = document.body.classList.contains('nav-collapsed') ? '1' : '0';
      try {
        localStorage.setItem(NAV_COLLAPSE_KEY, collapsed);
        localStorage.setItem(LEGACY_NAV_KEY, collapsed);
      } catch {}
    };

    try {
      const saved = localStorage.getItem(LEGACY_NAV_KEY) ?? localStorage.getItem(NAV_COLLAPSE_KEY);
      if (saved === '1' && isDesktopWidth() && !document.body.classList.contains('nav-collapsed')) {
        document.getElementById('navClose')?.click();
      }
    } catch {}

    document.getElementById('navClose')?.addEventListener('click', () => setTimeout(saveCollapsedState, 0));
    document.getElementById('navToggle')?.addEventListener('click', () => setTimeout(saveCollapsedState, 0));
  }

  /* 5. Code block copy buttons inside #feed */
  function attachCodeCopyButtons(rootNode) {
    if (!rootNode || typeof rootNode.querySelectorAll !== 'function') return;
    const pres = rootNode.matches?.('pre') ? [rootNode] : [...rootNode.querySelectorAll('pre')];
    for (const pre of pres) {
      if (pre.querySelector('.any-code-copy-btn')) continue;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'any-code-copy-btn';
      btn.textContent = '复制';
      btn.setAttribute('aria-label', '复制代码');
      btn.addEventListener('click', async event => {
        event.stopPropagation();
        const codeEl = pre.querySelector('code');
        const text = codeEl ? codeEl.textContent : [...pre.childNodes]
          .filter(node => node !== btn)
          .map(node => node.textContent)
          .join('');
        try {
          await navigator.clipboard.writeText(text || '');
          btn.textContent = '已复制';
          btn.classList.add('copied');
          showToast('代码已复制到剪贴板', 'ok', 1600);
          setTimeout(() => {
            btn.textContent = '复制';
            btn.classList.remove('copied');
          }, 1500);
        } catch {
          showToast('复制失败，请手动选中代码复制', 'warn');
        }
      });
      pre.appendChild(btn);
    }
  }

  function initCodeCopyObserver() {
    const feed = document.getElementById('feed');
    if (!feed) return;
    attachCodeCopyButtons(feed);
    const pendingNodes = new Set();
    let rafId = 0;
    const flush = () => {
      rafId = 0;
      const batch = [...pendingNodes];
      pendingNodes.clear();
      for (const node of batch) {
        if (node.isConnected) attachCodeCopyButtons(node);
      }
    };
    const observer = new MutationObserver(mutations => {
      for (const mutation of mutations) {
        for (const node of mutation.addedNodes) {
          if (node.nodeType !== Node.ELEMENT_NODE) continue;
          if (node.classList?.contains('any-code-copy-btn')) continue;
          pendingNodes.add(node);
        }
      }
      if (pendingNodes.size && !rafId) {
        rafId = requestAnimationFrame(flush);
      }
    });
    observer.observe(feed, { childList: true, subtree: true });
    window.addEventListener('beforeunload', () => {
      if (rafId) cancelAnimationFrame(rafId);
      observer.disconnect();
    }, { once: true });
  }

  /* 6. Frameless-window chrome state: caption colors and maximized hairline */
  function initWindowChrome() {
    const root = document.documentElement;
    const darkMedia = typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;
    const effectiveTheme = () => {
      const explicit = root.dataset.theme;
      if (explicit === 'dark' || explicit === 'light') return explicit;
      return darkMedia?.matches ? 'dark' : 'light';
    };
    const syncTheme = () => {
      window.anyDesktop?.syncTheme?.(effectiveTheme());
    };
    syncTheme();
    if (typeof MutationObserver === 'function') {
      new MutationObserver(syncTheme).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
    }
    darkMedia?.addEventListener?.('change', syncTheme);

    const applyWindowState = state => {
      root.classList.toggle('any-window-maximized', !!(state && (state.maximized || state.fullScreen)));
    };
    window.anyDesktop?.getWindowState?.().then(applyWindowState).catch(() => {});
    const unsubscribeWindowState = window.anyDesktop?.onWindowState?.(applyWindowState);
    const unsubscribeFocusRoom = window.anyDesktop?.onFocusRoom?.(roomId => {
      if (roomId && typeof switchRoom === 'function') switchRoom(roomId);
    });
    window.addEventListener('any:desktop-alert', event => {
      const detail = event?.detail;
      if (detail && window.anyDesktop?.notify) {
        window.anyDesktop.notify(detail);
      }
    });
    window.addEventListener('beforeunload', () => {
      if (typeof unsubscribeWindowState === 'function') unsubscribeWindowState();
      if (typeof unsubscribeFocusRoom === 'function') unsubscribeFocusRoom();
    });
  }

  function boot() {
    initWindowChrome();
    initConnectionPill();
    initDropOverlay();
    initShortcuts();
    initPaneMemory();
    initCodeCopyObserver();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
})();
