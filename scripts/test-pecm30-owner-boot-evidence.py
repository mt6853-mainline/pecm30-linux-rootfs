#!/usr/bin/env python3
"""Verify the sealed first-lease hardware evidence, keeping release and PM claims separate."""

import hashlib
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
ARCHIVE = ROOT / 'artifacts/pecm30-md-owner-atf-20261210/device-owner-validation-5521.tar.gz'
ARCHIVE_HASH = '550cf9cbf11a7ca284e13e30b84a94f5acbccf9012770c240ad8e42f16a9f602'
MANIFEST_HASH = '8199ef7fd2c9e65d9039da4e9fa579dab7846b59bc1a5b627e09aacecea871b0'
BASE = 'pecm30-md-owner-atf-20261210/'


class OwnerEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('original hardware evidence archive changed')
        with tarfile.open(ARCHIVE) as archive:
            cls.raw = {member.name: archive.extractfile(member).read() for member in archive.getmembers()
                       if member.isfile()}
        cls.proof = cls.record(BASE + 'owner-state-' + BOOT_ID + '/result.json')

    @classmethod
    def record(cls, name):
        return json.loads(cls.raw[name])

    def test_deployed_bundle_is_complete_and_old_fallback_and_handoff_are_preserved(self):
        prefix = BASE + 'package-v1/bundle/'
        self.assertEqual(hashlib.sha256(self.raw[prefix + 'bundle.json']).hexdigest(), MANIFEST_HASH)
        manifest = self.record(prefix + 'bundle.json')
        self.assertEqual(manifest['persistent_md_owner'], 'atf-witness-ready-v2')
        self.assertEqual(manifest['scp_mapping_cleanup'], 'idempotent-mapping-unwind-v1')
        for name, expected in manifest['files'].items():
            self.assertEqual(hashlib.sha256(self.raw[prefix + name]).hexdigest(), expected)
        previous = BASE + 'package-v1/owner-assets-0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/previous-bundle/bundle.json'
        self.assertEqual(hashlib.sha256(self.raw[previous]).hexdigest(),
                         '2cb1f81239a7cd72bddb380f2338cc9403fdda0fe9ca06791f30b8ec8e5ed220')
        handoff = self.record(BASE + 'handoff-0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/result.json')
        self.assertEqual(handoff['state'], 'MD-off-SCP-reset-RTC-WDT-verified-before-one-reset')
        self.assertEqual(handoff['handoff']['scp_stopped'], 'Y')
        self.assertEqual(handoff['md_off']['0x1000616c'] & 1, 0)
        self.assertEqual(handoff['md_off']['0x10006300'] & 5, 0)
        self.assertEqual(handoff['md_off']['0x10006398'] & 3, 3)
        self.assertFalse(handoff['partitions_written'])

    def test_real_new_generation_and_boot_readiness_keep_the_owner_lease_and_wake_balanced(self):
        proof = self.proof
        self.assertEqual(proof['boot_id'], BOOT_ID)
        self.assertEqual(proof['manifest_sha256'], MANIFEST_HASH)
        self.assertEqual(proof['owner_before'], proof['owner_after'])
        self.assertEqual(proof['owner_refcnt'], '2')
        expected = {'available': 'Y', 'pinned': 'Y', 'client_ready': 'Y', 'generation': '1',
                    'stage': '6', 'clock_enables': '4095', 'rail_enables': '3', 'last_error': '0',
                    'fault_events': '0', 'source_pending': 'N', 'source_awake': 'N', 'source_error': '0'}
        for name, value in expected.items():
            self.assertEqual(proof['owner_after'][name], value)
        kernel = self.record('pecm30-radio-startup/runs/' + BOOT_ID + '/kernel.json')
        self.assertEqual(kernel['state'], 'kernel-and-native-module-ready-not-registered')
        self.assertEqual(kernel['kernel']['resource_owner'], proof['owner_after'])
        wake = self.raw[BASE + 'owner-state-' + BOOT_ID + '/wakeup-sources.txt'].decode().splitlines()
        source = dict(zip(wake[0].split(), next(line for line in wake if line.startswith('pecm30-md-source\t')).split()))
        self.assertEqual(source['active_count'], '1')
        self.assertEqual(source['active_since'], '0')

    def test_actual_mm_lte_and_nr_roundtrip_and_original_native_owners_are_proved(self):
        prefix = BASE + 'modes-' + BOOT_ID + '/'
        result = self.record(prefix + 'result.json')
        self.assertEqual(result['state'], 'automatic-boot-MM-LTE-and-NR-roundtrip-verified')
        self.assertTrue(result['LTE_MM_mode_and_registration_verified'])
        for name, technology, modes in (('lte-modem.json', 'lte', '4g'),
                                        ('restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
            modem = self.record(prefix + name)
            self.assertIn(technology, modem['generic']['access-technologies'])
            self.assertEqual(modem['generic']['state'], 'registered')
            self.assertEqual(modem['generic']['current-modes'], 'allowed: ' + modes + '; preferred: none')
            self.assertEqual(modem['3gpp']['registration-state'], 'home')
            self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
            self.assertEqual(modem['generic']['signal-quality']['recent'], 'yes')
            self.assertGreater(int(modem['generic']['signal-quality']['value']), 0)
            self.assertFalse(modem['generic']['bearers'])
        observed = self.record(BASE + 'after-modes-' + BOOT_ID + '/result.json')
        for unit, process in observed['invariant']['pids'].items():
            self.assertEqual(self.proof['services'][unit]['MainPID'], process)
            self.assertEqual(self.proof['services'][unit]['NRestarts'], '0')
        for path, expected in observed['invariant']['hashes'].items():
            self.assertEqual(hashlib.sha256(self.raw[path.removeprefix('/var/lib/')]).hexdigest(), expected)

    def test_stock_runtime_and_nonempty_scp_log_still_have_no_zero_length_error(self):
        prefix = BASE + 'after-modes-' + BOOT_ID + '/'
        observed = self.record(prefix + 'result.json')
        self.assertEqual(observed['runtime']['bytes_used'], 848)
        self.assertEqual(observed['runtime']['features'][14]['support_mask'], 1)
        self.assertEqual(observed['runtime']['features'][14]['data_len'], 0)
        self.assertEqual(observed['logger']['bytes'], 6468)
        self.assertEqual(len(self.raw[prefix + 'SCP-log.txt']), 6468)
        self.assertEqual(observed['logger']['CCISM_zero_length_errors'], [])
        self.assertFalse(observed['disabled_protocol']['SHM_INIT_sent'])
        self.assertFalse(observed['disabled_protocol']['MD_STATE_sent'])

    def test_no_data_sleep_release_or_real_atf_handshake_is_claimed_by_this_boot(self):
        proof = self.proof
        for name in ('data_enabled', 'IPC_sent', 'memory_written', 'new_bundle_sleep_tested', 'resource_release_tested'):
            self.assertIs(proof[name], False)
        self.assertEqual(proof['stats']['success'], '0')
        self.assertEqual(proof['stats']['fail'], '0')
        for name in ('source_requests_on', 'source_requests_off', 'source_users'):
            self.assertEqual(proof['owner_after'][name], '0')
        for name in ('md_src_lock_en', 'md_src_held', 'md_src_error', 'md_wake_try', 'svc_pm_attempts',
                     'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault', 'at_tty_tx_pending', 'md_exceptions'):
            self.assertEqual(proof['parameters'][name], '0')
        self.assertGreater(int(proof['parameters']['at_tty_tx_sent_bytes']), 0)
        self.assertTrue(proof['routes'])
        self.assertTrue(all(route['dev'] == 'wlan0' for route in proof['routes']))
        self.assertTrue(all(state == 'masked' for state in proof['sleep_masks'].values()))
        units = self.record(BASE + 'owner-state-' + BOOT_ID + '/units.json')
        self.assertIn('ActiveState=inactive', units['pecm30-async-tx-modes-restore-5521dcea.timer'])
        self.assertIn('MainPID=0', units['pecm30-owner-modes-5521'])


if __name__ == '__main__':
    unittest.main()
