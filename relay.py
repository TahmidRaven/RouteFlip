"""OpenCode-only HTTPS CONNECT relay. No route, VPN, DNS, or certificate edits."""
from __future__ import annotations

import argparse
import base64
import hmac
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import select
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request

SOURCE_DIR = Path(__file__).resolve().parent
LEGACY_ROOT = Path.home() / ".config" / "opencode" / "ethernet-relay"
PORT = 18743
DOMAINS = ("openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com")
LOG = logging.getLogger("opencode-ethernet-relay")


def state_root():
    """Locate private state without migrating, creating, or reading its contents."""
    override = os.environ.get("ROUTEFLIP_STATE_DIR")
    if override:
        root = Path(override).expanduser().resolve()
    elif (LEGACY_ROOT / "settings.json").exists():
        root = LEGACY_ROOT.resolve()
    else:
        root = (Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "RouteFlip").resolve()
    if root == SOURCE_DIR or SOURCE_DIR in root.parents:
        raise RuntimeError("RouteFlip state must be outside the source directory")
    return root


def settings_path():
    return state_root() / "settings.json"


def __getattr__(name):
    # Keep familiar path attributes available, but do not inspect state on import/demo.
    if name == "ROOT":
        return state_root()
    if name == "SETTINGS":
        return settings_path()
    raise AttributeError(name)


def runner_script():
    """Retain ownership of an existing legacy listener and its startup command."""
    root = state_root()
    legacy_script = LEGACY_ROOT / "relay.py"
    if not os.environ.get("ROUTEFLIP_STATE_DIR") and root == LEGACY_ROOT.resolve() and legacy_script.exists():
        return legacy_script
    return SOURCE_DIR / "relay.py"


def serve_arguments():
    script = runner_script()
    if script == SOURCE_DIR / "relay.py":
        # Pin the selected directory: process-local environment is lost at login.
        return [str(script), "--state-dir", str(state_root()), "serve"]
    # The unchanged legacy runner does not support --state-dir.
    return [str(script), "serve"]


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def settings():
    return json.loads(settings_path().read_text(encoding="utf-8"))


def initialize():
    """Explicit enable/init only; preserve existing tokens and selected mode."""
    path = settings_path()
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    config = {"port": PORT, "adapter": "Ethernet", "mode": "vpn", "token": secrets.token_urlsafe(32)}
    # Exclusive creation prevents replacing a concurrently created credential file.
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(config, indent=2) + "\n")
    return True


def is_openai(host):
    host = host.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in DOMAINS)


def parse_target(target):
    # Preserve non-OpenAI HTTPS destinations, including office IPv6/nonstandard ports.
    host, separator, port = target.rpartition(":")
    if not separator or not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535 or not host or len(host) > 253:
        raise ValueError("Invalid CONNECT destination")
    if host.startswith("[") and host.endswith("]"):
        return str(ipaddress.IPv6Address(host[1:-1])), int(port)
    host = host.lower().rstrip(".")
    if any(not (character.isascii() and (character.isalnum() or character in ".-")) for character in host):
        raise ValueError("Invalid destination hostname")
    if any(not label or label.startswith("-") or label.endswith("-") or len(label) > 63 for label in host.split(".")):
        raise ValueError("Invalid destination hostname")
    return host, int(port)


def ethernet_interface(alias):
    # Resolve by adapter NAME, never persist a possibly stale interface index.
    script = (
        "$ErrorActionPreference='Stop'; "
        "$i=Get-NetIPInterface -InterfaceAlias $env:OPENCODE_RELAY_ADAPTER -AddressFamily IPv4; "
        "if($i.ConnectionState -ne 'Connected'){throw 'Ethernet is disconnected'}; "
        "$i | Select-Object InterfaceIndex,InterfaceAlias | ConvertTo-Json -Compress"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "OPENCODE_RELAY_ADAPTER": alias},
        capture_output=True, text=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise OSError("Selected Ethernet adapter is unavailable; refusing VPN fallback")
    return int(json.loads(result.stdout)["InterfaceIndex"])


def connect_upstream(host, port, direct, interface_index=None):
    if not direct:
        # Unrelated hosts retain ordinary Windows routing, including the VPN.
        return socket.create_connection((host, port), timeout=15)
    if os.name != "nt" or interface_index is None:
        raise OSError("Ethernet bypass requires a connected Windows interface")
    last_error = OSError("No public IPv4 destination found")
    for family, kind, protocol, _, address in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        if not ipaddress.ip_address(address[0]).is_global:
            continue
        connection = socket.socket(family, kind, protocol)
        try:
            connection.settimeout(15)
            # Windows IP_UNICAST_IF affects this socket ONLY, not the route table.
            connection.setsockopt(socket.IPPROTO_IP, 31, struct.pack("!I", interface_index))
            connection.connect(address)
            return connection
        except OSError as error:
            last_error = error
            connection.close()
    raise last_error


class Relay(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, config):
        self.config = config
        self.lock = threading.RLock()
        self.discovery_lock = threading.Lock()
        self.mode = config.get("mode", "vpn")
        self.epoch = 0
        self.tunnels = {}
        self.interface_cache = (0.0, None)
        self.slots = threading.BoundedSemaphore(96)
        super().__init__(("127.0.0.1", config["port"]), Handler)

    def interface_index(self):
        # Discovery never owns the lock used by unrelated tunnels/status/switches.
        with self.discovery_lock:
            when, index = self.interface_cache
            cache_lifetime = 10 if index is not None else 3
            if when and time.monotonic() - when < cache_lifetime:
                if index is None:
                    raise OSError("Ethernet discovery recently failed; refusing VPN fallback")
                return index
            try:
                index = ethernet_interface(self.config["adapter"])
            except (OSError, subprocess.SubprocessError):
                self.interface_cache = (time.monotonic(), None)
                raise
            self.interface_cache = (time.monotonic(), index)
            return index

    def switch(self, mode):
        if mode not in ("ethernet", "vpn"):
            raise ValueError("Unknown mode")
        with self.lock:
            if self.mode == mode:
                return
            updated = {**self.config, "mode": mode}
            atomic_json(settings_path(), updated)
            self.config = updated
            self.mode = mode
            self.epoch += 1
            # Existing WebSockets must reconnect. Never close a non-OpenAI tunnel.
            for key, (client, upstream, openai) in list(self.tunnels.items()):
                if openai:
                    for connection in (client, upstream):
                        try:
                            connection.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        connection.close()
            LOG.info("Mode switched to %s; only OpenAI tunnels were reconnected", mode)

    def status(self):
        with self.lock:
            return {"mode": self.mode, "adapter": self.config["adapter"],
                    "openai_tunnels": sum(value[2] for value in self.tunnels.values()),
                    "other_tunnels": sum(not value[2] for value in self.tunnels.values())}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    rbufsize = 0
    server: Relay

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *_):
        pass  # Never log headers, proxy credentials, URL paths, or request bodies.

    def authorized(self, proxy=False):
        password = self.server.config["token"]
        expected = ("Basic " + base64.b64encode(("opencode:" + password).encode()).decode()) if proxy else "Bearer " + password
        actual = self.headers.get("Proxy-Authorization" if proxy else "Authorization", "")
        return hmac.compare_digest(actual, expected)

    def reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self):
        if not self.authorized():
            return self.reply(403, {"error": "Unauthorized"})
        if self.path != "/status":
            return self.reply(404, {"error": "Not found"})
        self.reply(200, self.server.status())

    def do_POST(self):
        if not self.authorized():
            return self.reply(403, {"error": "Unauthorized"})
        if self.path not in ("/mode/ethernet", "/mode/vpn"):
            return self.reply(404, {"error": "Not found"})
        self.server.switch(self.path.rsplit("/", 1)[1])
        self.reply(200, self.server.status())

    def do_CONNECT(self):
        if not self.authorized(proxy=True):
            self.send_response(407)
            self.send_header("Proxy-Authenticate", 'Basic realm="OpenCode local relay"')
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        try:
            host, port = parse_target(self.path)
        except ValueError:
            return self.reply(400, {"error": "Invalid CONNECT target"})
        if not self.server.slots.acquire(blocking=False):
            return self.reply(503, {"error": "Relay busy"})
        upstream = None
        registered = False
        try:
            openai = is_openai(host)
            with self.server.lock:
                direct = openai and port == 443 and self.server.mode == "ethernet"
                epoch = self.server.epoch
            index = self.server.interface_index() if direct else None
            upstream = connect_upstream(host, port, direct, index)
            upstream.settimeout(60)
            self.connection.settimeout(60)
            with self.server.lock:
                if openai and self.server.epoch != epoch:
                    return self.reply(503, {"error": "Mode changed; reconnect"})
                self.server.tunnels[id(self)] = (self.connection, upstream, openai)
                registered = True
            LOG.info("CONNECT %s route=%s", host, "Ethernet" if direct else "Windows-default")
            self.send_response(200, "Connection Established")
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            last_activity = time.monotonic()
            while time.monotonic() - last_activity < 1800:
                readable, _, _ = select.select([self.connection, upstream], [], [], 1)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    (upstream if source is self.connection else self.connection).sendall(data)
                    last_activity = time.monotonic()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            LOG.warning("Tunnel to %s ended/failed: %s", host, type(error).__name__)
            if not registered:
                try:
                    self.reply(502, {"error": "Upstream unavailable; no routing fallback was applied"})
                except OSError:
                    pass
        finally:
            with self.server.lock:
                self.server.tunnels.pop(id(self), None)
            if upstream:
                upstream.close()
            self.server.slots.release()


def control(mode=None):
    config = settings()
    url = "http://127.0.0.1:%d/%s" % (config["port"], "mode/" + mode if mode else "status")
    req = request.Request(url, data=b"" if mode else None,
                          headers={"Authorization": "Bearer " + config["token"]})
    with request.build_opener(request.ProxyHandler({})).open(req, timeout=5) as result:
        return json.load(result)


def start():
    # Missing settings are initialized only by explicit init/install, never startup.
    settings()
    try:
        return control()
    except OSError:
        pass
    executable = Path(sys.executable).with_name("pythonw.exe")
    if not executable.exists():
        executable = Path(sys.executable)
    subprocess.Popen([str(executable), *serve_arguments()],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                     close_fds=True)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            return control()
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Relay did not start; see relay.log in the RouteFlip state directory")


def proxy_url():
    config = settings()
    return "http://opencode:%s@127.0.0.1:%d" % (config["token"], config["port"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", help="Use this external directory for private relay state")
    parser.add_argument("command", choices=("init", "serve", "start", "on", "off", "status"))
    args = parser.parse_args()
    if args.state_dir is not None:
        os.environ["ROUTEFLIP_STATE_DIR"] = str(Path(args.state_dir).expanduser().resolve())
    if args.command == "init":
        if not initialize():
            raise RuntimeError("Refusing to replace existing relay settings")
        print("Created relay settings; default mode is VPN.")
    elif args.command == "serve":
        config = settings()
        handler = RotatingFileHandler(state_root() / "relay.log", maxBytes=256_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(handler)
        LOG.setLevel(logging.INFO)
        try:
            with Relay(config) as server:
                LOG.info("Local relay listening on loopback; mode=%s", server.mode)
                server.serve_forever()
        except OSError:
            LOG.exception("Relay could not bind its loopback port")
            raise
    else:
        if args.command != "status":
            start()
        result = control({"on": "ethernet", "off": "vpn"}.get(args.command))
        print(json.dumps(result))


if __name__ == "__main__":
    main()
