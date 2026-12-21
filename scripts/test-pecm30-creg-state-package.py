#!/usr/bin/env python3
"""Verify full plugin-only packages and the update wrapper's hardware-free entrypoints."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


PACKAGE = load('creg_package', 'scripts/build-pecm30-creg-state.py')
UPGRADE = load('creg_upgrade', 'scripts/upgrade-pecm30-creg-state.py')


class PackageTests(unittest.TestCase):
    def test_full_package_only_changes_plugin_pin_and_CS_profile(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = PACKAGE.build(Path(directory) / 'package')
            current = json.loads((PACKAGE.BASELINE / 'bundle/bundle.json').read_text())
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            PACKAGE.validate_delta(current, candidate)
            for names, parent in ((candidate['files'], output / 'bundle'), (candidate['installed_files'], output / 'install')):
                for name, expected in names.items():
                    self.assertEqual(PACKAGE.digest(parent / name.lstrip('/')), expected)
            for field in ('files', 'serial', 'startup_voltage_reapply', 'persistent_md_owner'):
                changed = copy.deepcopy(candidate)
                changed[field] = 'invalid'
                with self.subTest(field=field), self.assertRaises(ValueError):
                    PACKAGE.validate_delta(current, changed)
            changed = copy.deepcopy(candidate)
            changed['installed_files']['/etc/systemd/system/pecm30-radio-start.service'] = '0' * 64
            with self.assertRaises(ValueError):
                PACKAGE.validate_delta(current, changed)

    def test_default_and_wrong_boot_never_initialize_device(self):
        with patch('sys.argv', ['upgrade']), patch.object(UPGRADE, 'run') as run, patch('builtins.print'):
            UPGRADE.main()
            run.assert_not_called()
        with patch('sys.argv', ['upgrade', '--execute']), patch.object(UPGRADE, 'run') as run:
            with self.assertRaises(SystemExit):
                UPGRADE.main()
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
