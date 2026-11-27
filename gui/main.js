// tini launcher: Electron main process.
//
// The GUI never builds shell commands. Every backend call goes through
// runBackend(), which spawns `python3 -m tini --json ...` with an argument
// array, and reads back one JSON object per line.

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');

const BACKEND_DIR = path.join(__dirname, '..', 'backend');
const GAME_ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const settingsPath = path.join(app.getPath('userData'), 'settings.json');

const DEFAULT_SETTINGS = {
  dpi: 96,
  retina: false,
  dxvk_hud: '0',
  wine_path: '',
  python_path: '',
  exe_paths: {},
  telemetry: false,
  community_presets: false,
  api_url: '',
};

app.commandLine.appendSwitch('force-device-scale-factor', '1');

// Apps started from Finder get a minimal PATH; add Homebrew's so python3
// and wine64 are found.
const extraPath = ['/opt/homebrew/bin', '/usr/local/bin'];
process.env.PATH = [...extraPath, process.env.PATH || ''].join(path.delimiter);

// Community API: HTTPS only (a local test server on 127.0.0.1 is allowed).
function validApiUrl(value) {
  const url = String(value || '').trim();
  return url.startsWith('https://') || url.startsWith('http://127.0.0.1') ? url : '';
}

function readSettings() {
  try {
    return { ...DEFAULT_SETTINGS, ...JSON.parse(fs.readFileSync(settingsPath, 'utf-8')) };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

function writeSettings(settings) {
  fs.mkdirSync(path.dirname(settingsPath), { recursive: true });
  fs.writeFileSync(settingsPath, JSON.stringify(settings, null, 2));
}

// Run the backend. onEvent gets every {type: 'log'|'result'|'error'} object.
// Resolves with the result data, rejects with the error message.
function runBackend(args, onEvent = () => {}) {
  return new Promise((resolve, reject) => {
    const settings = readSettings();
    if (!fs.existsSync(settingsPath)) writeSettings(settings);
    const python = settings.python_path || 'python3';
    const child = spawn(python, ['-m', 'tini', '--json', '--settings', settingsPath, ...args], {
      cwd: BACKEND_DIR,
      env: process.env,
    });

    let buffer = '';
    let result;
    let error;
    let stderr = '';

    child.stdout.on('data', (chunk) => {
      buffer += chunk.toString();
      let nl;
      while ((nl = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (!line) continue;
        let event;
        try {
          event = JSON.parse(line);
        } catch {
          event = { type: 'log', message: line };
        }
        if (event.type === 'result') result = event.data;
        if (event.type === 'error') error = event.message;
        onEvent(event);
      }
    });
    child.stderr.on('data', (chunk) => { stderr += chunk.toString(); });
    child.on('error', (err) => reject(`Could not start ${python}: ${err.message}`));
    child.on('close', (code) => {
      if (error) return reject(error);
      if (code !== 0) return reject(stderr.trim() || `backend exited with code ${code}`);
      resolve(result);
    });
  });
}

function createWindow() {
  const win = new BrowserWindow({
    width: 960,
    height: 680,
    minWidth: 760,
    minHeight: 560,
    title: 'tini launcher',
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.loadFile('index.html');
}

// ---- IPC -------------------------------------------------------------

ipcMain.handle('library:list', () => runBackend(['list', '--all']));
ipcMain.handle('system:info', () => runBackend(['info']));
ipcMain.handle('prefix:list', () => runBackend(['prefix', 'list']));
ipcMain.handle('dxvk:verify', () => runBackend(['dxvk', 'verify']));

ipcMain.handle('game:setup', (event, gameId) => {
  if (!GAME_ID.test(gameId)) return Promise.reject('invalid game id');
  return runBackend(['setup', gameId], (e) => event.sender.send('backend:event', e));
});

ipcMain.handle('game:launch', (event, gameId, exePath) => {
  if (!GAME_ID.test(gameId)) return Promise.reject('invalid game id');
  if (typeof exePath !== 'string' || !exePath.toLowerCase().endsWith('.exe')) {
    return Promise.reject('choose a .exe file first');
  }
  const settings = readSettings();
  settings.exe_paths = { ...settings.exe_paths, [gameId]: exePath };
  writeSettings(settings);
  return runBackend(['launch', gameId, exePath], (e) => event.sender.send('backend:event', e));
});

ipcMain.handle('dialog:select-exe', async (event) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  const result = await dialog.showOpenDialog(win, {
    properties: ['openFile'],
    filters: [{ name: 'Windows executables', extensions: ['exe'] }],
  });
  return result.canceled || result.filePaths.length === 0 ? null : result.filePaths[0];
});

ipcMain.handle('settings:get', () => readSettings());

ipcMain.handle('telemetry:last', (_event, gameId) => {
  if (!GAME_ID.test(gameId)) return Promise.reject('invalid game id');
  return runBackend(['telemetry', 'last', gameId]);
});

ipcMain.handle('settings:save', (_event, incoming) => {
  const current = readSettings();
  const dpi = Math.min(480, Math.max(72, parseInt(incoming.dpi, 10) || 96));
  const next = {
    ...current,
    dpi,
    retina: Boolean(incoming.retina),
    dxvk_hud: String(incoming.dxvk_hud || '0'),
    wine_path: String(incoming.wine_path || ''),
    python_path: String(incoming.python_path || ''),
    telemetry: Boolean(incoming.telemetry),
    community_presets: Boolean(incoming.community_presets),
    api_url: validApiUrl(incoming.api_url),
  };
  writeSettings(next);
  return next;
});

ipcMain.handle('shell:open-logs', async () => {
  const info = await runBackend(['info']);
  const logs = path.join(info.tini_home, 'logs');
  fs.mkdirSync(logs, { recursive: true });
  return shell.openPath(logs);
});

ipcMain.on('app:quit', () => app.quit());

app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
