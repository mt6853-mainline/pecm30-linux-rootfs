#!/usr/bin/env python3
"""Check passive entry and bounded normal MM shutdown before the reviewed hardware handoff."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ims_maintenance_test', ROOT / 'scripts/pecm30-ims-maintenance-reboot.py')
CONTROL = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CONTROL)


class MaintenanceTests(unittest.TestCase):
    def test_default_and_missing_identity_never_enter_hardware(self):
        with patch('sys.argv', ['maintenance']), patch.object(CONTROL, 'run') as action, patch('builtins.print'):
            CONTROL.main()
            action.assert_not_called()
        with patch('sys.argv', ['maintenance', '--execute']), patch.object(CONTROL, 'run') as action:
            with self.assertRaises(SystemExit):
                CONTROL.main()
            action.assert_not_called()

    def test_normal_stop_preserves_unknown_ims_ownership_and_never_forces_kill(self):
        for variant in ('success', 'still-live', 'missing-ereg', 'changed-intent', 'kill-policy-not-applied'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as temporary:
                root = Path(temporary)
                reference = {'MM': {'pid': 2147483647}, 'intents': {'configuration': 'unknown-configuration',
                                                                  'notification': 'unknown-notification-busy1'}}
                for key, name in (('configuration', 'pecm30-ims-control'), ('notification', 'pecm30-ims-notification')):
                    directory = root / 'run' / name
                    directory.mkdir(parents=True)
                    (directory / 'lease').write_text(reference['intents'][key])
                if variant == 'changed-intent':
                    (root / 'run/pecm30-ims-notification/lease').write_text('unexpected')
                evidence = root / 'evidence'
                evidence.mkdir()
                device = MagicMock()

                def command(arguments):
                    if arguments[0] == 'journalctl':
                        if '-n' in arguments:
                            return json.dumps({'__CURSOR': 'fresh-cursor'})
                        self.assertIn('--after-cursor=fresh-cursor', arguments)
                        return '' if variant == 'missing-ereg' else 'native EREG original mode 0 restored on network DLCI3'
                    if 'SendSIGKILL' in arguments:
                        return 'yes' if variant == 'kill-policy-not-applied' else 'no'
                    if 'MainPID' in arguments:
                        return '2147483647' if variant == 'still-live' else '0'
                    if 'LoadState' in arguments:
                        return 'masked'
                    return ''

                def fixture_path(*arguments):
                    path = Path(*arguments)
                    return root / path.relative_to('/') if path.is_absolute() and path.parts[1] == 'run' else path

                device.command.side_effect = command
                with patch.object(CONTROL, 'Path', side_effect=fixture_path), \
                        patch.object(CONTROL.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'fault retained')) as stopped:
                    if variant == 'success':
                        CONTROL.graceful_stop(device, reference, evidence)
                        device.quiescent.assert_called_once()
                        record = json.loads((evidence / 'normal-MM-stop.json').read_text())
                        self.assertFalse(record['IMS_quiet_proven'])
                        self.assertEqual(record['returncode'], 1)
                    else:
                        with self.assertRaises(ValueError):
                            CONTROL.graceful_stop(device, reference, evidence)
                        device.quiescent.assert_not_called()
                    if variant != 'kill-policy-not-applied':
                        stopped.assert_called_once_with(['systemctl', 'stop', 'ModemManager'],
                                                        capture_output=True, text=True, timeout=45)
                    else:
                        stopped.assert_not_called()
                self.assertTrue((root / 'run/pecm30-ims-control/lease').exists())
                self.assertTrue((root / 'run/pecm30-ims-notification/lease').exists())
                self.assertFalse(any('kill' in str(call.args).lower() for call in device.command.call_args_list
                                     if 'SendSIGKILL' not in str(call.args)))

    def test_no_kill_policy_is_loaded_before_mask_and_unknown_masks_are_not_removed(self):
        for variant in ('new', 'witnessed-pre-stop-failure', 'foreign-mask'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as temporary:
                root = Path(temporary)
                previous = root / 'previous'
                previous.mkdir()
                mask = root / 'run/systemd/system/ModemManager.service'
                dropin = mask.parent / 'ModemManager.service.d/98-ims-maintenance-no-kill.conf'
                dropin.parent.mkdir(parents=True)
                if variant != 'new':
                    mask.symlink_to('/dev/null')
                    dropin.write_text('[Service]\nSendSIGKILL=no\nTimeoutStopSec=35s\n')
                    (previous / 'failure.json').write_text(json.dumps({
                        'completed': ['maintenance-mask-MM'], 'reset_retried': False,
                        'error': 'foreign failure' if variant == 'foreign-mask' else
                                 'automatic SIGKILL must be disabled before the normal stop'}))
                device = MagicMock()
                device.command.side_effect = lambda args: 'loaded' if 'LoadState' in args else 'no'

                def fixture_path(*arguments):
                    path = Path(*arguments)
                    return root / path.relative_to('/') if path.is_absolute() and path.parts[1] == 'run' else path

                with patch.object(CONTROL, 'Path', side_effect=fixture_path):
                    if variant == 'foreign-mask':
                        with self.assertRaises(ValueError):
                            CONTROL.prepare_normal_stop(device, previous)
                        self.assertTrue(mask.is_symlink())
                        device.command.assert_not_called()
                    else:
                        CONTROL.prepare_normal_stop(device, previous)
                        self.assertFalse(mask.is_symlink())
                        self.assertIn('SendSIGKILL=no', dropin.read_text())

    def test_cold_resume_requires_recorded_graceful_exit_and_keeps_all_three_leases(self):
        for variant in ('valid', 'not-graceful', 'changed-ereg', 'changed-ims', 'live-MM'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as temporary:
                root = Path(temporary)
                previous, evidence = root / 'previous', root / 'evidence'
                previous.mkdir()
                evidence.mkdir()
                reference = {'MM': {'pid': 2147483647, 'starttime': 42},
                             'intents': {'configuration': 'CONTROL\nbinding\n', 'notification': 'NOTIFY\nbusy1\n'}}
                failure = {'completed': ['prepare-normal-stop-policy', 'maintenance-mask-MM'],
                           'error': 'fresh EREG restoration not witnessed; no hardware teardown', 'reset_retried': False}
                stopped = {'returncode': 0, 'IMS_quiet_proven': False,
                           'journal': 'shutdown complete; durable intent retained'}
                if variant == 'not-graceful':
                    stopped['returncode'] = 1
                (previous / 'failure.json').write_text(json.dumps(failure))
                (previous / 'normal-MM-stop.json').write_text(json.dumps(stopped))
                leases = {'pecm30-ereg': 'PECM30-EREG1\nbinding\n2147483647\n42\n0\n5\n',
                          'pecm30-ims-control': reference['intents']['configuration'],
                          'pecm30-ims-notification': reference['intents']['notification']}
                for name, contents in leases.items():
                    directory = root / 'run' / name
                    directory.mkdir(parents=True)
                    (directory / 'lease').write_text(contents)
                if variant.startswith('changed-'):
                    name = 'pecm30-ereg' if variant == 'changed-ereg' else 'pecm30-ims-notification'
                    (root / 'run' / name / 'lease').write_text('foreign')
                device = MagicMock()
                device.command.side_effect = lambda args: 'masked' if 'LoadState' in args else ('10' if variant == 'live-MM' else '0')

                def fixture_path(*arguments):
                    path = Path(*arguments)
                    return root / path.relative_to('/') if path.is_absolute() and path.parts[1] == 'run' else path

                with patch.object(CONTROL, 'Path', side_effect=fixture_path):
                    if variant == 'valid':
                        CONTROL.stopped_faulted_control(device, reference, evidence, previous)
                        device.quiescent.assert_called_once()
                        result = json.loads((evidence / 'retained-unknown-control.json').read_text())
                        self.assertFalse(result['IMS_quiet_proven'])
                        self.assertTrue(result['requires_physical_MD_off'])
                    else:
                        with self.assertRaises(ValueError):
                            CONTROL.stopped_faulted_control(device, reference, evidence, previous)
                        device.quiescent.assert_not_called()
                for name in leases:
                    self.assertTrue((root / 'run' / name / 'lease').is_file())

    def test_isolated_lk_off_never_starts_or_releases_an_owned_generation(self):
        unused = {'available': 'Y', 'generation': '0', 'released_generation': '0', 'stage': '0',
                  'clock_enables': '0', 'rail_enables': '0', 'pinned': 'N', 'client_ready': 'N',
                  'source_requests_on': '0', 'source_requests_off': '0', 'source_users': '0',
                  'source_pending': 'N', 'source_awake': 'N', 'fault_events': '0', 'last_error': '0',
                  'release_attempted': 'N', 'refcnt': '0'}
        for variant in ('valid', 'generation-acquired', 'off-unproved'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as temporary:
                device, source = MagicMock(), MagicMock()
                device.owner.return_value = unused | ({'generation': '1'} if variant == 'generation-acquired' else {})
                if variant == 'off-unproved':
                    source.verify_MD_off.side_effect = ValueError('off failed')
                actions = []

                def step(name, action):
                    actions.append(name)
                    action()

                if variant == 'valid':
                    CONTROL.isolate_lk_modem(device, source, step, Path(temporary))
                    self.assertEqual(actions, ['acquire-unused-owner-providers', 'power-off-LK-released-MD',
                                               'drop-isolated-power-off-client', 'drop-unused-owner-providers'])
                    self.assertIn('power_off_only=1', str(device.command.call_args_list))
                    self.assertNotIn('release_generation', str(device.command.call_args_list))
                else:
                    with self.assertRaises(ValueError):
                        CONTROL.isolate_lk_modem(device, source, step, Path(temporary))
                    self.assertEqual(len(actions), 1 if variant == 'generation-acquired' else 2)


if __name__ == '__main__':
    unittest.main()
