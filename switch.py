"""User-facing, reversible OpenCode OpenAI routing switch."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

try:
    import winreg
except ImportError:
    winreg = None

import relay

SOURCE_DIR = Path(__file__).resolve().parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "OpenCodeOpenAIRelay"


def backup_path():
    return relay.state_root() / "installation.json"


def __getattr__(name):
    if name == "ROOT":
        return relay.state_root()
    if name == "BACKUP":
        return backup_path()
    raise AttributeError(name)


def require_windows():
    if winreg is None:
        raise RuntimeError("OpenCode relay installation requires Windows")


def find_cli():
    candidates = list((Path(os.environ["APPDATA"]) / "ai.opencode.desktop" / "cli").glob("*/opencode-cli.exe"))
    if not candidates:
        raise RuntimeError("OpenCode desktop's bundled CLI was not found")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def cli(*arguments):
    result = subprocess.run([str(find_cli()), *arguments], capture_output=True, text=True, timeout=60,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("OpenCode command failed: " + " ".join(arguments[:3]) + "; no credentials were logged")
    return result.stdout.strip()


def configured_proxy():
    raw = cli("service", "get", "env")
    environment = json.loads(raw) if raw else {}
    return (environment or {}).get("HTTPS_PROXY")


def installed():
    return backup_path().exists() and configured_proxy() == relay.proxy_url()


def has_pending_recovery():
    return backup_path().exists()


def startup_command():
    executable = Path(sys.executable).with_name("pythonw.exe")
    if not executable.exists():
        raise RuntimeError("pythonw.exe not found alongside Python")
    return subprocess.list2cmdline([str(executable), *relay.serve_arguments()])


def read_startup():
    require_windows()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)
    except FileNotFoundError:
        return None


def write_startup(value):
    require_windows()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if value is None:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, RUN_NAME, 0, value[1], value[0])


def restore_proxy(original):
    if original is None:
        cli("service", "unset", "env", "HTTPS_PROXY")
    else:
        cli("service", "set", "env", "HTTPS_PROXY", original)
    cli("service", "start")


def install():
    require_windows()
    if installed():
        return
    backup = backup_path()
    if backup.exists():
        raise RuntimeError("A previous installation backup exists. Use Restore Original Settings before enabling again.")
    previous = configured_proxy()
    if previous is not None:
        raise RuntimeError("OpenCode already has an HTTPS proxy. Refusing to replace it automatically.")
    relay.initialize()
    relay.start()
    installed_startup = (startup_command(), winreg.REG_SZ)
    record = {"original_https_proxy": previous, "original_startup": read_startup(),
              "installed_startup": list(installed_startup)}
    relay.atomic_json(backup, record)
    try:
        write_startup(installed_startup)
        cli("service", "set", "env", "HTTPS_PROXY", relay.proxy_url())
        cli("service", "start")
        if configured_proxy() != relay.proxy_url():
            raise RuntimeError("OpenCode did not retain the relay configuration")
    except Exception:
        # Retain the backup if any recovery step fails, so Restore can retry.
        restore_proxy(previous)
        write_startup(record["original_startup"])
        backup.unlink()
        raise


def uninstall():
    require_windows()
    backup = backup_path()
    if not backup.exists():
        return
    record = json.loads(backup.read_text(encoding="utf-8"))
    current = configured_proxy()
    if current not in (relay.proxy_url(), record["original_https_proxy"]):
        raise RuntimeError("OpenCode's proxy changed since installation. Refusing to overwrite another configuration.")
    try:
        relay.control("vpn")
    except OSError:
        pass  # Recovery works even if the local relay has stopped/crashed.
    if current == relay.proxy_url():
        restore_proxy(record["original_https_proxy"])
    else:
        # Retry service startup before discarding recovery state.
        cli("service", "start")
    installed_startup = record.get("installed_startup")
    if installed_startup is None:
        # Old backups contain no ownership snapshot. Require an exact match;
        # never guess ownership from a Python/script basename or partial command.
        try:
            installed_startup = (startup_command(), winreg.REG_SZ)
        except RuntimeError:
            installed_startup = None
    if installed_startup is not None and read_startup() == tuple(installed_startup):
        write_startup(record["original_startup"])
    backup.unlink()


def show_ui(demo=False):
    import ui
    ui.run_app(sys.modules[__name__], relay, demo=demo)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("restore",))
    parser.add_argument("--demo", action="store_true", help="Preview the UI without reading or changing installation state")
    args = parser.parse_args(argv)
    if args.demo and args.command:
        parser.error("--demo cannot be combined with restore")
    if args.command == "restore":
        uninstall()
        print("Original OpenCode settings restored.")
    else:
        show_ui(demo=args.demo)


if __name__ == "__main__":
    main()
