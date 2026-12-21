#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Audit MT6853 pad tables and run actual pinconf helpers against mock MMIO.

The independent register reference is the pinned vendor pinctrl-mt6853.c;
see docs/pecm30-pinctrl-local-20261104.md for its URL and provenance.
"""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PINCTRL = ROOT / "linux/drivers/pinctrl/mediatek"
FIELDS = ("mode", "dir", "di", "do", "ies", "smt", "pu", "pd",
          "pupd", "r0", "r1", "drv")


def declaration(source, name):
    match = re.search(r"(?:static const )?struct " + name + r" \{.*?^};",
                      source, re.M | re.S)
    if not match:
        raise ValueError(f"Missing struct {name}")
    return match.group()


def tables(source):
    result = {}
    for name in FIELDS:
        block = re.search(r"mt6853_pin_" + name + r"_range\[\] = \{(.*?)^};",
                          source, re.M | re.S).group(1)
        pads = {}
        last = -1
        for kind, arguments in re.findall(r"(PIN_FIELD(?:_BASE)?)\(([^)]+)\)", block):
            values = [int(value.strip(), 0) for value in arguments.split(",")]
            if kind == "PIN_FIELD":
                values.insert(2, 0)
            first, end, base, address, stride, bit, width = values
            assert last < first <= end <= 202, (name, values)
            assert 0 <= base < 9 and stride == 16 and 1 <= width <= 4
            for pin in range(first, end + 1):
                start = bit + (pin - first) * width
                offset = address + stride * (start // 32)
                assert start % 32 + width <= 32 and offset < 0x1000
                pads[pin] = (base, offset, start % 32, width)
            last = end
        result[name] = pads
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vendor", type=Path, default=ROOT /
                        "out/vendor-mt6853-pinctrl/pinctrl-mt6853.c")
    args = parser.parse_args()
    driver = (PINCTRL / "pinctrl-mt6853.c").read_text()
    vendor_bytes = args.vendor.read_bytes()
    assert hashlib.sha256(vendor_bytes).hexdigest() == (
        "bd19ca89f19b3a398c16a5ea3479be513a8b286217107496df41f00935a5e36f"
    ), "Expected the documented, pinned vendor register reference"
    vendor = vendor_bytes.decode()
    actual, reference = tables(driver), tables(vendor)
    assert actual == reference, "Pad fields differ from the vendor register reference"
    normal = set(reference["pu"])
    special = set(reference["pupd"])
    assert normal == set(reference["pd"]) and len(normal) == 175
    assert special == set(reference["r0"]) == set(reference["r1"])
    assert len(special) == 28 and not (normal & special)
    assert normal | special == set(range(203))
    assert set(reference["drv"]) == set(range(203)) - {151}
    print("PASS: all 12 register tables match the vendor reference; "
          "175 PU/PD pads, 28 PUPD/R1/R0 pads, 202 drive fields", flush=True)

    common_h = (PINCTRL / "pinctrl-mtk-common-v2.h").read_text()
    common_c = (PINCTRL / "pinctrl-mtk-common-v2.c").read_text()
    paris = (PINCTRL / "pinctrl-paris.h").read_text()
    eint = (PINCTRL / "mtk-eint.h").read_text()
    pins = (PINCTRL / "pinctrl-mtk-mt6853.h").read_text()
    binding = (ROOT / "linux/include/dt-bindings/pinctrl/mt65xx.h").read_text()
    defines = "\n".join(re.findall(r"^#define MTK_(?:PUPD_SET_R1R0_\w+|PULL_SET_RSEL_\w+)\s+.*",
                                   binding, re.M))
    definitions = common_h[common_h.index("#define MTK_INPUT"):
                           common_h.index("static const char * const mtk_default")]
    definitions += common_h[common_h.index("struct mtk_pin_field {"):
                            common_h.index("struct mtk_pinctrl_group {")]
    definitions += "\nstruct mtk_pinctrl;\n" + declaration(common_h, "mtk_pin_soc")
    definitions += "\n" + declaration(eint, "mtk_eint_hw")
    definitions += "\n" + paris[paris.index("#define MTK_RANGE"):
                         paris.index("#define MTK_EINT_PIN")]
    pin_table = pins[pins.index("static const struct mtk_pin_desc"):pins.rindex("#endif")]
    functions = common_c[common_c.index("struct mtk_drive_desc {"):
                         common_c.index("static int mtk_xt_find_eint_num")]
    functions += common_c[common_c.index("static int mtk_pinconf_bias_set_pu_pd"):
                          common_c.index("/* Revision 0 */", common_c.index("int mtk_pinconf_bias_get_combo"))]
    functions += common_c[common_c.index("int mtk_pinconf_drive_set_rev1"):
                          common_c.index("int mtk_pinconf_drive_set_raw")]
    functions = re.sub(r"^EXPORT_SYMBOL[^\n]*", "", functions, flags=re.M)
    data = driver[driver.index("#define PIN_FIELD_BASE"):
                  driver.index("static const struct of_device_id")]
    expected = ["static const struct reference_field reference[PINCTRL_PIN_REG_MAX][212] = {"]
    for name, pads in reference.items():
        expected.append(f"[PINCTRL_PIN_REG_{name.upper()}] = {{")
        for pin, (base, offset, bit, width) in pads.items():
            expected.append(f"[{pin}] = {{true, {base}, {offset}, {bit}, {width}}},")
        expected.append("},")
    expected.append("};")
    harness = (ROOT / "scripts/tests/mt6853-pinctrl.c").read_text()
    for marker, value in (("DEFINITIONS", defines + "\n" + definitions),
                          ("PIN_TABLE", pin_table), ("FUNCTIONS", functions),
                          ("SOC_DATA", data), ("REFERENCE", "\n".join(expected))):
        harness = harness.replace(f"/* {marker} */", value)
    with tempfile.TemporaryDirectory(prefix="mt6853-pinctrl-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(harness)
        subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-Wno-sign-compare", "-Wno-pointer-sign",
                        "-fsanitize=undefined,bounds",
                        "-fno-sanitize-recover=all", str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True)


if __name__ == "__main__":
    main()
