#!/usr/bin/env python3
"""Capture only the reserved PECM30 ATF log without consuming its read offset."""

import argparse
import base64
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import struct
import uuid


SPEC = importlib.util.spec_from_file_location(
    "brom_pins", Path(__file__).with_name("pecm30-modem-brom-probe.py"))
PINS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PINS)
BOOT = PINS.BOOT
BASE = 0xbfe00000
SIZE = 0x40000
CONTROL_SIZE = 512
CONTROL = struct.Struct("<QQIIQQII")


def decode(raw):
    if len(raw) != SIZE:
        raise ValueError("wrong fixed ATF log snapshot size")
    address, size, write, read, crash_address, crash_size, total, crash_flag = CONTROL.unpack_from(raw)
    if (address < BASE + CONTROL_SIZE or size < 1 or address + size > BASE + SIZE or
            write >= size or read >= size):
        raise ValueError("ATF ring descriptor is outside fixed log reservation")
    offset = address - BASE
    ring = raw[offset:offset + size]
    oldest = write if total >= size else 0
    text = ring[oldest:write] if oldest <= write and total < size else ring[write:] + ring[:write]
    return {"ring_base": hex(address), "ring_size": size, "write_offset": write,
            "read_offset": read, "total_write_count": total,
            "crash_base_opaque": hex(crash_address), "crash_size_opaque": crash_size,
            "crash_flag": hex(crash_flag), "text": text.decode("utf-8", errors="replace"),
            "ring_wrap_count_unknown": True, "log_freshness_verified": False}


def capture(boot_id):
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError("expected boot ID must be canonical")
    BOOT.verify_identity(boot_id)
    PINS.verify_tee()
    PINS.LK.verify_lk_image()
    node = BOOT.DT / "reserved-memory/atf-log@bfe00000"
    if (BOOT.optional_bytes(node / "reg") != struct.pack(">QQ", BASE, SIZE) or
            BOOT.optional_bytes(node / "no-map") != b"" or (node / "reusable").exists() or
            BOOT.optional_bytes(node / "status") not in (None, b"okay\0", b"ok\0")):
        raise ValueError("ATF log is not an available, fixed no-map reservation")
    reserved = BOOT.DT / "reserved-memory"
    if ((reserved / "#address-cells").read_bytes() != struct.pack(">I", 2) or
            (reserved / "#size-cells").read_bytes() != struct.pack(">I", 2) or
            (reserved / "ranges").read_bytes()):
        raise ValueError("unexpected reserved-memory address format")
    BOOT.validate_iomem(Path("/proc/iomem").read_text(), BASE, SIZE)
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, SIZE, offset=BASE, access=mmap.ACCESS_READ) as region:
            before, after = region[:], region[:]
    finally:
        os.close(descriptor)
    BOOT.verify_identity(boot_id)
    report = {"mode": "read-only-fixed-ATF-log", "boot_id": boot_id, "serial": BOOT.SERIAL,
              "base": hex(BASE), "size": SIZE, "copies_equal": before == after,
              "first_sha256": hashlib.sha256(before).hexdigest(),
              "second_sha256": hashlib.sha256(after).hexdigest(),
              "first_base64": base64.b64encode(before).decode("ascii"),
              "second_base64": base64.b64encode(after).decode("ascii"),
              "read_offset_written": False, "crash_pointer_followed": False,
              "smc_sent": False, "nv_access": False, "modem_start_authorized": False}
    try:
        report["decoded"] = decode(after)
    except ValueError as error:
        report["decode_error"] = str(error)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--inspect-atf-log", action="store_true", required=True)
    arguments = parser.parse_args()
    try:
        print(json.dumps(capture(arguments.expect_boot_id), indent=2), flush=True)
    except (OSError, ValueError) as error:
        parser.exit(1, f"ATF log capture failed: {error}\n")


if __name__ == "__main__":
    main()
