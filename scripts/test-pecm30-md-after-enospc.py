#!/usr/bin/env python3
"""Check that the post-ENOSPC continuation only attaches native MM, never restarts MD."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CONTINUE = load('after_enospc', 'scripts/pecm30-md-after-enospc.py')
FIXTURE = load('after_enospc_fixture', 'scripts/test-pecm30-md-voltage-sync-restore.py')
RESTORE = CONTINUE.load_original(ROOT / 'out/pecm30-md-voltage-sync-20261210/restore-tools/pecm30-md-voltage-sync-restore.py')
CORE = FIXTURE.CORE


def online_hardware():
    hardware = FIXTURE.Hardware()
    hardware.locked = True
    hardware.modules.clear()
    FIXTURE.start_runtime(CORE, hardware, None)
    hardware.locked = False
    hardware.trace.clear()
    return hardware


class ContinuationTests(unittest.TestCase):
    def run_fake(self, hardware, directory):
        def preflight(core, restore, device):
            CORE.validate_owner(device.owner(), 'online1')
            return {'owner': device.owner(), 'records': device.records()}

        with patch.object(CONTINUE, 'preflight', side_effect=preflight), \
                patch.object(RESTORE, 'retire_marker', side_effect=FIXTURE.retire_marker), \
                patch.object(RESTORE, 'wait_registered', side_effect=lambda core, device: device.modem()):
            return CONTINUE.run(CORE, RESTORE, hardware, True, Path(directory))

    def test_default_never_imports_device_tools(self):
        with patch('sys.argv', ['continuation']), patch.object(CONTINUE, 'load_original') as loader, patch('builtins.print'):
            CONTINUE.main()
            loader.assert_not_called()

    def test_continuation_never_restarts_MD_or_changes_generation(self):
        hardware = online_hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result = self.run_fake(hardware, directory)
            self.assertEqual(result['state'], 'new-owner-instance-registered-after-log-only-ENOSPC-without-MD-restart')
            self.assertEqual(hardware.trace, ['retire-after-HS2', 'insmod:n_gsm.ko', 'systemctl:unmask',
                                              'systemctl:start', 'systemctl:start'])
            for name in ('MD_restarted', 'SCP_reset', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed'):
                self.assertIs(result[name], False)
            self.assertEqual(hardware.status['generation'], '1')

    def test_each_failure_stops_without_replay_or_later_actions(self):
        reference = online_hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            self.run_fake(reference, directory)
        for action in dict.fromkeys(reference.trace):
            hardware = online_hardware()
            hardware.fail = action
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.run_fake(hardware, directory)
                self.assertEqual(hardware.trace, reference.trace[:reference.trace.index(action) + 1])

    def test_changed_owner_is_refused_before_native_actions(self):
        hardware = online_hardware()
        hardware.status['generation'] = '2'
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, self.assertRaises(ValueError):
            self.run_fake(hardware, directory)
        self.assertFalse(hardware.trace)


if __name__ == '__main__':
    unittest.main()
