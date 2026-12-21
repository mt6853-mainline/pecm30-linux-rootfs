#!/usr/bin/env python3
"""Test real-suspend proof, RTC ownership, stage gates and no-retry behavior without hardware."""

import copy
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


DEEP = load('deep_test', 'pecm30-radio-deep-test.py')
DEBUG = load('debug_test_fixture', 'test-pecm30-radio-pm-test.py')
PM = DEBUG.PM


class FakeHardware(DEBUG.FakeHardware):
    def __init__(self):
        super().__init__()
        self.values.update({DEEP.MEM_SLEEP: 's2idle [deep]', DEEP.CPU_ONLINE: '0-7',
                            '/proc/interrupts': '151: 2 0 0 0 0 0 0 0 mt6358-irq 64 Edge mt6397-rtc'})
        self.fire_alarm = True
        self.other_alarm = False
        for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes'):
            self.before['parameters'][name] = '4'
        self.before['parameters']['svc_pm_noirq_count'] = '3'
        self.before['stats']['success'] = '4'

    def write(self, path, value):
        if path == '/sys/power/state' and value == 'mem':
            if self.state_error:
                self.writes.append((path, value))
                raise OSError('injected deep refusal')
            self.writes.append((path, value))
            if self.fire_alarm:
                self.values['/proc/interrupts'] = '151: 3 0 0 0 0 0 0 0 mt6358-irq 64 Edge mt6397-rtc'
                self.values[PM.ALARM] = ''
            if self.other_alarm:
                self.values[PM.ALARM] = '9999'
            return
        super().write(path, value)

    def after(self, before):
        after = copy.deepcopy(before)
        for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count'):
            after['parameters'][name] = str(int(before['parameters'][name]) + 1)
        after['stats']['success'] = str(int(before['stats']['success']) + 1)
        return after


class DeepTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.hardware = FakeHardware()
        self.pm_patch = patch.object(PM, 'BASE', self.base / 'debug')
        self.pm_patch.start()
        self.addCleanup(self.pm_patch.stop)
        parent = PM.BASE / PM.BOOT_ID
        for stage in PM.STAGES:
            directory = parent / stage
            directory.mkdir(parents=True)
            (directory / 'result.json').write_text(json.dumps({'boot_id': PM.BOOT_ID,
                'manifest_sha256': PM.MANIFEST_HASH, 'state': 'pm-test-' + stage + '-verified-not-real-sleep'}))
        (parent / 'core/after.json').write_text(json.dumps(self.hardware.snapshot()))
        self.sync_patch = patch.object(DEEP.os, 'sync')
        self.sync_patch.start()
        self.addCleanup(self.sync_patch.stop)
        self.clock_values = [{'monotonic_ns': 1_000_000_000_000, 'boottime_ns': 1_000_000_000_000},
                             {'monotonic_ns': 1_000_100_000_000, 'boottime_ns': 1_015_000_000_000}]

    def run_once(self):
        with patch.object(DEEP, 'clocks', side_effect=self.clock_values):
            return DEEP.run(PM.BOOT_ID, self.hardware, PM, self.base, execute=True)

    def test_default_and_missing_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['deep']), patch.object(DEEP, 'run') as run, patch('builtins.print'):
            DEEP.main()
            run.assert_not_called()
        with patch('sys.argv', ['deep', '--execute']), patch.object(DEEP, 'run') as run:
            with self.assertRaises(SystemExit):
                DEEP.main()
            run.assert_not_called()

    def test_real_clock_irq_and_native_owner_proof_passes_once(self):
        result = self.run_once()
        self.assertTrue(result['real_sleep_verified'])
        self.assertEqual(result['RTC_child_IRQ_after'], result['RTC_child_IRQ_before'] + 1)
        self.assertGreater(result['observed_suspended_ns'], 14_000_000_000)
        count = len(self.hardware.writes)
        with self.assertRaises(FileExistsError):
            self.run_once()
        self.assertEqual(len(self.hardware.writes), count)

    def test_debug_setting_or_s2idle_is_never_mistaken_for_real_deep(self):
        for path, value in ((PM.PM_TEST, '[core]'), (DEEP.MEM_SLEEP, '[s2idle] deep'), (DEEP.CPU_ONLINE, '0')):
            with self.subTest(path=path):
                previous = self.hardware.values[path]
                self.hardware.values[path] = value
                with self.assertRaises(ValueError):
                    self.run_once()
                self.assertFalse(self.hardware.writes)
                self.hardware.values[path] = previous

    def test_missing_prior_stage_rejects_before_alarm(self):
        record = PM.BASE / PM.BOOT_ID / 'platform/result.json'
        record.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_once()
        self.assertFalse(self.hardware.writes)

    def test_changed_counters_after_core_are_not_accepted(self):
        self.hardware.before['parameters']['svc_pm_attempts'] = '5'
        with self.assertRaisesRegex(ValueError, 'changed since core'):
            self.run_once()
        self.assertFalse(self.hardware.writes)

    def test_preflight_checks_all_stages_without_arm_or_suspend(self):
        result = DEEP.run(PM.BOOT_ID, self.hardware, PM, self.base)
        self.assertFalse(result['real_sleep_requested'])
        self.assertFalse(self.hardware.writes)
        self.assertFalse((self.base / ('deep-rtc-15s-' + PM.BOOT_ID)).exists())

    def test_existing_rtc_owner_is_not_changed(self):
        self.hardware.values[PM.ALARM] = '9000'
        with self.assertRaises(ValueError):
            self.run_once()
        self.assertFalse(self.hardware.writes)

    def test_elapsed_wall_time_and_rtc_interrupt_do_not_substitute_for_actual_suspend(self):
        self.clock_values[1] = {'monotonic_ns': 1_015_000_000_000, 'boottime_ns': 1_015_000_000_000}
        with self.assertRaisesRegex(ValueError, 'CLOCK_BOOTTIME'):
            self.run_once()

    def test_real_sleep_without_rtc_confirmation_fails_and_clears_only_own_alarm(self):
        self.hardware.fire_alarm = False
        with self.assertRaisesRegex(ValueError, 'RTC child'):
            self.run_once()
        self.assertEqual(self.hardware.read(PM.ALARM), '')

    def test_another_alarm_is_not_overwritten_during_cleanup(self):
        self.hardware.other_alarm = True
        with self.assertRaises(ValueError):
            self.run_once()
        self.assertEqual(self.hardware.read(PM.ALARM), '9999')
        self.assertNotIn((PM.ALARM, '0'), self.hardware.writes)

    def test_real_write_failure_is_not_retried_and_restores_only_own_alarm(self):
        self.hardware.state_error = True
        with self.assertRaises(OSError):
            self.run_once()
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 1)
        self.assertEqual(self.hardware.read(PM.ALARM), '')

    def test_shared_pmic_irq_is_not_accepted_as_rtc_alarm_delivery(self):
        for text in ('1: 22 mt6358-pmic', '', '1: 2 mt6397-rtc\n2: 3 mt6397-rtc'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                DEEP.rtc_interrupts(text)


if __name__ == '__main__':
    unittest.main()
