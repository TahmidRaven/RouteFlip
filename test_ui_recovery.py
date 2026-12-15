"""Recovery regressions using only fake adapters, widgets, and workers."""

import queue
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import ui


class RecoveryTests(unittest.TestCase):
    def make_app(self, *, pending=True):
        app = ui.RouteFlipApp.__new__(ui.RouteFlipApp)
        app.backend = SimpleNamespace(
            installed=Mock(return_value=False),
            has_pending_recovery=Mock(return_value=pending),
            install=Mock(), uninstall=Mock(),
        )
        app.relay = SimpleNamespace(control=Mock(), start=Mock())
        app.root = SimpleNamespace(after=Mock(return_value="timer"))
        app.demo = app.busy = app.closed = False
        app.pending_recovery = False
        app.installed = app.live = None
        app.events = queue.Queue()
        app.notice = app.last_checked = ""
        app.notice_error = False
        app.c = ui._PALETTES["dark"]
        for name in ("state_label", "route_title", "route_detail", "ethernet_button",
                     "vpn_button", "setup_button", "restore_button", "notice_label",
                     "checked_label"):
            setattr(app, name, Mock())
        app.stat_values = {}
        app.buttons = [app.setup_button, app.restore_button,
                       app.ethernet_button, app.vpn_button]
        return app

    def apply_snapshot(self, app):
        app.events.put((True, app._snapshot(), "Refreshed"))
        app._drain()

    def test_inactive_backup_keeps_restore_enabled_and_blocks_setup(self):
        app = self.make_app()
        self.apply_snapshot(app)
        self.assertFalse(app.installed)
        self.assertTrue(app.pending_recovery)
        app.restore_button.configure.assert_any_call(text="Finish restoring")
        app.restore_button.configure.assert_any_call(state="normal")
        app.setup_button.configure.assert_any_call(state="disabled")
        self.assertIn("Finish restoring", app.notice)
        app.relay.control.assert_not_called()
        with patch.object(app, "_submit") as submit:
            app._setup()
            submit.assert_not_called()
        app.backend.install.assert_not_called()

    def test_finish_restore_invokes_mock_worker_and_clears_recovery(self):
        app = self.make_app()
        self.apply_snapshot(app)
        app.backend.uninstall.side_effect = lambda: setattr(
            app.backend.has_pending_recovery, "return_value", False)

        def fake_worker(_label, operation, success):
            app.events.put((True, operation(), success))
            app._drain()

        with patch.object(ui.messagebox, "askyesno", return_value=True), \
                patch.object(app, "_submit", side_effect=fake_worker) as submit:
            app._restore()
        submit.assert_called_once()
        app.backend.uninstall.assert_called_once()
        self.assertFalse(app.pending_recovery)
        app.restore_button.configure.assert_any_call(state="disabled")
        app.relay.control.assert_not_called()
        app.relay.start.assert_not_called()

    def test_legacy_backend_without_optional_query_still_refreshes(self):
        app = self.make_app()
        del app.backend.has_pending_recovery
        self.apply_snapshot(app)
        self.assertFalse(app.pending_recovery)
        self.assertFalse(app.installed)

    def test_demo_recovery_query_never_touches_adapter(self):
        app = self.make_app()
        app.demo = True
        self.assertFalse(app._has_pending_recovery())
        app.backend.has_pending_recovery.assert_not_called()

    def test_startup_schedules_read_only_refresh_without_mutations(self):
        backend = SimpleNamespace(installed=Mock(return_value=True), install=Mock(), uninstall=Mock())
        status = dict(mode="ethernet", adapter="Ethernet", openai_tunnels=2, other_tunnels=0)
        relay = SimpleNamespace(control=Mock(return_value=status), start=Mock())
        root = Mock()
        with patch.object(ui.RouteFlipApp, "_build"), patch.object(ui.RouteFlipApp, "_render"):
            app = ui.RouteFlipApp(root, backend, relay)
            root.after_idle.assert_called_once_with(app._refresh)
            backend.installed.assert_not_called()

            def fake_worker(_label, operation, success):
                app.events.put((True, operation(), success))
                app._drain()

            with patch.object(app, "_submit", side_effect=fake_worker):
                root.after_idle.call_args.args[0]()
        self.assertEqual(app.live, status)
        backend.installed.assert_called_once_with()
        relay.control.assert_called_once_with()
        backend.install.assert_not_called()
        backend.uninstall.assert_not_called()
        relay.start.assert_not_called()

    def test_demo_does_not_schedule_startup_reads(self):
        root, backend, relay = Mock(), Mock(), Mock()
        with patch.object(ui.RouteFlipApp, "_build"):
            ui.RouteFlipApp(root, backend, relay, demo=True)
        root.after_idle.assert_not_called()
        self.assertEqual(backend.mock_calls, [])
        self.assertEqual(relay.mock_calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
