#!/usr/bin/env python3
"""Verify real cleanup packages keep all running-owner assets and board policy unchanged."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('scp_cleanup_package', ROOT / 'scripts/build-pecm30-radio-scp-cleanup.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class PackageTests(unittest.TestCase):
    def test_actual_package_changes_only_reviewed_scp_module_pins_and_annotation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            BUILD.validate_change(current, candidate)
            for names, parent in ((candidate['files'], output / 'bundle'),
                                  (candidate['installed_files'], output / 'install')):
                for name, expected in names.items():
                    self.assertEqual(BUILD.digest(parent / name.lstrip('/')), expected)
            original_pins = json.loads((BUILD.BASELINE / 'bundle/assets/pins.json').read_text())
            candidate_pins = json.loads((output / 'bundle/assets/pins.json').read_text())
            self.assertEqual(candidate_pins, {**original_pins, 'scp-pwr2.ko': BUILD.MODULE_HASH})
            self.assertEqual(candidate['installed_files'], current['installed_files'])
            self.assertEqual(candidate['scp_sensor_template'], current['scp_sensor_template'])
            self.assertEqual(candidate['unowned_ims_rx'], current['unowned_ims_rx'])
            with self.assertRaises(FileExistsError):
                BUILD.build(output)

    def test_unrelated_assets_metadata_or_wrong_module_cannot_pass_delta_verifier(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
            accepted = json.loads((output / 'bundle/bundle.json').read_text())
            cases = []
            changed = copy.deepcopy(accepted)
            changed['files']['assets/pecm30-md-loader.ko'] = 'changed'
            cases.append(changed)
            changed = copy.deepcopy(accepted)
            changed['files']['assets/scp-pwr2.ko'] = 'unreviewed'
            cases.append(changed)
            changed = copy.deepcopy(accepted)
            changed['scp_sensor_template'] = 'foreign-board'
            cases.append(changed)
            changed = copy.deepcopy(accepted)
            changed['installed_files']['/usr/lib/ModemManager/libmm-plugin-pecm30.so'] = 'changed'
            cases.append(changed)
            changed = copy.deepcopy(accepted)
            changed['unowned_ims_rx'] = 'consume-all'
            cases.append(changed)
            for candidate in cases:
                with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                    BUILD.validate_change(current, candidate)

    def test_changed_binary_or_baseline_is_rejected_before_output_exists(self):
        for attribute in ('BASELINE_HASH', 'MODULE_HASH'):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(BUILD, attribute, 'changed'):
                output = Path(directory) / 'candidate'
                with self.assertRaises(ValueError):
                    BUILD.build(output)
                self.assertFalse(output.exists())

    def test_kernel_mismatch_or_lost_ownership_interface_is_rejected_before_copy(self):
        for reply in ('wrong-kernel', ''):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                output = Path(directory) / 'candidate'
                responses = [reply] if reply else ['7.3.0-00055-g3eb8974ab7f6-dirty SMP', '']
                with patch.object(BUILD.subprocess, 'check_output', side_effect=responses), self.assertRaises(ValueError):
                    BUILD.build(output)
                self.assertFalse(output.exists())

    def test_output_outside_persistent_workspace_build_tree_is_rejected(self):
        with self.assertRaises(ValueError):
            BUILD.build(ROOT / 'artifacts/not-a-build')


if __name__ == '__main__':
    unittest.main()
