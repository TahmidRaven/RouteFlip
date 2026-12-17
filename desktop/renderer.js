/* The renderer has no network access. All privileged work belongs to preload. */
(function (root) {
  'use strict';

  const THEMES = ['mocha', 'latte'];
  const MODES = ['ethernet', 'vpn'];
  const BACKDROPS = ['acrylic', 'translucent', 'solid'];
  const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const validTheme = value => THEMES.includes(value) ? value : 'mocha';
  const nextTheme = value => validTheme(value) === 'mocha' ? 'latte' : 'mocha';
  const countLabel = value => Number.isSafeInteger(value) && value >= 0 ? String(value) : '—';

  function normalizeSnapshot(value) {
    const snapshot = isRecord(value) ? value : {};
    const status = isRecord(snapshot.status) && MODES.includes(snapshot.status.mode) ? snapshot.status : null;
    return {
      installed: typeof snapshot.installed === 'boolean' ? snapshot.installed : null,
      pendingRecovery: snapshot.pendingRecovery === true,
      ownershipUnknown: snapshot.ownershipUnknown === true,
      status: status ? {
        mode: status.mode,
        adapter: typeof status.adapter === 'string' && status.adapter.trim() ? status.adapter : '—',
        openai_tunnels: countLabel(status.openai_tunnels),
        other_tunnels: countLabel(status.other_tunnels)
      } : null,
      warning: typeof snapshot.warning === 'string' ? snapshot.warning : null,
      theme: validTheme(snapshot.theme),
      demo: snapshot.demo === true,
      backdrop: BACKDROPS.includes(snapshot.backdrop) ? snapshot.backdrop : 'solid'
    };
  }

  function deriveView(snapshot, { busy = false, preview = false } = {}) {
    const state = normalizeSnapshot(snapshot);
    const known = state.installed === true && !state.pendingRecovery && !state.ownershipUnknown && state.status !== null;
    let label = 'Status not checked';
    let route = 'Not checked';
    let tone = 'neutral';
    if (state.pendingRecovery) {
      label = 'Finish restoring original settings';
      route = 'Recovery pending';
      tone = 'warning';
    } else if (state.ownershipUnknown) {
      label = 'Setup status unknown';
      route = 'Unknown · refresh or restore';
      tone = 'warning';
    } else if (known) {
      label = state.status.mode === 'ethernet' ? 'OpenAI via Ethernet' : 'OpenAI via normal routing';
      route = state.status.mode === 'ethernet' ? 'Ethernet' : 'System / VPN';
      tone = 'confirmed';
    } else if (state.installed === false) {
      label = 'Ready when you are';
      route = 'Not set up';
    } else if (state.installed === true) {
      label = 'Relay status unavailable';
      route = 'Unknown · refresh to check';
      tone = 'warning';
    }
    if (preview) {
      label = 'Preview · no live connection';
      route = 'Preview only';
      tone = 'neutral';
    } else if (state.demo) {
      label = 'Demo · ' + label;
    }
    return {
      state, known, label, route, tone,
      checked: known && !preview && state.status.mode === 'ethernet',
      switchDisabled: busy || preview || !known,
      setupHidden: known,
      setupDisabled: busy || preview || state.pendingRecovery || state.ownershipUnknown || state.installed === null || known,
      setupLabel: state.pendingRecovery ? 'Restore before setting up' : state.installed ? 'Start local relay' : 'Set up RouteFlip',
      restoreDisabled: busy || preview || !(state.installed === true || state.pendingRecovery || state.ownershipUnknown),
      restoreLabel: state.pendingRecovery ? 'Finish restoring' : 'Restore setup',
      refreshDisabled: busy || preview
    };
  }

  function isCancelled(result) {
    return result === false || (isRecord(result) && (result.cancelled === true || result.canceled === true));
  }

  function snapshotFromResult(result) {
    if (!isRecord(result)) return null;
    if (typeof result.installed === 'boolean') return result;
    if (isRecord(result.state) && typeof result.state.installed === 'boolean') return result.state;
    return null;
  }

  function isCancellationError(error) {
    return error && (['CANCELLED', 'CANCELED', 'ERR_CANCELLED', 'ERR_CANCELED'].includes(error.code) || error.name === 'AbortError');
  }

  function createController(document, bridge, storage) {
    const preview = !bridge;
    let snapshot = {};
    let theme = 'mocha';
    const appearance = { theme: 'mocha', demo: false, backdrop: 'solid', tray: false };
    let busy = false;
    let notice = preview ? 'Preview only · Network actions are disabled. No settings will change.' : 'Checking existing setup. No settings are changed on launch.';
    let noticeTone = 'neutral';
    const byId = id => document.getElementById(id);
    const text = (id, value) => { byId(id).textContent = value; };
    const actionIds = ['route-toggle', 'setup', 'restore', 'refresh', 'theme-toggle', 'minimize', 'close'];
    const currentView = () => deriveView({ ...snapshot, ...appearance }, { busy, preview });

    function applyTheme(value) {
      theme = validTheme(value);
      appearance.theme = theme;
      document.documentElement.dataset.theme = theme;
      const label = theme === 'mocha' ? 'Switch to Latte light theme' : 'Switch to Mocha dark theme';
      byId('theme-toggle').setAttribute('aria-label', label);
      byId('theme-toggle').title = label;
      byId('theme-icon').className = 'icon ' + (theme === 'mocha' ? 'icon-sun' : 'icon-moon');
    }

    function render() {
      const view = currentView();
      document.documentElement.dataset.backdrop = view.state.backdrop;
      byId('app').setAttribute('aria-busy', String(busy));
      byId('preview-badge').hidden = !preview && !view.state.demo;
      text('preview-badge', preview ? 'Preview' : 'Demo');
      text('status-label', view.label);
      text('route-label', view.route);
      byId('connection-status').dataset.tone = view.tone;
      byId('route-toggle').setAttribute('aria-checked', String(view.checked));
      actionIds.forEach(id => { byId(id).disabled = busy; });
      byId('route-toggle').disabled = view.switchDisabled;
      byId('setup-area').hidden = view.setupHidden;
      byId('setup').disabled = view.setupDisabled;
      text('setup-label', view.setupLabel);
      byId('restore').disabled = view.restoreDisabled;
      text('restore', view.restoreLabel);
      byId('refresh').disabled = view.refreshDisabled;
      byId('minimize').disabled = busy || preview;
      byId('close').disabled = busy || preview;
      for (const id of ['minimize', 'close']) {
        const label = appearance.tray ? 'Hide to Windows tray' : id === 'close' ? 'Close window' : 'Minimize window';
        byId(id).title = label;
        byId(id).setAttribute('aria-label', label);
      }
      const status = view.known && !preview ? view.state.status : null;
      text('adapter', status ? status.adapter : '—');
      text('openai-tunnels', status ? status.openai_tunnels : '—');
      text('other-tunnels', status ? status.other_tunnels : '—');
      text('notice', notice);
      byId('notice').dataset.tone = noticeTone;
    }

    function acceptAppearance(value) {
      if (!isRecord(value)) return;
      if (THEMES.includes(value.theme)) applyTheme(value.theme);
      if (BACKDROPS.includes(value.backdrop)) appearance.backdrop = value.backdrop;
      if (typeof value.demo === 'boolean') appearance.demo = value.demo;
      if (typeof value.tray === 'boolean') appearance.tray = value.tray;
    }

    function acceptSnapshot(value) {
      if (!isRecord(value) || typeof value.installed !== 'boolean') throw new Error('No valid setup status was returned. Refresh to try again.');
      // Keep raw values; normalization is deliberately idempotent at the view boundary.
      snapshot = { ...value };
      acceptAppearance(value);
    }

    function defaultNotice() {
      if (snapshot.pendingRecovery) return 'A recovery backup remains. Finish restoring before setting up again.';
      if (snapshot.warning) return snapshot.warning;
      if (appearance.demo) return 'Demo only · These are sample connections, not live measurements.';
      if (snapshot.status && snapshot.status.mode === 'vpn') return 'Normal routing selected. VPN connectivity is not verified.';
      return 'Only OpenCode’s matched OpenAI traffic is in scope.';
    }

    async function runAction(method, argument) {
      if (busy || preview) return;
      const view = currentView();
      if ((method === 'install' && view.setupDisabled) || (method === 'restore' && view.restoreDisabled) || (method === 'setMode' && (view.switchDisabled || !MODES.includes(argument)))) return;
      const previousNotice = notice;
      const previousTone = noticeTone;
      busy = true;
      noticeTone = 'neutral';
      notice = method === 'getState' ? 'Checking setup and local relay…' : 'Waiting for RouteFlip…';
      render();
      try {
        const result = await bridge[method](...(argument === undefined ? [] : [argument]));
        if (isCancelled(result)) {
          notice = previousNotice;
          noticeTone = previousTone;
          return;
        }
        if (isRecord(result) && result.ok === false) throw new Error(typeof result.error === 'string' ? result.error : 'The action could not be completed.');
        let updated = snapshotFromResult(result);
        if (!updated && method !== 'getState') updated = await bridge.getState();
        acceptSnapshot(updated);
        notice = defaultNotice();
        noticeTone = snapshot.warning || snapshot.pendingRecovery ? 'warning' : 'neutral';
      } catch (error) {
        if (isCancellationError(error)) {
          notice = previousNotice;
          noticeTone = previousTone;
        } else {
          // A failed operation may have partially completed. Never retain a stale confirmed route.
          snapshot = { ...snapshot, status: null };
          notice = error && typeof error.message === 'string' ? error.message : 'Could not check the local relay. Refresh to try again.';
          noticeTone = 'error';
          if (['install', 'setMode', 'restore'].includes(method)) {
            try {
              const updated = await bridge.getState();
              acceptSnapshot({ ...updated, status: null });
            } catch (_) {
              snapshot = { ...snapshot, installed: null, ownershipUnknown: true, status: null };
              notice += ' Setup status could not be verified. Refresh or restore setup before trying again.';
            }
          }
        }
      } finally {
        busy = false;
        render();
      }
    }

    async function toggleTheme() {
      if (busy) return;
      const previous = theme;
      const requested = nextTheme(theme);
      const previousNotice = notice;
      const previousTone = noticeTone;
      busy = true;
      applyTheme(requested);
      render();
      try {
        if (!preview) {
          const result = await bridge.setTheme(requested);
          if (isCancelled(result)) { applyTheme(previous); return; }
          if (isRecord(result) && result.ok === false) throw new Error('The theme preference could not be saved.');
          const returned = typeof result === 'string' ? result : result && result.theme;
          applyTheme(THEMES.includes(returned) ? returned : requested);
          snapshot = { ...snapshot, theme };
        } else {
          try { if (storage) storage.setItem('routeflip-preview-theme', requested); } catch (_) { /* Storage can be unavailable for file previews. */ }
        }
      } catch (error) {
        applyTheme(previous);
        if (!isCancellationError(error)) {
          notice = 'The theme preference could not be saved. Your connection is unchanged.';
          noticeTone = 'error';
        } else { notice = previousNotice; noticeTone = previousTone; }
      } finally {
        busy = false;
        render();
      }
    }

    byId('theme-toggle').addEventListener('click', toggleTheme);
    byId('route-toggle').addEventListener('click', () => runAction('setMode', currentView().checked ? 'vpn' : 'ethernet'));
    byId('setup').addEventListener('click', () => runAction('install'));
    byId('restore').addEventListener('click', () => runAction('restore'));
    byId('refresh').addEventListener('click', () => runAction('getState'));
    for (const method of ['minimize', 'close']) {
      byId(method).addEventListener('click', async () => {
        if (busy || preview) return;
        try { await bridge[method](); } catch (_) {
          notice = 'The window action could not be completed.';
          noticeTone = 'error';
          render();
        }
      });
    }
    document.addEventListener('keydown', event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'r') {
        event.preventDefault();
        runAction('getState');
      }
    });

    async function start() {
      if (preview) {
        let saved;
        try { saved = storage && storage.getItem('routeflip-preview-theme'); } catch (_) { /* Optional preview preference. */ }
        applyTheme(saved);
        render();
      } else {
        applyTheme(theme);
        const loadAppearance = async () => {
          if (typeof bridge.getInfo !== 'function') return;
          try {
            acceptAppearance(await bridge.getInfo());
            render();
          } catch (_) { /* Host metadata must never block the independent setup inspection. */ }
        };
        await Promise.all([runAction('getState'), loadAppearance()]);
      }
    }
    return { start, runAction, toggleTheme, getView: currentView };
  }

  const exports = { validTheme, nextTheme, countLabel, normalizeSnapshot, deriveView, isCancelled, createController };
  if (typeof module !== 'undefined' && module.exports) module.exports = exports;
  if (root && root.document) {
    let storage;
    try { storage = root.localStorage; } catch (_) { /* Sandboxed previews need no storage. */ }
    const controller = createController(root.document, root.routeflip, storage);
    controller.start();
  }
})(typeof window !== 'undefined' ? window : null);
