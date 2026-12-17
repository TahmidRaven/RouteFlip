# RouteFlip desktop

## Current application

RouteFlip 0.2.1 uses one compact Electron interface with Catppuccin Mocha and Latte,
blue accents, a sun/moon appearance toggle, and locally vendored Tabler Icons (MIT).
The old Tk interface and design mock-ups have been removed. Both themes are current
features, not separate versions. Icon sizes and favicon variants are intentional.

Download the installer or portable x64 executable from the
[latest release](https://github.com/TahmidRaven/RouteFlip/releases/latest).
Both include Python and Electron; separate developer runtimes are unnecessary.
The installer is per-user and creates shortcuts. Downloads are unsigned; check
the release source and `SHA256SUMS.txt` before running them.

Alternatively, developers can install and launch from the repository:

```powershell
npm ci
npm run setup:desktop
python routeflip.py
```

`launch.vbs` launches without a console; `launch.cmd` keeps launch errors visible.
Source-launch shortcuts point to `routeflip.py` using Python, with
`assets/app-icon.ico` as their icon; installer shortcuts point to `RouteFlip.exe`.
Old `switch.py` callers open the same current UI;
`switch.py` remains the installation/recovery backend, not another app version.

## Appearance

- Use the sun/moon button to switch Mocha and Latte. Appearance persists separately
  from relay configuration. Demo appearance does not overwrite real preferences.
- Windows 11 22H2+ can use native Acrylic when Windows Transparency Effects is
  enabled and accessibility settings permit it. RouteFlip does not enable this
  Windows-wide setting automatically.
- Unsupported systems or accessibility preferences use an opaque fallback.
- `python routeflip.py --solid` explicitly selects the opaque background.
- Installed/portable executables also accept `--solid`, `--demo`, and
  `--theme=latte` / `--theme=mocha` directly.
- `python routeflip.py --demo --theme latte` previews simulated state without
  invoking the Python bridge or changing networking.

The README screenshots show demo state composited over sample wallpaper. Raw
transparent demo captures are retained in `docs/screenshots/`. Neither contains
the user's private desktop or live network measurements.

## Windows tray

Normal Windows launches create a RouteFlip notification-area icon. Close or
minimize the window to hide it to the tray. Click the icon, choose **Open RouteFlip**
from its right-click menu, or use the desktop shortcut again to reopen the window.
Windows may initially put the icon behind the taskbar **^** arrow; drag it onto
the taskbar to keep it visible.

The menu also offers **Hide to tray** and **Quit RouteFlip (relay keeps running)**.
These actions only manage the UI. They do not change the connection mode, stop
the relay, or restore/uninstall OpenCode settings. Quit remains blocked while a
connection operation is pending. Demo windows create no tray icon; if Windows
cannot create one, normal close/minimize behavior is retained so the app cannot
become inaccessible in the background.

Tray support is included in the 0.2.1 installer and portable downloads. The original
0.2.0 downloads do not contain this feature.

## Relay safety and recovery

Opening or closing the UI and changing themes do not change routing or stop the
relay. Setup, connection changes, and Restore require native confirmation.
If an operation fails, refresh the state and use Restore if recovery is pending.
For explicit command-line recovery, `python switch.py restore` restores the saved
OpenCode configuration; it is not a preview and may reconnect OpenCode.

Do not delete the active relay installation or its settings, credentials,
startup files, or `installation.json` recovery backup. Existing installations may
still run from `%USERPROFILE%\.config\opencode\ethernet-relay`; this is active
runtime compatibility, not an obsolete UI copy. Removing it can break OpenCode's
configured proxy. VPN configuration, routes, DNS and firewall settings are not
part of UI cleanup.

Packaged apps copy their SHA-256-verified Python/backend files into
`%LOCALAPPDATA%\RouteFlip\runtime\<content-hash>` before a non-demo launch. The
relay's startup command therefore never points into a portable extraction's
temporary directory. Existing runtime versions are retained because a running
relay or recovery record may still depend on them; this is not an old UI copy.
Demo launch does not stage a runtime or invoke Python.

Use **Restore setup before uninstalling the UI**. Uninstall does not call Restore
automatically, interrupt the relay, delete user data, or change VPN settings. A
normal uninstall displays this warning; silent uninstall leaves state intact too.

## Release build

```powershell
npm run build:win
npm run test:packaged
```

Run these after source dependency setup, on Windows x64. The builder pins Electron
and downloads checksum-pinned official CPython 3.14.11. `electron-builder.yml`
allowlists distributable files. The package smoke check validates all bundled
runtime hashes, runs the embedded Python bridge against an empty isolated state
directory, launches both packaged demo themes, and launches the portable wrapper.
It also launches an isolated non-demo packaged UI and checks that native close and
minimize hide it to the tray, while a second launch reopens the same window.
It does not install the application or call live relay mutation commands.

Publish only `dist/RouteFlip-Setup-0.2.1-x64.exe`,
`dist/RouteFlip-Portable-0.2.1-x64.exe`, and `dist/SHA256SUMS.txt` as download assets.
Never publish private runtime settings, credentials, or debug logs.

For interrupted portable uploads, manually dispatch **Publish portable release
asset** with the existing release tag. It builds and tests that tag on a Windows
runner, uploads only the portable, verifies GitHub's file digest, and refreshes the
checksums and release notes. The original published installer is not replaced.
Binary builds can differ in timestamps, so this workflow computes the portable's
new digest and retains the existing installer's published digest. It stops rather
than overwriting a different portable that is already present.
The dedicated `publish-portable-0.2.1` push tag can also trigger this recovery
workflow for 0.2.1 when the local GitHub API connection is unavailable. It does
not move or replace the application's `v0.2.1` release tag.
Recovery attempts can use `publish-portable-0.2.1-r*` tags. The workflow checks out
the tagged application but overlays its current ZIP-extraction build helper;
application files remain from the original release tag. Extraction uses build-time
Python and checks for executables, the standard library, and the full license
before packaging, rather than trusting a PowerShell command's exit code alone.
The recovery build also normalizes the portable launcher's extracted path with
Windows `GetLongPathNameW` and quotes the executable path. This avoids short TEMP
aliases disagreeing with Chromium's file URLs while retaining strict IPC checks.
Only the pinned electron-builder 26.18.0 launcher template is patched; unknown
templates fail closed. Application source files in the release tag stay unchanged.
Recovery validation also explicitly launches the portable with a Windows short
TEMP alias and requires a real demo capture; exit code zero alone is insufficient.

## Validation and assets

```powershell
python -m unittest discover -p "test_*.py"
npm test
```

Optional icon regeneration/checking uses Pillow:
`python tools/build_icons.py --check`. Prebuilt assets require no Pillow at runtime.
See [third-party notices](../THIRD_PARTY_NOTICES.md) for the MIT license, pinned
upstream sources, and adaptation details.
