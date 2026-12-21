#!/usr/bin/env python3
"""Run the real orderly stop/reset tests against the new owner-trial binding."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


WRAPPER = load('owner_handoff_wrapper', ROOT / 'artifacts/pecm30-md-owner-atf-20261210/controlled-handoff-once.py')
ACCEPTED = load('owner_handoff_tests', ROOT / 'scripts/test-pecm30-async-handoff.py')
ACCEPTED.CONTROL = WRAPPER.controller(ROOT / 'artifacts/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py')


class EntryTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_load_controller(self):
        with patch('sys.argv', ['handoff']), patch.object(WRAPPER, 'controller') as control, patch('builtins.print'):
            WRAPPER.main()
            control.assert_not_called()
        with patch('sys.argv', ['handoff', '--execute']), patch.object(WRAPPER, 'controller') as control:
            with self.assertRaises(SystemExit):
                WRAPPER.main()
            control.assert_not_called()

    def test_wrapper_holds_shared_power_lock_for_the_entire_accepted_controller(self):
        core, upgrade, radio = MagicMock(), MagicMock(), MagicMock()
        radio.identity.return_value = WRAPPER.BOOT_ID
        upgrade.load_radio.return_value = radio
        events = []
        upgrade.power_lock.return_value.__enter__.side_effect = lambda: events.append('lock')
        upgrade.power_lock.return_value.__exit__.side_effect = lambda *arguments: events.append('unlock')
        core.main.side_effect = lambda: events.append('accepted-stop-reset')
        with patch('sys.argv', ['handoff', '--preflight-only', '--expect-boot-id', WRAPPER.BOOT_ID]), \
                patch.object(WRAPPER, 'controller', return_value=core), \
                patch.object(WRAPPER, 'prepared', return_value=upgrade):
            WRAPPER.main()
        self.assertEqual(events, ['lock', 'accepted-stop-reset', 'unlock'])


if __name__ == '__main__':
    suite = unittest.TestSuite((unittest.defaultTestLoader.loadTestsFromModule(ACCEPTED),
                               unittest.defaultTestLoader.loadTestsFromTestCase(EntryTests)))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    raise SystemExit(not result.wasSuccessful())
