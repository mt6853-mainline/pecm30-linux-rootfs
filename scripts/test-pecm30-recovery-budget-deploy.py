#!/usr/bin/env python3
"""Test the actual PM7 plugin-only delta, native restoration gates and separately owned rollback mask."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


DEPLOY = load('actual_PM7_budget_deploy_test', ROOT / 'scripts/upgrade-pecm30-recovery-budget.py')
BUILD = load('actual_PM7_budget_package_test', ROOT / 'scripts/build-pecm30-recovery-budget-package.py')
STATE = load('actual_PM7_budget_state_test', ROOT / 'scripts/pecm30-budget-plugin-state.py')
VALIDATION = load('actual_PM7_budget_modes_test', ROOT / 'scripts/build-pecm30-budget-validation.py')


class DeployTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['deploy']), patch.object(DEPLOY, 'run') as run, patch('builtins.print'):
            DEPLOY.main()
            run.assert_not_called()
        with patch('sys.argv', ['deploy', '--execute']), patch.object(DEPLOY, 'run') as run:
            with self.assertRaises(SystemExit):
                DEPLOY.main()
            run.assert_not_called()

    def test_only_actual_plugin_and_budget_metadata_change(self):
        original = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        candidate = copy.deepcopy(original)
        candidate.update(DEPLOY.PROFILE)
        candidate['installed_files'][str(DEPLOY.TARGET)] = DEPLOY.PLUGIN_HASH
        DEPLOY.validate_delta(original, candidate)
        for name in ('files', 'serial', 'CS_registration_notifications'):
            invalid = copy.deepcopy(candidate)
            invalid[name] = {}
            with self.subTest(name=name), self.assertRaises(ValueError):
                DEPLOY.validate_delta(original, invalid)

    def test_actual_full_package_uses_unchanged_assets_and_frozen_helpers(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            package = Path(directory) / 'package'
            result = BUILD.build(package)
            self.assertEqual(result['plugin_sha256'], DEPLOY.PLUGIN_HASH)
            self.assertEqual(BUILD.digest(package / 'accepted-bundle.json'), DEPLOY.OLD_HASH)
            original = json.loads((package / 'accepted-bundle.json').read_text())
            candidate = json.loads((package / 'bundle/bundle.json').read_text())
            DEPLOY.validate_delta(original, candidate)
            for name, expected in original['files'].items():
                self.assertEqual(BUILD.digest(package / 'bundle' / name), expected)

    def test_rollback_uses_owned_entrypoint_and_sufficient_independent_timer(self):
        original = ['systemd-run', '--unit=pecm30-plugin-update-rollback-86fddef6', '--on-active=240s',
                    '--timer-property=AccuracySec=1s', '/usr/bin/python3',
                    str(DEPLOY.SOURCE / 'upgrade-pecm30-radio-plugin.py'), '--rollback', '--expect-boot-id', DEPLOY.BOOT_ID]
        converted = DEPLOY.convert(original)
        self.assertIn('--unit=' + DEPLOY.TIMER, converted)
        self.assertIn('--on-active=420s', converted)
        self.assertIn(str(DEPLOY.SOURCE / 'upgrade-pecm30-recovery-budget.py'), converted)
        self.assertNotIn(str(DEPLOY.SOURCE / 'upgrade-pecm30-radio-plugin.py'), converted)

    def test_MUX_hardware_PM_and_source_history_remain_bound_while_MM_is_replaced(self):
        before = {'invariants': {'owners': {'ModemManager': ['2896', '4297'], 'pecm30-gsm-mux': ['2867', '4212']},
                                'modules': {'owner': 43663}, 'records': {'kernel': 'original'}, 'resources': {'generation': '1'}},
                  'parameters': {'svc_pm_attempts': '7'}, 'stats': {'success': '7', 'fail': '0'},
                  'source': {'owner': {'source_requests_on': '16234'}}}
        current = {'invariants': copy.deepcopy(before['invariants']), 'PM': {'svc_pm_attempts': '7'},
                   'stats': dict(before['stats']), 'source': {'owner': {'source_requests_on': '16260'}}}
        del current['invariants']['owners']['ModemManager']
        DEPLOY.unchanged(before, current)
        for section, name, value in (('stats', 'success', '8'), ('PM', 'svc_pm_attempts', '0'),
                                      ('invariants', 'modules', {'owner': 1}), ('invariants', 'resources', {'generation': '2'})):
            invalid = copy.deepcopy(current)
            invalid[section][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                DEPLOY.unchanged(before, invalid)
        current['source']['owner']['source_requests_on'] = '0'
        with self.assertRaises(ValueError):
            DEPLOY.unchanged(before, current)

    def test_missing_MM_is_not_proof_of_native_restoration(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            command = MagicMock(return_value='0')
            with patch.object(DEPLOY, 'EVIDENCE', directory), patch.object(DEPLOY, 'LEASE', directory / 'lease'):
                with self.assertRaisesRegex(ValueError, 'not proof'):
                    DEPLOY.require_no_live_lease(command)
                (directory / 'MM-stop-restoration-2896.json').write_text(json.dumps(
                    {'lease_requested': True, 'native_original_mode_restored': True}))
                DEPLOY.require_no_live_lease(command)
                (directory / 'lease').write_text('still owned')
                with self.assertRaises(ValueError):
                    DEPLOY.require_no_live_lease(command)

    def test_original_and_rollback_mask_generations_are_not_confused(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            with patch.object(DEPLOY, 'EVIDENCE', directory):
                original = DEPLOY.mask_record()
                (directory / 'rollback-attempt').mkdir()
                rollback = DEPLOY.mask_record()
                self.assertNotEqual(original, rollback)
                self.assertEqual(original.name, 'mask-ownership-initial.json')
                self.assertEqual(rollback.name, 'mask-ownership-rollback.json')

    def test_actual_deployment_restored_old_EREG_before_new_native_owner_and_did_not_reset_MD(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-budget-deploy-v1.tar.gz'
        self.assertEqual(BUILD.digest(path), 'e1505b938c235e80530d4cc25920790f23a66ccdc58e2a2b27f3145450bfe07a')
        prefix = 'var/lib/pecm30-recovery-budget-20261210/deploy-v1/'
        evidence = prefix + 'upgrade-' + DEPLOY.BOOT_ID + '/'
        with tarfile.open(path) as archive:
            for name, expected in STATE.RECORDS.items():
                pathname = prefix + name if name in ('baseline-PM7.json', 'accepted-bundle.json', 'bundle/bundle.json') else evidence + name
                self.assertEqual(STATE.hashlib.sha256(archive.extractfile(pathname).read()).hexdigest(), expected)
            owner = json.load(archive.extractfile(evidence + 'new-native-owner.json'))
            self.assertEqual((owner['MM_PID'], owner['starttime'], owner['plugin_inode']), ('30291', '579166', 526767))
            restored = json.load(archive.extractfile(evidence + 'MM-stop-restoration-2896.json'))
            self.assertTrue(restored['native_original_mode_restored'])
            result = json.load(archive.extractfile(evidence + 'result.json'))
            self.assertFalse(result['reset_sent'])
            self.assertFalse(result['MUX_stopped'])
            self.assertFalse(result['data_enabled'])
            self.assertEqual(owner['native']['stats']['success'], '7')

    def test_new_LTE_controller_binds_actual_new_MM_PM7_and_separate_evidence(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            package = Path(directory) / 'validation'
            VALIDATION.build(package)
            control = load('budget_modes_generated_test', package / 'LTE-tools-v1/pecm30-fallback-lte-once.py')
            self.assertEqual(control.OWNERS['ModemManager'], ('30291', '0'))
            self.assertEqual(control.GENERATION, 1)
            self.assertEqual(control.SOURCE_ENABLED, '1')
            self.assertIn('LTE-budget-plugin-v1', str(control.EVIDENCE))
            self.assertIn("'svc_pm_attempts': '7'", (package / 'LTE-tools-v1/pecm30-fallback-lte-once.py').read_text())
            self.assertEqual(control.FACTORY_HASH, VALIDATION.digest(ROOT / 'scripts/pecm30-budget-plugin-state.py'))

    def test_observer_default_and_wrong_boot_never_access_live_hardware(self):
        with patch('sys.argv', ['state']), patch.object(STATE, 'hardware') as hardware, patch('builtins.print'):
            STATE.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute']), patch.object(STATE, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                STATE.main()
            hardware.assert_not_called()

    def test_actual_new_plugin_LTE_and_automatic_NR_roundtrip_preserves_PM7_and_native_owners(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-budget-LTE-v1.tar.gz'
        self.assertEqual(BUILD.digest(path), 'e858558a1439a4b682441a86f3d8670a4380b6524143d214e14b0426da76127b')
        prefix = 'var/lib/pecm30-recovery-budget-20261210/LTE-budget-plugin-v1-' + DEPLOY.BOOT_ID + '/'
        with tarfile.open(path) as archive:
            before = json.load(archive.extractfile(prefix + 'generation1-before.json'))
            after = json.load(archive.extractfile(prefix + 'generation1-after.json'))
            self.assertEqual(before['owners'], after['owners'])
            self.assertEqual(before['owners']['ModemManager']['MainPID'], '30291')
            self.assertEqual(before['records'], after['records'])
            self.assertEqual(before['stats'], after['stats'])
            self.assertEqual(after['stats']['success'], '7')
            self.assertEqual(after['parameters']['svc_pm_noirq_count'], '6')
            self.assertEqual(after['plugin_sha256'], DEPLOY.PLUGIN_HASH)
            for name in ('source_requests_on', 'source_requests_off'):
                self.assertGreater(int(after['owner'][name]), int(before['owner'][name]))
            for filename, technology, modes in (('lte-modem.json', 'lte', 'allowed: 4g; preferred: none'),
                                                ('restored-modem.json', '5gnr', 'allowed: 2g, 3g, 4g, 5g; preferred: none')):
                modem = json.load(archive.extractfile(prefix + 'registration/' + filename))
                self.assertIn(technology, modem['generic']['access-technologies'])
                self.assertEqual(modem['generic']['current-modes'], modes)
                self.assertEqual(modem['3gpp']['registration-state'], 'home')
                self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
                self.assertEqual(modem['generic']['signal-quality']['recent'], 'yes')
                self.assertGreater(int(modem['generic']['signal-quality']['value']), 0)
            result = json.load(archive.extractfile(prefix + 'generation1-result.json'))
            self.assertFalse(result['owner_reloaded'])
            self.assertFalse(result['data_enabled'])
            self.assertFalse(result['SMS_sent'])
            self.assertFalse(result['calls_placed'])


if __name__ == '__main__':
    unittest.main()
