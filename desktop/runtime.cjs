'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');

const digest = value => createHash('sha256').update(value).digest('hex');

function readManifest(source) {
  const bytes = fs.readFileSync(path.join(source, 'runtime-manifest.json'));
  const manifest = JSON.parse(bytes);
  if (!manifest.files || typeof manifest.files !== 'object' || Array.isArray(manifest.files)) {
    throw new Error('Invalid bundled runtime manifest');
  }
  for (const [name, hash] of Object.entries(manifest.files)) {
    if (!/^(python|backend)\/[a-zA-Z0-9_.-]+$/.test(name) || !/^[a-f0-9]{64}$/.test(hash)) {
      throw new Error('Invalid bundled runtime entry');
    }
  }
  for (const required of ['python/python.exe', 'python/pythonw.exe', 'backend/desktop_bridge.py', 'backend/relay.py', 'backend/switch.py']) {
    if (!manifest.files[required]) throw new Error('Incomplete bundled runtime');
  }
  return { bytes, files: manifest.files, id: digest(bytes) };
}

function verifyRuntime(directory, files) {
  try {
    return Object.entries(files).every(([name, hash]) => {
      const file = path.join(directory, name);
      return fs.lstatSync(file).isFile() && digest(fs.readFileSync(file)) === hash;
    });
  } catch { return false; }
}

function prepareRuntime(source, parent) {
  const { bytes, files, id } = readManifest(source);
  const destination = path.join(parent, id);
  if (verifyRuntime(destination, files)) return destination;
  // Never overwrite a runtime that an existing relay might still be using.
  if (fs.existsSync(destination)) throw new Error('The cached relay runtime is damaged. Contact support; existing runtime files were not changed.');
  if (!verifyRuntime(source, files)) throw new Error('The bundled relay runtime failed its integrity check.');
  fs.mkdirSync(parent, { recursive: true });
  const staging = fs.mkdtempSync(path.join(parent, '.staging-'));
  try {
    for (const name of Object.keys(files)) {
      const target = path.join(staging, name);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.copyFileSync(path.join(source, name), target, fs.constants.COPYFILE_EXCL);
    }
    fs.writeFileSync(path.join(staging, 'runtime-manifest.json'), bytes);
    try { fs.renameSync(staging, destination); }
    catch (error) { if (!verifyRuntime(destination, files)) throw error; }
  } finally {
    // This exact directory was created by this invocation, never user state.
    if (fs.existsSync(staging)) fs.rmSync(staging, { recursive: true });
  }
  return destination;
}

module.exports = { readManifest, verifyRuntime, prepareRuntime };
