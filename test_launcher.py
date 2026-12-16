"""Desktop launcher tests: no real application or helper is started."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import routeflip


class LauncherTests(unittest.TestCase):
    def test_demo_flags_and_python_are_passed_without_changing_global_environment(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(routeflip.subprocess, "Popen") as spawn, patch.dict(os.environ, {"ELECTRON_RUN_AS_NODE": "1"}):
            routeflip.launch(["--demo", "--theme", "latte"])
            arguments = spawn.call_args.args[0]
            environment = spawn.call_args.kwargs["env"]
            self.assertIn("--demo", arguments)
            self.assertIn("--theme=latte", arguments)
            self.assertEqual(environment["ROUTEFLIP_PYTHON"], sys.executable)
            self.assertNotIn("ELECTRON_RUN_AS_NODE", environment)
            self.assertEqual(os.environ["ELECTRON_RUN_AS_NODE"], "1")

    def test_missing_desktop_runtime_does_not_start_or_modify_anything(self):
        with patch.object(Path, "is_file", return_value=False), patch.object(routeflip.subprocess, "Popen") as spawn:
            with self.assertRaises(RuntimeError):
                routeflip.launch([])
        spawn.assert_not_called()

    def test_old_entry_point_opens_only_current_desktop(self):
        import switch
        with patch.object(routeflip, "launch") as launch:
            switch.main(["--demo"])
        launch.assert_called_once_with(["--demo"])

    def test_retired_legacy_option_is_rejected_without_starting_anything(self):
        with patch.object(routeflip.subprocess, "Popen") as spawn, patch("sys.stderr"):
            with self.assertRaises(SystemExit) as exit:
                routeflip.launch(["--legacy"])
        self.assertEqual(exit.exception.code, 2)
        spawn.assert_not_called()

    def test_solid_background_option_is_forwarded(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(routeflip.subprocess, "Popen") as spawn:
            routeflip.launch(["--demo", "--solid"])
        self.assertIn("--solid", spawn.call_args.args[0])

    def test_restore_command_remains_backend_only(self):
        import switch
        with patch.object(switch, "uninstall") as restore, patch.object(routeflip, "launch") as launch, patch("builtins.print"):
            switch.main(["restore"])
        restore.assert_called_once_with()
        launch.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
