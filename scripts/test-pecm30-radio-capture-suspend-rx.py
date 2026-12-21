#!/usr/bin/env python3
"""Check the new diagnostic cannot replay the old series or arm a sleep without its owner."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('capture_suspend', ROOT / 'scripts/pecm30-radio-capture-suspend-rx.py')
CAPTURE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CAPTURE)


class CaptureTests(unittest.TestCase):
    def test_default_and_missing_boot_never_access_backend(self):
        with patch('sys.argv', ['capture']), patch.object(CAPTURE, 'digest') as access, patch('builtins.print'):
            CAPTURE.main()
            access.assert_not_called()
        with patch('sys.argv', ['capture', '--execute']), patch.object(CAPTURE, 'digest') as access:
            with self.assertRaises(SystemExit):
                CAPTURE.main()
            access.assert_not_called()

    def test_wrong_boot_or_changed_predecessor_cannot_reach_sleep(self):
        with patch.object(CAPTURE, 'digest') as access:
            with self.assertRaises(ValueError):
                CAPTURE.run('wrong')
            access.assert_not_called()
        with patch.object(CAPTURE, 'digest', return_value='changed'):
            with self.assertRaisesRegex(ValueError, 'predecessor'):
                CAPTURE.run(CAPTURE.BOOT_ID)

    def test_real_shell_restoration_is_identical_to_the_tested_passive_capture(self):
        passive = (ROOT / 'scripts/pecm30-radio-capture-mux-rx.sh').read_text()
        active = (ROOT / 'scripts/pecm30-radio-capture-suspend-rx.sh').read_text()
        first, last = 'restore_trace()', '\ncase "${1:-}"'
        self.assertEqual(passive[passive.index(first):passive.index(last)], active[active.index(first):active.index(last)])
        self.assertIn('flock -n 9', active)
        self.assertIn('sleep-60s', (ROOT / 'scripts/pecm30-radio-capture-suspend-rx.py').read_text())


if __name__ == '__main__':
    unittest.main()
