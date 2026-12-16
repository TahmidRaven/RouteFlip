"""Single-shot JSON boundary for the desktop host; importing does not read state."""

import argparse
import contextlib
import io
import json
import sys

import relay
import switch


class BridgeError(Exception):
    """An error whose message is authored here, never supplied by the backend."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's message can contain arbitrary (including credential) arguments.
        raise BridgeError("Use status, install, restore, or mode ethernet|vpn.")


def public_status(raw):
    """Copy only the public, typed relay fields, never its configuration."""
    if not isinstance(raw, dict) or raw.get("mode") not in ("ethernet", "vpn"):
        raise BridgeError("Relay returned an invalid status.")
    adapter = raw.get("adapter")
    if (not isinstance(adapter, str) or not adapter or len(adapter) > 128
            or any(ord(character) < 32 for character in adapter)
            or any(marker in adapter for marker in ("/", "\\", "@"))):
        raise BridgeError("Relay returned an invalid status.")
    result = {"mode": raw["mode"], "adapter": adapter}
    for name in ("openai_tunnels", "other_tunnels"):
        value = raw.get(name)
        if type(value) is not int or value < 0:
            raise BridgeError("Relay returned an invalid status.")
        result[name] = value
    return result


def snapshot():
    """Inspect installation and relay health without initialization or startup."""
    installed = bool(switch.installed())
    pending = not installed and bool(switch.has_pending_recovery())
    state = {"installed": installed, "pendingRecovery": pending,
             "status": None, "warning": None}
    if installed:
        try:
            state["status"] = public_status(relay.control())
        except Exception:
            # Preserve installation ownership even if the listener is unavailable.
            state["warning"] = "Relay status unavailable. Installation is still active."
    elif pending:
        state["warning"] = "Recovery is pending. Use Restore Original Settings before enabling."
    return state


def dispatch(command, mode=None):
    # Also validate direct callers before accessing any backend.
    if command not in ("status", "install", "mode", "restore"):
        raise BridgeError("Unknown command.")
    if (command == "mode" and mode not in ("ethernet", "vpn")) or (
            command != "mode" and mode is not None):
        raise BridgeError("Only mode accepts an argument: ethernet or vpn.")
    if command == "install":
        if not switch.installed():
            if switch.has_pending_recovery():
                raise BridgeError("Recovery is pending. Use Restore Original Settings before enabling.")
            switch.install()
        # Starting is permitted only for an explicit install request.
        relay.start()
    elif command == "mode":
        if not switch.installed():
            raise BridgeError("Enable RouteFlip before changing mode.")
        result = relay.control(mode)
        if not isinstance(result, dict) or result.get("mode") != mode:
            raise BridgeError("Relay did not confirm the requested mode. Refresh before retrying.")
    elif command == "restore":
        try:
            switch.uninstall()
        except Exception:
            raise BridgeError("Restore could not complete. Retry Restore Original Settings.") from None
    state = snapshot()
    if command == "restore" and (state["installed"] or state["pendingRecovery"]):
        raise BridgeError("Restore is incomplete. Retry Restore Original Settings to finish recovery.")
    if command == "install" and not state["installed"]:
        raise BridgeError("Installation was not confirmed. Refresh and check for pending recovery.")
    return state


def main(argv=None):
    parser = Parser(description=__doc__, add_help=False, allow_abbrev=False)
    parser.add_argument("command", choices=("status", "install", "mode", "restore"))
    parser.add_argument("mode", nargs="?", choices=("ethernet", "vpn"))
    try:
        args = parser.parse_args(argv)
        # Backends currently print nothing. Suppress future diagnostics as well:
        # stdout is exclusively this protocol, stderr must not disclose secrets.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            state = dispatch(args.command, args.mode)
        payload = {"ok": True, "state": state}
    except BridgeError as error:
        payload = {"ok": False, "error": str(error)}
    except Exception:
        payload = {"ok": False, "error": "Operation failed. Refresh and retry, or use Restore Original Settings."}
    print(json.dumps(payload, ensure_ascii=True, allow_nan=False))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
