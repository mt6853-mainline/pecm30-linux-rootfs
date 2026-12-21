#!/usr/bin/env python3
"""Audit the real release, cached-voltage failure and independently restored owner instance."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / 'artifacts/pecm30-md-recovery-20261210'
SPECIFICATION = importlib.util.spec_from_file_location('recovery_evidence_cleanup', ROOT / 'scripts/pecm30-md-fault2-cleanup.py')
CLEANUP = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CLEANUP)
CORE = CLEANUP.core_module()
BOOT = CLEANUP.BOOT_ID


class RecoveryEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archives = {}
        for name, expected in (
                ('device-generation2-failure.tar.gz', '2cf653bdc0816aed61795d9150fc2e192ddf9d0458521fa2a03ece35767547ca'),
                ('device-voltage-sync-final-v1.tar.gz', '326241cea56011b8727e51df47485bdd5676ef774d27f3fe0ee6d7ed99b935f8')):
            path = ARTIFACTS / name
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError('sealed real-device archive changed')
            cls.archives[name] = tarfile.open(path)

    @classmethod
    def tearDownClass(cls):
        for archive in cls.archives.values():
            archive.close()

    def raw(self, archive, name):
        return self.archives[archive].extractfile(name).read()

    def record(self, archive, name):
        return json.loads(self.raw(archive, name))

    def test_real_first_lease_release_and_second_start_failure_are_distinct(self):
        archive = 'device-generation2-failure.tar.gz'
        prefix = 'after-prewrite-refusal-to-generation2-' + BOOT + '/'
        before = self.record(archive, prefix + 'before-release.json')
        after = self.record(archive, prefix + 'released-owner-idle.json')
        CORE.validate_owner(before['owner'], 'detached1')
        CORE.validate_owner(after['owner'], 'idle1')
        for snapshot in (before, after):
            CORE.verify_cold(snapshot['registers'])
            CORE.verify_scp_reset(snapshot['registers'])
            self.assertFalse(snapshot['scp_mappings'])
            self.assertEqual([name for name, live in snapshot['modules'].items() if live], ['pecm30_md_resource_owner'])
        result = self.record(archive, prefix + 'result.json')
        self.assertEqual(result['completed'][-1], 'release-generation-1')
        self.assertIn('failed-no-automatic-retry', result['state'])
        observed = json.loads((ARTIFACTS / 'device-fault2-snapshot.json').read_text())
        CLEANUP.validate_owner(observed['owner'])

    def test_real_partial_second_lease_was_released_only_after_full_cold_and_reset(self):
        archive = 'device-voltage-sync-final-v1.tar.gz'
        prefix = 'pecm30-md-recovery-20261210/fault2-cleanup-' + BOOT + '/'
        before = self.record(archive, prefix + 'before-release.json')
        after = self.record(archive, prefix + 'released-owner-idle.json')
        CLEANUP.validate_owner(before['owner'])
        CLEANUP.validate_owner(after['owner'], released=True)
        for snapshot in (before, after):
            CORE.verify_cold(snapshot['registers'])
            CORE.verify_scp_reset(snapshot['registers'])
            self.assertFalse(snapshot['scp_mappings'])
        result = self.record(archive, prefix + 'result.json')
        self.assertEqual(result['state'], 'failed-generation-2-released-owner-retained-idle')
        self.assertLess(result['completed'].index('power-off-failed-generation'), result['completed'].index('assert-SCP-reset'))
        self.assertLess(result['completed'].index('unmap-stopped-SCP'), result['completed'].index('release-failed-generation-2'))
        self.assertFalse(result['new_generation_started'])

    def test_ENOSPC_was_after_real_HS2_AT_and_original_failure_is_preserved(self):
        archive = 'device-voltage-sync-final-v1.tar.gz'
        prefix = 'pecm30-md-voltage-sync-20261210/new-owner-instance-' + BOOT + '/'
        self.assertEqual(self.raw(archive, prefix + 'result.json'), b'')
        runtime = self.raw(archive, prefix + 'runtime.log')
        self.assertEqual(hashlib.sha256(runtime).hexdigest(), '7e82fec50f463ccc8899fa6b49bf979ed533656e0f3dc22771b66993b7ecddf7')
        self.assertIn(b'PASS: HS2, negotiated runtime profile and AT response observed.', runtime)
        self.assertTrue(runtime.endswith(b'dmesg: write error\n'))
        status = self.record(archive, prefix + 'runtime/ccif-event-status.json')
        self.assertEqual(status['state'], 'CCIF-IRQs-and-AT-verified-PM-not-tested')
        self.assertEqual(status['svc_irq_fault'], '0')

    def test_real_new_instance_registration_is_not_second_generation_or_PM_evidence(self):
        archive = 'device-voltage-sync-final-v1.tar.gz'
        prefix = 'pecm30-md-voltage-sync-20261210/after-enospc-registration-' + BOOT + '/'
        result = self.record(archive, prefix + 'result.json')
        self.assertEqual(result['owner_instance'], 'voltage-sync-v1-' + BOOT)
        self.assertEqual(result['generation'], 1)
        self.assertEqual(result['state'], 'new-owner-instance-registered-after-log-only-ENOSPC-without-MD-restart')
        for name in ('MD_restarted', 'SCP_reset', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed'):
            self.assertIs(result[name], False)
        modem = result['modem']
        self.assertEqual(modem['generic']['state'], 'registered')
        self.assertEqual(modem['generic']['access-technologies'], ['5gnr'])
        self.assertFalse(modem['generic']['bearers'])
        self.assertEqual(modem['3gpp']['registration-state'], 'home')
        self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
        after = self.record(archive, prefix + 'after.json')
        CORE.validate_owner(after['owner'], 'online1')
        manifest_path = 'pecm30-md-voltage-sync-20261210/package-v1/bundle/bundle.json'
        manifest = self.record(archive, manifest_path)
        self.assertEqual(hashlib.sha256(self.raw(archive, manifest_path)).hexdigest(),
                         '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a')
        self.assertEqual(manifest['startup_voltage_reapply'], 'regulator-sync-before-MD-power-on-v1')
        for name, expected in manifest['files'].items():
            payload = self.raw(archive, 'pecm30-md-voltage-sync-20261210/package-v1/bundle/' + name)
            self.assertEqual(hashlib.sha256(payload).hexdigest(), expected)


if __name__ == '__main__':
    unittest.main()
