#!/usr/bin/env python3
"""Check the probe's non-executing entry and bounded read-only command inventory."""

from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/pecm30-nr-sms-probe.sh'


class ProbeTests(unittest.TestCase):
    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(SCRIPT)], check=True)

    def test_default_only_prints_readonly_plan(self):
        result = subprocess.run(['bash', str(SCRIPT)], text=True, capture_output=True, check=True)
        commands = result.stdout.splitlines()[1:]
        self.assertEqual(commands, ['AT', 'AT+C5GUSMS=?', 'AT+C5GUSMS?', 'AT+C5GSMS?', 'AT+CIREG?',
                                    'AT+CSMS?', 'AT+CNMI?', 'AT+CPMS?', 'AT+CREG?', 'AT+CGREG?',
                                    'AT+CEREG?', 'AT+CGATT?', 'AT+CEER'])

    def test_wrong_boot_is_rejected_before_hardware_or_services(self):
        for action in ('--execute', '--restore', '--request-nas', '--restore-request', '--read-after-request', '--restore-after', '--read-ims', '--restore-ims', '--ims-register', '--restore-registration', '--read-ims-prerequisites', '--restore-prerequisites', '--ims-off-baseline', '--restore-off-baseline'):
            result = subprocess.run(['bash', str(SCRIPT), action, 'wrong-boot'], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
            self.assertEqual(result.stderr, b'')

    def test_nas_request_is_single_explicit_trigger_without_changing_report_mode(self):
        source = SCRIPT.read_text()
        self.assertEqual(source.count('AT+C5GUSMS=0,0'), 1)
        self.assertIn("if [[ $1 == --request-nas ]]; then\n    queries+=('AT+C5GUSMS=0,0'", source)
        setters = [command for command in re.findall(r"'(AT[^']*)'", source)
                   if '=' in command and not command.endswith('=?')]
        self.assertEqual(setters, ['AT+C5GUSMS=0,0'])

    def test_restore_in_conditional_refuses_unknown_or_changed_masks(self):
        function = SCRIPT.read_text().split('restore() {', 1)[1].split('\n}\n', 1)[0]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            (base / 'probe-started').touch()
            mask = base / 'mask'
            mask.symlink_to('/dev/null')
            (base / 'mask-identity').write_text('wrong-owner\n')
            shell = f'''base={shlex.quote(directory)}
mask="$base/mask"
systemctl() {{ printf 'unexpected systemctl\n'; }}
mmcli() {{ printf 'unexpected mmcli\n'; }}
restore() {{{function}
}}
if restore; then exit 23; fi
'''
            result = subprocess.run(['bash', '-c', shell], text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout, '')
            self.assertTrue(mask.is_symlink())
            self.assertFalse((base / 'restored').exists())

    def test_prerequisites_worker_is_bounded_and_hash_pinned(self):
        import hashlib

        source = SCRIPT.read_text()
        helper = ROOT / 'scripts/pecm30-ims-prerequisites.py'
        self.assertIn(hashlib.sha256(helper.read_bytes()).hexdigest(), source)
        self.assertIn('timeout --signal=TERM --kill-after=5s 110s python "$ims_helper"', source)
        self.assertIn('base=/var/lib/pecm30-ims-registration-20261211/read-v1', source)


if __name__ == '__main__':
    unittest.main()
