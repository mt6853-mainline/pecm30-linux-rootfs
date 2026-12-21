#!/usr/bin/env python3
"""Check generation-specific mode guards and timer cleanup with the real accepted validator."""

from contextlib import contextmanager
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('voltage_modes', ROOT / 'scripts/pecm30-md-voltage-modes-once.py')
MODES = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(MODES)


@contextmanager
def fake_lock():
    yield


class ModeTests(unittest.TestCase):
    def hardware(self):
        hardware = MagicMock()
        hardware.lock = fake_lock
        hardware.owner.return_value = {'generation': '2'}
        return hardware

    def test_default_and_wrong_boot_never_import_hardware(self):
        with patch('sys.argv', ['modes']), patch.object(MODES, 'load') as loader, patch('builtins.print'):
            MODES.main()
            loader.assert_not_called()
        with patch('sys.argv', ['modes', '--execute']), patch.object(MODES, 'load') as loader:
            with self.assertRaises(SystemExit):
                MODES.main()
            loader.assert_not_called()

    def test_actual_accepted_source_is_frozen_and_configured_with_stricter_owner_guard(self):
        accepted = MODES.load('test_accepted_modes', ROOT / 'artifacts/pecm30-md-recovery-20261210/accepted-automatic-lte-source.py',
                              MODES.ACCEPTED_HASH)
        accepted.guard = MagicMock()
        original = accepted.guard
        core = MagicMock()
        core.digest.return_value = '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a'
        hardware = self.hardware()
        MODES.configure(core, hardware, accepted)
        accepted.guard()
        core.validate_owner.assert_called_once_with({'generation': '2'}, 'online2')
        original.assert_called_once_with()
        core.validate_owner.side_effect = ValueError('wrong generation')
        with self.assertRaises(ValueError):
            accepted.guard()
        self.assertEqual(original.call_count, 1)

    def test_timer_and_context_are_completed_only_after_restoration(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MODES, 'EVIDENCE', Path(directory) / 'modes'):
            core = MagicMock()
            acceptance = MagicMock()
            hardware = self.hardware()

            def complete():
                MODES.EVIDENCE.mkdir()
                (MODES.EVIDENCE / 'original-allowed-modes-restored').touch()

            acceptance.main.side_effect = complete
            with patch.object(MODES, 'configure'):
                result = MODES.run(core, hardware, acceptance)
            self.assertEqual(result['state'], 'same-owner-second-generation-MM-LTE-and-NR-roundtrip-verified')
            calls = acceptance.command.call_args_list
            self.assertEqual(calls[0].args[0][0], 'systemd-run')
            self.assertEqual(calls[-1].args[0][:2], ['systemctl', 'stop'])
            self.assertFalse(core.save.call_args.args[1]['automatic_kernel_boot_retested'])

    def test_restore_handler_does_not_repeat_mode_test(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MODES, 'EVIDENCE', Path(directory)):
            acceptance = MagicMock()
            with patch.object(MODES, 'configure'):
                MODES.run(MagicMock(), self.hardware(), acceptance, restore_only=True)
            acceptance.restore.assert_called_once_with()
            acceptance.main.assert_not_called()
            acceptance.command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
