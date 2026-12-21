#!/usr/bin/env python3
"""Exercise actual same-owner recovery ordering and every command failure without hardware."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


REPEAT = load('voltage_repeat', 'scripts/pecm30-md-voltage-repeat-once.py')
CORE, CONTINUE = REPEAT.load_tools()
FIXTURE = load('voltage_repeat_fixture', 'scripts/test-pecm30-md-recovery-once.py')


class RepeatTests(unittest.TestCase):
    def run_fake(self, hardware, directory, execute=True):
        with patch.object(REPEAT, 'preflight', side_effect=lambda core, device: device.preflight()):
            return REPEAT.run(CORE, hardware, execute, Path(directory))

    def test_default_and_wrong_boot_never_load_hardware(self):
        with patch('sys.argv', ['repeat']), patch.object(REPEAT, 'load_tools') as loader, patch('builtins.print'):
            REPEAT.main()
            loader.assert_not_called()
        with patch('sys.argv', ['repeat', '--execute']), patch.object(REPEAT, 'load_tools') as loader:
            with self.assertRaises(SystemExit):
                REPEAT.main()
            loader.assert_not_called()

    def test_actual_release_start_tail_is_shared_and_owner_is_not_reloaded(self):
        hardware = FIXTURE.FakeHardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result = self.run_fake(hardware, directory)
        self.assertEqual(result['state'], 'voltage-sync-same-owner-generation-2-registered-no-data')
        self.assertEqual(result['owner_instance'], REPEAT.INSTANCE)
        self.assertFalse(result['owner_reloaded'])
        self.assertEqual((hardware.release_writes, hardware.runtime_starts), (1, 1))
        self.assertEqual(hardware.phase, 'online2')
        self.assertLess(hardware.trace.index('rmmod:scp_pwr2'), hardware.trace.index('release'))
        self.assertLess(hardware.trace.index('release'), hardware.trace.index('runtime'))
        self.assertLess(hardware.trace.index('runtime'), hardware.trace.index('retire-after-new-HS2'))
        self.assertFalse(any('pecm30_md_resource_owner' in argument or 'pecm30-md-resource-owner.ko' in argument
                             for command in hardware.commands for argument in command))

    def test_each_command_failure_stops_without_replay(self):
        reference = FIXTURE.FakeHardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            self.run_fake(reference, directory)
        actions = list(dict.fromkeys(command[0] + ':' + command[1] for command in reference.commands if command[0] != 'dmesg'))
        for action in actions:
            hardware = FIXTURE.FakeHardware()
            hardware.failed_action = action
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.run_fake(hardware, directory)
                self.assertEqual(sum(item == action for item in hardware.trace), 1)
                self.assertLessEqual(hardware.release_writes, 1)
                self.assertLessEqual(hardware.runtime_starts, 1)

    def test_runtime_failure_keeps_marker_and_never_reloads_owner(self):
        hardware = FIXTURE.FakeHardware()
        hardware.fail_runtime = True
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, self.assertRaises(OSError):
            self.run_fake(hardware, directory)
        self.assertNotIn('retire-after-new-HS2', hardware.trace)
        self.assertEqual((hardware.release_writes, hardware.runtime_starts), (1, 1))

    def test_preflight_makes_no_changes(self):
        hardware = FIXTURE.FakeHardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result = self.run_fake(hardware, directory, execute=False)
        self.assertFalse(result['hardware_changed'])
        self.assertFalse(hardware.commands)


if __name__ == '__main__':
    unittest.main()
