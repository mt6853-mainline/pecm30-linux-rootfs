#!/usr/bin/env python3
"""Exercise the frozen mode controller with exact post-crash guards and a new restoration callback."""

from contextlib import contextmanager
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ereg_lease_modes', ROOT / 'scripts/pecm30-ereg-lease-modes-once.py')
MODES = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(MODES)


class ModeTests(unittest.TestCase):
    def test_frozen_controller_retains_exact_restart_count_and_new_timer_callback(self):
        frozen = MODES.load('ereg_lease_frozen_modes', ROOT / 'scripts/pecm30-md-voltage-modes-once.py', MODES.MODES_HASH)
        core, device, acceptance = MagicMock(), MagicMock(), MagicMock()
        core.digest.return_value = MODES.MANIFEST_HASH
        device.command.side_effect = lambda arguments: {('ModemManager', 'MainPID'): '68345',
            ('ModemManager', 'NRestarts'): '1', ('pecm30-gsm-mux', 'MainPID'): '21362',
            ('pecm30-gsm-mux', 'NRestarts'): '0'}[(arguments[2], arguments[4])]
        device.read.side_effect = lambda path: {'svc_pm_attempts': '10', 'svc_pm_resumes': '10',
            'svc_pm_noirq_count': '8', 'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_rx_dump': '0'}[path.name]
        core.PARAMETERS = Path('/parameters')

        @contextmanager
        def locked():
            yield

        device.lock = locked
        command = acceptance.command
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MODES, 'EVIDENCE', Path(directory) / 'modes'):
            frozen.configure, frozen.EVIDENCE = MODES.configure, MODES.EVIDENCE

            def complete():
                MODES.EVIDENCE.mkdir()
                (MODES.EVIDENCE / 'original-allowed-modes-restored').touch()

            acceptance.main.side_effect = complete
            frozen.run(core, device, acceptance)
            timer = command.call_args_list[0].args[0]
            self.assertIn('--unit=pecm30-ereg-lease-modes-restore-5521dcea', timer)
            self.assertIn(str(ROOT / 'scripts/pecm30-ereg-lease-modes-once.py'), timer)
            self.assertNotIn(str(ROOT / 'scripts/pecm30-md-voltage-modes-once.py'), timer)
        device.command.side_effect = lambda arguments: '0'
        with self.assertRaises(ValueError):
            acceptance.guard()

    def test_default_and_wrong_boot_never_initialize_hardware(self):
        with patch('sys.argv', ['modes']), patch.object(MODES, 'load') as load, patch('builtins.print'):
            MODES.main()
            load.assert_not_called()
        with patch('sys.argv', ['modes', '--execute']), patch.object(MODES, 'load') as load:
            with self.assertRaises(SystemExit):
                MODES.main()
            load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
