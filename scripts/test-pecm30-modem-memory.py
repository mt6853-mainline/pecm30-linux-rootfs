#!/usr/bin/env python3
"""Test AP remap inspection and the archived, rejected legacy EMI candidate."""

import copy
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "out/pecm30-modem-memory-gates-20261204"
SPEC = importlib.util.spec_from_file_location(
    "memory_probe", ROOT / "scripts/pecm30-modem-memory-probe.py")
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
FIXTURE = json.loads((ROOT / "artifacts/pecm30-modem-bootstrap-next-20261204/"
                     "live-lk-export-final.json").read_text())
BOOT_ID = FIXTURE["boot_id"]


def sample_words():
    mpu, remap = [0] * 128, [0] * 9
    decoded = FIXTURE["inspection"]["decoded"]
    for region in decoded["mpu_layout"]["regions"]:
        offset = region["id"] * 4
        mpu[offset:offset + 4] = [(int(region["base"], 16) - 0x40000000) >> 16,
                                (int(region["end_exclusive"], 16) - 0x40000001) >> 16,
                                *[int(word, 16) & 0xffffff for word in region["permission_words"]]]
    for ordinal in range(16):
        remap[ordinal // 3] |= ((0xe0000000 + ordinal * 0x2000000) >> 25) << (10 * (ordinal % 3))
    positions = [(5, 20), (6, 0), (6, 10), (6, 20), (7, 0), (7, 10), (7, 20), (8, 0)]
    for index, (word, shift) in enumerate(positions):
        base = (0x8e000000 if index < 4 else 0x88000000) + (index % 4) * 0x2000000
        remap[word] |= (base >> 25) << shift
    return mpu, remap


class MemoryTests(unittest.TestCase):
    def test_archived_helper_and_current_serial(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="host-memory-", dir=OUTPUT) as directory:
            directory = Path(directory)
            source = (ROOT / "artifacts/pecm30-modem-memory-gates-20261204/legacy-attempt/"
                      "mt6853-md-memory.h").read_text()
            (directory / "md-memory.inc").write_text(re.sub(r"^#include .*\n", "", source, flags=re.M))
            live = (ROOT / "scripts/tests/pecm30-modem-memory-live.c").read_text()
            serial = live[live.index("static bool target_serial("):live.index("static int __init")]
            (directory / "memory-serial.inc").write_text(serial)
            binary = directory / "test"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-modem-memory.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_module_fixed_read_only_surface(self):
        source = (ROOT / "scripts/tests/pecm30-modem-memory-live.c").read_text()
        self.assertIn("#define REMAP_BASE 0x10043000", source)
        self.assertIn("#define REMAP_WORDS 9", source)
        self.assertIn("region_intersects(", source)
        self.assertIn("request_mem_region(", source)
        for forbidden in ("writel", "writeb", "writew", "regmap_", "arm_smccc_smc", "ioread32_rep"):
            self.assertNotIn(forbidden, source)
        self.assertEqual(source.count("readl("), 2)
        self.assertNotIn("mt6853_md_mpu_snapshot(", source)
        self.assertNotIn("mt6853-md-memory.h", source)
        self.assertNotIn("mpu_words", source)
        self.assertNotIn("module_param_named", source)

    def test_complete_match_and_all_banks(self):
        result = PROBE.compare_snapshot(*sample_words(), FIXTURE["inspection"]["decoded"])
        self.assertTrue(result["all_lk_mpu_fields_match"])
        self.assertTrue(result["all_remap_slots_match"])
        self.assertEqual(len(result["mpu_regions"]), 32)
        self.assertEqual(len(result["lk_mpu_comparison"]), 11)
        self.assertEqual(len(result["remap_slots"]), 24)
        self.assertEqual(result["remap_slots"][-1]["ap_base"], "0x8e000000")
        for key in ("modem_start_authorized", "mpu_lock_cache_verified",
                    "firmware_freshness_verified", "effective_mpu_priority_verified"):
            self.assertFalse(result[key])

    def test_each_mpu_field_mismatch(self):
        for region in FIXTURE["inspection"]["decoded"]["mpu_layout"]["regions"]:
            for field in range(4):
                mpu, remap = sample_words()
                mpu[4 * region["id"] + field] ^= 1
                result = PROBE.compare_snapshot(mpu, remap, FIXTURE["inspection"]["decoded"])
                self.assertFalse(result["all_lk_mpu_fields_match"])

    def test_each_remap_slot_mismatch(self):
        for ordinal in [*range(16), *range(17, 25)]:
            mpu, remap = sample_words()
            remap[ordinal // 3] ^= 1 << (10 * (ordinal % 3))
            result = PROBE.compare_snapshot(mpu, remap, FIXTURE["inspection"]["decoded"])
            self.assertFalse(result["all_remap_slots_match"])

    def test_reserved_remap_field_not_mistaken_for_bank4(self):
        mpu, remap = sample_words()
        remap[5] |= 0x3ff << 10
        result = PROBE.compare_snapshot(mpu, remap, FIXTURE["inspection"]["decoded"])
        self.assertTrue(result["all_remap_slots_match"])

    def test_raw_upper_bits_retained_not_claimed_as_lock(self):
        mpu, remap = sample_words()
        mpu[10 * 4 + 2] |= 0x80000000
        result = PROBE.compare_snapshot(mpu, remap, FIXTURE["inspection"]["decoded"])
        self.assertTrue(result["all_lk_mpu_fields_match"])
        self.assertTrue(result["mpu_regions"][10]["unexpected_upper_bits"])
        self.assertFalse(result["mpu_lock_cache_verified"])

    def test_word_parser(self):
        path = MagicMock()
        for value in ("1,0x2,4294967295", "01,2,4294967295"):
            path.read_text.return_value = value
            self.assertEqual(PROBE.words(path, 3), [1, 2, 0xffffffff])
        for value in ("", "1,2", "1,2,3,4", "1,-1,3", "1,4294967296,3", "1, 2,3", "1,+2,3"):
            path.read_text.return_value = value
            with self.assertRaises(ValueError):
                PROBE.words(path, 3)

    def test_malformed_snapshot(self):
        mpu, remap = sample_words()
        for changed_mpu, changed_remap in ((mpu[:-1], remap), (mpu, remap[:-1]),
                                          ([-1] * 128, remap), (mpu, [1 << 32] * 9)):
            with self.assertRaises(ValueError):
                PROBE.compare_snapshot(changed_mpu, changed_remap, FIXTURE["inspection"]["decoded"])

    def test_remap_iomem_guards(self):
        PROBE.validate_remap_iomem("40000000-7fffffff : System RAM\n10048000-10048fff : pwm")
        for value in ("", "00000000-00000000 : System RAM", "40000000-3fffffff : System RAM",
                      "40000000-7fffffff : System RAM\n10043000-10043023 : another-owner",
                      "10000000-7fffffff : System RAM"):
            with self.assertRaises(ValueError):
                PROBE.validate_remap_iomem(value)

    def test_wrong_identity_or_boot_never_loads(self):
        with patch.object(PROBE.os, "geteuid", return_value=0), \
                patch.object(PROBE.BOOT, "verify_identity", side_effect=ValueError), \
                patch.object(PROBE.PINS, "verify_tee") as tee, \
                patch.object(PROBE.subprocess, "run") as runner:
            with self.assertRaises(ValueError):
                PROBE.probe(Path("/root/test.ko"), "hash", BOOT_ID)
            tee.assert_not_called()
            runner.assert_not_called()
            for value in (BOOT_ID.upper(), "../../x"):
                with self.assertRaises(ValueError):
                    PROBE.probe(Path("/root/test.ko"), "hash", value)

    def test_untrusted_module_path(self):
        with self.assertRaises(ValueError):
            PROBE.verify_module(Path("relative.ko"), "hash")
        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_uid=1000, st_mode=0o100644)):
            with self.assertRaises(ValueError):
                PROBE.protected_path(Path("/root/module.ko"))

    def test_layout_reservations_and_headers_guard(self):
        header = copy.deepcopy(FIXTURE["header"])
        region = {"reg_matches": True, "no_map": True, "reusable": False, "available": True,
                  "expected_compatible": "known", "compatible": ["known"], "base": "0x8e000000",
                  "size": 0xb00000}
        snapshot = {"header": None, "reservations": {"nc": region}}
        with patch.object(PROBE.LK, "read_header", return_value=b"header"), \
                patch.object(PROBE.BOOT, "parse_header", return_value=header), \
                patch.object(PROBE.BOOT, "inventory", return_value=snapshot), \
                patch.object(Path, "read_text", return_value="iomem"), \
                patch.object(PROBE, "validate_remap_iomem"), \
                patch.object(PROBE.BOOT, "validate_iomem"), \
                patch.object(PROBE.BOOT, "read_tag_memory", return_value=b"tags") as reader, \
                patch.object(PROBE.BOOT, "inspect_bytes", return_value=FIXTURE["inspection"]):
            self.assertEqual(PROBE.read_layout(BOOT_ID)[:2], (b"header", b"tags"))
            for key, value in (("reg_matches", False), ("no_map", False), ("available", False),
                               ("reusable", True), ("compatible", ["wrong"])):
                original = region[key]
                region[key] = value
                reader.reset_mock()
                with self.assertRaises(ValueError):
                    PROBE.read_layout(BOOT_ID)
                reader.assert_not_called()
                region[key] = original
            snapshot["header"] = {**header, "count": 99}
            with self.assertRaisesRegex(ValueError, "disagree"):
                PROBE.read_layout(BOOT_ID)

    def test_one_load_cleanup_replay_and_changed_tags(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for changed, valid, load_error in ((False, True, False), (True, True, False),
                                           (False, False, False), (False, True, True)):
            with self.subTest(changed=changed, valid=valid, load_error=load_error), \
                    tempfile.TemporaryDirectory(prefix="loader-", dir=OUTPUT) as directory:
                directory = Path(directory)
                parameters = directory / "module/parameters"
                parameters.mkdir(parents=True)
                mpu, remap = sample_words()
                for name, content in {"snapshot_valid": "Y" if valid else "N",
                                      "remap_words": ",".join(map(str, remap))}.items():
                    (parameters / name).write_text(content)
                attempts = MagicMock()
                attempts.stat.return_value = SimpleNamespace(st_mode=0o40700)
                marker = directory / "attempt.json"
                attempts.__truediv__.return_value = marker
                header_raw = PROBE.BOOT.HEADER_V2.pack(0xbff70000, 2728, 0, 3, 20, 1, 0, 0, 0, 0)
                layouts = [(header_raw, b"tags", FIXTURE["inspection"]),
                           (header_raw, b"changed" if changed else b"tags", FIXTURE["inspection"])]
                with patch.object(PROBE.os, "geteuid", return_value=0), \
                        patch.object(PROBE.BOOT, "verify_identity"), \
                        patch.object(PROBE, "protected_path"), \
                        patch.object(PROBE.PINS, "verify_tee"), \
                        patch.object(PROBE, "read_layout", side_effect=layouts) as layout_reader, \
                        patch.object(PROBE, "verify_module"), \
                        patch.object(PROBE, "MODULE_SYSFS", directory / "module"), \
                        patch.object(Path, "exists", return_value=False), \
                        patch.object(PROBE, "ATTEMPTS", attempts), \
                        patch.object(PROBE.subprocess, "run") as runner:
                    if load_error:
                        runner.side_effect = subprocess.CalledProcessError(1, "insmod")
                    if changed or not valid or load_error:
                        with self.assertRaises((ValueError, subprocess.SubprocessError)):
                            PROBE.probe(Path("/root/test.ko"), "hash", BOOT_ID)
                    else:
                        result = PROBE.probe(Path("/root/test.ko"), "hash", BOOT_ID)
                        self.assertTrue(result["all_remap_slots_match"])
                        self.assertEqual(result["smc_read_count"], 0)
                        self.assertFalse(result["mpu_registers_read"])
                        self.assertFalse(result["modem_start_authorized"])
                    self.assertEqual(runner.call_count, 1 if load_error else 2)
                    if not load_error:
                        self.assertEqual(runner.call_args_list[-1].args[0], ["rmmod", PROBE.MODULE])
                    runner.reset_mock()
                    layout_reader.side_effect = None
                    layout_reader.return_value = layouts[0]
                    with self.assertRaises(FileExistsError):
                        PROBE.probe(Path("/root/test.ko"), "hash", BOOT_ID)
                    runner.assert_not_called()
                    self.assertEqual(json.loads(marker.read_text())["boot_id"], BOOT_ID)

    def test_all_zero_is_not_proof_of_secure_remap_state(self):
        result = PROBE.compare_remap([0] * 9, FIXTURE["inspection"]["decoded"])
        self.assertTrue(result["ap_read_all_zero"])
        self.assertFalse(result["all_remap_slots_match"])
        self.assertFalse(result["nonsecure_read_validity_verified"])
        self.assertFalse(result["secure_mapping_state_verified"])


if __name__ == "__main__":
    unittest.main()
