#!/usr/bin/env python3
"""Require native apply and stop-time restoration proofs, including the independent callback."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('ereg_filter_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('ereg_filter_builder', 'scripts/build-pecm30-ereg-filter.py')
FIXTURE.UPGRADE = load('ereg_filter_updater', 'scripts/upgrade-pecm30-ereg-filter.py')
LEASE = 'native EREG lease requested original mode 0 target 9 on network DLCI3'
VERIFIED = 'native EREG policy readback mode 9 on network DLCI3; EPS policy unchanged'
RESTORED = 'native EREG original mode 0 restored on network DLCI3'


class PackageTests(FIXTURE.PackageTests):
    def test_policy_requires_an_owned_original_followed_by_actual_readback(self):
        for message in ('registered', VERIFIED, VERIFIED + '\n' + LEASE):
            utility = MagicMock()
            utility.command.side_effect = ['123', message]
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
                with self.assertRaises(ValueError):
                    FIXTURE.UPGRADE.require_policy_readback(MagicMock(), FIXTURE.PACKAGE, utility, Path(directory))

    def test_verified_policy_is_not_evidence_of_stop_time_restoration(self):
        utility = MagicMock(return_value=LEASE + '\n' + VERIFIED)
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_native_restoration(MagicMock(), utility, '123', Path(directory))

    def test_latest_lease_needs_its_own_restoration_and_absent_MM_cannot_prove_it(self):
        utility = MagicMock(return_value=LEASE + '\n' + RESTORED + '\n' + LEASE)
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_native_restoration(MagicMock(), utility, '123', Path(directory))
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_native_restoration(MagicMock(), utility, '0', Path(directory))

    def test_advertised_native_policy_is_saved_but_unsupported_selection_is_rejected(self):
        feature = 'native EREG feature gate REG_REPORT_MODE version 5 on network DLCI3'
        capability = 'native EREG advertised mask 0x23f selects mode 9 on network DLCI3'
        utility, core = MagicMock(), MagicMock()
        utility.command.side_effect = ['123', '\\n'.join((feature, capability, LEASE, VERIFIED))]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            FIXTURE.UPGRADE.require_policy_readback(core, FIXTURE.PACKAGE, utility, Path(directory))
        self.assertEqual(core.save.call_args.args[1]['native_EREG_mode'], 9)
        self.assertEqual(core.save.call_args.args[1]['advertised_modes_mask'], 0x23f)
        utility = MagicMock()
        utility.command.side_effect = ['123', '\\n'.join((feature, capability.replace('0x23f', '0xf'), LEASE, VERIFIED))]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_policy_readback(core, FIXTURE.PACKAGE, utility, Path(directory))

    def test_actual_restoration_proof_is_recorded(self):
        utility, core = MagicMock(return_value=LEASE + '\n' + RESTORED), MagicMock()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            FIXTURE.UPGRADE.require_native_restoration(core, utility, '123', Path(directory))
        self.assertTrue(core.save.call_args.args[1]['native_original_mode_restored'])

    def test_independent_timer_invokes_the_guarded_wrapper_not_the_frozen_utility(self):
        old_timer, new_timer = 'old-timer', 'new-filter-timer'
        source = ROOT / 'scripts'
        arguments = ['systemd-run', '--unit=' + old_timer, '/usr/bin/python3',
                     str(source / 'upgrade-pecm30-radio-plugin.py'), '--rollback', '--expect-boot-id', FIXTURE.UPGRADE.BOOT_ID]
        converted = FIXTURE.UPGRADE.transaction_arguments(arguments, old_timer, new_timer, source)
        self.assertIn('--unit=' + new_timer, converted)
        self.assertIn(str(source / 'upgrade-pecm30-ereg-filter.py'), converted)
        self.assertNotIn(str(source / 'upgrade-pecm30-radio-plugin.py'), converted)


if __name__ == '__main__':
    unittest.main()
