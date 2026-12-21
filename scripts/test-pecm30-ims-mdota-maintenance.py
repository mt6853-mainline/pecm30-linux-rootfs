#!/usr/bin/env python3
"""Offline boundaries for the new, non-replayed MDOTA maintenance window."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('mdota_maintenance', ROOT / 'scripts/pecm30-ims-mdota-maintenance.py')
CONTROL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROL)


class MaintenanceTests(unittest.TestCase):
    def test_default_never_loads_hardware_controller(self):
        with patch('sys.argv', ['maintenance']), patch.object(CONTROL, 'controller') as controller, patch('builtins.print'):
            CONTROL.main()
            controller.assert_not_called()

    def test_no_cross_phase_or_resume(self):
        for isolated, bundle in ((False, CONTROL.NEW_BUNDLE), (True, CONTROL.OLD_BUNDLE)):
            with self.subTest(isolated=isolated), patch.object(CONTROL, 'controller') as loader:
                with self.assertRaises(ValueError):
                    CONTROL.run('boot', bundle, isolated=isolated)
                loader.return_value.run.assert_not_called()

    def test_stop_requires_fresh_normal_exit_and_exact_retained_records(self):
        for variant in ('retained', 'restored', 'live', 'wrong-ereg', 'wrong-ims', 'no-stop-proof', 'no-kill-policy', 'bad-exit'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                root = Path(directory)
                evidence = root / 'evidence'
                evidence.mkdir()
                reference = {'MM': {'pid': 2147483647, 'starttime': 42},
                             'intents': {'configuration': 'CONTROL\nbinding\n', 'notification': 'NOTIFY\nbinding\n'}}
                for name, contents in (('pecm30-ims-control', reference['intents']['configuration']),
                                       ('pecm30-ims-notification', reference['intents']['notification']),
                                       ('pecm30-ereg', 'PECM30-EREG1\nbinding\n2147483647\n42\n0\n5\n')):
                    path = root / 'run' / name / 'lease'
                    path.parent.mkdir(parents=True)
                    path.write_text(contents)
                if variant == 'restored':
                    (root / 'run/pecm30-ereg/lease').unlink()
                if variant == 'wrong-ereg':
                    (root / 'run/pecm30-ereg/lease').write_text('foreign')
                if variant == 'wrong-ims':
                    (root / 'run/pecm30-ims-control/lease').write_text('foreign')
                journal = 'shutdown complete; durable intent retained'
                if variant == 'restored':
                    journal += '; native EREG original mode 0 restored on network DLCI3'
                if variant == 'no-stop-proof':
                    journal = 'durable intent retained'
                device = MagicMock()

                def command(arguments):
                    if arguments[0] == 'journalctl':
                        return json.dumps({'__CURSOR': 'new-cursor'}) if '-n' in arguments else journal
                    if 'SendSIGKILL' in arguments:
                        return 'yes' if variant == 'no-kill-policy' else 'no'
                    if 'MainPID' in arguments:
                        return '99' if variant == 'live' else '0'
                    if 'LoadState' in arguments:
                        return 'masked'
                    return ''

                def fixture_path(*arguments):
                    path = Path(*arguments)
                    return root / path.relative_to('/') if path.is_absolute() and path.parts[1] == 'run' else path

                device.command.side_effect = command
                with patch.object(CONTROL, 'Path', side_effect=fixture_path), patch.object(
                        CONTROL.subprocess, 'run', return_value=subprocess.CompletedProcess([], int(variant == 'bad-exit'), '', '')):
                    if variant in ('retained', 'restored'):
                        CONTROL.stop_control(device, reference, evidence)
                        device.quiescent.assert_called_once()
                        record = json.loads((evidence / 'retained-control-boundary.json').read_bytes())
                        self.assertFalse(record['IMS_quiet_proven'])
                    else:
                        with self.assertRaises(ValueError):
                            CONTROL.stop_control(device, reference, evidence)
                        device.quiescent.assert_not_called()
                self.assertTrue((root / 'run/pecm30-ims-control/lease').exists())
                self.assertTrue((root / 'run/pecm30-ims-notification/lease').exists())


if __name__ == '__main__':
    unittest.main()
