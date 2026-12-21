#!/usr/bin/env python3
"""Independently replay actual completed sleep evidence without accessing the phone."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'artifacts/pecm30-radio-long-sleep-20261210/device-completed.tar.gz'
ARCHIVE_HASH = '70c2c085a987ac6bf3b3ca7ac02a954141fceb30668c958d3f69b485da9855d5'


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


LONG = load('captured_long_sleep', 'pecm30-radio-long-sleep.py')
PM = load('captured_long_pm', 'pecm30-radio-pm-test.py')
PROOF = load('captured_long_physical', 'pecm30-radio-ccif-wake-proof.py')


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('original device archive changed')
        with tarfile.open(ARCHIVE) as archive:
            cls.raw = {member.name: archive.extractfile(member).read() for member in archive.getmembers()
                       if member.isfile()}
        cls.prefix = LONG.BOOT_ID + '/'

    def record(self, relative):
        return json.loads(self.raw[self.prefix + relative])

    def sha256(self, relative):
        return hashlib.sha256(self.raw[self.prefix + relative]).hexdigest()

    def test_actual_counter_owner_and_hash_lineage_for_both_cycles(self):
        overall = self.record('result.json')
        self.assertFalse(overall['all_requested_RTC_windows_verified'])
        self.assertEqual(overall['state'], 'physical-wake-recovery-verified-long-RTC-windows-still-incomplete')
        self.assertEqual(overall['plan_seconds'], [120, 300])
        self.assertEqual(len(overall['completed_cycles']), 2)
        previous = LONG.PREDECESSOR_HASHES['result.json']
        for index, seconds in enumerate((120, 300), 1):
            directory = f'{index:02d}-{seconds}s/'
            before, after = (self.record(directory + name) for name in ('before.json', 'after.json'))
            PM.verify(before, after, 'core')
            result = self.record(directory + 'result.json')
            self.assertEqual(result['boot_id'], LONG.BOOT_ID)
            self.assertEqual(result['manifest_sha256'], PM.MANIFEST_HASH)
            self.assertEqual(result['predecessor_sha256'], previous)
            accepted = self.record(directory + 'accepted-outcome.json')
            self.assertEqual(accepted['result_sha256'], self.sha256(directory + 'result.json'))
            self.assertEqual(accepted['native_progress_sha256'], self.sha256(directory + 'native-progress.json'))
            previous = self.sha256(directory + 'accepted-outcome.json')
        self.assertEqual(after['stats']['success'], '9')
        self.assertEqual(after['stats']['fail'], '0')

    def test_120_second_request_is_real_deep_and_delivered_by_the_rtc_child(self):
        result = self.record('01-120s/result.json')
        armed = self.record('01-120s/armed.json')
        start, finish = result['clock_before'], result['clock_after']
        duration = finish['boottime_ns'] - start['boottime_ns'] - finish['monotonic_ns'] + start['monotonic_ns']
        self.assertEqual(duration, 118379085699)
        self.assertEqual(duration, result['observed_suspended_ns'])
        self.assertGreaterEqual(duration, (armed['remaining_seconds'] - 2) * 10**9)
        self.assertTrue(result['requested_window_verified'])
        self.assertEqual((result['RTC_child_IRQ_before'], result['RTC_child_IRQ_after']), (5, 6))
        self.assertEqual(result['alarm_after'], '')
        dmesg = self.raw[self.prefix + '01-120s/dmesg.log'].decode()
        current = []
        for line in dmesg.splitlines():
            timestamp = re.match(r'^\[\s*([0-9]+\.[0-9]+)\]', line)
            if timestamp and start['monotonic_ns'] / 1e9 - 0.25 <= float(timestamp[1]) <= finish['monotonic_ns'] / 1e9 + 0.25:
                current.append(line)
        trace = '\n'.join(current)
        self.assertIn('PM: suspend entry (deep)', trace)
        self.assertIn('PM: suspend exit', trace)
        self.assertNotIn('suspend debug: Waiting', trace)

    def test_actual_300_second_early_wake_is_independent_physical_proof_not_full_window(self):
        directory = '02-300s/'
        records = [self.record(directory + name) for name in ('result.json', 'before.json', 'after.json', 'armed.json')]
        report = PROOF.verify(*records, self.raw[self.prefix + directory + 'dmesg.log'].decode(),
                              self.raw[self.prefix + directory + 'interrupts.txt'].decode(), PM, 300)
        stored = self.record(directory + 'physical-wake-proof.json')
        for name, value in report.items():
            self.assertEqual(stored[name], value)
        for name, expected in stored['input_sha256'].items():
            self.assertEqual(self.sha256(directory + name), expected)
        self.assertEqual(report['observed_suspended_ns'], 76234349927)
        self.assertEqual(report['max_current_cycle_AT_rx_bytes'], 405)
        self.assertEqual(records[0]['state'], 'failed-no-retry')
        self.assertFalse(records[0]['requested_window_verified'])
        self.assertFalse(report['requested_RTC_window_verified'])

    def test_native_recovery_is_fresh_transmit_and_physical_receive_after_each_cycle(self):
        for directory in ('01-120s/', '02-300s/'):
            progress = self.record(directory + 'native-progress.json')
            for name in ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events'):
                self.assertGreater(progress['after'][name], progress['before'][name])
            for name in ('svc_irq_fault', 'at_tty_tx_fault', 'md_exceptions'):
                self.assertEqual(progress['after'][name], 0)
            self.assertFalse(progress['raw_AT_opened'])
            self.assertFalse(progress['commands_sent'])

    def test_actual_early_wake_rejects_mutated_callback_owner_and_irq_evidence(self):
        directory = '02-300s/'
        original = [self.record(directory + name) for name in ('result.json', 'before.json', 'after.json', 'armed.json')]
        trace = self.raw[self.prefix + directory + 'dmesg.log'].decode()
        interrupts = self.raw[self.prefix + directory + 'interrupts.txt'].decode()
        for change in ('owner', 'refused', 'IRQ'):
            records = copy.deepcopy(original)
            changed_interrupts = interrupts
            if change == 'owner':
                records[2]['invariants']['owners']['ModemManager']['MainPID'] = '99999'
            elif change == 'refused':
                records[2]['parameters']['svc_pm_refused'] = '1'
            else:
                changed_interrupts = interrupts.replace('pecm30-md-ccif', 'not-the-MD-owner')
            with self.subTest(change=change), self.assertRaises(ValueError):
                PROOF.verify(*records, trace, changed_interrupts, PM, 300)


if __name__ == '__main__':
    unittest.main()
