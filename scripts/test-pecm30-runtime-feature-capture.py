#!/usr/bin/env python3
"""Test the fixed-window runtime decoder without opening device memory."""

import importlib.util
from pathlib import Path
import struct
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-radio-auto-recovery-20261210/capture-runtime-feature-once.py'
SPECIFICATION = importlib.util.spec_from_file_location('runtime_capture', SOURCE)
CAPTURE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CAPTURE)


def fixture():
    content = bytearray()
    for identifier in range(64):
        payload = bytes.fromhex('00d00b4000800000') if identifier == 14 else b''
        content.extend(struct.pack('<BBHI', identifier, 1, 0, len(payload)) + payload)
    return content + bytearray(CAPTURE.SIZE - len(content))


class RuntimeCaptureTests(unittest.TestCase):
    def test_default_never_opens_hardware(self):
        with patch('sys.argv', ['capture']), patch.object(CAPTURE, 'capture') as capture, patch('builtins.print'):
            CAPTURE.main()
            capture.assert_not_called()

    def test_explicitly_reports_unsupported_payload_instead_of_calling_it_supported(self):
        result = CAPTURE.decode(fixture())
        self.assertEqual(result['unsupported_with_payload'], [14])
        self.assertEqual(result['features'][14]['support_mask'], 1)
        self.assertEqual(result['features'][14]['data_len'], 8)
        self.assertEqual(len(result['features']), 64)

    def test_rejects_size_order_reserved_and_unbounded_lengths(self):
        for raw in (b'', fixture()[:-1], bytearray(CAPTURE.SIZE)):
            with self.assertRaises(ValueError):
                CAPTURE.decode(raw)
        for header in ((99, 1, 0, 0), (0, 1, 1, 0), (0, 1, 0, 65), (0, 1, 0, 3)):
            raw = fixture()
            struct.pack_into('<BBHI', raw, 0, *header)
            with self.assertRaises(ValueError):
                CAPTURE.decode(raw)


if __name__ == '__main__':
    unittest.main()
