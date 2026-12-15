"""Offline tests for the explicitly opt-in live diagnostic."""
import struct
import unittest
from unittest.mock import Mock

import check_live


class DiagnosticTests(unittest.TestCase):
    def test_windows_get_option_uses_native_order(self):
        connection = Mock()
        connection.getsockopt.return_value = struct.pack("=I", 12)
        self.assertEqual(check_live.selected_interface(connection), 12)

    def test_duplicate_prefixes_are_not_complete_vpn_capture(self):
        routes = [{"DestinationPrefix": "0.0.0.0/1", "InterfaceIndex": 67}] * 2
        with self.assertRaises(RuntimeError):
            check_live.capture_interfaces(routes, 12)

    def test_capture_prefixes_must_share_a_non_bypass_interface(self):
        routes = [{"DestinationPrefix": "0.0.0.0/1", "InterfaceIndex": 67},
                  {"DestinationPrefix": "128.0.0.0/1", "InterfaceIndex": 68}]
        with self.assertRaises(RuntimeError):
            check_live.capture_interfaces(routes, 12)
        routes[1]["InterfaceIndex"] = 67
        self.assertEqual(check_live.capture_interfaces(routes, 12), {67})
        with self.assertRaises(RuntimeError):
            check_live.capture_interfaces(routes, 67)


if __name__ == "__main__":
    unittest.main(verbosity=2)
