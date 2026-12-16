'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const execFileAsync = promisify(execFile);

const THEMES = new Set(['mocha', 'latte']);
const MODES = new Set(['ethernet', 'vpn']);
const ACTIONS = new Set(['status', 'install', 'mode', 'restore']);

function validateTheme(theme) {
  if (!THEMES.has(theme)) throw new Error('Unsupported appearance');
  return theme;
}

function validateMode(mode) {
  if (!MODES.has(mode)) throw new Error('Unsupported connection mode');
  return mode;
}

function readTheme(filename, fallback = 'latte') {
  try {
    return validateTheme(JSON.parse(fs.readFileSync(filename, 'utf8')).theme);
  } catch {
    return fallback;
  }
}

function saveTheme(filename, theme) {
  validateTheme(theme);
  fs.mkdirSync(path.dirname(filename), { recursive: true });
  const temporary = `${filename}.tmp`;
  fs.writeFileSync(temporary, `${JSON.stringify({ theme })}\n`, { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(temporary, filename);
}

function supportsAcrylic(platform = process.platform, release = os.release()) {
  return platform === 'win32' && Number(release.split('.')[2]) >= 22621;
}

function bridgeArguments(root, action, mode) {
  if (!ACTIONS.has(action)) throw new Error('Unsupported desktop operation');
  if (action === 'mode') validateMode(mode);
  else if (mode !== undefined) throw new Error('Unexpected connection mode');
  return [path.join(root, 'desktop_bridge.py'), action, ...(action === 'mode' ? [mode] : [])];
}

function createBridge(root, run = execFileAsync, environment = process.env) {
  let python;
  async function resolvePython() {
    if (python) return python;
    const candidates = environment.ROUTEFLIP_PYTHON
      ? [[environment.ROUTEFLIP_PYTHON, []]]
      : [['python', []], ['py', ['-3']]];
    for (const [executable, prefix] of candidates) {
      try {
        const result = await run(executable, [...prefix, '-c', 'import sys; print(int(sys.version_info >= (3,10)))'], {
          windowsHide: true, timeout: 10000, encoding: 'utf8', env: environment,
        });
        if (result.stdout.trim() === '1') {
          python = { executable, prefix };
          return python;
        }
      } catch { /* Try only documented local Python launchers; never a shell. */ }
    }
    throw new Error('Python 3.10+ is required. Set ROUTEFLIP_PYTHON to its executable path.');
  }
  return async function call(action, mode) {
    const arguments_ = bridgeArguments(root, action, mode);
    const { executable, prefix } = await resolvePython();
    let result;
    try {
      result = await run(executable, [...prefix, ...arguments_], {
        windowsHide: true, timeout: action === 'status' ? 30000 : 180000,
        maxBuffer: 1024 * 1024, encoding: 'utf8',
        env: { ...environment, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
      });
    } catch (error) {
      // The helper may intentionally exit nonzero with a sanitized JSON error.
      result = { stdout: error.stdout || '' };
    }
    let response;
    try { response = JSON.parse(result.stdout); }
    catch { throw new Error('The local Python helper did not return a valid response.'); }
    if (!response.ok) throw new Error(response.error || 'The local operation failed.');
    if (!response.state || typeof response.state.installed !== 'boolean') {
      throw new Error('The local helper returned an invalid connection state.');
    }
    return response.state;
  };
}

module.exports = { validateTheme, validateMode, readTheme, saveTheme, supportsAcrylic, bridgeArguments, createBridge };
