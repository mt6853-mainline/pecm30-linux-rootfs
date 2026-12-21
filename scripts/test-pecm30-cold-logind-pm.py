#!/usr/bin/env python3
"""Test actual-cold-boot PM continuity, RTC evidence and guarded cleanup without touching hardware."""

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


CONTROL = load('test_actual_cold_logind', ROOT / 'scripts/pecm30-cold-logind-pm.py')
PM = load('test_actual_cold_logind_counters', ROOT / 'scripts/pecm30-radio-pm-test.py')
BACKEND = load('test_actual_cold_logind_native', ROOT / 'scripts/pecm30-logind-radio-test.py')
JOURNAL = load('test_actual_cold_logind_journal', ROOT / 'scripts/pecm30-logind-radio-journal.py')
STATE = load('test_actual_cold_logind_state', ROOT / 'scripts/pecm30-cold-logind-state.py')
COLD = load('test_actual_cold_logind_original_boot', ROOT / 'scripts/pecm30-source-cold-state.py')
SOURCE = load('test_actual_cold_logind_source_policy', ROOT / 'scripts/pecm30-source-policy.py')
MM_JOURNAL = '\n'.join(('system is about to suspend', 'ready to sleep; dropping inhibitor', 'system is resuming',
                        'native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged'))
INVOCATION = '448a825062fd4ba3b312eb76950f83af'
SLEEP_MESSAGES = ("Successfully froze unit 'user.slice'.", "Performing sleep operation 'suspend'...",
                  "System returned from sleep operation 'suspend'.", "Successfully thawed unit 'user.slice'.")
SLEEP_RECORDS = [{'_SYSTEMD_UNIT': 'systemd-suspend.service', '_SYSTEMD_INVOCATION_ID': INVOCATION, 'MESSAGE': message}
                 for message in SLEEP_MESSAGES]
SLEEP_RECORDS.append({'INVOCATION_ID': INVOCATION, 'MESSAGE': 'Finished System Suspend.'})
SLEEP_JOURNAL = '\n'.join(map(json.dumps, SLEEP_RECORDS))


def snapshots(stage='core'):
    before = {'parameters': {**PM.EXPECTED, **{name: '0' for name in PM.COUNTERS}, 'at_tty_tx_sent_bytes': '100'},
              'stats': {'success': '0', 'fail': '0', 'failed_resume': '0'},
              'source': {'owner': {'source_requests_on': '9029'}},
              'invariants': {'owners': {'ModemManager': ['2896', '4297']}, 'generation': '1'},
              'modem': {'dbus-path': '/org/freedesktop/ModemManager1/Modem/0',
                        'generic': {'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none'}}}
    after = copy.deepcopy(before)
    for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes'):
        after['parameters'][name] = '1'
    after['parameters']['svc_pm_noirq_count'] = '0' if stage == 'devices' else '1'
    after['parameters']['at_tty_tx_sent_bytes'] = '200'
    after['stats']['success'] = '1'
    after['source']['owner']['source_requests_on'] = '9100'
    after['modem']['dbus-path'] = '/org/freedesktop/ModemManager1/Modem/1'
    return before, after


def observations():
    return ({'clock': {'monotonic_ns': 0, 'boottime_ns': 0}, 'RTC_child_IRQ': 7, 'remaining_seconds': 28},
            {'clock': {'monotonic_ns': 8_000_000_000, 'boottime_ns': 34_000_000_000},
             'RTC_child_IRQ': 8, 'alarm': ''})


class CycleFixture:
    def __init__(self, directory, stage):
        self.directory = Path(directory)
        self.current = {**CONTROL.context(stage), 'directory': self.directory / 'stage', 'runtime': self.directory / 'runtime'}
        self.factory, self.core, self.device, self.reader, self.backend, self.deep = (MagicMock() for unused in range(6))
        self.factory.MANIFEST_HASH = 'actual-cold-manifest'
        self.factory.OWNERS = {'ModemManager': ('2896', '4297')}
        self.core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
        self.before, self.after = snapshots(stage)
        self.reader.snapshot.side_effect = [self.before, self.after]
        self.reader.parameters.return_value = self.after['parameters']
        self.reader.read.side_effect = self.read
        self.reader.write.side_effect = self.write
        self.backend.command.side_effect = self.command
        self.backend.property_value.side_effect = self.property_value
        self.backend.CONTROL = self.directory / 'control'
        self.backend.TARGETS = BACKEND.TARGETS
        self.backend.native_resume.side_effect = BACKEND.native_resume
        self.operations = []
        self.selected = 'none'
        self.alarm = ''
        self.sent = False
        self.request_error = None

    def read(self, path):
        if path == PM.PM_TEST:
            return '[' + self.selected + '] none devices platform processors core'
        if path == PM.ALARM:
            return self.alarm
        if str(path).endswith('since_epoch'):
            return '1000'
        if str(path).endswith('svc_pm_attempts'):
            return '1' if self.sent else '0'
        raise AssertionError(path)

    def write(self, path, value):
        self.operations.append(('write', path, value))
        if path == PM.PM_TEST:
            self.selected = value
        elif path == PM.ALARM:
            self.alarm = str(value)
        else:
            raise AssertionError((path, value))

    def property_value(self, unit, name):
        if name == 'LoadState':
            return 'loaded'
        if name == 'FragmentPath':
            return str(self.backend.CONTROL / unit)
        if name == 'ActiveState':
            return 'inactive'
        if name == 'Result':
            return 'success'
        raise AssertionError((unit, name))

    def command(self, arguments, timeout=30):
        self.operations.append(('command', arguments))
        if 'Suspend' in arguments:
            self.sent = True
            if self.request_error:
                raise self.request_error
            return ''
        if 'PreparingForSleep' in arguments:
            return 'b false'
        if 'CanSuspend' in arguments:
            return 's "yes"'
        if arguments[0] == 'journalctl':
            if '-n' in arguments:
                return json.dumps({'__CURSOR': 'actual-cold-cursor'})
            return SLEEP_JOURNAL if '-u' in arguments else MM_JOURNAL
        return ''

    def run(self, returned=None):
        armed, normal_returned = observations()
        armed['alarm'] = str(1000 + self.current['seconds'])
        armed['remaining_seconds'] = self.current['seconds']
        if returned is None:
            returned = normal_returned
        with patch.object(CONTROL, 'context', return_value=self.current), patch.object(CONTROL, 'quiescent'), \
                patch.object(CONTROL, 'cleanup') as cleanup, patch.object(CONTROL, 'observation', side_effect=[armed, returned]), \
                patch.object(CONTROL.os, 'sync'):
            try:
                return CONTROL.cycle(self.factory, self.core, self.device, PM, self.reader, self.backend, JOURNAL, self.deep,
                                     self.before, self.current['stage'], 'actual-predecessor')
            finally:
                self.cleanup_calls = cleanup.call_count


class ColdLogindTests(unittest.TestCase):
    def test_default_and_wrong_boot_never_load_hardware(self):
        with patch('sys.argv', ['cold-logind']), patch.object(CONTROL, 'dependencies') as dependencies, patch('builtins.print'):
            CONTROL.main()
            dependencies.assert_not_called()
        with patch('sys.argv', ['cold-logind', '--execute']), patch.object(CONTROL, 'dependencies') as dependencies:
            with self.assertRaises(SystemExit):
                CONTROL.main()
            dependencies.assert_not_called()

    def test_fixed_plan_has_no_old_boot_or_data_reset_operations(self):
        self.assertEqual(CONTROL.BOOT_ID, '86fddef6-2174-497c-8e7f-bdc8b8f74797')
        self.assertEqual(CONTROL.PLAN, ('devices', 'platform', 'processors', 'core', 'rtc-30s', 'rtc-120s'))
        self.assertEqual(CONTROL.digest(ROOT / 'scripts/pecm30-source-cold-state.py'), CONTROL.FACTORY_HASH)
        for stage in CONTROL.PLAN:
            context = CONTROL.context(stage)
            self.assertIn('86fddef6', context['timer'])
            self.assertEqual(context['debug'], 'none' if stage.startswith('rtc-') else stage)
        with self.assertRaises(ValueError):
            CONTROL.context('rtc-600s')

    def test_source_counters_are_not_frozen_or_cleared(self):
        before, current = snapshots()
        current = copy.deepcopy(before)
        current['source']['owner']['source_requests_on'] = '9040'
        CONTROL.continuous(PM, before, current)
        current['source']['owner']['source_requests_on'] = '0'
        with self.assertRaises(ValueError):
            CONTROL.continuous(PM, before, current)

    def test_unknown_PM_native_object_or_resource_changes_are_not_accepted(self):
        before, unused = snapshots()
        for section, name, value in (('parameters', 'svc_pm_attempts', '1'), ('stats', 'success', '1'),
                                      ('invariants', 'generation', '2'), ('modem', 'dbus-path', '/Modem/1')):
            current = copy.deepcopy(before)
            current[section][name] = value
            with self.subTest(section=section), self.assertRaises(ValueError):
                CONTROL.continuous(PM, before, current)

    def test_four_debug_stages_have_exact_deltas_and_are_not_real_sleep(self):
        armed, returned = observations()
        for stage in CONTROL.PLAN[:4]:
            before, after = snapshots(stage)
            result = CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context(stage),
                                    MM_JOURNAL, SLEEP_JOURNAL, returned, armed)
            self.assertFalse(result['real_sleep_verified'])
            self.assertFalse(result['RTC_full_window_verified'])
            self.assertEqual(result['native_EREG_post_resume_readback'], 5)
            self.assertEqual(result['systemd_sleep_invocation'], INVOCATION)

    def test_real_sleep_requires_actual_clock_gap_child_IRQ_and_consumed_alarm(self):
        before, after = snapshots()
        armed, returned = observations()
        result = CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('rtc-30s'),
                                MM_JOURNAL, SLEEP_JOURNAL, returned, armed)
        self.assertTrue(result['real_sleep_verified'])
        self.assertEqual(result['observed_suspended_ns'], 26_000_000_000)
        for name, value in (('clock', {'monotonic_ns': 8_000_000_000, 'boottime_ns': 9_000_000_000}),
                            ('RTC_child_IRQ', 7), ('alarm', '1028')):
            invalid = copy.deepcopy(returned)
            invalid[name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('rtc-30s'),
                               MM_JOURNAL, SLEEP_JOURNAL, invalid, armed)

    def test_unrelated_wakeup_IRQ_ENODATA_does_not_invalidate_real_RTC_proof(self):
        before, after = snapshots()
        armed, returned = observations()
        returned['wake_irq'] = {'irq': None, 'errno': 61}
        result = CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('rtc-30s'),
                                MM_JOURNAL, SLEEP_JOURNAL, returned, armed)
        self.assertTrue(result['RTC_full_window_verified'])

    def test_native_readback_invocation_source_and_kernel_failures_are_rejected(self):
        before, after = snapshots()
        armed, returned = observations()
        with self.assertRaises(ValueError):
            CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('core'),
                           MM_JOURNAL.replace('mode 5', 'mode 3'), SLEEP_JOURNAL, returned, armed)
        with self.assertRaises(ValueError):
            CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('core'),
                           MM_JOURNAL, '', returned, armed)
        for section, name, value in (('parameters', 'svc_pm_refused', '1'), ('stats', 'failed_resume', '1'),
                                      ('modem', 'dbus-path', before['modem']['dbus-path'])):
            invalid = copy.deepcopy(after)
            invalid[section][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                CONTROL.verify(PM, BACKEND, JOURNAL, before, invalid, CONTROL.context('core'),
                               MM_JOURNAL, SLEEP_JOURNAL, returned, armed)
        after['source'] = before['source']
        with self.assertRaises(ValueError):
            CONTROL.verify(PM, BACKEND, JOURNAL, before, after, CONTROL.context('core'),
                           MM_JOURNAL, SLEEP_JOURNAL, returned, armed)

    def cleanup_fixture(self, directory):
        directory = Path(directory)
        current = {'directory': directory / 'evidence', 'runtime': directory / 'runtime', 'debug': 'devices'}
        current['directory'].mkdir()
        current['runtime'].mkdir()
        (current['runtime'] / 'target-ownership.json').write_text(json.dumps(
            {'boot_id': CONTROL.BOOT_ID, 'targets': dict.fromkeys(BACKEND.TARGETS)}))
        (current['directory'] / 'PM-ownership.json').write_text(json.dumps({'original': 'none', 'stage': 'devices'}))
        (current['directory'] / 'alarm-ownership.json').write_text(json.dumps({'epoch': 1090, 'previous': ''}))
        factory, device, reader, backend = (MagicMock() for unused in range(4))
        backend.TARGETS = BACKEND.TARGETS
        backend.CONTROL = directory / 'control'
        backend.command.return_value = 'b false'
        backend.property_value.side_effect = lambda unit, name: 'inactive' if name == 'ActiveState' else 'masked'
        reader.read.side_effect = lambda path: '[devices] none' if path == PM.PM_TEST else '1090'
        return factory, device, reader, backend, current

    def test_live_sleep_cleanup_restores_masks_but_keeps_debug_and_RTC(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            factory, device, reader, backend, current = self.cleanup_fixture(directory)
            backend.property_value.side_effect = lambda unit, name: 'activating' if name == 'ActiveState' else 'masked'
            with patch.object(CONTROL, 'identity') as identity:
                with self.assertRaisesRegex(ValueError, 'retain PM selection'):
                    CONTROL.cleanup(factory, device, PM, reader, backend, current)
                identity.assert_called_once_with(factory, device, native=False)
            backend.remove_targets.assert_called_once()
            reader.write.assert_not_called()

    def test_foreign_RTC_or_PM_is_never_cleared(self):
        for foreign in ('PM', 'RTC'):
            with self.subTest(foreign=foreign), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                factory, device, reader, backend, current = self.cleanup_fixture(directory)
                reader.read.side_effect = lambda path: ('[core] none' if foreign == 'PM' else '[devices] none') \
                    if path == PM.PM_TEST else '9999'
                with patch.object(CONTROL, 'identity'), self.assertRaisesRegex(ValueError, 'foreign'):
                    CONTROL.cleanup(factory, device, PM, reader, backend, current)
                self.assertNotIn(((PM.ALARM, '0'),), tuple((call.args,) for call in reader.write.call_args_list))

    def test_campaign_stops_after_first_failure_and_never_replays_PM0_reader(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            destination = Path(directory) / 'attempt'
            factory, core, device, initial_reader, reader, backend, journal, deep = (MagicMock() for unused in range(8))
            factory.MANIFEST_HASH = 'actual-cold-manifest'
            reader.snapshot.return_value = snapshots()[0]
            core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
            with patch.object(CONTROL, 'EVIDENCE', destination), patch.object(CONTROL, 'quiescent'), \
                    patch.object(CONTROL, 'BASE', Path(directory)), patch.object(CONTROL, 'digest', return_value='predecessor'), \
                    patch.object(CONTROL, 'cycle', side_effect=ValueError('one hardware failure')) as cycle:
                with self.assertRaisesRegex(ValueError, 'one hardware failure'):
                    CONTROL.run(factory, core, device, PM, initial_reader, reader, backend, journal, deep, execute=True)
            initial_reader.snapshot.assert_called_once()
            cycle.assert_called_once()
            result = json.loads((destination / 'result.json').read_text())
            self.assertEqual(result['completed'], [])
            self.assertEqual(result['state'], 'failed-stop-no-retry-no-later-stage')
            self.assertFalse(result['data_enabled'])
            self.assertFalse(result['MD_reset'])

    def test_actual_cycle_records_one_native_sleep_and_correct_new_boot_PID(self):
        for stage in ('devices', 'core', 'rtc-30s'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                fixture = CycleFixture(directory, stage)
                self.assertEqual(fixture.run(), fixture.after)
                commands = [entry[1] for entry in fixture.operations if entry[0] == 'command']
                requests = [arguments for arguments in commands if 'Suspend' in arguments]
                self.assertEqual(len(requests), 1)
                self.assertTrue(any('_PID=2896' in arguments for arguments in commands))
                self.assertFalse(any('_PID=68345' in arguments for arguments in commands))
                result = json.loads((fixture.current['directory'] / 'result.json').read_text())
                self.assertEqual(result['state'], 'cold-source-standard-logind-' + stage + '-verified')
                self.assertEqual(result['real_sleep_verified'], stage.startswith('rtc-'))
                self.assertFalse(result['data_enabled'])
                self.assertEqual(fixture.cleanup_calls, 2)
                first_write = next(index for index, entry in enumerate(fixture.operations) if entry[0] == 'write')
                timer = next(index for index, entry in enumerate(fixture.operations)
                             if entry[0] == 'command' and entry[1][0] == 'systemd-run')
                self.assertLess(timer, first_write)

    def test_ambiguous_request_and_early_wake_preserve_failure_without_second_request(self):
        for failure in ('ambiguous', 'early'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                fixture = CycleFixture(directory, 'rtc-30s')
                returned = None
                if failure == 'ambiguous':
                    fixture.request_error = TimeoutError('original request uncertain')
                else:
                    returned = observations()[1]
                    returned['clock']['boottime_ns'] = 9_000_000_000
                with self.assertRaises((TimeoutError, ValueError)):
                    fixture.run(returned)
                self.assertEqual(sum(entry[0] == 'command' and 'Suspend' in entry[1] for entry in fixture.operations), 1)
                result = json.loads((fixture.current['directory'] / 'result.json').read_text())
                self.assertEqual(result['state'], 'failed-no-retry')
                self.assertFalse(result['real_sleep_verified'])
                self.assertTrue((fixture.current['directory'] / 'kernel.log').is_file())
                self.assertGreaterEqual(fixture.cleanup_calls, 1)


class ActualColdLogindEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-cold-logind-PM-v1.tar.gz'
        if CONTROL.digest(archive) != 'baa5fc94d25eb7e5b1274c47e3c5c5ae99cd7e2fb98fe4d04510e9fbe8e0f5d2':
            raise ValueError('actual cold-logind campaign archive changed')
        prefix = 'var/lib/pecm30-source-coldboot-20261210/'
        with tarfile.open(archive) as container:
            cls.files = {entry.name.removeprefix(prefix): container.extractfile(entry).read()
                         for entry in container if entry.isfile() and entry.name.startswith(prefix)}
        cls.prefix = 'logind-pm-v1-' + CONTROL.BOOT_ID + '/'

    def replay(self, files=None):
        return STATE.replay(CONTROL, COLD, PM, BACKEND, JOURNAL, SOURCE, (files or self.files).__getitem__)

    def changed(self, name, change):
        files = dict(self.files)
        name = self.prefix + name
        value = json.loads(files[name])
        change(value)
        files[name] = json.dumps(value).encode()
        return files

    def test_actual_seal_freezes_all_94_files_and_the_deployed_controller(self):
        seal = {'boot_id': CONTROL.BOOT_ID, 'manifest_sha256': COLD.MANIFEST_HASH,
                'files': {name: STATE.digest(data) for name, data in self.files.items()}}
        self.assertEqual(len(seal['files']), 94)
        self.assertEqual(STATE.digest((json.dumps(seal, indent=2, sort_keys=True) + '\n').encode()), STATE.SEAL_HASH)
        self.assertEqual(seal['files']['logind-tools-v1/pecm30-cold-logind-pm.py'], STATE.CONTROLLER_HASH)
        self.assertEqual(CONTROL.digest(ROOT / 'scripts/pecm30-cold-logind-pm.py'), STATE.CONTROLLER_HASH)

    def test_actual_six_stages_replay_two_real_windows_and_source_generation_one(self):
        accepted, windows = self.replay()
        self.assertEqual(accepted['stats']['success'], '6')
        self.assertEqual(accepted['parameters']['svc_pm_noirq_count'], '5')
        self.assertEqual(accepted['source']['owner']['generation'], '1')
        self.assertEqual(accepted['source']['owner']['source_requests_on'], '13183')
        self.assertEqual(accepted['source']['owner']['source_requests_off'], '13183')
        self.assertEqual(windows, [{'stage': 'rtc-30s', 'observed_suspended_ns': 20979449693},
                                   {'stage': 'rtc-120s', 'observed_suspended_ns': 115288918544}])

    def test_actual_debug_core_five_second_clock_gap_is_never_counted_as_real_sleep(self):
        files = self.changed('core/result.json', lambda value: value.update(real_sleep_verified=True))
        with self.assertRaises(ValueError):
            self.replay(files)

    def test_real_early_wake_missing_child_IRQ_or_native_EREG_readback_are_rejected(self):
        for name, change in (('rtc-120s/returned.json', lambda value: value.update(RTC_child_IRQ=1)),
                             ('rtc-30s/returned.json', lambda value: value['clock'].update(
                                 boottime_ns=value['clock']['monotonic_ns'] + 1)),
                             ('rtc-120s/result.json', lambda value: value.update(native_EREG_post_resume_readback=3))):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.replay(self.changed(name, change))

    def test_unknown_generation_cleared_source_or_old_PM_history_are_rejected(self):
        for name, change in (('platform/before.json', lambda value: value['source']['owner'].update(source_requests_on='0')),
                             ('before.json', lambda value: value['stats'].update(success='22')),
                             ('rtc-30s/after.json', lambda value: value['source']['owner'].update(generation='5'))):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.replay(self.changed(name, change))

    def test_observer_default_and_wrong_boot_never_use_hardware(self):
        with patch('sys.argv', ['state']), patch.object(STATE, 'hardware') as hardware, patch('builtins.print'):
            STATE.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute', '--expect-boot-id', '5521dcea-a22d-451d-85cf-b0f0ea8f848a']), \
                patch.object(STATE, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                STATE.main()
            hardware.assert_not_called()


if __name__ == '__main__':
    unittest.main()
