#!/usr/bin/env python3
"""Require actual ordered recovery evidence and exactly one automatic MM-only restart."""

import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ereg_crash', ROOT / 'scripts/pecm30-ereg-lease-crash-once.py')
CRASH = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CRASH)
MESSAGES = [
    'native EREG feature gate REG_REPORT_MODE version 5',
    'native EREG advertised mask 0x3f selects mode 5',
    'native EREG initial mode 5 on network DLCI3',
    'native EREG orphan lease claimed; restoring verified original mode 0 before reapply',
    'native EREG original mode 0 restored on network DLCI3',
    'native EREG initial mode 0 on network DLCI3',
    'native EREG durable lease committed original 0 target 5 before setter',
    'native EREG lease requested original mode 0 target 5 on network DLCI3',
    'native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged',
]


class CrashTests(unittest.TestCase):
    def test_complete_actual_sequence_not_registration_alone(self):
        CRASH.native_recovery('\n'.join(MESSAGES))
        for index in range(len(MESSAGES)):
            with self.subTest(index=index), self.assertRaises(ValueError):
                CRASH.native_recovery('\n'.join(MESSAGES[:index] + MESSAGES[index + 1:]))
        with self.assertRaises(ValueError):
            CRASH.native_recovery('\n'.join(MESSAGES[::-1]))
        with self.assertRaises(ValueError):
            CRASH.native_recovery('\n'.join(MESSAGES) + '\nnative EREG policy operation failed: restore')

    def test_only_one_automatic_MM_change_is_accepted(self):
        before = {'invariants': {'owners': {'ModemManager': {'MainPID': CRASH.ORIGINAL_PID, 'NRestarts': '0'},
                                                  'mux': {'MainPID': '21362'}}, 'persistent_owner': {'generation': '2'}},
                  'parameters': {**{name: '10' for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes',
                                                           'svc_pm_noirq_count')}, 'at_tty_tx_sent_bytes': '100'}}
        after = copy.deepcopy(before)
        after['invariants']['owners']['ModemManager'] = {'MainPID': '70000', 'NRestarts': '1',
                                                        'ActiveState': 'active', 'SubState': 'running'}
        after['parameters']['at_tty_tx_sent_bytes'] = '200'
        self.assertEqual(CRASH.validate_after(before, after), '70000')
        for kind in ('restart', 'mux', 'generation', 'PM', 'TX'):
            changed = copy.deepcopy(after)
            if kind == 'restart':
                changed['invariants']['owners']['ModemManager']['NRestarts'] = '2'
            elif kind == 'mux':
                changed['invariants']['owners']['mux']['MainPID'] = '999'
            elif kind == 'generation':
                changed['invariants']['persistent_owner']['generation'] = '3'
            elif kind == 'PM':
                changed['parameters']['svc_pm_attempts'] = '11'
            else:
                changed['parameters']['at_tty_tx_sent_bytes'] = '100'
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                CRASH.validate_after(before, changed)

    def test_default_and_wrong_boot_do_not_initialize_hardware(self):
        with patch('sys.argv', ['crash']), patch.object(CRASH, 'run') as run, patch('builtins.print'):
            CRASH.main()
            run.assert_not_called()
        with patch('sys.argv', ['crash', '--execute']), patch.object(CRASH, 'run') as run:
            with self.assertRaises(SystemExit):
                CRASH.main()
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
