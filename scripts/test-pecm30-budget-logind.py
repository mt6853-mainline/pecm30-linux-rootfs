#!/usr/bin/env python3
"""Verify the new-plugin PM7 continuation without widening any historical reader."""

import copy
import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CONTROL = load('test_budget_logind_once', ROOT / 'scripts/pecm30-budget-logind-once.py')
FIXTURE = load('test_budget_logind_original', ROOT / 'scripts/test-pecm30-cold-logind-pm.py')


class BudgetLogindTests(unittest.TestCase):
    def snapshots(self):
        before, after = FIXTURE.snapshots()
        for snapshot, delta in ((before, 0), (after, 1)):
            snapshot['owners'] = {'ModemManager': {'MainPID': '30291', 'starttime': '579166', 'NRestarts': '0'}}
            snapshot['stats']['success'] = str(7 + delta)
            for name in FIXTURE.PM.COUNTERS:
                snapshot['parameters'][name] = str(0 if name == 'svc_pm_refused' else (6 if name == 'svc_pm_noirq_count' else 7) + delta)
            snapshot['source']['owner']['source_requests_off'] = snapshot['source']['owner']['source_requests_on']
        return before, after

    def test_default_or_wrong_boot_does_not_load_hardware(self):
        for arguments in (['once'], ['once', '--execute'], ['once', '--observe-only', '--expect-boot-id', 'another']):
            with self.subTest(arguments=arguments), patch('sys.argv', arguments), patch.object(CONTROL, 'dependencies') as dependencies, patch('builtins.print'):
                if len(arguments) == 1:
                    CONTROL.main()
                else:
                    with self.assertRaises(SystemExit):
                        CONTROL.main()
                dependencies.assert_not_called()

    def test_only_one_owned_PM_transition_and_no_counter_reset(self):
        before, after = self.snapshots()
        CONTROL.epoch(FIXTURE.PM, before, before, False)
        CONTROL.epoch(FIXTURE.PM, before, after, True)
        with self.assertRaisesRegex(ValueError, 'unowned PM'):
            CONTROL.epoch(FIXTURE.PM, before, after, False)
        for section, name, value in (('stats', 'success', '9'), ('stats', 'fail', '1'),
                                      ('parameters', 'svc_pm_attempts', '0'), ('parameters', 'svc_pm_refused', '1'),
                                      ('owners', 'ModemManager', {'MainPID': '1'})):
            invalid = copy.deepcopy(after)
            invalid[section][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                CONTROL.epoch(FIXTURE.PM, before, invalid, True)
        after['source']['owner']['source_requests_on'] = '0'
        with self.assertRaisesRegex(ValueError, 'decreased'):
            CONTROL.epoch(FIXTURE.PM, before, after, True)

    def test_dependencies_and_actual_PM7_predecessor_are_frozen(self):
        self.assertEqual(CONTROL.digest(ROOT / 'scripts/pecm30-cold-logind-pm.py'), CONTROL.CONTROL_HASH)
        self.assertEqual(CONTROL.digest(ROOT / 'scripts/pecm30-budget-plugin-state.py'), CONTROL.OBSERVER_HASH)
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/current-budget-plugin-v2.json'
        self.assertEqual(CONTROL.digest(path), CONTROL.BASELINE_HASH)
        baseline = json.loads(path.read_text())
        self.assertEqual(baseline['owners']['ModemManager']['MainPID'], '30291')
        self.assertEqual((baseline['stats']['success'], baseline['parameters']['svc_pm_noirq_count']), ('7', '6'))
        self.assertEqual(CONTROL.PLAN, ('rtc-30s',))

    def test_real_sleep_verifier_rejects_early_wake_or_missing_native_restore(self):
        before, after = self.snapshots()
        armed, returned = FIXTURE.observations()
        with patch.object(FIXTURE.CONTROL, 'PLAN', CONTROL.PLAN):
            context = FIXTURE.CONTROL.context('rtc-30s')
        report = FIXTURE.CONTROL.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before, after,
                                        context, FIXTURE.MM_JOURNAL, FIXTURE.SLEEP_JOURNAL, returned, armed)
        self.assertTrue(report['RTC_full_window_verified'])
        returned['RTC_child_IRQ'] = armed['RTC_child_IRQ']
        with self.assertRaises(ValueError):
            FIXTURE.CONTROL.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before, after,
                                   context, FIXTURE.MM_JOURNAL, FIXTURE.SLEEP_JOURNAL, returned, armed)

    def test_failed_cycle_is_retained_and_not_retried(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            evidence = Path(directory) / 'evidence'
            control, factory, core, device, pm, initial, reader, backend, journal, deep = [MagicMock() for unused in range(10)]
            core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
            reader.snapshot.return_value = self.snapshots()[0]
            control.cycle.side_effect = RuntimeError('original request failed')
            components = control, factory, core, device, pm, initial, reader, backend, journal, deep
            with patch.object(CONTROL, 'EVIDENCE', evidence), patch.object(CONTROL, 'BASE', Path(directory)):
                with self.assertRaisesRegex(RuntimeError, 'original request failed'):
                    CONTROL.run(components, execute=True)
                self.assertTrue((evidence / 'failed.json').is_file())
                with self.assertRaises(FileExistsError):
                    CONTROL.run(components, execute=True)
            control.cycle.assert_called_once()

    def test_preflight_never_calls_sleep_or_creates_evidence(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            evidence = Path(directory) / 'evidence'
            components = [MagicMock() for unused in range(10)]
            with patch.object(CONTROL, 'EVIDENCE', evidence), patch.object(CONTROL, 'BASE', Path(directory)):
                result = CONTROL.run(components)
            self.assertFalse(result['sleep_requested'])
            self.assertFalse(evidence.exists())
            components[0].cycle.assert_not_called()

    def test_cleanup_does_not_wait_for_main_controller_lock(self):
        components = [MagicMock() for unused in range(10)]
        with patch('sys.argv', ['once', '--cleanup-stage', 'rtc-30s', '--expect-boot-id', CONTROL.BOOT_ID]), \
                patch.object(CONTROL, 'dependencies', return_value=components):
            CONTROL.main()
        components[0].cleanup.assert_called_once()
        components[3].lock.assert_not_called()

    def test_frozen_algorithm_uses_distinct_runtime_timer_and_this_cleanup_entrypoint(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'new-native-owner.json').write_text('{}')
            observer, deployment, lease, device = [MagicMock() for unused in range(4)]
            observer.EVIDENCE = directory
            observer.hardware.return_value = MagicMock(), device, FIXTURE.PM, MagicMock()
            control = load('test_budget_logind_configured_algorithm', ROOT / 'scripts/pecm30-cold-logind-pm.py')
            modules = {'budget_logind_actual_observer': observer, 'budget_logind_deployment': deployment,
                       'budget_logind_native_lease': lease, 'budget_logind_frozen_algorithm': control}
            with patch.object(CONTROL, 'BASELINE', ROOT / 'artifacts/pecm30-md-recovery-20261210/current-budget-plugin-v2.json'), \
                    patch.object(CONTROL, 'load', side_effect=lambda name, path, expected: modules.get(name, MagicMock())):
                configured = CONTROL.dependencies()[0]
            current = configured.context('rtc-30s')
            self.assertEqual(configured.PLAN, ('rtc-30s',))
            self.assertEqual((current['debug'], current['seconds']), ('none', 30))
            self.assertIn('pecm30-budget-logind-v1', str(current['runtime']))
            self.assertIn('pecm30-budget-logind-cleanup-v1', current['timer'])
            self.assertEqual(configured.__file__, str((ROOT / 'scripts/pecm30-budget-logind-once.py').resolve()))
            self.assertEqual(current['directory'], CONTROL.EVIDENCE / 'rtc-30s')
            device.radio.identity.return_value = 'wrong-device'
            with self.assertRaisesRegex(ValueError, 'actual target boot'):
                configured.identity(None, device)

    def actual_files(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-budget-logind-v1.tar.gz'
        self.assertEqual(CONTROL.digest(path), '15bbe2743f6e8e23e6c9f7a9ba33a02cfd274386d38e02204c09d50b13531b87')
        prefix = 'var/lib/pecm30-recovery-budget-20261210/'
        with tarfile.open(path) as archive:
            return {entry.name.removeprefix(prefix): archive.extractfile(entry).read() for entry in archive if entry.isfile()}

    def test_actual_new_plugin_slept_once_and_same_process_recreated_modem_without_reset(self):
        files = self.actual_files()
        prefix = 'logind-budget-v1-' + CONTROL.BOOT_ID + '/rtc-30s/'
        before, after = [json.loads(files[prefix + name + '.json']) for name in ('before', 'after')]
        armed, returned = [json.loads(files[prefix + name + '.json']) for name in ('armed', 'returned')]
        report = FIXTURE.CONTROL.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before, after,
                                        FIXTURE.CONTROL.context('rtc-30s'), files[prefix + 'native-MM.log'].decode(),
                                        files[prefix + 'systemd-sleep.jsonl'].decode(), returned, armed)
        self.assertEqual(report['observed_suspended_ns'], 24916764078)
        self.assertTrue(report['RTC_full_window_verified'])
        self.assertEqual((armed['RTC_child_IRQ'], returned['RTC_child_IRQ']), (3, 4))
        self.assertEqual((before['stats']['success'], after['stats']['success']), ('7', '8'))
        self.assertEqual(after['parameters']['svc_pm_noirq_count'], '7')
        self.assertEqual(before['owners'], after['owners'])
        self.assertEqual(after['owners']['ModemManager']['MainPID'], '30291')
        self.assertTrue(before['modem']['dbus-path'].endswith('/0'))
        self.assertTrue(after['modem']['dbus-path'].endswith('/1'))
        self.assertEqual(CONTROL.hashlib.sha256(files['logind-tools-v1/pecm30-budget-logind-once.py']).hexdigest(),
                         'f48d070bdd84a8d5e84cdf10fcbb49eb85115e53b1637a4b5abe7f2d134ac986')
        policy = json.loads(files['checkpoint-budget-PM8-v1/policy.json'])
        self.assertEqual(set(policy['sleep_targets'].values()), {'masked'})
        self.assertEqual(set(policy['usb_roles'].values()), {'device'})
        self.assertEqual(policy['/sys/class/udc/11201000.usb/state'], 'configured')
        for value in json.loads(files['checkpoint-budget-PM8-v1/units.json']).values():
            self.assertEqual(value['ActiveState'], 'inactive')
        health = json.loads(files['checkpoint-budget-PM8-v1/health.json'])
        self.assertFalse(health['new_sleep_requested'])
        self.assertFalse(health['new_software_cold_boot_verified'])
        self.assertEqual(health['source']['owner']['source_requests_on'], '20349')
        self.assertEqual(health['source']['owner']['source_requests_off'], '20349')

    def test_actual_new_plugin_replay_rejects_modified_failure_or_RTC_history(self):
        files = self.actual_files()
        prefix = 'logind-budget-v1-' + CONTROL.BOOT_ID + '/rtc-30s/'
        before = json.loads(files[prefix + 'before.json'])
        for filename, update in (('after.json', lambda value: value['stats'].update(fail='1')),
                                 ('returned.json', lambda value: value.update(RTC_child_IRQ=3))):
            with self.subTest(filename=filename):
                modified = dict(files)
                value = json.loads(modified[prefix + filename])
                update(value)
                modified[prefix + filename] = json.dumps(value).encode()
                with self.assertRaises(ValueError):
                    FIXTURE.CONTROL.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before,
                                           json.loads(modified[prefix + 'after.json']), FIXTURE.CONTROL.context('rtc-30s'),
                                           modified[prefix + 'native-MM.log'].decode(), modified[prefix + 'systemd-sleep.jsonl'].decode(),
                                           json.loads(modified[prefix + 'returned.json']), json.loads(modified[prefix + 'armed.json']))


if __name__ == '__main__':
    unittest.main()
