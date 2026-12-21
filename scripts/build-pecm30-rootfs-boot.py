#!/usr/bin/env python3
"""Package a PECM30 rootfs image or an isolated BusyBox USB diagnostic image."""

import argparse
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile


PROJECT = Path(__file__).resolve().parents[1]

# Applets used by the pre-rootfs BusyBox scripts. This BusyBox build has no
# --install support, so the ramdisk must contain explicit applet symlinks.
BUSYBOX_APPLETS = (
    "blkid", "cat", "cp", "date", "dmesg", "getty", "grep", "insmod",
    "ln", "mkdir", "mknod", "mount", "pgrep", "pkill", "rmmod", "sed", "seq",
    "setsid", "sh", "sleep", "switch_root", "sync", "tail", "tee", "tr",
)


def run(*arguments, **kwargs):
    return subprocess.run([str(argument) for argument in arguments], check=True, **kwargs)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_power_supplies(dtb):
    regulators = "/soc/pwrap@10026000/pmic/regulators"
    imu = "/soc/spi@11012000/imu@0"

    def cells(node, name):
        result = subprocess.run(["fdtget", "-t", "u", str(dtb), node, name],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"DTB missing {node}/{name}; rebuild the board DTB")
        return [int(value) for value in result.stdout.split()]

    vio18 = cells(f"{regulators}/ldo_vio18", "phandle")
    for supply in ("vdd-supply", "vddio-supply"):
        if cells(imu, supply) != vio18:
            raise ValueError(f"DTB {imu}/{supply} must reference vio18")
    cells(f"{regulators}/ldo_vrf12", "regulator-always-on")
    gpu_core = cells(f"{regulators}/buck_vproc1", "phandle")
    gpu_sram = cells(f"{regulators}/ldo_vsram_md", "phandle")
    domains = "/soc/syscon@10006000/power-controller/power-domain@0"
    if cells(domains, "domain-supply") != gpu_core or cells(
            domains + "/power-domain@1", "domain-supply") != gpu_sram:
        raise ValueError("DTB GPU power domains must own VPROC1 and VSRAM_MD")
    for node, partner in (("buck_vproc1", gpu_sram), ("ldo_vsram_md", gpu_core)):
        if cells(f"{regulators}/{node}", "regulator-coupled-with") != partner or cells(
                f"{regulators}/{node}", "regulator-coupled-max-spread") != [6250]:
            raise ValueError("DTB GPU rails must have reciprocal 6250uV coupling")
    for name, expected in (("regulator-min-microvolt", 750000),
                           ("regulator-max-microvolt", 831250)):
        if cells(f"{regulators}/ldo_vsram_md", name) != [expected]:
            raise ValueError("DTB GPU SRAM voltage bounds must be 750000..831250uV")
    for rail in ("vcn33_1", "vcn33_2"):
        node = f"{regulators}/ldo_{rail}"
        for name, expected in (("regulator-min-microvolt", 2800000),
                               ("regulator-max-microvolt", 3500000)):
            if cells(node, name) != [expected]:
                raise ValueError(f"DTB {rail}/{name} must be {expected}")


def package_firmware(source, work, busybox_usb=False, busybox_init=None):
    tree = work / "ramdisk"
    shutil.copytree(source, tree / "lib/firmware", symlinks=True)
    init = PROJECT / "scripts/pecm30-busybox-usb-init" if busybox_usb else busybox_init
    if init is not None:
        binary = PROJECT / "initramfs/bin/busybox"
        with binary.open("rb") as stream:
            header = stream.read(64)
        if len(header) != 64 or header[:6] != b"\x7fELF\x02\x01" or (
                struct.unpack_from("<H", header, 18)[0] != 183):
            raise ValueError("BusyBox must be an AArch64 ELF executable")
        program_headers = run("readelf", "-l", binary, capture_output=True, text=True).stdout
        if "INTERP" in program_headers:
            raise ValueError("BusyBox must be statically linked")
        (tree / "bin").mkdir()
        shutil.copy2(binary, tree / "bin/busybox")
        for applet in BUSYBOX_APPLETS:
            (tree / "bin" / applet).symlink_to("busybox")
        shutil.copy2(init, tree / "init")
        (tree / "init").chmod(0o755)
    entries = [".", *sorted(str(path.relative_to(tree)) for path in tree.rglob("*"))]
    timestamp = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    for entry in entries:
        os.utime(tree / entry, (timestamp, timestamp), follow_symlinks=False)
    names = b"\0".join(os.fsencode(entry) for entry in entries) + b"\0"
    archive = work / "early-firmware.cpio.gz"
    with tempfile.TemporaryFile(dir=work) as uncompressed:
        run("cpio", "--null", "--create", "--format=newc", "--owner=0:0",
            "--reproducible", input=names, stdout=uncompressed, cwd=tree)
        uncompressed.seek(0)
        with archive.open("wb") as output:
            with gzip.GzipFile(filename="", fileobj=output, mode="wb", mtime=0) as compressed:
                shutil.copyfileobj(uncompressed, compressed)
    return archive


def ensure_debug_shell_safety(cmdline):
    """Keep debug-shell from making vconsole-setup wait forever."""
    if "systemd.debug_shell=" not in cmdline:
        return cmdline
    mask = "systemd.mask=systemd-vconsole-setup.service"
    if mask in cmdline:
        return cmdline
    return f"{cmdline} {mask}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root-partlabel", required=True)
    parser.add_argument("--kernel-out", type=Path, default=PROJECT / "linux/out/second")
    parser.add_argument("--firmware-dir", type=Path,
                        default=(Path(os.environ["PECM30_FIRMWARE_DIR"])
                                 if os.environ.get("PECM30_FIRMWARE_DIR") else None),
                        help="early-boot firmware tree (default: $PECM30_FIRMWARE_DIR; "
                             "empty lib/firmware when unset)")
    parser.add_argument("--dtb", type=Path)
    parser.add_argument("--gzip-kernel", action="store_true")
    parser.add_argument("--max-image-bytes", type=int)
    parser.add_argument("--systemd-unit", choices=(
        "multi-user.target", "graphical.target", "pecm30-early-usb.service"),
        help="use pecm30-early-usb.service to isolate USB without normal initialization")
    parser.add_argument("--debug-shell", action="store_true")
    parser.add_argument("--busybox-usb", action="store_true",
                        help="use only a RAM BusyBox init and ACM shell, without mounting rootfs")
    parser.add_argument("--busybox-init", type=Path,
                        help="use a static BusyBox init script that mounts and switches to the rootfs")
    parser.add_argument("--early-usb", action="store_true",
                        help="start an independent USB gadget unit before sysinit for diagnosis")
    parser.add_argument("--cmdline-extra", default="")
    args = parser.parse_args()
    if args.busybox_usb and args.busybox_init:
        parser.error("--busybox-usb and --busybox-init are mutually exclusive")
    if (args.busybox_usb or args.busybox_init) and (
            args.systemd_unit or args.debug_shell or args.early_usb):
        parser.error("BusyBox init cannot be combined with systemd boot options")
    if args.systemd_unit == "pecm30-early-usb.service" and not (
            args.early_usb and args.debug_shell):
        parser.error("minimal USB boot requires --early-usb and --debug-shell")
    if args.max_image_bytes is not None and args.max_image_bytes <= 0:
        parser.error("maximum image size must be positive")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.root_partlabel):
        parser.error("invalid root partition label")
    if args.busybox_init is not None and not args.busybox_init.is_file():
        parser.error(f"missing BusyBox init script: {args.busybox_init}")
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error("output must be a new file")
    manifest = output.with_suffix(output.suffix + ".json")
    if manifest.exists() or manifest.is_symlink():
        parser.error("output manifest already exists")
    kernel_out = args.kernel_out.resolve()
    kernel = kernel_out / "arch/arm64/boot/Image"
    source_dtb = args.dtb or kernel_out / "arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb"
    firmware = args.firmware_dir
    if firmware is not None:
        firmware = firmware.resolve()
        if not firmware.is_dir():
            parser.error(f"missing firmware directory: {firmware}")
    for source in (kernel, source_dtb, kernel_out / ".config"):
        if not source.is_file():
            parser.error(f"missing input: {source}")
    compatible = subprocess.check_output(
        ["fdtget", "-t", "s", str(source_dtb), "/", "compatible"], text=True).split()
    if "oppo,pecm30" not in compatible:
        parser.error("DTB must target oppo,pecm30")
    try:
        validate_power_supplies(source_dtb)
    except ValueError as error:
        parser.error(str(error))
    configuration = (kernel_out / ".config").read_text()
    required_options = ["BLK_DEV_INITRD", "MTK_REGULATOR_COUPLER"]
    if args.busybox_usb:
        required_options += ["DEVTMPFS", "PROC_FS", "SYSFS", "USB_CONFIGFS", "USB_CONFIGFS_ACM"]
    elif args.busybox_init:
        required_options += ["DEVTMPFS", "PROC_FS", "SYSFS", "CONFIGFS_FS", "USB_CONFIGFS",
                             "USB_CONFIGFS_ACM", "EXT4_FS", "SCSI_UFSHCD",
                             "SCSI_UFS_MEDIATEK", "BLK_DEV_SD"]
    else:
        required_options += ["EXT4_FS", "SCSI_UFSHCD", "SCSI_UFS_MEDIATEK", "BLK_DEV_SD"]
    for option in required_options:
        if f"CONFIG_{option}=y\n" not in configuration:
            parser.error(f"kernel requires CONFIG_{option}=y")
    with kernel.open("rb") as stream:
        header = stream.read(64)
    if len(header) != 64 or header[56:60] != b"ARM\x64":
        parser.error("kernel must be an uncompressed ARM64 Image")
    text_offset, image_size = struct.unpack_from("<QQ", header, 8)
    if 0x40000000 + text_offset + max(image_size, kernel.stat().st_size) >= 0x47C80000:
        parser.error("kernel overlaps ramdisk load address")
    cmdline = "earlycon console=ttyS0,921600n1 console=tty0 consoleblank=0 "
    if args.busybox_usb:
        cmdline += "rdinit=/init clk_ignore_unused log_buf_len=8M"
    elif args.busybox_init:
        cmdline += (f"root=PARTLABEL={args.root_partlabel} rootfstype=ext4 rootwait rw "
                    "rdinit=/init clk_ignore_unused log_buf_len=8M")
    else:
        cmdline += (f"root=PARTLABEL={args.root_partlabel} rootfstype=ext4 rootwait rw "
                    "init=/sbin/init clk_ignore_unused log_buf_len=8M")
    if args.systemd_unit:
        cmdline += f" systemd.unit={args.systemd_unit}"
    if args.debug_shell:
        dropin = base64.b64encode(
            b"[Unit]\nStartLimitIntervalSec=0\n[Service]\nRestartSec=1s\n").decode()
        cmdline += (" systemd.debug_shell=ttyGS0"
                    " systemd.mask=serial-getty@ttyGS0.service"
                    # debug-shell.service keeps an flock on /dev/console for its
                    # whole lifetime, so vconsole-setup would block forever.
                    " systemd.mask=systemd-vconsole-setup.service"
                    " systemd.set_credential_binary="
                    f"systemd.unit-dropin.debug-shell.service:{dropin}")
    if args.early_usb:
        early_unit = base64.b64encode(
            b"[Unit]\nDescription=PECM30 early USB\nDefaultDependencies=no\n"
            b"Wants=sys-kernel-config.mount\nAfter=sys-kernel-config.mount\n"
            b"Conflicts=shutdown.target\nBefore=sysinit.target shutdown.target\n"
            b"[Service]\nType=oneshot\nRemainAfterExit=yes\n"
            b"ExecStart=/bin/bash -ex /usr/local/sbin/pecm30-usb-gadget start\n"
            b"ExecStop=/usr/local/sbin/pecm30-usb-gadget stop\n"
            b"TimeoutStartSec=35\nTimeoutStopSec=5\n"
            b"StandardOutput=journal+console\n").decode()
        cmdline += " systemd.mask=pecm30-usb-gadget.service"
        if args.systemd_unit != "pecm30-early-usb.service":
            cmdline += " systemd.wants=pecm30-early-usb.service"
        cmdline += (" systemd.set_credential_binary="
                    f"systemd.extra-unit.pecm30-early-usb.service:{early_unit}")
    if args.cmdline_extra:
        cmdline += " " + args.cmdline_extra
    # --cmdline-extra may enable debug-shell without going through
    # --debug-shell. debug-shell holds an flock on /dev/console for its whole
    # lifetime, so vconsole-setup would otherwise block forever.
    cmdline = ensure_debug_shell_safety(cmdline)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pecm30-rootfs-boot-", dir=output.parent) as directory:
        work = Path(directory)
        payload = kernel
        if args.gzip_kernel:
            payload = work / "Image.gz"
            with kernel.open("rb") as source, payload.open("wb") as destination:
                with gzip.GzipFile(filename="", fileobj=destination, mode="wb", mtime=0) as compressed:
                    shutil.copyfileobj(source, compressed)
        if firmware is None:
            firmware = work / "empty-firmware"
            firmware.mkdir()
            print("warning: no --firmware-dir or PECM30_FIRMWARE_DIR; "
                  "packaging empty lib/firmware", file=sys.stderr)
        ramdisk = package_firmware(firmware, work, args.busybox_usb, args.busybox_init)
        if ramdisk.stat().st_size >= 0x4BC80000 - 0x47C80000:
            parser.error("ramdisk overlaps DTB load address")
        dtb = work / "tree.dtb"
        shutil.copy2(source_dtb, dtb)
        run("fdtput", "-t", "s", dtb, "/chosen", "bootargs", cmdline)
        run("fdtput", "-t", "x", dtb, "/chosen", "linux,initrd-start", "0", "47c80000")
        run("fdtput", "-t", "x", dtb, "/chosen", "linux,initrd-end", "0",
            f"{0x47C80000 + ramdisk.stat().st_size:x}")
        padded = work / "padded.dtb"
        run("dtc", "-I", "dtb", "-O", "dtb", "-p", "0x20000", "-o", padded, dtb)
        boot = work / "boot.img"
        run("mkbootimg", "--header_version", "2", "--pagesize", "2048",
            "--base", "0x40000000", "--kernel", payload, "--kernel_offset", hex(text_offset),
            "--ramdisk", ramdisk, "--ramdisk_offset", "0x07c80000",
            "--tags_offset", "0x0bc80000", "--dtb", padded, "--dtb_offset", "0x0bc80000",
            "--cmdline", cmdline, "--output", boot)
        with boot.open("rb") as stream:
            boot_header = stream.read(44)
        if boot_header[:8] != b"ANDROID!" or struct.unpack_from("<I", boot_header, 40)[0] != 2:
            raise RuntimeError("invalid Android boot v2 header")
        if args.max_image_bytes is not None and boot.stat().st_size > args.max_image_bytes:
            parser.error(f"boot image is {boot.stat().st_size} bytes, exceeds {args.max_image_bytes}")
        metadata = {
            "device": "pecm30", "root_partlabel": args.root_partlabel,
            "kernel_release": (kernel_out / "include/config/kernel.release").read_text().strip(),
            "cmdline": cmdline,
            "early_firmware_only": not (args.busybox_usb or args.busybox_init),
            "busybox_usb_diagnostic": args.busybox_usb,
            "busybox_init": str(args.busybox_init) if args.busybox_init else None,
            "kernel_sha256": digest(kernel), "kernel_config_sha256": digest(kernel_out / ".config"),
            "kernel_compression": "gzip" if args.gzip_kernel else "none",
            "kernel_payload_sha256": digest(payload), "boot_bytes": boot.stat().st_size,
            "dtb_sha256": digest(padded), "ramdisk_sha256": digest(ramdisk),
            "source_dtb_sha256": digest(source_dtb),
            "boot_sha256": digest(boot),
        }
        with output.open("xb") as stream, boot.open("rb") as source:
            shutil.copyfileobj(source, stream)
        manifest.write_text(json.dumps(metadata, indent=2) + "\n")
    print(output)
    print(f"SHA256 {metadata['boot_sha256']}")


if __name__ == "__main__":
    main()
