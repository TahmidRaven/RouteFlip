# RouteFlip

**A Windows desktop switch for selective OpenCode/OpenAI HTTPS VPN bypass.**

![RouteFlip connection dashboard in safe demo mode](docs/routeflip.png)

RouteFlip sends supported OpenAI traffic over your **Ethernet** adapter while leaving other proxied traffic on normal Windows routing. It is not a VPN, a universal per-process VPN driver, or a guarantee of compatibility with every VPN.

## Desktop controls

- Dark charcoal/green styling inspired by Squoosh_GUI, plus a light theme.
- Ethernet / normal-routing selection with confirmed relay status and tunnel counts.
- Responsive controls, background status checks, and explicit setup/restore confirmations.
- A completely isolated `--demo` preview; it cannot change your live connection.

## How it works

The Python standard-library app uses Tkinter for its desktop controls and an authenticated, localhost-only HTTP `CONNECT` relay. For `openai.com`, `chatgpt.com`, `oaistatic.com`, and `oaiusercontent.com` (including their subdomains), connections to **port 443 only** can be bound to Ethernet using Windows `IP_UNICAST_IF`.

| Mode | OpenAI HTTPS routing |
| --- | --- |
| **ON** | Ethernet-bound IPv4 connections for the allowlisted domains |
| **OFF** | Normal Windows routing—not a promise that traffic uses the VPN |

Other permitted proxied destinations use normal Windows routing. IPv6 is not guaranteed to use the VPN. RouteFlip does **not** change VPN settings, system routes, DNS, firewall rules, certificates, or other applications' proxy settings.

## Requirements

- Windows 10 or 11.
- Python **3.10+**, including Tkinter (available in the standard Windows Python installer). No third-party Python runtime dependencies.
- OpenCode Desktop.
- A working network adapter named **Ethernet**.
- A VPN policy that permits direct Ethernet connections. Some VPN kill switches or enforced routing policies prevent bypass.

Use only on devices and networks where you have authorization. Follow your organization's VPN and security policies.

## Run

From the repository folder:

```powershell
python switch.py
```

Or double-click `launch.vbs` for a console-free launch; `launch.cmd` runs with a console for troubleshooting. These launchers use Python available on `PATH` or the Windows Python launcher, without machine-specific paths.

To preview the interface safely, without actual backend calls:

```powershell
python switch.py --demo
```

The first **Enable** requires consent: it briefly stops and starts OpenCode, configures it to use the relay, and adds per-user sign-in startup for the relay. Save active work first. Subsequent mode switches close OpenAI relay connections so new connections use the selected mode; other proxied connections are left alone.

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

## Validation

Run the isolated relay and safe-demo UI tests:

```powershell
python -m unittest discover -p "test_*.py"
```

**Optional live network check:** `check_live.py` is explicitly a live diagnostic, not an offline test, and refuses to run without `--live`. It requires an active VPN exposing two `/1` IPv4 capture routes and may contact an external IP-echo service such as ipify. Run it only when you intend to make those network requests:

```powershell
python check_live.py --live
```

Use `--adapter Ethernet` to select an adapter explicitly. Live results apply to your current adapter, VPN, and routing policy—not every Windows or VPN setup.
