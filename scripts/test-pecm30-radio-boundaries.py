#!/usr/bin/env python3
"""Offline exact-inventory and real atomic exchange tests for phase capture."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('boundaries', ROOT / 'scripts/upgrade-pecm30-radio-boundaries.py')
BOUNDARIES = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOUNDARIES)


class BoundaryTests(unittest.TestCase):
    def test_default_does_not_access_target(self):
        with patch('sys.argv', ['boundaries']), patch.object(BOUNDARIES, 'load') as load, \
                patch('builtins.print') as output:
            BOUNDARIES.main()
            load.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_real_atomic_directory_exchange_preserves_both_versions(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            first, second = Path(directory) / 'live', Path(directory) / 'previous'
            first.mkdir()
            second.mkdir()
            (first / 'identity').write_text('old')
            (second / 'identity').write_text('new')
            BOUNDARIES.exchange(first, second)
            self.assertEqual((first / 'identity').read_text(), 'new')
            self.assertEqual((second / 'identity').read_text(), 'old')
            BOUNDARIES.exchange(first, second)
            self.assertEqual((first / 'identity').read_text(), 'old')
            with self.assertRaises(OSError):
                BOUNDARIES.exchange(first, Path(directory) / 'missing')
            self.assertEqual((first / 'identity').read_text(), 'old')

    def test_only_phase_scripts_and_their_pins_can_change(self):
        current = {'version': 1, 'serial': 'fixed', 'kernel_release': 'same',
                   'installed_files': {'plugin': 'same'},
                   'files': dict.fromkeys(BOUNDARIES.CHANGED | {'firmware.bin'}, 'old')}
        candidate = copy.deepcopy(current)
        candidate['files'].update(dict.fromkeys(BOUNDARIES.CHANGED, 'new'))
        candidate['ccism_boundary_snapshots'] = True
        BOUNDARIES.validate_change(current, candidate)
        for field in ('version', 'serial', 'kernel_release', 'installed_files'):
            changed = copy.deepcopy(candidate)
            changed[field] = 'unexpected'
            with self.assertRaises(ValueError):
                BOUNDARIES.validate_change(current, changed)
        changed = copy.deepcopy(candidate)
        changed['files']['firmware.bin'] = 'new'
        with self.assertRaises(ValueError):
            BOUNDARIES.validate_change(current, changed)
        with self.assertRaises(ValueError):
            BOUNDARIES.validate_change(current, candidate | {'ccism_boundary_snapshots': False})


if __name__ == '__main__':
    unittest.main()
