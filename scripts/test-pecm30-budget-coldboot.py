#!/usr/bin/env python3
"""Exercise the actual PM8 cold specialization, ordered failure gates and actual-plugin boot proof offline."""

import copy
import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import textwrap
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('budget_cold_builder_test', ROOT / 'scripts/build-pecm30-budget-coldboot.py')
CONTEXT = load('budget_cold_context_test', ROOT / 'scripts/pecm30-budget-cold-context.py')
OBSERVER = load('budget_cold_observer_build_test', ROOT / 'scripts/build-pecm30-budget-cold-observer.py')
FIXTURE = load('budget_cold_ordered_fixture', ROOT / 'scripts/test-pecm30-source-coldboot.py')


class BudgetColdTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.package = self.directory / 'tools'
        self.pins = BUILD.build(self.package)
        self.control = load('budget_cold_generated_device', self.package / 'pecm30-source-cold-handoff.py')
        self.contract = load('budget_cold_generated_release', self.package / 'release-contract.py')
        self.host = load('budget_cold_generated_host', self.package / 'budget-coldboot-host.py')

    def test_actual_PM8_identity_separate_evidence_and_frozen_release_are_bound(self):
        self.assertEqual(self.control.BOOT_ID, CONTEXT.BOOT_ID)
        self.assertEqual(self.control.MANIFEST_HASH, CONTEXT.MANIFEST_HASH)
        self.assertEqual(self.contract.INITIAL_GENERATION, 1)
        self.assertEqual(self.host.OLD_BOOT, CONTEXT.BOOT_ID)
        self.assertEqual(self.host.MANIFEST_HASH, CONTEXT.MANIFEST_HASH)
        self.assertEqual(self.host.ROOT, ROOT)
        self.assertIn('budget-cold-handoff-v1', str(self.control.EVIDENCE))
        self.assertIn('budget-coldboot-host-v1', str(self.host.EVIDENCE))
        self.assertEqual(BUILD.digest(self.package / 'pecm30-budget-cold-context.py'), self.control.TRANSACTION_HASH)
        source = (self.package / 'pecm30-source-cold-handoff.py').read_text()
        self.assertIn("before['native']['PM']['svc_pm_attempts'] != '8'", source)
        self.assertIn("before['native']['stats']['success'] != '8'", source)
        self.assertIn("['mmcli', '-m', '1', '--voice-list-calls']", source)
        self.assertIn("'--after-cursor=' + cursor", source)
        self.assertEqual(set(self.pins['device_pins']), {'pecm30-budget-cold-context.py', 'release-contract.py',
                                                       'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko'})
        compile(self.host.PROBE, 'new-budget-cold-readonly-probe', 'exec')

    def test_default_wrong_boot_and_missing_host_nonce_have_no_hardware_access(self):
        for module, default, method in ((self.control, 'device', 'hardware'), (self.host, 'host', 'run')):
            with patch('sys.argv', [default]), patch.object(module, method) as access, patch('builtins.print'):
                module.main()
                access.assert_not_called()
            with patch('sys.argv', [default, '--execute']), patch.object(module, method) as access:
                with self.assertRaises(SystemExit):
                    module.main()
                access.assert_not_called()

    def exercise(self, directory, failure=None):
        original_device = FIXTURE.Device

        class Device(original_device):
            def __init__(self):
                super().__init__()
                self.baseline.update(generation='1', released_generation='0')
                self.current.update(generation='1', released_generation='0', source_requests_on='20349', source_requests_off='20349')

            def command(self, arguments, timeout=30):
                if failure == 'prepare-RTC-fastboot-marker' and arguments[:2] == ['insmod', str(self_control.HANDOFF)]:
                    raise ValueError('injected RTC handoff failure')
                return super().command(arguments, timeout)

        self_control = self.control
        with patch.object(FIXTURE, 'COLD', self.control), patch.object(FIXTURE, 'CONTRACT', self.contract), \
                patch.object(FIXTURE, 'Device', Device):
            return FIXTURE.DeviceTests().exercise(directory, failure)

    def test_complete_generation1_release_and_every_failure_precede_one_reset(self):
        success = self.directory / 'success'
        success.mkdir()
        device, commit, result = self.exercise(success)
        self.assertEqual([device.current[name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
        self.assertEqual(device.current['released_generation'], '1')
        self.assertEqual(device.current['source_requests_on'], '20349')
        self.assertEqual(device.current['source_requests_off'], '20349')
        commit.commit_reset.assert_called_once()
        for index, action in enumerate(result['completed']):
            directory = self.directory / ('failure-' + str(index))
            directory.mkdir()
            with self.subTest(action=action):
                device, commit, failed = self.exercise(directory, action)
                commit.commit_reset.assert_not_called()
                self.assertEqual(failed['state'], 'failed-no-reset-or-source-retry')
                self.assertLessEqual(device.releases, 1)

    def test_actual_stop_requires_fresh_EREG_restoration_and_never_tears_down_on_stale_log(self):
        for fresh in (True, False):
            with self.subTest(fresh=fresh):
                evidence = self.directory / ('stop-' + str(fresh))
                evidence.mkdir()
                lease = MagicMock()
                lease.is_file.return_value = True
                lease.exists.return_value = False
                namespace = {'Path': lambda path: lease, 'EVIDENCE': evidence,
                             'save': self.control.save, 'json': json, 'BOOT_ID': self.control.BOOT_ID, 'RADIO': Path('/unused')}
                exec('class NativeStop:\n' + textwrap.indent(textwrap.dedent(BUILD.STOP), '    '), namespace)
                device = namespace['NativeStop']()
                stopped = []

                def command(arguments, timeout=30):
                    if arguments[:2] == ['systemctl', 'show']:
                        if 'LoadState' in arguments:
                            return 'masked'
                        return '0' if stopped else '30291'
                    if arguments[:2] == ['systemctl', 'stop']:
                        stopped.append(arguments[-1])
                        return ''
                    if '-n' in arguments:
                        return json.dumps({'__CURSOR': 'fresh-cursor'})
                    self.assertIn('--after-cursor=fresh-cursor', arguments)
                    return 'native EREG original mode 0 restored on network DLCI3' if fresh else ''

                device.command = command
                device.quiescent = MagicMock()
                if fresh:
                    device.stop_control('handoff')
                    self.assertEqual(stopped, ['ModemManager', 'pecm30-gsm-mux'])
                    device.quiescent.assert_called_once()
                else:
                    with self.assertRaisesRegex(ValueError, 'fresh native EREG0'):
                        device.stop_control('handoff')
                    self.assertEqual(stopped, ['ModemManager'])
                    device.quiescent.assert_not_called()

    def test_host_requires_real_new_mapping_lease_and_registration_not_only_installed_hash(self):
        record = FIXTURE.ready_record()
        record['manifest_sha256'] = self.host.MANIFEST_HASH
        record['budget_plugin'] = {'sha256': BUILD.PLUGIN_HASH, 'mapped': True, 'native_EREG5': True,
                                   'MM_PID': record['services']['ModemManager']['MainPID'], 'MM_starttime': '123',
                                   'lease': {'MM_PID': record['services']['ModemManager']['MainPID'],
                                             'original': 0, 'target': 5, 'exclusive_lock_held': True}}
        self.host.verify_ready(record)
        for name, value in (('sha256', 'old'), ('mapped', False), ('native_EREG5', False), ('MM_PID', '0')):
            invalid = copy.deepcopy(record)
            invalid['budget_plugin'][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.host.verify_ready(invalid)
        invalid = copy.deepcopy(record)
        invalid['budget_plugin']['lease']['target'] = 0
        with self.assertRaises(ValueError):
            self.host.verify_ready(invalid)

    def test_PM8_checkpoint_preserves_process_PM_provider_and_source_history(self):
        archive_path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-budget-logind-v1.tar.gz'
        with tarfile.open(archive_path) as archive:
            content = archive.extractfile('var/lib/pecm30-recovery-budget-20261210/checkpoint-budget-PM8-v1/health.json').read()
        self.assertEqual(BUILD.hashlib.sha256(content).hexdigest(), CONTEXT.CHECKPOINT_HASH)
        checkpoint = self.directory / 'checkpoint.json'
        checkpoint.write_bytes(content)
        health = json.loads(content)
        current = {'native': CONTEXT.projection(health), 'source': copy.deepcopy(health['source']),
                   'manifest_sha256': CONTEXT.MANIFEST_HASH}
        components = [MagicMock() for unused in range(10)]
        with patch.object(CONTEXT, 'components', return_value=components), patch.object(CONTEXT, 'CHECKPOINT', checkpoint):
            CONTEXT.require_checkpoint(current)
            current['source']['owner']['source_requests_on'] = '20350'
            CONTEXT.require_checkpoint(current)
            for name, value in (('stats', {'success': '7'}), ('owners', {}), ('modules', {})):
                invalid = copy.deepcopy(current)
                invalid['native'][name] = value
                with self.subTest(name=name), self.assertRaises(ValueError):
                    CONTEXT.require_checkpoint(invalid)
            current['source']['owner']['source_requests_on'] = '0'
            with self.assertRaises(ValueError):
                CONTEXT.require_checkpoint(current)

    def test_actual_handoff_restored_EREG_before_cold_release_and_new_auto_boot_uses_the_live_plugin(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-budget-coldboot-v1.tar.gz'
        self.assertEqual(BUILD.digest(path), 'd6760d88d9a32fc05c8925b403535a6b4469118123af05cc9b969278da7470b2')
        prefix = 'var/lib/pecm30-recovery-budget-20261210/budget-cold-handoff-v1-' + BUILD.BOOT_ID + '/'
        with tarfile.open(path) as archive:
            released = json.load(archive.extractfile(prefix + 'released-generation1.json'))
            result = json.load(archive.extractfile(prefix + 'result.json'))
            log = archive.extractfile(prefix + 'MM-native-stop.log').read().decode()
            cursor = json.load(archive.extractfile(prefix + 'MM-native-stop-cursor.json'))
            self.assertIn('native EREG original mode 0 restored on network DLCI3', log)
            self.assertEqual(cursor['pid'], '30291')
            self.assertTrue(cursor['cursor'])
            self.assertEqual(result['state'], 'MD-off-SCP-reset-RTC-WDT-verified-before-one-reset')
            self.assertFalse(result['data_enabled'])
            self.assertFalse(result['partitions_written'])
            self.assertEqual([released['owner'][name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
            self.assertEqual(released['owner']['released_generation'], '1')
            self.assertEqual((released['owner']['source_requests_on'], released['owner']['source_requests_off']), ('21685', '21685'))
            actions = result['completed']
            self.assertLess(actions.index('handoff-stop-control-with-native-restore'), actions.index('handoff-detach-MD'))
            self.assertLess(actions.index('handoff-assert-dual-SCP-reset'), actions.index('handoff-release-owner-generation-1'))
            self.assertEqual(actions[-1], 'prepare-RTC-fastboot-marker')
            for name, expected in OBSERVER.RECORDS.items():
                content = archive.extractfile('var/lib/pecm30-radio-startup/' + name).read()
                self.assertEqual(BUILD.hashlib.sha256(content).hexdigest(), expected)
        proof = json.loads(OBSERVER.RECEIPT.read_text())
        self.host.verify_ready(proof)
        self.assertEqual(proof['boot_id'], OBSERVER.BOOT_ID)
        self.assertNotEqual(proof['boot_id'], BUILD.BOOT_ID)
        self.assertEqual(proof['PM']['svc_pm_attempts'], '0')
        self.assertEqual(proof['PM']['svc_pm_noirq_count'], '0')
        self.assertEqual(proof['budget_plugin']['MM_PID'], '2924')
        self.assertIn(':43669:44378:1', proof['budget_plugin']['lease']['binding'])

    def test_actual_new_cold_observer_keeps_fresh_PM0_and_verifies_mapping_and_native_lease(self):
        destination = self.directory / 'observer'
        pins = OBSERVER.build(destination)
        state = load('budget_cold_generated_state_test', destination / 'pecm30-budget-cold-state.py')
        self.assertEqual(state.BOOT_ID, OBSERVER.BOOT_ID)
        self.assertEqual(state.MODULES, OBSERVER.MODULES)
        self.assertEqual(state.OWNERS, OBSERVER.OWNERS)
        self.assertEqual(state.RECORDS, OBSERVER.RECORDS)
        self.assertEqual(pins['new-boot-accepted.json'], OBSERVER.RECEIPT_HASH)
        source = (destination / 'pecm30-budget-cold-state.py').read_text()
        self.assertIn("for name in pm.COUNTERS:", source)
        self.assertIn("!= '0'", source)
        self.assertIn('lease.require_durable_lease', source)
        self.assertIn("Path('/proc', native['MM_PID'], 'maps')", source)
        with patch('sys.argv', ['state']), patch.object(state, 'hardware') as hardware, patch('builtins.print'):
            state.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute', '--expect-boot-id', BUILD.BOOT_ID]), patch.object(state, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                state.main()
            hardware.assert_not_called()


if __name__ == '__main__':
    unittest.main()
