#!/usr/bin/env python3
"""Offline stock-profile package, exact-change and atomic-rollback checks."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('stock_build', 'build-pecm30-radio-stock-profile.py')
UPGRADE = load('stock_upgrade', 'upgrade-pecm30-radio-stock-profile.py')
BOUNDARIES = load('atomic_exchange', 'upgrade-pecm30-radio-boundaries.py')
UTILITY = load('transaction_lock', 'upgrade-pecm30-radio-plugin.py')


class PackageTests(unittest.TestCase):
    def test_default_upgrader_never_accesses_hardware(self):
        with patch('sys.argv', ['stock']), patch.object(UPGRADE, 'load') as load_module, patch('builtins.print'):
            UPGRADE.main()
            load_module.assert_not_called()

    def test_actions_require_expected_boot(self):
        with patch('sys.argv', ['stock', '--execute']), patch.object(UPGRADE, 'upgrade') as upgrade:
            with self.assertRaises(SystemExit):
                UPGRADE.main()
            upgrade.assert_not_called()

    def test_real_package_preserves_baseline_and_only_changes_three_assets(self):
        before = (BUILD.BASELINE / 'bundle/bundle.json').read_bytes()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'staging')
            current = json.loads(before)
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            UPGRADE.validate_change(current, candidate)
            self.assertEqual(candidate['installed_files'], current['installed_files'])
            for name, expected in candidate['files'].items():
                self.assertEqual(BUILD.digest(output / 'bundle' / name), expected)
            self.assertEqual((BUILD.BASELINE / 'bundle/bundle.json').read_bytes(), before)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
            for field in ('serial', 'installed_files', 'kernel_release', 'version'):
                wrong = copy.deepcopy(candidate)
                wrong[field] = 'unexpected'
                with self.assertRaises(ValueError):
                    UPGRADE.validate_change(current, wrong)
            for field in ('assets/scp-tcm-good.bin', 'n_gsm.ko', 'pecm30-radio-boot.py'):
                wrong = copy.deepcopy(candidate)
                wrong['files'][field] = 'unexpected'
                with self.assertRaises(ValueError):
                    UPGRADE.validate_change(current, wrong)
            for field in ('assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test'):
                wrong = copy.deepcopy(candidate)
                wrong['files'][field] = 'untested-candidate'
                with self.assertRaises(ValueError):
                    UPGRADE.validate_change(current, wrong)
            with self.assertRaises(ValueError):
                UPGRADE.validate_change(current, candidate | {'unrecognized': True})

    def test_real_directory_exchange_rolls_both_versions_back(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            live, backup = Path(directory) / 'live', Path(directory) / 'backup'
            live.mkdir()
            backup.mkdir()
            (live / 'manifest').write_text('old')
            (backup / 'manifest').write_text('new')
            BOUNDARIES.exchange(live, backup)
            self.assertEqual((live / 'manifest').read_text(), 'new')
            self.assertEqual((backup / 'manifest').read_text(), 'old')
            BOUNDARIES.exchange(live, backup)
            self.assertEqual((live / 'manifest').read_text(), 'old')
            self.assertEqual((backup / 'manifest').read_text(), 'new')

    def test_actual_rollback_and_idempotency_keep_the_original_bundle(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            root = Path(directory)
            source, live = root / 'source', root / 'live'
            evidence = source / 'stock-profile-fixed-boot'
            previous = evidence / 'previous-bundle'
            live.mkdir()
            previous.mkdir(parents=True)
            (live / 'bundle.json').write_text('new')
            (previous / 'bundle.json').write_text('old')
            before = {'old_manifest_hash': UPGRADE.digest(previous / 'bundle.json'),
                      'new_manifest_hash': UPGRADE.digest(live / 'bundle.json')}
            (evidence / 'before.json').write_text(json.dumps(before))
            radio = MagicMock()
            radio.identity.return_value = 'fixed-boot'
            with patch.object(UPGRADE, 'SOURCE', source), patch.object(UPGRADE, 'BASE', live), \
                    patch.object(UPGRADE, 'tools', return_value=(UTILITY, BOUNDARIES)), \
                    patch.object(UPGRADE, 'load', return_value=radio):
                UPGRADE.rollback('fixed-boot')
                self.assertEqual((live / 'bundle.json').read_text(), 'old')
                self.assertEqual((previous / 'bundle.json').read_text(), 'new')
                UPGRADE.rollback('fixed-boot')
                self.assertEqual((live / 'bundle.json').read_text(), 'old')
                (live / 'bundle.json').write_text('third-party')
                with self.assertRaises(ValueError):
                    UPGRADE.rollback('fixed-boot')
                self.assertEqual((live / 'bundle.json').read_text(), 'third-party')
                (evidence / 'accepted').touch()
                UPGRADE.rollback('fixed-boot')
                self.assertEqual((live / 'bundle.json').read_text(), 'third-party')


if __name__ == '__main__':
    unittest.main()
