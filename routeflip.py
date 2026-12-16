"""Launch the compact Catppuccin desktop shell."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def launch(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Use simulated state; never call the relay backend")
    parser.add_argument("--theme", choices=("mocha", "latte"))
    parser.add_argument("--solid", action="store_true", help="Disable glass and use an opaque background")
    args = parser.parse_args(argv)
    executable = ROOT / "node_modules" / "electron" / "dist" / "electron.exe"
    if not executable.is_file():
        raise RuntimeError("Desktop runtime is missing. Run npm ci and npm run setup:desktop in RouteFlip.")
    arguments = [str(executable), str(ROOT)]
    if args.demo:
        arguments.append("--demo")
    if args.theme:
        arguments.append("--theme=" + args.theme)
    if args.solid:
        arguments.append("--solid")
    environment = {**os.environ, "ROUTEFLIP_PYTHON": sys.executable}
    environment.pop("ELECTRON_RUN_AS_NODE", None)
    subprocess.Popen(arguments, cwd=ROOT, env=environment,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                     close_fds=True)


if __name__ == "__main__":
    try:
        launch()
    except Exception as error:
        if Path(sys.executable).stem.lower() == "pythonw":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(error), "RouteFlip could not start", 0x10)
        else:
            print(str(error), file=sys.stderr)
        raise SystemExit(1)
