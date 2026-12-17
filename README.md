# RouteFlip

**A Windows desktop switch for selective OpenCode/OpenAI HTTPS VPN bypass.**

![RouteFlip Catppuccin Latte desktop in safe demo mode](docs/desktop-latte.png)

![RouteFlip Catppuccin Mocha desktop in safe demo mode](docs/desktop-mocha.png)

Screenshots show isolated demo state over sample wallpaper, not live network measurements.

RouteFlip sends supported OpenAI traffic over your **Ethernet** adapter while leaving other proxied traffic on normal Windows routing. It is not a VPN, a universal per-process VPN driver, or a guarantee of compatibility with every VPN.

## Desktop controls

- Compact floating controls with **Catppuccin Mocha + Latte** and a sun/moon theme icon.
- Native Windows Acrylic on Windows 11 22H2+; opaque fallback for unsupported systems, high contrast, or `--solid`.
- Free, locally vendored **Tabler Icons (MIT)** and matching app/window/favicon assets. No AI-generated artwork.
- Ethernet / normal-routing selection, asynchronous status checks, and native setup/switch/restore confirmations.
- A completely isolated `--demo` preview; it cannot change your live connection.
- Windows notification-area icon: click to open, close/minimize to hide, and right-click for **Open**, **Hide**, or **Quit**.

The Electron desktop shell talks to the existing Python relay through a restricted local helper. It does not expose relay credentials to the page, load remote scripts, change VPN settings, or create another network listener. Theme changes only save appearance preferences.

Closing or minimizing the desktop window hides it to the Windows tray, leaving the relay running. If the icon is in the hidden-icons overflow, click the taskbar **^** arrow; drag the RouteFlip icon onto the taskbar to keep it visible. Click the icon (or launch RouteFlip again) to reopen the window. Right-click **Quit RouteFlip** to exit the UI; the relay keeps running. Demo windows do not create tray icons, and if a tray icon cannot be created, closing exits the UI normally. Appearance is stored separately in Electron's per-user RouteFlip data directory; it does not change the relay's mode or credentials.

## How it works

The Electron desktop controls an authenticated, localhost-only HTTP `CONNECT` relay implemented with Python's standard library. For `openai.com`, `chatgpt.com`, `oaistatic.com`, and `oaiusercontent.com` (including their subdomains), connections to **port 443 only** can be bound to Ethernet using Windows `IP_UNICAST_IF`.

| Mode | OpenAI HTTPS routing |
| --- | --- |
| **ON** | Ethernet-bound IPv4 connections for the allowlisted domains |
| **OFF** | Normal Windows routing—not a promise that traffic uses the VPN |

Other permitted proxied destinations use normal Windows routing. IPv6 is not guaranteed to use the VPN. RouteFlip does **not** change VPN settings, system routes, DNS, firewall rules, certificates, or other applications' proxy settings.

## Requirements

- Windows 10 or 11, **64-bit x64** for the published downloads.
- Published installer/portable downloads bundle Electron and Python; **no separate Python, Node.js or npm installation is needed**.
- OpenCode Desktop.
- A working network adapter named **Ethernet**.
- A VPN policy that permits direct Ethernet connections. Some VPN kill switches or enforced routing policies prevent bypass.

Use only on devices and networks where you have authorization. Follow your organization's VPN and security policies.

## Run

### Download for Windows

Get the [latest GitHub release](https://github.com/TahmidRaven/RouteFlip/releases/latest):

- **`RouteFlip-Setup-0.2.1-x64.exe`** — per-user installer with desktop/Start-menu shortcuts; no administrator access required.
- **`RouteFlip-Portable-0.2.1-x64.exe`** — run without installing the UI. Its relay runtime/settings still persist in your user profile.
- **`SHA256SUMS.txt`** — SHA-256 checksums for both downloads.

These builds are **unsigned**. Windows may display an unknown-publisher/SmartScreen warning; verify the download source and checksum. Installation/launch alone does not enable the relay. Choose **Set up RouteFlip** explicitly when ready.

Use **Restore setup before uninstalling** if OpenCode still depends on the relay. Uninstalling the desktop UI intentionally does not modify OpenCode or erase private relay/recovery state.

### Run from source

Developers need Python **3.10+**, Node.js **22.12+**, and npm. Tkinter is not required. From the repository folder:

```powershell
npm ci
npm run setup:desktop
python routeflip.py
```

Or double-click `launch.vbs` for a console-free launch; `launch.cmd` runs with a console for troubleshooting. These launchers use Python available on `PATH` or the Windows Python launcher, without machine-specific paths.

To preview the interface safely, without actual backend calls:

```powershell
python routeflip.py --demo
```

Or run `npm start` / `npm run demo`. Use `ROUTEFLIP_PYTHON` to select a particular Python executable when launching through npm. `python routeflip.py` passes its own interpreter to the helper automatically.

The compact shell is the only desktop interface. `python switch.py` forwards to it for existing callers; the old Tk interface and `--legacy` option have been removed. The compact shell uses per-surface transparency, not whole-window opacity, so text and controls remain opaque. The exact blur/tint is controlled by Windows and its transparency/accessibility settings. For an opaque background, run `python routeflip.py --solid` (or `npm start -- --solid`).

The first **Set up RouteFlip** requires consent: it briefly stops and starts OpenCode, configures it to use the relay, and adds per-user sign-in startup for the relay. Save active work first. Subsequent mode switches close OpenAI relay connections so new connections use the selected mode; other proxied connections are left alone.

See [desktop operation and maintenance](docs/desktop.md) for appearance, recovery, packaging, and cleanup details.

## Scope and failure behavior

- All OpenCode sessions using this relay share its selected mode; this is not a per-session switch.
- Other applications are not configured. However, tools launched by OpenCode may inherit `HTTPS_PROXY` and send their own traffic through the relay.
- **OFF is not uninstall/restore.** OpenCode still depends on the relay while configured to use it.
- If the relay crashes or stops, OpenCode HTTPS through it is blocked until you restart the relay or restore the previous configuration. It does not silently fall back to a direct connection.

## Local state

Settings and installation state live outside the repository, normally in:

```text
%LOCALAPPDATA%\RouteFlip
```

An existing legacy directory at `%USERPROFILE%\.config\opencode\ethernet-relay` is reused for compatibility. `ROUTEFLIP_STATE_DIR` overrides the state directory, for example to isolate tests. Treat local state as private: it can contain proxy credentials and installation details. Do not commit it.

Packaged apps cache a checksum-verified Python/backend runtime beneath `%LOCALAPPDATA%\RouteFlip\runtime\<content-hash>`. This stable path keeps relay startup working after a portable extraction closes or the desktop UI is updated. Active runtimes and recovery state are not deleted automatically.

## Build Windows downloads

On Windows x64 with the source requirements above:

```powershell
npm ci
npm run setup:desktop
npm run build:win
npm run test:packaged
```

Artifacts and `SHA256SUMS.txt` are written to `dist/`. The build downloads official CPython **3.14.11** and verifies its pinned SHA-256 against the published SPDX checksum. Release files contain only allowlisted UI assets and bundled runtime files, never local relay settings. The **Windows release build** GitHub Actions workflow can reproduce and upload the artifacts on manual dispatch; it does not publish a release automatically.

If a large portable upload from a PC is interrupted, the manual **Publish portable release asset** workflow can build an existing published release tag on GitHub's Windows runner, run all package checks, and upload just the portable there. It preserves the original installer and updates checksums for the actual published files. It refuses to overwrite a different existing portable.

## Validation

Run the isolated Python and desktop tests:

```powershell
python -m unittest discover -p "test_*.py"
npm test
```

The Python tests use fake relay/service adapters. Desktop host/renderer tests do not mutate the live installation. Demo mode never invokes the Python helper. App icons and favicons are prebuilt; see `THIRD_PARTY_NOTICES.md` and `tools/build_icons.py` for sources and optional asset rebuilding.

**Optional live network check:** `check_live.py` is explicitly a live diagnostic, not an offline test, and refuses to run without `--live`. It requires an active VPN exposing two `/1` IPv4 capture routes and may contact an external IP-echo service such as ipify. Run it only when you intend to make those network requests:

```powershell
python check_live.py --live
```

Use `--adapter Ethernet` to select an adapter explicitly. Live results apply to your current adapter, VPN, and routing policy—not every Windows or VPN setup.
