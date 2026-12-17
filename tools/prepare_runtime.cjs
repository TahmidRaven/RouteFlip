'use strict';

// Build-time only. Download an official, checksum-pinned embedded CPython.
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const version = '3.14.11';
const archiveName = `python-${version}-embed-amd64.zip`;
const url = `https://www.python.org/ftp/python/${version}/${archiveName}`;
// Official CPython package checksum from the adjacent SPDX document.
const sha256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964';
const hash = bytes => createHash('sha256').update(bytes).digest('hex');

async function main() {
  if (process.platform !== 'win32') throw new Error('Windows x64 release builds must run on Windows.');
  const cache = path.join(root, 'build', 'downloads');
  const runtime = path.join(root, 'build', 'runtime');
  const python = path.join(runtime, 'python');
  const backend = path.join(runtime, 'backend');
  const archive = path.join(cache, archiveName);
  fs.mkdirSync(cache, { recursive: true });
  if (!fs.existsSync(archive) || hash(fs.readFileSync(archive)) !== sha256) {
    const response = await fetch(url, { signal: AbortSignal.timeout(180000) });
    if (!response.ok) throw new Error(`CPython download failed (${response.status})`);
    const bytes = Buffer.from(await response.arrayBuffer());
    if (hash(bytes) !== sha256) throw new Error('CPython archive checksum mismatch');
    fs.writeFileSync(archive, bytes);
  }
  fs.mkdirSync(python, { recursive: true });
  // Expand-Archive can emit a non-terminating error with exit code zero when
  // Windows PowerShell inherits a PowerShell 7 module path on hosted runners.
  // Use build-time Python's ZIP reader and fail before packaging incomplete bits.
  execFileSync('python', ['-c',
    'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])', archive, python], {
    windowsHide: true, stdio: 'pipe',
  });
  for (const name of ['python.exe', 'pythonw.exe', 'python314.dll', 'python314.zip', 'LICENSE.txt']) {
    if (!fs.existsSync(path.join(python, name))) throw new Error(`Incomplete CPython extraction: missing ${name}`);
  }
  // Keep isolated mode; do not enable user site-packages, PYTHONPATH or pip.
  fs.writeFileSync(path.join(python, 'python314._pth'), 'python314.zip\n.\n../backend\n');
  fs.mkdirSync(backend, { recursive: true });
  for (const name of ['desktop_bridge.py', 'relay.py', 'switch.py']) {
    fs.copyFileSync(path.join(root, name), path.join(backend, name));
  }
  const files = {};
  for (const directory of ['backend', 'python']) {
    for (const name of fs.readdirSync(path.join(runtime, directory)).sort()) {
      const file = path.join(runtime, directory, name);
      if (!fs.statSync(file).isFile()) throw new Error('Unexpected runtime subdirectory');
      files[`${directory}/${name}`] = hash(fs.readFileSync(file));
    }
  }
  const manifest = { python: { version, url, sha256, checksumSource: `${url}.spdx.json` }, files };
  fs.writeFileSync(path.join(runtime, 'runtime-manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
  require('./fix_portable_paths.cjs').fixPortablePaths(root);
  console.log(`Prepared CPython ${version} + ${Object.keys(files).length} runtime files; SHA-256 verified.`);
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
