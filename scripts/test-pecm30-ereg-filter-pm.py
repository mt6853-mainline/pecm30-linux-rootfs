#!/usr/bin/env python3
"""Check the new EREG PM chain, preserving old failure evidence and never retrying sleep."""

import copy
import fcntl
import hashlib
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


ADAPTER = load('ereg_PM_test', 'scripts/pecm30-ereg-filter-pm-once.py')
PM = load('ereg_PM_frozen', 'scripts/pecm30-radio-pm-test.py')


class PMTests(unittest.TestCase):
    def test_actual_frozen_debug_helper_uses_a_separate_namespace_under_the_global_lock(self):
        class Hardware:
            def __init__(self):
                self.parameters = {**PM.EXPECTED, **ADAPTER.EXPECTED_COUNTERS}
                self.stats = {'success': '5', 'fail': '0'}
                self.test, self.alarm = 'none', ''
                self.mem_calls = 0

            def guard(self):
                pass

            def snapshot(self):
                return {'parameters': dict(self.parameters), 'stats': dict(self.stats), 'invariants': {'owner': 'same'},
                        'modem': {'generic': {'current-modes': 'automatic'}}}

            def idle(self):
                return dict(self.parameters)

            def after(self, before):
                return self.snapshot()

            def read(self, path):
                if path == PM.PM_TEST:
                    return '[' + self.test + ']'
                if path == PM.ALARM:
                    return self.alarm
                return '1000'

            def write(self, path, value):
                if path == PM.PM_TEST:
                    self.test = value
                elif path == PM.ALARM:
                    self.alarm = str(value) if str(value) != '0' else ''
                elif path == '/sys/power/state':
                    self.mem_calls += 1
                    for name in PM.COUNTERS:
                        if name != 'svc_pm_refused' and (name != 'svc_pm_noirq_count' or self.test != 'devices'):
                            self.parameters[name] = str(int(self.parameters[name]) + 1)
                    self.stats['success'] = str(int(self.stats['success']) + 1)

            def command(self, arguments, timeout=25):
                return '7' if '/sys/power/wakeup_count' in arguments else ''

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            global_base = directory / 'global'
            global_parent = global_base / ADAPTER.BOOT_ID
            global_parent.mkdir(parents=True)
            hardware, single, core = Hardware(), MagicMock(), MagicMock()
            single.run.return_value = {'real_sleep_verified': True}
            series = MagicMock()
            series.native_progress.return_value = {'commands_sent': False}
            before = hardware.snapshot()
            core.save.side_effect = PM.save
            previous_defaults = PM.run.__defaults__
            try:
                PM.run.__defaults__ = (None, global_base)
                with (global_parent / 'test.lock').open('a') as lock, \
                        patch.object(ADAPTER, 'EVIDENCE', directory / 'new-chain'), \
                        patch.object(ADAPTER, 'preflight', return_value=copy.deepcopy(before)), \
                        patch.object(ADAPTER, 'arm_trace'), patch.object(PM, 'BASE', directory / 'debug'), \
                        patch.object(PM, 'BOOT_ID', ADAPTER.BOOT_ID), patch.object(PM, 'MANIFEST_HASH', ADAPTER.MANIFEST_HASH), \
                        patch.object(PM.os, 'sync'):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    ADAPTER.run(core, MagicMock(), PM, single, series, hardware, True)
            finally:
                PM.run.__defaults__ = previous_defaults
            self.assertEqual(hardware.mem_calls, 4)
            self.assertEqual(hardware.stats['success'], '9')
            self.assertEqual(single.run.call_count, 1)

    def test_trace_cleanup_refuses_foreign_value_or_another_MD_generation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            radio = directory / 'radio'
            radio.mkdir()
            (radio / 'bundle.json').write_bytes(b'accepted')
            parameter, boot, generation = directory / 'parameter', directory / 'boot', directory / 'generation'
            parameter.write_text('1\n')
            boot.write_text(ADAPTER.BOOT_ID)
            generation.write_text('2\n')
            evidence = directory / 'trace'
            evidence.mkdir()
            (evidence / 'trace-owner.json').write_text(json.dumps({'boot_id': ADAPTER.BOOT_ID, 'original': '0', 'generation': 2}))

            def redirected(value):
                return {'/proc/sys/kernel/random/boot_id': boot,
                        '/sys/module/pecm30_md_loader/parameters/resource_generation': generation}.get(str(value), Path(value))

            with patch.object(ADAPTER, 'RADIO', radio), patch.object(ADAPTER, 'EVIDENCE', evidence), \
                    patch.object(ADAPTER, 'PARAMETER', parameter), patch.object(ADAPTER, 'Path', redirected), \
                    patch.object(ADAPTER, 'MANIFEST_HASH', hashlib.sha256(b'accepted').hexdigest()):
                ADAPTER.restore_trace()
                self.assertEqual(parameter.read_text().strip(), '0')
                parameter.write_text('7\n')
                with self.assertRaises(ValueError):
                    ADAPTER.restore_trace()
                self.assertEqual(parameter.read_text().strip(), '7')
                parameter.write_text('1\n')
                generation.write_text('3\n')
                with self.assertRaises(ValueError):
                    ADAPTER.restore_trace()
                self.assertEqual(parameter.read_text().strip(), '1')

    def baseline(self):
        return {'invariants': {'owner': 'same'}, 'parameters': dict(ADAPTER.EXPECTED_COUNTERS),
                'stats': {'success': '5', 'fail': '0'}}

    def test_default_and_wrong_boot_do_not_load_hardware(self):
        with patch('sys.argv', ['pm']), patch.object(ADAPTER, 'load') as loader, patch('builtins.print'):
            ADAPTER.main()
            loader.assert_not_called()
        with patch('sys.argv', ['pm', '--execute']), patch.object(ADAPTER, 'load') as loader:
            with self.assertRaises(SystemExit):
                ADAPTER.main()
            loader.assert_not_called()

    def test_old_failure_is_not_relabelled_as_a_fresh_zero_baseline(self):
        before = self.baseline()
        ADAPTER.initial_counters(before)
        for name in ADAPTER.EXPECTED_COUNTERS:
            changed = copy.deepcopy(before)
            changed['parameters'][name] = str(int(changed['parameters'][name]) + 1)
            with self.subTest(name=name), self.assertRaises(ValueError):
                ADAPTER.initial_counters(changed)
        changed = copy.deepcopy(before)
        changed['stats']['success'] = '0'
        with self.assertRaises(ValueError):
            ADAPTER.initial_counters(changed)

    def test_all_counters_and_native_owners_must_be_continuous(self):
        before = self.baseline()
        ADAPTER.continuous(PM, before, before)
        for name in PM.COUNTERS:
            changed = copy.deepcopy(before)
            changed['parameters'][name] = 'changed'
            with self.subTest(name=name), self.assertRaises(ValueError):
                ADAPTER.continuous(PM, changed, before)

    def test_any_debug_failure_prevents_real_sleep(self):
        for failed_stage in PM.STAGES:
            with self.subTest(stage=failed_stage), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                before = self.baseline()
                hardware, core, single = MagicMock(), MagicMock(), MagicMock()
                hardware.snapshot.side_effect = lambda: copy.deepcopy(before)
                hardware.command.return_value = ''
                hardware.read.return_value = ''
                stages = []

                def stage_run(stage, boot, hardware, base):
                    self.assertEqual(base, PM.BASE)
                    stages.append(stage)
                    if stage == failed_stage:
                        raise ValueError('debug refused safely')
                    destination = PM.BASE / boot / stage
                    destination.mkdir(parents=True)
                    (destination / 'after.json').write_text(json.dumps(before))

                with patch.object(ADAPTER, 'EVIDENCE', directory / 'new-chain'), \
                        patch.object(ADAPTER, 'preflight', return_value=copy.deepcopy(before)), \
                        patch.object(PM, 'BASE', directory / 'debug'), patch.object(PM, 'run', side_effect=stage_run):
                    with self.assertRaises(ValueError):
                        ADAPTER.run(core, MagicMock(), PM, single, MagicMock(), hardware, True)
                single.run.assert_not_called()
                self.assertEqual(stages, list(PM.STAGES[:PM.STAGES.index(failed_stage) + 1]))

    def test_trace_cleanup_failure_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            before = self.baseline()
            hardware, core, single = MagicMock(), MagicMock(), MagicMock()
            hardware.snapshot.side_effect = lambda: copy.deepcopy(before)
            hardware.command.return_value = ''
            hardware.read.return_value = ''

            def stage_run(stage, boot, hardware, base):
                self.assertEqual(base, PM.BASE)
                destination = PM.BASE / boot / stage
                destination.mkdir(parents=True)
                (destination / 'after.json').write_text(json.dumps(before))

            def trace(core, hardware):
                (ADAPTER.EVIDENCE / 'trace-owner.json').write_text('{}')

            with patch.object(ADAPTER, 'EVIDENCE', directory / 'new-chain'), \
                    patch.object(ADAPTER, 'preflight', return_value=copy.deepcopy(before)), \
                    patch.object(PM, 'BASE', directory / 'debug'), patch.object(PM, 'run', side_effect=stage_run), \
                    patch.object(ADAPTER, 'arm_trace', side_effect=trace), \
                    patch.object(ADAPTER, 'restore_trace', side_effect=ValueError('trace cleanup refused')):
                with self.assertRaisesRegex(ValueError, 'trace cleanup refused'):
                    ADAPTER.run(core, MagicMock(), PM, single, MagicMock(), hardware, True)
            self.assertEqual(single.run.call_count, 1)
            self.assertEqual(core.save.call_args.args[1]['state'], 'failed-cleanup-no-retry')


if __name__ == '__main__':
    unittest.main()
