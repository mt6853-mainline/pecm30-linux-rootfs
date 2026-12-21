#!/usr/bin/env python3
"""Read the vendor MT6853 CPU-DVFS SRAM ABI without sending requests."""

import argparse
import hashlib
import importlib.util
import json
import math
import mmap
import os
from pathlib import Path
import struct
import time


SPEC = importlib.util.spec_from_file_location(
    "cpu_power", Path(__file__).with_name("pecm30-cpu-power-read.py"))
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)
BASE = 0x0011BC00
SIZE = 0x1400
GUARDS = (0x55AA55AA, 0xAA55AA55, 0x55AA55AA, 0xAA55AA55)
FIELDS = {
    "scheduler_disabled": (0x2BC, 1), "ppm_limits": (0x320, 3),
    "current_voltage_raw": (0x32C, 4), "current_opp_indices": (0x354, 3),
    "wfi_requests": (0x37C, 3), "scheduler_requests": (0x3A4, 3),
    "cci_table_mode": (0xF9C, 1), "vproc_stop": (0x11D8, 1),
    "vproc_ack": (0x11DC, 1), "cluster_onoff": (0x1224, 3),
}


def read_repository():
    offset = BASE % mmap.PAGESIZE
    length = (offset + SIZE + mmap.PAGESIZE - 1) // mmap.PAGESIZE * mmap.PAGESIZE
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, length, offset=BASE - offset,
                       access=mmap.ACCESS_READ) as region:
            return bytes(region[offset:offset + SIZE])
    finally:
        os.close(descriptor)


def decode_repository(repository):
    if len(repository) != SIZE:
        raise ValueError("unexpected DVFS repository size")
    header = struct.unpack_from("<4I", repository)
    fields = {name: list(struct.unpack_from(f"<{count}I", repository, offset))
              for name, (offset, count) in FIELDS.items()}
    tables = {}
    for domain, slot in (("little", 0), ("big", 36), ("cci", 72)):
        table = []
        for index in range(16):
            value, = struct.unpack_from("<I", repository, 0x10 + (slot + index) * 4)
            dividers, = struct.unpack_from("<I", repository, 0x10 + (slot + index + 16) * 4)
            table.append({"index": index, "mhz": value & 0xFFFF,
                          "voltage_code": (value >> 16) & 0xFFF,
                          "postdiv": dividers & 0xFF, "clkdiv": (dividers >> 16) & 0xFF})
        tables[domain] = table
    return {
        "sha256": hashlib.sha256(repository).hexdigest(),
        "header": [f"0x{value:08x}" for value in header],
        "vendor_header_matches": header == GUARDS,
        "fields_raw": fields, "tables_raw": tables,
        "ownership": "unknown; SRAM contents are not an AP ownership handshake",
        "mmio_writes": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default=CPU.SERIAL)
    parser.add_argument("--expect-boot-id")
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=float, default=1)
    arguments = parser.parse_args()
    if not 1 <= arguments.samples <= 60:
        parser.error("samples must be 1..60")
    if not math.isfinite(arguments.interval) or not 0.1 <= arguments.interval <= 60:
        parser.error("interval must be finite and 0.1..60 seconds")
    try:
        boot_id = CPU.verify_identity(arguments.serial, arguments.expect_boot_id)
        for sample in range(arguments.samples):
            CPU.verify_identity(arguments.serial, boot_id)
            result = decode_repository(read_repository())
            result.update(timestamp=time.time(), boot_id=boot_id)
            print(json.dumps(result), flush=True)
            if sample + 1 < arguments.samples:
                time.sleep(arguments.interval)
    except (OSError, ValueError) as error:
        parser.exit(1, f"MCUPM read failed: {error}\n")


if __name__ == "__main__":
    main()
