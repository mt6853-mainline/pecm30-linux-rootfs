#!/usr/bin/env python3
"""Replay the actual generation-4 LTE predecessor and independently sealed generation-5/6 campaign."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('generation5_fixtures', ROOT / 'scripts/test-pecm30-managed-source.py')
BUILD = FIXTURE.BUILD
EVIDENCE = (ROOT / 'artifacts/pecm30-md-recovery-20261210/fallback-LTE-v1/var/lib/pecm30-creg-state-20261210' /
            BUILD.GENERATION4_LTE)
OBSERVER = load('generation5_actual_observer', ROOT / 'scripts/pecm30-managed-generation5-state.py')
VALIDATION = load('generation5_actual_validation', ROOT / 'scripts/build-pecm30-managed-validation.py')
MANAGED_EVIDENCE = (ROOT / 'artifacts/pecm30-md-recovery-20261210/managed-generation5-v1/var/lib/'
                    'pecm30-creg-state-20261210/managed-source-generation5-v1' / ('attempt-' + BUILD.BOOT_ID))


class Generation5Tests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.directory.cleanup)
        self.tools = Path(self.directory.name) / 'candidate'
        BUILD.build(self.tools, EVIDENCE)
        self.controller = load('actual_generation5_candidate', self.tools / 'pecm30-managed-source-once.py')
        self.controller.EVIDENCE = Path(self.directory.name) / 'attempt'
        self.device = FIXTURE.Hardware()
        self.device.baseline.update(generation='4', released_generation='3', source_requests_on='0', source_requests_off='0')
        self.device.current = dict(self.device.baseline)
        self.device.current['refcnt'] = '2'
        self.device.request = False

    def test_exact_predecessor_and_distinct_callbacks_are_sealed(self):
        controller = self.controller
        self.assertEqual(controller.INITIAL_GENERATION, 4)
        self.assertEqual(str(controller.BASE), BUILD.GENERATION4_BASE)
        self.assertEqual(controller.FACTORY_HASH, BUILD.GENERATION4_FACTORY_HASH)
        self.assertEqual(len(controller.PREDECESSOR_RECORDS), 6)
        self.assertNotEqual(controller.TIMER, FIXTURE.MANAGED.TIMER)
        for profile, flag in (('managed', '1'), ('fallback', '0')):
            runtime = (self.tools / (profile + '-runtime')).read_text()
            subprocess.run(['sh', '-n'], input=runtime, text=True, check=True)
            self.assertIn(BUILD.GENERATION4_BASE + '/pecm30-managed-source-once.py', runtime)
            self.assertIn('md_src_lock_en=' + flag, runtime)
            self.assertNotIn(BUILD.BASE + '/pecm30-managed-source-once.py', runtime)

    def test_actual_LTE_predecessor_keeps_resources_PM_and_native_owners(self):
        before = json.loads((EVIDENCE / 'generation4-before.json').read_text())
        after = json.loads((EVIDENCE / 'generation4-after.json').read_text())
        for name in ('owner', 'owners', 'stats', 'records'):
            self.assertEqual(before[name], after[name])
        self.assertEqual(after['owner']['generation'], '4')
        self.assertEqual(after['stats']['success'], '17')
        self.assertFalse(json.loads((EVIDENCE / 'generation4-result.json').read_text())['data_enabled'])

    def test_generation4_releases_once_before_managed_generation5(self):
        controller, device = self.controller, self.device
        with patch.object(controller, 'hardware', return_value=(FIXTURE.SOURCE, device)), \
                patch.object(controller, 'preflight', return_value=device.original):
            result = controller.run(execute=True)
        self.assertEqual(result['state'], 'same-owner-generation5-managed-source-and-native-registration-verified')
        self.assertEqual((device.releases, device.runtime_starts), (1, 1))
        self.assertEqual((device.owner()['generation'], device.owner()['released_generation']), ('5', '4'))
        self.assertEqual((device.owner()['source_requests_on'], device.owner()['source_requests_off']), ('7', '7'))

    def test_failed_managed_generation5_has_only_one_ordered_disabled_generation6_fallback(self):
        controller, device = self.controller, self.device
        device.failed_runtime = True
        with patch.object(controller, 'hardware', return_value=(FIXTURE.SOURCE, device)), \
                patch.object(controller, 'preflight', return_value=device.original):
            result = controller.run(execute=True)
        self.assertIn('ordered-source-disabled-fallback', result['state'])
        self.assertEqual((device.releases, device.runtime_starts), (2, 2))
        self.assertEqual((device.owner()['generation'], device.owner()['released_generation']), ('6', '5'))
        self.assertEqual(device.owner()['fault_events'], '1')
        self.assertFalse(device.source_enabled)

    def test_old_generations_cannot_pass_new_campaign_release_gate(self):
        for generation in (2, 3, 6):
            self.device.current['generation'] = str(generation)
            with self.subTest(generation=generation), self.assertRaisesRegex(ValueError, 'unsupported generation'):
                self.controller.stop_release(FIXTURE.SOURCE, self.device, lambda name, action: action(), 'original')
            self.assertEqual(self.device.history, [])

    def test_next_campaign_preserves_busy_startup_but_strict_final_acceptance(self):
        controller, device = self.controller, self.device
        released = {**device.owner(), 'generation': '4', 'released_generation': '4'}
        context = {'released_owner': released, 'generation': 5, 'source_enabled': True}
        owner = {**device.owner(), 'generation': '5', 'released_generation': '4', 'source_pending': 'Y',
                 'source_awake': 'Y', 'source_requests_on': '4938', 'source_requests_off': '4937'}
        controller.verify_starting_owner(owner, context)
        with self.assertRaises(ValueError):
            controller.verify_online_owner(owner, context)

    def test_unproved_LTE_or_modified_generation_is_not_packaged(self):
        altered = Path(self.directory.name) / 'altered'
        altered.mkdir()
        (altered / 'registration').mkdir()
        for name in ('generation4-result.json', 'generation4-before.json', 'generation4-after.json',
                     'registration/result.json', 'registration/lte-modem.json', 'registration/restored-modem.json'):
            (altered / name).write_bytes((EVIDENCE / name).read_bytes())
        result = json.loads((altered / 'generation4-result.json').read_text())
        result['generation'] = 2
        (altered / 'generation4-result.json').write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, 'unproved'):
            BUILD.build(Path(self.directory.name) / 'rejected', altered)
        self.assertFalse((Path(self.directory.name) / 'rejected').exists())

    def test_actual_managed_success_retains_7043_balanced_source_pairs_and_full_predecessor_release(self):
        accepted = OBSERVER.classify(self.controller, FIXTURE.SOURCE, lambda name: (MANAGED_EVIDENCE / name).read_text())
        owner = accepted['managed-online.json']['owner']
        self.assertEqual((owner['generation'], owner['source_requests_on'], owner['source_requests_off']), ('5', '7043', '7043'))
        self.assertEqual(owner['fault_events'], '0')
        released = accepted['original-released.json']['owner']
        self.assertEqual([released[name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])

    def test_actual_managed_outcome_cannot_be_replaced_with_fallback_or_synthetic_success(self):
        changed = json.loads((MANAGED_EVIDENCE / 'result.json').read_text())
        changed['state'] = 'managed-source-failed-ordered-source-disabled-fallback-registered'
        with self.assertRaisesRegex(ValueError, 'evidence changed'):
            OBSERVER.classify(self.controller, FIXTURE.SOURCE,
                              lambda name: json.dumps(changed) if name == 'result.json' else (MANAGED_EVIDENCE / name).read_text())

    def test_new_LTE_controller_pins_managed_source_generation_and_actual_new_MM_owners(self):
        destination = Path(self.directory.name) / 'validation'
        VALIDATION.build(destination, MANAGED_EVIDENCE)
        modes = load('generation5_actual_modes', destination / 'managed-LTE-tools-v1/pecm30-fallback-lte-once.py')
        self.assertEqual((modes.GENERATION, modes.SOURCE_ENABLED), (5, '1'))
        self.assertEqual(modes.OWNERS, {'ModemManager': ('185272', '0'), 'pecm30-gsm-mux': ('185225', '0')})
        self.assertNotEqual(str(modes.EVIDENCE), str(EVIDENCE))
        before = {name: {} for name in ('owners', 'stats', 'records')}
        before['owner'] = {'generation': '5', 'source_requests_on': '7043', 'source_requests_off': '7043', 'fault_events': '0'}
        after = {**before, 'owner': {**before['owner'], 'source_requests_on': '8000', 'source_requests_off': '8000'}}
        modes.verify_continuity(before, after)
        with self.assertRaisesRegex(ValueError, 'did not progress'):
            modes.verify_continuity(before, before)
        with self.assertRaisesRegex(ValueError, 'changed owner'):
            modes.verify_continuity(before, {**after, 'owner': {**after['owner'], 'fault_events': '1'}})


if __name__ == '__main__':
    unittest.main()
