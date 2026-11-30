"""Test Linux TCP table parsing and reboot listener restoration without rebooting."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / 'library/system_update_listeners.py'
SPEC = importlib.util.spec_from_file_location('listeners', MODULE_PATH)
listeners = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(listeners)

HEADER = '  sl  local_address rem_address st tx_queue rx_queue\n'
SSH = ('ipv4', '0.0.0.0', 22)
HTTP = ('ipv4', '127.0.0.1', 80)


class ListenerTests(unittest.TestCase):
    def test_ipv4_filters_connections_and_deduplicates_listeners(self):
        table = HEADER + (
            '0: 00000000:0016 00000000:0000 0A 0:0\n'
            '1: 0100007F:0050 00000000:0000 0A 0:0\n'
            '2: 0100007F:0050 00000000:0000 0A 0:0\n'
            '3: 0100007F:1234 0200007F:0016 01 0:0\n'
        )
        self.assertEqual(listeners.parse_table(table, 'ipv4', 'little'), {SSH, HTTP})

    def test_ipv6_wildcard_and_loopback(self):
        table = HEADER + (
            '0: 00000000000000000000000000000000:01BB 0:0 0A 0:0\n'
            '1: 00000000000000000000000001000000:1538 0:0 0A 0:0\n'
        )
        self.assertEqual(listeners.parse_table(table, 'ipv6', 'little'), {
            ('ipv6', '::', 443), ('ipv6', '::1', 5432),
        })

    def test_big_endian_address(self):
        self.assertEqual(listeners.parse_table(
            HEADER + '0: 7F000001:0050 0:0 0A 0:0\n', 'ipv4', 'big'), {HTTP})

    def test_malformed_listening_row_is_rejected(self):
        with self.assertRaises(ValueError):
            listeners.parse_table(HEADER + '0: bad:0016 0:0 0A\n', 'ipv4')

    def test_ipv6_disabled_and_excluded_ports(self):
        with patch.object(Path, 'read_text', side_effect=[
            HEADER + '0: 00000000:0016 0:0 0A\n', FileNotFoundError(),
        ]):
            self.assertEqual(listeners.snapshot({22}), set())

    def test_procfs_read_errors_are_not_silently_ignored(self):
        with patch.object(Path, 'read_text', side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                listeners.snapshot(set())

    def test_waits_for_delayed_service_and_allows_new_listeners(self):
        with patch.object(listeners, 'snapshot', side_effect=[{SSH}, {SSH, HTTP}]), \
                patch.object(listeners.time, 'monotonic', side_effect=[0, 0, 5]), \
                patch.object(listeners.time, 'sleep') as sleep:
            result = listeners.wait_for_listeners({SSH}, set(), 10)
            # The original baseline is already present; extra listeners are optional.
            self.assertTrue(result['restored'])
            sleep.assert_not_called()
        with patch.object(listeners, 'snapshot', side_effect=[{SSH}, {SSH, HTTP}]), \
                patch.object(listeners.time, 'monotonic', side_effect=[0, 0, 5]), \
                patch.object(listeners.time, 'sleep') as sleep:
            result = listeners.wait_for_listeners({HTTP}, set(), 10)
            self.assertTrue(result['restored'])
            self.assertEqual(result['additional'], listeners.endpoint_dicts({SSH}))
            sleep.assert_called_once_with(5)

    def test_timeout_reports_missing_and_added_endpoints(self):
        with patch.object(listeners, 'snapshot', return_value={SSH}), \
                patch.object(listeners.time, 'monotonic', side_effect=[0, 10]):
            result = listeners.wait_for_listeners({HTTP}, set(), 10)
        self.assertFalse(result['restored'])
        self.assertEqual(result['missing'], listeners.endpoint_dicts({HTTP}))
        self.assertEqual(result['additional'], listeners.endpoint_dicts({SSH}))

    def test_different_bind_address_does_not_satisfy_baseline(self):
        with patch.object(listeners, 'snapshot', return_value={('ipv4', '0.0.0.0', 80)}):
            result = listeners.wait_for_listeners({HTTP}, set(), 0)
        self.assertFalse(result['restored'])

    def test_excluded_baseline_port_does_not_block(self):
        with patch.object(listeners, 'snapshot', return_value=set()):
            result = listeners.wait_for_listeners({HTTP}, {80}, 0)
        self.assertTrue(result['restored'])

    def test_empty_baseline_still_records_new_listeners(self):
        with patch.object(listeners, 'snapshot', return_value={SSH}):
            result = listeners.wait_for_listeners(set(), set(), 0)
        self.assertTrue(result['restored'])
        self.assertEqual(result['additional'], listeners.endpoint_dicts({SSH}))


if __name__ == '__main__':
    unittest.main()
