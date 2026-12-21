#!/usr/bin/env python3
"""Replay real sealed V12 deployment, crash, lease and LTE evidence without hardware access."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-ereg-lease-v12-checkpoint.tar.gz'
ARCHIVE_HASH = 'b4e44aee5c102ca9cd8416d7c30fc69863aa53d2507a2d0a6327e4ca4fbbc8f8'
BASE = 'var/lib/pecm30-creg-state-20261210/'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SPECIFICATION = importlib.util.spec_from_file_location('ereg_crash_real_evidence', ROOT / 'scripts/pecm30-ereg-lease-crash-once.py')
CRASH = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CRASH)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('private sealed device evidence changed')
        cls.archive = tarfile.open(ARCHIVE, 'r:gz')

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def read(self, name):
        return self.archive.extractfile(BASE + name).read().decode('utf-8')

    def value(self, name):
        return json.loads(self.read(name))

    def test_original_observer_failure_is_preserved_and_no_second_crash_was_sent(self):
        original = 'EREG-MM-crash-v12-' + BOOT + '/result.json'
        failure = self.value(original)
        self.assertEqual(failure['error'], 'native radio owner is not stable')
        self.assertEqual(failure['state'], 'failed-no-retry')
        proof = self.value('EREG-MM-crash-observed-v12-' + BOOT + '/result.json')
        self.assertEqual(proof['original_controller_result_sha256'], hashlib.sha256(self.read(original).encode()).hexdigest())
        self.assertEqual(proof['automatic_restart_count'], 1)
        for field in ('new_SIGKILL_sent', 'manual_MM_start', 'MD_reset', 'SCP_reset', 'data_enabled'):
            self.assertIs(proof[field], False)

    def test_actual_native_sequence_and_hardware_invariants_pass_the_real_validator(self):
        directory = 'EREG-MM-crash-observed-v12-' + BOOT + '/'
        before, after = self.value(directory + 'before.json'), self.value(directory + 'after.json')
        self.assertEqual(CRASH.validate_after(before, after), '68345')
        CRASH.native_recovery(self.read(directory + 'new-MM.log'))
        owner = after['invariants']['persistent_owner']
        self.assertEqual((owner['generation'], owner['released_generation'], owner['fault_events']), ('2', '1', '0'))
        self.assertEqual((owner['source_requests_on'], owner['source_requests_off']), ('0', '0'))

    def test_actual_runtime_record_belongs_to_new_MM_and_not_the_killed_owner(self):
        record = self.archive.extractfile('run/pecm30-ereg/lease').read().decode('ascii').splitlines()
        proof = self.value('EREG-MM-crash-observed-v12-' + BOOT + '/lease-after.json')
        self.assertEqual(record, ['PECM30-EREG1', proof['binding'], '68345', record[3], '0', '5'])
        self.assertGreater(int(record[3]), 0)
        self.assertTrue(proof['exclusive_lock_held'])
        self.assertTrue(record[1].startswith(BOOT + ':PECM30TEST000001:'))
        self.assertTrue(record[1].endswith(':2'))
        self.assertNotIn('67488', record)

    def test_real_LTE_and_automatic_NR_have_signal_and_no_bearer(self):
        directory = 'LTE-NR-EREG-lease-v12-' + BOOT + '/'
        result = self.value(directory + 'result.json')
        self.assertTrue(result['LTE_MM_mode_and_registration_verified'])
        self.assertEqual(result['state'], 'automatic-boot-MM-LTE-and-NR-roundtrip-verified')
        for filename, technology, modes in (('lte-modem.json', 'lte', '4g'),
                                             ('restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
            modem = self.value(directory + filename)
            generic, network = modem['generic'], modem['3gpp']
            self.assertIn(technology, generic['access-technologies'])
            self.assertEqual(generic['current-modes'], f'allowed: {modes}; preferred: none')
            self.assertEqual(generic['bearers'], [])
            self.assertEqual((network['registration-state'], network['packet-service-state']), ('home', 'attached'))
            self.assertEqual(generic['signal-quality']['recent'], 'yes')
            self.assertGreater(int(generic['signal-quality']['value']), 0)
        context = self.value(directory + 'durable-lease-package-context.json')
        self.assertIs(context['automatic_boot_retested'], False)

    def test_final_health_has_no_new_PM_or_pending_controller_or_timer(self):
        health = self.value('checkpoint-v12-final/health.json')
        self.assertEqual((health['stats']['success'], health['stats']['fail']), ('10', '0'))
        self.assertEqual(health['parameters']['svc_pm_noirq_count'], '8')
        units = self.value('checkpoint-v12-final/units.json')
        for name, state in units.items():
            if name not in ('ModemManager', 'pecm30-gsm-mux'):
                self.assertIn(state['ActiveState'], ('inactive', 'failed'))
                self.assertEqual(state.get('MainPID', '0'), '0')
        policy = self.value('checkpoint-v12-final/policy.json')
        self.assertEqual(policy['at_rx_dump'], '0')
        self.assertIn('[none]', policy['pm_test'])
        self.assertIn(policy['RTC_alarm'], ('', '0'))
        self.assertEqual(policy['cpus_online'], '0-7')
        self.assertEqual(policy['USB_UDC'], 'configured')
        self.assertTrue(all(state == 'masked' for state in policy['sleep_targets'].values()))


if __name__ == '__main__':
    unittest.main()
