"""Bridge contract tests: every backend access is mocked, including state reads."""

import contextlib
import importlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import desktop_bridge as bridge


class DesktopBridgeTests(unittest.TestCase):
    def setUp(self):
        self.status = dict(mode="vpn", adapter="Ethernet", openai_tunnels=2, other_tunnels=3)
        self.backend = SimpleNamespace(
            installed=Mock(return_value=False), has_pending_recovery=Mock(return_value=False),
            install=Mock(), uninstall=Mock())
        self.relay = SimpleNamespace(control=Mock(return_value=self.status), start=Mock(),
                                     initialize=Mock(), settings=Mock(), state_root=Mock())
        self.switch_patch = patch.object(bridge, "switch", self.backend)
        self.relay_patch = patch.object(bridge, "relay", self.relay)
        self.switch_patch.start()
        self.relay_patch.start()
        self.addCleanup(self.switch_patch.stop)
        self.addCleanup(self.relay_patch.stop)

    def invoke(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = bridge.main(list(arguments))
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0 if payload["ok"] else 1)
        return payload

    def assert_no_mutation(self):
        for operation in (self.backend.install, self.backend.uninstall, self.relay.start,
                          self.relay.initialize, self.relay.settings, self.relay.state_root):
            operation.assert_not_called()

    def test_inactive_status_does_not_touch_relay_or_initialize(self):
        self.assertEqual(self.invoke("status"), {"ok": True, "state": {
            "installed": False, "pendingRecovery": False, "status": None, "warning": None}})
        self.relay.control.assert_not_called()
        self.assert_no_mutation()

    def test_active_status_is_read_only_and_filters_extra_fields(self):
        self.backend.installed.return_value = True
        self.relay.control.return_value = dict(self.status, token="fake-token", settings={"private": True},
                                              proxy_url="http://user:fake-password@localhost", path="private-file")
        payload = self.invoke("status")
        self.assertEqual(payload["state"]["status"], self.status)
        self.assertFalse(payload["state"]["pendingRecovery"])
        self.relay.control.assert_called_once_with()
        self.assertNotIn("fake-", json.dumps(payload))
        self.assert_no_mutation()

    def test_unavailable_relay_preserves_installed_without_starting(self):
        self.backend.installed.return_value = True
        self.relay.control.side_effect = OSError("http://user:fake-password@localhost/private")
        result = self.invoke("status")
        self.assertTrue(result["ok"])
        self.assertTrue(result["state"]["installed"])
        self.assertIsNone(result["state"]["status"])
        self.assertTrue(result["state"]["warning"])
        self.assertNotIn("fake-password", json.dumps(result))
        self.assert_no_mutation()

    def test_inactive_backup_is_reachable_and_restore_clears_it(self):
        self.backend.has_pending_recovery.return_value = True
        self.assertTrue(self.invoke("status")["state"]["pendingRecovery"])
        self.backend.uninstall.side_effect = lambda: setattr(self.backend.has_pending_recovery, "return_value", False)
        result = self.invoke("restore")
        self.assertTrue(result["ok"])
        self.assertFalse(result["state"]["pendingRecovery"])
        self.backend.uninstall.assert_called_once_with()
        self.backend.install.assert_not_called()
        self.relay.control.assert_not_called()
        self.relay.start.assert_not_called()

    def test_restore_rejects_leftover_backup_or_active_installation(self):
        for installed, pending in ((False, True), (True, False)):
            with self.subTest(installed=installed):
                self.backend.installed.return_value = installed
                self.backend.has_pending_recovery.return_value = pending
                result = self.invoke("restore")
                self.assertFalse(result["ok"])
                self.assertIn("Restore is incomplete", result["error"])
        self.relay.start.assert_not_called()

    def test_restore_failure_is_safe_and_retryable(self):
        self.backend.uninstall.side_effect = RuntimeError("fake-secret environment contents")
        result = self.invoke("restore")
        self.assertFalse(result["ok"])
        self.assertIn("Retry Restore", result["error"])
        self.assertNotIn("fake-secret", json.dumps(result))

    def test_install_explicitly_installs_then_starts_and_snapshots(self):
        self.backend.install.side_effect = lambda: setattr(self.backend.installed, "return_value", True)
        calls = Mock()
        calls.attach_mock(self.backend.install, "install")
        calls.attach_mock(self.relay.start, "start")
        result = self.invoke("install")
        self.assertTrue(result["ok"])
        self.assertTrue(result["state"]["installed"])
        self.assertEqual([call[0] for call in calls.mock_calls], ["install", "start"])

    def test_install_when_active_never_reinstalls(self):
        self.backend.installed.return_value = True
        self.assertTrue(self.invoke("install")["ok"])
        self.backend.install.assert_not_called()
        self.relay.start.assert_called_once_with()

    def test_install_blocks_pending_recovery(self):
        self.backend.has_pending_recovery.return_value = True
        self.assertFalse(self.invoke("install")["ok"])
        self.assert_no_mutation()

    def test_install_requires_confirmed_installation(self):
        self.assertFalse(self.invoke("install")["ok"])

    def test_mode_requires_installation_and_never_autostarts(self):
        self.assertFalse(self.invoke("mode", "ethernet")["ok"])
        self.relay.control.assert_not_called()
        self.assert_no_mutation()

    def test_mode_confirms_requested_mode_then_snapshots(self):
        self.backend.installed.return_value = True
        for mode in ("ethernet", "vpn"):
            with self.subTest(mode=mode):
                self.relay.control.reset_mock()
                self.relay.control.return_value = dict(self.status, mode=mode)
                self.assertEqual(self.invoke("mode", mode)["state"]["status"]["mode"], mode)
                self.assertEqual(self.relay.control.call_args_list[0].args, (mode,))
                self.assertEqual(self.relay.control.call_args_list[1].args, ())
        self.assert_no_mutation()

    def test_mode_rejects_unconfirmed_response(self):
        self.backend.installed.return_value = True
        for response in (None, {}, dict(self.status, mode="vpn")):
            self.relay.control.return_value = response
            self.assertFalse(self.invoke("mode", "ethernet")["ok"])
        self.assert_no_mutation()

    def test_mode_unavailable_does_not_start_or_leak(self):
        self.backend.installed.return_value = True
        self.relay.control.side_effect = RuntimeError("fake-token")
        result = self.invoke("mode", "vpn")
        self.assertFalse(result["ok"])
        self.assertNotIn("fake-token", json.dumps(result))
        self.assert_no_mutation()

    def test_invalid_arguments_are_rejected_before_backend_access(self):
        for arguments in ((), ("unknown",), ("mode",), ("mode", "unknown"),
                          ("status", "vpn"), ("install", "ethernet"), ("restore", "vpn"),
                          ("status", "--token=fake-secret"), ("--help",), ("status", "vpn", "extra")):
            with self.subTest(arguments=arguments):
                self.assertFalse(self.invoke(*arguments)["ok"])
        for operation in vars(self.backend).values():
            operation.assert_not_called()
        self.relay.control.assert_not_called()
        self.assert_no_mutation()

    def test_direct_dispatch_rejects_invalid_inputs_before_reads(self):
        for command, mode in (("unknown", None), ("status", "vpn"), ("mode", "bad")):
            with self.assertRaises(bridge.BridgeError):
                bridge.dispatch(command, mode)
        self.backend.installed.assert_not_called()
        self.relay.control.assert_not_called()

    def test_invalid_status_fields_never_escape(self):
        self.backend.installed.return_value = True
        for changes in ({"mode": "fake-secret"}, {"adapter": "http://user:fake-secret@host"},
                        {"adapter": "C:\\private\\settings.json"}, {"adapter": "bad\nvalue"},
                        {"openai_tunnels": True}, {"other_tunnels": {"token": "fake-secret"}}):
            with self.subTest(changes=changes):
                self.relay.control.return_value = dict(self.status, **changes)
                result = self.invoke("status")
                self.assertIsNone(result["state"]["status"])
                self.assertNotIn("fake-secret", json.dumps(result))

    def test_unexpected_backend_errors_and_diagnostics_are_not_disclosed(self):
        def fail():
            print("fake-secret stdout")
            print("fake-secret stderr", file=bridge.sys.stderr)
            raise RuntimeError("fake-secret exception")
        self.backend.installed.side_effect = fail
        result = self.invoke("status")
        self.assertFalse(result["ok"])
        self.assertNotIn("fake-secret", json.dumps(result))

    def test_import_does_not_access_backend_or_state(self):
        # Reload against fake modules so even an accidental import-time read is caught.
        fake_switch, fake_relay = Mock(), Mock()
        with patch.dict("sys.modules", {"switch": fake_switch, "relay": fake_relay}):
            importlib.reload(bridge)
        self.assertEqual(fake_switch.mock_calls, [])
        self.assertEqual(fake_relay.mock_calls, [])
        # Keep the remainder of the suite isolated from those module bindings.
        bridge.switch, bridge.relay = self.backend, self.relay


if __name__ == "__main__":
    unittest.main()
