"""Explicitly reload this installation's local relay, preserving its selected mode."""
import json
import os
import subprocess

import relay


def reload_local_relay():
    config = relay.settings()
    expected_script = str(relay.runner_script())
    # An authenticated control response establishes that this is our listener.
    previous = relay.control()
    script = r"""
$ErrorActionPreference='Stop'
$owners=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort ([int]$env:OPENCODE_RELAY_PORT) -State Listen | Select-Object -ExpandProperty OwningProcess -Unique)
if($owners.Count -ne 1){throw 'Expected exactly one local relay listener'}
$ownerId=$owners[0]
$process=Get-CimInstance Win32_Process -Filter "ProcessId = $ownerId"
if($process.Name -notmatch '^pythonw?\.exe$'){throw 'Listener is not a Python relay; refusing to stop it'}
if($process.CommandLine -notmatch [regex]::Escape($env:OPENCODE_RELAY_SCRIPT) -or $process.CommandLine -notmatch '\sserve\s*$'){throw 'Listener is not this relay installation; refusing to stop it'}
Stop-Process -Id $ownerId -ErrorAction Stop
Wait-Process -Id $ownerId -Timeout 8 -ErrorAction SilentlyContinue
Write-Output 'Stopped verified local relay'
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "OPENCODE_RELAY_PORT": str(config["port"]), "OPENCODE_RELAY_SCRIPT": expected_script},
        capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    # Even if stop/wait reports an error, ensure a stopped relay is brought back.
    current = relay.start()
    if result.returncode:
        raise RuntimeError("Listener ownership/stop verification failed; relay availability was checked; no VPN changes made")
    if current["mode"] != previous["mode"]:
        raise RuntimeError("Relay restarted, but mode changed concurrently; inspect the switch")
    print(json.dumps({"reloaded": True, "mode": current["mode"], "adapter": current["adapter"],
                      "vpn_settings_changed": False}))


if __name__ == "__main__":
    reload_local_relay()
