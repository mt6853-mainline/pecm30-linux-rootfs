#!/usr/bin/env python3
"""Replay the real standard logind debug chain and RTC window, including the preserved optional-IRQ failure."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-standard-RTC-v15-checkpoint.tar.gz'
ARCHIVE_HASH = '9941e6eae713efecc8ca766d4ce02755ea20d30ea967d04d7a6e6e8b47073903'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = 'var/lib/pecm30-creg-state-20261210/'
GROUP = BASE + 'logind-series-v15-' + BOOT + '/'
PLATFORM = BASE + 'logind-platform-witness-v14-' + BOOT + '/'


def load(name, filename, expected):
    path = ROOT / filename
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed real-evidence verifier changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SERIES = load('standard_RTC_actual_series', 'artifacts/pecm30-md-recovery-20261210/logind-v15-frozen-series.py',
              'f3971dc902c61d244bdc9b2c907409033b4db15398f7fe49114e6fca96f93021')
PM = load('standard_RTC_frozen_PM', 'scripts/pecm30-radio-pm-test.py',
          '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
BACKEND = load('standard_RTC_actual_backend', 'scripts/pecm30-logind-radio-test.py', SERIES.BACKEND_HASH)
JOURNAL = load('standard_RTC_actual_journal', 'scripts/pecm30-logind-radio-journal.py', SERIES.JOURNAL_HASH)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('private real standard-RTC archive changed')
        cls.archive = tarfile.open(ARCHIVE, 'r:gz')

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def read(self, path):
        return self.archive.extractfile(path).read().decode('utf-8')

    def value(self, path):
        return json.loads(self.read(path))

    def test_platform_ENODATA_failure_is_preserved_and_independently_verified_without_repeat(self):
        original = BASE + 'logind-series-v14-' + BOOT + '/platform/'
        failure = self.value(original + 'result.json')
        self.assertEqual(failure['error'], '[Errno 61] No data available')
        proof = self.value(PLATFORM + 'result.json')
        self.assertIs(proof['new_sleep_requested'], False)
        self.assertEqual(proof['original_failure_sha256'], hashlib.sha256(self.read(original + 'result.json').encode()).hexdigest())
        PM.verify(self.value(PLATFORM + 'before.json'), self.value(PLATFORM + 'after.json'), 'platform')
        self.assertEqual(self.value(PLATFORM + 'after.json')['stats']['success'], '12')
        self.assertEqual(self.value(BASE + 'logind-series-v14-' + BOOT + '/result.json')['completed'], [])

    def test_processors_core_RTC_actual_PM_deltas_and_hash_lineage(self):
        previous = self.value(PLATFORM + 'after.json')
        predecessor = hashlib.sha256(self.read(PLATFORM + 'result.json').encode()).hexdigest()
        for stage in ('processors', 'core', 'rtc-30s'):
            directory = GROUP + stage + '/'
            before, after, result = (self.value(directory + name) for name in ('before.json', 'after.json', 'result.json'))
            SERIES.continuous(PM, previous, before)
            PM.verify(before, after, 'core' if stage == 'rtc-30s' else stage)
            self.assertEqual(result['predecessor_sha256'], predecessor)
            predecessor = hashlib.sha256(self.read(directory + 'result.json').encode()).hexdigest()
            self.assertEqual(result['native_EREG_post_resume_readback'], 5)
            previous = after
        self.assertEqual(previous['stats']['success'], '15')
        self.assertEqual(previous['parameters']['svc_pm_noirq_count'], '12')

    def test_real_RTC_uses_return_time_child_IRQ_and_none_stage_not_reprobe_elapsed_time(self):
        observation = self.value(GROUP + 'rtc-30s/returned-observation.json')
        self.assertEqual(SERIES.verify_returned_sleep(observation), 24_778_575_540)
        self.assertEqual((observation['RTC_child_IRQ_before'], observation['RTC_child_IRQ_after']), (4, 5))
        self.assertEqual(observation['alarm_after'], '')
        self.assertEqual(observation['wake_irq_observation'], {'irq': 133, 'errno': None})
        self.assertEqual(self.value(GROUP + 'rtc-30s/PM-ownership.json')['stage'], 'none')
        self.assertIs(self.value(GROUP + 'rtc-30s/result.json')['RTC_full_window_verified'], True)
        core = self.value(GROUP + 'core/result.json')
        self.assertGreater(core['observed_suspended_ns'], 4_000_000_000)
        self.assertIs(core['real_sleep_verified'], False)
        self.assertIs(core['RTC_full_window_verified'], False)

    def test_every_stage_has_new_native_resume_and_actual_child_invocation(self):
        invocations = set()
        for stage, modem in (('processors', '3'), ('core', '4'), ('rtc-30s', '5')):
            directory = GROUP + stage + '/'
            journal = self.read(directory + 'new-MM.log')
            self.assertEqual(BACKEND.native_resume(journal)['native_EREG_post_resume_readback'], 5)
            invocation = JOURNAL.invocation_from_journal(self.read(directory + 'systemd-sleep.jsonl'))
            self.assertEqual(invocation, self.value(directory + 'result.json')['systemd_sleep_invocation'])
            invocations.add(invocation)
            self.assertEqual(self.value(directory + 'after.json')['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/' + modem)
        self.assertEqual(len(invocations), 3)

    def test_runtime_mask_ownership_is_consistent_and_all_controls_are_terminal(self):
        mask_records = []
        for runtime in ('v14-platform', 'v15-processors', 'v15-core', 'v15-rtc-30s'):
            ownership = self.value('run/pecm30-logind-' + runtime + '-5521dcea/target-ownership.json')
            mask_records.append({name: record['mask'] for name, record in ownership['targets'].items()})
        self.assertTrue(all(record == mask_records[0] for record in mask_records))
        units = self.value(BASE + 'checkpoint-standard-RTC-v15/units.json')
        for name, state in units.items():
            if name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
                self.assertEqual(state['LoadState'], 'masked')
            elif name not in ('ModemManager', 'pecm30-gsm-mux'):
                self.assertIn(state['ActiveState'], ('inactive', 'failed'))
                self.assertEqual(state.get('MainPID', '0'), '0')

    def test_same_hardware_resources_no_data_and_no_new_MM_restart(self):
        health = self.value(BASE + 'checkpoint-standard-RTC-v15/health.json')
        owner = health['invariants']['persistent_owner']
        self.assertEqual((owner['generation'], owner['released_generation'], owner['fault_events'],
                          owner['source_requests_on'], owner['source_requests_off']), ('2', '1', '0', '0', '0'))
        self.assertEqual((health['invariants']['owners']['ModemManager']['MainPID'],
                          health['invariants']['owners']['ModemManager']['NRestarts']), ('68345', '1'))
        self.assertEqual(health['modem']['generic']['bearers'], [])
        self.assertEqual((health['stats']['success'], health['stats']['fail']), ('15', '0'))
        policy = self.value(BASE + 'checkpoint-standard-RTC-v15/policy.json')
        self.assertIn('[none]', policy['PM_test'])
        self.assertIn(policy['RTC'], ('', '0'))
        self.assertEqual((policy['cpus'], policy['USB_UDC'], policy['at_rx_dump']), ('0-7', 'configured', '0'))
        self.assertTrue(all(route.get('dev') == 'wlan0' for route in policy['default_routes']))


if __name__ == '__main__':
    unittest.main()
