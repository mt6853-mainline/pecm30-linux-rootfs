#!/usr/bin/env python3
"""Exercise real IMS response/ownership checks without any modem access."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/pecm30-ims-register-once.py'
SPECIFICATION = importlib.util.spec_from_file_location('ims_register_actual', SCRIPT)
IMS = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(IMS)


class ImsTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_access_hardware(self):
        subprocess.run(['python', str(SCRIPT)], check=True, capture_output=True)
        result = subprocess.run(['python', str(SCRIPT), '--execute', '--expect-boot-id=wrong'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_terminal_must_follow_exact_command_echo(self):
        self.assertIsNone(IMS.owned_terminal(b'\r\nOK\r\n', 'AT+EIMS=0'))
        self.assertIsNone(IMS.owned_terminal(b'AT+EIMS=1\r\nOK\r\n', 'AT+EIMS=0'))
        self.assertIsNone(IMS.owned_terminal(b'AT+EIMS=0\r\nO', 'AT+EIMS=0'))
        self.assertEqual(IMS.owned_terminal(b'OK\r\nAT+EIMS=0\r\nOK\r\n', 'AT+EIMS=0'), 'OK')
        self.assertEqual(IMS.owned_terminal(b'AT+EIMS=0\r\nERROR\r\n', 'AT+EIMS=0'), 'ERROR')

    def test_ims_registered_and_sms_capability_are_separate(self):
        self.assertEqual(IMS.ims_status('+CIREG: 0,0,0\n'), {'registered': False, 'sms_capability_reported': False})
        self.assertEqual(IMS.ims_status('+CIREG: 2,1,1\n'), {'registered': True, 'sms_capability_reported': False})
        self.assertEqual(IMS.ims_status('+CIREG: 2,1,5\n'), {'registered': True, 'sms_capability_reported': True})
        for reply in ('OK', '+CIREG: 0,2,4\n', '+CIREG: 0,1,4\n+CIREG: 0,0\n'):
            with self.assertRaises(ValueError):
                IMS.ims_status(reply)

    def test_only_identified_ims_context_may_activate(self):
        IMS.guard_contexts('+CGDCONT: 0,"IPV4V6","cmnet",""\n', '+CGACT: 0,0\n')
        IMS.guard_contexts('+CGDCONT: 3,"IPV6","ims",""\n', '+CGACT: 3,1\n')
        for definitions in ('+CGDCONT: 0,"IPV4V6","cmnet",""\n', ''):
            with self.assertRaises(ValueError):
                IMS.guard_contexts(definitions, '+CGACT: 0,1\n')
        with self.assertRaises(ValueError):
            IMS.guard_contexts('', 'ERROR\n')

    def test_actual_experiment_disables_ims_after_registration_or_profile_rejection(self):
        class FakeClient:
            synchronized = True

            def __init__(self, reject):
                self.reject = reject
                self.commands = []
                self.statuses = iter([0, 1, 0] if not reject else [0, 0])

            def exchange(self, command):
                self.commands.append(command)
                if self.reject and command == IMS.SMS_ONLY:
                    raise IMS.CommandRejected('profile rejected')
                if command == 'AT+CGDCONT?':
                    return '+CGDCONT: 0,"IPV4V6","cmnet",""\n'
                if command == 'AT+CGACT?':
                    return '+CGACT: 0,0\n'
                if command == 'AT+CIREG?':
                    return f'+CIREG: 0,{next(self.statuses)},4\n'
                return command + '\nOK\n'

        for reject in (False, True):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(IMS, 'BASE', Path(directory)):
                client = FakeClient(reject)
                if reject:
                    with self.assertRaises(IMS.CommandRejected):
                        IMS.experiment(client)
                    self.assertNotIn('AT+EIMS=1', client.commands)
                else:
                    result = IMS.experiment(client)
                    self.assertTrue(result['registered'])
                    self.assertTrue(result['sms_capability_reported'])
                    self.assertEqual(client.commands.count('AT+EIMS=1'), 1)
                self.assertEqual(client.commands.count('AT+EIMS=0'), 2)
                self.assertEqual(client.commands[-2:], [IMS.IMS_OFF_CONFIG, 'AT+CIREG?'])
                self.assertTrue((Path(directory) / 'ims-off-confirmed').exists())

    def test_rejected_disable_baseline_never_configures_or_enables_ims(self):
        class RejectedBaseline:
            synchronized = True

            def __init__(self):
                self.commands = []

            def exchange(self, command):
                self.commands.append(command)
                if command == 'AT+CGDCONT?':
                    return '+CGDCONT: 0,"IPV4V6","cmnet",""\n'
                if command == 'AT+CGACT?':
                    return '+CGACT: 0,0\n'
                if command == 'AT+CIREG?':
                    return '+CIREG: 0,0,0\n'
                if command == 'AT+EIMS=0':
                    raise IMS.CommandRejected('live baseline rejection')
                return command + '\nOK\n'

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(IMS, 'BASE', Path(directory)):
            client = RejectedBaseline()
            with self.assertRaises(IMS.CommandRejected):
                IMS.experiment(client)
            self.assertEqual(client.commands, ['AT', 'AT+CGDCONT?', 'AT+CGACT?', 'AT+CIREG?', 'AT+EIMS=0'])
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
