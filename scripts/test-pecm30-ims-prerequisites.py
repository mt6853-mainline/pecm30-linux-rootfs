#!/usr/bin/env python3
"""Exercise the real read-only IMS diagnostic without touching a modem or a network."""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/pecm30-ims-prerequisites.py'
SPECIFICATION = importlib.util.spec_from_file_location('actual_ims_prerequisites', SCRIPT)
IMS = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(IMS)


class PrerequisiteTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_touch_hardware(self):
        result = subprocess.run(['python', str(SCRIPT)], capture_output=True, text=True, check=True)
        self.assertIn('"hardware_access": false', result.stdout)
        result = subprocess.run(['python', str(SCRIPT), '--execute', '--expect-boot-id=wrong'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'')

    def test_no_activation_or_setters_in_inventory(self):
        self.assertEqual(len(IMS.COMMANDS), 10)
        for command in IMS.COMMANDS:
            self.assertTrue(command == 'AT' or command.endswith('?') or command == 'AT+ECFGGET="user_agent"')
        with self.assertRaises(ValueError), patch.object(IMS.os, 'write') as write:
            IMS.query(1, None, 'AT+EIMS=1', lambda: None)
        write.assert_not_called()

    def test_terminal_belongs_to_complete_exact_echo(self):
        for response in (b'OK\r\n', b'AT+EIMS=1\r\nOK\r\n', b'AT+EMDVER?\r\nO'):
            self.assertIsNone(IMS.owned_terminal(response, 'AT+EMDVER?'))
        self.assertEqual(IMS.owned_terminal(b'OK\r\nAT+EMDVER?\r\n+EMDVER: "IMS over 3gpp",2\r\nOK\r\n', 'AT+EMDVER?'), 'OK')
        self.assertEqual(IMS.owned_terminal(b'AT+CIREP?\r\n+CME ERROR: not supported\r\n', 'AT+CIREP?'), '+CME ERROR: not supported')
        for response in (b'AT\r\nAT\r\nOK\r\n', b'AT\r\nOK\r\nERROR\r\n'):
            with self.assertRaises(ValueError):
                IMS.owned_terminal(response, 'AT')

    def test_feature_readback_never_invents_missing_ims_version(self):
        self.assertEqual(IMS.feature_versions('+EMDVER: "IMS over 3gpp",2\n+EMDVER: ECFGRESET Supported,1\nOK\n'),
                         {'IMS over 3gpp': 2, 'ECFGRESET Supported': 1})
        self.assertEqual(IMS.feature_versions('+EMDVER: "IMS over 3gpp","3"\n+EMDVER: "IMS SUBMARINE","1"\n'),
                         {'IMS over 3gpp': 3, 'IMS SUBMARINE': 1})
        for response in ('OK\n', '+EMDVER: "IMS over 3gpp",-1\n', '+EMDVER: "IMS over 3gpp",2147483648\n',
                         '+EMDVER: "IMS over 3gpp",2,3\n', '+EMDVER: "IMS over 3gpp",2\n+EMDVER: "IMS over 3gpp",2\n'):
            with self.assertRaises(ValueError):
                IMS.feature_versions(response)
        rows = [{'command': command, 'terminal': 'ERROR', 'response': 'ERROR\n'} for command in IMS.COMMANDS]
        self.assertNotIn('ims_over_3gpp_version', IMS.summarize(rows))
        with self.assertRaises(ValueError):
            IMS.summarize(rows[:-1])

    def test_real_transaction_split_echo_and_unsolicited(self):
        class Helper:
            def __init__(self):
                self.chunks = iter([b'OK\r\n', b'AT+EMD', b'VER?\r\n+EMDVER: "IMS over 3gpp",2\r\n', b'OK\r\n'])

            def read_available(self, descriptor, maximum=65536):
                return next(self.chunks)

        with patch.object(IMS.os, 'write', return_value=len(b'AT+EMDVER?\r\n')) as write, \
                patch.object(IMS.select, 'select', return_value=([1], [], [])), patch('builtins.print'):
            row = IMS.query(1, Helper(), 'AT+EMDVER?', lambda: None)
        self.assertEqual(row['terminal'], 'OK')
        self.assertEqual(IMS.feature_versions(row['response']), {'IMS over 3gpp': 2})
        write.assert_called_once_with(1, b'AT+EMDVER?\r\n')

    def test_timeout_short_write_and_health_failure_stop(self):
        class Helper:
            def read_available(self, descriptor, maximum=65536):
                return b''

        with patch.object(IMS.os, 'write', return_value=4) as write, \
                patch.object(IMS.select, 'select', return_value=([], [], [])), patch('builtins.print'):
            with self.assertRaises(TimeoutError):
                IMS.query(1, Helper(), 'AT', lambda: None, clock=iter([0, 1, 12]).__next__)
        write.assert_called_once()
        with patch.object(IMS.os, 'write', return_value=1), self.assertRaises(OSError):
            IMS.query(1, Helper(), 'AT', lambda: None)
        with patch.object(IMS.os, 'write') as write, self.assertRaises(ValueError):
            IMS.query(1, Helper(), 'AT', lambda: (_ for _ in ()).throw(ValueError('exception')))
        write.assert_not_called()

    def test_off_baseline_is_never_an_activation_and_rejections_stop(self):
        for rejected in (None, *IMS.OFF_COMMANDS):
            commands = []

            def exchange(command):
                commands.append(command)
                response = {'AT+CGACT?': '+CGACT: 0,0\n', 'AT+CIREG?': '+CIREG: 0,0,0\n'}.get(command, '')
                return {'command': command, 'terminal': 'ERROR' if command == rejected else 'OK', 'response': response}

            result = IMS.off_baseline(exchange, lambda: False)
            self.assertFalse(result['ims_activation_attempted'])
            self.assertFalse(result['off_completion_observed'])
            self.assertEqual(result['off_configuration_accepted'], rejected is None)
            self.assertNotIn('AT+EIMS=0', commands)
            self.assertNotIn('AT+EIMS=1', commands)
            if rejected:
                self.assertEqual(commands[-1], rejected)
            else:
                self.assertFalse(result['registered'])
                self.assertEqual(commands.count(IMS.OFF_COMMANDS[-1]), 1)

    def test_off_baseline_refuses_existing_registration_or_active_contexts(self):
        IMS.require_inactive('+CGACT: 0,0\n+CGACT: 1,0\n')
        IMS.require_unregistered('+CIREG: 2,0,"0"\n')
        for response in ('OK\n', '+CGACT: 0,1\n', '+CGACT: 0,0\n+CGACT: 0,0\n',
                         '+CGACT: 0,0\n+CGACT: 1,2\n', '+CGACT: 0,0\n+CGACT: 00,0\n'):
            with self.assertRaises(ValueError):
                IMS.require_inactive(response)
        for response in ('OK\n', '+CIREG: 0,1,5\n', '+CIREG: 0,0,0\n+CIREG: 0,0,0\n',
                         '+CIREG: 0,0,0\n+CIREG: invalid\n'):
            with self.assertRaises(ValueError):
                IMS.require_unregistered(response)

    def test_off_completion_requires_full_post_command_event_and_no_contradiction(self):
        observation = IMS.OffCompletion()
        observation.feed(2, b'\r\n+EIMC')
        self.assertFalse(observation.proved())
        observation.feed(5, b'\r\nOK\r\n+CIREG: 0,0,0\r\n')
        self.assertFalse(observation.proved())
        observation.feed(2, b'FLAG: 0\r\n')
        self.assertTrue(observation.proved())
        observation.feed(44, b'\r\n+EIMS: 1\r\n')
        self.assertFalse(observation.proved())
        with self.assertRaises(ValueError):
            IMS.OffCompletion().feed(2, b'x' * 4097)


if __name__ == '__main__':
    unittest.main()
