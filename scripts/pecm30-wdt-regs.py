#!/usr/bin/env python3
"""Read the PECM30 TOPRGU watchdog registers through /dev/mem."""

import mmap
import os
import struct
import sys


BASE = 0x10007000


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "sample"
    fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        region = mmap.mmap(fd, 0x1000, offset=BASE)
        mode, length, reset = struct.unpack_from("<III", region, 0)
        swreset = struct.unpack_from("<I", region, 0x14)[0]
        swsysreset = struct.unpack_from("<I", region, 0x18)[0]
    finally:
        os.close(fd)
    print(
        f"{tag} MODE=0x{mode:08x} EN={mode & 1} LENGTH=0x{length:08x} "
        f"RST=0x{reset:08x} SWRST=0x{swreset:08x} SWSYSRST=0x{swsysreset:08x}"
    )


if __name__ == "__main__":
    main()
