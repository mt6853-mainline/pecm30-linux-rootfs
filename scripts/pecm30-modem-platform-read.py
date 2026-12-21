#!/usr/bin/env python3
"""Read only allowlisted AP-side PECM30 modem power/clock registers."""

import argparse
import importlib.util
import json
import mmap
import os
from pathlib import Path
import re
import struct


SPEC = importlib.util.spec_from_file_location(
    "modem_bootinfo", Path(__file__).with_name("pecm30-modem-bootinfo.py"))
BOOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOT)
REGIONS = (
    ("soc/clock-controller@10000000", "mediatek,mt6853-topckgen", 0x10000000,
     {"top_clock_mode": 0, "axi_mux": 0x10, "dpmaif_mux": 0xe0}),
    ("soc/syscon@10001000", "mediatek,mt6853-infracfg", 0x10001000,
     {"md_srcclkena": 0xf0c, "ccif_cg": 0x94, "cldma_cg": 0xac,
      "dpmaif_ccif_cg": 0xc8, "md_protection": 0x228, "md_vdnr": 0xb90}),
    ("soc/syscon@10006000", "mediatek,mt6853-scpsys", 0x10006000,
     {"spm_config": 0, "spm_srcclken": 8, "power_status": 0x16c,
      "power_status_2nd": 0x170, "md_power_control": 0x300, "md_buck_iso": 0x398}),
)


def validate_regions(tree, iomem):
    if (tree / "#address-cells").read_bytes() != struct.pack(">I", 2) or (
            tree / "#size-cells").read_bytes() != struct.pack(">I", 2):
        raise ValueError("unexpected root address format")
    soc = tree / "soc"
    if (soc / "#address-cells").read_bytes() != struct.pack(">I", 2) or (
            soc / "#size-cells").read_bytes() != struct.pack(">I", 2):
        raise ValueError("unexpected SoC address format")
    if (soc / "ranges").read_bytes():
        raise ValueError("translated SoC MMIO is not supported")
    ram = []
    for line in iomem.splitlines():
        match = re.fullmatch(r"\s*([0-9a-f]+)-([0-9a-f]+) : System RAM", line)
        if match:
            start, end = (int(value, 16) for value in match.groups())
            if end <= start:
                raise ValueError("redacted or invalid System RAM map")
            ram.append((start, end + 1))
    if not ram:
        raise ValueError("missing visible System RAM map")
    for relative, compatible, base, offsets in REGIONS:
        node = tree / relative
        if compatible.encode() not in (node / "compatible").read_bytes().split(b"\0"):
            raise ValueError(f"unexpected compatible at {relative}")
        if (node / "reg").read_bytes() != struct.pack(">QQ", base, 0x1000):
            raise ValueError(f"unexpected MMIO range at {relative}")
        if BOOT.optional_bytes(node / "status") not in (None, b"okay\0", b"ok\0"):
            raise ValueError(f"MMIO owner disabled at {relative}")
        if any(start < base + 0x1000 and base < end for start, end in ram):
            raise ValueError(f"AP register page overlaps System RAM at {relative}")
        if any(offset % 4 or not 0 <= offset <= 0xffc for offset in offsets.values()):
            raise ValueError("invalid allowlisted offset")


def read_registers(boot_id):
    BOOT.verify_identity(boot_id)
    validate_regions(BOOT.DT, Path("/proc/iomem").read_text())
    registers = {}
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        for _, _, base, offsets in REGIONS:
            with mmap.mmap(descriptor, 0x1000, offset=base, access=mmap.ACCESS_READ) as region:
                for name, offset in offsets.items():
                    registers[name] = struct.unpack_from("<I", region, offset)[0]
    finally:
        os.close(descriptor)
    BOOT.verify_identity(boot_id)
    return registers


def decode(registers):
    return {
        "md_primary_power_ack": bool(registers["power_status"] & 1),
        "md_power_on": bool(registers["md_power_control"] & 4),
        "md_reset_deasserted": bool(registers["md_power_control"] & 1),
        "md_buck_isolated": registers["md_buck_iso"] & 3 == 3,
        "md_bus_protected": bool(registers["md_protection"] & 0x80),
        "md_vdnr_protected": registers["md_vdnr"] & 0x101004 == 0x101004,
        "axi_parent_index": registers["axi_mux"] & 7,
        "axi_ulposc_selected": registers["axi_mux"] & 7 == 6,
        "dpmaif_parent_index": (registers["dpmaif_mux"] >> 24) & 7,
        "dpmaif_top_gate_disabled": bool(registers["dpmaif_mux"] & (1 << 31)),
        "md_source_low_byte": hex(registers["md_srcclkena"] & 0xff),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--inspect-ap-registers", action="store_true", required=True)
    arguments = parser.parse_args()
    try:
        first = read_registers(arguments.expect_boot_id)
        second = read_registers(arguments.expect_boot_id)
        print(json.dumps({
            "mode": "AP-registers-read-only", "serial": BOOT.SERIAL,
            "boot_id": arguments.expect_boot_id, "kernel": os.uname().release,
            "registers": {name: hex(value) for name, value in second.items()},
            "decoded": decode(second), "two_samples_equal": first == second,
            "modem_start_authorized": False, "md_or_ccif_mmio_access": False,
            "smc_sent": False, "nv_access": False, "power_or_clock_writes": False,
        }, indent=2), flush=True)
    except (OSError, ValueError) as error:
        parser.exit(1, f"AP modem platform inspection failed: {error}\n")


if __name__ == "__main__":
    main()
