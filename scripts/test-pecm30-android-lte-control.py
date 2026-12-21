#!/usr/bin/env python3
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("pecm30-android-lte-control.sh")
EXPECTED = (
    "GPRS|EDGE|UMTS|CDMA|CDMA - EvDo rev. 0|CDMA - EvDo rev. A|CDMA - 1xRTT|"
    "HSDPA|HSUPA|HSPA|CDMA - EvDo rev. B|LTE|CDMA - eHRPD|HSPA+|GSM|TD_SCDMA|LTE_CA|NR"
)
REJECTION = "cmd: Failure calling service phone: Failed transaction (2147483646)"
FAKE_COMMAND = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import stat
import sys
command = Path(sys.argv[0]).name
arguments = sys.argv[1:]
base = Path(os.environ['CONTROL_TEST_BASE'])
if command == 'id':
    print(os.environ.get('CONTROL_TEST_UID', '0'))
elif command == 'getprop':
    print(os.environ.get('CONTROL_TEST_SERIAL', 'PECM30TEST000001')
          if arguments == ['ro.serialno'] else os.environ.get('CONTROL_TEST_SIM', 'LOADED,ABSENT'))
elif command == 'settings':
    print(os.environ.get('CONTROL_TEST_DATA', 'mobile_data=0\\nmobile_data1=0\\nmobile_data2=0'))
elif command == 'cmd':
    with (base / 'calls.jsonl').open('a') as stream:
        stream.write(json.dumps(arguments) + '\\n')
    if not stat.S_ISFIFO(os.fstat(1).st_mode):
        print('Binder refuses regular output files', file=sys.stderr)
        raise SystemExit(2)
    if arguments == ['phone', 'get-allowed-network-types-for-users', '-s', '0']:
        print((base / 'network.txt').read_text().strip())
    elif arguments[:4] == ['phone', 'set-allowed-network-types-for-users', '-s', '0']:
        mode = os.environ.get('CONTROL_TEST_SET', '')
        if mode == 'failed':
            print('set-allowed-network-types-for-users failed')
        elif mode == 'error':
            print('Binder failed before dispatch')
            raise SystemExit(2)
        else:
            network = 'LTE|LTE_CA' if arguments[4] == '01000001000000000000' else os.environ['CONTROL_TEST_EXPECTED']
            (base / 'network.txt').write_text(network + '\\n')
            print('set-allowed-network-types-for-users completed')
    else:
        raise SystemExit(23)
else:
    raise SystemExit(24)
"""


class AndroidLteControlTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=SCRIPT.parent.parent / "out")
        self.directory = Path(self.temporary.name)
        self.base = self.directory / "device-control"
        self.base.mkdir()
        self.binary = self.directory / "bin"
        self.binary.mkdir()
        for name in ("id", "getprop", "settings", "cmd"):
            executable = self.binary / name
            executable.write_text(FAKE_COMMAND)
            executable.chmod(0o700)
        for name, contents in (("nohup", "#!/bin/sh\nexec /bin/sleep 60\n"),
                               ("sleep", "#!/bin/sh\nexit 0\n")):
            executable = self.binary / name
            executable.write_text(contents)
            executable.chmod(0o700)
        self.script = self.base / "control.sh"
        self.script.write_text(SCRIPT.read_text().replace(
            "base=/data/local/pecm30-lte-control-20261209", f"base={self.base}"))
        (self.base / "network.txt").write_text(EXPECTED + "\n")
        self.environment = dict(os.environ, PATH=f"{self.binary}:{os.environ['PATH']}",
                                CONTROL_TEST_BASE=str(self.base), CONTROL_TEST_EXPECTED=EXPECTED)

    def tearDown(self):
        watchdog_file = self.base / "watchdog.pid"
        if watchdog_file.exists():
            try:
                os.kill(int(watchdog_file.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.temporary.cleanup()

    def invoke(self, argument="", **environment):
        arguments = ["sh", str(self.script)]
        if argument:
            arguments.append(argument)
        return subprocess.run(arguments, env=dict(self.environment, **environment),
                              capture_output=True, text=True, timeout=10)

    def calls(self):
        path = self.base / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def setters(self):
        return [call for call in self.calls() if call[1] == "set-allowed-network-types-for-users"]

    def prepare_restore(self, network=EXPECTED):
        (self.base / "needs-restore").mkdir()
        (self.base / "boot-id").write_text(Path("/proc/sys/kernel/random/boot_id").read_text())
        (self.base / "network.txt").write_text(network + "\n")

    def prepare_rejection(self):
        (self.base / "switch-attempted").mkdir()
        (self.base / "original-types-restored").write_text("verified\n")
        for name in ("lte-command.txt", "getter-redirect-diagnostic.txt"):
            (self.base / name).write_text(REJECTION + "\n")
        (self.base / "getter-pipe-diagnostic.txt").write_text(EXPECTED + "\n")

    def test_default_never_calls_phone(self):
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_nonroot_and_wrong_device_never_call_phone(self):
        for environment in ({"CONTROL_TEST_UID": "2000"}, {"CONTROL_TEST_SERIAL": "unrelated"}):
            with self.subTest(environment=environment):
                self.assertNotEqual(self.invoke("--execute", **environment).returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_unknown_sim_blocks_writes(self):
        self.assertNotEqual(self.invoke("--execute", CONTROL_TEST_SIM="ABSENT,ABSENT").returncode, 0)
        self.assertEqual(self.setters(), [])

    def test_enabled_unknown_or_malformed_data_blocks_writes(self):
        for settings in ("", "mobile_data=1", "mobile_data=0\nmobile_data2=1",
                         "mobile_data=0oops", "mobile_data=0\nmobile_data1=00"):
            with self.subTest(settings=settings):
                self.assertNotEqual(self.invoke("--execute", CONTROL_TEST_DATA=settings).returncode, 0)
                self.assertEqual(self.setters(), [])

    def test_roundtrip_uses_pipe_output_and_complete_original_mask(self):
        result = self.invoke("--execute")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.base / "needs-restore").is_dir())
        self.assertEqual((self.base / "network.txt").read_text().strip(), "LTE|LTE_CA")
        result = self.invoke("--restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.base / "needs-restore").exists())
        self.assertEqual((self.base / "network.txt").read_text().strip(), EXPECTED)
        self.assertEqual([call[-1] for call in self.setters()],
                         ["01000001000000000000", "11011111101111111111"])

    def test_normal_execute_never_repeats_attempt(self):
        (self.base / "switch-attempted").mkdir()
        self.assertNotEqual(self.invoke("--execute").returncode, 0)
        self.assertEqual(self.setters(), [])

    def test_zero_exit_failed_setter_is_not_success(self):
        result = self.invoke("--execute", CONTROL_TEST_SET="failed")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.base / "lte-selection-requested").exists())
        self.assertFalse((self.base / "needs-restore").exists())
        self.assertEqual((self.base / "restored-types.txt").read_text().strip(), EXPECTED)

    def test_failed_setter_restores_without_another_write_when_unchanged(self):
        self.assertNotEqual(self.invoke("--execute", CONTROL_TEST_SET="error").returncode, 0)
        self.assertEqual(len(self.setters()), 1)
        self.assertFalse((self.base / "needs-restore").exists())

    def test_restore_unchanged_state_only_reads(self):
        self.prepare_restore()
        result = self.invoke("--restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.setters(), [])
        self.assertFalse((self.base / "needs-restore").exists())

    def test_restore_rejects_different_boot(self):
        self.prepare_restore("LTE|LTE_CA")
        (self.base / "boot-id").write_text("unrelated\n")
        self.assertNotEqual(self.invoke("--restore").returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertTrue((self.base / "needs-restore").exists())

    def test_failed_restore_preserves_dirty_marker(self):
        self.prepare_restore("LTE|LTE_CA")
        self.assertNotEqual(self.invoke("--restore", CONTROL_TEST_SET="failed").returncode, 0)
        self.assertTrue((self.base / "needs-restore").exists())
        self.assertFalse((self.base / "original-types-restored").exists())

    def test_resume_requires_exact_readonly_binder_evidence(self):
        self.prepare_rejection()
        (self.base / "getter-pipe-diagnostic.txt").write_text("LTE\n")
        self.assertNotEqual(self.invoke("--resume-binder-rejection").returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_resume_preserves_old_evidence_and_only_runs_once(self):
        self.prepare_rejection()
        result = self.invoke("--resume-binder-rejection")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.base / "lte-command.txt").read_text().strip(), REJECTION)
        self.assertTrue((self.base / "binder-fd-retry-attempted").is_dir())
        self.assertTrue((self.base / "lte-selection-requested-fd-safe").exists())
        self.assertEqual(self.invoke("--restore").returncode, 0)
        self.assertNotEqual(self.invoke("--resume-binder-rejection").returncode, 0)
        self.assertEqual(len(self.setters()), 2)

    def test_resume_does_not_allow_retry_after_a_modem_response(self):
        self.prepare_rejection()
        (self.base / "lte-types.txt").write_text(EXPECTED + "\n")
        self.assertNotEqual(self.invoke("--resume-binder-rejection").returncode, 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
