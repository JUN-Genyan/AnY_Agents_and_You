const { app, BrowserWindow, Menu, Notification, Tray, dialog, ipcMain, nativeImage, net, protocol, screen, session, shell } = require('electron');
const { spawn } = require('node:child_process');
const { randomBytes, createHash } = require('node:crypto');
const fsSync = require('node:fs');
const fs = require('node:fs/promises');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { createCore, isMsixRuntime, readDistribution } = require('./core.cjs');
const {
  AUTH_PROTOCOL,
  findAuthReturnInArgv,
  isProtocolReturnEligible,
  parseAuthReturnUrl,
  shouldRegisterProtocolAtRuntime,
} = require('./protocol.cjs');

const scheme = 'any-desktop';
const origin = `${scheme}://app`;
const startup = `${origin}/renderer/startup.html`;
const defaultAssets = app.isPackaged ? path.join(process.resourcesPath, 'ui') : path.join(__dirname, '..');
const renderer = path.join(__dirname, 'renderer');
function activeAssets() {
  return core?.activeAssetsDir?.() || defaultAssets;
}
const tab = randomBytes(24).toString('base64url');
if (process.platform === 'win32' && app.isPackaged && app.name === 'AnY' && !isMsixRuntime(app, readDistribution(app))) {
  app.setAppUserModelId('com.any.desktop');
}
if (process.platform === 'darwin' && app.isPackaged) {
  // Keep Chromium from creating the primary workbench folder before legacy data discovery.
  app.setPath('userData', path.join(app.getPath('appData'), 'AnY Electron'));
}
const csp = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; " +
  "connect-src 'self' wss:; img-src 'self' data: blob: https:; media-src 'self' data: blob:; " +
  "frame-src 'self' about: blob:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

protocol.registerSchemesAsPrivileged([{
  scheme, privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true, codeCache: true },
}]);

let window;
let core;
let desktopLangPref = 'auto';
let desktopLang = 'en';

function normalizeDesktopLangPref(value) {
  const raw = String(value || '').trim().toLowerCase().replace('_', '-');
  if (raw === 'zh-cn' || raw === 'zh' || raw.startsWith('zh-')) return 'zh-CN';
  if (raw === 'en' || raw.startsWith('en-')) return 'en';
  return 'auto';
}

function resolveDesktopLang(pref = desktopLangPref) {
  const norm = normalizeDesktopLangPref(pref);
  if (norm === 'zh-CN' || norm === 'en') return norm;
  try {
    const sys = String((typeof app.getLocale === 'function' ? app.getLocale() : '') || process.env.LC_ALL || process.env.LANG || '').toLowerCase();
    return sys.startsWith('zh') ? 'zh-CN' : 'en';
  } catch {
    return 'en';
  }
}

function dt(zh, en) {
  return desktopLang === 'en' ? en : zh;
}

let status = { phase: 'starting', message: '' };
let connection;
let connectAbort = null;
let renderCrashCount = 0;
let lastRenderCrashAt = 0;
let unresponsiveDialogOpen = false;
let heartbeat;
let heartbeatMisses = 0;
let heartbeatTimer;
let closing = false;
let mayClose = false;
let forceQuit = false;
let updating = false;
let updatePoll = null;
let tray = null;
let boundsSaveTimer = null;
let workspaceQuery = `?owner_tab=${tab}&native_shell=1`;
let lastLoadedAssetsDir = '';
const runtimeDistribution = readDistribution(app);
const runtimeIsMsix = isMsixRuntime(app, runtimeDistribution);
const runtimeProtocolPolicy = {
  isPackaged: app.isPackaged,
  platform: process.platform,
  distribution: runtimeDistribution,
  isMsix: runtimeIsMsix,
  disableEnv: process.env.ANY_DISABLE_PROTOCOL_REG || '',
};
const protocolReturnEnabled = isProtocolReturnEligible(runtimeProtocolPolicy);
let pendingAuthReturn = findAuthReturnInArgv(process.argv);
let authReturnReady = false;

function flushPendingAuthReturn() {
  if (!pendingAuthReturn || !authReturnReady || !window || window.isDestroyed()) return;
  const payload = pendingAuthReturn;
  pendingAuthReturn = null;
  window.webContents.send('desktop:auth-return', payload);
}

function handleAuthReturn(payload) {
  if (!payload) return;
  pendingAuthReturn = payload;
  showMainWindow({ bringToFront: true });
  flushPendingAuthReturn();
}

async function clearRendererCaches() {
  const ses = window?.webContents?.session;
  if (!ses) return;
  await ses.clearCache?.().catch(() => {});
  if (typeof ses.clearCodeCaches === 'function') {
    await ses.clearCodeCaches({ urls: [origin] }).catch(() => {});
  }
}

async function loadWorkspace({ forceClearCache = false } = {}) {
  const currentDir = activeAssets();
  if (forceClearCache || (lastLoadedAssetsDir && lastLoadedAssetsDir !== currentDir)) {
    await clearRendererCaches();
  }
  lastLoadedAssetsDir = currentDir;
  authReturnReady = false;
  await window.loadURL(origin + '/' + workspaceQuery);
}

// The raw exception may contain proxy responses, request URLs or user paths.
function coreProblem(error) {
  const code = String(error?.anyCode || '');
  const text = String(error?.message || error || '');
  if (code === 'C101' || /另一份\s*AnY|由外部启动|another instance|external/i.test(text)) {
    return dt('已有另一份 AnY 正在运行。请关闭旧窗口后重试（C101）。', 'Another AnY instance is already running. Close the older window and retry (C101).');
  }
  if (code === 'C102' || /端口|占用|port/i.test(text)) {
    return dt('本机端口暂不可用。请检查其他实例后重试（C102）。', 'Local port is unavailable. Check other running instances and retry (C102).');
  }
  if (code === 'C103' || /版本|version/i.test(text)) {
    return dt('核心版本与工作台不一致。请退出旧版后重试（C103）。', 'Core version does not match the desktop app. Quit the older AnY version and retry (C103).');
  }
  if (code === 'C104' || /身份|认证|授权|credential|identity/i.test(text)) {
    return dt('无法验证本机核心身份。请重新连接（C104）。', 'Unable to verify local core identity. Please reconnect (C104).');
  }
  if (code === 'C105' || /超时|无法启动|找不到|timeout|failed to start/i.test(text)) {
    return dt('本机核心启动超时或无法启动。请重试（C105）。', 'Local core failed to start or timed out. Please retry (C105).');
  }
  return dt('与本机核心的连接中断，请重新连接（C106）。', 'Connection to the local core was lost. Please reconnect (C106).');
}

function setStatus(phase, message, extra = {}) {
  status = { phase, message, lang: desktopLang, ...extra };
  if (window && !window.isDestroyed()) window.webContents.send('desktop:status', status);
}

async function logStartupError(error) {
  const directory = app.getPath('userData');
  try {
    await fs.mkdir(directory, { recursive: true });
    await fs.appendFile(path.join(directory, 'startup.log'), `${new Date().toISOString()} ${coreProblem(error)}\n`);
  } catch {
    console.error(coreProblem(error));
  }
}

function rememberWorkspace() {
  const url = new URL(window.webContents.getURL() || startup);
  if (url.pathname === '/') workspaceQuery = url.search;
}

function withTimeout(promise, ms) {
  if (!promise) return Promise.resolve();
  let timer;
  return Promise.race([
    promise,
    new Promise(resolve => { timer = setTimeout(resolve, ms); timer.unref?.(); }),
  ]).finally(() => clearTimeout(timer));
}

function connect(message = dt('正在连接本机核心…', 'Connecting to local core…'), preserve = false, reconnecting = false) {
  if (connection || closing || updating) return connection;
  clearInterval(heartbeatTimer);
  const controller = new AbortController();
  connectAbort = controller;
  connection = (async () => {
    setStatus('starting', message, { reconnecting });
    try {
      core ||= createCore(app);
      await core.connect({ signal: controller.signal });
      if (closing || controller.signal.aborted) return;
      await core.lease(tab, 'open');
      if (closing || controller.signal.aborted) return;
      heartbeatMisses = 0;
      setStatus('ready', dt('本机核心已连接', 'Local core connected'));
      // A normal restart renews the main-process credential. Keep the renderer,
      // its draft and any open settings alive unless the UI bundle changed.
      if (!preserve || lastLoadedAssetsDir !== activeAssets()) await loadWorkspace();
      heartbeatTimer = setInterval(tick, 5000);
    } catch (error) {
      if (closing || controller.signal.aborted || error?.name === 'AbortError') return;
      setStatus('error', coreProblem(error));
      await logStartupError(error);
      if (preserve && !closing && !updating) {
        heartbeatTimer = setTimeout(() => connect(message, true, reconnecting), 10000);
      }
    }
  })().finally(() => {
    if (connectAbort === controller) connectAbort = null;
    connection = null;
  });
  return connection;
}

async function recoverCore() {
  if (closing || updating || !core) return;
  if (connection) return connection;
  if (heartbeat) await heartbeat;
  if (closing || updating || connection) return connection;
  if (status.phase === 'ready') {
    // A saturated renderer connection pool is not proof of a dead core.
    try {
      await core.confirmLease(tab);
      heartbeatMisses = 0;
      return;
    } catch (error) {
      if (error.name === 'AbortError' || closing || updating) return;
    }
  }
  rememberWorkspace();
  return connect(dt('与本机核心的连接中断，正在重新连接…', 'Disconnected from local core, reconnecting…'), true, true);
}

function tick() {
  if (heartbeat || connection || closing || updating) return;
  heartbeat = core.lease(tab, 'open').then(() => {
    heartbeatMisses = 0;
  }).catch(async error => {
    if (closing || updating) return;
    heartbeatMisses += 1;
    if (heartbeatMisses < 3) return;
    try {
      await core.confirmLease(tab);
      heartbeatMisses = 0;
      return;
    } catch (probe) {
      if (closing || updating) return;
      // Allow a busy backend to recover within its 60-second owner lease.
      if (probe.name === 'AbortError' && heartbeatMisses < 6) return;
      await logStartupError(Error('Lease failed: ' + error.name + ', loopback: ' +
        (probe.code || probe.message) + ', misses: ' + heartbeatMisses));
    }
    if (closing || updating) return;
    rememberWorkspace();
    await connect(dt('与本机核心的连接中断，正在重新连接…', 'Disconnected from local core, reconnecting…'), true, true);
  }).catch(error => setStatus('error', coreProblem(error)))
    .finally(() => { heartbeat = null; });
}

function stopUpdatePoll() {
  clearInterval(updatePoll);
  updatePoll = null;
}

// An in-app update replaces the shell executable, so the shell must leave once
// the installer takes over. Reconnecting here would spawn a stale core and lock
// the files the installer needs to replace.
async function quitForUpdate() {
  if (updating) return;
  updating = true;
  if (!core) { updating = false; return; }
  await new Promise(resolve => setTimeout(resolve, 400));
  let confirmed;
  try {
    const response = await core.request('/api/update/status');
    confirmed = response.ok && (await response.json()).state === 'installing';
  } catch {
    confirmed = true;  // The core is already exiting, which only the installer causes here.
  }
  if (!confirmed) { updating = false; return; }
  clearInterval(heartbeatTimer);
  stopUpdatePoll();
  closing = true;
  mayClose = true;
  if (window && !window.isDestroyed()) window.close();
  app.quit();
}

async function restartCoreForUpdate() {
  if (updating) return;
  updating = true;
  if (!core) { updating = false; return; }
  await new Promise(resolve => setTimeout(resolve, 250));
  let confirmed;
  try {
    const response = await core.request('/api/update/status');
    confirmed = response.ok && (await response.json()).state === 'restarting';
  } catch {
    confirmed = true;
  }
  if (!confirmed) { updating = false; return; }
  stopUpdatePoll();
  clearInterval(heartbeatTimer);
  rememberWorkspace();
  const message = dt('正在应用更新并重启本机核心…', 'Applying update and restarting local core…');
  setStatus('starting', message);
  try {
    if (window && !window.isDestroyed()) await window.loadURL(startup);
    await core.restartForBundleUpdate();
    if (closing) return;
    await core.lease(tab, 'open');
    setStatus('ready', dt('本机核心已连接', 'Local core connected'));
    if (window && !window.isDestroyed()) await loadWorkspace({ forceClearCache: true });
    heartbeatTimer = setInterval(tick, 5000);
  } catch (error) {
    setStatus('error', coreProblem(error));
    await logStartupError(error);
  } finally {
    updating = false;
  }
}

async function pollUpdateState() {
  if (updating) { stopUpdatePoll(); return; }
  try {
    const response = await core.request('/api/update/status');
    if (!response.ok) return;
    const data = await response.json();
    if (data.state === 'installing') void quitForUpdate();
    else if (data.state === 'restarting') void restartCoreForUpdate();
    else if (data.state !== 'downloading') stopUpdatePoll();
  } catch { /* keep polling while a download is in flight */ }
}

function watchUpdateState(state) {
  if (updating) return;
  if (state === 'installing') { void quitForUpdate(); return; }
  if (state === 'restarting') { void restartCoreForUpdate(); return; }
  if (state === 'downloading' && !updatePoll) {
    updatePoll = setInterval(pollUpdateState, 1500);
    if (typeof updatePoll.unref === 'function') updatePoll.unref();
  }
}

async function fileResponse(filename) {
  try {
    const response = await net.fetch(pathToFileURL(filename).href);
    if (!response.ok) return response;
    const headers = new Headers(response.headers);
    headers.set('Cache-Control', 'no-store');
    if (filename.endsWith('.js')) headers.set('Content-Type', 'text/javascript; charset=utf-8');
    return new Response(response.body, { status: response.status, headers });
  } catch {
    return new Response(null, { status: 404 });
  }
}

async function serve(request) {
  if (request.signal?.aborted) return new Response(null, { status: 499 });
  const url = new URL(request.url);
  if (url.host !== 'app' || url.username || url.password) return new Response(null, { status: 404 });
  const route = url.pathname;
  if (route === '/') {
    let html = await fs.readFile(path.join(activeAssets(), 'index.html'), 'utf8');
    html = html.replace('__RT_TOKEN__', '').replace('</head>',
      `<meta name="any-browser-origin" content="${core.origin}">
      <link rel="stylesheet" href="/renderer/workspace.css">
      <script src="/renderer/workspace.js" defer></script></head>`);
    return new Response(html, { headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Content-Security-Policy': csp,
      'Cache-Control': 'no-store',
    } });
  }
  if (route === '/renderer/startup.html') {
    let page = await fileResponse(path.join(renderer, 'startup.html'));
    if (!page.ok) page = await fileResponse(path.join(__dirname, 'startup-fallback.html'));
    return new Response(page.body, { status: page.status, headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Content-Security-Policy': csp,
      'Cache-Control': 'no-store',
    } });
  }
  if (/^\/renderer\/[\w.-]+$/.test(route) && !route.endsWith('.html')) {
    return fileResponse(path.join(renderer, path.basename(route)));
  }
  if (/^\/static\/[\w.\-/]+$/.test(route) && !route.endsWith('.html') && route !== '/static/member-connector.zip') {
    const rel = route.slice('/static/'.length);
    const parts = rel.split('/');
    if (parts.every(part => part && part !== '.' && part !== '..')) {
      return fileResponse(path.join(activeAssets(), 'static', ...parts));
    }
    return new Response(null, { status: 404 });
  }
  if (!(route.startsWith('/api/') || route.startsWith('/files/') || route === '/static/member-connector.zip')) {
    return new Response(null, { status: 404 });
  }
  if (request.initiatorOrigin !== origin) return new Response(null, { status: 403 });
  if (!core || status.phase !== 'ready') return Response.json({ error: dt('本机核心未连接', 'Local core is not connected') }, { status: 503 });
  // Bypass Chromium's per-origin HTTP/1.1 socket pool for lightweight health probes
  // so SSE streams or slow discovery/cloud calls cannot falsely trigger a "host slow" banner.
  if (request.method === 'GET' && route === '/api/server/health') {
    try {
      const health = await core.checkHealth(request.signal);
      return new Response(health.body, {
        status: health.status,
        headers: { 'content-type': health.contentType, 'cache-control': 'no-store' },
      });
    } catch {
      return Response.json({ error: dt('本机核心暂时不可用', 'Local core is temporarily unavailable') }, { status: 503 });
    }
  }
  const updateRead = request.method === 'GET' &&
    (route === '/api/update/check' || route === '/api/update/status');
  const updateWrite = request.method === 'POST' &&
    (route === '/api/update/download' || route === '/api/update/install' || route === '/api/update/cancel');
  if ((route.startsWith('/api/update/') && !updateRead && !updateWrite) || route === '/api/ui/session') {
    return new Response(null, { status: 403 });
  }
  const headers = new Headers();
  for (const name of ['content-type', 'range', 'x-rt-room', 'last-event-id', 'accept']) {
    if (request.headers.has(name)) headers.set(name, request.headers.get(name));
  }
  const body = request.body ? Buffer.from(await request.arrayBuffer()) : undefined;
  if (body?.length > 25 * 1024 * 1024) return Response.json({ error: dt('文件超过 25 MB', 'File exceeds 25 MB') }, { status: 413 });
  try {
    const forward = typeof core.proxyRequest === 'function' ? core.proxyRequest : core.request;
    const response = await forward(route + url.search, {
      method: request.method, headers, body, signal: request.signal,
    });
    const result = new Headers(response.headers);
    result.delete('set-cookie');
    return new Response(response.body, { status: response.status, headers: result });
  } catch {
    return Response.json({ error: dt('本机核心暂时不可用', 'Local core is temporarily unavailable') }, { status: 503 });
  }
}

function external(value) {
  const url = new URL(value);
  if (['http:', 'https:', 'mailto:'].includes(url.protocol) && !url.username && !url.password) {
    void shell.openExternal(url.href).catch(() => console.error(dt('无法打开外部链接。', 'Unable to open external link.')));
  }
}

async function closeWindow(event) {
  if (mayClose) return;
  if (updating) { mayClose = true; return; }
  const prefs = readDesktopPrefs();
  if (prefs.minimizeToTray && !forceQuit) {
    event.preventDefault();
    ensureTray();
    window?.hide();
    return;
  }
  event.preventDefault();
  if (closing) return;
  closing = true;
  await saveWindowBounds();
  await withTimeout(heartbeat, 1500);
  if (status.phase === 'ready' && core) {
    const busy = await core.backgroundActivity().catch(() => undefined);
    if (busy === true) {
      const result = await dialog.showMessageBox(window, {
        title: 'AnY',
        type: 'warning',
        buttons: [dt('继续使用', 'Keep Open'), dt('关闭 AnY', 'Close AnY')],
        defaultId: 0,
        cancelId: 0,
        message: dt('还有 AI 任务正在后台运行', 'AI tasks are still running in the background'),
        detail: dt(
          '关闭 AnY 窗口不会中断正在后台工作的 AI，重新打开后会自动接回结果。',
          'Closing the AnY window will not interrupt background AI tasks. Reopen AnY later to resume and receive results automatically.'
        ),
      });
      if (result.response === 0) { closing = false; return; }
    }
  }
  // Abort any in-flight port scan or startup wait immediately so closing never hangs.
  connectAbort?.abort();
  await withTimeout(connection, 800);
  clearInterval(heartbeatTimer);
  stopUpdatePoll();
  await withTimeout(core?.lease(tab, 'close').catch(() => {}), 1000);
  // The ready core drains work and exits when the last owner lease closes.
  if (core && !updating && status.phase !== 'ready') {
    core.shutdown?.();
  }
  destroyTray();
  mayClose = true;
  window.close();
}

function resolveWindowBounds(saved, displays) {
  const fallback = { width: 1280, height: 860, maximized: false };
  if (!saved || typeof saved !== 'object') return fallback;
  const width = Math.max(800, Math.min(3840, Number(saved.width) || 1280));
  const height = Math.max(600, Math.min(2160, Number(saved.height) || 860));
  const maximized = Boolean(saved.maximized);
  const x = Number(saved.x);
  const y = Number(saved.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    return { width, height, maximized };
  }
  const areas = (Array.isArray(displays) ? displays : [])
    .map(d => d && d.workArea)
    .filter(a => a && Number.isFinite(a.x) && Number.isFinite(a.y) && a.width > 0 && a.height > 0);
  if (!areas.length) return { x, y, width, height, maximized };
  const visible = areas.some(area => {
    const overlapW = Math.min(x + width, area.x + area.width) - Math.max(x, area.x);
    const overlapH = Math.min(y + height, area.y + area.height) - Math.max(y, area.y);
    return overlapW >= 100 && overlapH >= 80;
  });
  return visible ? { x, y, width, height, maximized } : { ...fallback, maximized };
}

function scheduleSaveWindowBounds() {
  clearTimeout(boundsSaveTimer);
  boundsSaveTimer = setTimeout(() => { saveWindowBounds(); }, 400);
}

async function saveWindowBounds() {
  if (!window || window.isDestroyed()) return;
  try {
    const normal = typeof window.getNormalBounds === 'function' ? window.getNormalBounds() : window.getBounds();
    await writeDesktopPrefs({
      windowBounds: {
        x: Math.round(normal.x),
        y: Math.round(normal.y),
        width: Math.round(normal.width),
        height: Math.round(normal.height),
        maximized: window.isMaximized(),
      },
    });
  } catch {
    // Ignore non-fatal bounds save errors.
  }
}

function showMainWindow({ bringToFront = false } = {}) {
  if (!window || window.isDestroyed()) return;
  if (window.isMinimized()) window.restore();
  window.show();
  if (bringToFront && process.platform === 'win32') {
    try {
      window.setAlwaysOnTop(true);
      window.focus();
      window.setAlwaysOnTop(false);
      return;
    } catch { /* fall back to standard focus */ }
  }
  window.focus();
}

function destroyTray() {
  if (tray) {
    try { tray.destroy(); } catch {}
    tray = null;
  }
}

function refreshTrayMenu() {
  if (!tray) return;
  tray.setToolTip(dt('AnY · 本地多 AI 协作工作台', 'AnY · Local Multi-AI Collaboration Workbench'));
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: dt('显示 AnY 窗口', 'Show AnY Window'), click: () => showMainWindow() },
    { type: 'separator' },
    { label: dt('退出 AnY', 'Quit AnY'), click: () => { forceQuit = true; window?.close(); } },
  ]));
}

function applyAppMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { label: dt('编辑', 'Edit'), submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' },
      { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    { label: dt('视图', 'View'), submenu: [
      { role: 'resetZoom', label: dt('实际大小', 'Actual Size') },
      { role: 'zoomIn', label: dt('放大', 'Zoom In') },
      { role: 'zoomOut', label: dt('缩小', 'Zoom Out') },
      { type: 'separator' },
      { role: 'togglefullscreen', label: dt('全屏', 'Toggle Full Screen') },
    ] },
    { label: dt('窗口', 'Window'), submenu: [{ role: 'minimize' }, { role: 'close' }] },
  ]));
}

function ensureTray() {
  if (tray) return tray;
  try {
    const activeIcon = path.join(activeAssets(), 'static', 'icon-192.png');
    const iconFile = fsSync.existsSync(activeIcon) ? activeIcon : path.join(defaultAssets, 'static', 'icon-192.png');
    const img = nativeImage.createFromPath(iconFile);
    tray = new Tray(img.isEmpty() ? img : img.resize({ width: 16, height: 16 }));
    refreshTrayMenu();
    tray.on('click', () => showMainWindow());
    tray.on('double-click', () => showMainWindow());
  } catch {
    tray = null;
  }
  return tray;
}

function desktopPrefsPath() {
  return path.join(app.getPath('userData'), 'desktop-prefs.json');
}

function readDesktopPrefs() {
  try {
    const raw = fsSync.readFileSync(desktopPrefsPath(), 'utf8');
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}


function launchAtLoginSupported() {
  return app.isPackaged && (process.platform === 'win32' || process.platform === 'darwin');
}


function launchAtLoginEnabled() {
  if (!launchAtLoginSupported()) return false;
  try { return Boolean(app.getLoginItemSettings().openAtLogin); } catch { return false; }
}

function applyLaunchAtLogin(enabled) {
  if (!launchAtLoginSupported()) return false;
  try {
    app.setLoginItemSettings({ openAtLogin: Boolean(enabled), openAsHidden: false });
    return Boolean(app.getLoginItemSettings().openAtLogin);
  } catch {
    return false;
  }
}

async function writeDesktopPrefs(patch) {
  try {
    const next = { ...readDesktopPrefs(), ...patch };
    const file = desktopPrefsPath();
    await fs.mkdir(path.dirname(file), { recursive: true });
    await fs.writeFile(file, JSON.stringify(next, null, 2), 'utf8');
  } catch {
    // Ignore non-fatal preference persistence errors.
  }
}

function captionOverlay(theme) {
  const dark = theme === 'dark';
  return {
    color: dark ? '#121110' : '#f4f3f0',
    symbolColor: dark ? '#eceae3' : '#1d1c1a',
    height: 40,
  };
}

function sendWindowState() {
  if (!window || window.isDestroyed()) return;
  window.webContents.send('desktop:window-state', {
    maximized: window.isMaximized(),
    fullScreen: window.isFullScreen(),
  });
}

function workspaceEventAllowed(event, allowedPath) {
  const frame = event.senderFrame;
  const url = new URL(frame?.url || 'about:blank');
  return event.sender === window.webContents && frame === event.sender.mainFrame &&
    url.protocol === scheme + ':' && url.host === 'app' && (!allowedPath || url.pathname === allowedPath);
}

// Remote workspaces never inherit the local core session or native preload.
const hostWindows = new Map();
async function openHostWindow(address) {
  const url = new URL(address);
  const valid = (url.pathname === '/' && !url.hash) ||
    (url.pathname === '/enroll' && /^#(?:device=[\w.-]+|code=[\w.-]+(?:&quick=1)?)$/.test(url.hash)) ||
    (url.pathname === '/join' && (!url.hash || /^#(?:invite|key)=[\w.-]+$/.test(url.hash)));
  if (!valid || !['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search) {
    throw Error(dt('无效的主机链接', 'Invalid host URL'));
  }
  const key = url.origin;
  const existing = hostWindows.get(key);
  if (existing && !existing.isDestroyed() && url.pathname === '/') {
    if (existing.isMinimized()) existing.restore();
    existing.show();
    existing.focus();
    return;
  }
  const partition = 'persist:remote-' + createHash('sha256').update(key).digest('hex');
  const profile = session.fromPartition(partition);
  profile.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  profile.setPermissionCheckHandler(() => false);
  const remote = new BrowserWindow({
    width: 1150, height: 800, minWidth: 360, minHeight: 480, show: false,
    title: 'AnY · ' + key, autoHideMenuBar: true,
    webPreferences: { session: profile, sandbox: true, contextIsolation: true, nodeIntegration: false },
  });
  remote.on('page-title-updated', event => event.preventDefault());
  const restrict = (event, next) => {
    if (new URL(next).origin !== key) event.preventDefault();
  };
  remote.webContents.on('will-navigate', restrict);
  remote.webContents.on('will-redirect', restrict);
  remote.webContents.setWindowOpenHandler(({ url: next }) => {
    const target = new URL(next);
    if (['http:', 'https:'].includes(target.protocol) && !target.username && !target.password) {
      void dialog.showMessageBox(remote, {
        title: 'AnY',
        type: 'question',
        message: dt('在独立窗口打开此主机？', 'Open this host in a separate window?'),
        detail: target.origin,
        buttons: [dt('取消', 'Cancel'), dt('打开主机', 'Open Host')],
        cancelId: 0,
        defaultId: 0,
      }).then(({ response }) => {
        if (response === 1 && !remote.isDestroyed()) return openHostWindow(next);
      }).catch(() => dialog.showErrorBox(dt('打开失败', 'Failed to Open'), dt('请核对主机地址和连接链接。', 'Check the host URL and connection link.')));
    }
    return { action: 'deny' };
  });
  remote.on('closed', () => {
    if (hostWindows.get(key) === remote) hostWindows.delete(key);
  });
  try {
    await remote.loadURL(url.href);
  } catch (error) {
    if (!remote.isDestroyed()) remote.destroy();
    throw Error(dt('无法打开主机，请检查地址和网络。', 'Unable to open host. Check the URL and network.'));
  }
  if (remote.isDestroyed()) return;
  if (url.pathname !== '/join') hostWindows.set(key, remote);
  remote.show();
}

function registerIpc() {
  ipcMain.handle('desktop:open-host', (_event, address) => {
    if (!workspaceEventAllowed(_event, '/')) throw Error(dt('仅本机工作台可打开主机', 'Only the local workbench can open hosts'));
    return openHostWindow(address);
  });
  function handle(name, action, allowedPath) {
    ipcMain.handle(`desktop:${name}`, event => {
      if (!workspaceEventAllowed(event, allowedPath)) {
        throw Error(dt('此窗口无法调用 AnY 桌面功能。', 'This window cannot access AnY desktop features.'));
      }
      return action();
    });
  }
  ipcMain.on('desktop:titlebar-theme', (event, theme) => {
    const allowed = workspaceEventAllowed(event, '/') || workspaceEventAllowed(event, '/renderer/startup.html');
    if (!allowed || (theme !== 'light' && theme !== 'dark')) return;
    writeDesktopPrefs({ theme });
    if (window && !window.isDestroyed() && typeof window.setTitleBarOverlay === 'function') {
      try { window.setTitleBarOverlay(captionOverlay(theme)); } catch { /* unsupported on this platform */ }
    }
  });
  ipcMain.on('desktop:lang', (event, pref) => {
    const allowed = workspaceEventAllowed(event, '/') || workspaceEventAllowed(event, '/renderer/startup.html');
    if (!allowed) return;
    const nextPref = normalizeDesktopLangPref(pref);
    const nextLang = resolveDesktopLang(nextPref);
    const changed = nextPref !== desktopLangPref || nextLang !== desktopLang;
    desktopLangPref = nextPref;
    desktopLang = nextLang;
    void writeDesktopPrefs({ lang: nextPref });
    if (changed) {
      applyAppMenu();
      refreshTrayMenu();
    }
  });
  handle('get-lang', () => ({ pref: desktopLangPref, lang: desktopLang }));
  ipcMain.on('desktop:update-state', (event, state) => {
    if (!workspaceEventAllowed(event, '/') || typeof state !== 'string') return;
    watchUpdateState(state);
  });
  handle('status', () => status);
  handle('protocol-return-enabled', () => protocolReturnEnabled, '/');
  ipcMain.on('desktop:auth-return-ready', event => {
    if (!workspaceEventAllowed(event, '/')) return;
    authReturnReady = true;
    flushPendingAuthReturn();
  });
  handle('core-info', () => ({
    phase: status.phase,
    message: status.message,
    port: core?.port || null,
    logPath: core?.log || '',
    dataDir: core?.log ? path.dirname(core.log) : '',
  }), '/');
  handle('get-prefs', () => {
    const prefs = readDesktopPrefs();
    const launchSupported = launchAtLoginSupported();
    return {
      minimizeToTray: Boolean(prefs.minimizeToTray),
      launchAtLogin: launchAtLoginEnabled(),
      launchAtLoginSupported: launchSupported,
    };
  }, '/');
  ipcMain.handle('desktop:set-prefs', async (event, patch) => {
    if (!workspaceEventAllowed(event, '/')) throw Error(dt('此窗口无法调用 AnY 桌面功能。', 'This window cannot access AnY desktop features.'));
    const next = {};
    if (patch && typeof patch.minimizeToTray === 'boolean') {
      next.minimizeToTray = patch.minimizeToTray;
      if (patch.minimizeToTray) ensureTray();
      else destroyTray();
    }
    if (patch && typeof patch.launchAtLogin === 'boolean' && launchAtLoginSupported()) {
      next.launchAtLogin = applyLaunchAtLogin(patch.launchAtLogin);
    }
    await writeDesktopPrefs(next);
    const merged = readDesktopPrefs();
    const launchSupported = launchAtLoginSupported();
    return {
      minimizeToTray: Boolean(merged.minimizeToTray),
      launchAtLogin: launchAtLoginEnabled(),
      launchAtLoginSupported: launchSupported,
    };
  });
  ipcMain.on('desktop:notify', (event, payload) => {
    if (!workspaceEventAllowed(event, '/') || !payload || typeof payload !== 'object') return;
    if (!window || window.isDestroyed()) return;
    const unfocused = !window.isFocused() || window.isMinimized() || !window.isVisible();
    if (!unfocused) return;
    const title = String(payload.title || 'AnY').slice(0, 120);
    const body = String(payload.body || '').slice(0, 240);
    const roomId = typeof payload.roomId === 'string' ? payload.roomId : '';
    const urgent = Boolean(payload.urgent);
    try {
      if (Notification.isSupported()) {
        const n = new Notification({ title, body, urgency: urgent ? 'critical' : 'normal' });
        n.on('click', () => {
          showMainWindow();
          if (roomId && window && !window.isDestroyed()) {
            window.webContents.send('desktop:focus-room', roomId);
          }
        });
        n.show();
      }
    } catch { /* ignore notification failures */ }
    try { window.flashFrame(true); } catch {}
    try { app.dock?.bounce?.(urgent ? 'critical' : 'informational'); } catch {}
  });
  handle('window-state', () => ({
    maximized: window.isMaximized(),
    fullScreen: window.isFullScreen(),
  }), '/');
  handle('retry', () => { if (status.phase === 'error') connect(); }, '/renderer/startup.html');
  handle('recover-core', recoverCore, '/');
  handle('logs', async () => {
    if (!core) return false;
    const result = await shell.openPath(core.log);
    if (result) await dialog.showMessageBox(window, { title: 'AnY', message: dt('暂时没有可打开的本机日志。', 'No local log file is available to open yet.') });
    return !result;
  });
  handle('open-data-dir', async () => {
    if (!core?.log) return false;
    const dir = path.dirname(core.log);
    const result = await shell.openPath(dir);
    return !result;
  }, '/');
  ipcMain.handle('desktop:open-path', async (event, targetPath) => {
    if (!workspaceEventAllowed(event, '/')) throw Error(dt('此窗口无法调用 AnY 桌面功能。', 'This window cannot access AnY desktop features.'));
    if (typeof targetPath !== 'string' || !targetPath.trim() || !path.isAbsolute(targetPath)) return false;
    const stat = await fs.stat(targetPath).catch(() => null);
    if (!stat) return false;
    if (stat.isDirectory()) {
      const err = await shell.openPath(targetPath);
      return !err;
    }
    shell.showItemInFolder(targetPath);
    return true;
  });
  ipcMain.handle('desktop:open-terminal', async (event, targetPath) => {
    if (!workspaceEventAllowed(event, '/')) throw Error(dt('此窗口无法调用 AnY 桌面功能。', 'This window cannot access AnY desktop features.'));
    if (typeof targetPath !== 'string' || !targetPath.trim() || !path.isAbsolute(targetPath)) return false;
    const stat = await fs.stat(targetPath).catch(() => null);
    if (!stat) return false;
    const dir = stat.isDirectory() ? targetPath : path.dirname(targetPath);
    try {
      if (process.platform === 'win32') {
        const child = spawn('cmd.exe', ['/c', 'start', '""', 'powershell.exe', '-NoExit'], {
          cwd: dir, detached: true, stdio: 'ignore', windowsHide: true,
        });
        child.unref();
      } else if (process.platform === 'darwin') {
        const child = spawn('open', ['-a', 'Terminal', dir], { detached: true, stdio: 'ignore' });
        child.unref();
      } else {
        const child = spawn('x-terminal-emulator', [], { cwd: dir, detached: true, stdio: 'ignore' });
        child.unref();
      }
      return true;
    } catch {
      return false;
    }
  });
  async function pick(property) {
    const result = await dialog.showOpenDialog(window, { properties: [property] });
    return result.canceled ? null : result.filePaths[0];
  }
  handle('show-downloaded-update', async () => {
    if (!core || status.phase !== 'ready') return false;
    const response = await core.request('/api/update/status');
    if (!response.ok) return false;
    const update = await response.json();
    if (update.state !== 'downloaded' || typeof update.path !== 'string' || !path.isAbsolute(update.path)) return false;
    const file = await fs.stat(update.path).catch(() => null);
    if (!file?.isFile()) return false;
    shell.showItemInFolder(update.path);
    return true;
  }, '/');
  handle('workdir', () => pick('openDirectory'), '/');
  handle('agent-file', () => pick('openFile'), '/');
  handle('close', () => window.close(), '/');
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('open-url', (event, rawUrl) => {
    event.preventDefault();
    const parsed = parseAuthReturnUrl(rawUrl);
    if (parsed) handleAuthReturn(parsed);
  });
  app.on('second-instance', (_event, argv) => {
    const parsed = findAuthReturnInArgv(argv);
    if (parsed) handleAuthReturn(parsed);
    else showMainWindow();
  });
  app.on('before-quit', () => {
    forceQuit = true;
    connectAbort?.abort();
    clearInterval(heartbeatTimer);
    stopUpdatePoll();
    if (core && !updating && status.phase !== 'ready') {
      core.shutdown?.();
    }
  });
  app.on('child-process-gone', (_event, details) => {
    void logStartupError(Error(`Child process gone: type=${details?.type || 'unknown'} reason=${details?.reason || 'unknown'} exitCode=${details?.exitCode ?? ''}`));
  });
  app.on('window-all-closed', () => app.quit());
  app.whenReady().then(async () => {
    if (shouldRegisterProtocolAtRuntime(runtimeProtocolPolicy)) {
      try { app.setAsDefaultProtocolClient(AUTH_PROTOCOL); } catch { /* ignore registration errors */ }
    }
    const profile = session.fromPartition('persist:any-desktop');
    profile.protocol.handle(scheme, serve);
    profile.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
    profile.setPermissionCheckHandler(() => false);
    profile.on('will-download', (event, item) => {
      if (!(item.getURL().startsWith(origin + '/') || item.getURL().startsWith('blob:' + origin + '/'))) {
        event.preventDefault();
      }
    });
    const initialPrefs = readDesktopPrefs();
    desktopLangPref = normalizeDesktopLangPref(initialPrefs.lang);
    desktopLang = resolveDesktopLang(desktopLangPref);
    status = { phase: 'starting', message: dt('正在连接本机核心…', 'Connecting to local core…'), lang: desktopLang };
    const initialTheme = initialPrefs.theme === 'dark' ? 'dark' : 'light';
    const initialBounds = resolveWindowBounds(initialPrefs.windowBounds, screen.getAllDisplays());
    window = new BrowserWindow({
      title: 'AnY',
      width: initialBounds.width,
      height: initialBounds.height,
      ...(Number.isFinite(initialBounds.x) && Number.isFinite(initialBounds.y) ? { x: initialBounds.x, y: initialBounds.y } : {}),
      minWidth: 800, minHeight: 600,
      backgroundColor: initialTheme === 'dark' ? '#121110' : '#f4f3f0',
      autoHideMenuBar: true,
      titleBarStyle: 'hidden',
      titleBarOverlay: captionOverlay(initialTheme),
      webPreferences: { session: profile, preload: path.join(__dirname, 'preload.cjs'),
        contextIsolation: true, sandbox: true, nodeIntegration: false },
    });
    if (initialBounds.maximized) window.maximize();
    if (initialPrefs.minimizeToTray) ensureTray();
    window.setMenuBarVisibility(false);
    window.on('focus', () => { try { window.flashFrame(false); } catch {} });
    window.on('resize', scheduleSaveWindowBounds);
    window.on('move', scheduleSaveWindowBounds);
    window.on('maximize', () => { sendWindowState(); scheduleSaveWindowBounds(); });
    window.on('unmaximize', () => { sendWindowState(); scheduleSaveWindowBounds(); });
    window.on('enter-full-screen', sendWindowState);
    window.on('leave-full-screen', sendWindowState);
    applyAppMenu();
    window.on('page-title-updated', event => event.preventDefault());
    window.on('close', closeWindow);
    window.on('unresponsive', () => {
      if (closing || forceQuit || unresponsiveDialogOpen || !window || window.isDestroyed()) return;
      void logStartupError(Error('Renderer window became unresponsive'));
      unresponsiveDialogOpen = true;
      void dialog.showMessageBox(window, {
        title: 'AnY',
        type: 'warning',
        buttons: [dt('继续等待', 'Keep Waiting'), dt('重新加载界面', 'Reload UI'), dt('强制退出', 'Force Quit')],
        defaultId: 0,
        cancelId: 0,
        message: dt('AnY 界面暂时无响应', 'AnY window is not responding'),
        detail: dt('重新加载不会丢失后台会话。', 'Reloading will not lose background sessions.'),
      }).then(({ response }) => {
        if (response === 1 && window && !window.isDestroyed()) {
          renderCrashCount = 0;
          window.webContents.forcefullyCrashRenderer();
        } else if (response === 2) {
          forceQuit = true;
          connectAbort?.abort();
          if (core && !updating) core.shutdown?.();
          destroyTray();
          mayClose = true;
          app.exit(0);
        }
      }).catch(() => {}).finally(() => { unresponsiveDialogOpen = false; });
    });
    window.on('responsive', () => {
      void logStartupError(Error('Renderer window recovered responsiveness'));
    });
    window.webContents.on('render-process-gone', (_event, details) => {
      const reason = details?.reason || 'unknown';
      const exitCode = details?.exitCode ?? '';
      void logStartupError(Error(`Render process gone: reason=${reason} exitCode=${exitCode}`));
      if (closing || forceQuit || reason === 'clean-exit' || !window || window.isDestroyed()) return;
      const now = Date.now();
      if (now - lastRenderCrashAt > 60000) renderCrashCount = 0;
      lastRenderCrashAt = now;
      renderCrashCount += 1;
      if (renderCrashCount <= 1) {
        void (status.phase === 'ready' ? loadWorkspace({ forceClearCache: true }) : window.loadURL(startup)).catch(() => {});
        return;
      }
      void dialog.showMessageBox(window, {
        title: 'AnY',
        type: 'error',
        buttons: [dt('重新加载', 'Reload'), dt('打开日志', 'Open Logs'), dt('退出 AnY', 'Quit AnY')],
        defaultId: 0,
        cancelId: 2,
        message: dt('AnY 界面进程意外退出', 'AnY renderer process exited unexpectedly'),
        detail: dt(
          `原因：${reason}（代码：${exitCode}）。后台会话数据不会丢失。`,
          `Reason: ${reason} (code: ${exitCode}). Background session data will not be lost.`
        ),
      }).then(({ response }) => {
        if (response === 0 && window && !window.isDestroyed()) {
          renderCrashCount = 0;
          void (status.phase === 'ready' ? loadWorkspace({ forceClearCache: true }) : window.loadURL(startup)).catch(() => {});
        } else if (response === 1 && core?.log) {
          void shell.openPath(core.log);
        } else if (response === 2) {
          forceQuit = true;
          connectAbort?.abort();
          if (core && !updating) core.shutdown?.();
          destroyTray();
          mayClose = true;
          app.quit();
        }
      }).catch(() => {});
    });
    window.on('closed', () => {
      for (const child of BrowserWindow.getAllWindows()) {
        if (child !== window && !child.isDestroyed()) child.destroy();
      }
    });
    window.webContents.on('will-navigate', (event, url) => {
      event.preventDefault();
      external(url);
    });
    window.webContents.setWindowOpenHandler(({ url }) => {
      external(url);
      return { action: 'deny' };
    });
    window.webContents.on('context-menu', (_event, info) => {
      const items = [];
      if (info.isEditable) items.push({ role: 'cut' });
      if (info.selectionText || info.isEditable) items.push({ role: 'copy' });
      if (info.isEditable) items.push({ role: 'paste' }, { role: 'selectAll' });
      if (items.length) Menu.buildFromTemplate(items).popup({ window });
    });
    registerIpc();
    await window.loadURL(startup);
    connect();
  }).catch(async error => {
    await logStartupError(error);
    dialog.showErrorBox(dt('无法打开 AnY', 'Unable to Open AnY'), coreProblem(error));
    app.exit(1);
  });
}
