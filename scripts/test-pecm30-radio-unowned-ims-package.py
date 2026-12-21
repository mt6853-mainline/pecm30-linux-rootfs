#!/usr/bin/env python3
"""Test the q6-only package and real file exchange/rollback with the current async baseline."""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('ims_build', 'build-pecm30-radio-unowned-ims.py')
UPGRADE = load('ims_upgrade', 'upgrade-pecm30-radio-unowned-ims.py')
EXCHANGE = load('ims_exchange', 'upgrade-pecm30-radio-boundaries.py')
UTILITY = load('ims_lock', 'upgrade-pecm30-radio-plugin.py')


class PackageTests(unittest.TestCase):
    def test_default_and_missing_boot_never_access_hardware(self):
        shared = UPGRADE.transaction()
        self.assertEqual(Path(shared.__file__).name, 'upgrade-pecm30-radio-unowned-ims.py')
        with patch('sys.argv', ['ims']), patch.object(shared, 'load_radio') as access, patch('builtins.print'):
            shared.main()
            access.assert_not_called()
        with patch('sys.argv', ['ims', '--execute']), patch.object(shared, 'load_radio') as access:
            with self.assertRaises(SystemExit):
                shared.main()
            access.assert_not_called()

    def test_exact_delta_and_unchanged_pm_boundary(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            before = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            UPGRADE.validate_change(before, candidate)
            self.assertEqual(candidate['online_md_pm'], 'candidate-unverified')
            self.assertIs(candidate['tty_atomic_tx_ready'], True)
            for name in ('installed_files', 'kernel_release', 'scp_ccism_profile'):
                self.assertEqual(before[name], candidate[name])
            for name in ('unowned_ims_rx', 'tty_atomic_tx_ready', 'online_md_pm', 'serial', 'installed_files'):
                invalid = copy.deepcopy(candidate)
                invalid[name] = False
                with self.assertRaises(ValueError, msg=name):
                    UPGRADE.validate_change(before, invalid)
            for name in ('assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test', 'assets/scp-tcm-good.bin'):
                invalid = copy.deepcopy(candidate)
                invalid['files'][name] = 'unreviewed'
                with self.assertRaises(ValueError, msg=name):
                    UPGRADE.validate_change(before, invalid)
            shared = UPGRADE.transaction()
            for name, expected in candidate['files'].items():
                self.assertEqual(shared.digest(output / 'bundle' / name), expected)
            self.assertEqual(shared.digest(output / 'upgrade-pecm30-radio-async-tx.py'), UPGRADE.TRANSACTION_HASH)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)

    def transaction(self, fail_after_exchange):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = BUILD.build(directory / 'candidate')
            live = directory / 'live'
            shutil.copytree(BUILD.BASELINE / 'bundle', live)
            radio = MagicMock()
            radio.identity.return_value = UPGRADE.BOOT_ID

            def verify(base=live, installed_root=None):
                manifest = json.loads((base / 'bundle.json').read_text())
                for name, expected in manifest['files'].items():
                    self.assertEqual(shared.digest(base / name), expected)
                return manifest

            radio.verify_bundle.side_effect = verify

            def command(arguments):
                if arguments[0] == 'mmcli':
                    return json.dumps({'modem': {'generic': {'state': 'registered', 'bearers': []},
                                                '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}}})
                if arguments[0] == 'modinfo':
                    return '\n'.join(name + ': value' for name in
                                     ('at_tty_tx_pending', 'at_tty_tx_records', 'at_tty_tx_fault', 'svc_pm_fault'))
                self.assertIn(arguments[0], ('systemd-run', 'systemctl'))
                return ''

            radio.command.side_effect = command
            shared = UPGRADE.transaction()
            guards = []

            def guard(module, boot_id):
                guards.append(boot_id)
                if fail_after_exchange and len(guards) == 3:
                    raise ValueError('injected post-exchange failure')

            with patch.object(shared, 'BASE', live), patch.object(shared, 'SOURCE', candidate), \
                    patch.object(shared, 'load_radio', return_value=radio), \
                    patch.object(shared, 'utilities', return_value=(UTILITY, EXCHANGE)), \
                    patch.object(shared, 'guard', side_effect=guard), patch.object(shared.os, 'sync'), \
                    patch.object(EXCHANGE, 'process_ids', return_value={'MM': '2989', 'MUX': '2947'}):
                evidence = candidate / ('async-tx-' + UPGRADE.BOOT_ID)
                if fail_after_exchange:
                    with self.assertRaisesRegex(ValueError, 'injected'):
                        shared.upgrade(UPGRADE.BOOT_ID, execute=True)
                    self.assertEqual(shared.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                    self.assertTrue((evidence / 'rolled-back').exists())
                    shared.rollback(UPGRADE.BOOT_ID)
                    (live / 'bundle.json').write_text('unknown')
                    with self.assertRaises(ValueError):
                        shared.rollback(UPGRADE.BOOT_ID)
                    self.assertEqual((live / 'bundle.json').read_text(), 'unknown')
                else:
                    result = shared.upgrade(UPGRADE.BOOT_ID, execute=True)
                    self.assertEqual(result['state'], 'async-tx-assets-prepared-not-loaded')
                    self.assertTrue((evidence / 'accepted').exists())
                    self.assertEqual(shared.digest(evidence / 'previous-bundle/bundle.json'), UPGRADE.BASELINE_HASH)
                    after = shared.digest(live / 'bundle.json')
                    shared.rollback(UPGRADE.BOOT_ID)
                    self.assertEqual(shared.digest(live / 'bundle.json'), after)
                calls = [call.args[0] for call in radio.command.call_args_list]
                timer = next(arguments for arguments in calls if arguments[0] == 'systemd-run')
                self.assertIn('upgrade-pecm30-radio-unowned-ims.py', ' '.join(timer))
                self.assertNotIn('upgrade-pecm30-radio-async-tx.py', ' '.join(timer))
                self.assertFalse(any(arguments[0] in ('insmod', 'rmmod', 'fastboot') for arguments in calls))

    def test_actual_exchange_preserves_running_owners_and_complete_async_fallback(self):
        self.transaction(False)

    def test_actual_injected_failure_rolls_back_and_preserves_unknown_deployment(self):
        self.transaction(True)


if __name__ == '__main__':
    unittest.main()
