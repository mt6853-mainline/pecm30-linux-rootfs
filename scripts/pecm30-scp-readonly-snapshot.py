#!/usr/bin/env python3
"""Capture fixed SCP memory windows without IPC, reset, clock or sensor transfers."""

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct
import time
import uuid


SERIAL = "PECM30TEST000001"
BASE = Path("/var/lib/pecm30-scp-latency-20261209")
WINDOWS = (("tcm.bin", 0x10500000, 0xC0000, None),
           ("dram.bin", 0x97B00000, 0x500000, "scp@97b00000"),
           ("share.bin", 0x8F000000, 0x300000, "scp-share@8f000000"))
REGISTERS = ((0x10730000, (0x70, 0x80, 0x84, 0x88, 0x8C)),
             (0x10721000, (0, 4, 8, 0x28, 0x5C, 0x6C, 0x124, 0x128)),
             (0x107FC000, (0, 4, 0x48, 0x4C, 0x100, 0x10C)))


def validate_identity(boot_id):
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError("expected boot ID must be a canonical UUID")
    if Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot_id:
        raise ValueError("boot ID changed")
    serials = {token.split("=", 1)[1] for token in Path("/proc/cmdline").read_text().split()
               if token.startswith(("androidboot.serialno=", "oplusboot.serialno="))}
    if serials != {SERIAL} or b"oppo,pecm30" not in Path("/proc/device-tree/compatible").read_bytes().split(b"\0"):
        raise ValueError("wrong target")


def validate_reservations():
    for name, address, length, node in WINDOWS:
        if node is None:
            continue
        root = Path("/proc/device-tree/reserved-memory") / node
        if ((root / "reg").read_bytes() != struct.pack(">4I", 0, address, 0, length) or
                not (root / "no-map").exists() or (root / "reusable").exists()):
            raise ValueError(f"reserved memory changed: {name}")
        if (root / "status").exists() and (root / "status").read_bytes().rstrip(b"\0") not in (b"ok", b"okay"):
            raise ValueError(f"reserved memory disabled: {name}")


def register_snapshot(descriptor):
    result = {"uptime": Path("/proc/uptime").read_text().split()[0]}
    for address, offsets in REGISTERS:
        with mmap.mmap(descriptor, 4096, offset=address, access=mmap.ACCESS_READ) as region:
            for offset in offsets:
                result[hex(address + offset)] = hex(struct.unpack_from("<I", region, offset)[0])
    return result


def read_io(mapping, offset, length):
    if offset < 0 or length <= 0 or offset + length > len(mapping):
        raise ValueError("read outside fixed mapping")
    begin = offset & ~63
    end = (offset + length + 63) & ~63
    if end > len(mapping):
        raise ValueError("aligned read outside fixed mapping")
    data = mapping[begin:end]
    return data[offset - begin:offset - begin + length]


def logger_layout(mailbox):
    words = struct.unpack("<6I", read_io(mailbox, 24 * 4, 24))
    if words[0] != 0x4C4F4701:
        raise ValueError("no logger INIT metadata")
    dram_pointer, buffer, start_pointer, end_pointer, length = words[1:]
    pointers = (dram_pointer, start_pointer, end_pointer)
    if (not 0 < length <= 0x10000 or buffer + length > 0xC0000 or buffer < 0x73000 or
            any(pointer % 4 or pointer + 4 > 0xC0000 or pointer < 0x73000 or
                buffer <= pointer < buffer + length for pointer in pointers) or
            len(set(pointers)) != 3):
        raise ValueError("logger metadata escapes fixed TCM bounds or overlaps")
    return words[1:]


def logger_frame(tcm, layout):
    dram_pointer, buffer, start_pointer, end_pointer, length = layout
    start = struct.unpack("<I", read_io(tcm, start_pointer, 4))[0]
    end = struct.unpack("<I", read_io(tcm, end_pointer, 4))[0]
    if start >= length or end >= length:
        raise ValueError("logger cursor outside ring")
    ring = read_io(tcm, buffer, length)
    data = ring[start:end] if start <= end else ring[start:] + ring[:end]
    return {"start": start, "end": end, "data_hex": data.hex(),
            "dram_pointer_value": hex(struct.unpack("<I", read_io(tcm, dram_pointer, 4))[0])}


def stream_log(boot_id, duration, label="stream"):
    if os.geteuid() != 0:
        raise ValueError("root required")
    if not 0 < duration <= 240:
        raise ValueError("stream duration must be 1..240 seconds")
    if not label or len(label) > 48 or any(not (letter.isascii() and (letter.isalnum() or letter == "-")) for letter in label):
        raise ValueError("invalid evidence label")
    validate_identity(boot_id)
    BASE.mkdir(mode=0o700, exist_ok=True)
    evidence = BASE / (boot_id + "-" + label)
    evidence.mkdir(mode=0o700)
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, 0xC0000, offset=0x10500000, access=mmap.ACCESS_READ) as tcm, \
                mmap.mmap(descriptor, 4096, offset=0x107FE000, access=mmap.ACCESS_READ) as mailbox, \
                (evidence / "frames.jsonl").open("x") as output:
            deadline = time.monotonic() + duration
            previous = None
            while time.monotonic() < deadline:
                validate_identity(boot_id)
                frame = {"uptime": Path("/proc/uptime").read_text().split()[0],
                         "pending_rx": hex(struct.unpack_from("<I", mailbox, 0x10C)[0])}
                try:
                    layout = logger_layout(mailbox)
                    before = read_io(tcm, layout[2], 4) + read_io(tcm, layout[3], 4)
                    frame.update(logger_frame(tcm, layout))
                    after = read_io(tcm, layout[2], 4) + read_io(tcm, layout[3], 4)
                    frame["stable_cursors"] = before == after
                    frame["layout"] = list(layout)
                except ValueError as error:
                    frame["waiting"] = str(error)
                signature = tuple((key, str(value)) for key, value in frame.items() if key != "uptime")
                if signature != previous:
                    output.write(json.dumps(frame) + "\n")
                    output.flush()
                    previous = signature
                time.sleep(0.05)
    finally:
        os.close(descriptor)
    print(json.dumps({"boot_id": boot_id, "read_only": True, "duration": duration,
                      "evidence": str(evidence)}))


def capture(boot_id):
    if os.geteuid() != 0:
        raise ValueError("root required")
    validate_identity(boot_id)
    validate_reservations()
    BASE.mkdir(mode=0o700, exist_ok=True)
    evidence = BASE / boot_id
    evidence.mkdir(mode=0o700)
    result = {"boot_id": boot_id, "serial": SERIAL, "time_unix": time.time(),
              "read_only": True, "memory_is_live_not_atomic": True, "files": {}}
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        result["before"] = register_snapshot(descriptor)
        for name, address, length, node in WINDOWS:
            validate_identity(boot_id)
            with mmap.mmap(descriptor, length, offset=address, access=mmap.ACCESS_READ) as region:
                data = region[:]
            with (evidence / name).open("xb") as output:
                output.write(data)
            result["files"][name] = {"address": hex(address), "size": len(data),
                                     "sha256": hashlib.sha256(data).hexdigest()}
        result["after"] = register_snapshot(descriptor)
        validate_identity(boot_id)
    finally:
        os.close(descriptor)
        with (evidence / "capture.json").open("x") as output:
            output.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--stream-seconds", type=int)
    parser.add_argument("--stream-label", default="stream")
    arguments = parser.parse_args()
    try:
        if arguments.stream_seconds is not None:
            stream_log(arguments.expect_boot_id, arguments.stream_seconds, arguments.stream_label)
        else:
            capture(arguments.expect_boot_id)
    except (OSError, ValueError) as error:
        parser.exit(1, f"read-only SCP capture stopped: {error}\n")


if __name__ == "__main__":
    main()
