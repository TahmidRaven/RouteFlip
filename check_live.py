"""Opt-in live integration check; does not change OpenCode, its relay, or VPN settings."""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
from unittest.mock import patch

import relay


def route_snapshot():
    script = (
        "Get-NetRoute -PolicyStore ActiveStore | "
        "Select-Object AddressFamily,DestinationPrefix,InterfaceIndex,NextHop,RouteMetric | "
        "Sort-Object AddressFamily,DestinationPrefix,InterfaceIndex,NextHop | ConvertTo-Json -Compress"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        capture_output=True, text=True, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=20,
    )
    return json.loads(result.stdout)


def tunnel_request(port, token, host, path):
    connection = http.client.HTTPSConnection(
        "127.0.0.1", port, timeout=25, context=ssl.create_default_context()
    )
    authorization = "Basic " + base64.b64encode(("opencode:" + token).encode()).decode()
    connection.set_tunnel(host, 443, headers={"Proxy-Authorization": authorization})
    try:
        connection.request("GET", path, headers={"Host": host, "Connection": "close"})
        response = connection.getresponse()
        return response.status, response.read(4096)
    finally:
        connection.close()


def ipv4_egress(index=None):
    connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    connection.settimeout(20)
    try:
        if index is not None:
            connection.setsockopt(socket.IPPROTO_IP, 31, struct.pack("!I", index))
        connection.connect(("api.ipify.org", 443))
        with ssl.create_default_context().wrap_socket(connection, server_hostname="api.ipify.org") as secure:
            secure.sendall(b"GET / HTTP/1.1\r\nHost: api.ipify.org\r\nConnection: close\r\n\r\n")
            response = b""
            while True:
                data = secure.recv(4096)
                if not data:
                    break
                response += data
    finally:
        connection.close()
    if not response.startswith(b"HTTP/1.1 200"):
        raise RuntimeError("Public-egress verification did not return HTTP 200")
    return response.split(b"\r\n\r\n", 1)[1].strip()


def capture_interfaces(routes, bypass_index):
    expected_prefixes = {"0.0.0.0/1", "128.0.0.0/1"}
    matched = [route for route in routes if route["DestinationPrefix"] in expected_prefixes]
    interfaces = {
        route["InterfaceIndex"] for route in matched
        if expected_prefixes.issubset({r["DestinationPrefix"] for r in matched
                                     if r["InterfaceIndex"] == route["InterfaceIndex"]})
    }
    if not interfaces or bypass_index in interfaces:
        raise RuntimeError("This diagnostic requires both IPv4 /1 capture routes on one non-bypass interface")
    return interfaces


def selected_interface(connection):
    # Windows SET expects network order; GET reports the interface in native order.
    return struct.unpack("=I", connection.getsockopt(socket.IPPROTO_IP, 31, 4))[0]


def check(adapter):
    if os.name != "nt":
        raise RuntimeError("This live check currently requires Windows")
    before = route_snapshot()
    index = relay.ethernet_interface(adapter)
    capture_interfaces(before, index)
    if ipv4_egress() == ipv4_egress(index):
        raise RuntimeError("Selected interface did not produce a distinct public IPv4 egress")
    print("PASS: VPN active; interface-constrained socket has distinct public IPv4 egress")
    token = secrets.token_urlsafe(32)
    config = {"port": 0, "adapter": adapter, "mode": "vpn", "token": token}
    connections = []
    observations_lock = threading.Lock()
    original_connect = relay.connect_upstream

    def observe_connect(host, port, direct, interface_index=None):
        connection = original_connect(host, port, direct, interface_index)
        selected = selected_interface(connection) if direct else None
        with observations_lock:
            connections.append((host, direct, interface_index, selected))
        return connection
    temporary_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Temp/opencode"
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="routeflip-check-", dir=temporary_root) as temporary:
        with patch.object(relay, "settings_path", return_value=Path(temporary) / "settings.json"), \
                patch.object(relay, "connect_upstream", side_effect=observe_connect):
            with relay.Relay(config) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    off_status, off_body = tunnel_request(server.server_port, token, "api.ipify.org", "/")
                    server.switch("ethernet")
                    on_status, on_body = tunnel_request(server.server_port, token, "api.ipify.org", "/")
                    if off_status != 200 or on_status != 200 or off_body != on_body:
                        raise RuntimeError("Non-OpenAI HTTPS egress unexpectedly changed")
                    print("PASS: non-OpenAI HTTPS retains the same public egress across switching")
                    status, _ = tunnel_request(server.server_port, token, "api.openai.com", "/v1/models")
                    if status != 401:
                        raise RuntimeError("Expected unauthenticated OpenAI HTTP 401, got %s" % status)
                    with observations_lock:
                        observed = connections[-1]
                    if observed != ("api.openai.com", True, index, index):
                        raise RuntimeError("OpenAI's real socket did not confirm the selected Windows interface")
                    print("PASS: OpenAI API reached; real socket confirms selected interface; TLS certificate verified")
                    server.switch("vpn")
                    status, _ = tunnel_request(server.server_port, token, "api.openai.com", "/v1/models")
                    with observations_lock:
                        observed = connections[-1]
                    if observed != ("api.openai.com", False, None, None) or status not in (401, 403):
                        raise RuntimeError("Post-OFF OpenAI connection did not confirm normal routing")
                    print("PASS: fresh post-OFF OpenAI connection uses normal routing")
                finally:
                    server.shutdown()
                    worker.join(timeout=5)
    if before != route_snapshot():
        raise RuntimeError("Active route table changed during verification; inspect the environment")
    print("PASS: entire active route table unchanged")
    print("No OpenCode, startup, active-relay, VPN, DNS, firewall, or certificate settings changed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Permit real HTTPS checks against OpenAI and api.ipify.org")
    parser.add_argument("--adapter", default="Ethernet")
    arguments = parser.parse_args()
    if not arguments.live:
        parser.error("Pass --live to explicitly allow external HTTPS checks")
    check(arguments.adapter)
