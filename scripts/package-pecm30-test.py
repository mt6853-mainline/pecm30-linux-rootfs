#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Package a separate RAM-boot experiment from the current build, without flashing."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def call(*args):
    subprocess.run([str(a) for a in args], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", type=Path, action="append", default=[])
    parser.add_argument("--extra-root", type=Path, action="append", default=[],
                        help="merge an additional runtime tree into the test initramfs")
    parser.add_argument("--dtb", type=Path,
                        help="use a separately built diagnostic DTB")
    parser.add_argument("--return-after", type=int, default=300,
                        help="seconds before automatic reboot; 0 keeps the shell up")
    parser.add_argument("--watchdog", type=Path,
                        help="static pecm30-test-watchdog binary for a hardware return deadline")
    parser.add_argument("--gpu-auto", action="store_true",
                        help="load Panfrost and verify offscreen rendering while keeping the native console")
    args = parser.parse_args()
    if args.return_after != 0 and not 30 <= args.return_after <= 1800:
        parser.error("return timer must be 0 (disabled) or between 30 and 1800 seconds")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    build = ROOT / "linux/out/second"
    shutil.copy2(build / "arch/arm64/boot/Image", out / "Image")
    shutil.copy2(args.dtb or build / "arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb",
                 out / "tree.dtb")
    shutil.copy2(build / ".config", out / "kernel.config")
    header = (out / "Image").read_bytes()[:64]
    assert header[56:60] == b"ARM\x64", "Expected an uncompressed ARM64 Image"
    text_offset, image_size = struct.unpack_from("<QQ", header, 8)
    assert text_offset < 0x200000
    stage = out / "initramfs"
    # BusyBox applet symlinks must stay symlinks, including absolute targets.
    shutil.copytree(ROOT / "initramfs", stage, symlinks=True)
    for extra_root in args.extra_root:
        shutil.copytree(extra_root, stage, symlinks=True, dirs_exist_ok=True)
    for extra in args.extra:
        shutil.copy2(extra, stage / "bin" / extra.name)
    if args.watchdog:
        shutil.copy2(args.watchdog, stage / "bin" / "pecm30-test-watchdog")
    if args.gpu_auto:
        helper = stage / "bin" / "pecm30-gpu-auto"
        shutil.copy2(ROOT / "scripts/pecm30-gpu-auto.sh", helper)
        helper.chmod(0o755)
    init = stage / "init"
    marker = 'log "starting main rescue shell on console"'
    text = init.read_text()
    assert text.count(marker) == 1
    if args.gpu_auto:
        text = text.replace(marker,
                            '(/bin/pecm30-gpu-auto > /run/pecm30-gpu-auto.log 2>&1) &\n'
                            + marker)
    if not args.watchdog and args.return_after:
        text = text.replace(marker, f'( sleep {args.return_after}; /bin/busybox reboot -f ) &\n'
                            f'log "test image: automatic return after {args.return_after} seconds"\n'
                            + marker)
    if args.watchdog:
        # Start before mdev and display probing can stall. devtmpfs is mounted.
        before_probe = '/sbin/mdev -s'
        assert text.count(before_probe) == 1
        text = text.replace(before_probe,
                            f'(/bin/pecm30-test-watchdog {args.return_after} || '
                            '/bin/busybox reboot -f) &\n' + before_probe)
        # Normal device_shutdown() can disable the watchdog before DRM stalls.
        # Let hardware perform the return without entering that shutdown path.
        text = text.replace(marker,
                            f'log "hardware watchdog return deadline: {args.return_after} seconds"\n'
                            + marker)
    init.write_text(text)
    call(ROOT / "scripts/build-initramfs.sh", stage, out / "initramfs.cpio.gz")
    size = (out / "initramfs.cpio.gz").stat().st_size
    assert 0 < size < 0x4BC80000 - 0x47C80000, "Initramfs overlaps DTB load address"
    assert max(image_size, (out / "Image").stat().st_size) < 0x47C80000 - (0x40000000 + text_offset)
    dtb = out / "tree.dtb"
    for name, value in [("linux,initrd-start", 0x47C80000),
                        ("linux,initrd-end", 0x47C80000 + size)]:
        call("fdtput", "-t", "x", dtb, "/chosen", name, "0", hex(value))
    bootargs = subprocess.check_output(
        ["fdtget", "-t", "s", str(dtb), "/chosen", "bootargs"], text=True).strip()
    bootargs += " panic=15"
    call("fdtput", "-t", "s", dtb, "/chosen", "bootargs", bootargs)
    call("dtc", "-I", "dtb", "-O", "dtb", "-p", "0x20000",
         "-o", out / "padded.dtb", dtb)
    call("mkbootimg", "--header_version", "2", "--pagesize", "2048",
         "--base", "0x40000000", "--kernel", out / "Image",
         "--kernel_offset", hex(text_offset), "--ramdisk", out / "initramfs.cpio.gz",
         "--ramdisk_offset", "0x07c80000", "--tags_offset", "0x0bc80000",
         "--dtb", out / "padded.dtb", "--dtb_offset", "0x0bc80000",
         "--cmdline", bootargs, "--output", out / "boot.img")
    assert (out / "boot.img").stat().st_size < 128 * 1024 * 1024
    manifest = {p.name: {"bytes": p.stat().st_size,
                         "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                for p in [out / "Image", out / "padded.dtb",
                          out / "initramfs.cpio.gz", out / "boot.img"]}
    manifest["test_options"] = vars(args) | {"output": str(out),
                                           "extra": [str(p) for p in args.extra],
                                           "extra_root": [str(p) for p in args.extra_root],
                                           "watchdog": str(args.watchdog) if args.watchdog else None,
                                           "dtb": str(args.dtb) if args.dtb else None}
    manifest["kernel_load_address"] = hex(0x40000000 + text_offset)
    # New drivers and bindings may still be untracked during bring-up. Include
    # them alongside the tracked diff so the test image has a complete snapshot.
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=ROOT / "linux")
    manifest["untracked_sources"] = {}
    for name in untracked.split(b"\0"):
        if not name:
            continue
        relative = Path(name.decode())
        source = ROOT / "linux" / relative
        target = out / "source-untracked" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
        if source.is_symlink():
            manifest["untracked_sources"][str(relative)] = {"symlink": source.readlink().as_posix()}
        else:
            manifest["untracked_sources"][str(relative)] = {
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (out / "source.patch").write_bytes(subprocess.check_output(["git", "diff"], cwd=ROOT / "linux"))
    print(out / "boot.img")


if __name__ == "__main__":
    main()
