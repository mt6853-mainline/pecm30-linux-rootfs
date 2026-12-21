#!/usr/bin/env python3
"""Exercise diagnostic cleanup failures without any hardware access."""

from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('safe_cleanup', ROOT / 'scripts/pecm30-radio-recovery-test-cleanup.py')
CLEANUP = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CLEANUP)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.temporary.cleanup)
        self.controller = MagicMock()
        self.controller.BASE = Path(self.temporary.name)
        self.controller.EVIDENCE = self.controller.BASE / 'evidence'
        self.controller.EVIDENCE.mkdir()
        self.controller.DEBUG = self.controller.BASE / 'override'
        self.controller.DEBUG_CONTENT = 'known diagnostic configuration\n'
        self.controller.DEBUG.write_text(self.controller.DEBUG_CONTENT)
        self.controller.load.return_value.transaction_lock.return_value = nullcontext()
        self.controller.owner_tools.return_value.registered.return_value = False
        self.controller.command.return_value = 'success'
        self.controller.wait_registered.return_value = {'generic': {'state': 'registered', 'bearers': []}}
        debug = patch.object(CLEANUP, 'mm_debug_enabled', return_value=False)
        debug.start()
        self.addCleanup(debug.stop)

    def commands(self, name):
        return [call for call in self.controller.command.call_args_list if name in call.args[0]]

    def test_registration_timeout_still_removes_debug_and_preserves_failure(self):
        (self.controller.EVIDENCE / 'injection-intent').touch()

        def command(arguments, **kwargs):
            if '--3gpp-register-home' in arguments:
                raise subprocess.TimeoutExpired(arguments, 165, output='original network failure')
            return 'success'

        self.controller.command.side_effect = command
        with self.assertRaises(RuntimeError):
            CLEANUP.cleanup(self.controller)
        self.assertFalse(self.controller.DEBUG.exists())
        self.assertEqual(len(self.commands('restart')), 1)
        self.assertTrue((self.controller.EVIDENCE / 'cleanup-complete').exists())
        errors = [json.loads(line) for line in (self.controller.EVIDENCE / 'cleanup-errors.jsonl').read_text().splitlines()]
        self.assertEqual(errors[0]['phase'], 'network-restore')
        self.assertEqual(errors[0]['output'], 'original network failure')
        CLEANUP.cleanup(self.controller)
        self.assertEqual(len(self.commands('--3gpp-register-home')), 1)

    def test_existing_attempt_is_not_replayed_and_does_not_prevent_debug_cleanup(self):
        for name in ('injection-intent', 'manual-network-restore'):
            (self.controller.EVIDENCE / name).touch()
        CLEANUP.cleanup(self.controller)
        self.assertFalse(self.commands('--3gpp-register-home'))
        self.assertFalse(self.controller.DEBUG.exists())
        self.assertTrue((self.controller.EVIDENCE / 'cleanup-complete').exists())

    def test_unknown_override_blocks_all_mutations(self):
        self.controller.DEBUG.write_text('administrator configuration')
        with self.assertRaises(ValueError):
            CLEANUP.cleanup(self.controller)
        self.controller.command.assert_not_called()
        self.assertEqual(self.controller.DEBUG.read_text(), 'administrator configuration')

    def test_failed_normal_registration_keeps_mm_normal_but_not_accepted(self):
        self.controller.wait_registered.side_effect = TimeoutError('still searching')
        with self.assertRaises(RuntimeError):
            CLEANUP.cleanup(self.controller)
        self.assertTrue((self.controller.EVIDENCE / 'debug-cleanup-complete').exists())
        self.assertFalse((self.controller.EVIDENCE / 'cleanup-complete').exists())
        self.assertFalse((self.controller.EVIDENCE / 'accepted').exists())

    def test_failed_restart_can_be_retried_without_network_replay(self):
        def command(arguments, **kwargs):
            if 'restart' in arguments:
                raise subprocess.CalledProcessError(1, arguments)
            return 'success'

        self.controller.command.side_effect = command
        with self.assertRaises(RuntimeError):
            CLEANUP.cleanup(self.controller)
        self.assertFalse(self.controller.DEBUG.exists())
        self.assertFalse((self.controller.EVIDENCE / 'debug-cleanup-complete').exists())
        self.controller.command.side_effect = None
        CLEANUP.cleanup(self.controller)
        self.assertEqual(len(self.commands('restart')), 2)
        self.assertFalse(self.commands('--3gpp-register-home'))

    def test_watchdog_marker_is_idempotent(self):
        (self.controller.EVIDENCE / 'watchdog-intervened').touch()
        CLEANUP.cleanup(self.controller, manual=True)
        self.assertTrue((self.controller.EVIDENCE / 'watchdog-intervened').exists())

    def test_changed_override_is_not_certified_by_an_old_debug_marker(self):
        for name in ('injection-intent', 'debug-cleanup-complete'):
            (self.controller.EVIDENCE / name).touch()

        def command(arguments, **kwargs):
            if '--3gpp-register-home' in arguments:
                self.controller.DEBUG.write_text('new administrator configuration')
            return 'success'

        self.controller.command.side_effect = command
        with self.assertRaises(RuntimeError):
            CLEANUP.cleanup(self.controller)
        self.assertEqual(self.controller.DEBUG.read_text(), 'new administrator configuration')
        self.assertFalse((self.controller.EVIDENCE / 'cleanup-complete').exists())
        self.assertFalse(self.commands('restart'))


if __name__ == '__main__':
    unittest.main()
