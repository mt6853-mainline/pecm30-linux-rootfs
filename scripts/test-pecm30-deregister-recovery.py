#!/usr/bin/env python3
"""Offline no-traffic guards for the once-only control-plane recovery acceptance."""

from contextlib import nullcontext
import importlib.util
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-radio-service-recovery-20261210/validate-deregister-recovery-once.py'
SPEC = importlib.util.spec_from_file_location('acceptance', SOURCE)
ACCEPT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACCEPT)


class DeregisterTests(unittest.TestCase):
    def test_default_is_offline(self):
        with patch('sys.argv', ['acceptance']), patch.object(ACCEPT, 'owner_tools') as owner, \
                patch.object(ACCEPT, 'command') as command, patch('builtins.print') as output:
            ACCEPT.main()
            owner.assert_not_called()
            command.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_debug_whitelist_rejects_sms_calls_data_resets_and_command_injection(self):
        with patch.object(ACCEPT, 'command') as command:
            for value in ('AT+CMGS=1', 'ATD12345;', 'AT+CGACT=1,1', 'AT+CFUN=0',
                          'AT+EFUN=0', 'AT+COPS=2\rAT+CGACT=1,1', 'AT+COPS=1,2,"00101"'):
                with self.assertRaises(ValueError):
                    ACCEPT.debug_command(value)
            command.assert_not_called()
            ACCEPT.debug_command('AT+COPS=2')
            self.assertEqual(command.call_args.args[0], ['mmcli', '--timeout=70', '-m', '0', '--command=AT+COPS=2'])

    def test_unregistered_preflight_never_creates_attempt_or_modifies_service(self):
        owner = MagicMock()
        owner.registered.return_value = False
        with patch.object(ACCEPT, 'owner_tools', return_value=owner), patch.object(ACCEPT, 'guard'), \
                patch.object(ACCEPT, 'command') as command, patch.object(Path, 'mkdir') as mkdir:
            with self.assertRaises(ValueError):
                ACCEPT.run()
            command.assert_not_called()
            mkdir.assert_not_called()

    def test_cleanup_never_removes_an_unrecognized_override(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            evidence = directory / 'evidence'
            evidence.mkdir()
            override = directory / 'override'
            override.write_text('another administrator configuration')
            utility = MagicMock()
            utility.transaction_lock.return_value = nullcontext()
            with patch.object(ACCEPT, 'EVIDENCE', evidence), patch.object(ACCEPT, 'DEBUG', override), \
                    patch.object(ACCEPT, 'load', return_value=utility), patch.object(ACCEPT, 'guard'), \
                    patch.object(ACCEPT, 'owner_tools'), patch.object(ACCEPT, 'command') as command:
                with self.assertRaises(ValueError):
                    ACCEPT.cleanup()
                self.assertEqual(override.read_text(), 'another administrator configuration')
                command.assert_not_called()

    def test_transient_ready_activation_is_observed_without_restarting_again(self):
        owner = MagicMock()
        owner.registered.return_value = True
        with patch.object(ACCEPT, 'guard'), patch.object(ACCEPT.time, 'sleep') as sleep, \
                patch.object(ACCEPT, 'command', side_effect=[subprocess.CalledProcessError(3, ['is-active']), 'active']) as command:
            self.assertIs(ACCEPT.wait_registered(owner), owner.modem.return_value)
            self.assertEqual(sleep.call_count, 1)
            self.assertEqual(command.call_count, 2)
            self.assertTrue(all(call.args[0] == ['systemctl', 'is-active', 'pecm30-radio-ready.service']
                                for call in command.call_args_list))


if __name__ == '__main__':
    unittest.main()
