#!/usr/bin/env python3
"""Exercise restoration proof ordering and hardware-free MM-cycle entrypoints."""

import importlib.util
import json
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ereg_cycle_tests', ROOT / 'scripts/pecm30-ereg-mm-cycle-once.py')
CYCLE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CYCLE)


class CycleTests(unittest.TestCase):
    def test_transient_MM_observation_failure_waits_without_restarting_again(self):
        before = {'invariants': {'owners': {'ModemManager': {'MainPID': '54702'},
                                          'pecm30-gsm-mux': {'MainPID': '21362'}}, 'records': {'boot': 'same'}},
                  'parameters': {'svc_pm_attempts': '5'}}
        after = json.loads(json.dumps(before))
        after['invariants']['owners']['ModemManager']['MainPID'] = '12345'
        core, device, reader, factory = MagicMock(), MagicMock(), MagicMock(), MagicMock()

        @contextmanager
        def locked():
            yield

        device.lock = locked
        device.read.return_value = '0'
        reader.snapshot.side_effect = [before, subprocess.CalledProcessError(1, ['mmcli']), after]
        factory.hardware.return_value = core, device, MagicMock(), reader
        restored = ('native EREG lease requested original mode 0 target 5 on network DLCI3\n'
                    'native EREG original mode 0 restored on network DLCI3')
        renewed = '\n'.join(('native EREG feature gate REG_REPORT_MODE version 5',
                             'native EREG advertised mask 0x3f selects mode 5',
                             'native EREG lease requested original mode 0 target 5',
                             'native EREG policy readback mode 5'))
        device.command.side_effect = ['', restored, renewed]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(CYCLE, 'BASE', Path(directory)), patch.object(CYCLE, 'EVIDENCE', Path(directory) / 'cycle'), \
                patch.object(CYCLE, 'load', return_value=factory), patch.object(CYCLE.time, 'sleep') as sleep:
            modes = Path(directory) / ('LTE-NR-EREG-filter-v11-' + CYCLE.BOOT_ID)
            modes.mkdir()
            (modes / 'result.json').write_text(json.dumps({'LTE_MM_mode_and_registration_verified': True,
                'state': 'automatic-boot-MM-LTE-and-NR-roundtrip-verified'}))
            result = CYCLE.run(True)
        self.assertEqual(result['MM_after'], '12345')
        self.assertEqual(reader.snapshot.call_count, 3)
        sleep.assert_called_once_with(1)
        self.assertEqual(sum(call.args[0] == ['systemctl', 'restart', 'ModemManager'] for call in device.command.call_args_list), 1)

    def test_default_and_wrong_boot_are_hardware_free(self):
        result = json.loads(subprocess.check_output(['python3', str(CYCLE.__file__)], text=True))
        self.assertFalse(result['hardware_access'])
        result = subprocess.run(['python3', str(CYCLE.__file__), '--execute', '--expect-boot-id', 'wrong'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_latest_lease_needs_a_subsequent_native_restore(self):
        lease = 'native EREG lease requested original mode 0 target 5 on network DLCI3'
        restored = 'native EREG original mode 0 restored on network DLCI3'
        CYCLE.native_restore(lease + '\n' + restored)
        for journal in ('registered', lease, restored + '\n' + lease, lease + '\n' + restored + '\n' + lease):
            with self.subTest(journal=journal), self.assertRaises(ValueError):
                CYCLE.native_restore(journal)

    def test_only_MM_is_excluded_from_resource_continuity(self):
        before = {'invariants': {'owners': {'ModemManager': {'MainPID': '1'}, 'mux': {'MainPID': '2'}}, 'records': {'boot': 'same'}}}
        after = json.loads(json.dumps(before))
        after['invariants']['owners']['ModemManager']['MainPID'] = '3'
        self.assertEqual(CYCLE.invariant_without_MM(before), CYCLE.invariant_without_MM(after))
        after['invariants']['records']['boot'] = 'changed'
        self.assertNotEqual(CYCLE.invariant_without_MM(before), CYCLE.invariant_without_MM(after))


if __name__ == '__main__':
    unittest.main()
