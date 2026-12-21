#!/usr/bin/env python3
"""Masked targets legitimately return exit one; never enable them during observation."""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('pm_baseline', ROOT /
    'artifacts/pecm30-radio-stock-profile-20261210/capture-pm-baseline.py')
BASELINE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BASELINE)


class BaselineTests(unittest.TestCase):
    def test_default_never_starts_hardware_observation(self):
        with patch('sys.argv', ['baseline']), patch.object(BASELINE, 'masked_state') as state, patch('builtins.print'):
            BASELINE.main()
            state.assert_not_called()

    def test_masked_exit_one_is_a_valid_read_only_observation(self):
        response = subprocess.CompletedProcess(['is-enabled'], 1, stdout='masked\n', stderr='')
        with patch.object(BASELINE.subprocess, 'run', return_value=response) as command:
            self.assertEqual(BASELINE.masked_state('sleep.target'), 'masked')
            self.assertEqual(command.call_args.args[0], ['systemctl', 'is-enabled', 'sleep.target'])

    def test_nonmasked_or_failed_queries_never_pass(self):
        for code, state in ((1, 'disabled'), (0, 'enabled'), (5, 'masked'), (1, '')):
            response = subprocess.CompletedProcess(['is-enabled'], code, stdout=state, stderr='')
            with patch.object(BASELINE.subprocess, 'run', return_value=response):
                with self.assertRaises(ValueError):
                    BASELINE.masked_state('sleep.target')


if __name__ == '__main__':
    unittest.main()
