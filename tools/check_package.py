"""Verify a Windows release without installing it or touching the user's relay."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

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


def check_tray(executable, sandbox, environment):
    """Exercise real tray lifecycle with disposable state, never the live relay."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.windll.user32
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.IsWindow.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    send = user.SendMessageTimeoutW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                     wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    send.restype = wintypes.LPARAM
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    local = sandbox / "tray-local-data"
    local.mkdir()
    isolated = {**environment, "LOCALAPPDATA": str(local)}
    arguments = [str(executable), f"--user-data-dir={sandbox / 'tray-ui-data'}", "--solid"]
    # This exact test-owned process is the only process cleanup may terminate.
    process = subprocess.Popen(arguments, env=isolated, cwd=ROOT,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for(predicate, description):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(f"Isolated tray UI exited during {description}")
            result = predicate()
            if result:
                return result
            time.sleep(0.05)  # Functional GUI wait, not a relay/network retry.
        raise AssertionError(f"Timed out waiting for {description}")

    def find_window():
        matches = []

        @callback_type
        def inspect(hwnd, _):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == process.pid:
                title = ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(hwnd, title, len(title))
                if title.value == "RouteFlip" and user.IsWindowVisible(hwnd):
                    matches.append(hwnd)
            return True

        user.EnumWindows(inspect, 0)
        return matches[0] if matches else None

    def message(hwnd, kind, parameter=0):
        result = ctypes.c_size_t()
        assert send(hwnd, kind, parameter, 0, 2, 5000, ctypes.byref(result)), "Tray UI stopped responding"

    try:
        hwnd = wait_for(find_window, "isolated packaged window")
        message(hwnd, 0x0010)  # WM_CLOSE must hide, not destroy or exit.
        wait_for(lambda: user.IsWindow(hwnd) and not user.IsWindowVisible(hwnd), "close-to-tray")
        run(arguments, isolated)  # Second-instance handling must reopen this same window.
        wait_for(lambda: user.IsWindowVisible(hwnd), "tray-window reopen")
        message(hwnd, 0x0112, 0xF020)  # WM_SYSCOMMAND / SC_MINIMIZE.
        wait_for(lambda: not user.IsWindowVisible(hwnd) and not user.IsIconic(hwnd), "native minimize-to-tray")
        assert not (sandbox / "private-state").exists(), "Tray lifecycle created relay state"
        print("Native packaged tray close/minimize/reopen passed with isolated state.")
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def main():
    TEMP.mkdir(parents=True, exist_ok=True)
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    entries = json.loads(run(["node", "-e", "console.log(JSON.stringify(require('@electron/asar').listPackage(process.argv[1])))",
                              str(PACKAGE / "resources" / "app.asar")], dict(os.environ)))
    ui_files = {"/package.json", "/desktop", "/assets"}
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
    packaged_version = run(["node", "-e", "console.log(JSON.parse(require('@electron/asar').extractFile(process.argv[1],'package.json')).version)",
                            str(PACKAGE / "resources" / "app.asar")], dict(os.environ))
    assert packaged_version == version, "Packaged application version differs from source"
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
        assert capture.is_file(), "Portable launcher exited without producing its demo capture"
        assert capture.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        # Exercise the runner's problematic 8.3 TEMP alias explicitly, even on
        # developer machines whose ordinary profile/temp paths are already long.
        import ctypes
        short_temp = sandbox / "portable-temporary-directory"
        short_temp.mkdir()
        get_short = ctypes.windll.kernel32.GetShortPathNameW
        get_short.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        get_short.restype = ctypes.c_uint
        short_buffer = ctypes.create_unicode_buffer(32768)
        assert get_short(str(short_temp), short_buffer, len(short_buffer)), "Cannot resolve test TEMP path"
        short_environment = {**environment, "TEMP": short_buffer.value, "TMP": short_buffer.value}
        short_capture = sandbox / "portable-short-temp.png"
        run([str(portable), "--demo", "--theme=mocha", f"--capture={short_capture}"], short_environment)
        assert short_capture.is_file(), "Portable launch failed with a Windows short TEMP alias"
        assert short_capture.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert not (sandbox / "private-state").exists(), "Demo created relay state"
        check_tray(PACKAGE / "RouteFlip.exe", sandbox, environment)

    # Exact output allowlist: never include configuration, logs, caches or source files.
    artifacts = [DIST / f"RouteFlip-{kind}-{version}-x64.exe" for kind in ("Setup", "Portable")]
    checksums = "".join(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n" for file in artifacts)
    (DIST / "SHA256SUMS.txt").write_text(checksums, encoding="ascii")
    print("Packaged Python imports, isolated read-only bridge, both themes and portable wrapper passed.")
    print(checksums, end="")


if __name__ == "__main__":
    main()
