#!/usr/bin/env python3
"""Check exact generation-4 LTE guards, one-shot restoration and actual frozen registration checks."""

from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('fallback_lte', ROOT / 'scripts/pecm30-fallback-lte-once.py')
LTE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(LTE)


class FallbackLTETests(unittest.TestCase):
    def accepted(self):
        return LTE.load('actual_fallback_LTE_validator',
                        ROOT / 'artifacts/pecm30-md-recovery-20261210/accepted-automatic-lte-source.py', LTE.ACCEPTED_HASH)

    def device(self):
        device = MagicMock()
        device.lock.return_value = nullcontext()
        device.command.side_effect = lambda arguments: {
            'MainPID': LTE.OWNERS[arguments[2]][0], 'NRestarts': '0', 'ActiveState': 'active'}[arguments[4]]
        device.read.side_effect = lambda path: '4' if path.name == 'resource_generation' else '0'
        return device

    def test_default_and_wrong_boot_never_load_hardware(self):
        with patch('sys.argv', ['LTE']), patch.object(LTE, 'load') as loader, patch('builtins.print'):
            LTE.main()
            loader.assert_not_called()
        for action in ('--execute', '--restore', '--preflight-only'):
            with self.subTest(action=action), patch('sys.argv', ['LTE', action]), patch.object(LTE, 'load') as loader:
                with self.assertRaises(SystemExit):
                    LTE.main()
                loader.assert_not_called()

    def test_current_guard_keeps_original_guard_and_rejects_changed_processes(self):
        device, reader = self.device(), MagicMock()
        acceptance = SimpleNamespace(guard=MagicMock(), restore=MagicMock())
        original_guard = acceptance.guard
        LTE.configure(device, reader, acceptance)
        acceptance.guard()
        reader.guard.assert_called_once_with()
        original_guard.assert_called_once_with()
        device.command.return_value = 'wrong'
        device.command.side_effect = None
        with self.assertRaisesRegex(ValueError, 'process identity'):
            acceptance.guard()
        self.assertEqual(original_guard.call_count, 1)

    def test_wrong_generation_source_or_PM_are_rejected(self):
        for field, value in (('resource_generation', '2'), ('md_src_lock_en', '1'), ('svc_pm_attempts', '1'),
                             ('svc_pm_noirq_count', '14'), ('md_src_error', '-110'), ('at_rx_dump', '4')):
            with self.subTest(field=field):
                device = self.device()
                device.read.side_effect = lambda path: value if path.name == field else ('4' if path.name == 'resource_generation' else '0')
                acceptance = SimpleNamespace(guard=MagicMock(), restore=MagicMock())
                LTE.configure(device, MagicMock(), acceptance)
                with self.assertRaises(ValueError):
                    acceptance.guard()

    def test_original_restore_is_never_replayed_after_uncertain_or_complete_attempt(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(LTE, 'EVIDENCE', Path(directory)):
            acceptance = SimpleNamespace(guard=MagicMock(), restore=MagicMock())
            original_restore = acceptance.restore
            LTE.configure(self.device(), MagicMock(), acceptance)
            acceptance.EVIDENCE.mkdir()
            acceptance.restore()
            original_restore.assert_called_once_with()
            (acceptance.EVIDENCE / 'restore-started').touch()
            with self.assertRaisesRegex(ValueError, 'uncertain'):
                acceptance.restore()
            (acceptance.EVIDENCE / 'original-allowed-modes-restored').touch()
            acceptance.restore()
            original_restore.assert_called_once_with()

    def test_frozen_validator_still_requires_actual_LTE_home_attached_and_positive_signal(self):
        acceptance = self.accepted()
        before = {'generic': {'state': 'registered', 'access-technologies': ['lte'],
                             'current-modes': 'allowed: 4g; preferred: none',
                             'signal-quality': {'recent': 'yes', 'value': '80'}},
                  '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}}
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            acceptance.EVIDENCE = Path(directory)
            acceptance.snapshot = lambda: before
            self.assertEqual(acceptance.wait_mode('lte', '4g', 1), before)
            for section, field, value in (('generic', 'access-technologies', ['5gnr']), ('generic', 'state', 'searching'),
                                          ('3gpp', 'registration-state', 'searching'), ('3gpp', 'packet-service-state', 'detached'),
                                          ('generic', 'signal-quality', {'recent': 'yes', 'value': '0'})):
                changed = json.loads(json.dumps(before))
                changed[section][field] = value
                acceptance.snapshot = lambda: changed
                with self.subTest(field=field), patch.object(acceptance.time, 'monotonic', side_effect=[0, 0, 2]), \
                        patch.object(acceptance.time, 'sleep'), self.assertRaises(TimeoutError):
                    acceptance.wait_mode('lte', '4g', 1)

    def test_preflight_has_no_commands_or_evidence_writes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(LTE, 'EVIDENCE', Path(directory) / 'unused'), \
                patch.object(LTE, 'configure'):
            core, device, reader, acceptance = (MagicMock() for _ in range(4))
            device.lock.return_value = nullcontext()
            result = LTE.run(core, device, reader, acceptance)
            self.assertFalse(result['hardware_changed'])
            self.assertFalse(LTE.EVIDENCE.exists())
            acceptance.command.assert_not_called()
            core.save.assert_not_called()

    def test_completed_campaign_keeps_history_and_stops_independent_restore_timer(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(LTE, 'EVIDENCE', Path(directory) / 'once'), \
                patch.object(LTE, 'configure'):
            core, device, reader, acceptance = (MagicMock() for _ in range(4))
            device.lock.return_value = nullcontext()
            reader.snapshot.return_value = {name: {} for name in ('owner', 'owners', 'stats', 'records')}
            def complete():
                (LTE.EVIDENCE / 'registration').mkdir()
                (LTE.EVIDENCE / 'registration/original-allowed-modes-restored').touch()

            acceptance.main.side_effect = complete
            result = LTE.run(core, device, reader, acceptance, execute=True)
            self.assertEqual(result['generation'], 4)
            self.assertFalse(result['data_enabled'])
            self.assertEqual(acceptance.command.call_args_list[0].args[0][0], 'systemd-run')
            self.assertEqual(acceptance.command.call_args_list[-1].args[0], ['systemctl', 'stop', LTE.TIMER + '.timer'])

    def test_restore_callback_does_not_start_new_LTE_campaign(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(LTE, 'EVIDENCE', Path(directory)), \
                patch.object(LTE, 'configure'):
            core, device, reader, acceptance = (MagicMock() for _ in range(4))
            device.lock.return_value = nullcontext()
            LTE.run(core, device, reader, acceptance, restore_only=True)
            acceptance.restore.assert_called_once_with()
            acceptance.main.assert_not_called()
            reader.snapshot.assert_not_called()

    def test_real_frozen_main_uses_its_own_evidence_directory_and_restores_modes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(LTE, 'EVIDENCE', Path(directory) / 'once'), \
                patch.object(LTE, 'configure'):
            acceptance = self.accepted()
            acceptance.EVIDENCE = LTE.EVIDENCE / 'registration'
            acceptance.guard = MagicMock()
            acceptance.command = MagicMock(return_value='success')
            generic = {'state': 'registered', 'bearers': [], 'signal-quality': {'recent': 'yes', 'value': '84'}}
            network = {'registration-state': 'home', 'packet-service-state': 'attached'}
            NR = {'generic': {**generic, 'access-technologies': ['5gnr'],
                              'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none'}, '3gpp': network}
            actual_LTE = {'generic': {**generic, 'access-technologies': ['lte'],
                                      'current-modes': 'allowed: 4g; preferred: none'}, '3gpp': network}
            acceptance.snapshot = MagicMock(side_effect=[NR, actual_LTE, NR])
            core, device, reader = (MagicMock() for _ in range(3))
            device.lock.return_value = nullcontext()
            reader.snapshot.return_value = {name: {} for name in ('owner', 'owners', 'stats', 'records')}
            LTE.run(core, device, reader, acceptance, execute=True)
            self.assertTrue((acceptance.EVIDENCE / 'original-allowed-modes-restored').exists())
            self.assertEqual(json.loads((acceptance.EVIDENCE / 'lte-modem.json').read_text()), actual_LTE)


if __name__ == '__main__':
    unittest.main()
