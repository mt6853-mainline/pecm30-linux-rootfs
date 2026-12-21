#!/usr/bin/env python3
"""Read the PECM30 LK-stage release status from the reserved LK page."""

import argparse
import importlib.util
import json
import mmap
import os
from pathlib import Path
import struct


SPEC = importlib.util.spec_from_file_location(
    "lk_read", Path(__file__).with_name("pecm30-modem-lk-read.py"))
LK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LK)
BOOT = LK.BOOT
STATUS_OFFSET = 0x800
STATUS_SIZE = 32
STATUS_MAGIC = 0x4D445354


def validate_release(raw):
    if len(raw) != STATUS_SIZE:
        raise ValueError("unexpected LK stage status size")
    magic, version, flags, smc_result, load_md_image = struct.unpack_from("<IIIII", raw)
    if magic != STATUS_MAGIC or version != 1:
        raise ValueError("LK stage magic or version mismatch")
    if flags & 0x1f != 0x1f or flags & ~0x3ff:
        raise ValueError("LK stage release is incomplete or has unknown flags")
    if smc_result != 0 or load_md_image != 0:
        raise ValueError("LK stage release failed or was skipped")


def read_status(boot_id):
    BOOT.verify_identity(boot_id)
    LK.validate_export_reservation()
    LK.verify_lk_image()
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, LK.LK_PAGE_SIZE, offset=LK.LK_PAGE,
                       access=mmap.ACCESS_READ) as region:
            first = region[STATUS_OFFSET:STATUS_OFFSET + STATUS_SIZE]
            second = region[STATUS_OFFSET:STATUS_OFFSET + STATUS_SIZE]
    finally:
        os.close(descriptor)
    BOOT.verify_identity(boot_id)
    if first != second:
        raise ValueError("stage status changed during read")
    return first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--require-release", action="store_true",
                        help="reject incomplete/skipped/failed stage release; not a modem-ready gate")
    arguments = parser.parse_args()
    try:
        boot_id = BOOT.verify_identity(arguments.expect_boot_id)
        raw = read_status(boot_id)
        if arguments.require_release:
            validate_release(raw)
        magic, version, flags, smc_result, load_md_image = struct.unpack_from(
            "<IIIII", raw)
        state = {
            "mode": "live-read-only",
            "boot_id": boot_id,
            "serial": BOOT.SERIAL,
            "kernel": os.uname().release,
            "status_address": hex(LK.LK_PAGE + STATUS_OFFSET),
            "magic": f"{magic:#x}",
            "magic_valid": magic == STATUS_MAGIC,
            "version": version,
            "flags": f"{flags:#x}",
            "entered": bool(flags & 1),
            "dtb_copied": bool(flags & 2),
            "srcclkena_written": bool(flags & 4),
            "power_on_called": bool(flags & 8),
            "smc_called": bool(flags & 16),
            "ccif_clk_enabled": bool(flags & 32),
            "ccif_reset_pulsed": bool(flags & 64),
            "ccif_sram_cleared": bool(flags & 128),
            "smc_result": f"{smc_result:#x}",
            "load_md_image": load_md_image,
            "modem_start_authorized": False,
            "modem_register_access": False,
            "nv_access": False,
            "radio_commands_sent": False,
        }
        print(json.dumps(state, indent=2), flush=True)
        if not state["magic_valid"]:
            parser.exit(1)
    except (OSError, ValueError) as error:
        parser.exit(1, f"LK stage status read failed: {error}\n")


if __name__ == "__main__":
    main()
