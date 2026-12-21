#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Run the actual NT36672C protocol and lifecycle functions against mock SPI."""

import argparse
import ast
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHA256 = "64a106600b48833097c9b8a1ea27c7abf71334a94a4363f9901b82d2f7f56c09"


def audit_registers(source, directory):
    hashes = {
        "nvt_drivers_nt36672c_noflash.c": "2a15da25c84e62c4ba2bd8924e20887ab57ae090f4c461e6467833e1d1821cf1",
        "nvt_drivers_nt36672c_noflash.h": "aef7ab88451fb3a9a5fc588ba25d605e4f887d4dad44873d2a8b0bad44bacada",
        "touch_interfaces.h": "61692fcdeea0d42a12758eb19a17796b14863a05f4be82e43ab4a6cc1bdcc492",
    }
    vendor = {}
    for name, digest in hashes.items():
        content = (directory / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == digest, name
        vendor[name] = content.decode()
    defines = dict(re.findall(r"^#define (NT36672C_\w+)\s+([^\n]+)", source, re.M))

    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name):
            return resolve(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return value(node.left) + value(node.right)
        raise ValueError(ast.dump(node))

    def resolve(name):
        return value(ast.parse(defines[name], mode="eval").body)

    original = vendor["nvt_drivers_nt36672c_noflash.c"]
    block = re.search(r"NT36675_memory_map = \{(.*?)^};", original, re.M | re.S).group(1)
    registers = {key: int(raw, 16) for key, raw in re.findall(r"\.(\w+)\s*=\s*(0x[\da-fA-F]+)", block)}
    names = {
        "EVENT_BUF": "EVENT_BUF_ADDR", "BOOT_READY": "BOOT_RDY_ADDR",
        "ILM_LENGTH": "ILM_LENGTH_ADDR", "DLM_LENGTH": "DLM_LENGTH_ADDR",
        "ILM_DEST": "ILM_DES_ADDR", "DLM_DEST": "DLM_DES_ADDR",
        "ILM_GOLDEN_CRC": "G_ILM_CHECKSUM_ADDR", "DLM_GOLDEN_CRC": "G_DLM_CHECKSUM_ADDR",
        "ILM_RESULT_CRC": "R_ILM_CHECKSUM_ADDR", "DLM_RESULT_CRC": "R_DLM_CHECKSUM_ADDR",
        "CRC_STATUS": "BLD_ILM_DLM_CRC_ADDR", "CRC_ENABLE": "BLD_CRC_EN_ADDR",
    }
    for current, old in names.items():
        assert resolve("NT36672C_" + current) == registers[old], current
    sw_reset = int(re.search(r"#define SWRST_N8_ADDR\s+\(?(0x[\da-fA-F]+)",
                             vendor["nvt_drivers_nt36672c_noflash.h"]).group(1), 16)
    assert resolve("NT36672C_SW_RESET") == sw_reset
    assert resolve("NT36672C_ENG_RESET") == int(re.search(r"ENG_RST_ADDR = (0x[\da-fA-F]+)", original).group(1), 16)
    assert resolve("NT36672C_CHIP_ID") == 0x1f600 + 0x4e
    assert resolve("NT36672C_HOST_CMD") == registers["EVENT_BUF_ADDR"] + 0x50
    assert resolve("NT36672C_RESET_STATE") == registers["EVENT_BUF_ADDR"] + 0x60
    assert resolve("NT36672C_FW_INFO") == registers["EVENT_BUF_ADDR"] + 0x78
    assert re.search(r"#define DUMMY_BYTES\s+\(1\)", vendor["touch_interfaces.h"])
    print("PASS: register addresses and SPI dummy byte match the pinned vendor source", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, default=ROOT /
                        "out/firmware/pecm30/tp/20041/FW_NF_NT36672C_BOE.img")
    parser.add_argument("--vendor-dir", type=Path, default=ROOT / "out/vendor-mt6853-touch")
    args = parser.parse_args()
    assert hashlib.sha256(args.firmware.read_bytes()).hexdigest() == SHA256
    source = (ROOT / "linux/drivers/input/touchscreen/novatek-nt36672c-spi.c").read_text()
    audit_registers(source, args.vendor_dir)
    definitions = source[source.index("#define NT36672C_MAX_TOUCHES"):
                         source.index("/* The binary encodes")]
    functions = source[source.index("/* The binary encodes"):
                       source.index("static DEFINE_SIMPLE_DEV_PM_OPS")]
    harness = (ROOT / "scripts/tests/nt36672c-spi.c").read_text()
    harness = harness.replace("/* DRIVER_TYPES */", definitions)
    harness = harness.replace("/* DRIVER_FUNCTIONS */", functions)
    with tempfile.TemporaryDirectory(prefix="nt36672c-spi-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(harness)
        subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-Wno-sign-compare",
                        "-fsanitize=address,undefined,bounds", "-fno-sanitize-recover=all",
                        str(path / "test.c"), "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test"), str(args.firmware)], check=True)


if __name__ == "__main__":
    main()
