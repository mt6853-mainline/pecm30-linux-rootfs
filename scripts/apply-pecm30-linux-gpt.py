#!/usr/bin/env python3
"""Apply a prepared GPT split to the identified, offline PECM30 rescue device."""

import argparse
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    if plan["serial"] != "PECM30TEST000001" or plan["sector_bytes"] != 4096:
        parser.error("unexpected target plan")
    expected_geometry = [("secondary-array", 31240184, 16384),
                         ("secondary-header", 31240191, 4096),
                         ("primary-array", 2, 16384), ("primary-header", 1, 4096)]
    if [(block["name"], block["lba"], block["bytes"]) for block in plan["write_order"]] != expected_geometry:
        parser.error("unexpected GPT write ranges")
    specification = importlib.util.spec_from_file_location(
        "pecm30_ncsh", Path(__file__).with_name("pecm30-ncsh.py"))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    shell = module.Shell()

    def checked(command, timeout=60):
        status, output = shell.run(command, timeout=timeout)
        output = re.sub(r"(?m)^pecm30 # ?", "", output).strip()
        if status:
            raise RuntimeError(f"remote command failed ({status}): {command}\n{output}")
        return output

    def remote_digest(command):
        output = checked(command)
        matched = re.fullmatch(r"([a-f0-9]{64})\s+.+", output)
        if matched is None:
            raise ValueError(f"invalid remote checksum: {output!r}")
        return matched[1]

    userdata = next(part for part in plan["partitions_before"] if part["name"] == "userdata")
    new_userdata = next(part for part in plan["partitions_after"] if part["name"] == "userdata")
    partition = checked("for node in /sys/class/block/*; do "
                        f"if grep -qx 'PARTUUID={userdata['partuuid']}' \"$node/uevent\"; "
                        "then basename \"$node\"; fi; done")
    if not re.fullmatch(r"sd[a-z]+59", partition):
        raise ValueError(f"unexpected userdata device: {partition!r}")
    disk = partition[:-2]
    if int(checked(f"blockdev --getsize64 /dev/{disk}")) != plan["disk_bytes"]:
        raise ValueError("disk size mismatch")
    if int(checked(f"blockdev --getss /dev/{disk}")) != plan["sector_bytes"]:
        raise ValueError("disk logical sector mismatch")
    if int(checked(f"cat /sys/class/block/{partition}/start")) * 512 != userdata["first_lba"] * 4096:
        raise ValueError("userdata start mismatch")
    if int(checked(f"blockdev --getsize64 /dev/{partition}")) != userdata["bytes"]:
        raise ValueError("userdata size mismatch")
    checked(f"! grep -q '/dev/{disk}' /proc/mounts")
    if remote_digest(f"sha256sum /dev/{disk}52") != "583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550":
        raise ValueError("original target boot hash mismatch")
    output = checked(f"dd if=/dev/{partition} bs=4096 count=2 2>/dev/null | base64")
    superblocks = base64.b64decode(output, validate=False)
    if len(superblocks) != 8192:
        raise ValueError("truncated F2FS superblocks")
    for offset in (1024, 5120):
        magic = struct.unpack_from("<I", superblocks, offset)[0]
        block_count = struct.unpack_from("<Q", superblocks, offset + 36)[0]
        if magic != 0xF2F52010 or not 0 < block_count * 4096 <= new_userdata["bytes"]:
            raise ValueError(f"F2FS has not been shrunk: magic={magic:x}, blocks={block_count}")
    for block in plan["write_order"]:
        if not re.fullmatch(r"(?:primary|secondary)-(?:array|header)", block["name"]):
            raise ValueError("invalid block name")
        source = args.plan.parent / (block["name"] + ".after.bin")
        payload = source.read_bytes()
        if len(payload) != block["bytes"] or hashlib.sha256(payload).hexdigest() != block["after_sha256"]:
            raise ValueError("local GPT payload mismatch")
        command = (f"dd if=/dev/{disk} bs=4096 skip={block['lba']} "
                   f"count={block['bytes'] // 4096} 2>/dev/null | sha256sum")
        if remote_digest(command) != block["before_sha256"]:
            raise ValueError(f"live GPT differs from backup: {block['name']}")
    print(f"Validated {disk}: original GPT, target boot, unmounted filesystems, shrunk F2FS", flush=True)
    if not args.apply:
        return
    for block in plan["write_order"]:
        remote = "/run/" + block["name"] + ".after.bin"
        shell.push(str(args.plan.parent / (block["name"] + ".after.bin")), remote)
        if remote_digest(f"sha256sum {remote}") != block["after_sha256"]:
            raise ValueError("uploaded payload mismatch")
    for block in plan["write_order"]:
        remote = "/run/" + block["name"] + ".after.bin"
        checked(f"dd if={remote} of=/dev/{disk} bs=4096 seek={block['lba']} "
                f"&& sync && blockdev --flushbufs /dev/{disk}")
        command = (f"dd if=/dev/{disk} bs=4096 skip={block['lba']} "
                   f"count={block['bytes'] // 4096} 2>/dev/null | sha256sum")
        if remote_digest(command) != block["after_sha256"]:
            raise ValueError(f"GPT readback mismatch: {block['name']}")
        print(f"Wrote and verified {block['name']}", flush=True)
    checked(f"blockdev --rereadpt /dev/{disk}")
    for name, number in (("userdata", 59), ("linux", 61)):
        expected = next(part for part in plan["partitions_after"] if part["name"] == name)
        actual = int(checked(f"blockdev --getsize64 /dev/{disk}{number}"))
        if actual != expected["bytes"]:
            raise ValueError(f"reloaded partition size mismatch: {name}")
        print(f"{name}: /dev/{disk}{number}, {actual} bytes", flush=True)
    shell.sock.close()


if __name__ == "__main__":
    main()
