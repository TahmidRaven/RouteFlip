'use strict';

const { app, BrowserWindow, ipcMain, nativeTheme, dialog, Menu, Tray } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { pathToFileURL } = require('node:url');
const { validateTheme, validateMode, readTheme, saveTheme, supportsAcrylic, createBridge } = require('./host.cjs');
const { prepareRuntime } = require('./runtime.cjs');

const root = path.resolve(__dirname, '..');
const entry = path.join(__dirname, 'index.html');
const entryURL = pathToFileURL(entry).href;
const demo = process.argv.includes('--demo');
const argument = name => process.argv.find(item => item.startsWith(`--${name}=`))?.slice(name.length + 3);
const requestedTheme = argument('theme');
const capturePath = argument('capture');
if (requestedTheme) validateTheme(requestedTheme);
if (capturePath && !demo) throw new Error('Image capture is available only in isolated demo mode.');

app.setName('RouteFlip');
app.setAppUserModelId('com.tahmidraven.routeflip');
const ownsInstance = demo || app.requestSingleInstanceLock();
app.on('second-instance', () => showWindow());
if (demo) {
  const isolated = path.join(os.tmpdir(), 'opencode', 'routeflip-desktop-demo');
  fs.mkdirSync(isolated, { recursive: true });
  app.setPath('userData', isolated);
}

let win;
let theme;
let backdrop = 'solid';
let mutationBusy = false;
let snapshot = null;
let demoMode = 'ethernet';
let bridge;
let tray = null;
let quitting = false;
const preferences = () => path.join(app.getPath('userData'), 'appearance.json');

function showWindow() {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function hideWindow() {
  if (!win || win.isDestroyed() || mutationBusy) return;
  // Electron can treat a minimized Windows widget as already invisible, making
  // hide() a no-op that leaves its taskbar button. Restore before hiding it.
  if (win.isMinimized()) win.restore();
  win.hide();
}

function operationNotice() {
  showWindow();
  dialog.showMessageBox(win, { type: 'info', message: 'A connection operation is still running.', detail: 'Wait for it to finish before quitting RouteFlip.' });
}

function createTray() {
  // Demos must terminate normally and never leave a background tray process.
  if (demo || process.platform !== 'win32') return;
  try {
    tray = new Tray(path.join(root, 'assets', 'app-icon.ico'));
    tray.setToolTip('RouteFlip — Click to open');
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: 'Open RouteFlip', click: showWindow },
      { label: 'Hide to tray', click: hideWindow },
      { type: 'separator' },
      { label: 'Quit RouteFlip (relay keeps running)', click: () => app.quit() },
    ]));
    tray.on('click', showWindow);
    tray.on('double-click', showWindow);
  } catch {
    // If the shell cannot create a tray icon, closing must still really exit.
    if (tray) tray.destroy();
    tray = null;
  }
}

function assertSender(event) {
  if (!win || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
      event.senderFrame.url.split('#')[0] !== entryURL) {
    throw new Error('Untrusted desktop request');
  }
}

function decorate(state) {
  return { ...state, theme, demo, backdrop, tray: Boolean(tray), version: app.getVersion() };
}

async function getState() {
  if (demo) {
    return decorate({ installed: true, pendingRecovery: false, warning: null,
      status: { mode: demoMode, adapter: 'Ethernet', openai_tunnels: 3, other_tunnels: 1 } });
  }
  snapshot = await bridge('status');
  return decorate(snapshot);
}

async function confirmOperation(action, mode) {
  if (mutationBusy) throw new Error('Another connection operation is still running.');
  if (demo) {
    if (action === 'mode') demoMode = mode;
    return getState();
  }
  const explanations = {
    install: ['Set up / start the local relay?', 'Initial setup changes only OpenCode’s HTTPS proxy and a current-user login startup entry. OpenCode briefly reconnects. VPN, routes, DNS, firewall and certificates are not changed.'],
    mode: ['Switch the OpenAI connection?', 'Active OpenAI responses may be interrupted while connections move to the selected route. Other apps and your office VPN settings are not changed. Switch between responses.'],
    restore: ['Restore original OpenCode settings?', 'Remove RouteFlip’s proxy/startup configuration and reconnect OpenCode using its original settings. Your office VPN is not disconnected.'],
  };
  mutationBusy = true;
  try {
    const [message, detail] = explanations[action];
    const choice = await dialog.showMessageBox(win, {
      type: 'question', title: 'RouteFlip', message, detail,
      buttons: ['Cancel', 'Continue'], defaultId: 0, cancelId: 0, noLink: true,
    });
    if (choice.response !== 1) return { ...await getState(), cancelled: true };
    snapshot = await bridge(action, mode);
    return decorate(snapshot);
  } finally { mutationBusy = false; }
}

function updateNativeTheme() {
  nativeTheme.themeSource = theme === 'mocha' ? 'dark' : 'light';
  if (backdrop === 'solid' && win) win.setBackgroundColor(theme === 'mocha' ? '#1e1e2e' : '#eff1f5');
}

app.whenReady().then(() => {
  if (!ownsInstance) { app.quit(); return; }
  if (app.isPackaged && !demo) {
    const localData = process.env.LOCALAPPDATA || app.getPath('userData');
    const runtime = prepareRuntime(path.join(process.resourcesPath, 'runtime'), path.join(localData, 'RouteFlip', 'runtime'));
    bridge = createBridge(path.join(runtime, 'backend'), undefined, {
      ...process.env, ROUTEFLIP_PYTHON: path.join(runtime, 'python', 'python.exe'),
    });
  } else {
    bridge = createBridge(root);
  }
  theme = requestedTheme || (demo ? 'latte' : readTheme(preferences()));
  updateNativeTheme();
  const reduced = nativeTheme.shouldUseHighContrastColors || nativeTheme.prefersReducedTransparency === true;
  backdrop = !process.argv.includes('--solid') && !reduced && supportsAcrylic() ? 'acrylic' : 'solid';
  win = new BrowserWindow({
    width: 432, height: 768, minWidth: 380, minHeight: 690,
    maxWidth: 560, show: false, frame: false, resizable: true,
    transparent: backdrop === 'acrylic', backgroundColor: backdrop === 'acrylic' ? '#00000000' : (theme === 'mocha' ? '#1e1e2e' : '#eff1f5'),
    roundedCorners: true, hasShadow: true, title: 'RouteFlip',
    icon: path.join(root, 'assets', 'app-icon.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true,
      nodeIntegration: false, sandbox: true, webSecurity: true,
      allowRunningInsecureContent: false, webviewTag: false, spellcheck: false,
      partition: demo ? 'routeflip-demo' : 'persist:routeflip-desktop',
    },
  });
  if (backdrop === 'acrylic') {
    try { win.setBackgroundMaterial('acrylic'); }
    catch { backdrop = 'solid'; updateNativeTheme(); }
  }
  Menu.setApplicationMenu(null);
  createTray();
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', event => event.preventDefault());
  win.webContents.on('will-redirect', event => event.preventDefault());
  win.webContents.session.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  win.webContents.session.webRequest.onBeforeRequest((details, callback) => {
    callback({ cancel: !details.url.startsWith('file:') && !details.url.startsWith('data:') });
  });
  win.on('close', event => {
    if (mutationBusy) {
      event.preventDefault();
      operationNotice();
    } else if (tray && !quitting) {
      event.preventDefault();
      hideWindow();
    }
  });
  win.on('minimize', () => {
    if (tray && !mutationBusy) {
      // Finish the native event first, and ignore a stale minimize after the
      // user has reopened the window. Our titlebar hides directly instead.
      setImmediate(() => {
        if (tray && !quitting && !win.isDestroyed() && win.isMinimized()) hideWindow();
      });
    }
  });

  ipcMain.handle('routeflip:state', event => { assertSender(event); return getState(); });
  ipcMain.handle('routeflip:info', event => { assertSender(event); return { theme, demo, backdrop, tray: Boolean(tray), version: app.getVersion() }; });
  ipcMain.handle('routeflip:theme', event => { assertSender(event); return theme; });
  ipcMain.handle('routeflip:set-theme', (event, value) => {
    assertSender(event);
    const next = validateTheme(value);
    if (!demo) saveTheme(preferences(), next);
    theme = next;
    updateNativeTheme();
    return theme;
  });
  ipcMain.handle('routeflip:install', event => { assertSender(event); return confirmOperation('install'); });
  ipcMain.handle('routeflip:mode', (event, value) => { assertSender(event); return confirmOperation('mode', validateMode(value)); });
  ipcMain.handle('routeflip:restore', event => { assertSender(event); return confirmOperation('restore'); });
  ipcMain.on('routeflip:minimize', event => {
    assertSender(event);
    if (mutationBusy) return;
    if (tray) hideWindow();
    else win.minimize();
  });
  ipcMain.on('routeflip:close', event => { assertSender(event); win.close(); });

  win.once('ready-to-show', () => win.show());
  if (capturePath) {
    win.webContents.once('did-finish-load', async () => {
      try {
        await win.webContents.executeJavaScript(`new Promise((resolve, reject) => {
          const ready = () => document.documentElement.dataset.theme === ${JSON.stringify(theme)} &&
            document.getElementById('status-label')?.textContent.startsWith('Demo ·');
          if (ready()) { resolve(); return; }
          const observer = new MutationObserver(() => {
            if (ready()) { clearTimeout(timer); observer.disconnect(); resolve(); }
          });
          const timer = setTimeout(() => { observer.disconnect(); reject(new Error('Demo IPC was not ready')); }, 15000);
          observer.observe(document.documentElement, { attributes: true, childList: true, subtree: true, characterData: true });
        })`);
        await win.webContents.executeJavaScript('document.fonts.ready.then(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))');
        await win.webContents.executeJavaScript('Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {})))');
        await win.webContents.executeJavaScript('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))');
        const image = await win.webContents.capturePage();
        const destination = path.resolve(capturePath);
        fs.mkdirSync(path.dirname(destination), { recursive: true });
        fs.writeFileSync(destination, image.toPNG());
        console.log(JSON.stringify({ capture: destination, theme, backdrop, demo: true }));
      } catch {
        console.error('Demo image capture failed.');
        process.exitCode = 1;
      } finally { app.quit(); }
    });
  }
  win.loadFile(entry);
}).catch(() => {
  dialog.showErrorBox('RouteFlip could not start', 'The desktop shell could not load. Your relay and VPN settings were not changed.');
  app.quit();
});

app.on('window-all-closed', () => app.quit());
app.on('before-quit', event => {
  if (mutationBusy) {
    event.preventDefault();
    operationNotice();
  } else {
    quitting = true;
  }
});
app.on('will-quit', () => {
  if (tray) { tray.destroy(); tray = null; }
});
