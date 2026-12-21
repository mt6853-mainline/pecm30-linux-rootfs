#!/usr/bin/env python3
"""Verify the single-owner delta and the full frozen startup package."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('voltage_package', ROOT / 'scripts/build-pecm30-md-voltage-sync.py')
PACKAGE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PACKAGE)


class PackageTests(unittest.TestCase):
    def build_temporary(self, directory):
        output = PACKAGE.build(Path(directory) / 'package')
        current = json.loads((PACKAGE.BASELINE / 'bundle/bundle.json').read_text())
        candidate = json.loads((output / 'bundle/bundle.json').read_text())
        original_pins = json.loads((PACKAGE.BASELINE / 'bundle/assets/pins.json').read_text())
        candidate_pins = json.loads((output / 'bundle/assets/pins.json').read_text())
        return output, current, candidate, original_pins, candidate_pins

    def test_complete_bundle_and_only_reviewed_delta(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output, current, candidate, original_pins, candidate_pins = self.build_temporary(directory)
            PACKAGE.validate_delta(current, candidate, original_pins, candidate_pins)
            for name, expected in candidate['files'].items():
                self.assertEqual(PACKAGE.digest(output / 'bundle' / name), expected)
            for name, expected in candidate['installed_files'].items():
                self.assertEqual(PACKAGE.digest(output / 'install' / name.lstrip('/')), expected)
            with self.assertRaises(FileExistsError):
                PACKAGE.build(output)

    def test_unrelated_asset_and_policy_changes_are_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output, current, candidate, original_pins, candidate_pins = self.build_temporary(directory)
            for name in current['files']:
                if name == 'assets/pins.json':
                    continue
                changed = copy.deepcopy(candidate)
                changed['files'][name] = '0' * 64
                with self.subTest(asset=name), self.assertRaises(ValueError):
                    PACKAGE.validate_delta(current, changed, original_pins, candidate_pins)
            for name in ('installed_files', 'serial', 'persistent_md_owner', 'startup_voltage_reapply'):
                changed = copy.deepcopy(candidate)
                changed[name] = 'invalid'
                with self.subTest(field=name), self.assertRaises(ValueError):
                    PACKAGE.validate_delta(current, changed, original_pins, candidate_pins)
            changed_pins = {**candidate_pins, 'scp-pwr2.ko': '0' * 64}
            with self.assertRaises(ValueError):
                PACKAGE.validate_delta(current, candidate, original_pins, changed_pins)


if __name__ == '__main__':
    unittest.main()
