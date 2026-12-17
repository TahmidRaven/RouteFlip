'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { validTheme, nextTheme, countLabel, normalizeSnapshot, deriveView, isCancelled, createController } = require('./renderer.js');

const page = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');
const css = fs.readFileSync(path.join(__dirname, 'styles.css'), 'utf8');
const source = fs.readFileSync(path.join(__dirname, 'renderer.js'), 'utf8');
const ready = (overrides = {}) => ({ installed: true, pendingRecovery: false,
  status: { mode: 'ethernet', adapter: 'Ethernet', openai_tunnels: 3, other_tunnels: 1 },
  warning: null, theme: 'mocha', demo: false, backdrop: 'acrylic', ...overrides });

function fakeDocument() {
  const elements = new Map([...page.matchAll(/id="([^"]+)"/g)].map(([, id]) => [id, {
    textContent: '', className: '', dataset: {}, hidden: false, disabled: false, attributes: {}, listeners: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(name, callback) { this.listeners[name] = callback; }
  }]));
  return { documentElement: { dataset: {} }, listeners: {},
    getElementById(id) { assert.ok(elements.has(id), 'DOM id exists: ' + id); return elements.get(id); },
    addEventListener(name, callback) { this.listeners[name] = callback; } };
}

function harness(initial = ready()) {
  const document = fakeDocument();
  const calls = [];
  const bridge = {};
  for (const method of ['getInfo', 'getState', 'install', 'restore', 'setMode', 'setTheme', 'minimize', 'close']) {
    bridge[method] = async (...args) => {
      calls.push([method, ...args]);
      if (method === 'setTheme') return args[0];
      if (method === 'getInfo') return { theme: initial.theme, demo: initial.demo, backdrop: initial.backdrop, version: '1.0.0' };
      return initial;
    };
  }
  const controller = createController(document, bridge);
  return { document, calls, bridge, controller, element: id => document.getElementById(id) };
}

test('only official theme names and safe counts are accepted', () => {
  assert.equal(validTheme('latte'), 'latte');
  assert.equal(validTheme('lavender'), 'mocha');
  assert.equal(nextTheme('mocha'), 'latte');
  assert.equal(nextTheme('latte'), 'mocha');
  assert.equal(countLabel(0), '0');
  for (const value of [-1, 0.5, NaN, Infinity, '3', null]) assert.equal(countLabel(value), '—');
});

test('untrusted or incomplete snapshots cannot imply a known connection', () => {
  for (const value of [undefined, null, [], {}, { installed: 'true' }, ready({ status: {} }), ready({ status: { mode: 'connected' } })]) {
    const view = deriveView(value);
    assert.equal(view.known, false);
    assert.equal(view.checked, false);
    assert.equal(view.switchDisabled, true);
    assert.notEqual(view.tone, 'confirmed');
  }
  const safe = normalizeSnapshot(ready({ theme: 'bad', backdrop: 'bad', status: { mode: 'vpn', adapter: 42 } }));
  assert.equal(safe.theme, 'mocha');
  assert.equal(safe.backdrop, 'solid');
  assert.equal(safe.status.adapter, '—');
});

test('Ethernet switch reflects confirmed relay state, not install presence', () => {
  const view = deriveView(ready());
  assert.equal(view.checked, true);
  assert.equal(view.switchDisabled, false);
  assert.equal(view.setupHidden, true);
  assert.equal(view.restoreDisabled, false);
  const normal = deriveView(ready({ status: { mode: 'vpn' } }));
  assert.equal(normal.checked, false);
  assert.equal(normal.route, 'System / VPN');
  const stopped = deriveView(ready({ status: null }));
  assert.equal(stopped.setupHidden, false);
  assert.equal(stopped.setupLabel, 'Start local relay');
  assert.equal(stopped.checked, false);
});

test('recovery takes precedence even with an apparently valid route', () => {
  for (const installed of [true, false, null]) {
    const view = deriveView(ready({ installed, pendingRecovery: true }));
    assert.equal(view.known, false);
    assert.equal(view.checked, false);
    assert.equal(view.setupDisabled, true);
    assert.equal(view.restoreDisabled, false);
    assert.equal(view.restoreLabel, 'Finish restoring');
  }
});

test('busy and preview states disable privileged actions', () => {
  for (const options of [{ busy: true }, { preview: true }]) {
    const view = deriveView(ready(), options);
    assert.equal(view.switchDisabled, true);
    assert.equal(view.setupDisabled, true);
    assert.equal(view.restoreDisabled, true);
    assert.equal(view.refreshDisabled, true);
  }
  assert.equal(deriveView(ready(), { preview: true }).checked, false);
  assert.match(deriveView(ready(), { preview: true }).label, /Preview/);
});

test('startup performs exactly one state read and one host metadata read with no mutations', async () => {
  const h = harness();
  await h.controller.start();
  assert.deepEqual(h.calls, [['getState'], ['getInfo']]);
  assert.equal(h.element('route-toggle').attributes['aria-checked'], 'true');
  assert.equal(h.element('adapter').textContent, 'Ethernet');
  assert.equal(h.element('openai-tunnels').textContent, '3');
  assert.equal(h.element('other-tunnels').textContent, '1');
  assert.equal(h.document.documentElement.dataset.backdrop, 'acrylic');
});

test('window buttons explain tray behavior only when the host confirms a tray icon exists', async () => {
  for (const tray of [true, false, 'true']) {
    const h = harness(ready({ tray }));
    h.bridge.getInfo = async () => ({ theme: 'mocha', tray });
    await h.controller.start();
    assert.equal(h.element('close').attributes['aria-label'], tray === true ? 'Hide to Windows tray' : 'Close window');
    assert.equal(h.element('minimize').title, tray === true ? 'Hide to Windows tray' : 'Minimize window');
    assert.deepEqual(h.calls, [['getState']]);
  }
});

test('host appearance initializes independently even when Python state inspection fails', async () => {
  const h = harness();
  h.bridge.getInfo = async () => {
    h.calls.push(['getInfo']);
    return { theme: 'latte', backdrop: 'translucent', demo: true, version: '1.0.0' };
  };
  h.bridge.getState = async () => { h.calls.push(['getState']); throw new Error('Python inspection unavailable'); };
  await h.controller.start();
  assert.deepEqual(h.calls.map(([name]) => name).sort(), ['getInfo', 'getState']);
  assert.equal(h.document.documentElement.dataset.theme, 'latte');
  assert.equal(h.document.documentElement.dataset.backdrop, 'translucent');
  assert.match(h.element('theme-icon').className, /icon-moon/);
  assert.equal(h.element('preview-badge').hidden, false);
  assert.equal(h.element('preview-badge').textContent, 'Demo');
  assert.equal(h.controller.getView().known, false);
  assert.equal(h.element('notice').textContent, 'Python inspection unavailable');
});

test('state inspection succeeds even if metadata throws, rejects, or is unavailable', async () => {
  for (const getInfo of [undefined, () => { throw new Error('Unavailable'); }, async () => { throw new Error('Rejected'); }]) {
    const h = harness(ready({ theme: 'latte' }));
    h.bridge.getInfo = getInfo;
    await h.controller.start();
    assert.deepEqual(h.calls, [['getState']]);
    assert.equal(h.controller.getView().known, true);
    assert.equal(h.document.documentElement.dataset.theme, 'latte');
    assert.equal(h.element('notice').dataset.tone, 'neutral');
  }
});

test('host metadata accepts only valid appearance values and cannot assert network ownership', async () => {
  const h = harness();
  h.bridge.getState = async () => { throw new Error('Inspection unavailable'); };
  h.bridge.getInfo = async () => ({ theme: 'lavender', backdrop: 'wallpaper', demo: 'true',
    installed: true, pendingRecovery: true, status: ready().status });
  await h.controller.start();
  assert.equal(h.document.documentElement.dataset.theme, 'mocha');
  assert.equal(h.document.documentElement.dataset.backdrop, 'solid');
  assert.equal(h.element('preview-badge').hidden, true);
  assert.equal(h.controller.getView().state.installed, null);
  assert.equal(h.controller.getView().state.pendingRecovery, false);
  assert.equal(h.element('route-toggle').disabled, true);
});

test('metadata can finish while state is pending and remains after the state read fails', async () => {
  const h = harness();
  let failState;
  h.bridge.getState = () => new Promise((resolve, reject) => { failState = reject; });
  h.bridge.getInfo = async () => ({ theme: 'latte', backdrop: 'acrylic', demo: false });
  const pending = h.controller.start();
  await Promise.resolve();
  assert.equal(h.document.documentElement.dataset.theme, 'latte');
  assert.equal(h.document.documentElement.dataset.backdrop, 'acrylic');
  assert.equal(h.element('route-toggle').disabled, true);
  failState(new Error('State failed later'));
  await pending;
  assert.equal(h.document.documentElement.dataset.theme, 'latte');
  assert.equal(h.document.documentElement.dataset.backdrop, 'acrylic');
  assert.equal(h.controller.getView().known, false);
});

test('plain browser preview disables actions, does not require a bridge, and saves only its theme', async () => {
  const document = fakeDocument();
  const writes = [];
  const controller = createController(document, undefined, {
    getItem: () => 'latte', setItem: (...args) => writes.push(args)
  });
  await controller.start();
  assert.equal(document.documentElement.dataset.theme, 'latte');
  assert.equal(document.getElementById('preview-badge').hidden, false);
  for (const id of ['route-toggle', 'setup', 'restore', 'refresh', 'minimize', 'close']) assert.equal(document.getElementById(id).disabled, true);
  for (const method of ['install', 'setMode', 'restore', 'getState']) await controller.runAction(method, 'ethernet');
  await controller.toggleTheme();
  assert.equal(document.documentElement.dataset.theme, 'mocha');
  assert.deepEqual(writes, [['routeflip-preview-theme', 'mocha']]);
  assert.match(document.getElementById('notice').textContent, /Preview only/);
});

test('theme change only calls setTheme, updates icon/label, and preserves network state', async () => {
  const h = harness();
  await h.controller.start();
  h.calls.length = 0;
  await h.controller.toggleTheme();
  assert.deepEqual(h.calls, [['setTheme', 'latte']]);
  assert.equal(h.document.documentElement.dataset.theme, 'latte');
  assert.match(h.element('theme-icon').className, /icon-moon/);
  assert.match(h.element('theme-toggle').attributes['aria-label'], /Mocha dark/);
  assert.equal(h.controller.getView().checked, true);
  await h.controller.toggleTheme();
  assert.equal(h.document.documentElement.dataset.theme, 'mocha');
  assert.match(h.element('theme-icon').className, /icon-sun/);
});

test('all action buttons remain disabled until a request settles; double actions are ignored', async () => {
  const h = harness();
  await h.controller.start();
  let finish;
  h.bridge.setMode = () => new Promise(resolve => { finish = resolve; });
  const pending = h.controller.runAction('setMode', 'vpn');
  for (const id of ['route-toggle', 'setup', 'restore', 'refresh', 'theme-toggle', 'minimize', 'close']) assert.equal(h.element(id).disabled, true, id);
  assert.equal(h.element('route-toggle').attributes['aria-checked'], 'true', 'no optimistic mode update');
  h.calls.length = 0;
  await h.controller.runAction('restore');
  await h.controller.toggleTheme();
  assert.deepEqual(h.calls, []);
  finish(ready({ status: { mode: 'vpn' } }));
  await pending;
  assert.equal(h.element('route-toggle').disabled, false);
  assert.equal(h.element('route-toggle').attributes['aria-checked'], 'false');
});

test('native confirmation cancellation preserves state and notice, without an error or extra read', async () => {
  const h = harness();
  await h.controller.start();
  const previous = h.element('notice').textContent;
  for (const result of [false, { cancelled: true }, { canceled: true }, { ...ready({ installed: false }), cancelled: true }]) {
    h.calls.length = 0;
    h.bridge.restore = async () => result;
    await h.controller.runAction('restore');
    assert.equal(h.controller.getView().checked, true);
    assert.equal(h.element('notice').textContent, previous);
    assert.equal(h.element('notice').dataset.tone, 'neutral');
    assert.deepEqual(h.calls, []);
  }
  assert.equal(isCancelled({ cancelled: false }), false);
});

test('rejected cancellation is also not an error', async () => {
  const h = harness();
  await h.controller.start();
  const previous = h.element('notice').textContent;
  h.bridge.setMode = async () => { throw Object.assign(new Error('cancelled'), { code: 'ERR_CANCELLED' }); };
  await h.controller.runAction('setMode', 'vpn');
  assert.equal(h.controller.getView().checked, true);
  assert.equal(h.element('notice').textContent, previous);
});

test('failed reads invalidate stale route, preserve recovery and enable explicit restore', async () => {
  const h = harness(ready({ pendingRecovery: true }));
  await h.controller.start();
  h.bridge.getState = async () => { throw new Error('Relay unavailable'); };
  await h.controller.runAction('getState');
  assert.equal(h.element('restore').disabled, false);
  assert.equal(h.element('setup').disabled, true);
  assert.equal(h.element('route-toggle').disabled, true);
  assert.equal(h.element('notice').dataset.tone, 'error');
  assert.equal(h.element('adapter').textContent, '—');
});

test('failed actions invalidate last confirmed connection rather than claiming success', async () => {
  const h = harness();
  await h.controller.start();
  h.bridge.setMode = async () => { throw new Error('The mode change failed'); };
  await h.controller.runAction('setMode', 'vpn');
  assert.equal(h.controller.getView().known, false);
  assert.equal(h.element('route-toggle').disabled, true);
  assert.equal(h.element('setup-label').textContent, 'Start local relay');
  assert.equal(h.element('notice').textContent, 'The mode change failed');
});

test('failed install reconciles recovery ownership without retrying the mutation', async () => {
  const h = harness(ready({ installed: false, status: null }));
  await h.controller.start();
  h.calls.length = 0;
  h.bridge.install = async () => { h.calls.push(['install']); throw new Error('Setup partially completed'); };
  h.bridge.getState = async () => {
    h.calls.push(['getState']);
    return ready({ installed: false, pendingRecovery: true, status: null });
  };
  await h.controller.runAction('install');
  assert.deepEqual(h.calls, [['install'], ['getState']]);
  assert.equal(h.controller.getView().state.pendingRecovery, true);
  assert.equal(h.element('restore').disabled, false);
  assert.equal(h.element('restore').textContent, 'Finish restoring');
  assert.equal(h.element('setup').disabled, true);
  assert.equal(h.element('route-toggle').disabled, true);
  assert.match(h.element('notice').textContent, /Setup partially completed/);
});

test('failed mutation plus failed reconciliation leaves explicit Restore and refresh available', async () => {
  const h = harness(ready({ installed: false, status: null }));
  await h.controller.start();
  h.calls.length = 0;
  h.bridge.install = async () => { h.calls.push(['install']); throw new Error('Setup failed'); };
  h.bridge.getState = async () => { h.calls.push(['getState']); throw new Error('Inspection failed'); };
  await h.controller.runAction('install');
  assert.deepEqual(h.calls, [['install'], ['getState']]);
  assert.equal(h.element('restore').disabled, false);
  assert.equal(h.element('refresh').disabled, false);
  assert.equal(h.element('setup').disabled, true);
  assert.equal(h.element('route-toggle').disabled, true);
  assert.equal(h.controller.getView().state.installed, null);
  assert.match(h.element('route-label').textContent, /unknown/i);
  await h.controller.runAction('install');
  assert.deepEqual(h.calls, [['install'], ['getState']], 'never retry a mutation automatically or while ownership is unknown');
  h.bridge.getState = async () => ready({ installed: false, status: null });
  await h.controller.runAction('getState');
  assert.equal(h.element('setup').disabled, false);
  assert.equal(h.element('restore').disabled, true);
});

test('unknown ownership fallback allows a user-requested Restore without automatic retries', async () => {
  const h = harness(ready({ installed: false, status: null }));
  await h.controller.start();
  h.calls.length = 0;
  h.bridge.install = async () => { h.calls.push(['install']); throw new Error('Setup failed'); };
  h.bridge.getState = async () => { h.calls.push(['getState']); throw new Error('Inspection failed'); };
  await h.controller.runAction('install');
  h.bridge.restore = async () => { h.calls.push(['restore']); return ready({ installed: false, status: null }); };
  await h.controller.runAction('restore');
  assert.deepEqual(h.calls, [['install'], ['getState'], ['restore']]);
  assert.equal(h.element('setup').disabled, false);
  assert.equal(h.element('restore').disabled, true);
  assert.equal(h.controller.getView().state.ownershipUnknown, false);
});

test('failed restore reconciles a remaining recovery backup before releasing action buttons', async () => {
  const h = harness();
  await h.controller.start();
  h.calls.length = 0;
  let reconcile;
  h.bridge.restore = async () => { h.calls.push(['restore']); throw new Error('Restore incomplete'); };
  h.bridge.getState = () => { h.calls.push(['getState']); return new Promise(resolve => { reconcile = resolve; }); };
  const pending = h.controller.runAction('restore');
  await Promise.resolve();
  assert.equal(h.element('restore').disabled, true);
  assert.equal(h.element('refresh').disabled, true);
  reconcile(ready({ installed: false, pendingRecovery: true, status: null }));
  await pending;
  assert.deepEqual(h.calls, [['restore'], ['getState']]);
  assert.equal(h.element('restore').disabled, false);
  assert.equal(h.element('setup').disabled, true);
  assert.equal(h.element('restore').textContent, 'Finish restoring');
});

test('failed theme save does not invalidate or alter connection state', async () => {
  const h = harness();
  await h.controller.start();
  h.bridge.setTheme = async () => { throw new Error('Cannot save'); };
  await h.controller.toggleTheme();
  assert.equal(h.document.documentElement.dataset.theme, 'mocha');
  assert.equal(h.controller.getView().checked, true);
  assert.match(h.element('notice').textContent, /connection is unchanged/);
});

test('cancelled theme saves restore the prior icon and do not surface errors', async () => {
  const h = harness();
  await h.controller.start();
  const notice = h.element('notice').textContent;
  h.bridge.setTheme = async () => ({ cancelled: true });
  await h.controller.toggleTheme();
  assert.equal(h.document.documentElement.dataset.theme, 'mocha');
  assert.match(h.element('theme-icon').className, /icon-sun/);
  assert.equal(h.element('notice').textContent, notice);
  assert.equal(h.controller.getView().checked, true);
});

test('recovery blocks setup even if invoked outside a disabled button', async () => {
  const h = harness(ready({ installed: false, pendingRecovery: true, status: null }));
  await h.controller.start();
  h.calls.length = 0;
  await h.controller.runAction('install');
  await h.controller.runAction('setMode', 'ethernet');
  assert.deepEqual(h.calls, []);
  assert.equal(h.element('restore').disabled, false);
});

test('explicit setup and restore accept snapshots and never perform unrelated actions', async () => {
  const h = harness(ready({ installed: false, status: null }));
  await h.controller.start();
  h.calls.length = 0;
  h.bridge.install = async () => { h.calls.push(['install']); return { state: ready() }; };
  await h.controller.runAction('install');
  assert.deepEqual(h.calls, [['install']]);
  assert.equal(h.controller.getView().checked, true);
  h.bridge.restore = async () => { h.calls.push(['restore']); return ready({ installed: false, status: null }); };
  await h.controller.runAction('restore');
  assert.deepEqual(h.calls, [['install'], ['restore']]);
  assert.equal(h.controller.getView().known, false);
  assert.equal(h.element('setup').disabled, false);
  assert.equal(h.element('restore').disabled, true);
});

test('bridge warnings and arbitrary adapter text stay text-only', async () => {
  const warning = '<img src=x onerror=alert(1)>';
  const h = harness(ready({ warning, status: { mode: 'ethernet', adapter: '<script>bad</script>' } }));
  await h.controller.start();
  assert.equal(h.element('notice').textContent, warning);
  assert.equal(h.element('notice').dataset.tone, 'warning');
  assert.equal(h.element('adapter').textContent, '<script>bad</script>');
  assert.equal(h.element('openai-tunnels').textContent, '—');
});

test('confirmed relay tunnel counts preserve zero and reject malformed counts', async () => {
  const h = harness(ready({ status: { mode: 'vpn', adapter: 'Ethernet', openai_tunnels: 0, other_tunnels: 7 } }));
  await h.controller.start();
  assert.equal(h.element('openai-tunnels').textContent, '0');
  assert.equal(h.element('other-tunnels').textContent, '7');
  h.bridge.getState = async () => ready({ status: { mode: 'ethernet', openai_tunnels: '12', other_tunnels: -1 } });
  await h.controller.runAction('getState');
  assert.equal(h.element('openai-tunnels').textContent, '—');
  assert.equal(h.element('other-tunnels').textContent, '—');
});

test('CSP and renderer keep all assets local and prevent network/HTML injection', () => {
  assert.match(page, /default-src 'self'/);
  for (const directive of ["script-src 'self'", "style-src 'self'", "connect-src 'none'", "object-src 'none'", "frame-src 'none'", "base-uri 'none'"]) assert.ok(page.includes(directive), directive);
  assert.doesNotMatch(page, /\bstyle=|\bonclick=|<script(?![^>]*\bsrc=)/i);
  assert.doesNotMatch(page + css, /https?:\/\//);
  assert.doesNotMatch(source, /\bfetch\s*\(|XMLHttpRequest|WebSocket|innerHTML|outerHTML|eval\s*\(/);
});

test('glass and accessible fallback use official blue-only palettes without fake wallpaper', () => {
  for (const color of ['#1e1e2e', '#181825', '#cdd6f4', '#a6adc8', '#89b4fa', '#eff1f5', '#4c4f69', '#6c6f85', '#1e66f5']) assert.ok(css.includes(color), color);
  assert.doesNotMatch(css, /#b4befe|#7287fd|wallpaper|radial-gradient/i);
  assert.match(css, /data-backdrop="solid"/);
  assert.match(css, /prefers-reduced-transparency/);
  assert.match(css, /forced-colors: active/);
  assert.match(css, /prefers-reduced-motion/);
  assert.match(css, /background: var\(--glass\)/);
});
