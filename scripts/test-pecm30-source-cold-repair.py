#!/usr/bin/env python3
"""Preserve the actual argv failure and verify a distinct generation1 release and corrected boot campaign."""

import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('source_cold_repair_build_test', ROOT / 'scripts/build-pecm30-source-cold-repair.py')
PREFIX = load('source_cold_repair_prefix_test', ROOT / 'scripts/pecm30-source-cold-prefix.py')
FIXTURE = load('source_cold_repair_fixture', ROOT / 'scripts/test-pecm30-managed-source.py')
VALIDATION = load('source_corrected_cold_validation_test', ROOT / 'scripts/build-pecm30-source-cold-validation.py')
STATE = load('source_corrected_cold_state_test', ROOT / 'scripts/pecm30-source-cold-state.py')
STOCK = load('source_corrected_cold_stock_test', ROOT / 'scripts/pecm30-source-cold-stock-once.py')


class RepairTests(unittest.TestCase):
    def test_prefix_default_or_wrong_boot_does_not_install_or_touch_hardware(self):
        with patch('sys.argv', ['prefix']), patch.object(PREFIX, 'install_fixed') as install, patch('builtins.print'):
            PREFIX.main()
            install.assert_not_called()
        with patch('sys.argv', ['prefix', '--execute']), patch.object(PREFIX, 'install_fixed') as install:
            with self.assertRaises(SystemExit):
                PREFIX.main()
            install.assert_not_called()

    def test_distinct_second_campaign_has_actual_first_generation_zero_PM_and_correct_host_root(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch('builtins.print'):
            package = BUILD.build(Path(directory) / 'tools')
            control = load('source_repair_generated_control', package / 'pecm30-source-cold-handoff.py')
            contract = load('source_repair_generated_release', package / 'release-contract.py')
            host = load('source_repair_generated_host', package.parent / 'host-v2.py')
            self.assertEqual(control.BOOT_ID, PREFIX.BOOT_ID)
            self.assertEqual(control.MANIFEST_HASH, PREFIX.NEW_HASH)
            self.assertEqual(contract.INITIAL_GENERATION, 1)
            self.assertEqual(host.ROOT, ROOT)
            self.assertEqual(host.OLD_BOOT, PREFIX.BOOT_ID)
            self.assertEqual(host.MANIFEST_HASH, PREFIX.NEW_HASH)
            self.assertTrue(host.IMAGE.is_file())
            self.assertNotIn('source-coldboot-host-v1', str(host.EVIDENCE))
            self.assertEqual(BUILD.digest(package / 'pecm30-source-cold-prefix.py'), control.TRANSACTION_HASH)
            self.assertEqual(BUILD.digest(package / 'release-contract.py'), control.CONTRACT_HASH)

    def test_generation1_release_keeps_source_history_and_proves_zero_references_before_any_new_start(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch('builtins.print'):
            directory = Path(directory)
            package = BUILD.build(directory / 'tools')
            contract = load('source_repair_generation1_release', package / 'release-contract.py')
            device = FIXTURE.Hardware()
            device.current.update(generation='1', released_generation='0', source_requests_on='5272', source_requests_off='5272')
            evidence = directory / 'release'
            evidence.mkdir()
            with patch.object(contract, 'EVIDENCE', evidence):
                contract.stop_release(FIXTURE.SOURCE, device, lambda name, action: action(), 'repair')
            self.assertEqual(device.current['generation'], '1')
            self.assertEqual(device.current['released_generation'], '1')
            self.assertEqual([device.current[name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
            self.assertEqual((device.current['source_requests_on'], device.current['source_requests_off']), ('5272', '5272'))
            self.assertEqual((device.releases, device.runtime_starts), (1, 0))

    def test_actual_first_failure_retains_real_cold_release_and_HS2_without_claiming_registration(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-source-coldboot-failed-v1.tar.gz'
        self.assertEqual(BUILD.digest(path), 'f38d85f66b6efabdea03a6f56536342e0f81b1fce8876fc599570632beb5b24d')
        with tarfile.open(path) as archive:
            old = 'var/lib/pecm30-source-coldboot-20261210/handoff-' + BUILD.OLD + '/'
            released = json.load(archive.extractfile(old + 'released-generation5.json'))
            self.assertEqual(released['owner']['released_generation'], '5')
            self.assertEqual([released['owner'][name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
            prefix = 'var/lib/pecm30-radio-startup/'
            failure = json.load(archive.extractfile(prefix + 'runs/' + BUILD.BOOT + '/kernel.json'))
            runtime = archive.extractfile(prefix + 'assets/runs/' + BUILD.BOOT + '/runtime.log').read().decode()
            self.assertEqual(failure['state'], 'failed-no-automatic-retry')
            self.assertIn('unrecognized arguments: +', runtime)
            self.assertNotIn('TX: AT', runtime)
            old_shell = archive.extractfile(prefix + 'assets/pecm30-md-runtime-test').read().decode()
            self.assertIn('\n+\t--expect-boot-id', old_shell)
            self.assertEqual(json.load(archive.extractfile(prefix + 'assets/runs/' + BUILD.BOOT + '/brom.json'))['brom_ready'], True)
        rejected = json.loads((ROOT / 'artifacts/pecm30-md-recovery-20261210/source-coldboot-host-v1/new-boot-rejected.json').read_text())
        self.assertEqual(rejected['source']['MD']['resource_generation'], '1')
        self.assertEqual(rejected['source']['owner']['fault_events'], '0')
        self.assertIsNone(rejected['registered'])

    def test_corrected_actual_cold_receipt_and_LTE_controller_use_the_new_boot_and_original_native_owners(self):
        self.assertEqual(VALIDATION.digest(VALIDATION.RECEIPT), STATE.RECEIPT_HASH)
        receipt = json.loads(VALIDATION.RECEIPT.read_text())
        self.assertEqual(receipt['boot_id'], STATE.BOOT_ID)
        self.assertNotEqual(receipt['boot_id'], PREFIX.BOOT_ID)
        self.assertEqual(receipt['source']['MD']['md_src_lock_en'], '1')
        self.assertEqual(receipt['source']['owner']['generation'], '1')
        self.assertEqual(receipt['stats']['success'], '0')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            destination = Path(directory) / 'validation'
            VALIDATION.build(destination)
            modes = load('source_corrected_cold_mode_controller', destination / 'LTE-tools-v1/pecm30-fallback-lte-once.py')
            self.assertEqual(modes.BOOT_ID, STATE.BOOT_ID)
            self.assertEqual((modes.GENERATION, modes.SOURCE_ENABLED), (1, '1'))
            self.assertEqual(modes.OWNERS, {'ModemManager': ('2896', '0'), 'pecm30-gsm-mux': ('2867', '0')})
            self.assertEqual(modes.FACTORY_HASH, VALIDATION.digest(destination / 'observe-v1/pecm30-source-cold-state.py'))
            self.assertNotIn('generation4', str(modes.EVIDENCE))

    def test_current_cold_observer_default_and_wrong_boot_are_read_free(self):
        with patch('sys.argv', ['state']), patch.object(STATE, 'hardware') as hardware, patch('builtins.print'):
            STATE.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute']), patch.object(STATE, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                STATE.main()
            hardware.assert_not_called()

    def test_stock_capture_default_and_wrong_boot_do_not_read_memory(self):
        with patch('sys.argv', ['stock']), patch.object(STOCK, 'run') as run, patch('builtins.print'):
            STOCK.main()
            run.assert_not_called()
        with patch('sys.argv', ['stock', '--execute']), patch.object(STOCK, 'run') as run:
            with self.assertRaises(SystemExit):
                STOCK.main()
            run.assert_not_called()


class ActualCorrectedColdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-source-coldboot-verified-v2.tar.gz'
        if BUILD.digest(path) != '6e48250c8e88103edcc9ccf3ce1db8c2f53f7c1c1f9bdc654f00b209cf2d93df':
            raise ValueError('actual corrected cold boot and LTE/CCISM archive changed')
        cls.archive = tarfile.open(path)
        cls.addClassCleanup(cls.archive.close)
        cls.prefix = 'var/lib/pecm30-source-coldboot-20261210/'

    def read(self, name):
        return self.archive.extractfile(self.prefix + name).read()

    def document(self, name):
        return json.loads(self.read(name))

    def test_actual_second_handoff_releases_generation1_without_clearing_source_history(self):
        released = self.document('handoff-' + PREFIX.BOOT_ID + '/released-generation1.json')
        owner, registers = released['owner'], released['registers']
        self.assertEqual((owner['generation'], owner['released_generation']), ('1', '1'))
        self.assertEqual([owner[name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
        self.assertEqual(owner['source_requests_on'], '5272')
        self.assertEqual(owner['source_requests_off'], '5272')
        FIXTURE.SOURCE.verify_MD_off(registers)
        FIXTURE.SOURCE.verify_SCP_reset(registers)
        FIXTURE.SOURCE.verify_source_idle(registers)

    def test_actual_distinct_corrected_boot_has_real_new_BROM_HS2_AT_registration_and_zero_PM(self):
        host = load('actual_corrected_cold_boot_checker', ROOT / 'out/pecm30-source-coldboot-20261210/second-package-v2/host-v2.py')
        receipt = self.document('observe-v1/new-boot-accepted.json')
        host.verify_ready(receipt)
        self.assertEqual(receipt['boot_id'], STATE.BOOT_ID)
        self.assertNotEqual(receipt['boot_id'], PREFIX.BOOT_ID)
        self.assertEqual(receipt['services']['ModemManager']['MainPID'], '2896')
        self.assertEqual(receipt['source']['owner']['source_requests_on'], '7035')
        self.assertEqual(receipt['source']['owner']['source_requests_off'], '7035')
        self.assertEqual(receipt['PM']['svc_pm_attempts'], '0')
        self.assertEqual(receipt['stats']['success'], '0')

    def test_actual_corrected_cold_LTE_NR_roundtrip_keeps_native_owners_and_advances_source_pairs(self):
        prefix = 'LTE-corrected-cold-v1-' + STATE.BOOT_ID + '/'
        result = self.document(prefix + 'generation1-result.json')
        self.assertEqual(result['state'], 'generation1-standard-MM-LTE-and-automatic-NR-roundtrip-verified')
        self.assertFalse(result['data_enabled'])
        before, after = self.document(prefix + 'generation1-before.json'), self.document(prefix + 'generation1-after.json')
        self.assertEqual((before['owner']['source_requests_on'], after['owner']['source_requests_on']), ('7629', '8193'))
        for name in ('owners', 'modules', 'records', 'stats'):
            self.assertEqual(before[name], after[name])
        for name, technology, modes in (('lte-modem.json', 'lte', '4g'), ('restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
            modem = self.document(prefix + 'registration/' + name)
            self.assertIn(technology, modem['generic']['access-technologies'])
            self.assertEqual(modem['generic']['current-modes'], 'allowed: '+modes+'; preferred: none')
            self.assertEqual(modem['3gpp']['registration-state'], 'home')
            self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
            self.assertEqual(modem['generic']['signal-quality']['recent'], 'yes')
            self.assertGreater(int(modem['generic']['signal-quality']['value']), 0)

    def test_actual_fresh_stock_runtime_and_valid_logger_have_no_forced_zero_length_ring_path(self):
        prefix = 'stock-evidence-v1/after-modes-' + STATE.BOOT_ID + '/'
        result = self.document(prefix + 'result.json')
        self.assertEqual(result['runtime']['bytes_used'], 848)
        feature = result['runtime']['features'][14]
        self.assertEqual((feature['support_mask'], feature['data_len']), (1, 0))
        self.assertEqual(result['logger']['bytes'], 6468)
        self.assertEqual(len(self.read(prefix + 'SCP-log.txt')), 6468)
        self.assertEqual(result['logger']['CCISM_zero_length_errors'], [])
        self.assertFalse(result['disabled_protocol']['SHM_INIT_sent'])
        self.assertFalse(result['disabled_protocol']['MD_STATE_sent'])
        self.assertFalse(result['disabled_protocol']['ring_initialized'])


if __name__ == '__main__':
    unittest.main()
