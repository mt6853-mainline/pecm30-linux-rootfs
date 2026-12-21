#!/usr/bin/env python3
"""Read PECM30 clock ownership and wake configuration without changing policy."""

import argparse
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess


SPEC = importlib.util.spec_from_file_location(
    "cpu_power", Path(__file__).with_name("pecm30-cpu-power-read.py"))
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)
CLOCK_ROW = re.compile(
    r"^(\s*)(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+"
    r"\d+\s+-?\d+\s+\d+\s+([YN?\-])(?:\s+(\S+)\s+(\S+))?\s*$")
SLEEP_TARGETS = ("sleep.target", "suspend.target", "hibernate.target",
                 "hybrid-sleep.target", "suspend-then-hibernate.target")


def parse_clocks(summary):
    clocks, stack = [], []
    for line in summary.splitlines():
        match = CLOCK_ROW.match(line)
        if match:
            indent, name, enable, prepare, protect, rate, hardware, consumer, connection = match.groups()
            depth = len(indent)
            while stack and stack[-1][0] >= depth:
                stack.pop()
            clock = {
                "name": name, "parent": stack[-1][1] if stack else None,
                "enable_count": int(enable), "prepare_count": int(prepare),
                "protect_count": int(protect), "rate_hz": int(rate),
                "hardware_enabled": {"Y": True, "N": False}.get(hardware),
                "consumers": [],
            }
            if consumer and consumer != "deviceless":
                clock["consumers"].append([consumer, connection])
            clocks.append(clock)
            stack.append((depth, name))
        elif clocks:
            continuation = line.split()
            if len(continuation) == 2 and continuation[0] != "deviceless":
                clocks[-1]["consumers"].append(continuation)
    if not clocks:
        raise ValueError("unsupported or empty clk_summary; no clock ownership conclusion")
    return clocks


def cells(data):
    if len(data) % 4:
        raise ValueError("unaligned DT clock property")
    return list(struct.unpack(f">{len(data) // 4}I", data))


def strings(path):
    return path.read_bytes().rstrip(b"\0").decode().split("\0")


def direct_crystal_consumers(tree):
    providers = {}
    for handle in tree.rglob("phandle"):
        values = cells(handle.read_bytes())
        if len(values) != 1 or values[0] in providers:
            raise ValueError("invalid or duplicate DT phandle")
        providers[values[0]] = handle.parent
    consumers = []
    for clocks in sorted(tree.rglob("clocks")):
        tokens, offset, index = cells(clocks.read_bytes()), 0, 0
        names_path = clocks.with_name("clock-names")
        names = strings(names_path) if names_path.exists() else []
        while offset < len(tokens):
            provider = providers.get(tokens[offset])
            if provider is None:
                raise ValueError(f"unresolved clock phandle in {clocks}")
            count = cells((provider / "#clock-cells").read_bytes())
            if len(count) != 1 or count[0] > 32 or offset + 1 + count[0] > len(tokens):
                raise ValueError(f"invalid clock specifier in {clocks}")
            output = provider / "clock-output-names"
            if output.exists() and "clk26m" in strings(output):
                status_path = clocks.with_name("status")
                status = strings(status_path)[0] if status_path.exists() else "okay"
                consumers.append({"node": str(clocks.parent.relative_to(tree)),
                                  "clock": names[index] if index < len(names) else str(index),
                                  "status": status})
            offset += 1 + count[0]
            index += 1
    return consumers


def read_text(path):
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return None


def sleep_masks():
    masks = {}
    for target in SLEEP_TARGETS:
        result = subprocess.run(["systemctl", "is-enabled", target],
                                capture_output=True, text=True, timeout=5, check=False)
        status = result.stdout.strip()
        if status not in {"masked", "masked-runtime", "static", "enabled", "disabled",
                          "indirect", "alias", "linked", "linked-runtime", "generated"}:
            raise ValueError(f"cannot determine {target} policy: {status!r}")
        masks[target] = status
    return masks


def collect(boot_id):
    tree = Path("/sys/firmware/devicetree/base")
    clocks = parse_clocks(Path("/sys/kernel/debug/clk/clk_summary").read_text())
    held_rails = []
    for hold in sorted(tree.rglob("regulator-always-on")):
        name = hold.with_name("regulator-name")
        held_rails.append({"node": str(hold.parent.relative_to(tree)),
                           "name": strings(name)[0] if name.exists() else hold.parent.name})
    key_wake_flags = []
    for compatible in tree.rglob("compatible"):
        if any(value.startswith("mediatek,mt") and value.endswith("-keys")
               for value in strings(compatible)):
            for key in sorted(compatible.parent.iterdir()):
                if key.is_dir():
                    key_wake_flags.append({"node": str(key.relative_to(tree)),
                                           "wakeup_source": (key / "wakeup-source").exists()})
    return {
        "boot_id": boot_id, "read_only": True,
        "cpufreq_policies": sorted(path.name for path in
                                    Path("/sys/devices/system/cpu/cpufreq").glob("policy*")),
        "cpuidle_driver": read_text(Path("/sys/devices/system/cpu/cpuidle/current_driver")),
        "mem_sleep": read_text(Path("/sys/power/mem_sleep")),
        "clk_ignore_unused": "clk_ignore_unused" in Path("/proc/cmdline").read_text().split(),
        "clocks": clocks,
        "hardware_on_without_software_vote": [clock["name"] for clock in clocks
                                               if clock["hardware_enabled"] is True
                                               and not clock["enable_count"]
                                               and not clock["prepare_count"]],
        "direct_crystal_consumers_for_review": direct_crystal_consumers(tree),
        "always_on_regulators_for_review": held_rails,
        "pmic_key_dt_wakeup_flags": key_wake_flags,
        "pmic_key_irq_lines": [line.strip() for line in Path("/proc/interrupts").read_text().splitlines()
                               if "mtk-pmic-keys" in line],
        "sleep_targets": sleep_masks(),
        "physical_power_key_wake_verified": False,
        "automatic_sleep_authorized": False,
        "clock_cleanup_authorized": False,
        "limits": "Configuration is not a physical wake test or proof that unvoted clocks are unused.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default=CPU.SERIAL)
    parser.add_argument("--expect-boot-id")
    arguments = parser.parse_args()
    try:
        boot_id = CPU.verify_identity(arguments.serial, arguments.expect_boot_id)
        result = collect(boot_id)
        CPU.verify_identity(arguments.serial, boot_id)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"PM audit failed: {error}\n")


if __name__ == "__main__":
    main()
