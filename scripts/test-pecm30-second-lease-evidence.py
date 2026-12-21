#!/usr/bin/env python3
"""Audit the actual second lease, LTE/NR, PM callbacks and explicitly failed RTC window."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / 'artifacts/pecm30-md-recovery-20261210'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
PREFIX = 'pecm30-md-voltage-sync-20261210/'
ARCHIVE = ARTIFACTS / 'device-second-lease-validation-v1.tar.gz'
ARCHIVE_HASH = '46d1dd485f71df3121188e31f6e1d428c3fd714c8afa4d9ed849da2eae2adb7b'
SPECIFICATION = importlib.util.spec_from_file_location('second_lease_core', ROOT / 'scripts/pecm30-md-recovery-once.py')
CORE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CORE)
SPECIFICATION = importlib.util.spec_from_file_location('second_lease_pm_verify', ROOT / 'scripts/pecm30-radio-pm-test.py')
PM = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PM)


class SecondLeaseEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('sealed second-lease archive changed')
        cls.archive = tarfile.open(ARCHIVE)

    @classmethod
    def tearDownClass(cls):
        cls.archive.close()

    def raw(self, name):
        return self.archive.extractfile(name).read()

    def record(self, name):
        return json.loads(self.raw(name))

    def test_actual_same_owner_release_and_generation_two_with_cached_voltage_reapplication(self):
        prefix = PREFIX + 'same-owner-generation2-' + BOOT + '/'
        for filename, phase in (('before.json', 'online1'), ('detached-owner-retained.json', 'detached1'),
                                ('before-release.json', 'detached1'), ('released-owner-idle.json', 'idle1'),
                                ('new-generation-HS2-and-AT.json', 'online2'), ('after.json', 'online2')):
            status = self.record(prefix + filename)
            CORE.validate_owner(status['owner'], phase)
            if filename in ('before-release.json', 'released-owner-idle.json'):
                CORE.verify_cold(status['registers'])
                CORE.verify_scp_reset(status['registers'])
                self.assertFalse(status['scp_mappings'])
        result = self.record(prefix + 'result.json')
        self.assertEqual(result['state'], 'voltage-sync-same-owner-generation-2-registered-no-data')
        self.assertFalse(result['owner_reloaded'])
        self.assertEqual(result['owner_instance'], 'voltage-sync-v1-' + BOOT)
        self.assertLess(result['completed'].index('release-generation-1'), result['completed'].index('start-generation-2'))
        status = dict(line.split('=', 1) for line in self.raw(prefix + 'runtime/status.txt').decode().splitlines())
        self.assertEqual((status['vmodem_uv_before'], status['vmodem_uv_after']), ('575000', '825000'))
        wrapper = self.raw(PREFIX + 'repeat-tools-v1/pecm30-md-generation2-start').decode()
        self.assertNotIn('insmod "$scp_assets/pecm30-md-resource-owner.ko"', wrapper)
        self.assertNotIn('rmmod pecm30_md_resource_owner', wrapper)

    def test_second_generation_real_LTE_and_automatic_NR_have_valid_recent_signal(self):
        prefix = PREFIX + 'modes-generation2-' + BOOT + '/'
        context = self.record(prefix + 'owner-instance-context.json')
        self.assertEqual(context['generation'], 2)
        self.assertFalse(context['owner_reloaded'])
        self.assertFalse(context['automatic_kernel_boot_retested'])
        for filename, technology, allowed in (('lte-modem.json', 'lte', '4g'),
                                               ('restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
            modem = self.record(prefix + filename)
            generic, network = modem['generic'], modem['3gpp']
            self.assertIn(technology, generic['access-technologies'])
            self.assertEqual(generic['state'], 'registered')
            self.assertEqual(generic['current-modes'], 'allowed: ' + allowed + '; preferred: none')
            self.assertFalse(generic['bearers'])
            self.assertEqual(generic['signal-quality']['recent'], 'yes')
            self.assertGreater(int(generic['signal-quality']['value']), 0)
            self.assertEqual((network['registration-state'], network['packet-service-state']), ('home', 'attached'))

    def test_all_four_debug_stages_are_fresh_and_use_unchanged_actual_verification(self):
        for index, stage in enumerate(PM.STAGES):
            prefix = 'pecm30-radio-pm-test-20261210/' + BOOT + '/' + stage + '/'
            result = self.record(prefix + 'result.json')
            self.assertEqual(result['manifest_sha256'], '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a')
            self.assertEqual(result['state'], 'pm-test-' + stage + '-verified-not-real-sleep')
            before, after = self.record(prefix + 'before.json'), self.record(prefix + 'after.json')
            PM.verify(before, after, stage)
            self.assertEqual(before['stats']['success'], str(index))
            self.assertEqual(after['stats']['success'], str(index + 1))
            self.assertEqual(after['invariants']['persistent_owner']['generation'], '2')

    def test_early_real_wake_is_preserved_as_a_failure_not_a_completed_RTC_window(self):
        prefix = PREFIX + 'PM-generation2-' + BOOT + '/'
        result = self.record(prefix + 'result.json')
        self.assertEqual(result['state'], 'failed-no-automatic-retry')
        self.assertEqual(result['completed'], ['pm_test=' + stage for stage in PM.STAGES])
        deep = self.record(prefix + 'deep-rtc-15s-' + BOOT + '/result.json')
        self.assertFalse(deep['real_sleep_verified'])
        self.assertTrue(deep['mem_returned'])
        self.assertLess(deep['observed_suspended_ns'], 1_000_000_000)
        self.assertEqual(deep['RTC_child_IRQ_before'], deep['RTC_child_IRQ_after'])
        self.assertNotIn(deep['alarm_after'], ('', '0'))
        self.assertEqual(deep['state'], 'failed-no-retry')

    def test_post_resume_native_traffic_and_stock_CCISM_are_real_readonly_observations(self):
        prefix = PREFIX + 'observed-generation2-' + BOOT + '/'
        result = self.record(prefix + 'result.json')
        self.assertEqual(result['state'], 'generation2-readonly-runtime-logger-and-native-progress-captured')
        self.assertEqual(result['runtime']['bytes_used'], 848)
        feature = result['runtime']['features'][14]
        self.assertEqual((feature['support_mask'], feature['data_len']), (1, 0))
        self.assertFalse(result['logger']['CCISM_zero_length_errors'])
        self.assertEqual(len(self.raw(prefix + 'SCP-log.bin')), result['logger']['bytes'])
        self.assertGreater(result['logger']['bytes'], 0)
        self.assertEqual(result['logger']['control'][6], 0)
        progress = result['native_progress']
        for name in ('at_rx_pkts', 'at_tty_tx_sent_bytes'):
            self.assertGreater(progress['after'][name], progress['before'][name])
        for name in ('memory_written', 'AT_sent', 'data_enabled'):
            self.assertIs(result[name], False)
        after = self.record(prefix + 'after.json')
        owner = dict(after['invariants']['persistent_owner'])
        owner.pop('instance')
        CORE.validate_owner(owner, 'online2')
        self.assertEqual((after['stats']['success'], after['stats']['fail']), ('5', '0'))


if __name__ == '__main__':
    unittest.main()
