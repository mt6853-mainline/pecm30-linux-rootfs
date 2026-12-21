#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Exercise the actual MT6397 RTC callbacks against a fault-injectable regmap."""

from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    driver = (ROOT / "linux/drivers/rtc/rtc-mt6397.c").read_text()
    header = (ROOT / "linux/include/linux/mfd/mt6397/rtc.h").read_text()
    body = header[header.index("#define RTC_BBPU"):header.rindex("#endif")]
    functions = driver[driver.index("static int __mtk_rtc_read_time"):driver.index("static const struct rtc_class_ops")]
    trigger = driver[driver.index("static int mtk_rtc_write_trigger"):driver.index("static irqreturn_t")]
    data = "\n".join(re.findall(r"static const struct mtk_rtc_data .*?\n};", driver, re.S))
    range_setup = driver[driver.index("\tif (rtc->data->year_offset) {"):driver.index("\n\treturn devm_rtc_register_device")]
    harness = (ROOT / "scripts/tests/pecm30-rtc.c").read_text()
    harness = harness.replace("/* DRIVER_HEADER */", body)
    harness = harness.replace("/* DRIVER_FUNCTIONS */", trigger + functions + data)
    harness = harness.replace("/* DRIVER_RANGE_SETUP */", range_setup)
    with tempfile.TemporaryDirectory(prefix="pecm30-rtc-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(harness)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-fsanitize=undefined,bounds",
                        "-fno-sanitize-recover=all", str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True)


if __name__ == "__main__":
    main()
