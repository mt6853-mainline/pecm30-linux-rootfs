#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Extract the pinned project-20041 BOE touch firmware, without building vendor C."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
ARRAY = "FW_20041_NF_NT36672C_BOE"
SHA256 = "64a106600b48833097c9b8a1ea27c7abf71334a94a4363f9901b82d2f7f56c09"
COMMIT = "0322de2fcec98f0938b9475e1014eb8cb9ac64a3"
BLOB = "67f010d18c0f2a94528ba8ece8fe0428727d01cc"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("header", type=Path, help="Pinned vendor drivers/input/touchscreen/touch.h")
    parser.add_argument("--output", type=Path, default=ROOT /
                        "out/firmware/pecm30/tp/20041/FW_NF_NT36672C_BOE.img")
    args = parser.parse_args()
    source = args.header.read_bytes()
    # A completed array is sufficient even when the rest of this 43 MB header
    # was not downloaded. The extracted payload must match the pinned digest.
    match = re.search(rb"\b" + ARRAY.encode() + rb"\s*\[[^]]*\]\s*=\s*\{(.*?)\};",
                      source, re.S)
    if not match:
        parser.error(f"Complete {ARRAY} array not found")
    body = re.sub(rb"/\*.*?\*/|//[^\n]*", b"", match.group(1), flags=re.S)
    tokens = body.split(b",")
    if not tokens[-1].strip():
        tokens.pop()
    if any(not re.fullmatch(rb"\s*0[xX][0-9a-fA-F]{1,2}\s*", item) for item in tokens):
        parser.error("Unexpected firmware initializer syntax")
    payload = bytes(int(item, 16) for item in tokens)
    if hashlib.sha256(payload).hexdigest() != SHA256:
        parser.error("Firmware does not match the pinned project-20041 BOE image")
    checksum = -(sum(payload[:-4]) + len(payload) - 5) & 0xffffffff
    if struct.unpack_from("<I", payload, len(payload) - 4)[0] != checksum:
        parser.error("Vendor whole-file checksum is invalid")
    git_blob = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    manifest = {
        "source_url": f"https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/{COMMIT}/drivers/input/touchscreen/touch.h",
        "source_commit": COMMIT,
        "expected_source_git_blob": BLOB,
        "source_git_blob_verified": git_blob == BLOB,
        "source_bytes_available": len(source),
        "array": ARRAY,
        "size": len(payload),
        "sha256": SHA256,
        "vendor_whole_file_checksum": f"{checksum:08x}",
        "hardware_tested_with_mainline_driver": False,
    }
    args.output.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    # Keep the original firmware copyright/license notice beside the binary.
    notice = source[:source.index(b"*/") + 2].decode()
    args.output.with_suffix(".LICENSE").write_text(notice + "\n\n" + manifest["source_url"] + "\n")
    print(f"{args.output}: {len(payload)} bytes, SHA256 {SHA256}")
    print("Pinned firmware payload verified; source blob verified:", git_blob == BLOB)


if __name__ == "__main__":
    main()
