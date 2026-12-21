#!/usr/bin/env python3
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("collect-pecm30-android-radio.sh")
SERIAL = "PECM30TEST000001"
FAKE_ADB = """#!/usr/bin/env python3
import json
import os
import sys
arguments = sys.argv[1:]
with open(os.environ['ADB_TEST_LOG'], 'a') as stream:
    stream.write(json.dumps(arguments) + '\\n')
if arguments[:2] != ['-s', 'PECM30TEST000001']:
    raise SystemExit(19)
command = arguments[2:]
mode = os.environ.get('ADB_TEST_MODE', '')
if command == ['get-serialno']:
    print('unrelated' if mode == 'serial' else 'PECM30TEST000001')
elif command == ['shell', 'getprop', 'ro.serialno']:
    print('unrelated' if mode == 'property' else 'PECM30TEST000001')
elif command == ['shell', 'settings', 'list', 'global']:
    print({'enabled': 'mobile_data=1', 'secondary': 'mobile_data=0\\nmobile_data2=1',
           'malformed': 'mobile_data=0oops', 'empty': 'mobile_data=',
           'malformed_secondary': 'mobile_data=0\\nmobile_data2=00',
           'missing': 'unrelated=0'}.get(mode, 'mobile_data=0\\nmobile_data2=0'))
elif command in (['shell', 'date', '-u'], ['shell', 'getprop'],
                 ['shell', 'dumpsys', 'telephony.registry'], ['shell', 'dumpsys', 'phone']):
    print('read-only snapshot')
elif command == ['shell', 'logcat', '-b', 'radio', '-d', '-v', 'threadtime']:
    if mode == 'logcat_failed':
        raise SystemExit(24)
    if mode == 'ims':
        print('AT+EIMS=1\\nAT+EIMSCFG=0,0,0,0,1,1\\nAT+CIREG=2\\nAT+EMULTIIMS?\\nAT+C5GUSMS?\\nAT+CNMI=1,2,2,1,1')
    else:
        print('no AT trace' if mode == 'no_at_trace' else 'AT+ERAT=3,0\\nAT+ECNCFG=0,0,,0')
else:
    raise SystemExit(23)
"""


class AndroidRadioTests(unittest.TestCase):
    def invoke(self, directory, mode="", execute=True, existing=False):
        directory = Path(directory)
        executable = directory / "adb"
        executable.write_text(FAKE_ADB)
        executable.chmod(0o700)
        output = directory / "evidence"
        if existing:
            output.mkdir()
            (output / "untouched").write_text("existing evidence")
        log = directory / "calls.jsonl"
        environment = dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}",
                           ADB_TEST_LOG=str(log), ADB_TEST_MODE=mode)
        command = ["bash", str(SCRIPT)]
        if execute:
            command += ["--execute", str(output)]
        result = subprocess.run(command, env=environment, capture_output=True, text=True)
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, output, calls

    def test_default_is_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, execute=False)
            self.assertEqual(result.returncode, 0)
            self.assertIn("Dry-run", result.stdout)
            self.assertEqual(calls, [])
            self.assertFalse(output.exists())

    def test_mismatched_adb_serial_stops_before_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, "serial")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [["-s", SERIAL, "get-serialno"]])
            self.assertFalse(output.exists())

    def test_mismatched_android_property_stops_before_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, "property")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(calls), 2)
            self.assertFalse(output.exists())

    def test_any_enabled_or_unknown_mobile_data_blocks_collection(self):
        for mode in ("enabled", "secondary", "missing", "malformed", "empty",
                     "malformed_secondary"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                result, output, calls = self.invoke(directory, mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(calls), 3)
                self.assertFalse(output.exists())

    def test_existing_output_is_not_overwritten_or_probed(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, existing=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [])
            self.assertEqual((output / "untouched").read_text(), "existing evidence")

    def test_failed_radio_read_never_marks_partial_evidence_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, "logcat_failed")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(calls), 8)
            self.assertFalse((output / "SHA256SUMS").exists())
            self.assertNotIn("Collected", result.stdout)

    def test_missing_at_trace_preserves_full_read_only_log(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory, "no_at_trace")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), 8)
            self.assertEqual((output / "original-at-lines.txt").read_text(), "")
            self.assertEqual((output / "radio.log").read_text(), "no AT trace\n")

    def test_success_only_uses_target_read_commands_and_private_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            result, output, calls = self.invoke(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), 8)
            self.assertTrue(all(command[:2] == ["-s", SERIAL] for command in calls))
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
            self.assertTrue(all(not path.stat().st_mode & 0o077 for path in output.iterdir()))
            self.assertEqual((output / "original-at-lines.txt").read_text(),
                             "AT+ERAT=3,0\nAT+ECNCFG=0,0,,0\n")
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=output,
                           capture_output=True, check=True)

    def test_ims_initialization_trace_is_preserved_without_sending_commands(self):
        with tempfile.TemporaryDirectory(dir=SCRIPT.parent.parent / 'out') as directory:
            result, output, calls = self.invoke(directory, 'ims')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(calls), 8)
            self.assertTrue(all(not any('AT+' in word for word in command) for command in calls))
            self.assertEqual((output / 'original-at-lines.txt').read_text(), (output / 'radio.log').read_text())
            self.assertIn('AT+EIMSCFG=', (output / 'original-at-lines.txt').read_text())


if __name__ == "__main__":
    unittest.main()
