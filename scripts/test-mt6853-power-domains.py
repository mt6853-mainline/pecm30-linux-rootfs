#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Host-test the real SCPSYS bus/SRAM helpers against the audited stock trace.

No device access. Requires a host C compiler; all generated files are temporary.
The regmap stub checks every access and every bit of each ACK predicate. This
does not emulate the electrical behaviour, clocks, or the genpd core.
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PM = ROOT / "linux/drivers/pmdomain/mediatek"


def function(source, name):
    match = re.search(r"^static [^;{]*\b" + name + r"\([^;{]*\)\n\{", source, re.M)
    if match is None:
        raise ValueError(f"Cannot find the actual driver helper {name}")
    depth = 1
    end = match.end()
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end]


def check_dtb(dtb, fixture):
    def get(node, prop, kind="x"):
        result = subprocess.check_output(
            ["fdtget", "-t", kind, str(dtb), node, prop], text=True).split()
        return [int(x, 16) for x in result] if kind == "x" else result

    def children(node):
        return subprocess.check_output(["fdtget", "-l", str(dtb), node], text=True).split()

    spm = "/soc/syscon@10006000/power-controller"
    infra = "/soc/syscon@10001000"
    bcrm = "/soc/syscon@10215000"
    assert get("/soc/syscon@10006000", "reg") == [0, 0x10006000, 0, 0x1000]
    assert get("/soc/syscon@10006000", "compatible", "s") == [
        "mediatek,mt6853-scpsys", "syscon", "simple-mfd"]
    assert get(bcrm, "reg") == [0, 0x10215000, 0, 0x1000]
    assert get(bcrm, "compatible", "s") == ["mediatek,mt6853-infra-bcrm", "syscon"]
    assert get(spm, "compatible", "s") == ["mediatek,mt6853-power-controller"]
    assert get(spm, "#power-domain-cells") == [1]
    assert get(spm, "access-controllers") == get(infra, "phandle") + get(bcrm, "phandle")
    print("PASS DTB: SPM, INFRACFG and INFRA BCRM address/handle mapping")

    paths = {}

    def walk(parent, parent_id=None):
        for name in children(parent):
            node = parent + "/" + name
            domain_id, = get(node, "reg")
            assert domain_id not in paths
            expected = fixture["domains"][domain_id]
            assert expected["id"] == domain_id and expected["parent"] == parent_id
            assert get(node, "#power-domain-cells") == [1 if domain_id in [0, 1] else 0]
            paths[domain_id] = node
            walk(node, domain_id)

    walk(spm)
    assert len(paths) == 6
    print("PASS DTB: six domains and stock MFG0 -> MFG1 -> {MFG2, MFG3, MFG5} hierarchy")

    phandle, = get(spm, "phandle")
    gpu = "/soc/gpu@13000000"
    assert get(gpu, "power-domains") == [phandle, 2, phandle, 3, phandle, 4]
    assert get(gpu, "power-domain-names", "s") == ["core0", "core1", "core2"]
    assert get(gpu, "status", "s") == ["disabled"]
    regulator = "/soc/pwrap@10026000/pmic/regulators/buck_vproc1"
    assert get(gpu, "mali-supply") == get(regulator, "phandle")
    print("PASS DTB: disabled GPU uses three MFG leaves and the stock vproc1 supply")

    consumers = ["syscon@14000000", "mutex@14001000", "ovl@14005000", "ovl@14006000",
                 "rdma@14007000", "color@14009000", "ccorr@1400b000", "aal@1400c000",
                 "gamma@1400d000", "postmask@1400e000", "dither@1400f000", "dsi@14013000"]
    for node in consumers:
        assert get("/soc/" + node, "power-domains") == [phandle, 5]
        assert get("/soc/" + node, "status", "s") == ["disabled"]
    print("PASS DTB: all 12 native display consumers retain DISP and are disabled")
    assert get("/soc/dsi@14013000", "status", "s") == ["disabled"]
    fb = "/chosen/framebuffer@7ac06000"
    assert get(fb, "status", "s") == ["okay"]
    assert get(fb, "power-domains") == [phandle, 5]
    assert get(fb, "width") == [1080] and get(fb, "stride") == [4320]
    print("PASS DTB: native panel disabled; verified LK framebuffer uses DISP")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dtb", type=Path, help="also check a freshly built PECM30 DTB (needs fdtget)")
    args = parser.parse_args()
    source = (PM / "mtk-pm-domains.c").read_text()
    fixture = json.loads((ROOT / "docs/hardware/pecm30-scpsys-stock.json").read_text())
    helpers = ["scpsys_sram_enable", "scpsys_sram_disable",
               "scpsys_bus_protect_get_regmap", "scpsys_bus_protect_get_sta_regmap",
               "scpsys_bus_protect_clear", "scpsys_bus_protect_set",
               "scpsys_bus_protect_enable", "scpsys_bus_protect_disable"]
    lines = []
    tests = []
    for domain in fixture["domains"]:
        for operation in ("bus_off", "bus_on", "sram_off", "sram_on"):
            events = domain[operation]
            name = domain["name"] + "_" + operation
            lines.append(f"static const struct event {name}[] = {{")
            for event in events:
                op = {"write": "w", "set": "s", "clear": "c", "poll": "p"}[event["op"]]
                mask = event.get("value", event.get("mask"))
                ack = event.get("ack", "0")
                lines.append(f"  {{'{op}', MAP_{event['block'].upper()}, "
                             f"{event['offset']}, {mask}, {ack}}},")
            lines.append("};")
            tests.append(f'  {{"{name}", {domain["id"]}, OP_{operation.upper()}, '
                         f'{name}, ARRAY_SIZE({name})}},')
    lines += ["static const struct test tests[] = {", *tests, "};"]
    lines.append("static const struct metadata metadata[] = {")
    for d in fixture["domains"]:
        lines.append(f'  {{"{d["name"]}", {d["control"]}, {d["status_mask"]}}},')
    lines.append("};")

    with tempfile.TemporaryDirectory(prefix="mt6853-pm-test-") as temp:
        temp = Path(temp)
        (temp / "scpsys-helpers.inc").write_text("\n\n".join(function(source, n) for n in helpers))
        (temp / "stock-expectations.inc").write_text("\n".join(lines))
        binary = temp / "test"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-g", "-I" + str(temp),
                        "-I" + str(PM), "-I" + str(ROOT / "linux/include"),
                        str(ROOT / "scripts/tests/mt6853-power-domains.c"),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    if args.dtb:
        check_dtb(args.dtb, fixture)


if __name__ == "__main__":
    main()
