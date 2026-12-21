#!/usr/bin/env python3
"""Test exact baseline and process guards plus the independent MM mode-restore timer."""

import importlib.util
import json
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('creg_mode_test', ROOT / 'scripts/pecm30-creg-baseline-modes-once.py')
MODES = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(MODES)


class ModeTests(unittest.TestCase):
    def test_actual_frozen_controller_arms_the_new_wrapper_not_the_obsolete_callback(self):
        frozen = MODES.load('creg_frozen_timer_test', ROOT / 'scripts/pecm30-md-voltage-modes-once.py', MODES.MODES_HASH)
        core, hardware, acceptance = MagicMock(), MagicMock(), MagicMock()
        core.digest.return_value = MODES.MANIFEST_HASH
        hardware.command.side_effect = ['40203', '21362']
        hardware.read.side_effect = ['5', '5', '4', '0', '0', '0']

        @contextmanager
        def locked():
            yield

        hardware.lock = locked
        original_command = acceptance.command
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(MODES, 'EVIDENCE', Path(directory) / 'modes'):
            frozen.configure, frozen.EVIDENCE = MODES.configure, MODES.EVIDENCE

            def complete():
                MODES.EVIDENCE.mkdir()
                (MODES.EVIDENCE / 'original-allowed-modes-restored').touch()

            acceptance.main.side_effect = complete
            frozen.run(core, hardware, acceptance)
            timer = original_command.call_args_list[0].args[0]
            self.assertIn(str(ROOT / 'scripts/pecm30-creg-baseline-modes-once.py'), timer)
            self.assertNotIn(str(ROOT / 'scripts/pecm30-md-voltage-modes-once.py'), timer)
            self.assertIn('--unit=pecm30-creg-baseline-modes-restore-5521dcea', timer)

    def test_hardware_free_default_and_wrong_boot(self):
        result = json.loads(subprocess.check_output(['python3', str(MODES.__file__)], text=True))
        self.assertFalse(result['hardware_access'])
        result = subprocess.run(['python3', str(MODES.__file__), '--execute', '--expect-boot-id', 'wrong'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_exact_baseline_guards_and_timer_names(self):
        core, hardware, acceptance = MagicMock(), MagicMock(), MagicMock()
        core.digest.return_value = MODES.MANIFEST_HASH
        hardware.command.side_effect = ['40203', '21362']
        hardware.read.side_effect = ['5', '5', '4', '0', '0', '0']
        original_guard, original_command = acceptance.guard, acceptance.command
        MODES.configure(core, hardware, acceptance)
        acceptance.guard()
        original_guard.assert_called_once_with()
        acceptance.command(['systemctl', 'stop', 'pecm30-voltage-modes-restore-5521dcea.timer'])
        original_command.assert_called_once_with(['systemctl', 'stop', 'pecm30-creg-baseline-modes-restore-5521dcea.timer'])
        acceptance.command(['systemd-run', str(MODES.SOURCE / 'pecm30-md-voltage-modes-once.py'), '--restore'])
        original_command.assert_called_with(['systemd-run', str(MODES.SOURCE / 'pecm30-creg-baseline-modes-once.py'), '--restore'])
        core.digest.return_value = 'changed'
        with self.assertRaises(ValueError):
            acceptance.guard()
        self.assertEqual(original_guard.call_count, 1)


if __name__ == '__main__':
    unittest.main()
