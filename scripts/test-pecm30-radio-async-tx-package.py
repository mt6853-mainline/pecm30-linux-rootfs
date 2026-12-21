#!/usr/bin/env python3
"""Exercise exact-change packaging and the real atomic preparation/rollback, without hardware."""

import copy
import importlib.util
import json
from pathlib import Path
import re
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


BUILD = load('async_build', 'build-pecm30-radio-async-tx.py')
UPGRADE = load('async_upgrade', 'upgrade-pecm30-radio-async-tx.py')
EXCHANGE = load('atomic_exchange', 'upgrade-pecm30-radio-boundaries.py')
UTILITY = load('transaction_lock', 'upgrade-pecm30-radio-plugin.py')
BASELINE = ROOT / 'out/pecm30-radio-stock-profile-20261210/staging'


class PackageTests(unittest.TestCase):
    def test_default_and_missing_boot_never_access_hardware(self):
        with patch('sys.argv', ['async']), patch.object(UPGRADE, 'load_radio') as access, patch('builtins.print'):
            UPGRADE.main()
            access.assert_not_called()
        with patch('sys.argv', ['async', '--execute']), patch.object(UPGRADE, 'load_radio') as access:
            with self.assertRaises(SystemExit):
                UPGRADE.main()
            access.assert_not_called()

    def test_real_builder_only_changes_reviewed_assets_and_ready_prerequisite(self):
        before = UPGRADE.digest(BASELINE / 'bundle/bundle.json')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            UPGRADE.validate_change(current, candidate)
            self.assertIs(candidate['tty_atomic_tx_ready'], True)
            self.assertEqual(candidate['online_md_pm'], 'candidate-unverified')
            self.assertEqual(candidate['installed_files'], current['installed_files'])
            for name, expected in candidate['files'].items():
                self.assertEqual(UPGRADE.digest(output / 'bundle' / name), expected)
            for name, expected in UPGRADE.UTILITIES.items():
                self.assertEqual(UPGRADE.digest(output / name), expected)
            for field in ('tty_atomic_tx_ready', 'ccif_event_service', 'online_md_pm', 'serial', 'installed_files'):
                invalid = copy.deepcopy(candidate)
                invalid[field] = False
                with self.assertRaises(ValueError, msg=field):
                    UPGRADE.validate_change(current, invalid)
            for name in ('assets/scp-tcm-good.bin', 'n_gsm.ko', 'pecm30-radio-boot.py',
                         'assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test'):
                invalid = copy.deepcopy(candidate)
                invalid['files'][name] = 'unreviewed'
                with self.assertRaises(ValueError, msg=name):
                    UPGRADE.validate_change(current, invalid)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
        self.assertEqual(UPGRADE.digest(BASELINE / 'bundle/bundle.json'), before)

    def transaction(self, fail_after_exchange):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = BUILD.build(directory / 'candidate')
            live = directory / 'live'
            shutil.copytree(BASELINE / 'bundle', live)
            radio = MagicMock()
            radio.identity.return_value = 'fixed-boot'

            def verify(base=live, installed_root=None):
                manifest = json.loads((base / 'bundle.json').read_text())
                for name, expected in manifest['files'].items():
                    self.assertEqual(UPGRADE.digest(base / name), expected)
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
            guards = []

            def guard(module, boot_id):
                guards.append(boot_id)
                if fail_after_exchange and len(guards) == 3:
                    raise ValueError('injected post-exchange failure')

            with patch.object(UPGRADE, 'BASE', live), patch.object(UPGRADE, 'SOURCE', candidate), \
                    patch.object(UPGRADE, 'load_radio', return_value=radio), \
                    patch.object(UPGRADE, 'utilities', return_value=(UTILITY, EXCHANGE)), \
                    patch.object(UPGRADE, 'guard', side_effect=guard), \
                    patch.object(UPGRADE.os, 'sync'), \
                    patch.object(EXCHANGE, 'process_ids', return_value={'MM': '100', 'MUX': '200'}):
                evidence = candidate / 'async-tx-fixed-boot'
                if fail_after_exchange:
                    with self.assertRaisesRegex(ValueError, 'injected'):
                        UPGRADE.upgrade('fixed-boot', execute=True)
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                    self.assertTrue((evidence / 'rolled-back').exists())
                    UPGRADE.rollback('fixed-boot')
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                    (live / 'bundle.json').write_text('unrecognized')
                    with self.assertRaises(ValueError):
                        UPGRADE.rollback('fixed-boot')
                    self.assertEqual((live / 'bundle.json').read_text(), 'unrecognized')
                else:
                    result = UPGRADE.upgrade('fixed-boot', execute=True)
                    self.assertEqual(result['state'], 'async-tx-assets-prepared-not-loaded')
                    self.assertTrue((evidence / 'accepted').exists())
                    self.assertEqual(UPGRADE.digest(evidence / 'previous-bundle/bundle.json'), UPGRADE.BASELINE_HASH)
                    candidate_hash = UPGRADE.digest(live / 'bundle.json')
                    UPGRADE.rollback('fixed-boot')
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), candidate_hash)
                calls = [call.args[0] for call in radio.command.call_args_list]
                self.assertFalse(any(call[0] in ('insmod', 'rmmod', 'fastboot') for call in calls))
                self.assertFalse(any(call[:2] == ['systemctl', 'stop'] and call[-1] in
                                     ('ModemManager', 'pecm30-gsm-mux') for call in calls))

    def test_actual_atomic_preparation_keeps_original_and_does_not_reload(self):
        self.transaction(False)

    def test_actual_failed_preparation_rolls_back_and_refuses_unknown_files(self):
        self.transaction(True)

    def test_new_wrapper_checks_async_queue_without_claiming_native_mux_or_sleep(self):
        wrapper = (BUILD.MODULE / 'pecm30-md-runtime-test').read_text()
        blocks = re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", wrapper, re.S)
        for block in blocks:
            compile(block, 'runtime-heredoc', 'exec')
        status = next(block for block in blocks if 'CCIF-IRQs-and-AT-verified-PM-not-tested' in block)
        for name in ('at_tty_tx_pending', 'at_tty_tx_records', 'at_tty_tx_cancelled_bytes', 'at_tty_tx_fault'):
            self.assertIn(name, status)
        self.assertIn("'0'", status)
        self.assertNotIn('SMS', status)
        self.assertNotIn('suspend_requested=True', status)


if __name__ == '__main__':
    unittest.main()
