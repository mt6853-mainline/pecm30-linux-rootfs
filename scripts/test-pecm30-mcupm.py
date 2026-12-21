#!/usr/bin/env python3
"""Exercise the read-only vendor DVFS SRAM decoder without hardware."""

import importlib.util
import contextlib
import io
import mmap
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("mcupm", ROOT / "scripts/pecm30-mcupm-read.py")
MCU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MCU)


class McupmTests(unittest.TestCase):
    def test_invalid_size_is_rejected(self):
        with self.assertRaises(ValueError):
            MCU.decode_repository(bytes(MCU.SIZE - 4))

    def test_zero_memory_does_not_prove_ownership(self):
        result = MCU.decode_repository(bytes(MCU.SIZE))
        self.assertFalse(result["vendor_header_matches"])
        self.assertIn("unknown", result["ownership"])
        self.assertFalse(result["mmio_writes"])

    def test_matching_guards_do_not_prove_ownership(self):
        memory = bytearray(MCU.SIZE)
        struct.pack_into("<4I", memory, 0, *MCU.GUARDS)
        result = MCU.decode_repository(memory)
        self.assertTrue(result["vendor_header_matches"])
        self.assertIn("unknown", result["ownership"])

    def test_tables_and_fields_follow_vendor_offsets(self):
        memory = bytearray(MCU.SIZE)
        for domain, slot in (("little", 0), ("big", 36), ("cci", 72)):
            for index in range(16):
                struct.pack_into("<I", memory, 0x10 + (slot + index) * 4,
                                 ((96 - index) << 16) | (2000 - index * 25))
                struct.pack_into("<I", memory, 0x10 + (slot + index + 16) * 4,
                                 (1 << 16) | 2)
            result = MCU.decode_repository(memory)
            self.assertEqual(result["tables_raw"][domain][15], {
                "index": 15, "mhz": 1625, "voltage_code": 81, "postdiv": 2, "clkdiv": 1})
        struct.pack_into("<3I", memory, 0x354, 9, 15, 10)
        struct.pack_into("<I", memory, 0x11D8, 0x50415553)
        result = MCU.decode_repository(memory)
        self.assertEqual(result["fields_raw"]["current_opp_indices"], [9, 15, 10])
        self.assertEqual(result["fields_raw"]["vproc_stop"], [0x50415553])
        self.assertIn("unknown", result["ownership"])

    def test_mapping_has_no_write_permission_and_only_copies_repository(self):
        memory = bytes(range(256)) * 32
        mapping = MagicMock()
        mapping.__enter__.return_value = memory
        with patch.object(MCU.os, "open", return_value=29) as opened, \
                patch.object(MCU.os, "close") as closed, \
                patch.object(MCU.mmap, "mmap", return_value=mapping) as mapped:
            self.assertEqual(MCU.read_repository(), memory[0xC00:0x2000])
        opened.assert_called_once_with("/dev/mem", os.O_RDONLY | os.O_SYNC)
        mapped.assert_called_once_with(29, 0x2000, offset=0x11B000, access=mmap.ACCESS_READ)
        closed.assert_called_once_with(29)

    def test_failed_mapping_closes_descriptor(self):
        with patch.object(MCU.os, "open", return_value=29), \
                patch.object(MCU.os, "close") as closed, \
                patch.object(MCU.mmap, "mmap", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                MCU.read_repository()
        closed.assert_called_once_with(29)

    def test_identity_failure_never_reads_mmio(self):
        with patch("sys.argv", ["probe"]), \
                patch.object(MCU.CPU, "verify_identity", side_effect=ValueError("wrong serial")), \
                patch.object(MCU, "read_repository") as reader, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                MCU.main()
        self.assertEqual(result.exception.code, 1)
        reader.assert_not_called()

    def test_invalid_bounds_never_check_identity_or_read_mmio(self):
        for arguments in (("--samples", "0"), ("--samples", "61"),
                          ("--interval", "nan"), ("--interval", "inf"),
                          ("--interval", "0"), ("--interval", "61")):
            with self.subTest(arguments=arguments), patch("sys.argv", ["probe", *arguments]), \
                    patch.object(MCU.CPU, "verify_identity") as identity, \
                    patch.object(MCU, "read_repository") as reader, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result:
                    MCU.main()
                self.assertEqual(result.exception.code, 2)
                identity.assert_not_called()
                reader.assert_not_called()

    def test_every_sample_rechecks_boot_id(self):
        with patch("sys.argv", ["probe", "--samples", "2", "--expect-boot-id", "same"]), \
                patch.object(MCU.CPU, "verify_identity", return_value="same") as identity, \
                patch.object(MCU, "read_repository", return_value=bytes(MCU.SIZE)) as reader, \
                patch.object(MCU.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            MCU.main()
        self.assertEqual(reader.call_count, 2)
        self.assertEqual(identity.call_count, 3)
        for call in identity.call_args_list:
            self.assertEqual(call.args, (MCU.CPU.SERIAL, "same"))


if __name__ == "__main__":
    unittest.main()
