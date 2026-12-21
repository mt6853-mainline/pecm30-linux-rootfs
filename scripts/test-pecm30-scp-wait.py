#!/usr/bin/env python3

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("scp_wait", ROOT / "scripts/pecm30-scp-wait.py")
WAIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WAIT)


class ScpWaitTests(unittest.TestCase):
    def test_pending_is_not_success_and_late_reply_is_accepted(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as temporary:
            directory = Path(temporary)
            status = {"async_shm": "Y", "shm_init_pending": "Y", "shm_init_ok": "N",
                      "shm_init_error": "-115", "shm_tx_consumed": "Y", "shm_init_elapsed_ms": "20",
                      "ccism_hs2_seen": "Y", "md_exceptions": "0"}
            for name, value in status.items():
                (directory / name).write_text(value)
            clock = [0]

            def advance(delay):
                clock[0] += delay
                if clock[0] == 3:
                    for name, value in (("shm_init_ok", "Y"), ("shm_init_error", "0"),
                                        ("shm_init_elapsed_ms", "3000"), ("shm_init_pending", "N")):
                        (directory / name).write_text(value)

            result = WAIT.wait_ready(directory / "evidence.jsonl", directory, directory,
                                     now=lambda: clock[0], sleep=advance)
            self.assertEqual(clock[0], 3)
            self.assertEqual(result["shm_init_pending"], "N")
            self.assertEqual(len((directory / "evidence.jsonl").read_text().splitlines()), 4)

    def test_failures_stop_without_writes(self):
        for changed in ({"shm_init_error": "-110"}, {"shm_init_ok": "N"},
                        {"shm_tx_consumed": "N"}, {"async_shm": "N"},
                        {"md_exceptions": "1"}, {"ccism_hs2_seen": "N"},
                        {"shm_init_elapsed_ms": "600000"}):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory(dir=ROOT / "out") as temporary:
                directory = Path(temporary)
                status = {"async_shm": "Y", "shm_init_pending": "N", "shm_init_ok": "Y",
                          "shm_init_error": "0", "shm_tx_consumed": "Y", "shm_init_elapsed_ms": "1000",
                          "ccism_hs2_seen": "Y", "md_exceptions": "0"} | changed
                for name, value in status.items():
                    (directory / name).write_text(value)
                with self.assertRaises(ValueError):
                    WAIT.wait_ready(directory / "evidence.jsonl", directory, directory)
                self.assertEqual({name: (directory / name).read_text() for name in status}, status)

    def test_userspace_timeout_preserves_evidence_and_requests_caller_cancel(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as temporary:
            directory = Path(temporary)
            for name, value in {"async_shm": "Y", "shm_init_pending": "Y", "shm_init_ok": "N",
                                "shm_init_error": "-115", "shm_tx_consumed": "Y", "shm_init_elapsed_ms": "1",
                                "ccism_hs2_seen": "Y", "md_exceptions": "0"}.items():
                (directory / name).write_text(value)
            with self.assertRaises(TimeoutError):
                WAIT.wait_ready(directory / "evidence.jsonl", directory, directory, timeout=0)
            self.assertTrue((directory / "evidence.jsonl").read_text())
            self.assertEqual((directory / "shm_init_pending").read_text(), "Y")

    def test_real_shell_gate_blocks_ccism_done_until_receiver_success(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        gate = source[source.index("set -- probe=0 send=1"):source.index('python3 - "$evidence_dir/at.log"')]
        for okay in (False, True):
            with self.subTest(okay=okay), tempfile.TemporaryDirectory(dir=ROOT / "out") as temporary:
                directory = Path(temporary).resolve()
                (directory / "ccism_done").write_text("0\n")
                for name, value in {"async_shm": "Y", "shm_init_pending": "N", "shm_init_ok": "Y" if okay else "N",
                                    "shm_init_error": "0" if okay else "-71", "shm_tx_consumed": "Y",
                                    "shm_init_elapsed_ms": "100", "md_state_ok": "Y",
                                    "ccism_hs2_seen": "Y", "md_exceptions": "0"}.items():
                    (directory / name).write_text(value)
                helper = WAIT.__file__
                launcher = ("import importlib.util, sys\nfrom pathlib import Path\n"
                            f"spec=importlib.util.spec_from_file_location('wait', {str(helper)!r})\n"
                            "module=importlib.util.module_from_spec(spec)\nspec.loader.exec_module(module)\n"
                            f"if '--snapshot-only' not in sys.argv: module.wait_ready(Path({str(directory / 'shm.jsonl')!r}), "
                            f"Path({str(directory)!r}), Path({str(directory)!r}))\n")
                (directory / "pecm30-scp-wait.py").write_text(launcher)
                preamble = (f"set -eu\nparameters='{directory}'\nevidence_dir='{directory}'\n"
                            f"scp_assets='{directory}'\nverified_probe=verified\nprobe_module=verified\n"
                            "insmod() { :; }\nrmmod() { :; }\n")
                local_gate = gate.replace("/sys/module/pecm30_scp_probe/parameters", str(directory))
                result = subprocess.run(["sh", "-c", preamble + local_gate], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, okay, result.stderr)
                self.assertEqual((directory / "ccism_done").read_text().strip(), "1" if okay else "0")

    def test_readonly_ccism_snapshot_is_fixed_size_and_immutable(self):
        identity = ('69721769-246d-4ecb-8d2c-bf32c952054c',
                    {'ccism_hs2_seen': 'Y', 'md_exceptions': '0', 'ccism_done': '0'})
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(WAIT, 'snapshot_identity', return_value=identity), \
                patch.object(WAIT, 'protected_evidence'):
            path = Path(directory) / 'before-md-notify.json'
            reader = MagicMock(return_value=b'\0' * 0x8000)
            result = WAIT.snapshot_ccism(path, reader=reader)
            self.assertEqual(result['nonzero'], 0)
            self.assertEqual(result['MD']['ccism_done'], '0')
            self.assertFalse(result['MMIO_written'])
            self.assertFalse(result['IPC_sent'])
            self.assertEqual(json.loads(path.read_text()), result)
            self.assertEqual(len(path.with_suffix('.bin').read_bytes()), 0x8000)
            with self.assertRaises(FileExistsError):
                WAIT.snapshot_ccism(path, reader=reader)
            reader.assert_called_once()

    def test_snapshot_refuses_identity_change_or_short_read_without_evidence(self):
        identity = ('69721769-246d-4ecb-8d2c-bf32c952054c',
                    {'ccism_hs2_seen': 'Y', 'md_exceptions': '0', 'ccism_done': '0'})
        for payload, after in ((b'short', identity), (b'\0' * 0x8000, ('changed', {}))):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(WAIT, 'snapshot_identity', side_effect=[identity, after]), \
                    patch.object(WAIT, 'protected_evidence'):
                path = Path(directory) / 'before-md-notify.json'
                with self.assertRaises(ValueError):
                    WAIT.snapshot_ccism(path, reader=lambda: payload)
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_snapshot_memory_mapping_is_readonly_and_exact(self):
        region = MagicMock()
        region.__enter__.return_value.__getitem__.return_value = b'\0' * 0x8000
        with patch.object(WAIT.os, 'open', return_value=81) as opened, \
                patch.object(WAIT.os, 'close') as closed, \
                patch.object(WAIT.mmap, 'mmap', return_value=region) as mapping:
            self.assertEqual(len(WAIT.read_ccism()), 0x8000)
            opened.assert_called_once_with('/dev/mem', WAIT.os.O_RDONLY | WAIT.os.O_SYNC)
            mapping.assert_called_once_with(81, 0x8000, offset=0x8e0bd000, access=WAIT.mmap.ACCESS_READ)
            closed.assert_called_once_with(81)

    def test_real_runtime_exit_and_signal_drain_owned_receiver(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        cleanup = source[source.index("finish_runtime()"):
                         source.index('if [ -d /sys/module/pecm30_md_loader ]; then')]
        for ending, expected in (("exit 71", 71), ("kill -TERM $$", 143), ("kill -HUP $$", 129)):
            with self.subTest(ending=ending), tempfile.TemporaryDirectory(dir=ROOT / "out") as temporary:
                directory = Path(temporary).resolve()
                for name in WAIT.FIELDS:
                    (directory / name).write_text("Y" if name == "shm_init_pending" else "0")
                preamble = (f'set -eu\nevidence_dir="{directory}"\nprobe_parameters="{directory}"\n'
                            'shm_owned=1\nrmmod() { printf drained > "$evidence_dir/drained"; }\n'
                            'dmesg() { printf kernel-log; }\n')
                result = subprocess.run(["sh", "-c", preamble + cleanup + ending], capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual((directory / "drained").read_text(), "drained")
                self.assertIn("shm_init_pending=Y", (directory / "shm-before-cancel.txt").read_text())
                self.assertTrue((directory / "shm-cancelled.txt").exists())


if __name__ == "__main__":
    unittest.main()
