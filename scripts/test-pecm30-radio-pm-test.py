#!/usr/bin/env python3
"""Exercise PM stage safety gates, actual evidence files, cleanup and callback validation."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('radio_pm', ROOT / 'scripts/pecm30-radio-pm-test.py')
PM = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PM)


class FakeHardware:
    def __init__(self):
        self.values = {PM.PM_TEST: '[none] core processors platform devices freezer', PM.ALARM: '',
                       '/sys/class/rtc/rtc0/since_epoch': '1000', '/proc/interrupts': '223: 1234 CCIF'}
        self.writes = []
        self.reject = None
        self.ignore = None
        self.change_alarm = False
        self.state_error = False
        self.suspend_delta = 1
        self.snapshot_error = False
        self.before = {'parameters': {**PM.EXPECTED, **{name: '0' for name in PM.COUNTERS},
                                     'svc_pm_worker_idle': 'Y', 'at_tty_tx_pending': '0', 'at_tty_tx_sent_bytes': '100'},
                       'stats': {'success': '0', 'fail': '0'}, 'invariants': {'pid': 2989},
                       'modem': {'generic': {'current-modes': 'all-RAT'}}}

    def guard(self):
        return None

    def read(self, path):
        return self.values[str(path)]

    def write(self, path, value):
        path, value = str(path), str(value)
        self.writes.append((path, value))
        if self.reject == path:
            raise OSError('injected write failure')
        if self.ignore == path:
            return
        if path == PM.PM_TEST:
            self.values[path] = '[' + value + ']'
        elif path == PM.ALARM:
            self.values[path] = '' if value == '0' else value
        elif path == '/sys/power/state':
            if PM.selected(self.values[PM.PM_TEST]) == 'none':
                raise AssertionError('unguarded real sleep attempted')
            if self.change_alarm:
                self.values[PM.ALARM] = '9999'
            if self.state_error:
                raise OSError('injected suspend refusal')

    def command(self, arguments, timeout=25):
        if arguments[0] == 'timeout':
            return '42'
        if arguments == ['dmesg']:
            return 'PM: suspend entry (deep)\nPM: suspend exit'
        raise AssertionError(arguments)

    def snapshot(self):
        if self.snapshot_error:
            raise ValueError('injected preflight failure')
        return copy.deepcopy(self.before)

    def idle(self):
        return copy.deepcopy(self.before['parameters'])

    def after(self, before):
        after = copy.deepcopy(before)
        after['stats']['success'] = '1'
        for name in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes'):
            after['parameters'][name] = str(self.suspend_delta)
        if any(value in ('platform', 'processors', 'core') for path, value in self.writes if path == PM.PM_TEST):
            after['parameters']['svc_pm_noirq_count'] = '1'
        return after


class PMTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.hardware = FakeHardware()
        self.sync = patch.object(PM.os, 'sync')
        self.sync.start()
        self.addCleanup(self.sync.stop)

    def run_stage(self, stage='devices'):
        return PM.run(stage, PM.BOOT_ID, self.hardware, self.base)

    def test_default_and_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['pm']), patch.object(PM, 'run') as run, patch('builtins.print'):
            PM.main()
            run.assert_not_called()
        with patch('sys.argv', ['pm', '--execute']), patch.object(PM, 'run') as run:
            with self.assertRaises(SystemExit):
                PM.main()
            run.assert_not_called()
        with self.assertRaises(ValueError):
            PM.run('devices', 'wrong-boot', self.hardware, self.base)
        self.assertFalse(self.hardware.writes)

    def test_all_debug_stages_pass_in_order_with_real_evidence(self):
        for stage in PM.STAGES:
            result = self.run_stage(stage)
            self.assertEqual(result['state'], 'pm-test-' + stage + '-verified-not-real-sleep')
            self.assertIs(result['real_sleep'], False)
            record = json.loads((self.base / PM.BOOT_ID / stage / 'result.json').read_text())
            self.assertEqual(record, result)
            self.assertEqual(PM.selected(self.hardware.read(PM.PM_TEST)), 'none')
            self.assertEqual(self.hardware.read(PM.ALARM), '')
        self.assertEqual(sum(path == '/sys/power/state' for path, value in self.hardware.writes), 4)

    def test_later_stage_requires_accepted_predecessor(self):
        with self.assertRaises(FileNotFoundError):
            self.run_stage('platform')
        self.assertFalse(self.hardware.writes)

    def test_already_attempted_stage_is_not_replayed(self):
        self.run_stage()
        count = len(self.hardware.writes)
        with self.assertRaises(FileExistsError):
            self.run_stage()
        self.assertEqual(len(self.hardware.writes), count)

    def test_existing_alarm_or_debug_stage_is_untouched(self):
        for path, value in ((PM.ALARM, '9000'), (PM.PM_TEST, '[core]')):
            with self.subTest(path=path):
                hardware = FakeHardware()
                hardware.values[path] = value
                with self.assertRaises(ValueError):
                    PM.run('devices', PM.BOOT_ID, hardware, self.base)
                self.assertFalse(hardware.writes)

    def test_preflight_failure_records_attempt_without_sysfs_writes(self):
        self.hardware.snapshot_error = True
        with self.assertRaises(ValueError):
            self.run_stage()
        self.assertFalse(self.hardware.writes)
        result = json.loads((self.base / PM.BOOT_ID / 'devices/result.json').read_text())
        self.assertEqual(result['state'], 'failed-no-retry')

    def test_failed_or_ignored_debug_selection_never_reaches_mem(self):
        for mode in ('reject', 'ignore'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                hardware = FakeHardware()
                setattr(hardware, mode, PM.PM_TEST)
                with self.assertRaises((ValueError, OSError)):
                    PM.run('devices', PM.BOOT_ID, hardware, Path(directory))
                self.assertFalse(any(path == '/sys/power/state' for path, value in hardware.writes))
                self.assertEqual(hardware.read(PM.ALARM), '')

    def test_unverified_alarm_never_reaches_mem(self):
        self.hardware.ignore = PM.ALARM
        with self.assertRaises(ValueError):
            self.run_stage()
        self.assertFalse(any(path == '/sys/power/state' for path, value in self.hardware.writes))

    def test_suspend_refusal_restores_none_and_own_alarm(self):
        self.hardware.state_error = True
        with self.assertRaises(OSError):
            self.run_stage()
        self.assertEqual(self.hardware.read(PM.ALARM), '')
        self.assertEqual(PM.selected(self.hardware.read(PM.PM_TEST)), 'none')

    def test_other_alarm_is_never_cleared_or_reported_successful(self):
        self.hardware.change_alarm = True
        with self.assertRaises(ValueError):
            self.run_stage()
        self.assertEqual(self.hardware.read(PM.ALARM), '9999')
        self.assertNotIn((PM.ALARM, '0'), self.hardware.writes)

    def test_ssh_return_or_mem_return_is_not_callback_proof(self):
        self.hardware.suspend_delta = 0
        with self.assertRaisesRegex(ValueError, 'callback delta'):
            self.run_stage()
        result = json.loads((self.base / PM.BOOT_ID / 'devices/result.json').read_text())
        self.assertEqual(result['state'], 'failed-no-retry')

    def test_corrupt_selected_stage_is_rejected(self):
        for value in ('none core', '[none] [core]', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                PM.selected(value)

    def test_after_verification_rejects_faults_noirq_statistics_and_owner_changes(self):
        before = self.hardware.snapshot()
        accepted = self.hardware.after(before)
        changes = (('invariants', 'pid', 9999), ('parameters', 'svc_pm_fault', '-5'),
                   ('parameters', 'svc_pm_preparing', 'Y'), ('parameters', 'svc_pm_noirq_count', '1'),
                   ('parameters', 'svc_pm_refused', '1'), ('stats', 'fail', '1'), ('stats', 'success', '0'))
        for section, key, value in changes:
            with self.subTest(section=section, key=key):
                after = copy.deepcopy(accepted)
                after[section][key] = value
                with self.assertRaises(ValueError):
                    PM.verify(before, after, 'devices')

    def test_real_sysfs_writer_never_retries_failed_or_short_writes_on_close(self):
        for outcome in (OSError('EBUSY'), 1, len(b'mem\n')):
            with self.subTest(outcome=outcome), patch.object(PM.os, 'open', return_value=77) as opened, \
                    patch.object(PM.os, 'write') as written, patch.object(PM.os, 'close') as closed:
                if isinstance(outcome, Exception):
                    written.side_effect = outcome
                else:
                    written.return_value = outcome
                if outcome == len(b'mem\n'):
                    PM.Hardware().write('/sys/power/state', 'mem')
                else:
                    with self.assertRaises(OSError):
                        PM.Hardware().write('/sys/power/state', 'mem')
                opened.assert_called_once_with('/sys/power/state', PM.os.O_WRONLY | PM.os.O_CLOEXEC)
                written.assert_called_once_with(77, b'mem\n')
                closed.assert_called_once_with(77)


if __name__ == '__main__':
    unittest.main()
