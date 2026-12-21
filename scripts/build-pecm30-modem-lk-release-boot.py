#!/usr/bin/env python3
"""Build a temporary LK-stage modem release boot image for PECM30.

The input is a pinned #303 boot image.  The output keeps the
kernel and ramdisk copies in the already-flashed LK helper, replaces the
header DTB with a 12-byte trampoline that overwrites the helper's retired
tail, and appends the real DTB plus a small Thumb stage.  The stage runs
after LK has disabled MMU/caches/interrupts, copies the real DTB, invokes
the stock LK MD power/release sequence, and then performs the normal ATF
CPU handover.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
INPUT = PROJECT / "artifacts/boot-rootfs-modem-lk-export-20261204.img"
INPUT_SHA256 = "c42084033b38994c3ecb11958296d5a44d43a8238becf1657a5f4cc8022014b3"
SAFE_INPUT = PROJECT / "artifacts/boot-rootfs-vconsole-safe-20261207.img"
SAFE_INPUT_SHA256 = "2486c341e4a4d65ba9b9923cd04aa905a9e5cad0d517ab8165b9e06b7212e9da"
LK_IMAGE = PROJECT / "artifacts/lk-fastboot-boot.img"
LK_SHA256 = "cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15"
STAGE_SOURCE = PROJECT / "scripts/pecm30-modem-lk-stage/stage.S"

PAGE_SIZE = 0x800
DOWNLOAD_BASE = 0x4E000000
HELPER_START = 0x4C4ABC10
HELPER_END = 0x4C4ABD10
TRAMPOLINE_ADDR = 0x4C4ABCBC
STATUS_ADDR = 0x4C5D3800
REAL_DTB_DST = 0x4BC80000
STATUS_MAGIC = 0x4D445354

TRAMPOLINE = bytes.fromhex("014b184700bf00bf")
BOOTSTRAP_SIZE = len(TRAMPOLINE) + 4
LK_EXPORT_NODE = "/reserved-memory/lk-modem-info@4c5d3000"
MD_NC_NODE = "/reserved-memory/md-nc-smem@8e000000"
MD_NC_BASE = 0x8E000000
MD_NC_SIZE = 0xB00000


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


def parse_header(image: bytes) -> dict:
    if len(image) < PAGE_SIZE or image[:8] != b"ANDROID!":
        raise ValueError("input is not an Android boot image")
    kernel_size, kernel_addr = struct.unpack_from("<II", image, 0x08)
    ramdisk_size, ramdisk_addr = struct.unpack_from("<II", image, 0x10)
    second_size, second_addr = struct.unpack_from("<II", image, 0x18)
    tags_addr, page_size, header_version = struct.unpack_from("<III", image, 0x20)
    dtb_size, dtb_addr = struct.unpack_from("<IQ", image, 0x670)
    if page_size != PAGE_SIZE:
        raise ValueError(f"unexpected page size {page_size:#x}")
    if header_version != 2:
        raise ValueError(f"unexpected header version {header_version}")
    if kernel_addr != 0x40000000:
        raise ValueError(f"unexpected kernel address {kernel_addr:#x}")
    if ramdisk_addr != 0x47C80000:
        raise ValueError(f"unexpected ramdisk address {ramdisk_addr:#x}")
    if tags_addr != REAL_DTB_DST or dtb_addr != REAL_DTB_DST:
        raise ValueError("input DTB/tags addresses are not the pinned values")
    if second_size != 0 or second_addr != 0:
        raise ValueError("second stage is not supported")
    kernel_off = PAGE_SIZE
    ramdisk_off = align_up(kernel_off + kernel_size, PAGE_SIZE)
    dtb_off = align_up(ramdisk_off + ramdisk_size, PAGE_SIZE)
    expected_size = align_up(dtb_off + dtb_size, PAGE_SIZE)
    if len(image) != expected_size:
        raise ValueError(f"input size {len(image)} != expected {expected_size}")
    return {
        "kernel_size": kernel_size,
        "kernel_addr": kernel_addr,
        "ramdisk_size": ramdisk_size,
        "ramdisk_addr": ramdisk_addr,
        "tags_addr": tags_addr,
        "page_size": page_size,
        "header_version": header_version,
        "dtb_size": dtb_size,
        "dtb_addr": dtb_addr,
        "kernel_off": kernel_off,
        "ramdisk_off": ramdisk_off,
        "dtb_off": dtb_off,
        "expected_size": expected_size,
    }


def boot_id(kernel: bytes, ramdisk: bytes, second: bytes, dtb: bytes) -> bytes:
    digest = hashlib.sha1()
    for blob in (kernel, ramdisk, second, b"", dtb):
        digest.update(blob)
        digest.update(struct.pack("<I", len(blob)))
    return digest.digest()


def reserve_lk_export(dtb: bytes, work: Path) -> bytes:
    path = work / "real.dtb"
    path.write_bytes(dtb)
    for name in ("#address-cells", "#size-cells"):
        value = subprocess.check_output([
            "fdtget", "-t", "x", str(path), "/reserved-memory", name], text=True).strip()
        if value != "2":
            raise ValueError("unexpected reserved-memory cell format")
    nodes = subprocess.check_output([
        "fdtget", "-l", str(path), "/reserved-memory"], text=True).splitlines()
    if LK_EXPORT_NODE.rsplit("/", 1)[1] in nodes:
        raise ValueError("safe input already contains an LK export node")
    subprocess.run(["fdtput", "-c", str(path), LK_EXPORT_NODE], check=True)
    subprocess.run(["fdtput", "-t", "x", str(path), LK_EXPORT_NODE,
                    "reg", "0", "4c5d3000", "0", "1000"], check=True)
    subprocess.run(["fdtput", str(path), LK_EXPORT_NODE, "no-map"], check=True)
    return path.read_bytes()


def reserve_full_md_smem(dtb: bytes, work: Path) -> bytes:
    path = work / "real.dtb"
    path.write_bytes(dtb)
    observed = subprocess.check_output([
        "fdtget", "-t", "x", str(path), MD_NC_NODE, "reg"], text=True).split()
    if [int(value, 16) for value in observed] != [0, MD_NC_BASE, 0, 0x300000]:
        raise ValueError("safe input NC SMEM reservation differs from the pinned 3 MiB layout")
    compatible = subprocess.check_output([
        "fdtget", "-t", "s", str(path), MD_NC_NODE, "compatible"], text=True).strip()
    properties = subprocess.check_output([
        "fdtget", "-p", str(path), MD_NC_NODE], text=True).splitlines()
    if compatible != "mediatek,ap_md_nc_smem" or "no-map" not in properties or "reusable" in properties:
        raise ValueError("NC SMEM must retain its compatible and nonreusable no-map reservation")
    no_map = subprocess.check_output([
        "fdtget", "-t", "bx", str(path), MD_NC_NODE, "no-map"], text=True).strip()
    if no_map:
        raise ValueError("NC SMEM no-map must be an empty property")
    if "status" in properties:
        status = subprocess.check_output([
            "fdtget", "-t", "s", str(path), MD_NC_NODE, "status"], text=True).strip()
        if status not in {"okay", "ok"}:
            raise ValueError("NC SMEM reservation must be enabled")
    subprocess.run(["fdtput", "-t", "x", str(path), MD_NC_NODE, "reg",
                    "0", f"{MD_NC_BASE:x}", "0", f"{MD_NC_SIZE:x}"], check=True)
    return path.read_bytes()


def enable_radio_policy(header: bytearray, dtb: bytes, work: Path) -> bytes:
    primary = bytes(header[0x40:0x240]).split(b'\0', 1)[0]
    extra = bytes(header[0x260:0x660]).split(b'\0', 1)[0]
    original = (primary + extra).decode('ascii')
    if any(token.startswith('pecm30.radio=') for token in original.split()):
        raise ValueError('input already contains a radio boot policy')
    updated = (original + ' pecm30.radio=1').encode('ascii')
    if len(updated) >= 512 or extra:
        raise ValueError('radio policy exceeds the conservative primary command-line limit')
    path = work / 'real.dtb'
    path.write_bytes(dtb)
    bootargs = subprocess.check_output([
        'fdtget', '-t', 's', str(path), '/chosen', 'bootargs'], text=True).strip()
    if bootargs != original:
        raise ValueError('header and DTB boot arguments disagree')
    subprocess.run(['fdtput', '-t', 's', str(path), '/chosen', 'bootargs', updated.decode('ascii')], check=True)
    header[0x40:0x240] = updated.ljust(512, b'\0')
    return path.read_bytes()


def build_stage(stage_addr: int, real_dtb_src: int, real_dtb_size: int,
                kernel_addr: int, work: Path, skip_release: bool = False) -> bytes:
    obj = work / "stage.o"
    elf = work / "stage.elf"
    binary = work / "stage.bin"
    definitions = [
        f"-DREAL_DTB_SRC={real_dtb_src:#x}",
        f"-DREAL_DTB_SIZE={real_dtb_size:#x}",
        f"-DREAL_DTB_DST={REAL_DTB_DST:#x}",
        f"-DKERNEL_ADDR={kernel_addr:#x}",
        f"-DDTB_DST={REAL_DTB_DST:#x}",
        f"-DSTATUS_ADDR={STATUS_ADDR:#x}",
    ]
    if skip_release:
        definitions.append("-DSKIP_RELEASE=1")
    subprocess.run([
        "clang", "--target=armv7a-none-eabi", "-march=armv7-a", "-mthumb",
        "-x", "assembler-with-cpp", "-c", str(STAGE_SOURCE), "-o", str(obj),
        *definitions,
    ], check=True)
    subprocess.run([
        "ld.lld", "-Ttext", f"{stage_addr:#x}", "--entry=_start",
        "--no-dynamic-linker", "-o", str(elf), str(obj),
    ], check=True)
    subprocess.run(["llvm-objcopy", "-O", "binary", str(elf), str(binary)], check=True)
    data = binary.read_bytes()
    if not data:
        raise ValueError("stage binary is empty")
    if len(data) > 0x10000:
        raise ValueError(f"stage binary is unexpectedly large: {len(data)}")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--safe-rootfs", action="store_true",
                        help="keep safe kernel/ramdisk; reserve LK export RAM and all 11 MiB of MD NC SMEM")
    parser.add_argument("--output", type=Path,
                        default=PROJECT / "out/pecm30-modem-lk-stage-20261204/boot-modem-lk-release.img")
    parser.add_argument("--manifest", type=Path,
                        default=PROJECT / "out/pecm30-modem-lk-stage-20261204/manifest.json")
    parser.add_argument("--skip-release", action="store_true")
    parser.add_argument("--enable-radio", action="store_true",
                        help="opt into ordered no-data startup on the safe full-MD rootfs image")
    args = parser.parse_args()
    if args.enable_radio and (not args.safe_rootfs or args.skip_release):
        raise ValueError('automatic radio requires safe rootfs and actual LK release')
    args.output = args.output.resolve()
    args.manifest = args.manifest.resolve()
    args.output.relative_to(PROJECT)
    args.manifest.relative_to(PROJECT)
    if args.output == args.manifest:
        raise ValueError("output image and manifest must use different paths")

    input_path = SAFE_INPUT if args.safe_rootfs else INPUT
    input_hash = SAFE_INPUT_SHA256 if args.safe_rootfs else INPUT_SHA256
    image = input_path.read_bytes()
    if sha256(image) != input_hash:
        raise ValueError("pinned input boot image SHA256 mismatch")
    if sha256(LK_IMAGE.read_bytes()) != LK_SHA256:
        raise ValueError("pinned LK image SHA256 mismatch")
    header = parse_header(image)

    kernel = image[header["kernel_off"]:header["kernel_off"] + header["kernel_size"]]
    ramdisk = image[header["ramdisk_off"]:header["ramdisk_off"] + header["ramdisk_size"]]
    real_dtb = image[header["dtb_off"]:header["dtb_off"] + header["dtb_size"]]
    if len(kernel) != header["kernel_size"] or len(ramdisk) != header["ramdisk_size"]:
        raise ValueError("payload extraction failed")
    if len(real_dtb) != header["dtb_size"]:
        raise ValueError("DTB extraction failed")
    input_dtb_hash = sha256(real_dtb)

    if args.output.exists() or args.manifest.exists():
        raise FileExistsError("output image or manifest already exists; use new paths")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    output_header = bytearray(image[:PAGE_SIZE])
    if args.safe_rootfs:
        with tempfile.TemporaryDirectory(prefix="lk-export-", dir=args.output.parent) as directory:
            real_dtb = reserve_lk_export(real_dtb, Path(directory))
            real_dtb = reserve_full_md_smem(real_dtb, Path(directory))
            if args.enable_radio:
                real_dtb = enable_radio_policy(output_header, real_dtb, Path(directory))

    real_dtb_src = DOWNLOAD_BASE + header["dtb_off"] + BOOTSTRAP_SIZE
    stage_off = align_up(header["dtb_off"] + BOOTSTRAP_SIZE + len(real_dtb), PAGE_SIZE)
    stage_addr = DOWNLOAD_BASE + stage_off
    if stage_addr < DOWNLOAD_BASE or stage_addr + 0x10000 > 0x52000000:
        raise ValueError("stage address is outside the expected download window")

    with tempfile.TemporaryDirectory(prefix="pecm30-lk-stage-", dir=args.output.parent) as directory:
        stage = build_stage(stage_addr, real_dtb_src, len(real_dtb),
                            header["kernel_addr"], Path(directory),
                            args.skip_release)
    if len(stage) > 0x10000:
        raise ValueError("stage is too large")

    bootstrap = TRAMPOLINE + struct.pack("<I", stage_addr | 1)
    if len(bootstrap) != BOOTSTRAP_SIZE:
        raise ValueError("bootstrap size mismatch")
    if TRAMPOLINE_ADDR < HELPER_START or TRAMPOLINE_ADDR + len(bootstrap) > HELPER_END:
        raise ValueError("trampoline is outside the existing helper")

    struct.pack_into("<I", output_header, 0x18, 0)
    struct.pack_into("<I", output_header, 0x1C, 0)
    struct.pack_into("<I", output_header, 0x20, TRAMPOLINE_ADDR)
    struct.pack_into("<I", output_header, 0x670, len(bootstrap))
    struct.pack_into("<Q", output_header, 0x674, REAL_DTB_DST)
    output_header[0x240:0x260] = boot_id(kernel, ramdisk, b"", bootstrap).ljust(32, b"\0")

    output = bytearray(output_header)
    if len(output) != PAGE_SIZE:
        raise ValueError("header page size mismatch")
    output += kernel
    output += b"\0" * (header["ramdisk_off"] - len(output))
    output += ramdisk
    output += b"\0" * (header["dtb_off"] - len(output))
    if len(output) != header["dtb_off"]:
        raise ValueError("DTB offset mismatch")
    output += bootstrap
    output += real_dtb
    output += b"\0" * (stage_off - len(output))
    if len(output) != stage_off:
        raise ValueError("stage offset mismatch")
    output += stage
    output += b"\0" * (align_up(len(output), PAGE_SIZE) - len(output))

    if output[:8] != b"ANDROID!":
        raise ValueError("output magic mismatch")
    if struct.unpack_from("<I", output, 0x20)[0] != TRAMPOLINE_ADDR:
        raise ValueError("output tags address mismatch")
    if struct.unpack_from("<I", output, 0x670)[0] != len(bootstrap):
        raise ValueError("output DTB size mismatch")
    if output[header["kernel_off"]:header["kernel_off"] + len(kernel)] != kernel:
        raise ValueError("kernel bytes changed")
    if output[header["ramdisk_off"]:header["ramdisk_off"] + len(ramdisk)] != ramdisk:
        raise ValueError("ramdisk bytes changed")
    if output[header["dtb_off"]:header["dtb_off"] + len(bootstrap)] != bootstrap:
        raise ValueError("bootstrap bytes mismatch")
    if output[header["dtb_off"] + len(bootstrap):header["dtb_off"] + len(bootstrap) + len(real_dtb)] != real_dtb:
        raise ValueError("real DTB bytes mismatch")
    if output[stage_off:stage_off + len(stage)] != stage:
        raise ValueError("stage bytes mismatch")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as stream:
        stream.write(output)

    manifest = {
        "input": str(input_path.relative_to(PROJECT)),
        "input_sha256": input_hash,
        "safe_rootfs": args.safe_rootfs,
        "radio_boot_enabled": args.enable_radio,
        "input_dtb_sha256": input_dtb_hash,
        "lk_export_added": args.safe_rootfs,
        "md_nc_reservation_expanded": args.safe_rootfs,
        "md_nc_reservation_size": MD_NC_SIZE if args.safe_rootfs else None,
        "lk_image": str(LK_IMAGE.relative_to(PROJECT)),
        "lk_sha256": LK_SHA256,
        "output": str(args.output.relative_to(PROJECT)),
        "output_sha256": sha256(output),
        "output_bytes": len(output),
        "kernel_size": len(kernel),
        "kernel_addr": f"{header['kernel_addr']:#x}",
        "kernel_sha256": sha256(kernel),
        "ramdisk_size": len(ramdisk),
        "ramdisk_addr": f"{header['ramdisk_addr']:#x}",
        "ramdisk_sha256": sha256(ramdisk),
        "real_dtb_size": len(real_dtb),
        "real_dtb_sha256": sha256(real_dtb),
        "real_dtb_src": f"{real_dtb_src:#x}",
        "real_dtb_dst": f"{REAL_DTB_DST:#x}",
        "trampoline_addr": f"{TRAMPOLINE_ADDR:#x}",
        "trampoline_hex": bootstrap.hex(),
        "stage_addr": f"{stage_addr:#x}",
        "stage_offset": f"{stage_off:#x}",
        "stage_size": len(stage),
        "stage_sha256": sha256(stage),
        "stage_source_sha256": sha256(STAGE_SOURCE.read_bytes()),
        "skip_release": args.skip_release,
        "status_addr": f"{STATUS_ADDR:#x}",
        "status_magic": f"{STATUS_MAGIC:#x}",
        "header_dtb_size": len(bootstrap),
        "header_dtb_addr": f"{REAL_DTB_DST:#x}",
        "download_base": f"{DOWNLOAD_BASE:#x}",
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    with args.manifest.open("x") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(args.output)
    print(f"SHA256 {manifest['output_sha256']}")
    print(f"stage {stage_addr:#x} size {len(stage)} SHA256 {manifest['stage_sha256']}")


if __name__ == "__main__":
    main()
