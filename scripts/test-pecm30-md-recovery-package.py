#!/usr/bin/env python3
"""Check recovery packaging is separate, immutable and tied to the tested live bundle."""

import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('recovery_build', ROOT / 'scripts/build-pecm30-md-recovery.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)
SPECIFICATION = importlib.util.spec_from_file_location('recovery_policy', ROOT / 'scripts/pecm30-md-recovery-once.py')
RECOVERY = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RECOVERY)


class RecoveryPackageTests(unittest.TestCase):
    def test_complete_package_is_separate_from_the_live_startup_and_has_exact_reviewed_assets(self):
        previous = RECOVERY.digest(BUILD.BASELINE / 'bundle.json')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'package')
            manifest = json.loads((output / 'package.json').read_text())
            self.assertEqual(set(manifest['files']), set(RECOVERY.ASSETS) |
                             {'pecm30-md-recovery-once.py', 'pecm30-md-recovery-after-refusal.py'})
            self.assertEqual(manifest['baseline_manifest'], RECOVERY.MANIFEST_HASH)
            self.assertEqual((manifest['from_generation'], manifest['to_generation']), (1, 2))
            for name, expected in manifest['files'].items():
                self.assertEqual(RECOVERY.digest(output / name), expected)
            for name, expected in RECOVERY.ASSETS.items():
                self.assertEqual(manifest['files'][name], expected)
            for name in ('automatic_retry', 'system_reboot', 'data_enabled'):
                self.assertIs(manifest[name], False)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
        self.assertEqual(RECOVERY.digest(BUILD.BASELINE / 'bundle.json'), previous)

    def test_changed_baseline_or_helper_is_rejected_before_copy(self):
        for target in ('baseline', 'helper'):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                if target == 'baseline':
                    changed = directory / 'baseline'
                    shutil.copytree(BUILD.BASELINE, changed)
                    (changed / 'assets/pecm30-md-loader.ko').write_bytes(b'foreign')
                    override = patch.object(BUILD, 'BASELINE', changed)
                else:
                    changed = directory / 'module'
                    shutil.copytree(BUILD.MODULE, changed)
                    (changed / 'pecm30-scp-stop.ko').write_bytes(b'unreviewed')
                    override = patch.object(BUILD, 'MODULE', changed)
                output = directory / 'rejected'
                with override, self.assertRaises(ValueError):
                    BUILD.build(output)
                self.assertFalse(output.exists())

    def test_kernel_mismatch_dependency_or_unprotected_output_cannot_be_packaged(self):
        for responses in (['foreign SMP'], ['7.3.0-00055-g3eb8974ab7f6-dirty SMP', 'pecm30-md-resource-owner']):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                output = Path(directory) / 'rejected'
                with patch.object(BUILD.subprocess, 'check_output', side_effect=responses), self.assertRaises(ValueError):
                    BUILD.build(output)
                self.assertFalse(output.exists())
        with self.assertRaises(ValueError):
            BUILD.build(ROOT / 'artifacts/not-a-recovery-build')


if __name__ == '__main__':
    unittest.main()
