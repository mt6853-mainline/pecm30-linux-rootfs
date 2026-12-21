#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Check key IRQ setup and preservation of the MT6359P firmware reset policy."""

from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    driver = (ROOT / "linux/drivers/input/keyboard/mtk-pmic-keys.c").read_text()
    registers = (ROOT / "linux/include/linux/mfd/mt6359/registers.h").read_text()
    defines = "\n".join(re.findall(r"^#define MT6359_(?:TOPSTATUS|PSC_TOP_INT_CON0|TOP_RST_MISC)\s+.*", registers, re.M))
    types = driver[driver.index("#define MTK_PMIC_RST_DU_MASK"):driver.index("static const struct mtk_pmic_regs mt6397_regs")]
    tables = "\n".join(re.findall(r"static const struct mtk_pmic_regs mt6359p?_regs = \{.*?\n};", driver, re.S))
    functions = driver[driver.index("struct mtk_pmic_keys_info {"):driver.index("static int mtk_pmic_keys_suspend")]
    harness = (ROOT / "scripts/tests/pecm30-pmic-keys.c").read_text()
    harness = harness.replace("/* DRIVER_REGISTERS */", defines)
    harness = harness.replace("/* DRIVER_TYPES */", types + tables)
    harness = harness.replace("/* DRIVER_FUNCTIONS */", functions)
    suspend = driver[driver.index("static int mtk_pmic_keys_suspend"):driver.index("static DEFINE_SIMPLE_DEV_PM_OPS")]
    harness = harness.replace("DRIVER_PM_FUNCTIONS", suspend)
    work = ROOT / "out/pecm30-keys-validation"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        path = Path(directory)
        (path / "test.c").write_text(harness)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-fsanitize=undefined,bounds",
                        "-fno-sanitize-recover=all", str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True)


if __name__ == "__main__":
    main()
