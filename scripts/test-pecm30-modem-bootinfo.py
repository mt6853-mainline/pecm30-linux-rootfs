#!/usr/bin/env python3
"""Host-only regression tests for PECM30 read-only modem boot metadata."""

import importlib.util
import mmap
import os
from pathlib import Path
import struct
import subprocess
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("modem_bootinfo", ROOT / "scripts/pecm30-modem-bootinfo.py")
MODEM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODEM)
IOMEM = "bff70000-bfffffff : reserved\nc0000000-dfffffff : System RAM\n"


def tags(items=None, version=3, terminal="zero-offset"):
    items = items or [("first", b"abcd"), ("second", b"efgh")]
    tag_format = MODEM.TAG_V1 if version == 1 else MODEM.TAG_V2
    raw = bytearray(4096)
    offset = 0
    for index, (name, payload) in enumerate(items):
        data_offset = offset + tag_format.size
        following = (data_offset + len(payload) + 3) & ~3
        next_offset = following
        if index == len(items) - 1:
            next_offset = {"zero-offset": 0, "region-end": len(raw),
                           "zero-header": following}[terminal]
        tag_format.pack_into(raw, offset, name.encode(), data_offset, len(payload), next_offset)
        raw[data_offset:data_offset + len(payload)] = payload
        offset = following
    return raw


def header(size=4096, count=2, version=3, base=MODEM.TAG_BASE):
    return MODEM.HEADER_V2.pack(base, size, 0, version, count, 1, 0, 0, 0, 0)


def snapshot():
    return {"header": None, "reservations": {"ccci-tag@bff70000": {
        "reg_matches": True, "no_map": True, "reusable": False, "available": True}}}


class BootInfoTests(unittest.TestCase):
    def test_vendor_abi_sizes(self):
        self.assertEqual([item.size for item in (MODEM.HEADER_V1, MODEM.HEADER_V2,
                         MODEM.TAG_V1, MODEM.TAG_V2, MODEM.MODEM_INFO,
                         MODEM.SMEM_LAYOUT, MODEM.BUFFER_LAYOUT)], [16, 48, 28, 76, 24, 40, 16])

    def test_existing_android_header_is_native_little_endian(self):
        raw = (ROOT / "artifacts/pecm30-modem-bootstrap-20261204/android-reference-modem-info-v2.bin").read_bytes()
        result = MODEM.parse_header(raw)
        self.assertEqual((result["base"], result["size"], result["count"], result["version"]),
                         ("0xbff70000", 2728, 20, 3))
        self.assertEqual(result["md_errors"], [0, 0, 0, 0])

    def test_invalid_headers(self):
        for raw in (b"", header()[:-1], header(size=65537), header(size=0),
                    header(count=-1), header(count=100), header(version=4), header(base=0),
                    header(base=(1 << 64) - 1)):
            with self.subTest(raw=raw[:16]), self.assertRaises(ValueError):
                MODEM.parse_header(raw)

    def test_v1_header_and_tags(self):
        result = MODEM.parse_header(MODEM.HEADER_V1.pack(MODEM.TAG_BASE, 4096, 2))
        self.assertEqual(result["version"], 1)
        self.assertEqual(MODEM.parse_tags(tags(version=1), version=1, count=2)["count"], 2)

    def test_supported_terminals_and_inference(self):
        for terminal in ("zero-offset", "region-end", "zero-header"):
            for count in (None, 2):
                with self.subTest(terminal=terminal, count=count):
                    result = MODEM.parse_tags(tags(terminal=terminal), count=count)
                    self.assertEqual((result["count"], result["terminal"]), (2, terminal))

    def test_duplicate_tag_name(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            MODEM.parse_tags(tags([("same", b"aaaa"), ("same", b"bbbb")]))

    def test_bad_name(self):
        for name in (b"A" * 64, b"bad\nname\0", b"\0", b"\xff\0"):
            raw = tags()
            raw[:64] = name.ljust(64, b"\0")
            with self.subTest(name=name), self.assertRaises(ValueError):
                MODEM.parse_tags(raw)

    def test_count_mismatch(self):
        for count in (0, 1, 3, 100):
            with self.subTest(count=count), self.assertRaises(ValueError):
                MODEM.parse_tags(tags(), count=count)

    def test_invalid_payload_and_next_offsets(self):
        for field, value in ((64, 4095), (68, 0xFFFFFFFF), (72, 4097), (72, 81), (72, 4092)):
            raw = tags()
            struct.pack_into("<I", raw, field, value)
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                MODEM.parse_tags(raw)

    def test_cycle(self):
        raw = tags([("one", b"aaaa"), ("two", b"bbbb"), ("three", b"cccc")])
        struct.pack_into("<I", raw, 160 + 72, 80)
        with self.assertRaisesRegex(ValueError, "cycle"):
            MODEM.parse_tags(raw)

    def test_payload_header_overlap(self):
        raw = tags()
        struct.pack_into("<I", raw, 64, 80)
        with self.assertRaisesRegex(ValueError, "payload overlaps"):
            MODEM.parse_tags(raw)

    def test_payload_payload_overlap(self):
        raw = tags()
        struct.pack_into("<I", raw, 80 + 64, 76)
        with self.assertRaisesRegex(ValueError, "overlapping tag payloads"):
            MODEM.parse_tags(raw)

    def test_truncation(self):
        with self.assertRaises(ValueError):
            MODEM.parse_tags(tags()[:150], used_size=4096)

    def test_unknown_payload_is_not_printed(self):
        raw = tags([("unknown", b"private-payload")])
        result = MODEM.inspect_bytes(raw)
        self.assertTrue(result["valid"])
        self.assertNotIn("private-payload", str(result))
        self.assertEqual(result["authority"], "untrusted-v2/v3-inference")
        self.assertFalse(result["freshness_verified"])
        self.assertFalse(result["modem_start_authorized"])

    def test_empty_regions_are_not_valid_metadata(self):
        for raw in (bytes(65536), b"\xff" * 65536):
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_decode_modem_table_and_signed_error(self):
        payload = MODEM.MODEM_INFO.pack(0xE0000000, 0xB8C0000, 0, -2, 16, 1, 0, 0)
        raw = tags([("hdr_count", struct.pack("<I", 1)), ("hdr_tbl_inf", payload)])
        decoded = MODEM.inspect_bytes(raw)["decoded"]
        self.assertEqual(decoded["modems"][0]["error"], -2)

    def test_bad_modem_table(self):
        for count, payload in ((5, bytes(120)), (1, bytes(23)), (2, bytes(48))):
            raw = tags([("hdr_count", struct.pack("<I", count)), ("hdr_tbl_inf", payload)])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_smem_subranges(self):
        payload = MODEM.SMEM_LAYOUT.pack(0x8E000000, 0, 0x300000, 0, 0, 0, 0, 0x300000)
        raw = tags([("smem_layout", payload)])
        self.assertEqual(MODEM.inspect_bytes(raw)["decoded"]["smem_layout"]["ap_md1"]["size"], 0x300000)

    def test_invalid_smem_subranges_and_overflow(self):
        for values in ((0x8E000000, 0, 0x300001, 0, 0, 0, 0, 0x300000),
                       (0x8E000000, 0, 2, 1, 2, 0, 0, 0x300000),
                       ((1 << 64) - 1, 0, 2, 0, 0, 0, 0, 2)):
            raw = tags([("smem_layout", MODEM.SMEM_LAYOUT.pack(*values))])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_malformed_known_layouts(self):
        for name in ("hdr_count", "smem_layout", "ccb_info", "md1_sib_info", "udc_layout"):
            with self.subTest(name=name):
                self.assertFalse(MODEM.inspect_bytes(tags([(name, b"abc")]))["valid"])

    def test_nc_smem_extensions(self):
        payload = MODEM.NC_SMEM.pack(0x800000, 0x800000, 0x10000, 31)
        raw = tags([("nc_smem_info_ext_num", struct.pack("<I", 1)), ("nc_smem_info_ext", payload)])
        self.assertEqual(MODEM.inspect_bytes(raw)["decoded"]["nc_smem_extensions"][0]["id"], 31)

    def test_nc_smem_extensions_reject_bad_size_duplicate_id_and_overflow(self):
        payload = MODEM.NC_SMEM.pack(0, 0, 0x1000, 10)
        for count, regions in ((2, payload), (2, payload * 2),
                               (1, MODEM.NC_SMEM.pack(0xFFFFFFFF, 0, 2, 10))):
            raw = tags([("nc_smem_info_ext_num", struct.pack("<I", count)), ("nc_smem_info_ext", regions)])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_cache_layout(self):
        parent = MODEM.CACHE_SMEM.pack(0x88000000, 0x8000000, 0x5460000, 1)
        region = MODEM.CACHE_SMEM.pack(0x89400000, 0x1400000, 0x4000000, 1)
        raw = tags([("md1_bank4_cache_info", parent), ("md1_bank4_cache_layout", region)])
        self.assertEqual(MODEM.inspect_bytes(raw)["decoded"]["cache_smem"]["count"], 1)

    def test_cache_layout_bounds_and_count(self):
        for count, offset, size in ((2, 0, 1), (1, 0x100, 0x101), (1, 0x201, 0)):
            parent = MODEM.CACHE_SMEM.pack(0x88000000, 0x8000000, 0x200, count)
            region = MODEM.CACHE_SMEM.pack(0x88000000, offset, size, 1)
            raw = tags([("md1_bank4_cache_info", parent), ("md1_bank4_cache_layout", region)])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_retrieved_memory_is_only_described_never_freed(self):
        raw = tags([("retrieve_num", struct.pack("<I", 1)),
                    ("retrieve0", struct.pack("<QQ", 0xEB8C0000, 0xF8C0000))])
        result = MODEM.inspect_bytes(raw)
        self.assertTrue(result["valid"])
        self.assertEqual(result["decoded"]["retrieved_ranges"][0]["base"], "0xeb8c0000")
        self.assertFalse(result["modem_start_authorized"])

    def test_retrieve_missing_and_address_overflow(self):
        for payload in (b"", struct.pack("<QQ", (1 << 64) - 1, 2)):
            raw = tags([("retrieve_num", struct.pack("<I", 1)), ("retrieve0", payload)])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_check_header_magic_and_version(self):
        raw = tags([("md1_chk", b"CHECK_HEADER" + struct.pack("<I", 6))])
        self.assertEqual(MODEM.inspect_bytes(raw)["decoded"]["md1_check_header"]["version"], 6)
        self.assertFalse(MODEM.inspect_bytes(tags([("md1_chk", b"invalid")]))["valid"])

    def test_nc_smem_reservation_must_cover_eleven_not_three_mebibytes(self):
        payload = MODEM.SMEM_LAYOUT.pack(0x8E000000, 0, 0xB00000, 0, 0, 0, 0, 0xB00000)
        inspection = MODEM.inspect_bytes(tags([("smem_layout", payload)]))
        self.assertTrue(MODEM.layout_coverage(inspection)["ap_md1_noncache"]["fully_covered"])
        legacy = {"nc": (0x8E000000, 0x300000, "mediatek,ap_md_nc_smem")}
        coverage = MODEM.layout_coverage(inspection, legacy)["ap_md1_noncache"]
        self.assertFalse(coverage["fully_covered"])
        self.assertEqual(coverage["unreserved_gaps"][0], {
            "base": "0x8e300000", "size": 0x800000, "end_exclusive": "0x8eb00000"})

    def test_lk_mpu_has_two_permission_words_not_the_old_twenty_byte_abi(self):
        payload = MODEM.MPU_LK_PREFIX.pack(0x8E000000, 0x8EAFFFFF, 25, 0x1234, 0x5678)
        raw = tags([("md_mpu_num", struct.pack("<I", 1)), ("md_mpu_inf", payload)])
        layout = MODEM.inspect_bytes(raw)["decoded"]["mpu_layout"]
        self.assertEqual(layout["record_stride"], 24)
        self.assertEqual(layout["regions"][0]["permission_words"], ["0x1234", "0x5678"])
        self.assertFalse(layout["permissions_applied"])
        raw = tags([("md_mpu_num", struct.pack("<I", 1)), ("md_mpu_inf", payload[:20])])
        self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    def test_invalid_lk_mpu_range_id_and_duplicate(self):
        for regions in ([MODEM.MPU_LK_PREFIX.pack(2, 1, 25, 0, 0)],
                        [MODEM.MPU_LK_PREFIX.pack(0, 1, -1, 0, 0)],
                        [MODEM.MPU_LK_PREFIX.pack(0, 1, 25, 0, 0)] * 2):
            raw = tags([("md_mpu_num", struct.pack("<I", len(regions))), ("md_mpu_inf", b"".join(regions))])
            self.assertFalse(MODEM.inspect_bytes(raw)["valid"])

    @unittest.skipUnless((ROOT / "artifacts/pecm30-modem-bootstrap-20261204/ccci-tags-5df380b5.bin").is_file(),
                         "recorded on-device tag fixture not present")
    def test_recorded_tags_need_length_even_when_twenty_tags_are_valid(self):
        raw = (ROOT / "artifacts/pecm30-modem-bootstrap-20261204/ccci-tags-5df380b5.bin").read_bytes()
        header_raw = (ROOT / "artifacts/pecm30-modem-bootstrap-20261204/android-reference-modem-info-v2.bin").read_bytes()
        inspection = MODEM.inspect_bytes(raw, MODEM.parse_header(header_raw))
        self.assertTrue(inspection["valid"])
        self.assertEqual(inspection["count"], 20)
        self.assertEqual(inspection["decoded"]["smem_layout"]["size"], 0xB00000)
        self.assertFalse(inspection["freshness_verified"])
        inferred = MODEM.inspect_bytes(raw)
        self.assertFalse(inferred["valid"])
        self.assertIn("0xaa8 after 20 tags", inferred["error"])

    def test_iomem_reservation(self):
        MODEM.validate_iomem(IOMEM)
        MODEM.validate_iomem("bff70000-bff77fff : reserved\nbff78000-bff7ffff : reserved")

    def test_iomem_rejects_ram_masking_gaps_and_other_owners(self):
        for text in ("", "00000000-00000000 : reserved", "bff70000-bff7fffe : reserved",
                     IOMEM + "bff71000-bff72000 : System RAM", IOMEM.replace("reserved", "driver")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                MODEM.validate_iomem(text)

    def test_access_requires_unchanged_no_map_reservation(self):
        for field, value in (("reg_matches", False), ("no_map", False),
                             ("reusable", True), ("available", False)):
            state = snapshot()
            state["reservations"]["ccci-tag@bff70000"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                MODEM.validate_tag_access(state, IOMEM)

    def test_foreign_header_address_is_not_followed(self):
        state = snapshot()
        state["header"] = MODEM.parse_header(header(base=0xBDBF0000))
        with self.assertRaisesRegex(ValueError, "outside the fixed"):
            MODEM.validate_tag_access(state, IOMEM)

    def test_mapping_is_fixed_read_only_and_identity_checked(self):
        mapping = MagicMock()
        mapping.__enter__.return_value = bytes(MODEM.TAG_SIZE)
        with patch.object(MODEM, "verify_identity") as identity, \
                patch.object(MODEM.Path, "read_text", return_value=IOMEM), \
                patch.object(MODEM.os, "open", return_value=37) as opened, \
                patch.object(MODEM.os, "close") as closed, \
                patch.object(MODEM.mmap, "mmap", return_value=mapping) as mapped:
            self.assertEqual(len(MODEM.read_tag_memory(snapshot(), "known")), MODEM.TAG_SIZE)
        opened.assert_called_once_with("/dev/mem", os.O_RDONLY | os.O_SYNC)
        mapped.assert_called_once_with(37, MODEM.TAG_SIZE, offset=MODEM.TAG_BASE, access=mmap.ACCESS_READ)
        self.assertEqual(identity.call_count, 2)
        closed.assert_called_once_with(37)

    def test_no_mapping_when_identity_or_reservation_fails(self):
        for identity_error in (True, False):
            with patch.object(MODEM, "verify_identity", side_effect=ValueError if identity_error else None), \
                    patch.object(MODEM.Path, "read_text", return_value=""), \
                    patch.object(MODEM.os, "open") as opened:
                with self.assertRaises(ValueError):
                    MODEM.read_tag_memory(snapshot(), "known")
                opened.assert_not_called()

    def test_mapping_failure_closes_descriptor(self):
        with patch.object(MODEM, "verify_identity"), \
                patch.object(MODEM.Path, "read_text", return_value=IOMEM), \
                patch.object(MODEM.os, "open", return_value=37), \
                patch.object(MODEM.os, "close") as closed, \
                patch.object(MODEM.mmap, "mmap", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                MODEM.read_tag_memory(snapshot(), "known")
        closed.assert_called_once_with(37)

    def test_evidence_creation_never_overwrites(self):
        with patch.object(MODEM.os, "open", side_effect=FileExistsError) as opened:
            with self.assertRaises(FileExistsError):
                MODEM.save_private("existing", b"data")
        opened.assert_called_once_with("existing", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

    def identity(self, compatible=b"oppo,pecm30\0mediatek,mt6853\0", serial=MODEM.SERIAL,
                 expected="known"):
        with patch.object(MODEM.Path, "read_bytes", return_value=compatible), \
                patch.object(MODEM.Path, "read_text", side_effect=[
                    f"androidboot.serialno={serial}", "known\n"]):
            return MODEM.verify_identity(expected)

    def test_identity_matches(self):
        self.assertEqual(self.identity(), "known")

    def test_identity_rejects_wrong_board_serial_and_boot(self):
        for arguments in ({"compatible": b"mediatek,mt6853\0"}, {"serial": "another"}, {"expected": "old"}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                self.identity(**arguments)

    def test_offline_cli_never_needs_live_identity(self):
        result = subprocess.run(["python3", str(ROOT / "scripts/pecm30-modem-bootinfo.py"),
                                 "--tags-file", "/dev/null"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('"mode": "offline"', result.stdout)
        self.assertIn('"tag_memory_read": false', result.stdout)

    def test_live_ram_read_requires_explicit_option_and_boot_id(self):
        for arguments in (["--inspect-tags"], ["--save-tags", "unused"],
                          ["--tags-file", "/dev/null", "--inspect-tags"]):
            result = subprocess.run(["python3", str(ROOT / "scripts/pecm30-modem-bootinfo.py"), *arguments],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)

    @unittest.skipUnless(os.environ.get("PECM30_MODEM_DTB"), "set PECM30_MODEM_DTB to validate built DTB")
    def test_built_dtb_keeps_reservations_and_does_not_invent_boot_header(self):
        dtb = os.environ["PECM30_MODEM_DTB"]
        for name, (base, size, compatible) in MODEM.RESERVATIONS.items():
            node = "/reserved-memory/" + name
            cells = subprocess.check_output(["fdtget", "-t", "x", dtb, node, "reg"], text=True).split()
            self.assertEqual([int(cell, 16) for cell in cells], [0, base, 0, size])
            self.assertEqual(subprocess.check_output(["fdtget", dtb, node, "no-map"], text=True).strip(), "")
            if compatible:
                self.assertEqual(subprocess.check_output(
                    ["fdtget", "-t", "s", dtb, node, "compatible"], text=True).strip(), compatible)
        properties = subprocess.check_output(["fdtget", "-p", dtb, "/chosen"], text=True).split()
        self.assertNotIn("ccci,modem_info_v2", properties)
        self.assertNotIn("ccci,modem_info", properties)


if __name__ == "__main__":
    unittest.main()
