#!/usr/bin/env python3
"""Replay the actual frozen wake and reject RTC, wrong owner, stale logs, debug time and callback failures."""

import copy
import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


PROOF = load('physical_ccif_proof', 'pecm30-radio-ccif-wake-proof.py')
PM = load('physical_ccif_pm', 'pecm30-radio-pm-test.py')
ARCHIVE = ROOT / 'artifacts/pecm30-radio-sleep-series-20261210/device-first-attempt.tar.gz'


class ProofTests(unittest.TestCase):
    def setUp(self):
        prefix = 'var/lib/pecm30-radio-sleep-series-20261210/' + PROOF.BOOT_ID + '/01-30s/'
        with tarfile.open(ARCHIVE) as archive:
            self.raw = {name: archive.extractfile(prefix + name).read() for name in PROOF.HASHES}
        self.record, self.before, self.after, self.armed = [json.loads(self.raw[name]) for name in
                                                           ('result.json', 'before.json', 'after.json', 'armed.json')]
        self.dmesg = self.raw['dmesg.log'].decode()
        self.interrupts = self.raw['interrupts.txt'].decode()

    def verify(self):
        return PROOF.verify(self.record, self.before, self.after, self.armed, self.dmesg, self.interrupts, PM)

    def test_real_captured_cycle_proves_ccif_but_not_full_requested_rtc_window(self):
        result = self.verify()
        self.assertTrue(result['real_physical_MD_wake_verified'])
        self.assertFalse(result['requested_RTC_window_verified'])
        self.assertEqual(result['observed_suspended_ns'], 25699381079)
        self.assertEqual(result['max_current_cycle_AT_rx_bytes'], 409)
        self.assertFalse(result['hardware_access'])

    def test_default_does_not_read_device_or_evidence(self):
        with patch('sys.argv', ['proof']), patch.object(PROOF, 'digest') as read, patch('builtins.print'):
            PROOF.main()
            read.assert_not_called()

    def test_actual_all_input_hashes_and_byte_change_rejection(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            root = Path(directory)
            cycle = root / PROOF.BOOT_ID / '01-30s'
            cycle.mkdir(parents=True)
            for name, raw in self.raw.items():
                (cycle / name).write_bytes(raw)
            (root / 'runner.py').write_bytes((ROOT / 'scripts/pecm30-radio-sleep-series.py').read_bytes())
            self.assertTrue(PROOF.classify(cycle, PM)['real_physical_MD_wake_verified'])
            (cycle / 'result.json').write_bytes(self.raw['result.json'] + b'\n')
            with self.assertRaisesRegex(ValueError, 'evidence changed'):
                PROOF.classify(cycle, PM)

    def test_wrong_wake_irq_or_rtc_firing_is_not_an_md_wake(self):
        for key, value in (('wake_irq_after', 133), ('RTC_child_IRQ_after', 4), ('alarm_after', '')):
            with self.subTest(key=key):
                original = self.record[key]
                self.record[key] = value
                with self.assertRaises(ValueError):
                    self.verify()
                self.record[key] = original

    def test_old_or_debug_stage_logs_do_not_prove_current_real_deep(self):
        original = self.dmesg
        for text in ('[ 1.0] PM: suspend entry (deep)\n[ 1.5] PM: suspend exit',
                     original.replace('PM: suspend exit', 'debug exit'),
                     original + '\n[ 1780.0] suspend debug: Waiting for 5 second(s).'):
            with self.subTest(text=text[-100:]):
                self.dmesg = text
                with self.assertRaises(ValueError):
                    self.verify()
        self.dmesg = original

    def test_owner_change_or_callback_refusal_is_not_success(self):
        original = copy.deepcopy(self.after)
        self.after['invariants']['owners']['ModemManager']['MainPID'] = '99999'
        with self.assertRaises(ValueError):
            self.verify()
        self.after = copy.deepcopy(original)
        self.after['parameters']['svc_pm_refused'] = '1'
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_physical_irq_owner_or_missing_real_rx_is_rejected(self):
        self.interrupts = self.interrupts.replace('194 Level     pecm30-md-ccif', '196 Level     other-owner')
        with self.assertRaises(ValueError):
            self.verify()
        self.interrupts = self.raw['interrupts.txt'].decode()
        self.dmesg = self.dmesg.replace('at rx ch=10', 'not-an-RX')
        with self.assertRaises(ValueError):
            self.verify()

    def test_other_reviewed_duration_requires_explicit_matching_request(self):
        for seconds in (60, 120, 300):
            with self.subTest(seconds=seconds):
                self.record['requested_alarm_seconds'] = seconds
                with self.assertRaises(ValueError):
                    self.verify()
                result = PROOF.verify(self.record, self.before, self.after, self.armed,
                                      self.dmesg, self.raw['interrupts.txt'].decode(), PM, seconds)
                self.assertEqual(result['requested_alarm_seconds'], seconds)
                self.assertFalse(result['requested_RTC_window_verified'])

    def test_unreviewed_duration_cannot_expand_the_capture_scope(self):
        for seconds in (0, 29, 301, 3600):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                PROOF.verify(self.record, self.before, self.after, self.armed,
                             self.dmesg, self.interrupts, PM, seconds)


if __name__ == '__main__':
    unittest.main()
