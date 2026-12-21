#!/usr/bin/env python3
"""Check the already-off recovery has no modem retry and uses the same guarded reset commit."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CONTROL = load('template_off_handoff', ROOT / 'artifacts/pecm30-scp-template-20261210/controlled-off-handoff-once.py')
ACCEPTED = load('template_commit_tests', ROOT / 'scripts/test-pecm30-async-handoff.py')
ACCEPTED.CONTROL = CONTROL.controller(ROOT / 'artifacts/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py')


class RecoveryTests(unittest.TestCase):
    def test_default_and_missing_boot_never_access_hardware(self):
        with patch('sys.argv', ['handoff']), patch.object(CONTROL, 'preflight') as action, patch('builtins.print'):
            CONTROL.main()
            action.assert_not_called()
        with patch('sys.argv', ['handoff', '--execute']), patch.object(CONTROL, 'preflight') as action:
            with self.assertRaises(SystemExit):
                CONTROL.main()
            action.assert_not_called()

    def test_actual_already_off_handoff_only_prepares_reset_once_and_checks_readback(self):
        for valid in (True, False):
            with self.subTest(valid=valid), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                evidence = directory / 'attempt'
                parameters = directory / 'parameters'
                parameters.mkdir()
                for name, value in {'scp_stopped': 'Y', 'marked': 'Y', 'pdn1_before': '0',
                                    'pdn1_after': '8192' if valid else '0'}.items():
                    (parameters / name).write_text(value)

                def redirected(path):
                    return parameters if str(path) == '/sys/module/pecm30_fastboot_handoff/parameters' else Path(path)

                core, radio, observer = MagicMock(), MagicMock(), MagicMock()
                core.HANDOFF = 'verified-handoff.ko'
                observer.snapshot.return_value = ACCEPTED.OFF
                observer.verify_off.side_effect = ACCEPTED.ORIGINAL.verify_off
                with patch.object(CONTROL, 'preflight', return_value=(core, radio, observer, 0)), \
                        patch.object(CONTROL, 'EVIDENCE', evidence), patch.object(CONTROL, 'Path', side_effect=redirected), \
                        patch.object(CONTROL.subprocess, 'run') as command, \
                        patch('sys.argv', ['handoff', '--execute', '--expect-boot-id', CONTROL.BOOT_ID]):
                    if valid:
                        CONTROL.main()
                        core.commit_reset.assert_called_once()
                    else:
                        with self.assertRaisesRegex(ValueError, 'RTC marker'):
                            CONTROL.main()
                        core.commit_reset.assert_not_called()
                        self.assertEqual(json.loads((evidence / 'result.json').read_text())['state'], 'failed-no-reset-retry')
                    command.assert_called_once_with(['insmod', 'verified-handoff.ko', 'prepare=1'], check=True, timeout=20)
                    with self.assertRaises(FileExistsError):
                        CONTROL.main()
                    self.assertEqual(command.call_count, 1)

    def test_actual_verified_reset_commit_writes_and_failure_guards(self):
        ACCEPTED.HandoffTests('test_actual_commit_exact_writes_and_fail_closed_guards').test_actual_commit_exact_writes_and_fail_closed_guards()


if __name__ == '__main__':
    unittest.main()
