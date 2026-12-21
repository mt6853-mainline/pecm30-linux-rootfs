#!/usr/bin/env python3
"""Execute the real new stage controller against fake hardware; never suspend the host or open AT ports."""

import copy
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SERIES = load('logind_series_test', 'scripts/pecm30-logind-radio-series.py')
PM = load('logind_series_real_PM', 'scripts/pecm30-radio-pm-test.py')
BASE = load('logind_series_real_backend', 'scripts/pecm30-logind-radio-test.py')
JOURNAL = load('logind_series_real_journal', 'scripts/pecm30-logind-radio-journal.py')
DEEP = load('logind_series_real_RTC', 'scripts/pecm30-radio-deep-test.py')


class Environment:
    def __init__(self, directory, stage):
        self.directory, self.stage = directory, stage
        self.core, self.device, self.reader, self.backend = (MagicMock() for unused in range(4))
        self.core.RADIO = directory / 'radio'
        self.core.PARAMETERS = Path('/parameters')
        self.core.digest.return_value = SERIES.MANIFEST_HASH
        self.core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
        self.device.radio.identity.return_value = SERIES.BOOT_ID
        self.exposed = self.sent = self.sleep_live = self.foreign_alarm = False
        self.request_error = None
        self.become_live_when_requested = False
        self.commands = []
        self.backend.CONTROL = directory / 'control'
        self.backend.TARGETS = BASE.TARGETS
        self.backend.prepare_targets.side_effect = self.prepare
        self.backend.expose_targets.side_effect = self.expose
        self.backend.remove_targets.side_effect = self.remove
        self.backend.property_value.side_effect = self.property_value
        self.backend.command.side_effect = self.command
        self.backend.capture.side_effect = self.capture
        self.backend.native_resume.side_effect = BASE.native_resume
        self.values = {PM.PM_TEST: '[none] devices platform processors core', PM.ALARM: '',
                       '/sys/power/mem_sleep': 's2idle [deep]', '/sys/devices/system/cpu/online': '0-7',
                       '/sys/class/rtc/rtc0/since_epoch': '1000', '/sys/power/pm_wakeup_irq': '133',
                       '/parameters/svc_pm_attempts': '11',
                       '/proc/interrupts': '151: 8 0 0 0 0 0 0 0 mt6358-irq 64 Edge mt6397-rtc'}
        self.values.update({str(PM.PARAMETERS / name): '10' for name in
                            ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events')})
        self.reader.read.side_effect = lambda path: self.values[str(path)]
        self.reader.write.side_effect = self.write
        parameters = {**PM.EXPECTED, **{name: '11' for name in PM.COUNTERS}, 'at_tty_tx_sent_bytes': '100'}
        parameters.update(svc_pm_refused='0', svc_pm_noirq_count='8')
        self.before = {'parameters': parameters, 'modem': {'dbus-path': '/org/freedesktop/ModemManager1/Modem/1',
            'generic': {'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none', 'signal-quality': {'recent': 'yes', 'value': '88'}}},
            'invariants': {'owners': {'ModemManager': {'MainPID': '68345', 'NRestarts': '1'}},
                           'records': {}, 'persistent_owner': {'generation': '2'}},
            'stats': {'success': '11', 'fail': '0'}}
        self.after = copy.deepcopy(self.before)
        for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes'):
            self.after['parameters'][name] = '12'
        self.after['parameters'].update(svc_pm_noirq_count='9', at_tty_tx_sent_bytes='200')
        self.after['stats']['success'] = '12'
        self.after['modem']['dbus-path'] = '/org/freedesktop/ModemManager1/Modem/2'

    def prepare(self, core, *, runtime, control):
        runtime.mkdir()
        ownership = {'boot_id': SERIES.BOOT_ID, 'targets': dict.fromkeys(BASE.TARGETS)}
        (runtime / 'target-ownership.json').write_text(json.dumps(ownership))
        return ownership

    def expose(self, ownership, *, runtime, control):
        self.exposed = True

    def remove(self, ownership, *, runtime, control):
        self.exposed = False

    def write(self, path, value):
        self.values[str(path)] = '[' + value + '] none devices platform processors core' if path == PM.PM_TEST else str(value)

    def property_value(self, unit, name):
        if name == 'LoadState':
            return 'loaded' if self.exposed else 'masked'
        if name == 'FragmentPath':
            return str(self.backend.CONTROL / unit)
        if name == 'ActiveState':
            return 'activating' if self.sleep_live else 'inactive'
        if name == 'Result':
            return 'success'
        raise AssertionError((unit, name))

    def command(self, arguments, timeout=30):
        self.commands.append(arguments)
        if 'Suspend' in arguments:
            self.sent = True
            if self.request_error:
                self.sleep_live = self.become_live_when_requested
                raise self.request_error
            self.values['/parameters/svc_pm_attempts'] = '12'
            if self.stage in ('rtc-30s', 'rtc-120s', 'rtc-300s'):
                self.values[PM.ALARM] = ''
                self.values['/proc/interrupts'] = '151: 9 0 0 0 0 0 0 0 mt6358-irq 64 Edge mt6397-rtc'
            if self.foreign_alarm:
                self.values[PM.ALARM] = '9999'
            return ''
        if 'CanSuspend' in arguments:
            return 's "yes"'
        if 'PreparingForSleep' in arguments:
            return 'b true' if self.sleep_live else 'b false'
        if arguments[0] == 'journalctl':
            if '-n' in arguments:
                return json.dumps({'__CURSOR': 'sealed-before-cursor'})
            if '-u' in arguments:
                invocation = '448a825062fd4ba3b312eb76950f83af'
                messages = ("Successfully froze unit 'user.slice'.", "Performing sleep operation 'suspend'...",
                            "System returned from sleep operation 'suspend'.", "Successfully thawed unit 'user.slice'.")
                records = [{'_SYSTEMD_UNIT': 'systemd-suspend.service', '_SYSTEMD_INVOCATION_ID': invocation,
                            'MESSAGE': message} for message in messages]
                records.append({'INVOCATION_ID': invocation, 'MESSAGE': 'Finished System Suspend.'})
                return '\n'.join(map(json.dumps, records))
            return '\n'.join(('system is about to suspend', 'ready to sleep; dropping inhibitor', 'system is resuming',
                'native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged'))
        return ''

    def capture(self, core, device, pm, reader, previous):
        return copy.deepcopy(self.after if self.sent else self.before)


class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.evidence_patch = patch.object(SERIES, 'EVIDENCE', self.directory / 'evidence')
        self.evidence_patch.start()
        self.addCleanup(self.evidence_patch.stop)
        SERIES.EVIDENCE.mkdir()
        self.sync_patch = patch.object(SERIES.os, 'sync')
        self.sync_patch.start()
        self.addCleanup(self.sync_patch.stop)

    def cycle(self, environment, elapsed_seconds=23):
        current = SERIES.context(environment.stage)
        current['runtime'] = self.directory / 'runtime'
        points = [{'monotonic_ns': 100_000_000_000, 'boottime_ns': 100_000_000_000},
                  {'monotonic_ns': 102_000_000_000, 'boottime_ns': (102 + elapsed_seconds) * 1_000_000_000}]
        with patch.object(SERIES, 'context', return_value=current), patch.object(SERIES, 'clocks', side_effect=points):
            return SERIES.cycle(environment.core, environment.device, PM, environment.reader, environment.backend,
                                JOURNAL, DEEP, environment.before, environment.stage, 'predecessor-hash')

    def test_actual_debug_cycle_has_one_request_fresh_resume_and_explicit_runtime_paths(self):
        environment = Environment(self.directory, 'platform')
        after, result = self.cycle(environment, 0)
        self.assertEqual(result['state'], 'standard-logind-platform-debug-and-fresh-native-EREG5-verified')
        self.assertFalse(result['real_sleep_verified'])
        self.assertEqual(sum('Suspend' in arguments for arguments in environment.commands), 1)
        self.assertEqual(after['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/2')
        self.assertEqual(environment.backend.prepare_targets.call_args.kwargs['runtime'], self.directory / 'runtime')
        self.assertEqual(PM.selected(environment.values[PM.PM_TEST]), 'none')
        self.assertEqual(environment.values[PM.ALARM], '0')
        self.assertFalse(environment.exposed)
        timer = next(arguments for arguments in environment.commands if arguments[0] == 'systemd-run')
        self.assertIn('--cleanup-stage', timer)
        self.assertIn('platform', timer)

    def test_actual_RTC_cycle_verifies_before_modem_reprobe_and_has_no_manual_start(self):
        environment = Environment(self.directory, 'rtc-30s')
        after, result = self.cycle(environment)
        self.assertTrue(result['real_sleep_verified'])
        self.assertEqual(result['observed_suspended_ns'], 23_000_000_000)
        self.assertTrue(result['RTC_full_window_verified'])
        self.assertFalse(any('restart' in arguments or 'start' in arguments for arguments in environment.commands))

    def test_core_debug_clock_gap_is_not_credited_as_real_sleep(self):
        environment = Environment(self.directory, 'core')
        after, result = self.cycle(environment, 5)
        self.assertEqual(result['observed_suspended_ns'], 5_000_000_000)
        self.assertFalse(result['real_sleep_verified'])
        self.assertFalse(result['RTC_full_window_verified'])

    def test_long_cycle_uses_new_campaign_in_its_independent_callback(self):
        try:
            SERIES.configure_campaign('v16')
            SERIES.EVIDENCE = self.directory / 'evidence'
            environment = Environment(self.directory, 'rtc-300s')
            after, result = self.cycle(environment, 295)
            self.assertTrue(result['RTC_full_window_verified'])
            self.assertEqual(result['observed_suspended_ns'], 295_000_000_000)
            timer = next(arguments for arguments in environment.commands if arguments[0] == 'systemd-run')
            self.assertIn('v16', timer)
            self.assertIn('rtc-300s', timer)
            self.assertEqual(sum('Suspend' in arguments for arguments in environment.commands), 1)
        finally:
            SERIES.configure_campaign('v14')

    def test_ENODATA_for_optional_wake_irq_does_not_erase_a_successful_debug_cycle(self):
        environment = Environment(self.directory, 'platform')
        original_read = environment.reader.read.side_effect

        def read(path):
            if str(path) == '/sys/power/pm_wakeup_irq':
                raise OSError(61, 'No data available')
            return original_read(path)

        environment.reader.read.side_effect = read
        after, result = self.cycle(environment, 0)
        self.assertEqual(result['state'], 'standard-logind-platform-debug-and-fresh-native-EREG5-verified')
        observation = json.loads((SERIES.EVIDENCE / 'platform/returned-observation.json').read_text())
        self.assertEqual(observation['wake_irq_observation'], {'irq': None, 'errno': 61})

    def test_early_wake_is_preserved_but_native_recovery_is_not_erased(self):
        environment = Environment(self.directory, 'rtc-30s')
        with self.assertRaisesRegex(ValueError, 'ended too early'):
            self.cycle(environment, 1)
        result = json.loads((SERIES.EVIDENCE / 'rtc-30s/result.json').read_text())
        self.assertFalse(result['real_sleep_verified'])
        self.assertTrue(result['hardware_and_native_resume_verified'])
        self.assertEqual(result['observed_suspended_ns'], 1_000_000_000)
        self.assertEqual(sum('Suspend' in arguments for arguments in environment.commands), 1)

    def test_foreign_RTC_is_not_cleared_and_no_second_sleep_is_requested(self):
        environment = Environment(self.directory, 'rtc-30s')
        environment.foreign_alarm = True
        with self.assertRaisesRegex(ValueError, 'owned by someone else'):
            self.cycle(environment)
        self.assertEqual(environment.values[PM.ALARM], '9999')
        self.assertEqual(sum('Suspend' in arguments for arguments in environment.commands), 1)

    def test_live_action_preserves_debug_and_RTC_even_when_request_observation_times_out(self):
        environment = Environment(self.directory, 'platform')
        environment.request_error = TimeoutError('original action observation timed out')
        environment.become_live_when_requested = True
        with self.assertRaises(TimeoutError):
            self.cycle(environment)
        self.assertEqual(PM.selected(environment.values[PM.PM_TEST]), 'platform')
        self.assertEqual(environment.values[PM.ALARM], '1090')
        self.assertFalse(environment.exposed)
        self.assertEqual(sum('Suspend' in arguments for arguments in environment.commands), 1)

    def test_missing_RTC_delivery_cannot_be_saved_by_late_irq_during_reprobe(self):
        observation = {'before': {'boottime_ns': 0, 'monotonic_ns': 0},
                       'after': {'boottime_ns': 32_000_000_000, 'monotonic_ns': 2_000_000_000},
                       'remaining_seconds': 30, 'RTC_child_IRQ_before': 1, 'RTC_child_IRQ_after': 1, 'alarm_after': '1030'}
        with self.assertRaisesRegex(ValueError, 'before modem reprobe'):
            SERIES.verify_returned_sleep(observation)

    def test_stop_on_first_failed_stage_and_never_execute_later_stage(self):
        core, device, pm, reader, backend, journal, deep = (MagicMock() for unused in range(7))

        @contextmanager
        def locked():
            yield

        device.lock = locked
        directory = self.directory / 'series-once'
        calls = []

        def executor(*arguments):
            stage = arguments[-2]
            calls.append(stage)
            if stage == 'processors':
                raise ValueError('actual stage refused')
            return {'stats': {'success': '12'}}, {'state': 'verified'}

        core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
        with patch.object(SERIES, 'EVIDENCE', directory), patch.object(SERIES, 'preflight', return_value={}):
            with self.assertRaisesRegex(ValueError, 'actual stage refused'):
                SERIES.run(core, device, pm, reader, backend, journal, deep, True, executor)
        self.assertEqual(calls, ['platform', 'processors'])
        self.assertEqual(json.loads((directory / 'result.json').read_text())['completed'], ['platform'])

    def test_owner_counter_or_object_drift_is_not_accepted_between_stages(self):
        environment = Environment(self.directory, 'platform')
        SERIES.continuous(PM, environment.before, environment.before)
        for field in ('owner', 'counter', 'object'):
            changed = copy.deepcopy(environment.before)
            if field == 'owner':
                changed['invariants']['persistent_owner']['generation'] = '3'
            elif field == 'counter':
                changed['parameters']['svc_pm_attempts'] = '12'
            else:
                changed['modem']['dbus-path'] += '2'
            with self.subTest(field=field), self.assertRaises(ValueError):
                SERIES.continuous(PM, environment.before, changed)

    def test_default_and_wrong_boot_are_hardware_free(self):
        with patch('sys.argv', ['series']), patch.object(SERIES, 'load') as loader, patch('builtins.print'):
            SERIES.main()
            loader.assert_not_called()

    def test_new_current_accessor_and_platform_witness_defaults_are_hardware_free(self):
        for filename, entrypoint in (('pecm30-logind-series-live.py', 'hardware'), ('pecm30-logind-platform-observe-once.py', 'run')):
            module = load('logind_series_default_' + filename, 'scripts/' + filename)
            with patch('sys.argv', ['live']), patch.object(module, entrypoint) as hardware, patch('builtins.print'):
                module.main()
                hardware.assert_not_called()
            with patch('sys.argv', ['live', '--execute']), patch.object(module, entrypoint) as hardware:
                with self.assertRaises(SystemExit):
                    module.main()
                hardware.assert_not_called()

    def test_new_campaign_has_separate_names_and_cannot_repeat_platform(self):
        try:
            SERIES.configure_campaign('v15')
            self.assertEqual(SERIES.PLAN, ('processors', 'core', 'rtc-30s'))
            self.assertEqual((SERIES.INITIAL_PM, SERIES.INITIAL_NOIRQ), ('12', '9'))
            self.assertIn('logind-series-v15-', str(SERIES.EVIDENCE))
            self.assertIn('logind-platform-witness-v14-', str(SERIES.PREDECESSOR))
            self.assertIn('v15-processors', str(SERIES.context('processors')['runtime']))
            with self.assertRaises(ValueError):
                SERIES.context('platform')
        finally:
            SERIES.configure_campaign('v14')
        self.assertEqual((SERIES.INITIAL_PM, SERIES.INITIAL_NOIRQ), ('11', '8'))
        self.assertEqual(SERIES.PLAN[0], 'platform')

    def test_long_campaign_is_bound_to_accepted_PM15_and_cannot_repeat_old_stages(self):
        try:
            SERIES.configure_campaign('v16')
            self.assertEqual((SERIES.INITIAL_PM, SERIES.INITIAL_NOIRQ), ('15', '12'))
            self.assertEqual(SERIES.PLAN, ('rtc-120s', 'rtc-300s'))
            self.assertEqual(SERIES.context('rtc-120s')['seconds'], 120)
            self.assertEqual(SERIES.context('rtc-300s')['seconds'], 300)
            self.assertEqual(SERIES.context('rtc-300s')['debug'], 'none')
            self.assertIn('logind-series-v15-', str(SERIES.PREDECESSOR))
            self.assertIn('logind-series-live.py', str(SERIES.FACTORY))
            with self.assertRaises(ValueError):
                SERIES.context('rtc-30s')
        finally:
            SERIES.configure_campaign('v14')
        self.assertIn('logind-tools-v13', str(SERIES.FACTORY))
        with patch('sys.argv', ['series', '--execute']), patch.object(SERIES, 'load') as loader:
            with self.assertRaises(SystemExit):
                SERIES.main()
            loader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
