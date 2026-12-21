#!/usr/bin/env python3
"""Test the actual read-only BROM helper without device access."""

from pathlib import Path
import re
import subprocess
import tempfile
import importlib.util
import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "out/pecm30-modem-handover-20261204"
SPEC = importlib.util.spec_from_file_location(
    "brom_probe", ROOT / "scripts/pecm30-modem-brom-probe.py")
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
BOOT_ID = "4d4eea5d-b026-405d-ba83-7df0da5a8083"


def actual_helper():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    source = (ROOT / "linux/drivers/soc/mediatek/mt6853-md-brom.h").read_text()
    with tempfile.TemporaryDirectory(prefix="host-brom-", dir=OUTPUT) as directory:
        directory = Path(directory)
        (directory / "md-brom.inc").write_text(re.sub(r"^#include .*\n", "", source, flags=re.M))
        live = (ROOT / "scripts/tests/pecm30-modem-brom-live.c").read_text()
        start = live.index("static bool target_serial(")
        end = live.index("{", start) + 1
        depth = 1
        while depth:
            depth += (live[end] == "{") - (live[end] == "}")
            end += 1
        (directory / "brom-serial.inc").write_text(live[start:end])
        binary = directory / "test"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        "-I", str(directory), str(ROOT / "scripts/tests/pecm30-modem-brom.c"),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


class ProbeTests(unittest.TestCase):
    def test_real_query_helper(self):
        actual_helper()

    def test_pinned_tee(self):
        raw = (ROOT / "backups/tee1.img").read_bytes()
        with patch.object(PROBE.BOOT, "read_bounded", return_value=raw), \
                patch.object(PROBE, "verify_backup_atf") as backup:
            PROBE.verify_tee()
            backup.assert_called_once()
        for changed in (raw[:-1], b"\0" * len(raw)):
            with patch.object(PROBE.BOOT, "read_bounded", return_value=changed), \
                    self.assertRaises(ValueError):
                PROBE.verify_tee()

    def test_backup_atf_prefix(self):
        raw = (ROOT / "backups/tee1.img").read_bytes()[:PROBE.ATF_CONTAINER_SIZE]
        with patch.object(Path, "open") as opener:
            opener.return_value.__enter__.return_value.read.return_value = raw
            PROBE.verify_backup_atf()
            opener.return_value.__enter__.return_value.read.return_value = raw[:-1]
            with self.assertRaises(ValueError):
                PROBE.verify_backup_atf()

    def test_wrong_identity_never_loads_or_reads_tee(self):
        with patch.object(PROBE.BOOT, "verify_identity", side_effect=ValueError), \
                patch.object(PROBE, "verify_tee") as tee, \
                patch.object(PROBE.subprocess, "run") as runner:
            with self.assertRaises(ValueError):
                PROBE.probe(Path("/root/module.ko"), "hash", BOOT_ID)
            tee.assert_not_called()
            runner.assert_not_called()

    def test_noncanonical_boot_id_refused(self):
        with patch.object(PROBE.BOOT, "verify_identity") as identity:
            for value in ("../../anything", BOOT_ID.upper()):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    PROBE.probe(Path("/root/module.ko"), "hash", value)
            identity.assert_not_called()

    def test_module_path_must_be_trusted(self):
        with self.assertRaises(ValueError):
            PROBE.verify_module(Path("module.ko"), "hash")

    def test_words_strict_length_and_range(self):
        path = MagicMock()
        for value in ("1,1,1,1", "0x1,1,1,1"):
            path.read_text.return_value = value
            self.assertEqual(PROBE.words(path), [1] * 4)
        for value in ("1", "1,1,1,1,1", "-1,1,1,1", "4294967296,1,1,1"):
            path.read_text.return_value = value
            with self.assertRaises(ValueError):
                PROBE.words(path)

    def test_preload_failure_never_loads(self):
        raw = PROBE.BOOT.HEADER_V2.pack(0xbff70000, 2728, 0, 3, 20, 0, 0, 0, 0, 0)
        with patch.object(PROBE.BOOT, "verify_identity"), \
                patch.object(PROBE, "verify_tee"), \
                patch.object(PROBE.LK, "read_header", return_value=raw), \
                patch.object(PROBE.subprocess, "run") as runner:
            with self.assertRaisesRegex(ValueError, "preload"):
                PROBE.probe(Path("/root/module.ko"), "hash", BOOT_ID)
            runner.assert_not_called()

    def test_one_load_cleanup_and_replay_refused(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="probe-model-", dir=OUTPUT) as directory:
            directory = Path(directory)
            parameters = directory / "module/parameters"
            parameters.mkdir(parents=True)
            for name, content in {"snapshot_valid": "Y", "flag_words": "1,1,1,1",
                                  "done_words": "0,1,1,1", "brom_ready": "Y"}.items():
                (parameters / name).write_text(content)
            attempts = MagicMock()
            attempts.lstat.return_value = SimpleNamespace(st_uid=0, st_mode=0o40700)
            marker = directory / "attempt.json"
            attempts.__truediv__.return_value = marker
            raw = PROBE.BOOT.HEADER_V2.pack(0xbff70000, 2728, 0, 3, 20, 1, 0, 0, 0, 0)
            with patch.object(PROBE.BOOT, "verify_identity"), \
                    patch.object(PROBE, "verify_tee"), \
                    patch.object(PROBE.LK, "read_header", return_value=raw), \
                    patch.object(PROBE, "verify_module"), \
                    patch.object(PROBE, "MODULE_SYSFS", directory / "module"), \
                    patch.object(Path, "exists", return_value=False), \
                    patch.object(PROBE, "ATTEMPTS", attempts), \
                    patch.object(PROBE.subprocess, "run") as runner:
                result = PROBE.probe(Path("/root/module.ko"), "hash", BOOT_ID)
                self.assertTrue(result["brom_ready"])
                self.assertFalse(result["modem_start_authorized"])
                self.assertEqual(runner.call_count, 2)
                self.assertEqual(runner.call_args_list[0].args[0],
                                 ["insmod", "/root/module.ko", "inspect=1"])
                self.assertEqual(runner.call_args_list[1].args[0], ["rmmod", PROBE.MODULE])
                runner.reset_mock()
                with self.assertRaises(FileExistsError):
                    PROBE.probe(Path("/root/module.ko"), "hash", BOOT_ID)
                runner.assert_not_called()
                self.assertEqual(json.loads(marker.read_text())["boot_id"], BOOT_ID)


if __name__ == "__main__":
    unittest.main()
