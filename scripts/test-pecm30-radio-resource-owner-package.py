#!/usr/bin/env python3
"""Exercise the complete owner startup and real file rollback without touching hardware."""

from contextlib import ExitStack
import copy
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('owner_build', ROOT / 'scripts/build-pecm30-radio-resource-owner.py')
UPGRADE = load('owner_prepare', ROOT / 'scripts/upgrade-pecm30-radio-resource-owner.py')
UTILITY = load('owner_lock', ROOT / 'scripts/upgrade-pecm30-radio-plugin.py')
EXCHANGE = load('owner_exchange', ROOT / 'scripts/upgrade-pecm30-radio-boundaries.py')
FIXTURE = load('owner_start_fixture', ROOT / 'scripts/test-pecm30-md-stage-start.py')


class OwnerPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='owner-package-', dir=ROOT / 'out')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.candidate = BUILD.build(Path(cls.temporary.name) / 'candidate')
        cls.startup = load('owner_actual_startup', cls.candidate / 'bundle/assets/pecm30-md-stage-start.py')
        cls.radio = load('owner_actual_radio', cls.candidate / 'bundle/pecm30-radio-boot.py')
        cls.baseline = load('owner_actual_baseline', cls.candidate / 'accepted-radio-boot.py')

    def test_default_and_wrong_boot_do_not_load_verifiers_or_touch_hardware(self):
        with patch('sys.argv', ['owner']), patch.object(UPGRADE, 'load_radio') as access, patch('builtins.print'):
            UPGRADE.main()
            access.assert_not_called()
        for arguments in (['--execute'], ['--preflight-only', '--expect-boot-id', 'foreign']):
            with patch('sys.argv', ['owner', *arguments]), patch.object(UPGRADE, 'load_radio') as access:
                with self.assertRaises(SystemExit):
                    UPGRADE.main()
                access.assert_not_called()

    def test_real_package_extends_only_the_reviewed_inventory_and_preserves_policy(self):
        current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        candidate = json.loads((self.candidate / 'bundle/bundle.json').read_text())
        UPGRADE.validate_change(current, candidate)
        self.assertEqual(candidate['installed_files'], current['installed_files'])
        self.assertEqual(set(candidate['files']) - set(current['files']), UPGRADE.ADDED)
        self.assertEqual(candidate['scp_sensor_template'], current['scp_sensor_template'])
        for names, parent in ((candidate['files'], self.candidate / 'bundle'),
                              (candidate['installed_files'], self.candidate / 'install')):
            for name, expected in names.items():
                self.assertEqual(UPGRADE.digest(parent / name.lstrip('/')), expected)
        original = json.loads((BUILD.BASELINE / 'bundle/assets/pins.json').read_text())
        new = json.loads((self.candidate / 'bundle/assets/pins.json').read_text())
        UPGRADE.validate_pins(original, new)
        self.assertNotIn('pecm30-dpmaif.ko', new)
        with self.assertRaises(FileExistsError):
            BUILD.build(self.candidate)

    def test_manifest_or_pins_cannot_hide_unrelated_changes_or_remove_the_owner(self):
        current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        accepted = json.loads((self.candidate / 'bundle/bundle.json').read_text())
        for key in (*UPGRADE.PROFILE, 'installed_files', 'scp_sensor_template', 'serial'):
            invalid = copy.deepcopy(accepted)
            invalid[key] = False
            with self.subTest(key=key), self.assertRaises(ValueError):
                UPGRADE.validate_change(current, invalid)
        for name in (*UPGRADE.REPLACEMENTS, 'assets/scp-tcm-good.bin', 'n_gsm.ko'):
            invalid = copy.deepcopy(accepted)
            invalid['files'][name] = 'changed'
            with self.subTest(name=name), self.assertRaises(ValueError):
                UPGRADE.validate_change(current, invalid)
        for name in ('assets/pecm30-md-resource-owner.ko', 'assets/pecm30-dpmaif.ko', '../../escape'):
            invalid = copy.deepcopy(accepted)
            if name in invalid['files']:
                del invalid['files'][name]
            else:
                invalid['files'][name] = 'extra'
            with self.assertRaises(ValueError):
                UPGRADE.validate_change(current, invalid)
        original = json.loads((BUILD.BASELINE / 'bundle/assets/pins.json').read_text())
        pins = json.loads((self.candidate / 'bundle/assets/pins.json').read_text())
        pins['scp-tcm-good.bin'] = 'changed'
        with self.assertRaises(ValueError):
            UPGRADE.validate_pins(original, pins)

    def test_changed_sources_are_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            binary = directory / 'changed.ko'
            binary.write_bytes(b'not the reviewed module')
            with patch.object(BUILD, 'SCP', binary), self.assertRaises(ValueError):
                BUILD.build(directory / 'rejected')
            self.assertFalse((directory / 'rejected').exists())
            baseline = directory / 'baseline'
            shutil.copytree(BUILD.BASELINE, baseline)
            (baseline / 'bundle/assets/scp-tcm-good.bin').write_bytes(b'foreign')
            with patch.object(BUILD, 'BASELINE', baseline), self.assertRaises(ValueError):
                BUILD.build(directory / 'foreign')
            self.assertFalse((directory / 'foreign').exists())
        with self.assertRaises(ValueError):
            BUILD.build(ROOT / 'artifacts/not-an-owner-build')

    def test_real_new_verifier_and_stage_accept_the_same_complete_pack(self):
        release = json.loads((self.candidate / 'bundle/bundle.json').read_text())['kernel_release']
        with patch.object(self.radio.os, 'uname', return_value=MagicMock(release=release)), \
                patch.object(self.radio, 'protected'), patch.object(self.startup, 'protected'):
            manifest = self.radio.verify_bundle(self.candidate / 'bundle', self.candidate / 'install')
            pins = self.startup.verify_pack(self.candidate / 'bundle/assets')
            self.assertEqual(set(pins), set(self.radio.ASSET_NAMES) - {'pins.json'})
            self.assertEqual(manifest['persistent_md_owner'], 'atf-witness-ready-v2')
            with patch.object(self.baseline, 'protected'), self.assertRaisesRegex(ValueError, 'inventory changed'):
                self.baseline.verify_bundle(self.candidate / 'bundle', self.candidate / 'install')
        self.assertIn('pecm30_md_resource_owner', self.startup.OWNERS)

    def test_owner_status_requires_matching_live_generation_and_balanced_wake(self):
        values = {'available': 'Y', 'pinned': 'Y', 'client_ready': 'Y', 'generation': '1', 'stage': '6',
                  'clock_enables': '4095', 'rail_enables': '3', 'last_error': '0', 'fault_events': '0',
                  'release_attempted': 'N', 'source_users': '0', 'source_pending': 'N', 'source_error': '0',
                  'source_awake': 'N', 'source_requests_on': '0', 'source_requests_off': '0'}
        contents = {'/sys/module/pecm30_md_resource_owner/parameters/' + name: value for name, value in values.items()}
        contents.update({str(self.startup.PARAMETERS / name): '0' for name in
                         ('md_src_lock_en', 'md_src_held', 'md_src_error')})
        contents[str(self.startup.PARAMETERS / 'resource_generation')] = '1'
        for name in ('pecm30_md_resource_owner', 'pecm30_md_loader'):
            contents['/sys/module/' + name + '/initstate'] = 'live'
        contents['/sys/module/pecm30_md_resource_owner/refcnt'] = '2'

        def read(path, *arguments, **keywords):
            return contents[str(path)]

        with patch.object(Path, 'read_text', read):
            self.assertEqual(self.startup.resource_owner_status(), values)
            for name, prior in list(contents.items()):
                contents[name] = 'coming' if name.endswith('initstate') else ('0' if prior != '0' else '1')
                with self.subTest(path=name), self.assertRaises(ValueError):
                    self.startup.resource_owner_status()
                contents[name] = prior

    def test_startup_retains_failed_owner_readiness_and_never_replays(self):
        for failure in (None, ValueError('pending source request')):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(FIXTURE, 'START', self.startup), \
                    patch.object(self.startup, 'resource_owner_status', side_effect=failure,
                                 return_value={'generation': '1', 'client_ready': 'Y'}) as status:
                result, error, probes, calls = FIXTURE.StageStartTests().exercise_start(directory)
                self.assertEqual(probes, 1)
                self.assertEqual(sum(call.args[0][0] == 'sh' for call in calls), 1)
                status.assert_called_once()
                if failure:
                    self.assertIsInstance(error, ValueError)
                    self.assertEqual(result['state'], 'failed-no-automatic-retry')
                else:
                    self.assertIsNone(error)
                    self.assertEqual(result['resource_owner']['generation'], '1')
                _, error, probes, calls = FIXTURE.StageStartTests().exercise_start(directory)
                self.assertIsInstance(error, FileExistsError)
                self.assertEqual(probes, 0)
                self.assertEqual(calls, [])

    def test_actual_wrapper_preserves_template_irq_policy_and_never_cleans_live_lease(self):
        wrapper = (self.candidate / 'bundle/assets/pecm30-md-runtime-test').read_text()
        subprocess.run(['sh', '-n', str(self.candidate / 'bundle/assets/pecm30-md-runtime-test')], check=True)
        for block in re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", wrapper, re.S):
            compile(block, 'owner-runtime-heredoc', 'exec')
        self.assertLess(wrapper.index('for receiver in pecm30_md_resource_owner'), wrapper.index('insmod "$scp_assets/pecm30-md-resource-owner.ko"'))
        self.assertLess(wrapper.index('insmod "$scp_assets/pecm30-md-resource-owner.ko"'), wrapper.index('insmod "$module_path" inspect=1 power_off_only=1'))
        self.assertLess(wrapper.index('power_off_only=1'), wrapper.index('insmod "$scp_assets/scp-pwr2.ko"'))
        self.assertIn('ap_owns_imu=1 use_sensor_template=1', wrapper)
        self.assertIn('service_irq=1', wrapper)
        self.assertNotIn('rmmod pecm30_md_resource_owner', wrapper)
        self.assertNotIn('release_generation', wrapper)
        self.assertEqual(wrapper.count('rmmod pecm30_md_loader'), 1)
        self.assertNotIn('rmmod scp_pwr2', wrapper)

    def test_real_guard_rejects_each_changed_pm_fault_or_native_owner_condition(self):
        expected = {'ccism_hs2_seen': 'Y', 'ccism_scp_supported': 'N', 'md_exceptions': '0',
                    'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_irq_fault': '0', 'svc_pm_fault': '0',
                    'svc_pm_preparing': 'N', 'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N',
                    'at_tty_tx_fault': '0', 'at_tty_tx_cancelled_bytes': '0', 'at_rx_dump': '0',
                    'md_src_lock_en': '0', 'md_src_held': '0', 'md_wake_try': '0',
                    'svc_pm_attempts': '9', 'svc_pm_refused': '0', 'svc_pm_suspends': '9',
                    'svc_pm_resumes': '9', 'svc_pm_noirq_count': '8'}
        values = {'/sys/module/pecm30_md_loader/parameters/' + name: value for name, value in expected.items()}
        values.update({'/sys/module/scp_pwr2/parameters/' + name: 'Y' for name in
                       ('ap_owns_imu', 'sensor_policy_ready', 'use_sensor_template', 'sensor_template_used')})
        values.update({'/sys/power/freeze_filesystems': '0', '/sys/power/suspend_stats/success': '9',
                       '/sys/power/suspend_stats/fail': '0', '/sys/power/pm_test': '[none]',
                       '/sys/class/rtc/rtc0/wakealarm': ''})
        for process in ('2943', '2873'):
            values['/proc/' + process + '/stat'] = process + ' (native worker) S ' + '0 ' * 18 + '100'
        read_text = Path.read_text
        modem = {'generic': {'state': 'registered', 'bearers': [], 'current-modes': 'all-rat'},
                 '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}}
        masked = ['masked']
        restarted = ['0']

        def command(arguments):
            if arguments[0] == 'mmcli':
                return json.dumps({'modem': modem})
            if arguments[0] == 'ip':
                return '[{"dev":"wlan0"}]'
            if 'LoadState' in arguments:
                return masked[0]
            process = {'ModemManager': '2943', 'pecm30-gsm-mux': '2873'}.get(arguments[2], '0')
            return 'ActiveState=active\nMainPID=' + process + '\nNRestarts=' + restarted[0]

        def read(path, *arguments, **keywords):
            if str(path) in values:
                return values[str(path)]
            return read_text(path, *arguments, **keywords)

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            for relative in ('runs/' + UPGRADE.BOOT_ID + '/kernel.json',
                             'runs/' + UPGRADE.BOOT_ID + '/registered.json',
                             'assets/runs/' + UPGRADE.BOOT_ID + '/brom.json'):
                path = base / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({'boot_id': UPGRADE.BOOT_ID,
                                           'state': 'kernel-and-native-module-ready-not-registered'}))
            radio = MagicMock()
            radio.identity.return_value = UPGRADE.BOOT_ID
            radio.command.side_effect = command
            with patch.object(UPGRADE, 'BASE', base), patch.object(Path, 'read_text', read), \
                    patch.object(Path, 'exists', return_value=False):
                self.assertEqual(UPGRADE.guard(radio, UPGRADE.BOOT_ID)['owners']['ModemManager']['starttime'], '100')
                for name, prior in list(values.items()):
                    if name.startswith('/proc/'):
                        continue
                    values[name] = '1' if prior != '1' else '0'
                    with self.subTest(path=name), self.assertRaises(ValueError):
                        UPGRADE.guard(radio, UPGRADE.BOOT_ID)
                    values[name] = prior
                for changed in ('foreign-boot', 'sleep-unmasked', 'native-restart', 'unexpected-bearer'):
                    radio.identity.return_value = 'foreign' if changed == 'foreign-boot' else UPGRADE.BOOT_ID
                    masked[0] = 'loaded' if changed == 'sleep-unmasked' else 'masked'
                    restarted[0] = '1' if changed == 'native-restart' else '0'
                    modem['generic']['bearers'] = ['unexpected'] if changed == 'unexpected-bearer' else []
                    with self.subTest(changed=changed), self.assertRaises(ValueError):
                        UPGRADE.guard(radio, UPGRADE.BOOT_ID)
            with patch.object(Path, 'exists', return_value=True), self.assertRaises(ValueError):
                UPGRADE.guard(radio, UPGRADE.BOOT_ID)

    def test_shared_pm_lock_refuses_concurrent_operations_and_symlinks(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            lock = Path(directory) / 'pm.lock'
            lock.touch()
            radio = MagicMock()
            with patch.object(UPGRADE, 'PM_LOCK', lock), UPGRADE.power_lock(radio):
                with self.assertRaises(BlockingIOError), UPGRADE.power_lock(radio):
                    self.fail('concurrent PM lock unexpectedly acquired')
            symbolic = Path(directory) / 'symbolic.lock'
            symbolic.symlink_to(lock)
            with patch.object(UPGRADE, 'PM_LOCK', symbolic), self.assertRaises(OSError), UPGRADE.power_lock(radio):
                self.fail('symlink lock unexpectedly opened')

    def transaction(self, failure=False, preflight=False):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, ExitStack() as stack:
            directory = Path(directory)
            candidate = BUILD.build(directory / 'candidate')
            live = directory / 'live'
            shutil.copytree(BUILD.BASELINE / 'bundle', live)
            original_record = live / 'runs' / UPGRADE.BOOT_ID / 'kernel.json'
            original_record.parent.mkdir(parents=True)
            original_record.write_text('immutable original startup record')
            radio, candidate_radio = MagicMock(), MagicMock()

            def verify(base=live, installed_root=None):
                manifest = json.loads((base / 'bundle.json').read_text())
                for name, expected in manifest['files'].items():
                    self.assertEqual(UPGRADE.digest(base / name), expected)
                return manifest

            radio.verify_bundle.side_effect = candidate_radio.verify_bundle.side_effect = verify
            native = {'owners': {'MM': '2943', 'MUX': '2873'}, 'records': {'kernel': 'unchanged'}}
            guards = []

            def guard(module, boot_id):
                self.assertEqual(boot_id, UPGRADE.BOOT_ID)
                guards.append(boot_id)
                if failure and len(guards) == 4:
                    raise ValueError('injected post-exchange failure')
                return native

            for name, value in (('SOURCE', candidate), ('BASE', live), ('PM_LOCK', directory / 'pm.lock')):
                stack.enter_context(patch.object(UPGRADE, name, value))
            UPGRADE.PM_LOCK.touch()
            stack.enter_context(patch.object(UPGRADE, 'load_radio', return_value=radio))
            stack.enter_context(patch.object(UPGRADE, 'load_candidate', return_value=candidate_radio))
            stack.enter_context(patch.object(UPGRADE, 'utilities', return_value=(UTILITY, EXCHANGE)))
            stack.enter_context(patch.object(UPGRADE, 'guard', side_effect=guard))
            stack.enter_context(patch.object(UPGRADE.os, 'sync'))
            evidence = candidate / ('owner-assets-' + UPGRADE.BOOT_ID)
            if failure:
                with self.assertRaisesRegex(ValueError, 'injected'):
                    UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=True)
                self.assertEqual(UPGRADE.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                self.assertTrue((evidence / 'rolled-back').exists())
                UPGRADE.rollback(UPGRADE.BOOT_ID)
                (live / 'bundle.json').write_text('unknown deployment')
                with self.assertRaises(ValueError):
                    UPGRADE.rollback(UPGRADE.BOOT_ID)
                self.assertEqual((live / 'bundle.json').read_text(), 'unknown deployment')
            else:
                result = UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=not preflight)
                self.assertEqual(result['state'], 'owner-assets-preflight-passed-not-loaded' if preflight
                                 else 'owner-assets-prepared-not-loaded')
                if preflight:
                    self.assertFalse(evidence.exists())
                    radio.command.assert_not_called()
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                else:
                    self.assertTrue((evidence / 'accepted').exists())
                    self.assertEqual(UPGRADE.digest(evidence / 'previous-bundle/bundle.json'), UPGRADE.BASELINE_HASH)
                    UPGRADE.rollback(UPGRADE.BOOT_ID)
                    with self.assertRaises(ValueError):
                        UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=True)
            self.assertEqual(original_record.read_text(), 'immutable original startup record')
            for call in radio.command.call_args_list:
                arguments = call.args[0]
                self.assertIn(arguments[0], ('systemd-run', 'systemctl'))
                if arguments[0] == 'systemctl':
                    self.assertEqual(arguments, ['systemctl', 'stop', 'pecm30-owner-assets-rollback-0e02a3ca.timer'])

    def test_actual_preflight_does_not_change_files_or_stop_owners(self):
        self.transaction(preflight=True)

    def test_actual_atomic_exchange_preserves_original_and_does_not_reload(self):
        self.transaction()

    def test_actual_post_exchange_failure_rolls_back_without_hardware_actions(self):
        self.transaction(failure=True)


if __name__ == '__main__':
    unittest.main()
