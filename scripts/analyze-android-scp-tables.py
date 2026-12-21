#!/usr/bin/env python3
"""Decode MTK SCP mailbox/IPI tables from a running Android kernel image.

The Android kernel exposes /proc/kallsyms (kptr_restrict can be lowered to 0
as root) but no /dev/mem or debugfs on this build.  The boot Image can be
pulled read-only from the boot partition, so the static mailbox tables can be
recovered offline by mapping kallsyms addresses to Image offsets:

    offset = virtual_address - address_of("_text")

Usage:
    ./scripts/analyze-android-scp-tables.py \
        --image work/android-kernel.Image \
        --kallsyms artifacts/android-sensors-20261123/kallsyms.txt
"""

import argparse
import struct
from pathlib import Path

RECV_STRIDE = 0x70
SEND_STRIDE = 0x60

# vendor struct layout shared by scp_mbox_pin_{send,recv}
#   +0x00 u32 mbox (low nibble) | pin_index << 4
#   +0x04 u32 msg_size (words)
#   +0x08 u32 offset (assigned at runtime)
#   +0x0c u32 ipi id
def decode_pin(blob, i, stride):
    off = i * stride
    word0, size, offset, ipi_id = struct.unpack_from("<4I", blob, off)
    return {
        "mbox": word0 & 0xF,
        "pin_index": word0 >> 4,
        "size_words": size,
        "offset": offset,
        "id": ipi_id,
    }


def load_symbols(path):
    symbols = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            addr = int(parts[0], 16)
        except ValueError:
            continue
        symbols[parts[2]] = addr
    return symbols


def dump_table(name, blob, stride, count):
    print(f"== {name}: {count} entries (stride {stride:#x})")
    for i in range(count):
        p = decode_pin(blob, i, stride)
        print("  %2d: id=%2d mbox=%d size=%2d words (%3d bytes) offset=%#x"
              % (i, p["id"], p["mbox"], p["size_words"],
                 p["size_words"] * 4, p["offset"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--kallsyms", required=True)
    args = ap.parse_args()

    symbols = load_symbols(args.kallsyms)
    text = symbols["_text"]
    image = Path(args.image).read_bytes()

    def at(addr, size):
        off = addr - text
        if off < 0 or off + size > len(image):
            raise SystemExit(f"address {addr:#x} outside image")
        return image[off:off + size]

    recv = symbols["scp_mbox_pin_recv"]
    send = symbols["scp_mbox_pin_send"]
    recv_size = send - recv
    send_size = symbols["scp_mboxdev"] - send
    if recv_size % RECV_STRIDE or send_size % SEND_STRIDE:
        raise SystemExit("unexpected table strides; update the script")

    dump_table("scp_mbox_pin_recv", at(recv, recv_size),
               RECV_STRIDE, recv_size // RECV_STRIDE)
    dump_table("scp_mbox_pin_send", at(send, send_size),
               SEND_STRIDE, send_size // SEND_STRIDE)

    legacy = at(symbols["scp_ipi_legacy_id"], 0x18)
    send2, send4, recv2, recv4, send_sz, recv_sz = struct.unpack("<6I", legacy)
    print("== scp_ipi_legacy_id")
    print(f"  mbox2: send id {send2} / recv id {recv2}")
    print(f"  mbox4: send id {send4} / recv id {recv4}")
    print(f"  slot sizes: send {send_sz} words, recv {recv_sz} words")


if __name__ == "__main__":
    main()
