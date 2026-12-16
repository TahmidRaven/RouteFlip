"""Verify a Windows release without installing it or touching the user's relay."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PACKAGE = DIST / "win-unpacked"
TEMP = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "Temp" / "opencode"


def run(arguments, environment):
    result = subprocess.run(arguments, cwd=ROOT, env=environment, capture_output=True,
                            text=True, encoding="utf-8", timeout=90)
    if result.returncode:
        raise RuntimeError(f"Package smoke check failed: {result.stderr[-2000:]}")
    return result.stdout.strip()


def main():
    TEMP.mkdir(parents=True, exist_ok=True)
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    entries = json.loads(run(["node", "-e", "console.log(JSON.stringify(require('@electron/asar').listPackage(process.argv[1])))",
                              str(PACKAGE / "resources" / "app.asar")], dict(os.environ)))
    ui_files = {"/package.json", "/THIRD_PARTY_NOTICES.md", "/desktop", "/assets"}
    ui_files.update("/desktop/" + name for name in (
        "main.cjs", "host.cjs", "runtime.cjs", "preload.cjs", "index.html", "renderer.js", "styles.css"))
    for entry in entries:
        entry = entry.replace("\\", "/")
        assert entry in ui_files or entry.startswith("/assets/"), f"Unexpected packaged file: {entry}"
    current_files = sorted(name.lstrip("/") for name in ui_files if "." in name)
    hash_script = ("const asar=require('@electron/asar'),crypto=require('node:crypto');"
                   "const files=JSON.parse(process.argv[2]);"
                   "console.log(JSON.stringify(Object.fromEntries(files.map(file=>[file,"
                   "crypto.createHash('sha256').update(asar.extractFile(process.argv[1],file)).digest('hex')]))));")
    hashes = json.loads(run(["node", "-e", hash_script, str(PACKAGE / "resources" / "app.asar"), json.dumps(current_files)], dict(os.environ)))
    for name, actual in hashes.items():
        if name != "package.json":  # The packager removes build-only metadata.
            assert actual == hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), f"Stale packaged UI: {name}"
    for name in ("README.md", "docs/desktop.md", "THIRD_PARTY_NOTICES.md"):
        assert (PACKAGE / "resources" / name).read_bytes() == (ROOT / name).read_bytes(), f"Stale packaged docs: {name}"
    runtime = PACKAGE / "resources" / "runtime"
    manifest = json.loads((runtime / "runtime-manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((runtime / name).read_bytes()).hexdigest() == expected, name
    for name in ("desktop_bridge.py", "relay.py", "switch.py"):
        assert (runtime / "backend" / name).read_bytes() == (ROOT / name).read_bytes(), f"Stale backend: {name}"
    assert (runtime / "python" / "LICENSE.txt").is_file(), "Missing CPython notices"
    assert (PACKAGE / "LICENSE.electron.txt").is_file(), "Missing Electron license"
    assert (PACKAGE / "LICENSES.chromium.html").is_file(), "Missing Chromium notices"
    for kind in ("Setup", "Portable"):
        path = DIST / f"RouteFlip-{kind}-{version}-x64.exe"
        assert path.is_file() and path.stat().st_size > 10_000_000, path.name
        assert path.read_bytes()[:2] == b"MZ", path.name

    with tempfile.TemporaryDirectory(prefix="routeflip-package-check-", dir=TEMP) as folder:
        sandbox = Path(folder)
        environment = {**os.environ, "ROUTEFLIP_STATE_DIR": str(sandbox / "private-state"),
                       "ROUTEFLIP_PYTHON": str(sandbox / "missing-system-python.exe")}
        environment.pop("ELECTRON_RUN_AS_NODE", None)
        # Test the actual runtime staging implementation with bundled resources.
        script = ("const {prepareRuntime}=require('./desktop/runtime.cjs');"
                  "console.log(prepareRuntime(process.argv[1],process.argv[2]));")
        staged = Path(run(["node", "-e", script, str(runtime), str(sandbox / "persistent-runtime")], environment))
        python = staged / "python" / "python.exe"
        output = run([str(python), "-c", "import ctypes, winreg, ssl, http.server, sys; print(sys.version.split()[0])"], environment)
        assert output == manifest["python"]["version"], output
        status = json.loads(run([str(python), str(staged / "backend" / "desktop_bridge.py"), "status"], environment))
        assert status == {"ok": True, "state": {"installed": False, "pendingRecovery": False, "status": None, "warning": None}}, status
        assert not (sandbox / "private-state").exists(), "Read-only status created state"
        # A persistent runtime must still work when the original bundle is gone.
        assert staged.parent == sandbox / "persistent-runtime"
        assert (staged / "python" / "pythonw.exe").is_file()
        for theme in ("latte", "mocha"):
            capture = sandbox / f"{theme}.png"
            run([str(PACKAGE / "RouteFlip.exe"), "--demo", f"--theme={theme}", f"--capture={capture}"], environment)
            assert capture.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), theme
        # Exercise the published portable wrapper, not only win-unpacked.
        capture = sandbox / "portable.png"
        portable = DIST / f"RouteFlip-Portable-{version}-x64.exe"
        run([str(portable), "--demo", "--theme=latte", f"--capture={capture}"], environment)
        assert capture.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert not (sandbox / "private-state").exists(), "Demo created relay state"

    # Exact output allowlist: never include configuration, logs, caches or source files.
    artifacts = [DIST / f"RouteFlip-{kind}-{version}-x64.exe" for kind in ("Setup", "Portable")]
    checksums = "".join(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n" for file in artifacts)
    (DIST / "SHA256SUMS.txt").write_text(checksums, encoding="ascii")
    print("Packaged Python imports, isolated read-only bridge, both themes and portable wrapper passed.")
    print(checksums, end="")


if __name__ == "__main__":
    main()
