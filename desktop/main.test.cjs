'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { pathToFileURL } = require('node:url');
const { validateTheme, validateMode, readTheme, saveTheme, supportsAcrylic, bridgeArguments, createBridge } = require('./host.cjs');

test('only Catppuccin Mocha and Latte are accepted', () => {
  assert.equal(validateTheme('mocha'), 'mocha');
  assert.equal(validateTheme('latte'), 'latte');
  for (const value of ['dark', 'lavender', '../secrets', null, {}]) assert.throws(() => validateTheme(value));
});
test('mode and command input cannot become arbitrary process arguments', () => {
  assert.equal(validateMode('vpn'), 'vpn');
  assert.deepEqual(bridgeArguments('project', 'mode', 'ethernet'), [path.join('project', 'desktop_bridge.py'), 'mode', 'ethernet']);
  assert.throws(() => bridgeArguments('project', 'shell', 'whoami'));
  assert.throws(() => bridgeArguments('project', 'mode', 'ethernet; whoami'));
  assert.throws(() => bridgeArguments('project', 'status', 'vpn'));
});
test('theme storage is independent and rejects invalid preferences', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'routeflip-theme-test-'));
  const filename = path.join(directory, 'appearance.json');
  try {
    assert.equal(readTheme(filename), 'latte');
    saveTheme(filename, 'mocha');
    assert.equal(readTheme(filename), 'mocha');
    assert.deepEqual(JSON.parse(fs.readFileSync(filename)), { theme: 'mocha' });
    assert.throws(() => saveTheme(filename, 'lavender'));
  } finally { fs.rmSync(directory, { recursive: true }); }
});
test('native acrylic is gated to supported Windows releases', () => {
  assert.equal(supportsAcrylic('win32', '10.0.26300'), true);
  assert.equal(supportsAcrylic('win32', '10.0.19045'), false);
  assert.equal(supportsAcrylic('linux', '6.0.0'), false);
});
test('bridge status uses a fixed local helper with no shell or credentials', async () => {
  const calls = [];
  const fake = async (executable, args, options) => {
    calls.push({ executable, args, options });
    return { stdout: args.includes('-c') ? '1\n' : JSON.stringify({ ok: true, state: { installed: false, pendingRecovery: false, status: null, warning: null } }) };
  };
  const bridge = createBridge('project', fake, { ROUTEFLIP_PYTHON: 'C:\\Python\\python.exe' });
  assert.equal((await bridge('status')).installed, false);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].options.shell, undefined);
  assert.deepEqual(calls[1].args, [path.join('project', 'desktop_bridge.py'), 'status']);
});
test('unexpected helper output never leaks stderr to the renderer', async () => {
  let calls = 0;
  const fake = async () => { if (++calls === 1) return { stdout: '1' }; throw Object.assign(new Error('secret'), { stderr: 'private credentials', stdout: 'not-json' }); };
  await assert.rejects(createBridge('project', fake, {})('status'), error => !error.message.includes('secret') && !error.message.includes('private credentials'));
});

async function fakeDesktop({ demo = false, confirmation = 0, packaged = false } = {}) {
  const handlers = new Map();
  const backendCalls = [];
  const preferenceWrites = [];
  const runtimeCalls = [];
  const bridgeConfigurations = [];
  const state = { installed: true, pendingRecovery: false, warning: null,
    status: { mode: 'ethernet', adapter: 'Ethernet', openai_tunnels: 1, other_tunnels: 1 } };
  let window;
  let options;
  const electron = {
    app: { isPackaged: packaged, setName() {}, setAppUserModelId() {}, requestSingleInstanceLock: () => true,
      on() {}, setPath() {}, getPath: () => '/private-routeflip-appearance',
      getVersion: () => '0.2.0', whenReady: () => Promise.resolve(), quit() {} },
    BrowserWindow: class {
      constructor(value) {
        options = value;
        this.webContents = { mainFrame: { url: pathToFileURL(path.join(__dirname, 'index.html')).href },
          session: { setPermissionRequestHandler() {}, webRequest: { onBeforeRequest() {} } },
          setWindowOpenHandler() {}, on() {} };
        window = this;
      }
      setBackgroundMaterial() {} setBackgroundColor() {} on() {} once() {} loadFile() {}
      minimize() {} close() {} show() {} focus() {} isMinimized() { return false; }
    },
    ipcMain: { handle: (name, callback) => handlers.set(name, callback), on() {} },
    nativeTheme: { shouldUseHighContrastColors: false, prefersReducedTransparency: false },
    dialog: { showMessageBox: async () => ({ response: confirmation }), showErrorBox() {} },
    Menu: { setApplicationMenu() {} },
  };
  const helpers = {
    validateTheme, validateMode, readTheme: () => 'latte',
    saveTheme: (filename, theme) => preferenceWrites.push({ filename, theme }),
    supportsAcrylic: () => true,
    createBridge: (...args) => {
      bridgeConfigurations.push(args);
      return async (command, mode) => { backendCalls.push({ command, mode }); return state; };
    },
  };
  const fakeRequire = name => {
    if (name === 'electron') return electron;
    if (name === './host.cjs') return helpers;
    if (name === './runtime.cjs') return { prepareRuntime(...args) {
      if (!packaged || demo) throw new Error('Source/demo must not stage a packaged runtime');
      runtimeCalls.push(args);
      return '/persistent/runtime/verified';
    } };
    if (name === 'node:fs') return { mkdirSync() {} };
    return require(name);
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'main.cjs'), 'utf8'), {
    require: fakeRequire, __dirname,
    process: { argv: ['electron', '.', ...(demo ? ['--demo'] : [])], platform: 'win32',
      env: { LOCALAPPDATA: '/local-data', ROUTEFLIP_PYTHON: 'untrusted-system-python' }, resourcesPath: '/packaged/resources' },
    console,
  });
  await new Promise(resolve => setImmediate(resolve));
  const event = { sender: window.webContents, senderFrame: window.webContents.mainFrame };
  return { handlers, backendCalls, preferenceWrites, runtimeCalls, bridgeConfigurations, event, options };
}

test('desktop startup and theme switching never initialize or mutate the relay', async () => {
  const desktop = await fakeDesktop();
  assert.equal(desktop.backendCalls.length, 0);
  const state = await desktop.handlers.get('routeflip:state')(desktop.event);
  assert.equal(state.installed, true);
  assert.deepEqual(desktop.backendCalls.map(value => value.command), ['status']);
  await desktop.handlers.get('routeflip:set-theme')(desktop.event, 'mocha');
  assert.deepEqual(desktop.backendCalls.map(value => value.command), ['status']);
  assert.equal(desktop.preferenceWrites[0].theme, 'mocha');
  assert.equal(desktop.options.webPreferences.nodeIntegration, false);
  assert.equal(desktop.options.webPreferences.contextIsolation, true);
  assert.equal(desktop.options.webPreferences.sandbox, true);
});
test('native cancellation does not execute a backend mutation', async () => {
  const desktop = await fakeDesktop({ confirmation: 0 });
  const result = await desktop.handlers.get('routeflip:mode')(desktop.event, 'vpn');
  assert.equal(result.cancelled, true);
  assert.deepEqual(desktop.backendCalls.map(value => value.command), ['status']);
});
test('untrusted renderer and invalid modes are rejected before helper access', async () => {
  const desktop = await fakeDesktop();
  assert.throws(() => desktop.handlers.get('routeflip:install')({ sender: {}, senderFrame: {} }));
  assert.throws(() => desktop.handlers.get('routeflip:mode')(desktop.event, '--execute-code'));
  assert.equal(desktop.backendCalls.length, 0);
});
test('demo desktop never calls Python or persists real preferences', async () => {
  const desktop = await fakeDesktop({ demo: true });
  await desktop.handlers.get('routeflip:state')(desktop.event);
  await desktop.handlers.get('routeflip:set-theme')(desktop.event, 'mocha');
  await desktop.handlers.get('routeflip:mode')(desktop.event, 'vpn');
  assert.equal(desktop.backendCalls.length, 0);
  assert.equal(desktop.preferenceWrites.length, 0);
});

test('packaged app uses bundled Python in a durable runtime, never system Python', async () => {
  const desktop = await fakeDesktop({ packaged: true });
  assert.equal(desktop.runtimeCalls.length, 1);
  assert.equal(desktop.backendCalls.length, 0);
  const [backend, , environment] = desktop.bridgeConfigurations[0];
  assert.equal(backend, path.join('/persistent/runtime/verified', 'backend'));
  assert.equal(environment.ROUTEFLIP_PYTHON, path.join('/persistent/runtime/verified', 'python', 'python.exe'));
  await desktop.handlers.get('routeflip:state')(desktop.event);
  assert.deepEqual(desktop.backendCalls.map(value => value.command), ['status']);
});

test('packaged demo does not stage the runtime or invoke any Python', async () => {
  const desktop = await fakeDesktop({ packaged: true, demo: true });
  await desktop.handlers.get('routeflip:state')(desktop.event);
  assert.equal(desktop.runtimeCalls.length, 0);
  assert.equal(desktop.backendCalls.length, 0);
});
