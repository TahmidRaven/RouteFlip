"""UI smoke tests: demo must never call the real networking backend."""
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import ui


class DemoTests(unittest.TestCase):
    def test_demo_actions_and_callbacks_never_access_live_backend(self):
        forbidden = Mock(side_effect=AssertionError("Demo attempted to access the live backend"))
        backend = SimpleNamespace(installed=forbidden, install=forbidden, uninstall=forbidden)
        relay = SimpleNamespace(control=forbidden, start=forbidden)
        window = tk.Tk()
        window.withdraw()
        app = ui.RouteFlipApp(window, backend, relay, demo=True)
        try:
            app._refresh()
            app._choose("vpn")
            self.assertEqual(app.live["mode"], "vpn")
            app._toggle_theme()
            self.assertEqual(app.theme, "light")
            with patch.object(ui.messagebox, "askyesno", return_value=True):
                app._restore()
            self.assertFalse(app.installed)
            app._setup()
            self.assertTrue(app.installed)
            window.after_cancel(app.poll_id)
            app._drain()
            window.update_idletasks()
            forbidden.assert_not_called()
        finally:
            app._close()

    def test_demo_builds_without_backend_or_relay_calls(self):
        forbidden = Mock(side_effect=AssertionError("Demo attempted to access the live backend"))
        backend = SimpleNamespace(installed=forbidden, install=forbidden, uninstall=forbidden)
        relay = SimpleNamespace(
            control=forbidden, start=forbidden,
            DOMAINS=("openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com"),
        )
        inspected = []

        def inspect_window(window, *_):
            try:
                window.update_idletasks()
                self.assertIn("RouteFlip", window.title())
                self.assertGreaterEqual(window.winfo_width(), 800)
                self.assertGreaterEqual(window.winfo_height(), 600)
                self.assertTrue(window.winfo_children())
                inspected.append(True)
            finally:
                window.destroy()

        with patch.object(tk.Tk, "mainloop", inspect_window):
            ui.run_app(backend, relay, demo=True)
        self.assertEqual(inspected, [True])
        forbidden.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
