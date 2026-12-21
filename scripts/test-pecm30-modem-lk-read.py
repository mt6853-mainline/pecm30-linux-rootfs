#!/usr/bin/env python3
"""Host-only checks for the guarded, binary-pinned LK header reader."""

import importlib.util
import mmap
import os
from pathlib import Path
import struct
import subprocess
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lk_read", ROOT / "scripts/pecm30-modem-lk-read.py")
LK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LK)


class LkReadTests(unittest.TestCase):
    def test_header_address_matches_disassembled_exporter(self):
        self.assertEqual(LK.LK_PAGE + LK.LK_HEADER_OFFSET, 0x4C4599E2 + 4 + 0x179DEA)
        self.assertLessEqual(LK.LK_HEADER_OFFSET + LK.BOOT.HEADER_V2.size, LK.LK_PAGE_SIZE)

    def test_header_is_not_read_from_unreserved_linux_memory(self):
        with patch.object(LK.BOOT, "optional_bytes", return_value=None):
            with self.assertRaisesRegex(ValueError, "explicitly reserved"):
                LK.validate_export_reservation()

    def test_no_map_is_mandatory(self):
        with patch.object(LK.BOOT, "optional_bytes", side_effect=[
                struct.pack(">QQ", LK.LK_PAGE, LK.LK_PAGE_SIZE), None]):
            with self.assertRaisesRegex(ValueError, "no-map"):
                LK.validate_export_reservation()

    def test_wrong_lk_binary_refuses_access(self):
        for raw in (b"wrong binary", bytes(LK.LK_IMAGE_SIZE)):
            with patch.object(LK.BOOT, "read_bounded", return_value=raw):
                with self.assertRaisesRegex(ValueError, "audited binary"):
                    LK.verify_lk_image()

    def test_mapping_requires_all_three_guards(self):
        for guard in ("identity", "reservation", "binary"):
            with patch.object(LK.BOOT, "verify_identity", side_effect=ValueError if guard == "identity" else None), \
                    patch.object(LK, "validate_export_reservation", side_effect=ValueError if guard == "reservation" else None), \
                    patch.object(LK, "verify_lk_image", side_effect=ValueError if guard == "binary" else None), \
                    patch.object(LK.os, "open") as opened:
                with self.subTest(guard=guard), self.assertRaises(ValueError):
                    LK.read_header("known")
                opened.assert_not_called()

    def test_only_the_48_byte_header_is_copied(self):
        page = bytearray(LK.LK_PAGE_SIZE)
        header = bytes(range(48))
        page[LK.LK_HEADER_OFFSET:LK.LK_HEADER_OFFSET + 48] = header
        mapping = MagicMock()
        mapping.__enter__.return_value = page
        with patch.object(LK.BOOT, "verify_identity") as identity, \
                patch.object(LK, "validate_export_reservation"), patch.object(LK, "verify_lk_image"), \
                patch.object(LK.os, "open", return_value=37) as opened, \
                patch.object(LK.os, "close") as closed, \
                patch.object(LK.mmap, "mmap", return_value=mapping) as mapped:
            self.assertEqual(LK.read_header("known"), header)
        opened.assert_called_once_with("/dev/mem", os.O_RDONLY | os.O_SYNC)
        mapped.assert_called_once_with(37, LK.LK_PAGE_SIZE, offset=LK.LK_PAGE, access=mmap.ACCESS_READ)
        self.assertEqual(identity.call_count, 2)
        closed.assert_called_once_with(37)

    def test_mapping_failure_closes_descriptor(self):
        with patch.object(LK.BOOT, "verify_identity"), patch.object(LK, "validate_export_reservation"), \
                patch.object(LK, "verify_lk_image"), patch.object(LK.os, "open", return_value=37), \
                patch.object(LK.os, "close") as closed, \
                patch.object(LK.mmap, "mmap", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                LK.read_header("known")
        closed.assert_called_once_with(37)

    def test_changing_header_is_not_accepted(self):
        mapping = MagicMock()
        memory = mapping.__enter__.return_value
        memory.__getitem__.side_effect = [b"first".ljust(48, b"\0"), b"changed".ljust(48, b"\0")]
        with patch.object(LK.BOOT, "verify_identity"), patch.object(LK, "validate_export_reservation"), \
                patch.object(LK, "verify_lk_image"), patch.object(LK.os, "open", return_value=37), \
                patch.object(LK.os, "close") as closed, patch.object(LK.mmap, "mmap", return_value=mapping):
            with self.assertRaisesRegex(ValueError, "changed during read"):
                LK.read_header("known")
        closed.assert_called_once_with(37)

    def test_reserved_export_page_checks_root_iomem(self):
        LK.BOOT.validate_iomem("4c5d3000-4c5d3fff : reserved", LK.LK_PAGE, LK.LK_PAGE_SIZE)
        with self.assertRaisesRegex(ValueError, "System RAM"):
            LK.BOOT.validate_iomem("40000000-4cdfffff : System RAM", LK.LK_PAGE, LK.LK_PAGE_SIZE)

    @unittest.skipUnless(os.environ.get("PECM30_MODEM_LK_DTB"), "set PECM30_MODEM_LK_DTB to validate diagnostic DTB")
    def test_compiled_export_page_is_no_map_and_header_is_not_invented(self):
        dtb = os.environ["PECM30_MODEM_LK_DTB"]
        node = "/reserved-memory/lk-modem-info@4c5d3000"
        cells = subprocess.check_output(["fdtget", "-t", "x", dtb, node, "reg"], text=True).split()
        self.assertEqual([int(cell, 16) for cell in cells], [0, LK.LK_PAGE, 0, LK.LK_PAGE_SIZE])
        self.assertEqual(subprocess.check_output(["fdtget", dtb, node, "no-map"], text=True).strip(), "")
        properties = subprocess.check_output(["fdtget", "-p", dtb, "/chosen"], text=True).split()
        self.assertNotIn("ccci,modem_info_v2", properties)


if __name__ == "__main__":
    unittest.main()
