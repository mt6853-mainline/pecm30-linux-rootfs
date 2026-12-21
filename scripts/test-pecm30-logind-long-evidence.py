#!/usr/bin/env python3
"""Verify actual long-RTC/physical-MD-wake records and the no-SMC source inspection, without hardware access."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-long-RTC-v16-checkpoint.tar.gz'
ARCHIVE_HASH = '197264b5cf53dcb67c047ca3ce261446401036fa42e18921bee19942d02ab71d'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = 'var/lib/pecm30-creg-state-20261210/'
GROUP = BASE + 'logind-series-v16-' + BOOT + '/'


def load(name, filename, expected):
    path = ROOT / filename
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed long-window verifier changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SERIES = load('long_actual_series', 'artifacts/pecm30-md-recovery-20261210/logind-v16-frozen-series.py',
              '26cbf488371ae0c1c7c4240b2b02ab88ac17986cf125c7bedffb9084a642b2ac')
SERIES.configure_campaign('v16')
PM = load('long_actual_PM', 'scripts/pecm30-radio-pm-test.py', '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
BACKEND = load('long_actual_backend', 'scripts/pecm30-logind-radio-test.py', SERIES.BACKEND_HASH)
JOURNAL = load('long_actual_journal', 'scripts/pecm30-logind-radio-journal.py', SERIES.JOURNAL_HASH)
OBSERVER = load('long_actual_observer', 'scripts/pecm30-logind-long-state.py',
                '02eb43e19dc1fd0e95071cf0b3164a1ef2a227330253326d753fd5a36cb3d5a6')


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('private actual long-window archive changed')
        cls.archive = tarfile.open(ARCHIVE, 'r:gz')

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def read(self, path):
        return self.archive.extractfile(path).read().decode('utf-8')

    def value(self, path):
        return json.loads(self.read(path))

    def classify(self, replacement=None):
        def read(relative):
            return replacement[relative] if replacement and relative in replacement else self.read(GROUP + relative)

        return OBSERVER.classify(SERIES, BACKEND, PM, JOURNAL, read)

    def test_real_classifier_accepts_RTC120_but_preserves_RTC300_failure(self):
        result = self.classify()
        self.assertTrue(result['RTC120_full_window_verified'])
        self.assertFalse(result['RTC300_full_window_verified'])
        self.assertEqual(result['RTC120_observed_suspended_ns'], 110_668_581_853)
        self.assertEqual(result['RTC300_observed_suspended_ns'], 122_113_282_468)
        self.assertEqual((result['physical_RX_packets_delta'], result['physical_RX_bytes_delta']), (1, 405))
        self.assertFalse(result['exact_wake_payload_identified'])
        self.assertEqual(self.value(GROUP + 'result.json')['completed'], ['rtc-120s'])

    def test_actual_PM_objects_and_predecessor_hashes_remain_contiguous(self):
        previous = self.value(BASE + 'logind-series-v15-' + BOOT + '/after.json')
        predecessor = hashlib.sha256(self.read(BASE + 'logind-series-v15-' + BOOT + '/result.json').encode()).hexdigest()
        for stage in ('rtc-120s', 'rtc-300s'):
            before, after = self.value(GROUP + stage + '/before.json'), self.value(GROUP + stage + '/after.json')
            SERIES.continuous(PM, previous, before)
            PM.verify(before, after, 'core')
            self.assertEqual(self.value(GROUP + stage + '/result.json')['predecessor_sha256'], predecessor)
            previous = after
            predecessor = hashlib.sha256(self.read(GROUP + stage + '/result.json').encode()).hexdigest()
        self.assertEqual((previous['stats']['success'], previous['stats']['fail']), ('17', '0'))
        self.assertEqual(previous['parameters']['svc_pm_noirq_count'], '14')
        self.assertTrue(previous['modem']['dbus-path'].endswith('/7'))

    def test_300_return_was_non_RTC_with_alarm_armed_and_no_new_native_TX(self):
        observation = self.value(GROUP + 'rtc-300s/returned-observation.json')
        self.assertEqual(observation['wake_irq_observation']['irq'], 223)
        self.assertEqual(observation['RTC_child_IRQ_after'], observation['RTC_child_IRQ_before'])
        self.assertEqual(observation['alarm_after'], str(self.value(GROUP + 'rtc-300s/alarm-ownership.json')['epoch']))
        self.assertEqual(observation['physical_transport_before']['at_tty_tx_sent_bytes'],
                         observation['physical_transport_after']['at_tty_tx_sent_bytes'])
        interrupts = self.read(BASE + 'checkpoint-long-RTC-v16/interrupts.txt')
        self.assertTrue(any(line.strip().startswith('223:') and 'pecm30-md-ccif' in line for line in interrupts.splitlines()))

    def test_clock_probe_only_inspected_and_returned_owner_reference(self):
        directory = BASE + 'source-inspect-v1/inspect-' + BOOT + '/'
        result, loaded = self.value(directory + 'result.json'), self.value(directory + 'loaded.json')
        before, after = self.value(directory + 'before.json'), self.value(directory + 'after.json')
        self.assertEqual(result['state'], 'readonly-source-register-and-reference-roundtrip-verified-no-SMC')
        self.assertIs(result['hardware_SMC_sent'], False)
        self.assertIs(result['module_execute'], False)
        self.assertEqual(result['actual_source_register_before'], 0x40)
        self.assertEqual((loaded['probe']['execute'], loaded['probe']['attempted'], loaded['probe']['inspected']), ('N', 'N', 'Y'))
        self.assertEqual((before['invariants']['persistent_owner']['refcnt'], loaded['owner']['refcnt'],
                          after['invariants']['persistent_owner']['refcnt']), ('2', '3', '2'))
        self.assertEqual(before['invariants'], after['invariants'])
        self.assertEqual((loaded['owner']['source_requests_on'], loaded['owner']['source_requests_off']), ('0', '0'))

    def test_false_RTC_or_wrong_physical_waker_cannot_be_credited(self):
        observation = self.value(GROUP + 'rtc-300s/returned-observation.json')
        observation['wake_irq_observation']['irq'] = 133
        with self.assertRaises(ValueError):
            self.classify({'rtc-300s/returned-observation.json': json.dumps(observation)})
        outcome = self.value(GROUP + 'rtc-300s/result.json')
        outcome['RTC_full_window_verified'] = True
        with self.assertRaises(ValueError):
            self.classify({'rtc-300s/result.json': json.dumps(outcome)})

    def test_actual_final_state_has_no_pending_controller_probe_alarm_or_sleep_override(self):
        health = self.value(BASE + 'checkpoint-long-RTC-v16/health.json')
        owner = health['invariants']['persistent_owner']
        self.assertEqual((owner['generation'], owner['released_generation'], owner['source_requests_on'],
                          owner['source_requests_off'], owner['fault_events']), ('2', '1', '0', '0', '0'))
        units = self.value(BASE + 'checkpoint-long-RTC-v16/units.json')
        for name, state in units.items():
            if name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
                self.assertEqual(state['LoadState'], 'masked')
            elif name not in ('ModemManager', 'pecm30-gsm-mux'):
                self.assertIn(state['ActiveState'], ('inactive', 'failed'))
                self.assertEqual(state.get('MainPID', '0'), '0')
        policy = self.value(BASE + 'checkpoint-long-RTC-v16/policy.json')
        self.assertFalse(policy['probe_still_loaded'])
        self.assertIn('[none]', policy['PM_test'])
        self.assertIn(policy['RTC'], ('', '0'))
        self.assertEqual((policy['cpus'], policy['USB_UDC'], policy['at_rx_dump']), ('0-7', 'configured', '0'))

    def test_observer_default_and_wrong_boot_are_hardware_free(self):
        with patch('sys.argv', ['long']), patch.object(OBSERVER, 'hardware') as hardware, patch('builtins.print'):
            OBSERVER.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['long', '--seal']), patch.object(OBSERVER, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                OBSERVER.main()
            hardware.assert_not_called()


if __name__ == '__main__':
    unittest.main()
