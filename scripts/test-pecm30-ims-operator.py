#!/usr/bin/env python3
"""Check the one-shot framing observer defaults and refusal boundaries without target access."""

import importlib.util
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'scripts/pecm30-ims-framing-probe.py'
SPECIFICATION = importlib.util.spec_from_file_location('ims_framing_probe', PATH)
PROBE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PROBE)


class OperatorTests(unittest.TestCase):
    def test_default_does_not_access_the_phone(self):
        result = subprocess.run(['python3', str(PATH)], text=True, capture_output=True, check=True)
        plan = json.loads(result.stdout)
        self.assertFalse(plan['hardware_access'])
        self.assertFalse(plan['IMS_configuration'])
        self.assertFalse(plan['lease_changes'])
        self.assertFalse(plan['data'])
        self.assertEqual(plan['query'], 'AT+EMDVER?')

    def test_missing_process_identity_cannot_execute(self):
        result = subprocess.run(['python3', str(PATH), '--execute'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('explicit original PID and starttime', result.stderr)

    def test_wrong_host_and_boot_fail_before_any_command_or_write(self):
        with patch.object(PROBE.os, 'geteuid', return_value=1000), patch.object(PROBE, 'command') as command:
            with self.assertRaises(ValueError):
                PROBE.identity(106065, 2394951)
            command.assert_not_called()
        with patch.object(PROBE.os, 'geteuid', return_value=0), \
                patch.object(PROBE.os, 'uname', return_value=SimpleNamespace(machine='aarch64')), \
                patch.object(PROBE.Path, 'read_text', return_value='another-boot'), \
                patch.object(PROBE, 'command') as command, patch.object(PROBE.os, 'write') as write:
            with self.assertRaisesRegex(ValueError, 'boot identity changed'):
                PROBE.identity(106065, 2394951)
            command.assert_not_called()
            write.assert_not_called()

    def test_observers_have_no_configuration_or_lease_cleanup_backdoor(self):
        source = PATH.read_text()
        self.assertEqual(source.count('os.write('), 1)
        self.assertIn("query = b'AT+EMDVER?\\r'", source)
        self.assertNotIn('os.open(', source)
        for forbidden in ('unlink(', 'write_text(', 'write_bytes(', 'EPVSSET', 'EIMSCFG=', 'EIMSPDN=', 'CGACT='):
            self.assertNotIn(forbidden, source)
        snapshot = (ROOT / 'scripts/pecm30-gsm-snapshot.c').read_text()
        self.assertIn('if (!execute)\n\t\treturn 0;', snapshot)
        for forbidden in ('writel(', 'writeb(', 'regmap_write(', 'arm_smccc', 'gsm_command(', 'tty_write('):
            self.assertNotIn(forbidden, snapshot)


if __name__ == '__main__':
    unittest.main()
