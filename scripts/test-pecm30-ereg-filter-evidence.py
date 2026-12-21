#!/usr/bin/env python3
"""Audit the sealed native EREG5, restoration, real RTC and unchanged modem/SCP checkpoint."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'artifacts/pecm30-md-recovery-20261210'
ARCHIVE = BASE / 'device-ereg-filter-v11-checkpoint.tar.gz'
ARCHIVE_HASH = 'd7436f1f1b5f4d80405054803822f950b88732152480a3a75ab8f6193d2057af'
PREFIX = 'pecm30-creg-state-20261210/'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST = '67c473c0c167c86f5b417f4cdcf4b91c022fce1c028da2bb3e91083f568eca54'
PLUGIN = '0cadd10f6338eaf5e561011eae14298f24fefb6c181b9f76c76eb8f12065e746'
SPECIFICATION = importlib.util.spec_from_file_location('ereg_evidence_PM', ROOT / 'scripts/pecm30-radio-pm-test.py')
PM = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PM)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_HASH:
            raise ValueError('sealed EREG/RTC evidence changed')
        cls.archive = tarfile.open(ARCHIVE)
        cls.addClassCleanup(cls.archive.close)

    def raw(self, name):
        return self.archive.extractfile(PREFIX + name).read()

    def document(self, name):
        return json.loads(self.raw(name))

    def registered(self, modem, technology=None):
        self.assertEqual(modem['generic']['state'], 'registered')
        self.assertEqual(modem['generic']['bearers'], [])
        self.assertEqual(modem['3gpp']['registration-state'], 'home')
        self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
        if technology:
            self.assertIn(technology, modem['generic']['access-technologies'])

    def test_advertised_0_to_5_selects_5_without_trying_unadvertised_9(self):
        prefix = 'package-v11/upgrade-' + BOOT + '/'
        proof = self.document(prefix + 'EREG-policy-observed.json')
        self.assertEqual(proof['REG_REPORT_MODE_version'], 5)
        self.assertEqual(proof['advertised_modes_mask'], 0x3f)
        self.assertEqual(proof['native_EREG_mode'], 5)
        self.assertEqual(proof['original_EREG_mode'], 0)
        self.assertEqual(proof['plugin_sha256'], PLUGIN)
        self.archive.getmember(PREFIX + prefix + 'accepted')
        journal = self.raw('checkpoint-v11/MM-54702.log').decode()
        self.assertIn('native EREG advertised mask 0x3f selects mode 5', journal)
        self.assertNotIn('target 9', journal)

    def test_current_filter_package_has_actual_LTE_and_NR_with_valid_signal(self):
        prefix = 'LTE-NR-EREG-filter-v11-' + BOOT + '/'
        for filename, technology in (('lte-modem.json', 'lte'), ('restored-modem.json', '5gnr')):
            modem = self.document(prefix + filename)
            self.registered(modem, technology)
            self.assertEqual(modem['generic']['signal-quality']['recent'], 'yes')
            self.assertGreater(int(modem['generic']['signal-quality']['value']), 0)
        context = self.document(prefix + 'notification-package-context.json')
        self.assertEqual(context['manifest_sha256'], MANIFEST)
        self.assertTrue(context['EREG_policy_readback_verified'])
        self.assertFalse(context['automatic_boot_retested'])
        self.assertFalse(context['notification_rate_reduction_proven'])

    def test_native_stop_restored_0_and_new_MM_reapplied_and_read_back_5(self):
        prefix = 'EREG-MM-cycle-v11-' + BOOT + '/'
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['state'], 'native-MM-stop-restored0-and-new-MM-readback5-verified')
        self.assertEqual((result['MM_before'], result['MM_after']), ('54702', '56394'))
        self.assertFalse(result['MD_reset'])
        self.assertFalse(result['SCP_reset'])
        journal = self.raw(prefix + 'original-MM.log').decode()
        self.assertIn('native EREG original mode 0 restored on network DLCI3', journal)
        journal = self.raw(prefix + 'new-MM.log').decode()
        self.assertIn('native EREG initial mode 0', journal)
        self.assertIn('native EREG policy readback mode 5', journal)

    def test_software_lock_failure_is_preserved_and_did_not_run_PM(self):
        prefix = 'EREG-PM-v11-' + BOOT + '/'
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['completed'], [])
        self.assertEqual(result['error'], '[Errno 11] Resource temporarily unavailable')
        for filename in ('before.json', 'final-health.json'):
            snapshot = self.document(prefix + filename)
            self.assertEqual(snapshot['stats']['success'], '5')
            self.assertEqual(snapshot['parameters']['svc_pm_attempts'], '5')
        source = self.raw('pm-tools-v11b/pecm30-ereg-filter-pm-once.py').decode()
        self.assertIn('base=pm.BASE', source)
        self.assertIn('65e321313788c0ed810970ff68c12595ea16cc0d997cc371a082b12bcff974fb', source)

    def test_four_new_debug_stages_replay_the_unchanged_real_verifier(self):
        for index, stage in enumerate(PM.STAGES):
            prefix = 'EREG-PM-v11b-' + BOOT + '/debug/' + BOOT + '/' + stage + '/'
            result = self.document(prefix + 'result.json')
            self.assertEqual(result['manifest_sha256'], MANIFEST)
            self.assertEqual(result['state'], 'pm-test-' + stage + '-verified-not-real-sleep')
            before, after = self.document(prefix + 'before.json'), self.document(prefix + 'after.json')
            PM.verify(before, after, stage)
            self.assertEqual(before['stats']['success'], str(5 + index))
            self.assertEqual(after['stats']['success'], str(6 + index))

    def test_real_RTC_window_is_measured_and_not_inferred_from_kernel_success(self):
        prefix = 'EREG-PM-v11b-' + BOOT + '/'
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['state'], 'EREG5-new-debug-chain-real-RTC-and-native-progress-verified')
        deep = self.document(prefix + 'deep-rtc-15s-' + BOOT + '/result.json')
        self.assertTrue(deep['real_sleep_verified'])
        self.assertEqual(deep['observed_suspended_ns'], 13_857_296_539)
        self.assertEqual((deep['RTC_child_IRQ_before'], deep['RTC_child_IRQ_after']), (1, 2))
        self.assertEqual(deep['alarm_after'], '')
        measured = ((deep['clock_after']['boottime_ns'] - deep['clock_before']['boottime_ns']) -
                    (deep['clock_after']['monotonic_ns'] - deep['clock_before']['monotonic_ns']))
        self.assertEqual(measured, deep['observed_suspended_ns'])
        before = self.document(prefix + 'debug/' + BOOT + '/core/after.json')
        after = self.document(prefix + 'deep-rtc-15s-' + BOOT + '/after.json')
        PM.verify(before, after, 'core')

    def test_post_RTC_native_TX_RX_and_readonly_stock_runtime_and_SCP_log_are_real(self):
        prefix = 'EREG-PM-v11b-' + BOOT + '/'
        progress = self.document(prefix + 'native-progress.json')
        self.assertEqual(progress['after']['at_rx_pkts'] - progress['before']['at_rx_pkts'], 20)
        self.assertEqual(progress['after']['at_rx_bytes'] - progress['before']['at_rx_bytes'], 279)
        self.assertEqual(progress['after']['at_tty_tx_sent_bytes'] - progress['before']['at_tty_tx_sent_bytes'], 434)
        self.assertFalse(progress['commands_sent'])
        observed = 'observed-EREG-after-PM-v11-' + BOOT + '/'
        result = self.document(observed + 'result.json')
        self.assertEqual(result['runtime']['bytes_used'], 848)
        feature = result['runtime']['features'][14]
        self.assertEqual((feature['support_mask'], feature['data_len']), (1, 0))
        self.assertEqual(result['logger']['control'][6], 0)
        self.assertEqual(result['logger']['bytes'], 6608)
        self.assertEqual(result['logger']['CCISM_zero_length_errors'], [])
        self.assertFalse(result['memory_written'])
        self.assertFalse(result['AT_sent'])

    def test_final_original_owners_and_clean_terminal_state(self):
        snapshot = self.document('checkpoint-v11/current-health.json')
        self.registered(snapshot['modem'], '5gnr')
        self.assertEqual((snapshot['stats']['success'], snapshot['stats']['fail']), ('10', '0'))
        self.assertEqual(snapshot['parameters']['svc_pm_noirq_count'], '8')
        owner = snapshot['invariants']['persistent_owner']
        self.assertEqual((owner['generation'], owner['released_generation'], owner['refcnt']), ('2', '1', '2'))
        self.assertEqual((owner['source_requests_on'], owner['source_requests_off'], owner['fault_events']), ('0', '0', '0'))
        self.assertEqual(snapshot['invariants']['owners']['ModemManager']['MainPID'], '56394')
        self.assertEqual(snapshot['invariants']['owners']['pecm30-gsm-mux']['MainPID'], '21362')
        for block in self.raw('checkpoint-v11/controllers.txt').decode().strip().split('\n\n'):
            fields = dict(line.split('=', 1) for line in block.splitlines())
            self.assertIn(fields['ActiveState'], ('inactive', 'failed'))
            if 'MainPID' in fields:
                self.assertEqual(fields['MainPID'], '0')
        self.assertEqual(self.raw('checkpoint-v11/at_rx_dump').strip(), b'0')
        self.assertEqual(self.raw('checkpoint-v11/wakealarm').strip(), b'')
        self.assertEqual(self.raw('checkpoint-v11/CPU-online').strip(), b'0-7')
        self.assertEqual(self.raw('checkpoint-v11/UDC-state').strip(), b'configured')


if __name__ == '__main__':
    unittest.main()
