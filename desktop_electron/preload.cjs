const { contextBridge, ipcRenderer } = require('electron');

if (process.isMainFrame) {
  contextBridge.exposeInMainWorld('anyDesktop', {
    kind: 'electron',
    nativeHeartbeat: true,
    canChooseWorkdir: () => true,
    canChooseAgentFile: () => true,
    ready: callback => callback(),
    getStatus: () => ipcRenderer.invoke('desktop:status'),
    onStatus: callback => {
      const listener = (_event, status) => callback(status);
      ipcRenderer.on('desktop:status', listener);
      return () => ipcRenderer.removeListener('desktop:status', listener);
    },
    getWindowState: () => ipcRenderer.invoke('desktop:window-state'),
    onWindowState: callback => {
      const listener = (_event, state) => callback(state);
      ipcRenderer.on('desktop:window-state', listener);
      return () => ipcRenderer.removeListener('desktop:window-state', listener);
    },
    syncTheme: theme => ipcRenderer.send('desktop:titlebar-theme', theme),
    syncLang: lang => ipcRenderer.send('desktop:lang', lang),
    getLang: () => ipcRenderer.invoke('desktop:get-lang'),
    notify: payload => ipcRenderer.send('desktop:notify', payload),
    onFocusRoom: callback => {
      const listener = (_event, roomId) => callback(roomId);
      ipcRenderer.on('desktop:focus-room', listener);
      return () => ipcRenderer.removeListener('desktop:focus-room', listener);
    },
    getProtocolReturnEnabled: () => ipcRenderer.invoke('desktop:protocol-return-enabled'),
    onAuthReturn: callback => {
      const listener = (_event, payload) => callback(payload);
      ipcRenderer.on('desktop:auth-return', listener);
      ipcRenderer.send('desktop:auth-return-ready');
      return () => ipcRenderer.removeListener('desktop:auth-return', listener);
    },
    getPrefs: () => ipcRenderer.invoke('desktop:get-prefs'),
    setPrefs: patch => ipcRenderer.invoke('desktop:set-prefs', patch),
    getCoreInfo: () => ipcRenderer.invoke('desktop:core-info'),
    retry: () => ipcRenderer.invoke('desktop:retry'),
    recoverCore: () => ipcRenderer.invoke('desktop:recover-core'),
    openLogs: () => ipcRenderer.invoke('desktop:logs'),
    openDataDir: () => ipcRenderer.invoke('desktop:open-data-dir'),
    openHost: address => ipcRenderer.invoke('desktop:open-host', address),
    openPath: targetPath => ipcRenderer.invoke('desktop:open-path', targetPath),
    openTerminal: targetPath => ipcRenderer.invoke('desktop:open-terminal', targetPath),
    showDownloadedUpdate: () => ipcRenderer.invoke('desktop:show-downloaded-update'),
    reportUpdateState: state => ipcRenderer.send('desktop:update-state', state),
    chooseWorkdir: () => ipcRenderer.invoke('desktop:workdir'),
    chooseAgentFile: () => ipcRenderer.invoke('desktop:agent-file'),
    close: () => ipcRenderer.invoke('desktop:close'),
  });
  contextBridge.exposeInMainWorld('__ANY_NATIVE_HEARTBEAT__', true);
}
