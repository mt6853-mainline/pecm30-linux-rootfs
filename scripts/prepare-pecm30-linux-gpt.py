#!/usr/bin/env python3
"""Prepare, but never write, a minimal PECM30 userdata/Linux GPT split."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import uuid
import zlib


SECTOR_BYTES = 4096
DISK_BYTES = 127959826432


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def decode(snapshot, origin, header_lba):
    offset = header_lba * SECTOR_BYTES - origin
    header = snapshot[offset:offset + SECTOR_BYTES]
    fields = struct.unpack_from("<8sIIIIQQQQ16sQIII", header)
    if fields[:3] != (b"EFI PART", 65536, 92) or fields[4] != 0:
        raise ValueError("unexpected GPT header")
    verified = bytearray(header[:fields[2]])
    struct.pack_into("<I", verified, 16, 0)
    if zlib.crc32(verified) != fields[3] or fields[5] != header_lba:
        raise ValueError("GPT header CRC/address mismatch")
    if fields[11:13] != (128, 128):
        raise ValueError("unexpected GPT entry geometry")
    array_offset = fields[10] * SECTOR_BYTES - origin
    array = snapshot[array_offset:array_offset + fields[11] * fields[12]]
    if len(array) != 16384 or zlib.crc32(array) != fields[13]:
        raise ValueError("GPT array CRC mismatch")
    return header, array, fields


def partitions(array):
    result = []
    for index in range(128):
        entry = array[index * 128:(index + 1) * 128]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        name = entry[56:128].decode("utf-16-le").split("\0")[0]
        result.append({"number": index + 1, "name": name, "first_lba": first,
                       "last_lba": last, "bytes": (last - first + 1) * SECTOR_BYTES,
                       "partuuid": str(uuid.UUID(bytes_le=bytes(entry[16:32])))})
    previous_last = 7
    for item in sorted(result, key=lambda item: item["first_lba"]):
        if not previous_last < item["first_lba"] <= item["last_lba"] < DISK_BYTES // SECTOR_BYTES - 8:
            raise ValueError("GPT partition overlap or invalid bounds")
        previous_last = item["last_lba"]
    return result


def updated_header(original, array):
    header = bytearray(original)
    struct.pack_into("<I", header, 88, zlib.crc32(array))
    struct.pack_into("<I", header, 16, 0)
    struct.pack_into("<I", header, 16, zlib.crc32(header[:92]))
    return bytes(header)


def prepare(primary_snapshot, secondary_snapshot, userdata_gib):
    primary, array, fields = decode(primary_snapshot, 0, 1)
    last_lba = DISK_BYTES // SECTOR_BYTES - 1
    secondary, second_array, second_fields = decode(
        secondary_snapshot, DISK_BYTES - len(secondary_snapshot), last_lba)
    if fields[6] != last_lba or second_fields[6] != 1 or fields[7:10] != second_fields[7:10]:
        raise ValueError("primary/secondary GPT geometry mismatch")
    if array != second_array:
        raise ValueError("primary/secondary GPT entries differ")
    original = partitions(array)
    userdata = next(item for item in original if item["name"] == "userdata")
    if (userdata["number"], userdata["first_lba"], userdata["last_lba"], userdata["partuuid"]) != (
            59, 2787328, 31236087, "37957b10-67ef-1440-893b-6200484311b6"):
        raise ValueError("this is not the backed-up target userdata layout")
    if array[60 * 128:61 * 128] != bytes(128):
        raise ValueError("GPT slot 61 is occupied")
    userdata_bytes = userdata_gib * 1024 ** 3
    linux_first = userdata["first_lba"] + userdata_bytes // SECTOR_BYTES
    if not userdata["first_lba"] < linux_first < userdata["last_lba"] - 8 * 1024 ** 3 // SECTOR_BYTES:
        raise ValueError("requested split leaves insufficient Linux capacity")
    replacement = bytearray(array)
    struct.pack_into("<Q", replacement, 58 * 128 + 40, linux_first - 1)
    entry = bytearray(128)
    entry[:16] = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le
    entry[16:32] = uuid.uuid4().bytes_le
    struct.pack_into("<QQQ", entry, 32, linux_first, userdata["last_lba"], 0)
    entry[56:66] = "linux".encode("utf-16-le")
    replacement[60 * 128:61 * 128] = entry
    new_partitions = partitions(replacement)
    for index in range(128):
        if index not in (58, 60) and array[index * 128:(index + 1) * 128] != replacement[index * 128:(index + 1) * 128]:
            raise ValueError("unrelated partition changed")
    blocks = [
        ("secondary-array", second_fields[10], second_array, bytes(replacement)),
        ("secondary-header", last_lba, secondary, updated_header(secondary, replacement)),
        ("primary-array", fields[10], array, bytes(replacement)),
        ("primary-header", 1, primary, updated_header(primary, replacement)),
    ]
    return blocks, original, new_partitions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--userdata-gib", type=int, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output must be new")
    blocks, original, new = prepare((args.snapshots / "gpt-primary-before.bin").read_bytes(),
                                   (args.snapshots / "gpt-secondary-before.bin").read_bytes(),
                                   args.userdata_gib)
    args.output.mkdir(parents=True)
    manifest = {"serial": "PECM30TEST000001", "disk_bytes": DISK_BYTES,
                "sector_bytes": SECTOR_BYTES, "partitions_before": original,
                "partitions_after": new, "write_order": []}
    for name, lba, before, after in blocks:
        (args.output / f"{name}.before.bin").write_bytes(before)
        (args.output / f"{name}.after.bin").write_bytes(after)
        manifest["write_order"].append({"name": name, "lba": lba, "bytes": len(after),
                                         "before_sha256": checksum(before), "after_sha256": checksum(after)})
    (args.output / "plan.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps([item for item in new if item["name"] in ("userdata", "linux")], indent=2))


if __name__ == "__main__":
    main()
