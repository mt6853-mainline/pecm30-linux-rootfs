#!/usr/bin/env python3
"""Replay the actual single logind devices cycle, immutable masks and post-resume native EREG readback."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-logind-radio-v13-checkpoint.tar.gz'
ARCHIVE_HASH = 'fd9478a99d8818771edfdc870fa86b0cfd68916de71ef200a3542e61c30cbd9f'
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = 'var/lib/pecm30-creg-state-20261210/'
ORIGINAL = BASE + 'logind-devices-v12-' + BOOT_ID + '/'
WITNESS = BASE + 'logind-devices-witness-v13-' + BOOT_ID + '/'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen actual evidence verifier changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


PM = load('logind_actual_PM_verify', ROOT / 'scripts/pecm30-radio-pm-test.py',
          '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
JOURNAL = load('logind_actual_journal_verify', ROOT / 'scripts/pecm30-logind-radio-journal.py',
               'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee')
CONTROLLER = load('logind_actual_original_verify', ROOT / 'artifacts/pecm30-md-recovery-20261210/logind-v13-original-controller.py',
                  '7f7557265a3ed10f23157364b4d6bb503c7249cfffa70fa4c70c4cac2b99b920')


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('private actual logind evidence archive changed')
        cls.archive = tarfile.open(ARCHIVE, 'r:gz')

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def read(self, name):
        return self.archive.extractfile(name).read().decode('utf-8')

    def value(self, name):
        return json.loads(self.read(name))

    def test_real_snapshot_passes_frozen_PM_verify_but_is_only_devices_debug(self):
        before, after = self.value(WITNESS + 'before.json'), self.value(WITNESS + 'after.json')
        PM.verify(before, after, 'devices')
        self.assertEqual((before['stats']['success'], after['stats']['success']), ('10', '11'))
        self.assertEqual((before['parameters']['svc_pm_noirq_count'], after['parameters']['svc_pm_noirq_count']), ('8', '8'))
        self.assertEqual(before['invariants'], after['invariants'])
        result = self.value(WITNESS + 'result.json')
        self.assertIs(result['real_sleep'], False)
        for field in ('new_sleep_requested', 'MM_restart', 'MD_reset', 'SCP_reset', 'data_enabled'):
            self.assertIs(result[field], False)

    def test_fresh_native_query_follows_resume_and_recreated_modem(self):
        journal = self.read(WITNESS + 'new-MM.log')
        self.assertEqual(CONTROLLER.native_resume(journal)['native_EREG_post_resume_readback'], 5)
        resumed = journal.index('system is resuming')
        self.assertIn('[modem1]', journal[resumed:])
        self.assertIn('native EREG orphan lease claimed', journal[resumed:])
        self.assertIn('native EREG original mode 0 restored', journal[resumed:])
        self.assertEqual(self.value(WITNESS + 'before.json')['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/0')
        self.assertEqual(self.value(WITNESS + 'after.json')['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/1')

    def test_actual_child_invocation_freeze_thaw_and_PID1_completion(self):
        invocation = JOURNAL.invocation_from_journal(self.read(WITNESS + 'systemd-sleep.jsonl'))
        self.assertEqual(invocation, '448a825062fd4ba3b312eb76950f83af')
        self.assertEqual(invocation, self.value(WITNESS + 'result.json')['systemd_sleep_invocation'])

    def test_observer_property_failure_is_preserved_and_cleanup_did_not_remove_persistent_masks(self):
        result = self.value(ORIGINAL + 'result.json')
        self.assertEqual(result['error'], 'systemd sleep invocation identity is absent')
        self.assertEqual(self.value(WITNESS + 'result.json')['original_controller_failure_sha256'],
                         hashlib.sha256(self.read(ORIGINAL + 'result.json').encode()).hexdigest())
        self.assertIs(result['persistent_masks_removed'], False)
        self.assertIs(self.value(WITNESS + 'result.json')['persistent_mask_inodes_unchanged'], True)
        self.assertIsNotNone(self.archive.getmember(ORIGINAL + 'cleanup-verified'))
        units = self.value(BASE + 'checkpoint-logind-v13/units.json')
        for name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
            self.assertEqual(units[name]['LoadState'], 'masked')
            self.assertEqual(units[name]['FragmentPath'], '/etc/systemd/system/' + name)
        self.assertEqual(units['pecm30-logind-devices-v13-5521']['MainPID'], '0')
        self.assertEqual(units['pecm30-logind-devices-cleanup-v12-5521.timer']['ActiveState'], 'inactive')

    def test_actual_final_state_retains_hardware_and_restores_PM_RTC_and_WLAN(self):
        health = self.value(BASE + 'checkpoint-logind-v13/health.json')
        owner = health['invariants']['persistent_owner']
        self.assertEqual((owner['generation'], owner['released_generation'], owner['source_requests_on'],
                          owner['source_requests_off'], owner['fault_events']), ('2', '1', '0', '0', '0'))
        self.assertEqual(health['invariants']['owners']['ModemManager']['NRestarts'], '1')
        self.assertEqual(health['invariants']['owners']['ModemManager']['MainPID'], '68345')
        self.assertEqual(health['modem']['generic']['bearers'], [])
        policy = self.value(BASE + 'checkpoint-logind-v13/policy.json')
        self.assertIn('[none]', policy['PM_test'])
        self.assertIn(policy['RTC'], ('', '0'))
        self.assertEqual((policy['cpus'], policy['USB_UDC'], policy['at_rx_dump']), ('0-7', 'configured', '0'))
        self.assertTrue(all(route.get('dev') == 'wlan0' for route in policy['default_routes']))


if __name__ == '__main__':
    unittest.main()
