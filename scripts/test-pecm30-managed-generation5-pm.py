#!/usr/bin/env python3
"""Check managed PM ownership, real LTE predecessor and no replay after any debug or deep failure."""

from contextlib import nullcontext
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('managed_generation5_PM', ROOT / 'scripts/pecm30-managed-generation5-pm.py')
PM = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PM)
STATE_SPECIFICATION = importlib.util.spec_from_file_location('managed_generation5_PM_state',
                                                            ROOT / 'scripts/pecm30-managed-generation5-pm-state.py')
STATE = importlib.util.module_from_spec(STATE_SPECIFICATION)
STATE_SPECIFICATION.loader.exec_module(STATE)


class ManagedPMTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_load_hardware(self):
        with patch('sys.argv', ['PM']), patch.object(PM, 'hardware') as hardware, patch('builtins.print'):
            PM.main()
            hardware.assert_not_called()
        for action in ('--execute', '--preflight-only'):
            with self.subTest(action=action), patch('sys.argv', ['PM', action]), patch.object(PM, 'hardware') as hardware:
                with self.assertRaises(SystemExit):
                    PM.main()
                hardware.assert_not_called()

    def test_real_managed_LTE_predecessor_and_source_progress_are_frozen(self):
        base = ROOT / 'artifacts/pecm30-md-recovery-20261210/managed-LTE-v1/var/lib/pecm30-creg-state-20261210' / PM.LTE.name
        for name, expected in PM.LTE_RECORDS.items():
            self.assertEqual(hashlib.sha256((base / name).read_bytes()).hexdigest(), expected)
        result = json.loads((base / 'generation5-result.json').read_text())
        self.assertEqual(result['generation'], 5)
        self.assertFalse(result['data_enabled'])
        before = json.loads((base / 'generation5-before.json').read_text())
        after = json.loads((base / 'generation5-after.json').read_text())
        self.assertEqual(PM.owner_identity(before['owner']), PM.owner_identity(after['owner']))
        self.assertGreater(int(after['owner']['source_requests_on']), int(before['owner']['source_requests_on']))

    def test_only_real_source_counters_are_excluded_from_resource_identity(self):
        owner = {'generation': '5', 'fault_events': '0', 'source_pending': 'N', 'source_requests_on': '7043',
                 'source_requests_off': '7043', 'refcnt': '2', 'rail_enables': '3'}
        self.assertEqual(PM.owner_identity(owner), PM.owner_identity({**owner, 'source_requests_on': '8000', 'source_requests_off': '8000'}))
        for field, value in (('generation', '6'), ('fault_events', '1'), ('source_pending', 'Y'), ('refcnt', '3'), ('rail_enables', '0')):
            with self.subTest(field=field):
                self.assertNotEqual(PM.owner_identity(owner), PM.owner_identity({**owner, field: value}))

    def test_unrecorded_debug_or_kernel_history_is_rejected(self):
        engine = SimpleNamespace(COUNTERS=('attempts', 'resumes'))
        before = {'invariants': {'generation': 5}, 'stats': {'success': '17', 'fail': '0'},
                  'parameters': {'attempts': '0', 'resumes': '0'}}
        PM.continuous(engine, before, copy.deepcopy(before))
        for section, field, value in (('invariants', 'generation', 6), ('stats', 'success', '18'),
                                       ('stats', 'fail', '1'), ('parameters', 'attempts', '1')):
            after = copy.deepcopy(before)
            after[section][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'unrecorded PM'):
                PM.continuous(engine, before, after)

    def components(self, directory):
        core, device, engine, deep, reader = (MagicMock() for _ in range(5))
        device.lock.return_value = nullcontext()
        device.command.return_value = 'model-only diagnostic log'
        engine.STAGES = ('devices', 'platform', 'processors', 'core')
        engine.COUNTERS = ('attempts', 'resumes')
        engine.BASE = Path(directory) / 'debug'
        snapshot = {'invariants': {}, 'stats': {'success': '17'}, 'parameters': {'attempts': '0', 'resumes': '0'},
                    'native_progress': {'at_rx_bytes': 1, 'at_tty_tx_sent_bytes': 1}}
        reader.snapshot.return_value = snapshot
        device.progress.return_value = {'at_rx_bytes': 2, 'at_tty_tx_sent_bytes': 2}
        core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))

        def debug(stage, boot, hardware, base):
            path = base / boot / stage
            path.mkdir(parents=True)
            (path / 'after.json').write_text(json.dumps(snapshot))

        engine.run.side_effect = debug
        deep.run.return_value = {'real_sleep_verified': True}
        return core, device, engine, deep, reader, snapshot

    def test_four_stages_then_one_real_sleep_and_fresh_MM_traffic_are_required(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(PM, 'EVIDENCE', Path(directory) / 'once'):
            core, device, engine, deep, reader, before = self.components(directory)
            with patch.object(PM, 'preflight', return_value=before):
                result = PM.run(core, device, engine, deep, reader, execute=True)
            self.assertEqual(result['completed'], ['pm_test=' + stage for stage in engine.STAGES] + ['real-RTC-15s'])
            deep.run.assert_called_once()
            self.assertEqual(len(engine.run.call_args_list), 4)
            self.assertEqual(result['state'], 'managed-generation5-four-debug-real-RTC-and-native-progress-verified')
            self.assertFalse(result['data_enabled'])

    def test_any_debug_failure_prevents_deeper_stages_and_real_sleep(self):
        for failed_stage in ('devices', 'platform', 'processors', 'core'):
            with self.subTest(stage=failed_stage), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(PM, 'EVIDENCE', Path(directory) / 'once'):
                core, device, engine, deep, reader, before = self.components(directory)
                actual_debug = engine.run.side_effect

                def debug(stage, *arguments, **keywords):
                    if stage == failed_stage:
                        raise ValueError('injected debug failure')
                    actual_debug(stage, *arguments, **keywords)

                engine.run.side_effect = debug
                with patch.object(PM, 'preflight', return_value=before), self.assertRaises(ValueError):
                    PM.run(core, device, engine, deep, reader, execute=True)
                deep.run.assert_not_called()
                self.assertEqual(engine.run.call_count, engine.STAGES.index(failed_stage) + 1)
                self.assertEqual(json.loads((PM.EVIDENCE / 'result.json').read_text())['state'], 'failed-no-retry')

    def test_early_wake_remains_a_failed_real_sleep_without_retry(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(PM, 'EVIDENCE', Path(directory) / 'once'):
            core, device, engine, deep, reader, before = self.components(directory)
            deep.run.side_effect = ValueError('RTC delivery unproved')
            with patch.object(PM, 'preflight', return_value=before), self.assertRaisesRegex(ValueError, 'RTC delivery'):
                PM.run(core, device, engine, deep, reader, execute=True)
            deep.run.assert_called_once()
            result = json.loads((PM.EVIDENCE / 'result.json').read_text())
            self.assertEqual(result['state'], 'failed-no-retry')
            self.assertNotIn('real-RTC-15s', result['completed'])

    def test_actual_four_debug_plus_one_RTC_chain_is_not_twenty_two_real_sleeps(self):
        engine = STATE.load('actual_managed_PM_engine_test', ROOT / 'scripts/pecm30-radio-pm-test.py',
                            '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
        evidence = (ROOT / 'artifacts/pecm30-md-recovery-20261210/managed-PM-v1/var/lib/pecm30-creg-state-20261210' /
                    STATE.EVIDENCE.name)
        final = STATE.classify(PM, engine, lambda name: (evidence / name).read_text())
        self.assertEqual(final['parameters']['svc_pm_attempts'], '5')
        self.assertEqual(final['parameters']['svc_pm_noirq_count'], '4')
        self.assertEqual(final['stats']['success'], '22')

    def test_actual_short_sleep_or_counter_evidence_cannot_be_rewritten(self):
        engine = STATE.load('actual_managed_PM_engine_tamper_test', ROOT / 'scripts/pecm30-radio-pm-test.py',
                            '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
        evidence = (ROOT / 'artifacts/pecm30-md-recovery-20261210/managed-PM-v1/var/lib/pecm30-creg-state-20261210' /
                    STATE.EVIDENCE.name)
        for name in ('result.json', 'debug/' + STATE.BOOT_ID + '/core/after.json',
                     'deep-rtc-15s-' + STATE.BOOT_ID + '/result.json', 'final-health.json'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'chain changed'):
                STATE.classify(PM, engine, lambda requested: '{}' if requested == name else (evidence / requested).read_text())

    def test_checkpoint_default_or_wrong_boot_does_not_load_hardware(self):
        with patch('sys.argv', ['state']), patch.object(STATE, 'hardware') as hardware, patch('builtins.print'):
            STATE.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute']), patch.object(STATE, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                STATE.main()
            hardware.assert_not_called()


if __name__ == '__main__':
    unittest.main()
