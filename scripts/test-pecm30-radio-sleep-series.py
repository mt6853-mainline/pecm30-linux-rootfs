#!/usr/bin/env python3
"""Check immutable sleep lineage, strict RTC windows, fresh native recovery and stop-on-first-failure."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SERIES = load('sleep_series', 'pecm30-radio-sleep-series.py')
FIXTURE = load('deep_fixture', 'test-pecm30-radio-deep-test.py')
SINGLE, PM = FIXTURE.DEEP, FIXTURE.PM


class FakeHardware(FIXTURE.FakeHardware):
    def __init__(self):
        super().__init__()
        self.counter = 2
        self.window = 0
        self.values['/sys/power/pm_wakeup_irq'] = '133'
        self.short_cycle = None
        self.current_cycle = 0

    def write(self, path, value):
        if path == '/sys/power/state' and value == 'mem':
            self.current_cycle += 1
            self.counter += 1
            self.window = int(self.values[PM.ALARM]) - int(self.values['/sys/class/rtc/rtc0/since_epoch'])
            self.writes.append((path, value))
            if self.state_error:
                raise OSError('injected real write refusal')
            self.values['/proc/interrupts'] = f'151: {self.counter} 0 0 0 0 0 0 0 mt6358-irq 64 Edge mt6397-rtc'
            if self.fire_alarm:
                self.values[PM.ALARM] = ''
            if self.other_alarm:
                self.values[PM.ALARM] = '9999'
            return
        super().write(path, value)

    def after(self, before):
        after = super().after(before)
        self.before = copy.deepcopy(after)
        return after


class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.hardware = FakeHardware()
        self.initial = self.base / 'initial'
        self.initial.mkdir()
        self.result = {'boot_id': SERIES.BOOT_ID, 'manifest_sha256': PM.MANIFEST_HASH,
                       'state': 'online-MD-deep-RTC-and-native-owners-verified', 'real_sleep_verified': True}
        (self.initial / 'result.json').write_text(json.dumps(self.result))
        (self.initial / 'after.json').write_text(json.dumps(self.hardware.snapshot()))
        self.patches = [patch.object(SERIES, 'INITIAL', self.initial),
                        patch.object(SERIES, 'INITIAL_RESULT_HASH', SERIES.digest(self.initial / 'result.json')),
                        patch.object(SERIES, 'INITIAL_AFTER_HASH', SERIES.digest(self.initial / 'after.json')),
                        patch.object(PM, 'BASE', self.base / 'debug'), patch.object(SERIES.os, 'sync')]
        for context in self.patches:
            context.start()
            self.addCleanup(context.stop)
        (PM.BASE / SERIES.BOOT_ID).mkdir(parents=True)
        self.clock_calls = 0

    def clocks(self):
        self.clock_calls += 1
        if self.clock_calls % 2:
            return {'boottime_ns': 0, 'monotonic_ns': 0}
        window = 1 if self.hardware.short_cycle == self.hardware.current_cycle else self.hardware.window
        return {'boottime_ns': window * 1_000_000_000 + 100_000_000, 'monotonic_ns': 100_000_000}

    def execute(self, execute=True, native=None):
        with patch.object(SINGLE, 'clocks', side_effect=self.clocks), \
                patch.object(SERIES, 'native_progress', side_effect=native) as progress:
            result = SERIES.run(SERIES.BOOT_ID, execute, self.hardware, (SINGLE, PM), self.base / 'series')
            return result, progress.call_count

    def test_default_and_missing_identity_do_not_access_hardware(self):
        with patch('sys.argv', ['series']), patch.object(SERIES, 'run') as run, patch('builtins.print'):
            SERIES.main()
            run.assert_not_called()
        with patch('sys.argv', ['series', '--execute']), patch.object(SERIES, 'run') as run:
            with self.assertRaises(SystemExit):
                SERIES.main()
            run.assert_not_called()

    def test_real_preflight_does_not_arm_or_consume_series(self):
        result, progress = self.execute(False)
        self.assertFalse(result['real_sleep_requested'])
        self.assertEqual(result['plan_seconds'], [30, 60, 120, 300])
        self.assertFalse(self.hardware.writes)
        self.assertEqual(progress, 0)

    def test_actual_four_cycles_chain_previous_success_without_rewriting_core_or_initial(self):
        result, progress = self.execute()
        self.assertEqual(len(result['completed_cycles']), 4)
        self.assertEqual(progress, 4)
        self.assertEqual([entry['seconds'] for entry in result['completed_cycles']], [30, 60, 120, 300])
        self.assertEqual(SERIES.digest(self.initial / 'result.json'), SERIES.INITIAL_RESULT_HASH)
        self.assertEqual(SERIES.digest(self.initial / 'after.json'), SERIES.INITIAL_AFTER_HASH)
        previous = SERIES.INITIAL_RESULT_HASH
        for index, seconds in enumerate(SERIES.PLAN, 1):
            path = self.base / 'series' / SERIES.BOOT_ID / f'{index:02d}-{seconds}s/result.json'
            record = json.loads(path.read_text())
            self.assertEqual(record['predecessor_sha256'], previous)
            self.assertTrue(record['requested_window_verified'])
            previous = SERIES.digest(path)
        count = len(self.hardware.writes)
        with self.assertRaises((FileExistsError, ValueError)):
            self.execute()
        self.assertEqual(len(self.hardware.writes), count)

    def test_changed_predecessor_bytes_fail_before_alarm(self):
        (self.initial / 'after.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'evidence changed'):
            self.execute()
        self.assertFalse(self.hardware.writes)

    def test_unrecorded_pm_counter_change_or_owner_change_fails_before_alarm(self):
        self.hardware.before['parameters']['svc_pm_attempts'] = '6'
        with self.assertRaisesRegex(ValueError, 'unrecorded PM'):
            self.execute()
        self.assertFalse(self.hardware.writes)
        self.hardware.before['parameters']['svc_pm_attempts'] = '4'
        self.hardware.before['invariants'] = {'pid': 9999}
        with self.assertRaisesRegex(ValueError, 'native owner'):
            self.execute()
        self.assertFalse(self.hardware.writes)

    def test_short_second_cycle_stops_without_third_attempt_and_preserves_observation(self):
        self.hardware.short_cycle = 2
        with self.assertRaisesRegex(ValueError, 'woke before'):
            self.execute()
        root = self.base / 'series' / SERIES.BOOT_ID
        result = json.loads((root / 'result.json').read_text())
        second = json.loads((root / '02-60s/result.json').read_text())
        self.assertEqual(result['state'], 'series-stopped-no-retry')
        self.assertEqual(len(result['completed_cycles']), 1)
        self.assertFalse((root / '03-120s').exists())
        self.assertFalse(second['requested_window_verified'])
        self.assertEqual(second['wake_irq_after'], 133)
        self.assertTrue((root / '02-60s/after.json').exists())
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 2)

    def test_failed_mem_write_is_not_retried_and_own_alarm_is_cleared(self):
        self.hardware.state_error = True
        with self.assertRaises(OSError):
            self.execute()
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 1)
        self.assertEqual(self.hardware.read(PM.ALARM), '')

    def test_other_alarm_is_not_cleared_and_series_stops(self):
        self.hardware.other_alarm = True
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.hardware.read(PM.ALARM), '9999')
        self.assertNotIn((PM.ALARM, '0'), self.hardware.writes)

    def test_missing_real_rtc_irq_after_real_time_is_not_a_window_pass(self):
        self.hardware.fire_alarm = False
        with self.assertRaisesRegex(ValueError, 'RTC child'):
            self.execute()
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 1)

    def test_cached_registered_without_new_native_cycle_cannot_start_next_sleep(self):
        with self.assertRaisesRegex(TimeoutError, 'no fresh'):
            self.execute(native=TimeoutError('no fresh physical native RX'))
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 1)

    def test_actual_native_observer_requires_both_tx_and_physical_rx_without_sending(self):
        hardware = MagicMock()
        reads = {'at_rx_pkts': 0, 'at_tty_tx_sent_bytes': 0}

        def read(path):
            name = Path(path).name
            if name in reads:
                reads[name] += 1
                return str(reads[name])
            return '0'

        hardware.read.side_effect = read
        result = SERIES.native_progress(hardware, PM, self.base)
        self.assertFalse(result['raw_AT_opened'])
        self.assertFalse(result['commands_sent'])
        hardware.write.assert_not_called()
        hardware.command.assert_not_called()

    def test_actual_native_observer_times_out_when_cached_state_has_no_physical_rx(self):
        hardware = MagicMock()
        hardware.read.return_value = '0'
        with patch.object(SERIES.time, 'monotonic', side_effect=[0, 41]):
            with self.assertRaises(TimeoutError):
                SERIES.native_progress(hardware, PM, self.base)
        hardware.write.assert_not_called()
        self.assertTrue((self.base / 'native-progress-timeout.json').exists())


if __name__ == '__main__':
    unittest.main()
