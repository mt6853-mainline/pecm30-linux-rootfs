#!/usr/bin/env python3
"""Exercise the failed-boot-only template package and real atomic rollback without hardware."""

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


BUILD = load('template_package', 'build-pecm30-radio-scp-template.py')
UPGRADE = load('template_prepare', 'upgrade-pecm30-radio-scp-template.py')
UTILITY = load('template_transaction_lock', 'upgrade-pecm30-radio-plugin.py')
EXCHANGE = load('template_atomic_exchange', 'upgrade-pecm30-radio-boundaries.py')


class TemplatePackageTests(unittest.TestCase):
    def test_default_and_missing_or_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['template']), patch.object(UPGRADE, 'load_radio') as access, patch('builtins.print'):
            UPGRADE.main()
            access.assert_not_called()
        for arguments in (['--execute'], ['--execute', '--expect-boot-id', 'wrong']):
            with patch('sys.argv', ['template', *arguments]), patch.object(UPGRADE, 'load_radio') as access:
                with self.assertRaises(SystemExit):
                    UPGRADE.main()
                access.assert_not_called()

    def test_exact_package_preserves_firmware_q6_md_module_and_all_installed_software(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = BUILD.build(Path(directory) / 'candidate')
            before = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
            after = json.loads((candidate / 'bundle/bundle.json').read_text())
            UPGRADE.validate_change(before, after)
            for key in ('installed_files', 'tty_atomic_tx_ready', 'unowned_ims_rx', 'online_md_pm'):
                self.assertEqual(before[key], after[key])
            for name, expected in after['files'].items():
                self.assertEqual(UPGRADE.digest(candidate / 'bundle' / name), expected)
            for key in ('scp_sensor_template', 'installed_files', 'serial', 'scp_ccism_profile'):
                invalid = copy.deepcopy(after)
                invalid[key] = False
                with self.assertRaises(ValueError):
                    UPGRADE.validate_change(before, invalid)
            for name in ('assets/scp-tcm-good.bin', 'assets/scp-dram-full.bin', 'assets/pecm30-md-loader.ko'):
                invalid = copy.deepcopy(after)
                invalid['files'][name] = 'changed'
                with self.assertRaises(ValueError):
                    UPGRADE.validate_change(before, invalid)
            with self.assertRaises(FileExistsError):
                BUILD.build(candidate)

    def transaction(self, fail_after_exchange):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = BUILD.build(directory / 'candidate')
            live = directory / 'live'
            shutil.copytree(BUILD.BASELINE / 'bundle', live)
            radio = MagicMock()

            def verify(base=live, installed_root=None):
                manifest = json.loads((base / 'bundle.json').read_text())
                for name, expected in manifest['files'].items():
                    self.assertEqual(UPGRADE.digest(base / name), expected)
                return manifest

            radio.verify_bundle.side_effect = verify
            radio.command.return_value = ''
            guards = []

            def guard(module, boot_id):
                self.assertEqual(boot_id, UPGRADE.BOOT_ID)
                guards.append(boot_id)
                if fail_after_exchange and len(guards) == 3:
                    raise ValueError('injected post-exchange failure')

            with patch.object(UPGRADE, 'SOURCE', candidate), patch.object(UPGRADE, 'BASE', live), \
                    patch.object(UPGRADE, 'load_radio', return_value=radio), \
                    patch.object(UPGRADE, 'utilities', return_value=(UTILITY, EXCHANGE)), \
                    patch.object(UPGRADE, 'guard', side_effect=guard), patch.object(UPGRADE.os, 'sync'):
                evidence = candidate / ('template-' + UPGRADE.BOOT_ID)
                if fail_after_exchange:
                    with self.assertRaisesRegex(ValueError, 'injected'):
                        UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=True)
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), UPGRADE.BASELINE_HASH)
                    self.assertTrue((evidence / 'rolled-back').exists())
                    (live / 'bundle.json').write_text('unknown')
                    with self.assertRaises(ValueError):
                        UPGRADE.rollback(UPGRADE.BOOT_ID)
                    self.assertEqual((live / 'bundle.json').read_text(), 'unknown')
                else:
                    result = UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=True)
                    self.assertEqual(result['state'], 'template-assets-prepared-not-loaded')
                    self.assertIs(result['IMU_owner_changed'], False)
                    self.assertEqual(UPGRADE.digest(evidence / 'previous-bundle/bundle.json'), UPGRADE.BASELINE_HASH)
                    accepted = UPGRADE.digest(live / 'bundle.json')
                    UPGRADE.rollback(UPGRADE.BOOT_ID)
                    self.assertEqual(UPGRADE.digest(live / 'bundle.json'), accepted)
                    with self.assertRaises(ValueError):
                        UPGRADE.upgrade(UPGRADE.BOOT_ID, execute=True)
                calls = [call.args[0] for call in radio.command.call_args_list]
                self.assertFalse(any(arguments[0] in ('insmod', 'rmmod', 'fastboot', 'mmcli') for arguments in calls))

    def test_actual_exchange_keeps_failed_attempt_evidence_and_full_fallback(self):
        self.transaction(False)

    def test_actual_failed_exchange_rolls_back_without_touching_hardware(self):
        self.transaction(True)


if __name__ == '__main__':
    unittest.main()
