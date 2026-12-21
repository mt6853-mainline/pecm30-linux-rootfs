#!/usr/bin/env python3
"""Inspect the 16-bit checksum preceding a MediaTek ALPS CONNSYS patch body.

The vendor WMT driver skips the checksum immediately after the 28-byte header
(WMT_IC option OPT_PATCH_CHECKSUM). The body starts at offset 30, and its size
is file_size - 28 (header) - 2 (checksum).
"""
import sys
from pathlib import Path

HEADER_LEN = 28
CHECKSUM_LEN = 2


def main() -> int:
    if len(sys.argv) < 2:
        print(f"usage: {sys.argv[0]} <patch.bin> [...]", file=sys.stderr)
        return 2

    for name in sys.argv[1:]:
        path = Path(name)
        data = path.read_bytes()
        if len(data) <= HEADER_LEN + CHECKSUM_LEN:
            print(f"{path}: too small ({len(data)} bytes)", file=sys.stderr)
            return 1
        body = data[HEADER_LEN + CHECKSUM_LEN:]
        print(f"{path}: file={len(data)} header={HEADER_LEN} "
              f"checksum=0x{int.from_bytes(data[HEADER_LEN:HEADER_LEN + CHECKSUM_LEN], 'little'):04x} "
              f"body={len(body)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
