'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { readManifest, prepareRuntime, verifyRuntime } = require('./runtime.cjs');

function fixture() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'routeflip-runtime-test-'));
  const source = path.join(base, 'bundle');
  const files = {};
  for (const name of ['python/python.exe', 'python/pythonw.exe', 'backend/desktop_bridge.py', 'backend/relay.py', 'backend/switch.py']) {
    const target = path.join(source, name);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, name);
    files[name] = createHash('sha256').update(name).digest('hex');
  }
  fs.writeFileSync(path.join(source, 'runtime-manifest.json'), JSON.stringify({ files }));
  return { base, source, files, parent: path.join(base, 'private-runtime') };
}

test('portable runtime is persistent, hash-verified and reused without touching settings', () => {
  const f = fixture();
  try {
    const settings = path.join(f.base, 'settings.json');
    fs.writeFileSync(settings, 'private user settings');
    const runtime = prepareRuntime(f.source, f.parent);
    assert.equal(verifyRuntime(runtime, f.files), true);
    assert.equal(prepareRuntime(f.source, f.parent), runtime);
    assert.equal(fs.readFileSync(settings, 'utf8'), 'private user settings');
    assert.equal(fs.readdirSync(f.parent).length, 1);
    fs.unlinkSync(path.join(f.source, 'python', 'python.exe'));
    assert.equal(prepareRuntime(f.source, f.parent), runtime);
  } finally { fs.rmSync(f.base, { recursive: true }); }
});

test('damaged cached runtime is not overwritten or deleted beneath an active relay', () => {
  const f = fixture();
  try {
    const runtime = prepareRuntime(f.source, f.parent);
    fs.writeFileSync(path.join(runtime, 'python', 'python.exe'), 'modified');
    assert.throws(() => prepareRuntime(f.source, f.parent), /damaged/);
    assert.equal(fs.readFileSync(path.join(runtime, 'python', 'python.exe'), 'utf8'), 'modified');
  } finally { fs.rmSync(f.base, { recursive: true }); }
});

test('untrusted manifest paths and missing helper entries are rejected', () => {
  const f = fixture();
  try {
    const filename = path.join(f.source, 'runtime-manifest.json');
    for (const name of ['../settings.json', 'C:/private', 'backend/sub/other.py', 'python/../../other']) {
      fs.writeFileSync(filename, JSON.stringify({ files: { ...f.files, [name]: '0'.repeat(64) } }));
      assert.throws(() => readManifest(f.source), /entry/);
    }
    fs.writeFileSync(filename, JSON.stringify({ files: {} }));
    assert.throws(() => readManifest(f.source), /Incomplete/);
  } finally { fs.rmSync(f.base, { recursive: true }); }
});

test('corrupt bundled files fail before creating the runtime cache', () => {
  const f = fixture();
  try {
    fs.writeFileSync(path.join(f.source, 'backend', 'relay.py'), 'tampered');
    assert.throws(() => prepareRuntime(f.source, f.parent), /integrity/);
    assert.equal(fs.existsSync(f.parent), false);
  } finally { fs.rmSync(f.base, { recursive: true }); }
});
