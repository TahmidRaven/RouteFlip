"""Isolated backend tests: no live settings, listener, CLI, registry, or network."""
import base64
import importlib.util
import os
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch, MagicMock

import relay
import switch
import reload_relay


FAKE_STATE = relay.SOURCE_DIR.parent / "routeflip-test-state-not-created"


class IsolatedTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"ROUTEFLIP_STATE_DIR": str(FAKE_STATE)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.registry = patch.object(switch, "winreg", MagicMock(REG_SZ=1))
        self.registry.start()
        self.addCleanup(self.registry.stop)


class RoutingTests(IsolatedTests):
    def test_only_openai_domains_match(self):
        for host in ("api.openai.com", "chatgpt.com", "auth.openai.com", "files.oaiusercontent.com", "CDN.OAISTATIC.COM."):
            self.assertTrue(relay.is_openai(host), host)
        for host in ("notion.com", "office.internal", "openai.com.attacker.test", "evilopenai.com", "opencode.ai", "github.com"):
            self.assertFalse(relay.is_openai(host), host)

    def test_connect_target_validation(self):
        self.assertEqual(relay.parse_target("API.OPENAI.COM:443"), ("api.openai.com", 443))
        self.assertEqual(relay.parse_target("office.internal:8443"), ("office.internal", 8443))
        self.assertEqual(relay.parse_target("[::1]:443"), ("::1", 443))
        for target in ("api.openai.com:0", "api.openai.com:65536", "api.openai.com:443/path", "user@api.openai.com:443", "a..com:443", "[invalid]:443"):
            with self.assertRaises(ValueError):
                relay.parse_target(target)

    def test_non_openai_uses_unmodified_socket_routing(self):
        with patch.object(relay.socket, "create_connection") as connect, patch.object(relay.socket, "socket") as raw:
            relay.connect_upstream("office.internal", 443, False)
            connect.assert_called_once_with(("office.internal", 443), timeout=15)
            raw.assert_not_called()

    def test_direct_socket_is_interface_constrained_before_connect(self):
        fake = MagicMock()
        with patch.object(relay.os, "name", "nt"), patch.object(relay.socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]), patch.object(relay.socket, "socket", return_value=fake):
            relay.connect_upstream("api.openai.com", 443, True, 12)
        calls = [call[0] for call in fake.method_calls]
        self.assertLess(calls.index("setsockopt"), calls.index("connect"))
        fake.setsockopt.assert_called_once_with(socket.IPPROTO_IP, 31, b"\x00\x00\x00\x0c")

    def test_no_private_address_bypass(self):
        with patch.object(relay.os, "name", "nt"), patch.object(relay.socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.1", 443))]), patch.object(relay.socket, "socket") as create:
            with self.assertRaises(OSError):
                relay.connect_upstream("api.openai.com", 443, True, 12)
            create.assert_not_called()


class SwitchTests(IsolatedTests):
    def setUp(self):
        super().setUp()
        # Build the relay's in-memory state without binding even a test listener.
        with patch.object(relay.ThreadingHTTPServer, "__init__", return_value=None):
            self.server = relay.Relay({"port": 0, "token": "test-password", "adapter": "Ethernet", "mode": "vpn"})

    def test_ethernet_discovery_does_not_hold_shared_relay_lock(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_lookup(_):
            entered.set()
            if not release.wait(timeout=5):
                raise OSError("Test lookup timed out")
            return 12

        with patch.object(relay, "ethernet_interface", side_effect=slow_lookup):
            worker = threading.Thread(target=self.server.interface_index)
            worker.start()
            try:
                self.assertTrue(entered.wait(timeout=2))
                acquired = self.server.lock.acquire(blocking=False)
                try:
                    self.assertTrue(acquired, "Ethernet discovery blocked unrelated CONNECT/status/switch operations")
                    self.assertEqual(self.server.status()["mode"], "vpn")
                finally:
                    if acquired:
                        self.server.lock.release()
            finally:
                release.set()
                worker.join(timeout=2)

    def test_failed_ethernet_lookup_is_briefly_cached(self):
        with patch.object(relay, "ethernet_interface", side_effect=OSError("Adapter unavailable")) as lookup:
            for _ in range(2):
                with self.assertRaises(OSError):
                    self.server.interface_index()
        self.assertEqual(lookup.call_count, 1)

    def test_switch_closes_only_openai_tunnels(self):
        ai_client, ai_upstream, office_client, office_upstream = [MagicMock() for _ in range(4)]
        self.server.tunnels = {1: (ai_client, ai_upstream, True), 2: (office_client, office_upstream, False)}
        with patch.object(relay, "atomic_json"):
            self.server.switch("ethernet")
        ai_client.close.assert_called_once()
        ai_upstream.close.assert_called_once()
        office_client.close.assert_not_called()
        office_upstream.close.assert_not_called()
        self.assertEqual(self.server.mode, "ethernet")

    def test_failed_settings_write_does_not_change_active_mode(self):
        with patch.object(relay, "atomic_json", side_effect=OSError):
            with self.assertRaises(OSError):
                self.server.switch("ethernet")
        self.assertEqual(self.server.mode, "vpn")

    def test_control_requires_secret(self):
        handler = relay.Handler.__new__(relay.Handler)
        handler.server = self.server
        handler.path = "/mode/ethernet"
        handler.headers = {}
        handler.reply = MagicMock()
        handler.do_POST()
        handler.reply.assert_called_once_with(403, {"error": "Unauthorized"})
        self.assertEqual(self.server.mode, "vpn")
        handler.headers = {"Authorization": "Bearer test-password"}
        self.assertTrue(handler.authorized())
        handler.headers = {"Proxy-Authorization": "Basic " + base64.b64encode(b"opencode:test-password").decode()}
        self.assertTrue(handler.authorized(proxy=True))

    def test_only_openai_port_443_gets_interface_binding(self):
        self.server.mode = "ethernet"
        for target, expected in (("api.openai.com:443", True), ("api.openai.com:8443", False), ("office.internal:443", False)):
            handler = relay.Handler.__new__(relay.Handler)
            handler.server = self.server
            handler.path = target
            handler.authorized = MagicMock(return_value=True)
            handler.connection = MagicMock()
            handler.connection.recv.return_value = b""
            handler.send_response = MagicMock()
            handler.end_headers = MagicMock()
            handler.wfile = MagicMock()
            with patch.object(self.server, "interface_index", return_value=12) as interface, patch.object(relay, "connect_upstream", return_value=MagicMock()) as connect, patch.object(relay.select, "select", return_value=([handler.connection], [], [])):
                handler.do_CONNECT()
            host, port = relay.parse_target(target)
            connect.assert_called_once_with(host, port, expected, 12 if expected else None)
            self.assertEqual(interface.call_count, int(expected))


class RecoveryTests(IsolatedTests):
    def test_pending_recovery_checks_only_backup_existence(self):
        backup = MagicMock()
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", side_effect=AssertionError("Proxy must not be read")):
            for exists in (True, False):
                backup.exists.return_value = exists
                self.assertEqual(switch.has_pending_recovery(), exists)
        backup.read_text.assert_not_called()

    def test_install_saves_exact_startup_before_changing_registry(self):
        backup = MagicMock()
        backup.exists.return_value = False
        def check_saved(value):
            self.assertEqual(saved.call_args.args[1]["installed_startup"], ["installed-command", 1])
            self.assertEqual(value, ("installed-command", 1))
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", side_effect=[None, "our-relay"]), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "initialize"), patch.object(relay, "start"), patch.object(switch, "read_startup", return_value=("original", 1)), patch.object(switch, "startup_command", return_value="installed-command") as command, patch.object(relay, "atomic_json") as saved, patch.object(switch, "write_startup", side_effect=check_saved), patch.object(switch, "restore_proxy"), patch.object(switch, "cli"):
            switch.install()
        command.assert_called_once()
        self.assertEqual(saved.call_args.args[1]["original_startup"], ("original", 1))

    def test_restore_uses_saved_startup_after_python_changes(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": ["original", 1], "installed_startup": ["old-python relay.py serve", 1]}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="our-relay"), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "control"), patch.object(switch, "restore_proxy"), patch.object(switch, "read_startup", return_value=("old-python relay.py serve", 1)), patch.object(switch, "startup_command", side_effect=RuntimeError("Current Python has no pythonw")) as regenerate, patch.object(switch, "write_startup") as write:
            switch.uninstall()
        regenerate.assert_not_called()
        write.assert_called_once_with(["original", 1])
        backup.unlink.assert_called_once()

    def test_partial_restore_retries_startup_before_deleting_backup(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": null}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value=None), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "control", side_effect=OSError), patch.object(switch, "restore_proxy") as restore, patch.object(switch, "cli", side_effect=[RuntimeError("startup failed"), "started"]) as cli, patch.object(switch, "read_startup", return_value=None), patch.object(switch, "startup_command", return_value="our-startup"):
            with self.assertRaises(RuntimeError):
                switch.uninstall()
            backup.unlink.assert_not_called()
            switch.uninstall()
        self.assertEqual(cli.call_args_list, [unittest.mock.call("service", "start"), unittest.mock.call("service", "start")])
        restore.assert_not_called()
        backup.unlink.assert_called_once()

    def test_restore_works_when_relay_is_not_running(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": null}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="our-relay"), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "control", side_effect=OSError), patch.object(switch, "restore_proxy") as restore, patch.object(switch, "read_startup", return_value=None), patch.object(switch, "startup_command", return_value="our-startup"):
            switch.uninstall()
        restore.assert_called_once_with(None)
        backup.unlink.assert_called_once()

    def test_restore_never_overwrites_an_unrelated_proxy(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": null}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="some-other-proxy"), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(switch, "restore_proxy") as restore:
            with self.assertRaises(RuntimeError):
                switch.uninstall()
        restore.assert_not_called()
        backup.unlink.assert_not_called()

    def test_existing_proxy_blocks_initialization_and_start(self):
        backup = MagicMock()
        backup.exists.return_value = False
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="existing-proxy"), patch.object(relay, "initialize") as initialize, patch.object(relay, "start") as start:
            with self.assertRaises(RuntimeError):
                switch.install()
        initialize.assert_not_called()
        start.assert_not_called()

    def test_restore_preserves_changed_startup_entry(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": ["original", 1], "installed_startup": ["our-startup", 1]}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="our-relay"), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "control"), patch.object(switch, "restore_proxy"), patch.object(switch, "read_startup", return_value=("other-startup", 1)), patch.object(switch, "startup_command", return_value="our-startup"), patch.object(switch, "write_startup") as write:
            switch.uninstall()
        write.assert_not_called()
        backup.unlink.assert_called_once()

    def test_old_backup_restores_only_exact_current_startup_match(self):
        backup = MagicMock()
        backup.read_text.return_value = '{"original_https_proxy": null, "original_startup": ["original", 1]}'
        with patch.object(switch, "backup_path", return_value=backup), patch.object(switch, "configured_proxy", return_value="our-relay"), patch.object(relay, "proxy_url", return_value="our-relay"), patch.object(relay, "control"), patch.object(switch, "restore_proxy"), patch.object(switch, "read_startup", side_effect=[("other-startup", 1), ("our-startup", 1)]), patch.object(switch, "startup_command", return_value="our-startup"), patch.object(switch, "write_startup") as write:
            switch.uninstall()
            write.assert_not_called()
            switch.uninstall()
        write.assert_called_once_with(["original", 1])


class StateAndDemoTests(IsolatedTests):
    def test_legacy_login_command_remains_unchanged_without_override(self):
        with patch.dict(os.environ), patch.object(Path, "exists", return_value=True):
            os.environ.pop("ROUTEFLIP_STATE_DIR", None)
            command = switch.startup_command()
        expected = relay.subprocess.list2cmdline([
            str(Path(sys.executable).with_name("pythonw.exe")),
            str(relay.LEGACY_ROOT / "relay.py"), "serve",
        ])
        self.assertEqual(command, expected)

    def test_explicit_legacy_state_override_uses_state_aware_source_runner(self):
        with patch.dict(os.environ, {"ROUTEFLIP_STATE_DIR": str(relay.LEGACY_ROOT)}), patch.object(Path, "exists", return_value=True):
            command = switch.startup_command()
        expected = relay.subprocess.list2cmdline([
            str(Path(sys.executable).with_name("pythonw.exe")),
            str(relay.SOURCE_DIR / "relay.py"), "--state-dir", str(relay.LEGACY_ROOT.resolve()), "serve",
        ])
        self.assertEqual(command, expected)

    def test_login_state_argument_is_applied_before_loading_settings(self):
        custom = FAKE_STATE / "custom state"
        seen = []
        def read_settings():
            seen.append(relay.state_root())
            return {"port": 0, "token": "test-password", "adapter": "Ethernet"}
        with patch.object(sys, "argv", ["relay.py", "--state-dir", str(custom), "serve"]), patch.object(relay, "settings", side_effect=read_settings), patch.object(relay, "RotatingFileHandler"), patch.object(relay, "Relay"), patch.object(relay.LOG, "addHandler"), patch.object(relay.LOG, "setLevel"):
            relay.main()
        self.assertEqual(seen, [custom.resolve()])

    def test_custom_state_is_persisted_in_login_command(self):
        custom = FAKE_STATE / "custom state"
        with patch.dict(os.environ, {"ROUTEFLIP_STATE_DIR": str(custom)}), patch.object(Path, "exists", return_value=True):
            command = switch.startup_command()
        expected = relay.subprocess.list2cmdline([
            str(Path(sys.executable).with_name("pythonw.exe")),
            str(relay.SOURCE_DIR / "relay.py"), "--state-dir", str(custom.resolve()), "serve",
        ])
        self.assertEqual(command, expected)

    def test_override_is_external_and_never_probes_legacy(self):
        with patch.object(Path, "exists", side_effect=AssertionError("Unexpected state probe")):
            self.assertEqual(relay.state_root(), FAKE_STATE.resolve())
            self.assertEqual(relay.SETTINGS, FAKE_STATE.resolve() / "settings.json")
            self.assertEqual(switch.BACKUP, FAKE_STATE.resolve() / "installation.json")

    def test_state_inside_repository_is_rejected(self):
        with patch.dict(os.environ, {"ROUTEFLIP_STATE_DIR": str(relay.SOURCE_DIR / "private")}):
            with self.assertRaises(RuntimeError):
                relay.state_root()

    def test_existing_legacy_settings_select_legacy_without_reading_contents(self):
        with patch.dict(os.environ), patch.object(Path, "exists", return_value=True), patch.object(Path, "read_text", side_effect=AssertionError("Secrets must not be read")):
            os.environ.pop("ROUTEFLIP_STATE_DIR", None)
            self.assertEqual(relay.state_root(), relay.LEGACY_ROOT.resolve())
            self.assertEqual(relay.runner_script(), relay.LEGACY_ROOT / "relay.py")

    def test_fresh_install_uses_localappdata(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(FAKE_STATE)}), patch.object(Path, "exists", return_value=False):
            os.environ.pop("ROUTEFLIP_STATE_DIR", None)
            self.assertEqual(relay.state_root(), (FAKE_STATE / "RouteFlip").resolve())
            self.assertEqual(relay.runner_script(), relay.SOURCE_DIR / "relay.py")

    def test_initialize_preserves_existing_token(self):
        path = MagicMock()
        path.exists.return_value = True
        with patch.object(relay, "settings_path", return_value=path), patch.object(relay.secrets, "token_urlsafe") as token:
            self.assertFalse(relay.initialize())
        path.open.assert_not_called()
        token.assert_not_called()

    def test_initialize_writes_only_explicit_external_settings(self):
        path = MagicMock()
        path.exists.return_value = False
        with patch.object(relay, "settings_path", return_value=path), patch.object(relay.secrets, "token_urlsafe", return_value="fake-test-token"):
            self.assertTrue(relay.initialize())
        path.open.assert_called_once_with("x", encoding="utf-8")
        content = path.open.return_value.__enter__.return_value.write.call_args.args[0]
        self.assertIn('"mode": "vpn"', content)
        self.assertIn('"token": "fake-test-token"', content)

    def test_start_without_settings_does_not_spawn_or_initialize(self):
        with patch.object(relay, "settings", side_effect=FileNotFoundError), patch.object(relay.subprocess, "Popen") as spawn, patch.object(relay, "initialize") as initialize:
            with self.assertRaises(FileNotFoundError):
                relay.start()
        spawn.assert_not_called()
        initialize.assert_not_called()

    def test_active_listener_is_not_restarted(self):
        with patch.object(relay, "settings", return_value={}), patch.object(relay, "control", return_value={"mode": "ethernet"}), patch.object(relay.subprocess, "Popen") as spawn:
            self.assertEqual(relay.start(), {"mode": "ethernet"})
        spawn.assert_not_called()

    def test_demo_does_not_read_state_or_call_backend(self):
        desktop = MagicMock()
        with patch.dict(sys.modules, {"routeflip": desktop}), patch.object(Path, "exists", side_effect=AssertionError("State probe in demo")), patch.object(Path, "read_text", side_effect=AssertionError("State read in demo")), patch.object(switch, "has_pending_recovery", side_effect=AssertionError("Recovery checked in demo")), patch.object(switch, "installed", side_effect=AssertionError("Backend called in demo")), patch.object(relay, "control", side_effect=AssertionError("Network called in demo")), patch.object(relay, "initialize", side_effect=AssertionError("Init called in demo")):
            switch.main(["--demo"])
        desktop.launch.assert_called_once_with(["--demo"])

    def test_import_does_not_inspect_state_or_require_winreg(self):
        # Import the repository module under another name, with winreg unavailable.
        spec = importlib.util.spec_from_file_location("isolated_switch", switch.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"winreg": None}), patch.object(Path, "exists", side_effect=AssertionError("State probe on import")), patch.object(Path, "read_text", side_effect=AssertionError("State read on import")):
            spec.loader.exec_module(module)
        self.assertIsNone(module.winreg)

    def test_reload_uses_legacy_runner_ownership_without_real_process_changes(self):
        status = {"mode": "ethernet", "adapter": "Ethernet"}
        legacy_script = relay.LEGACY_ROOT / "relay.py"
        with patch.object(relay, "settings", return_value={"port": 12345}), patch.object(relay, "runner_script", return_value=legacy_script), patch.object(relay, "control", return_value=status), patch.object(relay, "start", return_value=status), patch.object(reload_relay.subprocess, "run", return_value=MagicMock(returncode=0)) as run, patch("builtins.print"):
            reload_relay.reload_local_relay()
        self.assertEqual(run.call_args.kwargs["env"]["OPENCODE_RELAY_SCRIPT"], str(legacy_script))


if __name__ == "__main__":
    unittest.main(verbosity=2)
