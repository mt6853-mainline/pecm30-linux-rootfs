#!/usr/bin/env python3
"""One-shot, binary-pinned read-only PECM30 AP remap snapshot without SMC."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import uuid


SPEC = importlib.util.spec_from_file_location(
    "brom_pins", Path(__file__).with_name("pecm30-modem-brom-probe.py"))
PINS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PINS)
LK = PINS.LK
BOOT = LK.BOOT
MODULE = "pecm30_modem_memory_live"
MODULE_SYSFS = Path("/sys/module") / MODULE
ATTEMPTS = Path("/var/lib/pecm30-modem-diagnostics")
REMAP_BASE = 0x10043000
REMAP_SIZE = 36
SLOT_SIZE = 0x2000000
MPU_IDS = {10, 16, 15, 14, 22, 13, 11, 12, 25, 8, 24}


def protected_path(path):
    if not path.is_absolute():
        raise ValueError("trusted path must be absolute")
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid != 0 or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError("path and parents must be root-owned, non-symlink and protected")


def verify_module(module, expected_hash):
    protected_path(module)
    metadata = module.stat()
    if not stat.S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= 2 * 1024 * 1024:
        raise ValueError("unexpected module file")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise ValueError("expected module SHA256 must be lowercase hex")
    if hashlib.sha256(module.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("module SHA256 mismatch")
    name = subprocess.check_output(["modinfo", "-F", "name", str(module)], text=True).strip()
    vermagic = subprocess.check_output(["modinfo", "-F", "vermagic", str(module)], text=True).split()
    if name.replace("-", "_") != MODULE or not vermagic or vermagic[0] != os.uname().release:
        raise ValueError("unexpected module name or kernel release")


def words(path, count):
    raw = path.read_text().strip().split(",")
    if len(raw) != count or any(not re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", item) for item in raw):
        raise ValueError("invalid snapshot word syntax or length")
    result = [int(item, 16 if item.startswith("0x") else 10) for item in raw]
    if any(value > 0xffffffff for value in result):
        raise ValueError("snapshot word outside u32 range")
    return result


def validate_remap_iomem(text):
    visible_ram = False
    for line in text.splitlines():
        match = re.fullmatch(r"\s*([0-9a-fA-F]+)-([0-9a-fA-F]+)\s*:\s*(.*?)\s*", line)
        if match is None:
            continue
        first, last = int(match[1], 16), int(match[2], 16)
        if last < first:
            raise ValueError("invalid iomem interval")
        if match[3] == "System RAM" and first >= 0x40000000 and last > first:
            visible_ram = True
        if BOOT.overlaps((first, last + 1), (REMAP_BASE, REMAP_BASE + REMAP_SIZE)):
            raise ValueError("fixed AP remap window already owned or overlaps RAM")
    if not visible_ram:
        raise ValueError("root iomem addresses unavailable or masked")


def read_layout(boot_id):
    header_raw = LK.read_header(boot_id)
    header = BOOT.parse_header(header_raw)
    if header["error"] or not header["load_flags"] & 1 or header["md_errors"][0]:
        raise ValueError("LK does not report successful MD1 preload")
    snapshot = BOOT.inventory()
    if snapshot["header"] is not None and snapshot["header"] != header:
        raise ValueError("chosen and private LK header disagree")
    iomem = Path("/proc/iomem").read_text()
    validate_remap_iomem(iomem)
    for region in snapshot["reservations"].values():
        if (not region["reg_matches"] or not region["no_map"] or region["reusable"] or
                not region["available"] or (region["expected_compatible"] is not None and
                region["expected_compatible"] not in region["compatible"])):
            raise ValueError("modem memory reservation is incomplete or changed")
        BOOT.validate_iomem(iomem, int(region["base"], 16), region["size"])
    snapshot["header"] = header
    tag_raw = BOOT.read_tag_memory(snapshot, boot_id)
    inspection = BOOT.inspect_bytes(tag_raw, header)
    if not inspection["valid"]:
        raise ValueError("invalid LK tag layout")
    coverage = BOOT.layout_coverage(inspection)
    if set(coverage) != {"ap_md1_noncache", "cache", "ccb"} or not all(
            region["fully_covered"] for region in coverage.values()):
        raise ValueError("shared memory is not fully isolated")
    decoded = inspection["decoded"]
    if {region["id"] for region in decoded.get("mpu_layout", {}).get("regions", [])} != MPU_IDS:
        raise ValueError("unexpected LK MPU region inventory")
    if (decoded["smem_layout"]["ap_md1"]["size"] != 0xb00000 or
            int(decoded["smem_layout"]["ap_md1"]["base"], 16) != 0x8e000000 or
            int(decoded["cache_smem"]["base"], 16) != 0x88000000 or
            decoded["cache_smem"]["md_offset"] != 0x8000000 or
            decoded["md1_smem_cahce_offset"] != 0x8000000 or
            decoded["modems"][0]["id"] != 0 or decoded["modems"][0]["error"] or
            int(decoded["modems"][0]["base"], 16) != 0xe0000000):
        raise ValueError("unexpected fixed PECM30 MD/SMEM remap inputs")
    return header_raw, tag_raw, inspection


def compare_snapshot(mpu, remap, decoded):
    if len(mpu) != 128 or len(remap) != 9 or any(
            not isinstance(value, int) or not 0 <= value <= 0xffffffff for value in mpu + remap):
        raise ValueError("invalid snapshot arrays")
    if {region["id"] for region in decoded["mpu_layout"]["regions"]} != MPU_IDS:
        raise ValueError("unexpected LK MPU region inventory")
    regions = []
    for region_id in range(32):
        start, end, low, high = mpu[4 * region_id:4 * region_id + 4]
        regions.append({"id": region_id, "base": hex((start << 16) + 0x40000000),
                        "end_exclusive": hex(((end + 1) << 16) + 0x40000000),
                        "permission_words": [hex(low), hex(high)],
                        "all_zero_registers": not (start | end | low | high),
                        "unexpected_upper_bits": bool((start | end | low | high) & 0xff000000),
                        "domain_permissions": [(mpu[4 * region_id + 2 + domain // 8] >>
                                                (3 * (domain % 8))) & 7 for domain in range(16)]})
    comparisons = []
    for expected in decoded["mpu_layout"]["regions"]:
        actual = regions[expected["id"]]
        comparisons.append({"id": expected["id"],
                            "range_matches": (actual["base"] == expected["base"] and
                                              actual["end_exclusive"] == expected["end_exclusive"]),
                            "apc_low24_matches": [int(value, 16) & 0xffffff for value in
                                                  expected["permission_words"]] ==
                                                 [int(value, 16) & 0xffffff for value in actual["permission_words"]]})
    return {"mpu_regions": regions, "lk_mpu_comparison": comparisons,
            "all_lk_mpu_fields_match": all(item["range_matches"] and item["apc_low24_matches"]
                                           for item in comparisons),
            "mpu_lock_cache_verified": False, "effective_mpu_priority_verified": False,
            "firmware_freshness_verified": False, "modem_start_authorized": False,
            **compare_remap(remap, decoded)}


def compare_remap(remap, decoded):
    if len(remap) != 9 or any(not isinstance(value, int) or not 0 <= value <= 0xffffffff
                             for value in remap):
        raise ValueError("invalid AP remap snapshot")
    base = int(decoded["modems"][0]["base"], 16)
    remaps = []
    for bank, first, expected_bases in (
            (0, 0, [base + SLOT_SIZE * index for index in range(8)]),
            (1, 8, [base + SLOT_SIZE * index for index in range(8, 16)]),
            (4, 17, [0x8e000000 + SLOT_SIZE * index for index in range(4)] +
             [0x88000000 + SLOT_SIZE * index for index in range(4)])):
        for slot, expected in enumerate(expected_bases):
            ordinal = first + slot
            actual = ((remap[ordinal // 3] >> (10 * (ordinal % 3))) & 0x3ff) << 25
            remaps.append({"bank": bank, "slot": slot, "ap_base": hex(actual),
                           "expected_ap_base": hex(expected), "matches": actual == expected})
    return {"remap_slots": remaps, "ap_read_all_zero": not any(remap),
            "nonsecure_read_validity_verified": False, "secure_mapping_state_verified": False,
            "all_remap_slots_match": all(item["matches"] for item in remaps),
            "mpu_lock_cache_verified": False, "effective_mpu_priority_verified": False,
            "firmware_freshness_verified": False, "modem_start_authorized": False}


def probe(module, expected_hash, boot_id):
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError("expected boot ID must be a canonical UUID")
    if os.geteuid() != 0:
        raise ValueError("root is required for visible iomem and protected markers")
    BOOT.verify_identity(boot_id)
    for name in ("pecm30-modem-memory-probe.py", "pecm30-modem-brom-probe.py",
                 "pecm30-modem-lk-read.py", "pecm30-modem-bootinfo.py"):
        protected_path(Path(__file__).absolute().with_name(name))
    PINS.verify_tee()
    before_header, before_tags, inspection = read_layout(boot_id)
    verify_module(module, expected_hash)
    if MODULE_SYSFS.exists():
        raise ValueError("memory diagnostic is already loaded; refusing replay")
    ATTEMPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    protected_path(ATTEMPTS)
    if ATTEMPTS.stat().st_mode & 0o077:
        raise ValueError("unsafe diagnostic attempt directory")
    marker = ATTEMPTS / f"remap-{boot_id}.attempt.json"
    descriptor = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump({"boot_id": boot_id, "module_sha256": expected_hash,
                   "state": "one-shot load may execute; never automatically replay"}, output)
        output.flush()
        os.fsync(output.fileno())
    BOOT.verify_identity(boot_id)
    subprocess.run(["insmod", str(module), "inspect=1"], check=True, timeout=15)
    try:
        parameters = MODULE_SYSFS / "parameters"
        if (parameters / "snapshot_valid").read_text().strip() != "Y":
            raise ValueError("kernel diagnostic snapshot not valid")
        remap = words(parameters / "remap_words", 9)
        after_header, after_tags, _ = read_layout(boot_id)
        if before_header != after_header or before_tags != after_tags:
            raise ValueError("LK header or tags changed during snapshot")
        BOOT.verify_identity(boot_id)
        return {"mode": "read-only-AP-remap-no-SMC", "serial": BOOT.SERIAL,
                "boot_id": boot_id, "kernel": os.uname().release,
                "lk_sha256": LK.LK_SHA256, "tee_sha256": PINS.TEE_SHA256,
                "atf_container_sha256": PINS.ATF_CONTAINER_SHA256,
                "module_sha256": expected_hash, "tag_sha256": inspection["sha256"],
                "header": BOOT.parse_header(before_header), "snapshot_valid": True,
                "smc_read_count": 0, "mpu_registers_read": False,
                "remap_base": hex(REMAP_BASE), "remap_read_count": 18,
                "remap_words": remap,
                "md_mmio_access": False, "nv_access": False,
                "power_or_clock_writes": False, "mpu_or_remap_writes": False,
                "brom_query_replayed": False, **compare_remap(remap, inspection["decoded"])}
    finally:
        subprocess.run(["rmmod", MODULE], check=True, timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--module", type=Path, required=True)
    parser.add_argument("--module-sha256", required=True)
    parser.add_argument("--inspect-ap-remap", action="store_true", required=True)
    arguments = parser.parse_args()
    try:
        print(json.dumps(probe(arguments.module, arguments.module_sha256,
                               arguments.expect_boot_id), indent=2), flush=True)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Memory diagnostic failed; do not automatically repeat: {error}\n")


if __name__ == "__main__":
    main()
