#!/usr/bin/env python3
"""Check fixed-window SCP log bounds and the observer's hardware-free default."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('second_lease_observer', ROOT / 'artifacts/pecm30-md-recovery-20261210/observe-second-lease-once.py')
OBSERVER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(OBSERVER)


class ObserverTests(unittest.TestCase):
    def test_default_never_opens_hardware(self):
        with patch('sys.argv', ['observer']), patch.object(OBSERVER, 'capture') as capture, patch('builtins.print'):
            OBSERVER.main()
            capture.assert_not_called()

    def test_ring_copy_supports_wrap_and_does_not_change_metadata(self):
        mapping = bytearray(0x180000)
        mapping[32:36] = b'tail'
        mapping[32 + 0x100000 - 4:32 + 0x100000] = b'head'
        control = (0x504c5402, 24, 1, 24, 32, 0x100000, 0x100000 - 4, 4)
        original = bytes(mapping)
        self.assertEqual(OBSERVER.logger_payload(control, mapping), b'headtail')
        self.assertEqual(bytes(mapping), original)

    def test_invalid_control_and_empty_ring_are_rejected(self):
        mapping = bytes(0x180000)
        original = (0x504c5402, 24, 1, 24, 32, 0x100000, 0, 10)
        for index in range(8):
            changed = list(original)
            changed[index] = 0xffffffff
            with self.subTest(field=index), self.assertRaises(ValueError):
                OBSERVER.logger_payload(tuple(changed), mapping)
        with self.assertRaises(ValueError):
            OBSERVER.logger_payload((*original[:7], 0), mapping)
        with self.assertRaises(ValueError):
            OBSERVER.logger_payload(original, bytes(32))


if __name__ == '__main__':
    unittest.main()
