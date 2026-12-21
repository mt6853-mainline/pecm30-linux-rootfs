#!/usr/bin/env python3
"""Inspect PECM30 modem boot metadata without powering or contacting the modem."""

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import struct


SERIAL = "PECM30TEST000001"
DT = Path("/sys/firmware/devicetree/base")
TAG_BASE = 0xBFF70000
TAG_SIZE = 0x10000
RESERVATIONS = {
    "md-smem@88000000": (0x88000000, 0x5460000, "mediatek,ap_md_c_smem"),
    "md-nc-smem@8e000000": (0x8E000000, 0xB00000, "mediatek,ap_md_nc_smem"),
    "ccci-tag@bff70000": (TAG_BASE, TAG_SIZE, "mediatek,ccci_tag_mem"),
    "md-usage@e0000000": (0xE0000000, 0x2130000, "mediatek,md_mem_usage"),
    "drdi@e2130000": (0xE2130000, 0x320000, None),
    "md-usage@e2450000": (0xE2450000, 0x10000, "mediatek,md_mem_usage"),
    "md-usage@e3000000": (0xE3000000, 0x150000, "mediatek,md_mem_usage"),
    "md-usage@e4000000": (0xE4000000, 0x78C0000, "mediatek,md_mem_usage"),
    "md-usage@fb180000": (0xFB180000, 0x2180000, "mediatek,md_mem_usage"),
}
HEADER_V1 = struct.Struct("<QII")
HEADER_V2 = struct.Struct("<QIiiiI4i4x")
TAG_V1 = struct.Struct("<16sIII")
TAG_V2 = struct.Struct("<64sIII")
MODEM_INFO = struct.Struct("<QIBbBBII")
SMEM_LAYOUT = struct.Struct("<Q7I4x")
BUFFER_LAYOUT = struct.Struct("<QI4x")
NC_SMEM = struct.Struct("<IIII")
CACHE_SMEM = struct.Struct("<QIII4x")
MPU_LK_PREFIX = struct.Struct("<IIiII4x")


def verify_identity(expected_boot_id=None):
    compatible = (DT / "compatible").read_bytes().split(b"\0")
    if b"oppo,pecm30" not in compatible or b"mediatek,mt6853" not in compatible:
        raise ValueError("not an OPPO PECM30 / MT6853")
    serials = {token.split("=", 1)[1] for token in Path("/proc/cmdline").read_text().split()
               if token.startswith(("androidboot.serialno=", "oplusboot.serialno="))}
    if serials != {SERIAL}:
        raise ValueError("target serial mismatch")
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if expected_boot_id is not None and boot_id != expected_boot_id:
        raise ValueError("boot ID changed")
    return boot_id


def checked_range(base, size):
    if base < 0 or size < 0 or base >= 1 << 64 or base + size > 1 << 64:
        raise ValueError("64-bit address overflow")
    return {"base": hex(base), "size": size, "end_exclusive": hex(base + size)}


def parse_header(raw):
    if len(raw) == HEADER_V1.size:
        base, size, count = HEADER_V1.unpack(raw)
        result = {"version": 1, "count": count}
        tag_format = TAG_V1
    elif len(raw) == HEADER_V2.size:
        base, size, error, version, count, flags, *md_errors = HEADER_V2.unpack(raw)
        if version not in (2, 3):
            raise ValueError(f"unsupported LK tag version {version}")
        result = {"version": version, "count": count, "error": error,
                  "load_flags": flags, "md_errors": md_errors}
        tag_format = TAG_V2
    else:
        raise ValueError("LK header must be 16 or 48 native little-endian bytes")
    result.update(checked_range(base, size))
    if base == 0 or not tag_format.size <= size <= TAG_SIZE:
        raise ValueError("invalid LK tag base or used size")
    if not 1 <= count <= size // tag_format.size:
        raise ValueError("invalid LK tag count")
    return result


def overlaps(first, second):
    return first[0] < second[1] and second[0] < first[1]


def parse_tags(raw, version=3, count=None, used_size=None):
    if version not in (1, 2, 3):
        raise ValueError("unsupported LK tag version")
    tag_format = TAG_V1 if version == 1 else TAG_V2
    limit = len(raw) if used_size is None else used_size
    if not tag_format.size <= limit <= min(len(raw), TAG_SIZE):
        raise ValueError("invalid or truncated tag region")
    maximum = limit // tag_format.size
    if count is not None and not 1 <= count <= maximum:
        raise ValueError("invalid tag count")
    entries = []
    visited = set()
    names = set()
    offset = 0
    terminal = None
    while len(entries) < maximum:
        if offset in visited:
            raise ValueError("tag chain cycle")
        if offset % 4 or offset + tag_format.size > limit:
            raise ValueError("tag header outside region or unaligned")
        visited.add(offset)
        name_raw, data_offset, data_size, next_offset = tag_format.unpack_from(raw, offset)
        if b"\0" not in name_raw:
            raise ValueError(f"tag name is not terminated at {offset:#x} after {len(entries)} tags")
        name_bytes = name_raw.split(b"\0", 1)[0]
        if not re.fullmatch(rb"[A-Za-z0-9_.-]+", name_bytes):
            raise ValueError("invalid or empty tag name")
        name = name_bytes.decode("ascii")
        if name in names:
            raise ValueError("duplicate tag name")
        names.add(name)
        if data_offset > limit or data_size > limit - data_offset:
            raise ValueError(f"payload outside region: {name}")
        if next_offset > limit or next_offset % 4:
            raise ValueError("next tag offset outside region or unaligned")
        payload = raw[data_offset:data_offset + data_size]
        entries.append({"name": name, "header_offset": offset, "data_offset": data_offset,
                        "size": data_size, "next_offset": next_offset,
                        "sha256": hashlib.sha256(payload).hexdigest()})
        reached_count = count is not None and len(entries) == count
        if next_offset == 0:
            terminal = "zero-offset"
        elif next_offset == limit:
            terminal = "region-end"
        elif next_offset + tag_format.size <= limit and not any(
                raw[next_offset:next_offset + tag_format.size]):
            terminal = "zero-header"
        if terminal is not None:
            if count is not None and not reached_count:
                raise ValueError("tag chain terminates before declared count")
            if next_offset and next_offset < max(
                    max(entry["header_offset"] + tag_format.size,
                        entry["data_offset"] + entry["size"]) for entry in entries):
                raise ValueError("terminal offset overlaps tag content")
            break
        if reached_count:
            raise ValueError("tag chain continues beyond declared count")
        offset = next_offset
    else:
        raise ValueError("tag chain has no terminal within region")
    headers = [(entry["header_offset"], entry["header_offset"] + tag_format.size)
               for entry in entries]
    payloads = [(entry["data_offset"], entry["data_offset"] + entry["size"])
                for entry in entries if entry["size"]]
    for index, header in enumerate(headers):
        if any(overlaps(header, other) for other in headers[index + 1:]):
            raise ValueError("overlapping tag headers")
        if any(overlaps(header, payload) for payload in payloads):
            raise ValueError("payload overlaps a tag header")
    for index, payload in enumerate(payloads):
        if any(overlaps(payload, other) for other in payloads[index + 1:]):
            raise ValueError("overlapping tag payloads")
    return {"abi": "v1" if version == 1 else "v2/v3", "count": len(entries),
            "terminal": terminal, "tags": entries}


def decode_layouts(raw, table):
    payloads = {entry["name"]: raw[entry["data_offset"]:entry["data_offset"] + entry["size"]]
                for entry in table["tags"]}
    result = {}
    for name in ("hdr_count", "md1_smem_cahce_offset", "nc_smem_info_ext_num",
                 "retrieve_num", "free_in_kernel", "md_mpu_num"):
        if name in payloads:
            if len(payloads[name]) != 4:
                raise ValueError(f"invalid scalar size: {name}")
            result[name] = struct.unpack("<I", payloads[name])[0]
    if "hdr_count" in result:
        count = result["hdr_count"]
        if not 1 <= count <= 4:
            raise ValueError("invalid modem header count")
        payload = payloads.get("hdr_tbl_inf", b"")
        if len(payload) not in (count * MODEM_INFO.size, 4 * MODEM_INFO.size):
            raise ValueError("modem header table size mismatch")
        modems = []
        for offset in range(0, count * MODEM_INFO.size, MODEM_INFO.size):
            base, size, md_id, error, md_type, version, _, _ = MODEM_INFO.unpack_from(payload, offset)
            if md_id >= 4 or any(entry["id"] == md_id for entry in modems):
                raise ValueError("invalid or duplicate modem ID")
            modems.append({**checked_range(base, size), "id": md_id, "error": error,
                           "type": md_type, "version": version})
        result["modems"] = modems
    if "smem_layout" in payloads:
        payload = payloads["smem_layout"]
        if len(payload) != SMEM_LAYOUT.size:
            raise ValueError("invalid SMEM layout size")
        base, *fields = SMEM_LAYOUT.unpack(payload)
        total = fields[-1]
        smem = checked_range(base, total)
        subranges = []
        for index, name in enumerate(("ap_md1", "ap_md3", "md1_md3")):
            offset, size = fields[index * 2:index * 2 + 2]
            if offset > total or size > total - offset:
                raise ValueError(f"SMEM subrange outside total: {name}")
            smem[name] = {**checked_range(base + offset, size), "offset": offset}
            if size:
                subranges.append((offset, offset + size))
        for index, interval in enumerate(subranges):
            if any(overlaps(interval, other) for other in subranges[index + 1:]):
                raise ValueError("overlapping SMEM subranges")
        result["smem_layout"] = smem
    for name in ("ccb_info", "md1_sib_info"):
        if name in payloads:
            if len(payloads[name]) != BUFFER_LAYOUT.size:
                raise ValueError(f"invalid buffer layout size: {name}")
            result[name] = checked_range(*BUFFER_LAYOUT.unpack(payloads[name]))
    if "udc_layout" in payloads:
        if len(payloads["udc_layout"]) != 8:
            raise ValueError("invalid UDC layout size")
        noncache, cache = struct.unpack("<II", payloads["udc_layout"])
        result["udc_layout"] = {"noncache_size": noncache, "cache_size": cache}
    if "nc_smem_info_ext_num" in result:
        count = result["nc_smem_info_ext_num"]
        payload = payloads.get("nc_smem_info_ext", b"")
        if count > TAG_SIZE // NC_SMEM.size or len(payload) != count * NC_SMEM.size:
            raise ValueError("NC SMEM extension count/size mismatch")
        regions = []
        for offset in range(0, len(payload), NC_SMEM.size):
            ap_offset, md_offset, size, region_id = NC_SMEM.unpack_from(payload, offset)
            if any(region["id"] == region_id for region in regions):
                raise ValueError("duplicate NC SMEM extension ID")
            if ap_offset + size > 1 << 32 or md_offset + size > 1 << 32:
                raise ValueError("NC SMEM extension offset overflow")
            smem = result.get("smem_layout", {}).get("ap_md1")
            if smem and ap_offset + size > smem["size"]:
                raise ValueError("NC SMEM extension outside AP-MD1 layout")
            regions.append({"ap_offset": ap_offset, "md_offset": md_offset,
                            "size": size, "id": region_id})
        result["nc_smem_extensions"] = regions
    if "md1_bank4_cache_info" in payloads:
        payload = payloads["md1_bank4_cache_info"]
        if len(payload) != CACHE_SMEM.size:
            raise ValueError("invalid cache SMEM info size")
        base, md_offset, size, count = CACHE_SMEM.unpack(payload)
        cache = {**checked_range(base, size), "md_offset": md_offset, "count": count}
        payload = payloads.get("md1_bank4_cache_layout", b"")
        if count > TAG_SIZE // CACHE_SMEM.size or len(payload) != count * CACHE_SMEM.size:
            raise ValueError("cache SMEM layout count/size mismatch")
        regions = []
        for offset in range(0, len(payload), CACHE_SMEM.size):
            address, region_offset, region_size, region_id = CACHE_SMEM.unpack_from(payload, offset)
            if region_offset > size or region_size > size - region_offset:
                raise ValueError("cache SMEM item outside parent")
            if any(region["id"] == region_id for region in regions):
                raise ValueError("duplicate cache SMEM item ID")
            regions.append({**checked_range(address, region_size),
                            "md_offset": region_offset, "id": region_id})
        cache["regions"] = regions
        result["cache_smem"] = cache
    if "retrieve_num" in result:
        count = result["retrieve_num"]
        if count > TAG_SIZE // 16:
            raise ValueError("invalid retrieve count")
        retrieved = []
        for index in range(count):
            payload = payloads.get(f"retrieve{index}", b"")
            if len(payload) != 16:
                raise ValueError("retrieve payload missing or wrong size")
            retrieved.append(checked_range(*struct.unpack("<QQ", payload)))
        result["retrieved_ranges"] = retrieved
    if "md1_chk" in payloads:
        payload = payloads["md1_chk"]
        if len(payload) < 16 or payload[:12] != b"CHECK_HEADER":
            raise ValueError("invalid modem check-header magic or length")
        result["md1_check_header"] = {"magic_valid": True,
                                       "version": struct.unpack_from("<I", payload, 12)[0],
                                       "size": len(payload)}
    if "md_mpu_num" in result:
        count = result["md_mpu_num"]
        payload = payloads.get("md_mpu_inf", b"")
        if count > 32 or len(payload) != count * MPU_LK_PREFIX.size:
            raise ValueError("MT6853 LK MPU count/24-byte size mismatch")
        regions = []
        for offset in range(0, len(payload), MPU_LK_PREFIX.size):
            start, end, region_id, permission_low, permission_high = MPU_LK_PREFIX.unpack_from(payload, offset)
            if end < start or not 0 <= region_id < 32:
                raise ValueError("invalid LK MPU range or region ID")
            if any(region["id"] == region_id for region in regions):
                raise ValueError("duplicate LK MPU region ID")
            regions.append({**checked_range(start, end - start + 1), "id": region_id,
                            "permission_words": [hex(permission_low), hex(permission_high)]})
        result["mpu_layout"] = {"record_stride": MPU_LK_PREFIX.size,
                                "opaque_tail_bytes_per_record": 4,
                                "permissions_applied": False, "regions": regions}
    return result


def inspect_bytes(raw, header=None):
    result = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
              "all_zero": not any(raw), "all_ff": all(value == 255 for value in raw),
              "authority": "header-constrained" if header else "untrusted-v2/v3-inference",
              "freshness_verified": False, "modem_start_authorized": False}
    try:
        table = parse_tags(raw, header["version"] if header else 3,
                           header["count"] if header else None,
                           header["size"] if header else None)
        result.update(table)
        result["decoded"] = decode_layouts(raw, table)
        result["valid"] = True
    except ValueError as error:
        result["valid"] = False
        result["error"] = str(error)
    return result


def layout_coverage(inspection, reservations=None):
    result = {}
    decoded = inspection.get("decoded", {})
    reservations = RESERVATIONS if reservations is None else reservations
    for name, layout in (("ap_md1_noncache", decoded.get("smem_layout", {}).get("ap_md1")),
                         ("cache", decoded.get("cache_smem")), ("ccb", decoded.get("ccb_info"))):
        if not layout:
            continue
        start, end = int(layout["base"], 16), int(layout["end_exclusive"], 16)
        cursor = start
        gaps = []
        for base, size, _ in sorted(reservations.values()):
            if base >= end or base + size <= cursor:
                continue
            if base > cursor:
                gaps.append(checked_range(cursor, base - cursor))
            cursor = max(cursor, min(end, base + size))
        if cursor < end:
            gaps.append(checked_range(cursor, end - cursor))
        result[name] = {"fully_covered": not gaps, "unreserved_gaps": gaps}
    return result


def optional_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def inventory():
    reserved = DT / "reserved-memory"
    if (reserved / "#address-cells").read_bytes() != struct.pack(">I", 2) or (
            reserved / "#size-cells").read_bytes() != struct.pack(">I", 2):
        raise ValueError("unexpected reserved-memory cell format")
    if (reserved / "ranges").read_bytes():
        raise ValueError("translated reserved-memory is not supported")
    regions = {}
    for name, (base, size, expected_compatible) in RESERVATIONS.items():
        node = reserved / name
        compatible = optional_bytes(node / "compatible") or b""
        raw_reg = optional_bytes(node / "reg")
        regions[name] = {
            **checked_range(base, size),
            "observed_reg": checked_range(*struct.unpack(">QQ", raw_reg)) if raw_reg is not None and len(raw_reg) == 16 else None,
            "reg_matches": raw_reg == struct.pack(">QQ", base, size),
            "no_map": optional_bytes(node / "no-map") == b"",
            "reusable": (node / "reusable").exists(),
            "available": optional_bytes(node / "status") in (None, b"okay\0", b"ok\0"),
            "compatible": [value.decode("ascii") for value in compatible.split(b"\0") if value],
            "expected_compatible": expected_compatible,
        }
    header = None
    header_property = None
    for name in ("ccci,modem_info_v2", "ccci,modem_info"):
        raw = optional_bytes(DT / "chosen" / name)
        if raw is not None:
            expected_size = HEADER_V2.size if name.endswith("_v2") else HEADER_V1.size
            if len(raw) != expected_size:
                raise ValueError("live header property has wrong ABI size")
            header = parse_header(raw)
            header_property = name
            break
    return {"reservations": regions, "header_property": header_property, "header": header}


def validate_iomem(text, start=TAG_BASE, size=TAG_SIZE):
    end = start + size
    covered = []
    for line in text.splitlines():
        match = re.fullmatch(r"\s*([0-9a-fA-F]+)-([0-9a-fA-F]+)\s*:\s*(.*?)\s*", line)
        if match is None:
            continue
        first, last = int(match[1], 16), int(match[2], 16)
        if last < first:
            raise ValueError("invalid iomem range")
        if not overlaps((first, last + 1), (start, end)):
            continue
        if match[3] == "System RAM":
            raise ValueError("tag area overlaps System RAM")
        if match[3] != "reserved":
            raise ValueError("tag area has unexpected iomem owner")
        covered.append((first, last + 1))
    cursor = start
    for first, last in sorted(covered):
        if first > cursor:
            break
        cursor = max(cursor, last)
    if cursor < end:
        raise ValueError("tag area not fully reserved in root iomem (or addresses masked)")


def validate_tag_access(snapshot, iomem):
    region = snapshot["reservations"]["ccci-tag@bff70000"]
    if not region["reg_matches"] or not region["no_map"] or region["reusable"] or not region["available"]:
        raise ValueError("tag reservation is missing, changed, reusable, or disabled")
    header = snapshot["header"]
    if header is not None and int(header["base"], 16) != TAG_BASE:
        raise ValueError("live header points outside the fixed PECM30 tag region")
    validate_iomem(iomem)


def read_tag_memory(snapshot, expected_boot_id):
    verify_identity(expected_boot_id)
    validate_tag_access(snapshot, Path("/proc/iomem").read_text())
    descriptor = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, TAG_SIZE, offset=TAG_BASE, access=mmap.ACCESS_READ) as region:
            raw = region[:]
            if raw != region[:]:
                raise ValueError("tag region changed during read")
    finally:
        os.close(descriptor)
    verify_identity(expected_boot_id)
    return raw


def save_private(path, raw):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(raw)


def read_bounded(path, maximum):
    with path.open("rb") as source:
        raw = source.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError(f"input larger than {maximum} bytes")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id")
    parser.add_argument("--inspect-tags", action="store_true", help="read only the fixed 64 KiB reserved tag RAM")
    parser.add_argument("--save-tags", type=Path, help="exclusive new 0600 evidence file; requires --inspect-tags")
    parser.add_argument("--tags-file", type=Path, help="offline tag parsing; never accesses the device")
    parser.add_argument("--header-file", type=Path, help="offline native LE header; never treated as live boot evidence")
    arguments = parser.parse_args()
    if arguments.tags_file and (arguments.inspect_tags or arguments.save_tags or arguments.expect_boot_id):
        parser.error("offline input cannot be combined with live options")
    if arguments.header_file and not arguments.tags_file:
        parser.error("--header-file requires --tags-file")
    if arguments.save_tags and not arguments.inspect_tags:
        parser.error("--save-tags requires --inspect-tags")
    if arguments.inspect_tags and not arguments.expect_boot_id:
        parser.error("--inspect-tags requires --expect-boot-id")
    try:
        if arguments.tags_file:
            header = parse_header(read_bounded(arguments.header_file, HEADER_V2.size)) if arguments.header_file else None
            result = {"mode": "offline", "header": header,
                      "header_origin": "offline-reference" if header else "absent",
                      "tag_memory_read": False,
                      "inspection": inspect_bytes(read_bounded(arguments.tags_file, TAG_SIZE), header)}
            result["expected_board_layout_coverage"] = layout_coverage(result["inspection"])
        else:
            boot_id = verify_identity(arguments.expect_boot_id)
            result = {"mode": "live-read-only", "serial": SERIAL, "boot_id": boot_id,
                      "kernel": os.uname().release, **inventory(), "tag_memory_read": False}
            if arguments.inspect_tags:
                raw = read_tag_memory(result, boot_id)
                result["tag_memory_read"] = True
                if arguments.save_tags:
                    save_private(arguments.save_tags, raw)
                    result["saved_tags"] = str(arguments.save_tags)
                result["inspection"] = inspect_bytes(raw, result["header"])
                result["expected_board_layout_coverage"] = layout_coverage(result["inspection"])
            verify_identity(boot_id)
        result.update({"modem_start_authorized": False, "modem_register_access": False,
                       "nv_access": False, "radio_commands_sent": False})
        print(json.dumps(result, indent=2), flush=True)
        if result.get("inspection", {}).get("valid") is False:
            parser.exit(1)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Modem metadata inspection failed: {error}\n")


if __name__ == "__main__":
    main()
