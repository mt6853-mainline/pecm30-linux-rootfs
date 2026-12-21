#!/usr/bin/env python3
"""Check the exact source-only package, actual rename-exchange and protected no-hardware rollback."""

from contextlib import ExitStack, nullcontext
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


TRANSACTION = load('source_startup_transaction_test', ROOT / 'scripts/pecm30-source-startup-transaction.py')
BUILD = load('source_startup_transaction_build_test', ROOT / 'scripts/build-pecm30-source-startup.py')
EXCHANGE = load('source_startup_actual_exchange_test', ROOT / 'scripts/upgrade-pecm30-radio-boundaries.py')


class TransactionTests(unittest.TestCase):
    def test_default_and_wrong_boot_never_import_hardware_or_write_assets(self):
        with patch('sys.argv', ['transaction']), patch.object(TRANSACTION, 'assets') as assets, patch('builtins.print'):
            TRANSACTION.main()
            assets.assert_not_called()
        for action in ('--execute', '--preflight-only', '--rollback', '--observe'):
            with self.subTest(action=action), patch('sys.argv', ['transaction', action]), patch.object(TRANSACTION, 'assets') as assets:
                with self.assertRaises(SystemExit):
                    TRANSACTION.main()
                assets.assert_not_called()

    def test_actual_complete_package_has_no_extra_or_unpinned_installer_dependency(self):
        actual_load = TRANSACTION.load

        def offline_load(name, path, expected):
            module = actual_load(name, path, expected)
            if name in ('source_boot_accepted_radio', 'source_boot_candidate_radio'):
                module.protected = MagicMock()
                module.identity = lambda: TRANSACTION.BOOT_ID
            return module

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            shutil.copytree(ROOT / 'out/pecm30-source-startup-20261210/staging-v3', candidate)
            with patch.object(TRANSACTION, 'SOURCE', candidate), patch.object(TRANSACTION, 'load', side_effect=offline_load), \
                    patch.object(TRANSACTION.os, 'uname', return_value=SimpleNamespace(release='7.3.0-00055-g3eb8974ab7f6-dirty')):
                old, new, exchange, policy = TRANSACTION.assets()
                self.assertEqual(new.identity(), TRANSACTION.BOOT_ID)
                self.assertEqual(policy.POLICY, 'ccif-publication-managed-v1')
                self.assertEqual(TRANSACTION.digest(candidate / 'bundle/bundle.json'), TRANSACTION.NEW_HASH)
                with (candidate / 'SHA256SUMS').open('a') as output:
                    output.write('bad  unexpected-file\n')
                with self.assertRaisesRegex(ValueError, 'inventory'):
                    TRANSACTION.assets()

    def test_continuity_never_excludes_faults_incarnations_PIDs_or_PM_history(self):
        before = {'native': {'owner': {'generation': '5', 'fault_events': '0'}, 'MM': {'pid': 185272, 'start': 1},
                             'modules': {'MD_inode': 4}, 'PM': {'attempts': 5}, 'stats': {'success': 22}},
                  'source': {'owner': {'source_requests_on': '8872'}}}
        after = copy.deepcopy(before)
        after['source']['owner']['source_requests_on'] = '9000'
        TRANSACTION.require_continuity(after, before)
        for section, field, value in (('owner', 'fault_events', '1'), ('owner', 'generation', '6'),
                                       ('MM', 'pid', 200000), ('MM', 'start', 2), ('modules', 'MD_inode', 5),
                                       ('PM', 'attempts', 6), ('stats', 'success', 23)):
            changed = copy.deepcopy(after)
            changed['native'][section][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                TRANSACTION.require_continuity(changed, before)
        after['source']['owner']['source_requests_on'] = '1'
        with self.assertRaisesRegex(ValueError, 'history regressed'):
            TRANSACTION.require_continuity(after, before)

    def model(self, directory):
        package = directory / 'candidate'
        shutil.copytree(ROOT / 'out/pecm30-source-startup-20261210/staging-v3', package)
        installed = directory / 'installed'
        installed.mkdir()
        shutil.copyfile(BUILD.BASELINE / 'bundle/bundle.json', installed / 'bundle.json')
        (installed / 'assets').mkdir()
        (installed / 'runs').mkdir()
        (installed / 'runs/unchanged-boot-record').write_text('preserve-original-boot-evidence')
        old, candidate, policy = MagicMock(), MagicMock(), MagicMock()
        before = {'native': {'owner': {'generation': '5'}, 'model_only': True},
                  'source': {'owner': {'source_requests_on': '8872'}}, 'manifest_sha256': TRANSACTION.OLD_HASH}
        factory = SimpleNamespace(hardware=lambda: (MagicMock(), MagicMock(), MagicMock(), SimpleNamespace(snapshot=lambda: {
            'source_owner': {'generation': '5'}, 'parameters': {'svc_pm_attempts': '5'}, 'stats': {'success': '22'}})))

        def observed(*arguments):
            return {**before, 'manifest_sha256': TRANSACTION.digest(installed / 'bundle.json')}

        return package, installed, old, candidate, policy, before, factory, observed

    def exercise(self, directory, execute=True, fail_publication=False):
        package, installed, old, candidate, policy, before, factory, observed = self.model(directory)
        attempts = []

        def state(*arguments):
            result = observed()
            if fail_publication and result['manifest_sha256'] == TRANSACTION.NEW_HASH and not attempts:
                attempts.append('injected single post-exchange failure')
                raise ValueError('injected publication witness failure')
            return result

        with ExitStack() as stack:
            stack.enter_context(patch.object(TRANSACTION, 'SOURCE', package))
            stack.enter_context(patch.object(TRANSACTION, 'BASE', installed))
            stack.enter_context(patch.object(TRANSACTION, 'EVIDENCE', package / 'attempt'))
            stack.enter_context(patch.object(TRANSACTION, 'assets', return_value=(old, candidate, EXCHANGE, policy)))
            stack.enter_context(patch.object(TRANSACTION, 'load', return_value=factory))
            stack.enter_context(patch.object(TRANSACTION, 'native_state', side_effect=state))
            stack.enter_context(patch.object(TRANSACTION, 'power_lock', side_effect=lambda radio: nullcontext()))
            stack.enter_context(patch.object(TRANSACTION, 'transaction_lock', side_effect=lambda radio: nullcontext()))
            stack.enter_context(patch.object(TRANSACTION.os, 'sync'))
            if fail_publication:
                with self.assertRaisesRegex(ValueError, 'publication witness'):
                    TRANSACTION.run(execute=True)
                result = json.loads((TRANSACTION.EVIDENCE / 'failure.json').read_text())
            else:
                result = TRANSACTION.run(execute=execute)
        return package, installed, old, result

    def test_preflight_does_not_publish_or_schedule_a_timer(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            package, installed, old, result = self.exercise(Path(directory), execute=False)
            self.assertFalse(result['hardware_changed'])
            self.assertEqual(TRANSACTION.digest(installed / 'bundle.json'), TRANSACTION.OLD_HASH)
            self.assertFalse((package / 'attempt').exists())
            old.command.assert_not_called()

    def test_real_atomic_exchange_installs_only_software_and_keeps_old_bundle_and_boot_records(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            package, installed, old, result = self.exercise(Path(directory))
            self.assertEqual(TRANSACTION.digest(installed / 'bundle.json'), TRANSACTION.NEW_HASH)
            self.assertEqual(TRANSACTION.digest(package / 'attempt/previous-bundle/bundle.json'), TRANSACTION.OLD_HASH)
            self.assertEqual((installed / 'runs/unchanged-boot-record').read_text(), 'preserve-original-boot-evidence')
            self.assertTrue((package / 'attempt/accepted').exists())
            self.assertFalse(result['modules_reloaded'])
            self.assertFalse(result['new_software_cold_boot_verified'])
            commands = [call.args[0] for call in old.command.call_args_list]
            self.assertEqual(commands[0][0], 'systemd-run')
            self.assertEqual(commands[-1], ['systemctl', 'stop', TRANSACTION.TIMER + '.timer'])
            for arguments in commands:
                self.assertNotIn(arguments[0], ('rmmod', 'insmod', 'reboot', 'fastboot', 'mmcli'))

    def test_post_exchange_failure_restores_original_bundle_without_replaying_hardware(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            package, installed, old, result = self.exercise(Path(directory), fail_publication=True)
            self.assertEqual(TRANSACTION.digest(installed / 'bundle.json'), TRANSACTION.OLD_HASH)
            self.assertTrue((package / 'attempt/rolled-back').exists())
            self.assertFalse((package / 'attempt/accepted').exists())
            self.assertEqual(result['state'], 'source-startup-publication-failed-no-retry')
            self.assertFalse(result['modules_reloaded'])


class ActualInstallationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-source-startup-installed-v1.tar.gz'
        if TRANSACTION.digest(path) != 'eeaf817cd08fad2663a01daa9d4ea4e34afb683f61604652bb12ad8aa66abd67':
            raise ValueError('actual source-startup installation archive changed')
        cls.archive = tarfile.open(path)
        cls.addClassCleanup(cls.archive.close)
        cls.prefix = ('var/lib/pecm30-source-startup-20261210/staging-v3/install-source-boot-' +
                      TRANSACTION.BOOT_ID + '/')

    def document(self, name):
        return json.load(self.archive.extractfile(self.prefix + name))

    def test_actual_exchange_preserves_native_process_starttimes_module_inodes_and_PM_history(self):
        before, after, checkpoint = (self.document(name) for name in ('before.json', 'after.json', 'checkpoint-v1/health.json'))
        self.assertEqual(before['native'], after['native'])
        self.assertEqual(after['native'], checkpoint['native'])
        self.assertEqual(before['manifest_sha256'], TRANSACTION.OLD_HASH)
        self.assertEqual(after['manifest_sha256'], TRANSACTION.NEW_HASH)
        self.assertEqual(checkpoint['source']['owner']['source_requests_on'], '9842')
        self.assertEqual(checkpoint['source']['owner']['source_requests_off'], '9842')
        self.assertEqual(checkpoint['source']['SPM_source'], 0x40)
        self.assertEqual(checkpoint['native']['PM']['svc_pm_attempts'], '5')
        self.assertEqual(checkpoint['native']['stats']['success'], '22')
        self.assertEqual(checkpoint['native']['services']['ModemManager']['MainPID'], '185272')
        self.assertEqual(checkpoint['native']['services']['pecm30-gsm-mux']['MainPID'], '185225')

    def test_actual_rollback_copy_retains_original_software_and_no_binary_or_installed_file_changes(self):
        previous = json.load(self.archive.extractfile(self.prefix + 'previous-bundle/bundle.json'))
        current = json.load(self.archive.extractfile('var/lib/pecm30-radio-startup/bundle.json'))
        BUILD.validate_delta(previous, current)
        self.assertEqual(current['installed_files'], previous['installed_files'])
        for name, checksum in previous['files'].items():
            if name.endswith(('.ko', '.bin')):
                self.assertEqual(current['files'][name], checksum)
        self.assertEqual(current['md_source_clock_policy'], 'ccif-publication-managed-v1')

    def test_actual_completed_install_and_readiness_units_do_not_claim_a_new_cold_boot(self):
        result, units = self.document('result.json'), self.document('checkpoint-v1/units.json')
        self.assertEqual(result['state'], 'managed-source-next-boot-assets-installed-original-native-owners-retained')
        self.assertFalse(result['new_software_cold_boot_verified'])
        self.assertFalse(result['system_rebooted'])
        self.assertFalse(result['modules_reloaded'])
        self.assertFalse(result['data_enabled'])
        for name, fields in units.items():
            self.assertIn('ActiveState=inactive', fields)
            if not name.endswith('.timer'):
                self.assertIn('MainPID=0', fields)
                self.assertIn('ExecMainStatus=0', fields)
        self.assertEqual(self.document('rollback-observation.json')['state'], 'source-startup-already-accepted-no-rollback')

    def test_actual_formal_readiness_recheck_accepts_managed_traffic_without_overwriting_original_registration_record(self):
        prefix = 'var/lib/pecm30-radio-startup/runs/' + TRANSACTION.BOOT_ID + '/'
        matches = []
        for member in self.archive.getmembers():
            if member.name.startswith(prefix + 'registered-') and member.name.endswith('.json'):
                record = json.load(self.archive.extractfile(member))
                if record.get('md_source_clock_policy') == 'ccif-publication-managed-v1':
                    matches.append(record)
        self.assertEqual(len(matches), 1)
        accepted = matches[0]
        self.assertEqual(accepted['boot_id'], TRANSACTION.BOOT_ID)
        self.assertEqual(accepted['access'], ['5gnr'])
        self.assertFalse(accepted['data_enabled'])
        self.assertEqual(accepted['managed_source_owner']['source_requests_on'], '9779')
        self.assertEqual(accepted['managed_source_owner']['source_requests_off'], '9779')
        self.assertGreater(int(accepted['signal']['value']), 0)
        previous = self.archive.extractfile(self.prefix + 'previous-bundle/runs/' + TRANSACTION.BOOT_ID + '/registered.json').read()
        current = self.archive.extractfile(prefix + 'registered.json').read()
        self.assertEqual(previous, current)


if __name__ == '__main__':
    unittest.main()
