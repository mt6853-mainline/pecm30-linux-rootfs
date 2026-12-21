#!/usr/bin/env python3
"""Offline exact-change and dependency guards for the MM/ready relationship update."""

import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('links', ROOT / 'scripts/upgrade-pecm30-radio-service-links.py')
LINKS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LINKS)


class ServiceLinksTests(unittest.TestCase):
    def test_default_is_offline(self):
        with patch('sys.argv', ['links']), patch.object(LINKS, 'load') as load, patch('builtins.print') as output:
            LINKS.main()
            load.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_access_needs_expected_boot(self):
        with patch('sys.argv', ['links', '--execute']), patch.object(LINKS, 'load') as load:
            with self.assertRaises(SystemExit):
                LINKS.main()
            load.assert_not_called()

    def test_only_two_unit_pins_can_change(self):
        current = {'version': 1, 'serial': 'fixed', 'kernel_release': 'same', 'files': {'module': 'same'},
                   'ccism_boundary_snapshots': True,
                   'installed_files': dict.fromkeys(LINKS.CHANGED | {'plugin'}, 'old')}
        candidate = copy.deepcopy(current)
        candidate['installed_files'].update(dict.fromkeys(LINKS.CHANGED, 'new'))
        LINKS.validate_change(current, candidate)
        for name in ('version', 'serial', 'kernel_release', 'files', 'ccism_boundary_snapshots'):
            changed = copy.deepcopy(candidate)
            changed[name] = 'unexpected'
            with self.assertRaises(ValueError):
                LINKS.validate_change(current, changed)
        changed = copy.deepcopy(candidate)
        changed['installed_files']['plugin'] = 'changed'
        with self.assertRaises(ValueError):
            LINKS.validate_change(current, changed)

    def test_staged_graph_uses_candidate_dropins_before_live_paths(self):
        with patch.object(LINKS.subprocess, 'run') as command:
            LINKS.verify_units(Path('/root/candidate'))
            invocation = command.call_args
            self.assertEqual(invocation.args[0][:2], ['systemd-analyze', 'verify'])
            self.assertTrue(invocation.kwargs['check'])
            self.assertTrue(invocation.kwargs['env']['SYSTEMD_UNIT_PATH'].startswith('/root/candidate/install/etc/systemd/system:'))


if __name__ == '__main__':
    unittest.main()
