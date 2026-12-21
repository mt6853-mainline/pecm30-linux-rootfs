#!/usr/bin/env python3
"""Recheck sealed wire evidence, rejected native-policy trials, rollback and LTE/NR regression."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'artifacts/pecm30-md-recovery-20261210'
ARCHIVE = BASE / 'device-creg-v1-v5-checkpoint.tar.gz'
ARCHIVE_HASH = '885ab544bc2ed25e209acd445222802e607d071e361a00873a75dff3864cf4ef'
PREFIX = 'pecm30-creg-state-20261210/'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST = '20658d3b911fc77942fd4a1c2c9b4beb0b0e8296314a714fc7d7a43588ad00a8'
PLUGIN = '7d764284c0fcac2b39332378dc887a1b70d7de09b0dd056bd576419f89c76327'


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('sealed notification and LTE evidence changed')
        cls.archive = tarfile.open(ARCHIVE)
        cls.addClassCleanup(cls.archive.close)

    def read(self, name):
        return self.archive.extractfile(PREFIX + name).read().decode()

    def document(self, name):
        return json.loads(self.read(name))

    def registered(self, modem, technology=None):
        self.assertEqual(modem['generic']['state'], 'registered')
        self.assertEqual(modem['generic']['bearers'], [])
        self.assertEqual(modem['3gpp']['registration-state'], 'home')
        self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
        if technology:
            self.assertIn(technology, modem['generic']['access-technologies'])

    def test_initialization_wire_really_reports_vendor_mode3(self):
        specification = importlib.util.spec_from_file_location('creg_evidence_decoder', ROOT / 'scripts/analyze-pecm30-gen2-rx.py')
        decoder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(decoder)
        prefix = 'MM-init-wire-network-state-only-' + BOOT + '/'
        self.assertEqual(self.read(prefix + 'exit-status').strip(), '0')
        start = float(self.read(prefix + 'uptime-before').split()[0])
        end = float(self.read(prefix + 'uptime-after').split()[0])
        result = decoder.decode(self.read(prefix + 'dmesg-after.log'), start, end, decoder.codec())
        replies = [frame['text'] for frame in result['frames'] if frame['dlci'] == 1]
        self.assertIn('\r\n+CREG: 3,1,"580032","221019002",11,0,0\r\n', replies)

    def test_rejected_v3_v4_v5_all_rolled_back_without_false_acceptance(self):
        names = set(self.archive.getnames())
        for version in ('3', '4', '5'):
            prefix = 'package-v' + version + '/upgrade-' + BOOT + '/'
            with self.subTest(version=version):
                before = self.document(prefix + 'before.json')
                self.assertEqual(before['old_manifest'], MANIFEST)
                self.assertEqual(before['old_plugin'], PLUGIN)
                self.assertEqual(before['mux_pid'], '21362')
                result = self.document(prefix + 'result.json')
                self.assertEqual(result['state'], 'plugin-update-failed')
                self.assertIn('readback log absent', result['error'])
                self.assertNotIn(PREFIX + prefix + 'accepted', names)
                self.assertNotIn(PREFIX + prefix + 'CS-policy-verified.json', names)
                self.registered(self.document(prefix + 'rolled-back.json'))
                self.assertEqual(hashlib.sha256(self.archive.extractfile(PREFIX + prefix + 'original-plugin.so').read()).hexdigest(), PLUGIN)

    def test_native_readback_is_still_mode3_not_a_generic_URC_filter_assumption(self):
        journal = self.read('checkpoint-v5/MM-39863.log')
        self.assertIn('native CREG initial query returned mode 3 on network DLCI3', journal)
        self.assertIn('CREG readback failed; native response=\'+CREG: 3,1,', journal)
        self.assertNotIn('native CREG policy verified mode 1', journal)

    def test_newest_LTE_and_automatic_NR_roundtrip_is_real_not_a_boot_retest(self):
        prefix = 'LTE-NR-baseline-v2-' + BOOT + '/'
        self.registered(self.document(prefix + 'lte-modem.json'), 'lte')
        self.registered(self.document(prefix + 'restored-modem.json'), '5gnr')
        self.assertEqual(self.document(prefix + 'lte-modem.json')['generic']['current-modes'], 'allowed: 4g; preferred: none')
        result = self.document(prefix + 'result.json')
        self.assertTrue(result['LTE_MM_mode_and_registration_verified'])
        self.assertFalse(result['data_enabled'])
        context = self.document(prefix + 'notification-package-context.json')
        self.assertEqual(context['manifest_sha256'], MANIFEST)
        self.assertFalse(context['automatic_boot_retested'])
        self.assertFalse(context['CS_policy_verified'])
        self.archive.getmember(PREFIX + prefix + 'original-allowed-modes-restored')

    def test_current_owner_health_and_PM_counters_did_not_change(self):
        snapshot = self.document('checkpoint-v5/current-health.json')
        self.registered(snapshot['modem'], '5gnr')
        owner = snapshot['invariants']['persistent_owner']
        for name, value in {'generation': '2', 'released_generation': '1', 'refcnt': '2', 'stage': '6',
                            'source_requests_on': '0', 'source_requests_off': '0', 'fault_events': '0'}.items():
            self.assertEqual(owner[name], value)
        for name, value in {'svc_pm_attempts': '5', 'svc_pm_suspends': '5', 'svc_pm_resumes': '5',
                            'svc_pm_noirq_count': '4', 'md_exceptions': '0', 'svc_pm_fault': '0',
                            'at_tty_tx_fault': '0'}.items():
            self.assertEqual(snapshot['parameters'][name], value)
        self.assertEqual(snapshot['stats']['success'], '5')
        self.assertEqual(snapshot['stats']['fail'], '0')
        for name, pid in (('ModemManager', '40203'), ('pecm30-gsm-mux', '21362')):
            self.assertEqual(snapshot['invariants']['owners'][name]['MainPID'], pid)

    def test_owned_controllers_and_timers_are_terminal_trace_and_RTC_clean(self):
        text = self.read('checkpoint-v5/controllers.txt')
        for block in text.strip().split('\n\n'):
            fields = dict(line.split('=', 1) for line in block.splitlines())
            self.assertIn(fields['ActiveState'], ('inactive', 'failed'))
            if not fields['Id'].endswith('.timer'):
                self.assertEqual(fields['MainPID'], '0')
        self.assertEqual(self.read('checkpoint-v5/at_rx_dump').strip(), '0')
        self.assertIn('[none]', self.read('checkpoint-v5/pm_test'))
        self.assertEqual(self.read('checkpoint-v5/wakealarm').strip(), '')

    def test_original_RIL_uses_a_distinct_location_filter_not_the_failed_standard_setter(self):
        path = BASE / 'ida-native-location-filter-v1.json'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), 'ec27598dc5280ef4a22e91863803a741ca2b377f1ced56bd9f72cb0613d90434')
        functions = json.loads(path.read_text())
        location = next(item['pseudocode'] for item in functions if item['address'] == '0x3817d0')
        self.assertIn('AT+ECREG=1', location)
        self.assertIn('AT+ECREG=0', location)
        self.assertNotIn('AT+CREG=1', location)


if __name__ == '__main__':
    unittest.main()
