#!/usr/bin/env python3
"""Verify real ECREG restoration, quoted feature discovery and the new LTE/NR checkpoint."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'artifacts/pecm30-md-recovery-20261210'
ARCHIVE = BASE / 'device-reg-feature-v10-checkpoint.tar.gz'
ARCHIVE_HASH = 'e5b6626fba17fa007d441b0be492a36d1fd9d81e552e35d0191cdd002d3737f8'
PREFIX = 'pecm30-creg-state-20261210/'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST = 'e67dcb1ec32cf60eadbac1279f330ebd264383fb7b4a0a9fb55c8c9dbd785ed7'
PLUGIN = '74c2cd3e900fbcab60576251de50588c700c02054faae5568cd38998bff74fca'


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('sealed native feature and restoration evidence changed')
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

    def test_actual_ECREG_query_is_zero_and_did_not_change_policy(self):
        prefix = 'package-v6/upgrade-' + BOOT + '/'
        proof = self.document(prefix + 'ECREG-query-observed.json')
        self.assertEqual(proof['native_ECREG_mode'], 0)
        self.assertFalse(proof['notification_settings_changed'])
        self.assertEqual(proof['MM_PID'], '43932')

    def test_failed_ECREG_policy_really_restored_zero_before_rollback(self):
        prefix = 'package-v7/upgrade-' + BOOT + '/'
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['state'], 'plugin-update-failed')
        self.assertNotIn(PREFIX + prefix + 'accepted', self.archive.getnames())
        proof = self.document(prefix + 'MM-stop-restoration-46446.json')
        self.assertTrue(proof['lease_requested'])
        self.assertTrue(proof['native_original_mode_restored'])
        journal = self.read('checkpoint-v10/MM-46446.log')
        self.assertIn('native ECREG original mode 0 restored on network DLCI3', journal)
        self.assertNotIn('native ECREG policy readback mode 1', journal)
        self.registered(self.document(prefix + 'rolled-back.json'))
        self.assertIn('native ECREG query mode 0', self.read('checkpoint-v10/MM-46717.log'))

    def test_wire_discovery_is_a_real_quoted_version_not_an_invented_capability(self):
        journal = self.read('checkpoint-v10/MM-49369.log')
        self.assertIn('native EMDVER raw bytes=757', journal)
        self.assertIn('\\"REG_REPORT_MODE\\",\\"5\\"', journal)
        self.assertIn('native EREG query mode 0', journal)
        for version in ('8', '9'):
            prefix = 'package-v' + version + '/upgrade-' + BOOT + '/'
            self.assertEqual(self.document(prefix + 'result.json')['state'], 'plugin-update-failed')
            self.assertNotIn(PREFIX + prefix + 'accepted', self.archive.getnames())
            self.registered(self.document(prefix + 'rolled-back.json'))

    def test_original_RIL_selects_the_EREG_family_by_feature_version(self):
        path = BASE / 'ida-registration-feature-gate-v1.json'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), 'f7408b12197958984f0fa323a101836b7a3207dc01f11a1a2a04848d4e0c58cc')
        constructor = next(item['pseudocode'] for item in json.loads(path.read_text()) if item['address'] == '0x37eb8c')
        self.assertIn('REG_REPORT_MODE', constructor)
        self.assertRegex(constructor, r'getFeatureVersion\([^\n]+== 5')
        self.assertIn('AT+EREG=5', constructor)
        instructions = json.loads((BASE / 'ida-location-mode-immediates-v1.json').read_text())
        for immediate in ('#3', '#9', '#5'):
            self.assertTrue(any(immediate in item['instruction'] for item in instructions))

    def test_accepted_candidate_only_proves_queries_not_filtering(self):
        prefix = 'package-v10/upgrade-' + BOOT + '/'
        proof = self.document(prefix + 'registration-feature-observed.json')
        self.assertEqual(proof['REG_REPORT_MODE_version'], 5)
        self.assertEqual(proof['native_EREG_mode'], 0)
        self.assertFalse(proof['notification_settings_changed'])
        self.assertEqual(proof['MM_PID'], '50720')
        self.archive.getmember(PREFIX + prefix + 'accepted')
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['plugin_sha256'], PLUGIN)
        self.assertFalse(result['data_enabled'])

    def test_latest_package_has_actual_LTE_and_automatic_NR_registration(self):
        prefix = 'LTE-NR-reg-feature-v10-' + BOOT + '/'
        self.registered(self.document(prefix + 'lte-modem.json'), 'lte')
        self.registered(self.document(prefix + 'restored-modem.json'), '5gnr')
        self.assertTrue(self.document(prefix + 'result.json')['LTE_MM_mode_and_registration_verified'])
        context = self.document(prefix + 'notification-package-context.json')
        self.assertEqual(context['manifest_sha256'], MANIFEST)
        self.assertEqual(context['MM_PID'], '50720')
        self.assertFalse(context['automatic_boot_retested'])
        self.assertFalse(context['CS_policy_verified'])
        self.archive.getmember(PREFIX + prefix + 'original-allowed-modes-restored')

    def test_owner_PM_and_cleanup_are_unchanged_and_all_controllers_are_terminal(self):
        snapshot = self.document('checkpoint-v10/current-health.json')
        self.registered(snapshot['modem'], '5gnr')
        owner = snapshot['invariants']['persistent_owner']
        for name, value in {'generation': '2', 'released_generation': '1', 'refcnt': '2', 'stage': '6',
                            'fault_events': '0', 'source_requests_on': '0', 'source_requests_off': '0'}.items():
            self.assertEqual(owner[name], value)
        self.assertEqual(snapshot['parameters']['svc_pm_attempts'], '5')
        self.assertEqual(snapshot['parameters']['svc_pm_noirq_count'], '4')
        self.assertEqual(snapshot['stats']['success'], '5')
        self.assertEqual(snapshot['stats']['fail'], '0')
        for block in self.read('checkpoint-v10/controllers.txt').strip().split('\n\n'):
            fields = dict(line.split('=', 1) for line in block.splitlines())
            self.assertIn(fields['ActiveState'], ('inactive', 'failed'))
            if 'MainPID' in fields:
                self.assertEqual(fields['MainPID'], '0')
        self.assertEqual(self.read('checkpoint-v10/at_rx_dump').strip(), '0')
        self.assertEqual(self.read('checkpoint-v10/wakealarm').strip(), '')

    def test_ordinary_mode0_window_was_already_quiet_so_absence_cannot_prove_filter_success(self):
        specification = importlib.util.spec_from_file_location('reg_feature_decode', ROOT / 'scripts/analyze-pecm30-gen2-rx.py')
        decoder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(decoder)
        prefix = 'passive-rx-ECREG-query-mode0-' + BOOT + '/'
        start = float(self.read(prefix + 'uptime-before').split()[0])
        end = float(self.read(prefix + 'uptime-after').split()[0])
        result = decoder.decode(self.read(prefix + 'dmesg-after.log'), start, end, decoder.codec())
        self.assertGreaterEqual(end - start, 25)
        self.assertEqual(result['CS_location_notifications'], [])
        self.assertEqual(result['truncated_packets_not_decoded'], [])


if __name__ == '__main__':
    unittest.main()
