#!/usr/bin/env python3
"""Read or write a 32-bit MMIO word through /dev/mem on PECM30."""

import argparse
import mmap
import os
import struct


def mapped_word(address, value=None):
    page = address & ~0xFFF
    offset = address - page
    flags = os.O_RDWR if value is not None else os.O_RDONLY
    fd = os.open("/dev/mem", flags | os.O_SYNC)
    try:
        protection = mmap.PROT_READ
        if value is not None:
            protection |= mmap.PROT_WRITE
        mapping = mmap.mmap(fd, 0x1000, mmap.MAP_SHARED, protection, offset=page)
        try:
            if value is None:
                return struct.unpack_from("<I", mapping, offset)[0]
            struct.pack_into("<I", mapping, offset, value)
            return struct.unpack_from("<I", mapping, offset)[0]
        finally:
            mapping.close()
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", type=lambda value: int(value, 0))
    parser.add_argument("value", nargs="?", type=lambda value: int(value, 0),
                        help="32-bit value to write; omit for a read")
    args = parser.parse_args()
    result = mapped_word(args.address, args.value)
    print(f"0x{args.address:08x}=0x{result:08x}")


if __name__ == "__main__":
    main()
