#!/usr/bin/env python3
"""Check fresh evidence chaining and no-retry behavior around the unchanged PM implementations."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('voltage_pm_adapter', ROOT / 'scripts/pecm30-md-voltage-pm-once.py')
ADAPTER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(ADAPTER)
REPEAT, PM, SINGLE, SERIES = ADAPTER.helpers()


class AdapterTests(unittest.TestCase):
    def test_default_and_wrong_boot_never_load_hardware(self):
        with patch('sys.argv', ['pm']), patch.object(ADAPTER, 'helpers') as loader, patch('builtins.print'):
            ADAPTER.main()
            loader.assert_not_called()
        with patch('sys.argv', ['pm', '--execute']), patch.object(ADAPTER, 'helpers') as loader:
            with self.assertRaises(SystemExit):
                ADAPTER.main()
            loader.assert_not_called()

    def test_explicit_boot_package_binding_does_not_rewrite_the_verified_helpers(self):
        old_verify = PM.verify
        old_run = PM.run
        ADAPTER.configure(PM, SINGLE)
        self.assertEqual(PM.BOOT_ID, ADAPTER.BOOT_ID)
        self.assertEqual(SINGLE.BOOT_ID, ADAPTER.BOOT_ID)
        self.assertEqual(PM.MANIFEST_HASH, ADAPTER.MANIFEST_HASH)
        self.assertIs(PM.run, old_run)
        self.assertIs(PM.verify, old_verify)

    def test_every_counter_and_owner_is_part_of_continuity(self):
        before = {'invariants': {'owner': 'unchanged'}, 'parameters': dict.fromkeys(PM.COUNTERS, '0'),
                  'stats': {'success': '0', 'fail': '0'}}
        ADAPTER.continuous(PM, before, before)
        for name in PM.COUNTERS:
            changed = copy.deepcopy(before)
            changed['parameters'][name] = '1'
            with self.subTest(counter=name), self.assertRaises(ValueError):
                ADAPTER.continuous(PM, changed, before)
        changed = copy.deepcopy(before)
        changed['invariants']['owner'] = 'replaced'
        with self.assertRaises(ValueError):
            ADAPTER.continuous(PM, changed, before)

    def test_each_stage_failure_prevents_later_stages_and_real_sleep(self):
        for failed_stage in PM.STAGES:
            with self.subTest(stage=failed_stage), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                before = {'invariants': {'owner': 'same'}, 'parameters': dict.fromkeys(PM.COUNTERS, '0'),
                          'stats': {'success': '0', 'fail': '0'}}
                hardware = MagicMock()
                hardware.snapshot.side_effect = lambda: copy.deepcopy(before)
                single = MagicMock()
                trace = []

                def stage_run(stage, boot, hardware):
                    trace.append(stage)
                    if stage == failed_stage:
                        raise ValueError('stage safely refused')
                    destination = directory / boot / stage
                    destination.mkdir(parents=True)
                    (destination / 'after.json').write_text(json.dumps(before))

                with patch.object(ADAPTER, 'preflight', return_value=copy.deepcopy(before)), \
                        patch.object(PM, 'BASE', directory), patch.object(PM, 'run', side_effect=stage_run):
                    with self.assertRaises(ValueError):
                        ADAPTER.run(MagicMock(), MagicMock(), PM, single, MagicMock(), hardware, True, directory)
                self.assertEqual(trace, list(PM.STAGES[:PM.STAGES.index(failed_stage) + 1]))
                single.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
