const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('tini', {
  // Library and launching
  listGames: () => ipcRenderer.invoke('library:list'),
  setupGame: (gameId) => ipcRenderer.invoke('game:setup', gameId),
  launchGame: (gameId, exePath) => ipcRenderer.invoke('game:launch', gameId, exePath),
  selectExe: () => ipcRenderer.invoke('dialog:select-exe'),
  lastReport: (gameId) => ipcRenderer.invoke('telemetry:last', gameId),
  onBackendEvent: (callback) => {
    const listener = (_event, data) => callback(data);
    ipcRenderer.on('backend:event', listener);
    return () => ipcRenderer.removeListener('backend:event', listener);
  },

  // Compatibility page
  systemInfo: () => ipcRenderer.invoke('system:info'),
  listPrefixes: () => ipcRenderer.invoke('prefix:list'),
  verifyDxvk: () => ipcRenderer.invoke('dxvk:verify'),
  openLogs: () => ipcRenderer.invoke('shell:open-logs'),

  // Settings
  getSettings: () => ipcRenderer.invoke('settings:get'),
  saveSettings: (settings) => ipcRenderer.invoke('settings:save', settings),

  quit: () => ipcRenderer.send('app:quit'),
});
