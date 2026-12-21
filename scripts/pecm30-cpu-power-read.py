#!/usr/bin/env python3
"""Read fixed PECM30 CPU clock registers without changing power or clocks."""

import argparse
import json
import math
import mmap
import os
from pathlib import Path
import struct
import time


SERIAL = "PECM30TEST000001"
REGISTERS = {
    0x1000C000: {"armpll_ll_con1": 0x20C, "armpll_l_con1": 0x21C,
                 "ccipll_con1": 0x25C},
    0x0C53A000: {"ckdiv1_ll": 0x2A0, "ckdiv1_l": 0x2A4, "ckdiv1_cci": 0x2E0},
}
DIVIDERS = {
    8: (1, 1), 9: (3, 4), 10: (1, 2), 11: (1, 4),
    16: (1, 1), 17: (4, 5), 18: (3, 5), 19: (2, 5), 20: (1, 5),
    24: (1, 1), 25: (5, 6), 26: (2, 3), 27: (1, 2), 28: (1, 3), 29: (1, 6),
}
CPU_RAILS = {"vproc2", "vgpu11", "vsram_proc1", "vsram_proc2"}


def verify_identity(serial_number, expected_boot_id=None):
    compatibles = Path("/sys/firmware/devicetree/base/compatible").read_bytes().split(b"\0")
    if b"oppo,pecm30" not in compatibles or b"mediatek,mt6853" not in compatibles:
        raise ValueError("not an OPPO PECM30 / MT6853; refusing MMIO access")
    command_line = Path("/proc/cmdline").read_text().split()
    actual_serial = {token.split("=", 1)[1] for token in command_line
                     if token.startswith(("androidboot.serialno=", "oplusboot.serialno="))}
    if actual_serial != {serial_number}:
        raise ValueError("target serial mismatch; refusing MMIO access")
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if expected_boot_id and boot_id != expected_boot_id:
        raise ValueError("boot ID changed; refusing MMIO access")
    return boot_id


def decode_clock(con1, ckdiv1):
    pcw = con1 & ((1 << 22) - 1)
    postdiv = 1 << ((con1 >> 24) & 7)
    pll_hz = 26000000 * pcw // ((1 << 14) * postdiv)
    mux = (ckdiv1 >> 9) & 3
    divider = (ckdiv1 >> 17) & 31
    ratio = DIVIDERS.get(divider)
    parent_hz = pll_hz if mux == 1 else 26000000 if mux == 0 else None
    effective_hz = (parent_hz * ratio[0] // ratio[1]
                    if parent_hz is not None and ratio is not None else None)
    return {
        "pll_con1": f"0x{con1:08x}", "ckdiv1": f"0x{ckdiv1:08x}",
        "pll_hz": pll_hz, "pll_postdiv": postdiv, "mux_selector": mux,
        "divider_selector": divider, "divider_ratio": ratio,
        "effective_hz": effective_hz,
    }


def read_registers():
    registers = {}
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        for base, offsets in REGISTERS.items():
            with mmap.mmap(descriptor, 0x1000, offset=base, access=mmap.ACCESS_READ) as region:
                for name, offset in offsets.items():
                    registers[name] = struct.unpack_from("<I", region, offset)[0]
    finally:
        os.close(descriptor)
    return registers


def read_rails():
    rails = {}
    for regulator in Path("/sys/class/regulator").glob("regulator.*"):
        name = (regulator / "name").read_text().strip()
        if name not in CPU_RAILS:
            continue
        if name in rails:
            raise ValueError(f"duplicate CPU rail {name}")
        rails[name] = int((regulator / "microvolts").read_text())
    if rails.keys() != CPU_RAILS:
        raise ValueError(f"missing CPU rails: {sorted(CPU_RAILS - rails.keys())}")
    return rails


def snapshot(boot_id):
    registers = read_registers()
    clocks = {name: decode_clock(registers[pll], registers[mux])
              for name, pll, mux in (
                  ("little", "armpll_ll_con1", "ckdiv1_ll"),
                  ("big", "armpll_l_con1", "ckdiv1_l"),
                  ("cci", "ccipll_con1", "ckdiv1_cci"))}
    regulator_summary = Path("/sys/kernel/debug/regulator/regulator_summary").read_text()
    regulator_lines = [line.strip() for line in regulator_summary.splitlines()
                       if line.split() and line.split()[0] in (
                           "vproc2", "vgpu11", "vsram_proc1", "vsram_proc2")]
    return {
        "timestamp": time.time(), "boot_id": boot_id,
        "kernel": os.uname().release, "clocks": clocks,
        "regulators": regulator_lines, "rail_microvolts": read_rails(),
        "cpufreq_policies": sorted(path.name for path in
                                    Path("/sys/devices/system/cpu/cpufreq").glob("policy*")),
        "cpuidle_driver": Path("/sys/devices/system/cpu/cpuidle/current_driver").read_text().strip(),
        "online_cpus": Path("/sys/devices/system/cpu/online").read_text().strip(),
        "mmio_writes": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default=SERIAL)
    parser.add_argument("--expect-boot-id")
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=float, default=1.0)
    arguments = parser.parse_args()
    if not 1 <= arguments.samples <= 60:
        parser.error("samples must be 1..60")
    if not math.isfinite(arguments.interval) or not 0.1 <= arguments.interval <= 60:
        parser.error("interval must be finite and 0.1..60 seconds")
    try:
        boot_id = verify_identity(arguments.serial, arguments.expect_boot_id)
        for sample in range(arguments.samples):
            verify_identity(arguments.serial, boot_id)
            print(json.dumps(snapshot(boot_id)), flush=True)
            if sample + 1 < arguments.samples:
                time.sleep(arguments.interval)
    except (OSError, ValueError) as error:
        parser.exit(1, f"CPU power read failed: {error}\n")


if __name__ == "__main__":
    main()
