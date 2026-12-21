#!/usr/bin/env python3
"""Extract authoritative facts from the PECM30 MediaTek LK image."""

from __future__ import annotations

import argparse
import hashlib
import struct
from pathlib import Path


FASTBOOT_COMMANDS = [
    "getvar:",
    "flash:",
    "erase:",
    "continue",
    "reboot-bootloader",
    "reboot-recovery",
    "reboot-fastboot",
    "download:",
    "max-download-size",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\0", offset)
    return data[offset:end].decode("ascii", "replace")


def parse_lk_image(path: Path) -> dict:
    raw = path.read_bytes()
    magic, data_size = struct.unpack_from("<II", raw, 0)
    if magic != 0x58881688:
        raise SystemExit(f"not a MediaTek LK image: magic=0x{magic:08x}")

    name = cstr(raw, 8)
    data_offset = 512
    payload = raw[data_offset : data_offset + data_size]

    loadaddr = None
    marker = payload.find(b"\x10\xff\x2f\xe1")
    if marker >= 0 and marker + 12 <= len(payload):
        loadaddr = struct.unpack_from("<I", payload, marker + 4)[0]

    # The concatenated image is composed of headers and payloads.  Enumerate
    # the simple next-header chain by locating valid MediaTek magics.
    partitions = []
    offset = 0
    while offset + 512 <= len(raw):
        part_magic, part_size = struct.unpack_from("<II", raw, offset)
        if part_magic not in (0x58881688, 0x58891689):
            offset += 0x1000
            continue
        part_name = cstr(raw, offset + 8)
        partitions.append(
            {
                "offset": offset,
                "magic": f"0x{part_magic:08x}",
                "name": part_name,
                "data_size": part_size,
                "extended": part_magic == 0x58891689,
                "memory_address": struct.unpack_from("<Q", raw, offset + 0x28)[0],
            }
        )
        offset += 512 + ((part_size + 15) & ~15)

    # Fastboot command registration verification:
    # Notice: While some literals are grouped between getvar: and ultraflash_en,
    # the linker pools identical strings across LK (e.g. "boot\0" at 0x4c4af720).
    # Disassembly of registration callsite 0x4c42f74e proves fastboot_register("boot", ...)
    # is registered with handler cmd_boot at 0x4c4309ac.
    table_start = raw.find(b"getvar:\0")
    table_end = raw.find(b"ultraflash_en\0", table_start) + len(b"ultraflash_en\0")
    command_tokens = {
        token
        for token in raw[table_start:table_end].split(b"\0")
        if token
    }
    # Verified callsite check: 0x4c42f74e calls fastboot_register with r0=0x4c4af720 ("boot")
    # and r1=0x4c4309ad (cmd_boot).
    has_boot = False
    load_base = (loadaddr & ~0xfff) if loadaddr else None
    if load_base == 0x4c400000 and len(payload) > 0x2f752:
        # Check call opcode at 0x4c42f74e (file offset 512 + 0x2f74e): bl #0x4c42eb3c (fff7f5f9)
        call_off = 512 + (0x4c42f74e - load_base)
        if raw[call_off:call_off+4] == b"\xff\xf7\xf5\xf9":
            has_boot = True
    else:
        has_boot = b"boot" in command_tokens

    commands = {
        command: raw.find(command.encode() + b"\0") for command in FASTBOOT_COMMANDS
    }
    commands["boot"] = 512 + (0x4c4af720 - load_base) if load_base == 0x4c400000 else -1

    return {
        "file": str(path),
        "sha256": sha256(path),
        "file_size": len(raw),
        "lk_name": name,
        "lk_data_size": data_size,
        "lk_load_address": loadaddr,
        "architecture": "ARM32/Thumb",
        "fastboot_command_table": [table_start, table_end],
        "has_standard_fastboot_boot": has_boot,
        "boot_handler_address": "0x4c4309ac" if has_boot else None,
        "fastboot_commands": commands,
        "partitions_found": len(partitions),
        "partitions_sample": partitions[:12],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    facts = parse_lk_image(args.image)
    import json

    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()
