#!/usr/bin/env python3
"""Test explicit transport-clock profiles, cold ordering, fallback and sleepable publication contexts."""

import importlib.util
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


MANAGED = load('managed_source_test', 'scripts/pecm30-managed-source-once.py')
BUILD = load('managed_source_build_test', 'scripts/build-pecm30-managed-source.py')
FIXTURE = load('managed_source_fixture', 'scripts/test-pecm30-source-clock-once.py')
SOURCE = FIXTURE.SOURCE
OBSERVER = load('managed_source_actual_fallback', 'scripts/pecm30-managed-source-fallback-state.py')


class Hardware(FIXTURE.Hardware):
    def __init__(self):
        super().__init__('complete')
        self.current['refcnt'] = '2'
        self.modules['pecm30_md_source_probe'] = False
        self.source_enabled = False
        self.failed_runtime = False

    def exists(self, path):
        return self.modules.get(Path(path).name, False)

    def lock(self):
        return nullcontext()

    def assets(self):
        pass

    def command(self, arguments, timeout=30):
        if arguments[0] in ('systemd-run', 'dmesg') or arguments[:2] == ['systemctl', 'stop'] and arguments[-1].endswith('.timer'):
            self.history.append(tuple(arguments))
            return ''
        return super().command(arguments, timeout)

    def policy(self):
        pass

    def stop_control(self, phase):
        assert self.masked
        self.MM_stopped = self.mux_stopped = True

    def stable_owner(self):
        return self.owner()

    def write(self, path, value):
        assert path == MANAGED.OWNER / 'parameters/release_generation'
        assert int(self.current['generation']) == value
        assert self.cold and self.reset and not any(self.modules.values())
        self.releases += 1
        if self.request:
            assert int(self.current['source_requests_on']) == int(self.current['source_requests_off']) + 1
            self.current['source_requests_off'] = self.current['source_requests_on']
            self.request = False
            self.current['source_error'] = '0'
        self.current.update(released_generation=str(value), stage='0', last_error='0', clock_enables='0',
                            rail_enables='0', source_touched='0', pinned='N', client_ready='N',
                            source_awake='N', source_pending='N', source_users='0', refcnt='0')

    def start_runtime(self, profile, phase):
        self.runtime_starts += 1
        previous = self.owner()
        self.source_enabled = profile == 'managed'
        generation = int(previous['generation']) + 1
        self.current = {**self.baseline, 'generation': str(generation), 'released_generation': str(generation - 1),
                        'fault_events': previous['fault_events'], 'source_requests_on': '7' if self.source_enabled else '0',
                        'source_requests_off': '7' if self.source_enabled else '0'}
        for name in ('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
            self.modules[name] = True
        self.new_generation = True
        self.cold = self.reset = False
        if self.failed_runtime and profile == 'managed':
            self.current.update(stage='7', fault_events='1', last_error='-110', source_error='-110',
                                source_requests_on='8', source_requests_off='7', source_pending='Y', source_awake='Y')
            self.request = True
            raise OSError('injected managed generation get timeout')

    def read(self, path):
        if str(path).endswith('/resource_generation'):
            return self.current['generation']
        if str(path).endswith('/md_src_lock_en'):
            return str(int(self.source_enabled))
        return super().read(path)

    def retire_native_marker(self, phase):
        assert self.new_generation
        self.retirements += 1

    def online(self, context, original):
        MANAGED.verify_online_owner(self.owner(), context)
        return {'owner': self.owner(), 'profile': context['profile'], 'model_only': True}


class ManagedTests(unittest.TestCase):
    def transition(self, device, directory, fail=None):
        steps = []

        def step(name, action):
            steps.append(name)
            if name == fail:
                raise OSError('injected action ' + name)
            return action()

        with patch.object(MANAGED, 'EVIDENCE', Path(directory)):
            MANAGED.stop_release(SOURCE, device, step, 'original')
            result = MANAGED.start_profile(SOURCE, device, step, 'managed', device.original)
        return result, steps

    def test_default_and_wrong_boot_are_hardware_free(self):
        with patch('sys.argv', ['managed']), patch.object(MANAGED, 'hardware') as hardware, patch('builtins.print'):
            MANAGED.main()
            hardware.assert_not_called()
        for flag in ('--execute', '--preflight-only', '--audit-only', '--verify-start', '--verify-live'):
            with self.subTest(flag=flag), patch('sys.argv', ['managed', flag]), patch.object(MANAGED, 'hardware') as hardware:
                with self.assertRaises(SystemExit):
                    MANAGED.main()
                hardware.assert_not_called()

    def test_clean_release_keeps_real_source_history_until_actual_new_generation(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            after, steps = self.transition(device, directory)
            released = json.loads((Path(directory) / 'original-released.json').read_text())['owner']
        self.assertEqual((released['source_requests_on'], released['source_requests_off']), ('1', '1'))
        self.assertEqual((after['owner']['generation'], after['owner']['released_generation']), ('3', '2'))
        self.assertEqual((after['owner']['source_requests_on'], after['owner']['source_requests_off']), ('7', '7'))
        self.assertEqual((device.releases, device.runtime_starts), (1, 1))
        self.assertLess(steps.index('original-drop-scp_pwr2'), steps.index('original-release-owner-generation-2'))
        self.assertLess(steps.index('original-release-owner-generation-2'), steps.index('managed-start-new-generation'))

    def test_each_mutation_failure_stops_without_replay(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result, steps = self.transition(Hardware(), directory)
        for failure in steps:
            device = Hardware()
            with self.subTest(action=failure), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.transition(device, directory, failure)
            self.assertLessEqual(device.releases, 1)
            self.assertLessEqual(device.runtime_starts, 1)

    def test_failed_managed_generation_get_is_cold_released_before_disabled_generation4(self):
        device = Hardware()
        device.failed_runtime = True
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory)):
            step = lambda name, action: action()
            MANAGED.stop_release(SOURCE, device, step, 'original')
            with self.assertRaises(OSError):
                MANAGED.start_profile(SOURCE, device, step, 'managed', device.original)
            MANAGED.stop_release(SOURCE, device, step, 'fallback', allow_fault=True)
            after = MANAGED.start_profile(SOURCE, device, step, 'fallback', device.original)
        self.assertEqual((device.releases, device.runtime_starts), (2, 2))
        self.assertEqual(after['owner']['generation'], '4')
        self.assertEqual(after['owner']['fault_events'], '1')
        self.assertEqual((after['owner']['source_requests_on'], after['owner']['source_requests_off']), ('0', '0'))
        self.assertFalse(device.source_enabled)

    def test_partial_SCP_start_before_new_MD_begin_can_fall_back_to_generation3(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory)):
            step = lambda name, action: action()
            MANAGED.stop_release(SOURCE, device, step, 'original')
            device.modules['scp_pwr2'] = True
            device.modules['pecm30_scp_logger'] = True
            device.reset = False
            MANAGED.stop_release(SOURCE, device, step, 'fallback', allow_fault=True)
            after = MANAGED.start_profile(SOURCE, device, step, 'fallback', device.original)
        self.assertEqual(after['owner']['generation'], '3')
        self.assertEqual(device.releases, 1)

    def test_unknown_or_foreign_source_request_is_never_cleared(self):
        device = Hardware()
        device.request = True
        with self.assertRaisesRegex(ValueError, 'unowned'):
            MANAGED.source_balance(device.owner(), device.registers(), allow_owned_fault=True)
        device.current.update(source_pending='Y', stage='7', source_error='-110', source_awake='Y', source_users='0')
        with self.assertRaises(ValueError):
            MANAGED.source_balance(device.owner(), device.registers(), allow_owned_fault=True)

    def test_put_timeout_with_persistent_REQ_keeps_cold_resources_without_second_off(self):
        device = Hardware()
        device.current.update(stage='7', source_error='-110', last_error='-110', fault_events='1',
                              source_awake='Y', source_pending='Y', source_users='1')
        device.request = True
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory)):
            with self.assertRaisesRegex(ValueError, 'put was already attempted'):
                MANAGED.stop_release(SOURCE, device, lambda name, action: action(), 'fallback', allow_fault=True)
        self.assertEqual(device.releases, 0)
        self.assertTrue(device.cold and device.reset and device.request)

    def test_online_managed_requests_must_be_real_positive_balanced_and_keep_fault_history(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result, steps = self.transition(device, directory)
            context = json.loads((Path(directory) / 'managed-start.json').read_text())
        for changes in ({'source_requests_on': '0', 'source_requests_off': '0'}, {'source_requests_off': '6'}, {'fault_events': '0', 'generation': '4'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                MANAGED.verify_online_owner({**device.owner(), **changes}, context)

    def test_profiles_only_change_reviewed_guards_and_explicit_load_time_policy(self):
        original = BUILD.ORIGINAL.read_text()
        for profile, flag in (('managed', 1), ('fallback', 0)):
            text = BUILD.runtime_text(original, profile)
            subprocess.run(['sh', '-n'], input=text, text=True, check=True)
            self.assertIn('md_src_lock_en=' + str(flag), text)
            self.assertIn('--verify-start --profile ' + profile, text)
            self.assertIn('--verify-live --profile ' + profile, text)
            self.assertIn('test "$(cat "$parameters/ccism_scp_supported")" = N', text)
            self.assertIn('post_hs2_ms=0 sys_done_force=0', text)
        with self.assertRaises(ValueError):
            BUILD.runtime_text(original, 'guessed')

    def test_IRQ_and_TTY_atomic_paths_only_enqueue_and_do_not_request_clock(self):
        source = (ROOT / 'out/pecm30-md-owner-atf-20261210/module/pecm30-md-loader.c').read_text()
        for name in ('ccif_service_irq', 'at_tty_write', 'ccif_pm_suspend_noirq'):
            function = FIXTURE.EXTRACT.actual_function(source, name)
            self.assertNotIn('ccif_publish_doorbell(', function)
            self.assertNotIn('md_src_lock(', function)
            self.assertNotIn('arm_smccc', function)
        drain = FIXTURE.EXTRACT.actual_function(source, 'at_tty_tx_drain')
        self.assertLess(drain.index('spin_unlock_irqrestore'), drain.index('at_send_packet('))
        self.assertLess(drain.index('mutex_lock('), drain.index('at_send_packet('))
        self.assertIn('module_param(md_src_lock_en, uint, 0444)', source)

    def test_actual_controller_saves_terminal_success_and_stops_audit_timer(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory) / 'once'), \
                patch.object(MANAGED, 'hardware', return_value=(SOURCE, device)), patch.object(MANAGED, 'preflight', return_value=device.original):
            result = MANAGED.run(execute=True)
            self.assertEqual(result['state'], 'same-owner-generation3-managed-source-and-native-registration-verified')
            saved = json.loads((MANAGED.EVIDENCE / 'result.json').read_text())
            self.assertEqual(saved, result)
            self.assertIn(('systemctl', 'stop', MANAGED.TIMER + '.timer'), device.history)
            self.assertEqual(MANAGED.run(audit_only=True)['state'], 'managed-source-already-terminal-no-replay')

    def test_actual_controller_records_failure_and_exactly_one_disabled_fallback(self):
        device = Hardware()
        device.failed_runtime = True
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory) / 'once'), \
                patch.object(MANAGED, 'hardware', return_value=(SOURCE, device)), patch.object(MANAGED, 'preflight', return_value=device.original):
            result = MANAGED.run(execute=True)
            self.assertEqual(result['state'], 'managed-source-failed-ordered-source-disabled-fallback-registered')
            self.assertEqual((device.releases, device.runtime_starts), (2, 2))
            self.assertIn('injected managed generation get timeout', result['managed_error'])
            self.assertEqual(json.loads((MANAGED.EVIDENCE / 'after.json').read_text())['owner']['fault_events'], '1')

    def test_independent_audit_never_replays_an_uncertain_ordered_action(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(MANAGED, 'EVIDENCE', Path(directory)), \
                patch.object(MANAGED, 'hardware', return_value=(SOURCE, device)):
            (Path(directory) / 'original-detach-MD-attempt.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'uncertain completion'):
                MANAGED.run(audit_only=True)
            self.assertEqual(device.history, [])
            self.assertFalse(json.loads((Path(directory) / 'watchdog-uncertain-state.json').read_text())['hardware_mutated'])


class ActualManagedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-managed-source-v2.tar.gz'
        if MANAGED.digest(path) != 'a4bd11b327fa99596bb326d21869ad1635e558ee8ed7af44f809adbca24885f8':
            raise ValueError('actual managed-source attempt and fallback archive changed')
        cls.archive = tarfile.open(path, 'r:gz')
        cls.addClassCleanup(cls.archive.close)
        cls.prefix = 'var/lib/pecm30-creg-state-20261210/managed-source-v1/attempt-' + MANAGED.BOOT_ID + '/'
        cls.frozen = load('managed_source_actual_execution', 'out/pecm30-managed-source-v2-20261210/pecm30-managed-source-once.py')

    def read(self, name):
        return self.archive.extractfile(self.prefix + name).read().decode()

    def document(self, name):
        return json.loads(self.read(name))

    def test_actual_busy_owner_passes_new_startup_gate_but_not_final_idle_acceptance(self):
        owner = self.document('managed-failure.json')['snapshot']['owner']
        context = self.document('managed-start.json')
        self.assertEqual((owner['stage'], owner['fault_events'], owner['source_error']), ('6', '0', '0'))
        self.assertEqual((owner['source_pending'], owner['source_requests_on'], owner['source_requests_off']), ('Y', '4938', '4937'))
        MANAGED.verify_starting_owner(owner, context)
        with self.assertRaises(ValueError):
            MANAGED.verify_online_owner(owner, context)

    def test_startup_gate_still_rejects_hardware_faults_unknown_references_and_missing_requests(self):
        owner = self.document('managed-failure.json')['snapshot']['owner']
        context = self.document('managed-start.json')
        for name, value in (('source_error', '-110'), ('fault_events', '1'), ('generation', '4'), ('refcnt', '3'),
                            ('source_requests_on', '0'), ('source_requests_off', '0'), ('source_users', '4')):
            with self.subTest(field=name), self.assertRaises(ValueError):
                MANAGED.verify_starting_owner({**owner, name: value}, context)

    def test_actual_classifier_preserves_rejection_and_proves_5300_balanced_pairs_and_fallback(self):
        result = OBSERVER.classify(self.frozen, SOURCE, self.read)
        self.assertEqual(result['generation3_completed_source_pairs'], 5300)
        self.assertEqual(result['hardware_source_faults'], 0)
        self.assertFalse(result['managed_native_registration_verified'])
        self.assertTrue(result['source_disabled_fallback_registered'])
        self.assertEqual((result['generation'], result['released_generation']), (4, 3))

    def test_actual_cold_reset_and_zero_resource_references_precede_both_releases(self):
        completed = self.document('result.json')['completed']
        for phase, generation in (('original', 2), ('fallback', 3)):
            released = self.document(phase + '-released.json')
            SOURCE.verify_MD_off(released['registers'])
            SOURCE.verify_SCP_reset(released['registers'])
            SOURCE.verify_source_idle(released['registers'])
            self.assertEqual(released['owner']['released_generation'], str(generation))
            self.assertEqual([released['owner'][name] for name in ('clock_enables', 'rail_enables', 'refcnt')], ['0'] * 3)
            self.assertLess(completed.index(phase + '-drop-scp_pwr2'), completed.index(phase + '-release-owner-generation-' + str(generation)))
        cold = self.document('fallback-cold-before-release.json')['owner']
        self.assertEqual((cold['source_requests_on'], cold['source_requests_off'], cold['source_pending']), ('5300', '5300', 'N'))

    def test_zero_driver_counters_are_a_new_epoch_not_a_reset_of_kernel_or_original_MM_history(self):
        before, after = self.document('before.json'), self.document('fallback-online.json')
        runtime = self.document('fallback-start/runtime/ccif-event-status.json')
        self.assertEqual(before['stats'], after['stats'])
        self.assertEqual(after['stats']['success'], '17')
        for name in ('svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count'):
            self.assertEqual(runtime[name], '0')
        self.assertEqual(before['invariants']['owners']['ModemManager']['NRestarts'], '1')
        self.assertEqual(after['owners']['ModemManager']['NRestarts'], '0')
        self.assertNotEqual(before['invariants']['owners']['ModemManager']['MainPID'], after['owners']['ModemManager']['MainPID'])
        self.assertEqual(after['owner']['generation'], '4')

    def test_current_observer_default_and_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['fallback']), patch.object(OBSERVER, 'hardware') as hardware, patch('builtins.print'):
            OBSERVER.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['fallback', '--execute']), patch.object(OBSERVER, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                OBSERVER.main()
            hardware.assert_not_called()

    def test_frozen_deployed_controller_is_not_silently_replaced_with_local_sampling_fix(self):
        name = 'var/lib/pecm30-creg-state-20261210/managed-source-v1/pecm30-managed-source-once.py'
        content = self.archive.extractfile(name).read()
        self.assertEqual(MANAGED.hashlib.sha256(content).hexdigest(), OBSERVER.CONTROLLER_HASH)
        self.assertEqual(MANAGED.digest(Path(self.frozen.__file__)), OBSERVER.CONTROLLER_HASH)
        self.assertNotIn(b'def verify_starting_owner(', content)

    def test_tampered_actual_outcome_is_not_reclassified_as_managed_success(self):
        changed = self.document('result.json')
        changed['state'] = 'same-owner-generation3-managed-source-and-native-registration-verified'
        with self.assertRaises(ValueError):
            OBSERVER.classify(self.frozen, SOURCE, lambda name: json.dumps(changed) if name == 'result.json' else self.read(name))


if __name__ == '__main__':
    unittest.main()
