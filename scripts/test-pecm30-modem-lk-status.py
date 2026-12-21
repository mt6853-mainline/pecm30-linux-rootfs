#!/usr/bin/env python3
"""Offline checks of the LK-stage release evidence gate."""

from pathlib import Path
import importlib.util
import struct
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "stage_status", ROOT / "scripts/pecm30-modem-lk-stage-status.py")
STATUS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STATUS)


def snapshot(magic=STATUS.STATUS_MAGIC, version=1, flags=0x3ff, result=0, load_md=0):
    return struct.pack("<8I", magic, version, flags, result, load_md, 0, 0, 0)


class StageStatusTests(unittest.TestCase):
    def test_completed_original_and_extended_stage(self):
        for flags in (0x1f, 0x3ff):
            self.assertIsNone(STATUS.validate_release(snapshot(flags=flags)))

    def test_every_missing_phase_rejected(self):
        for bit in range(5):
            with self.assertRaises(ValueError):
                STATUS.validate_release(snapshot(flags=0x3ff & ~(1 << bit)))

    def test_skip_modes_rejected(self):
        for flags, load_md in ((3, 1), (0x3ef, 0), (0x3ff, 1)):
            with self.assertRaises(ValueError):
                STATUS.validate_release(snapshot(flags=flags, load_md=load_md))

    def test_smc_error_rejected(self):
        for result in (1, 0xfffffff2, 0xffffffff):
            with self.assertRaises(ValueError):
                STATUS.validate_release(snapshot(result=result))

    def test_bad_header_and_unknown_flags_rejected(self):
        for raw in (snapshot(magic=0), snapshot(version=0), snapshot(version=2),
                    snapshot(flags=0x7ff), snapshot()[:-1], snapshot() + b"\0"):
            with self.assertRaises(ValueError):
                STATUS.validate_release(raw)

    def test_rejection_precedes_success_output(self):
        with patch.object(STATUS.BOOT, "verify_identity", return_value="boot"), \
                patch.object(STATUS, "read_status", return_value=snapshot(flags=3, load_md=1)), \
                patch("builtins.print") as output, \
                patch("sys.argv", ["status", "--expect-boot-id", "boot", "--require-release"]):
            with self.assertRaises(SystemExit) as error:
                STATUS.main()
            self.assertEqual(error.exception.code, 1)
            output.assert_not_called()

    def test_wrong_identity_never_reads_status(self):
        with patch.object(STATUS.BOOT, "verify_identity", side_effect=ValueError("serial mismatch")), \
                patch.object(STATUS, "read_status") as reader, \
                patch("sys.argv", ["status", "--expect-boot-id", "boot", "--require-release"]):
            with self.assertRaises(SystemExit):
                STATUS.main()
            reader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
