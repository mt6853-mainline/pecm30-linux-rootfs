#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Compile the actual Panfrost runtime-PM callbacks with checked clock refs."""

from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def declaration(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end] + (";" if source[end:end + 1] == ";" else "") + "\n"


def main():
    driver = (ROOT / "linux/drivers/gpu/drm/panfrost/panfrost_device.c").read_text()
    header = (ROOT / "linux/drivers/gpu/drm/panfrost/panfrost_device.h").read_text()
    bodies = declaration(header, "enum panfrost_gpu_pm {")
    for function in ("static int panfrost_runtime_clk_enable(",
                     "static void panfrost_runtime_clk_disable(",
                     "static int panfrost_device_runtime_resume(",
                     "static int panfrost_device_runtime_suspend("):
        bodies += declaration(driver, function)
    with tempfile.TemporaryDirectory(prefix="pecm30-gpu-pm-") as directory:
        path = Path(directory)
        (path / "pm-body.inc").write_text(bodies)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        "-I", directory, str(ROOT / "scripts/tests/pecm30-gpu-pm.c"),
                        "-o", str(path / "pm-test")], check=True)
        subprocess.run([str(path / "pm-test")], check=True)


if __name__ == "__main__":
    main()
