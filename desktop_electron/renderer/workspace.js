(() => {
  document.documentElement.classList.add('any-desktop-electron');

  const tr = (zh, en) => typeof window.anyTr === 'function' ? window.anyTr(zh, en)
    : document.documentElement.lang?.startsWith('en') ? en : zh;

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
    pill.innerHTML = '<span class="any-desktop-conn-dot" aria-hidden="true"></span><span class="any-desktop-conn-label"></span>';
    const labelEl = pill.querySelector('.any-desktop-conn-label');

    let corePhase = 'ready';
    let coreMessage = tr('本机核心已连接', 'Local core connected');

    function syncPill() {
      const online = navigator.onLine !== false;
      pill.dataset.net = online ? 'online' : 'offline';
      pill.dataset.core = corePhase;
      if (corePhase === 'error') {
        labelEl.textContent = tr('核心异常', 'Core error');
        pill.title = coreMessage;
      } else if (corePhase === 'starting' || corePhase === 'reconnecting') {
        labelEl.textContent = tr('重连核心…', 'Reconnecting…');
        pill.title = coreMessage;
      } else if (!online) {
        labelEl.textContent = tr('网络离线 · 本机可用', 'Offline · Local available');
        pill.title = tr('网络离线，本地会话仍可用', 'Offline — local sessions available');
      } else {
        labelEl.textContent = tr('本机核心', 'Local Core');
        pill.title = tr('本机核心运行正常', 'Local core running');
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
      box.setAttribute('aria-label', tr('本机核心状态', 'Local core status'));
      const portText = info.port ? `127.0.0.1:${info.port}` : tr('连接中', 'Connecting');
      const phaseText = corePhase === 'ready'
        ? tr('运行正常', 'Running')
        : corePhase === 'error'
          ? tr('异常（可恢复核心）', 'Error (recoverable)')
          : tr('正在重连…', 'Reconnecting…');
      box.innerHTML = `<div class="any-core-pop-head"><b>${tr('AnY 本机核心', 'AnY Local Core')}</b><span>${version ? 'v' + version : ''}</span></div>`
        + `<div class="any-core-pop-meta"><div>${tr('状态：', 'Status: ')}${phaseText}</div>`
        + `<div>${tr('本机监听：', 'Local listener: ')}${portText}</div>`
        + `<div>${tr('网络：', 'Network: ')}${online ? tr('在线', 'Online') : tr('离线（本地可用）', 'Offline (local available)')} · ${tr('运行中任务：', 'Running tasks: ')}${runningCount}</div></div>`
        + `<div class="any-core-pop-actions">`
        + (corePhase !== 'ready' ? `<button type="button" class="pri" data-core-act="recover">${tr('恢复核心', 'Recover Core')}</button>` : '')
        + `<button type="button" data-core-act="logs">${tr('打开日志', 'Open Logs')}</button>`
        + `<button type="button" data-core-act="datadir">${tr('数据目录', 'Data Folder')}</button>`
        + `<button type="button" data-core-act="copy">${tr('复制脱敏诊断', 'Copy Diagnostics')}</button>`
        + `</div>`;
      box.addEventListener('click', async ev => {
        const btn = ev.target.closest('[data-core-act]');
        if (!btn) return;
        const act = btn.dataset.coreAct;
        if (act === 'recover') {
          btn.disabled = true;
          await window.anyDesktop?.retry?.().catch(() => {});
          closePopover();
        } else if (act === 'logs') {
          window.anyDesktop?.openLogs?.().catch(() => {});
          closePopover();
        } else if (act === 'datadir') {
          window.anyDesktop?.openDataDir?.().catch(() => {});
          closePopover();
        } else if (act === 'copy') {
          const diag = `AnY Desktop ${version}\nPhase: ${corePhase}\nOnline: ${online}\nRunning: ${runningCount}\nTime: ${new Date().toISOString()}`;
          try {
            await navigator.clipboard.writeText(diag);
            showToast(tr('已复制脱敏诊断信息', 'Sanitized diagnostics copied'), 'ok', 1800);
          } catch {
            showToast(tr('复制诊断信息失败', 'Could not copy diagnostics'), 'warn');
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

    window.addEventListener('any:lang-changed', () => { closePopover(); syncPill(); });
    window.addEventListener('online', () => {
      syncPill();
      showToast(tr('系统网络已连接', 'Back online'), 'ok');
    });
    window.addEventListener('offline', () => {
      syncPill();
      if (corePhase === 'ready') showToast(tr('网络离线，本地仍可用', 'Offline — local available'), 'warn', 3000);
    });

    async function handleCoreStatus(next) {
      const prevPhase = corePhase;
      corePhase = next?.phase || 'ready';
      coreMessage = next?.message || '';
      syncPill();
      if (corePhase === 'reconnecting' || corePhase === 'error') {
        const msg = corePhase === 'error'
          ? tr('本机核心暂不可用，历史消息与草稿已保留。点击右侧「重试」恢复核心。', 'Local core unavailable. History and drafts are preserved — click Retry to recover.')
          : tr('与本机核心的连接暂时中断，正在后台自动重连…', 'Connection to local core interrupted. Reconnecting in the background…');
        if (typeof window.syncConnectionBanner === 'function') {
          window.syncConnectionBanner(true, msg);
          window.syncConnectionBanner(true, msg);
        }
      } else if (corePhase === 'ready' && (prevPhase === 'reconnecting' || prevPhase === 'error' || prevPhase === 'starting')) {
        if (typeof window.refreshOwnerToken === 'function') {
          await window.refreshOwnerToken().catch(() => {});
        }
        if (typeof window.syncConnectionBanner === 'function') {
          window.syncConnectionBanner(false);
        }
        if (prevPhase === 'reconnecting' || prevPhase === 'error') {
          showToast(tr('本机核心已恢复连接', 'Local core reconnected'), 'ok', 2400);
        }
      }
    }

    const unsubStatus = window.anyDesktop?.onStatus?.(status => { void handleCoreStatus(status); });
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
    const translateOverlay = () => { overlay.innerHTML = `<div class="any-drop-card"><div class="any-drop-title">${tr('松开以添加附件', 'Drop files to attach')}</div></div>`; };
    translateOverlay();
    window.addEventListener('any:lang-changed', translateOverlay);
    document.body.appendChild(overlay);

    window.addEventListener('drop', () => {
      overlay.classList.remove('active');
    });

    window.addEventListener('any:upload-result', event => {
      const detail = event?.detail || {};
      if (detail.noRoom) {
        showToast(tr('请先进入一个会话后再拖入附件', 'Open a session before dropping files.'), 'warn', 3200);
        return;
      }
      const ok = Number(detail.succeeded || 0);
      const fail = Number(detail.failed || 0);
      if (ok > 0 && fail === 0) {
        showToast(tr(`已添加 ${ok} 个附件`, `Added attachments: ${ok}`), 'ok');
      } else if (ok > 0 && fail > 0) {
        showToast(tr(`已添加 ${ok} 个附件，${fail} 个上传失败`, `Added attachments: ${ok}, failed: ${fail}`), 'warn', 3400);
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
      btn.textContent = tr('复制', 'Copy');
      btn.setAttribute('aria-label', tr('复制代码', 'Copy code'));
      btn.addEventListener('click', async event => {
        event.stopPropagation();
        const codeEl = pre.querySelector('code');
        const text = codeEl ? codeEl.textContent : [...pre.childNodes]
          .filter(node => node !== btn)
          .map(node => node.textContent)
          .join('');
        try {
          await navigator.clipboard.writeText(text || '');
          btn.textContent = tr('已复制', 'Copied');
          btn.classList.add('copied');
          showToast(tr('代码已复制到剪贴板', 'Code copied to clipboard'), 'ok', 1600);
          setTimeout(() => {
            btn.textContent = tr('复制', 'Copy');
            btn.classList.remove('copied');
          }, 1500);
        } catch {
          showToast(tr('复制失败，请手动选中代码复制', 'Copy failed. Select and copy the code manually.'), 'warn');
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
    let flushTimer = 0;
    const flush = () => {
      flushTimer = 0;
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
      if (pendingNodes.size && !flushTimer) {
        // Use a short timer instead of rAF so updates still flush when occluded or headless.
        flushTimer = setTimeout(flush, 16);
      }
    });
    observer.observe(feed, { childList: true, subtree: true });
    window.addEventListener('beforeunload', () => {
      if (flushTimer) clearTimeout(flushTimer);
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
