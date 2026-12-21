#!/usr/bin/env python3
"""Exercise the actual continuation and RTC backend without opening hardware or modem ports."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


LONG = load('long_sleep', 'pecm30-radio-long-sleep.py')
FIXTURE = load('long_sleep_fixture', 'test-pecm30-radio-sleep-series.py')
PROOF = load('long_sleep_proof', 'pecm30-radio-ccif-wake-proof.py')
SERIES, SINGLE, PM = FIXTURE.SERIES, FIXTURE.SINGLE, FIXTURE.PM


class FakeHardware(FIXTURE.FakeHardware):
    def __init__(self):
        super().__init__()
        self.values[str(PM.PARAMETERS / 'at_rx_dump')] = '0'
        self.early = set()
        self.wrong_irq = False
        self.missing_rx = False

    def write(self, path, value):
        if path == '/sys/power/state' and value == 'mem':
            self.fire_alarm = self.current_cycle + 1 not in self.early
            previous = self.counter
            super().write(path, value)
            if not self.fire_alarm:
                self.counter = previous
                self.values['/proc/interrupts'] = f'151: {previous} mt6358-irq 64 Edge mt6397-rtc'
            self.values['/proc/interrupts'] += '\n223: 42 MT_SYSIRQ 194 Level pecm30-md-ccif'
            self.values['/sys/power/pm_wakeup_irq'] = '223' if not self.fire_alarm else '133'
            if self.wrong_irq:
                self.values['/sys/power/pm_wakeup_irq'] = '222'
            return
        super().write(path, value)

    def command(self, arguments, timeout=25):
        if arguments == ['dmesg']:
            receive = '' if self.missing_rx else '[ 0.05] pecm30-md-loader: at rx ch=10 seq=5 len=409\n'
            return '[ 0.01] PM: suspend entry (deep)\n' + receive + '[ 0.09] PM: suspend exit'
        return super().command(arguments, timeout)


class LongSleepTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='radio-long-', dir=ROOT / 'out')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        (self.base / 'result').mkdir()
        self.predecessor = self.base / 'predecessor'
        self.predecessor.mkdir()
        self.hardware = FakeHardware()
        self.record = {'boot_id': LONG.BOOT_ID, 'manifest_sha256': PM.MANIFEST_HASH,
                       'state': 'online-MD-RTC-window-and-native-owners-verified',
                       'requested_alarm_seconds': 60, 'requested_window_verified': True,
                       'real_sleep_verified': True}
        (self.predecessor / 'result.json').write_text(json.dumps(self.record))
        (self.predecessor / 'after.json').write_text(json.dumps(self.hardware.snapshot()))
        hashes = {name: LONG.digest(self.predecessor / name) for name in ('result.json', 'after.json')}
        patches = (patch.object(LONG, 'PREDECESSOR', self.predecessor),
                   patch.object(LONG, 'PREDECESSOR_HASHES', hashes),
                   patch.object(PM, 'BASE', self.base / 'debug'), patch.object(SERIES.os, 'sync'))
        for context in patches:
            context.start()
            self.addCleanup(context.stop)
        (PM.BASE / LONG.BOOT_ID).mkdir(parents=True)
        self.clock_calls = 0
        self.native_calls = 0

    def clocks(self):
        self.clock_calls += 1
        if self.clock_calls % 2:
            return {'boottime_ns': 0, 'monotonic_ns': 0}
        duration = 25 if self.hardware.current_cycle in self.hardware.early else self.hardware.window
        return {'boottime_ns': duration * 10**9 + 100_000_000, 'monotonic_ns': 100_000_000}

    def native_progress(self, hardware, pm, destination):
        self.native_calls += 1
        pm.save(destination / 'native-progress.json', {'raw_AT_opened': False, 'commands_sent': False})

    def run_plan(self, execute=True, native=None):
        with patch.object(SINGLE, 'clocks', side_effect=self.clocks), \
                patch.object(SERIES, 'native_progress', side_effect=native or self.native_progress):
            return LONG.run(LONG.BOOT_ID, execute, self.hardware,
                            (SERIES, SINGLE, PM, PROOF), self.base / 'result')

    def test_default_and_missing_boot_never_load_backend(self):
        with patch('sys.argv', ['long']), patch.object(LONG, 'run') as run, patch('builtins.print'):
            LONG.main()
            run.assert_not_called()
        with patch('sys.argv', ['long', '--execute']), patch.object(LONG, 'run') as run:
            with self.assertRaises(SystemExit):
                LONG.main()
            run.assert_not_called()
        with patch.object(LONG, 'modules') as modules:
            with self.assertRaises(ValueError):
                LONG.run('wrong')
            modules.assert_not_called()

    def test_changed_backend_or_proof_cannot_be_imported(self):
        for changed in (LONG.BACKEND, LONG.PROOF):
            def digest(path):
                return 'changed' if path == changed else LONG.BACKEND_HASH
            with self.subTest(changed=changed), patch.object(LONG, 'digest', side_effect=digest), \
                    patch.object(LONG, 'load') as loader:
                with self.assertRaises(ValueError):
                    LONG.modules()
                loader.assert_not_called()

    def test_preflight_is_read_only_and_does_not_consume_once_marker(self):
        result = self.run_plan(False)
        self.assertFalse(result['sleep_requested'])
        self.assertEqual(tuple(result['plan_seconds']), (120, 300))
        self.assertFalse(self.hardware.writes)
        self.assertFalse((self.base / 'result' / LONG.BOOT_ID).exists())

    def test_both_actual_full_windows_preserve_predecessor_and_chain_outcomes(self):
        before = LONG.digest(self.predecessor / 'result.json')
        result = self.run_plan()
        self.assertTrue(result['all_requested_RTC_windows_verified'])
        self.assertEqual(result['state'], 'both-RTC-windows-and-fresh-native-recovery-verified')
        self.assertEqual(self.native_calls, 2)
        self.assertEqual(LONG.digest(self.predecessor / 'result.json'), before)
        first = self.base / 'result' / LONG.BOOT_ID / '01-120s'
        second = self.base / 'result' / LONG.BOOT_ID / '02-300s'
        self.assertEqual(json.loads((second / 'result.json').read_text())['predecessor_sha256'],
                         LONG.digest(first / 'accepted-outcome.json'))
        attempts = len(self.hardware.writes)
        with self.assertRaises((FileExistsError, ValueError)):
            self.run_plan()
        self.assertEqual(len(self.hardware.writes), attempts)

    def test_physical_md_wake_is_separate_proof_not_rewritten_as_full_window(self):
        self.hardware.early = {1}
        result = self.run_plan()
        self.assertFalse(result['all_requested_RTC_windows_verified'])
        self.assertEqual(result['state'], 'physical-wake-recovery-verified-long-RTC-windows-still-incomplete')
        self.assertEqual(self.native_calls, 2)
        directory = self.base / 'result' / LONG.BOOT_ID / '01-120s'
        raw = json.loads((directory / 'result.json').read_text())
        self.assertEqual(raw['state'], 'failed-no-retry')
        self.assertFalse(raw['requested_window_verified'])
        proof = json.loads((directory / 'physical-wake-proof.json').read_text())
        self.assertTrue(proof['real_physical_MD_wake_verified'])
        self.assertEqual(proof['requested_alarm_seconds'], 120)
        self.assertEqual(self.hardware.read(PM.ALARM), '')

    def test_unknown_wake_cannot_continue_to_second_cycle(self):
        self.hardware.early = {1}
        self.hardware.wrong_irq = True
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertEqual(self.hardware.current_cycle, 1)
        self.assertEqual(self.native_calls, 0)

    def test_missing_packet_cannot_continue_to_second_cycle(self):
        self.hardware.early = {1}
        self.hardware.missing_rx = True
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertEqual(self.hardware.current_cycle, 1)
        self.assertEqual(self.native_calls, 0)

    def test_partial_write_failure_is_never_reclassified_or_retried(self):
        self.hardware.state_error = True
        with self.assertRaises(OSError):
            self.run_plan()
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 1)
        self.assertEqual(self.hardware.read(PM.ALARM), '')

    def test_native_recovery_timeout_stops_before_next_cycle(self):
        def timeout(*arguments):
            raise TimeoutError('injected')
        with self.assertRaises(TimeoutError):
            self.run_plan(native=timeout)
        result = json.loads((self.base / 'result' / LONG.BOOT_ID / 'result.json').read_text())
        self.assertEqual(result['state'], 'continuation-stopped-no-retry')
        self.assertFalse(result['completed_cycles'])
        self.assertEqual(self.hardware.current_cycle, 1)

    def test_external_alarm_or_trace_owner_is_untouched(self):
        for path, value in ((PM.ALARM, '9999'), (str(PM.PARAMETERS / 'at_rx_dump'), '1')):
            previous = self.hardware.values[path]
            self.hardware.values[path] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.run_plan()
            self.assertFalse(self.hardware.writes)
            self.hardware.values[path] = previous

    def test_modified_evidence_or_unrecorded_pm_activity_prevents_alarm(self):
        for name in LONG.PREDECESSOR_HASHES:
            path = self.predecessor / name
            original = path.read_bytes()
            path.write_bytes(original + b'\n')
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.run_plan()
            self.assertFalse(self.hardware.writes)
            path.write_bytes(original)
        self.hardware.before['parameters']['svc_pm_attempts'] = '99'
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertFalse(self.hardware.writes)


if __name__ == '__main__':
    unittest.main()
