#!/usr/bin/env python3
"""Read the binary-pinned PECM30 LK modem export from explicitly reserved RAM."""

import argparse
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import struct


SPEC = importlib.util.spec_from_file_location(
    "modem_bootinfo", Path(__file__).with_name("pecm30-modem-bootinfo.py"))
BOOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT)
LK_PAGE = 0x4C5D3000
LK_HEADER_OFFSET = 0x7D0
LK_PAGE_SIZE = 0x1000
LK_IMAGE_SIZE = 5242880
LK_SHA256 = "cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15"


def verify_lk_image():
    raw = BOOT.read_bounded(Path("/dev/disk/by-partlabel/lk"), LK_IMAGE_SIZE)
    if len(raw) != LK_IMAGE_SIZE or hashlib.sha256(raw).hexdigest() != LK_SHA256:
        raise ValueError("installed LK does not match the audited binary")


def validate_export_reservation():
    node = BOOT.DT / "reserved-memory/lk-modem-info@4c5d3000"
    if BOOT.optional_bytes(node / "reg") != struct.pack(">QQ", LK_PAGE, LK_PAGE_SIZE):
        raise ValueError("LK export page is not explicitly reserved; refusing RAM access")
    if BOOT.optional_bytes(node / "no-map") != b"" or (node / "reusable").exists():
        raise ValueError("LK export page must be no-map and not reusable")
    if BOOT.optional_bytes(node / "status") not in (None, b"okay\0", b"ok\0"):
        raise ValueError("LK export page is disabled")
    reserved = BOOT.DT / "reserved-memory"
    if (reserved / "#address-cells").read_bytes() != struct.pack(">I", 2) or (
            reserved / "#size-cells").read_bytes() != struct.pack(">I", 2):
        raise ValueError("unexpected reserved-memory cell format")
    if (reserved / "ranges").read_bytes():
        raise ValueError("translated reserved-memory is not supported")
    BOOT.validate_iomem(Path("/proc/iomem").read_text(), LK_PAGE, LK_PAGE_SIZE)


def read_header(boot_id):
    BOOT.verify_identity(boot_id)
    validate_export_reservation()
    verify_lk_image()
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, LK_PAGE_SIZE, offset=LK_PAGE, access=mmap.ACCESS_READ) as region:
            raw = region[LK_HEADER_OFFSET:LK_HEADER_OFFSET + BOOT.HEADER_V2.size]
            if raw != region[LK_HEADER_OFFSET:LK_HEADER_OFFSET + BOOT.HEADER_V2.size]:
                raise ValueError("LK export changed during read")
    finally:
        os.close(descriptor)
    BOOT.verify_identity(boot_id)
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--inspect-lk-header", action="store_true", required=True)
    parser.add_argument("--inspect-tags", action="store_true")
    parser.add_argument("--save-header", type=Path)
    arguments = parser.parse_args()
    try:
        boot_id = BOOT.verify_identity(arguments.expect_boot_id)
        state = {"mode": "live-read-only", "boot_id": boot_id, "serial": BOOT.SERIAL,
                 "kernel": os.uname().release, "header_origin": "binary-pinned-LK-private-BSS",
                 "lk_sha256": LK_SHA256, "header_address": hex(LK_PAGE + LK_HEADER_OFFSET),
                 "modem_start_authorized": False, "modem_register_access": False,
                 "nv_access": False, "radio_commands_sent": False, "tag_memory_read": False}
        raw = read_header(boot_id)
        if arguments.save_header:
            BOOT.save_private(arguments.save_header, raw)
        state["header_all_zero"] = not any(raw)
        try:
            state["header"] = BOOT.parse_header(raw)
            state["header_valid"] = True
            state["bootloader_reports_md1_preload_success"] = (
                state["header"]["error"] == 0 and state["header"]["load_flags"] & 1 != 0
                and state["header"]["md_errors"][0] == 0)
        except ValueError as error:
            state["header_valid"] = False
            state["header_error"] = str(error)
        state["firmware_authentication_independently_verified"] = False
        if arguments.inspect_tags and state["header_valid"]:
            snapshot = BOOT.inventory()
            if snapshot["header"] is not None and snapshot["header"] != state["header"]:
                raise ValueError("chosen and LK export disagree")
            snapshot["header"] = state["header"]
            tag_bytes = BOOT.read_tag_memory(snapshot, boot_id)
            state["tag_memory_read"] = True
            state["inspection"] = BOOT.inspect_bytes(tag_bytes, state["header"])
        BOOT.verify_identity(boot_id)
        print(json.dumps(state, indent=2), flush=True)
        if not state["header_valid"] or state.get("inspection", {}).get("valid") is False:
            parser.exit(1)
    except (OSError, ValueError) as error:
        parser.exit(1, f"LK modem export inspection failed: {error}\n")


if __name__ == "__main__":
    main()
