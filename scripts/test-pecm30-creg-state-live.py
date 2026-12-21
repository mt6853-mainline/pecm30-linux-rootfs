#!/usr/bin/env python3
"""Verify the read-only accessor does not access devices by default or trust unpinned helpers."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('creg_live_accessor', ROOT / 'scripts/pecm30-creg-state-live.py')
LIVE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(LIVE)


class LiveTests(unittest.TestCase):
    def test_default_does_not_access_hardware(self):
        with patch('sys.argv', ['live']), patch.object(LIVE, 'hardware') as hardware, patch('builtins.print'):
            LIVE.main()
            hardware.assert_not_called()

    def test_changed_helper_is_rejected_before_import(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            path = Path(directory) / 'untrusted.py'
            path.write_text('raise RuntimeError("must not execute")\n')
            with self.assertRaises(ValueError):
                LIVE.load('untrusted_live_helper', path, '0' * 64)


if __name__ == '__main__':
    unittest.main()
