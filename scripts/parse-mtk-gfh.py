#!/usr/bin/env python3
"""Dump the GFH headers and Android/GFH payload boundaries in MTK images."""

import pathlib
import struct
import sys


def u16(data, off):
    return struct.unpack_from("<H", data, off)[0]


def u32(data, off):
    return struct.unpack_from("<I", data, off)[0]


def common(data, off):
    magic_version = u32(data, off)
    return {
        "offset": off,
        "magic": magic_version & 0xFFFFFF,
        "version": (magic_version >> 24) & 0xFF,
        "type": u16(data, off + 4),
        "size": u16(data, off + 6),
    }


def dump(path):
    data = pathlib.Path(path).read_bytes()
    print(f"# {path}: {len(data):#x} bytes")
    off = 0
    while off + 8 <= len(data):
        hdr = common(data, off)
        if hdr["magic"] != 0x4D4D4D or hdr["size"] < 8:
            break
        typ = hdr["type"]
        extra = []
        if typ == 0 and data[off + 8:off + 17] == b"FILE_INFO":
            fields = struct.unpack_from("<12sIHBBIIIIIII", data, off + 8)
            extra = [
                f"name={fields[0].split(b'\\0')[0].decode(errors='replace')}",
                f"unused={fields[1]:#x}",
                f"file_type={fields[2]:#x}",
                f"flash_type={fields[3]:#x}",
                f"sig_type={fields[4]:#x}",
                f"load_addr={fields[5]:#x}",
                f"total_size={fields[6]:#x}",
                f"max_size={fields[7]:#x}",
                f"hdr_size={fields[8]:#x}",
                f"sig_size={fields[9]:#x}",
                f"jump_offset={fields[10]:#x}",
                f"processed={fields[11]:#x}",
            ]
        elif typ == 1:
            extra = [f"attr={u32(data, off + 8):#x}"]
        elif typ == 7:
            extra = [f"cfg_bits={u32(data, off + 8):#x}"]
        print(f"GFH type={typ:<2} size={hdr['size']:#06x} " + " ".join(extra))
        off += hdr["size"]
    if off >= 0x200:
        return
    lk = data[:0x200]
    magic, size = struct.unpack_from("<II", lk, 0)
    if magic == 0x58881688:
        name = lk[8:40].split(b"\\0")[0].decode(errors="replace")
        loadaddr, mode = struct.unpack_from("<II", lk, 0x28)
        print(f"WRAPPED-PAYLOAD magic={magic:#010x} size={size:#x} name={name} loadaddr={loadaddr:#x} mode={mode:#x}")


for arg in sys.argv[1:]:
    dump(arg)
    print()
