#!/usr/bin/env python3
"""Offline bounds and no-mutation checks for the stock-boot acceptance observer."""

import importlib.util
from pathlib import Path
import struct
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('stock_observer', ROOT /
    'artifacts/pecm30-radio-stock-profile-20261210/validate-stock-boot-once.py')
OBSERVER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(OBSERVER)


class ObserverTests(unittest.TestCase):
    def test_default_never_captures_hardware(self):
        with patch('sys.argv', ['observer']), patch.object(OBSERVER, 'capture') as capture, patch('builtins.print'):
            OBSERVER.main()
            capture.assert_not_called()

    def test_only_valid_ring_span_is_searched(self):
        raw = bytearray(0x180000)
        struct.pack_into('<8I', raw, 0, 0x504c5402, 24, 0, 24, 32, 0x100000, 0, 3)
        raw[32:35] = b'ok\n'
        raw[64:73] = b'length(0)'
        result, payload = OBSERVER.logger_decode(raw)
        self.assertEqual(payload, b'ok\n')
        self.assertEqual(result['CCISM_zero_length_errors'], [])
        struct.pack_into('<I', raw, 28, 42)
        result, payload = OBSERVER.logger_decode(raw)
        self.assertTrue(result['CCISM_zero_length_errors'])

    def test_ring_size_magic_and_cursor_bounds(self):
        with self.assertRaises(ValueError):
            OBSERVER.logger_decode(b'')
        raw = bytearray(0x180000)
        for header in ((0, 24, 0, 24, 32, 0x100000, 0, 0),
                       (0x504c5402, 24, 0, 24, 32, 0x100000, 0x100000, 0)):
            struct.pack_into('<8I', raw, 0, *header)
            with self.assertRaises(ValueError):
                OBSERVER.logger_decode(raw)


if __name__ == '__main__':
    unittest.main()
