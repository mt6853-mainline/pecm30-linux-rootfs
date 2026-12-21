# PECM30 MT6853 Mainline Boot Bring-up

## Current status — 2026-11-21

This document describes the original boot plan, not the full current hardware
status. The bring-up has far exceeded initial expectations:
- Full Arch Linux ARM userspace with Plasma Mobile 6.8.3 desktop (KWin Wayland + Panfrost hardware acceleration) running on native BOE TV065FHM-NH0 panel at 1080×2400 @ 90 Hz.
- CPU big cores unlocked to 2.40 GHz via MCUPM patch on `/dev/sdc43`, with full 16-step DVFS verified.
- GPU Mali-G57 scaled to 800 MHz (800U) / 950 MHz with active dynamic frequency scaling.
- Wi-Fi connected to WLAN with authentic MAC `02:00:00:00:00:01` from `proinfo`, DHCP assigned IP `192.0.2.154`, internet and pacman downloads fully working.
- Bluetooth factory BD_ADDR `02:00:00:00:00:02` from `proinfo` verified.
- Flashlight (MT6360 dual flash LEDs) and vibrator (MT6359 regulator-haptic) merged into mainline DTS and verified.
See the [hardware status](../HARDWARE_STATUS.md) and
[2026-11-21 bringup milestone report](pecm30-cpu-gpu-wifi-peripherals-20261121.md) for full evidence.
Only temporary boots are used (`fastboot boot`); do not flash `boot` or `recovery` partitions.

## Goal

The first target is not a fully functional phone. It is a reproducible boot:
mainline U-Boot prints over UART, loads a mainline Linux image and device tree,
the kernel reaches userspace, and an initramfs shell is available over the same
UART. Storage, display, touch, modem and power management come later.

## Boot path

1. MediaTek BootROM loads the platform preloader from boot media or performs a
   serial download boot when the device enters BROM mode.
2. The existing PECM30 preloader/LK chain initializes DRAM and provides a
   functional framebuffer and serial console.
3. Replace only the final LK boot stage with mainline U-Boot, or initially let
   LK boot a `boot.img` containing mainline `Image.gz` and
   `mt6853-pecm30.dtb`.
4. U-Boot or LK passes the physical DTB address and command line to Linux.
5. Linux uses an initramfs with BusyBox, starts `/bin/sh` on UART and prints
   its console logs.

For first boot, booting `Image.gz` plus DTB through the existing LK is usually
the fastest experiment. A standalone mainline U-Boot is the better long-term
bootloader because it removes vendor LK quirks from the kernel bring-up path.

## Baseline and references

- Use the latest stable or `master` mainline kernel. MT6853 is marketed as
  Dimensity 720; the MT6853T derivative raises CPU and GPU clocks but shares
  the same basic platform-generation bring-up problem.
- Before inventing a new DT, read vendor Android DT files from the PECM30
  firmware/source dump for exact memory map, UART, eMMC/UFS, PMIC and GPIO
  ownership.
- Compare with the most relevant existing mainline DTS in
  `arch/arm64/boot/dts/mediatek/`. Reuse a nearby SoC DTSI only as a checklist;
  do not assume that a phone DT is source-compatible.
- `mt6853.dtsi` does not exist in current mainline. Do not mistake a generic
  Cortex-A76/A55 Arm DTS for a working MediaTek platform port.

## Minimal kernel configuration

Start with `defconfig`, then add:

```text
CONFIG_ARM=y
CONFIG_ARCH_MEDIATEK=y
CONFIG_SERIAL_8250=y
CONFIG_SERIAL_8250_CONSOLE=y
CONFIG_SERIAL_8250_DW=y
CONFIG_SERIAL_8250_DWLIB=y
CONFIG_MTK_INFRACFG=y
CONFIG_MTK_SCPSYS=y
CONFIG_MTK_SCPSYS_PM_DOMAINS=y
CONFIG_MAILBOX=y
CONFIG_COMMON_CLK_MT6765... relevant MT6853 clock and power drivers
CONFIG_DEVTMPFS=y
CONFIG_DEVTMPFS_MOUNT=y
CONFIG_BLK_DEV_INITRD=y
CONFIG_RD_GZIP=y
CONFIG_TMPFS=y
```

Do not copy this as a final config. Verify each option against the kernel
version and, more importantly, derive the exact clock, PMIC, timer, mailbox and
interrupt-controller nodes from the vendor DT. If the upstream kernel has no
binding or driver for a required MT6853 block, the missing driver—not a missing
DT phandle alone—is the immediate blocker.

## First DT scope

Include only nodes needed to reach an initramfs shell:

- CPU topology, caches, PSCI and PMU interrupt
- physical memory reserved-region map
- ARM timer and interrupt controller
- debug UART with correct alias, clock, pinctrl and console
- SoC bus clock controller and power domains required by UART/timer
- boot storage, initially marked optional and brought up after serial works
- `/chosen`: `stdout-path`, console and earlycon arguments

Keep unsupported phone subsystems `disabled`. A minimal, honest DT is much
easier to debug than a copied downstream DT with dangling phandles.

## Command line

```text
earlycon keep_bootcon console=ttyS0,115200 ignore_loglevel init=/bin/sh
```

With a U-Boot serial driver, `console=ttyMSM0` is not relevant; on MediaTek
DesignWare UART it is normally `ttyS0`. Confirm the device name from the bound
serial driver and DT alias instead of guessing.

## Build artifacts

On AArch64:

```sh
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- defconfig
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j"$(nproc)"
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- dtbs
```

Then package either:

```text
Image.gz + mt6853-pecm30.dtb
Image + mt6853-pecm30.dtb
```

Use an uncompressed `Image` if LK/U-Boot has trouble decompressing `Image.gz`.
Build a tiny BusyBox initramfs statically and verify it first with
`qemu-system-aarch64 -M virt` or by inspecting its `/init` before using it on
the phone.

## Installation and recovery

- Unlock the bootloader and keep a factory boot/recovery image and scatter or
  partition map.
- Never overwrite preloader on the first attempt.
- Use `fastboot -s PECM30TEST000001 boot artifacts/boot-mainline.img` for iterative
  tests. Do not select an arbitrary connected phone or rely on a fixed VID:PID.
- For LK `boot.img`, construct an Android boot image containing kernel, DTB and
  initramfs, then boot it temporarily; retain the original partition contents.
- Installing U-Boot or changing persistent partitions is outside the current
  workflow and requires a separate, explicit decision and recovery plan.
- Keep MediaTek BROM/serial-download recovery available before experimenting.

## UART

Find the MediaTek debug UART exposed by the PCB, usually a 115200 8N1 test pad.
Use a 1.8 V-capable USB serial adapter and a common ground. Do not connect an
RS-232 adapter. Capture BROM/preloader output before enabling kernel output.
The boot log reveals the actual UART, DRAM initialization, boot-media selection
and whether execution reaches Linux.

## Diagnostics

- No UART output: serial polarity, test pad, voltage, preloader, or DRAM issue.
- LK logo or abort then reset: image format, entry point, DTB address or secure
  boot verification issue.
- Kernel starts then dies early: reserved-memory overlap, wrong UART, timer,
  clock or CPU bring-up.
- `Starting kernel...` and silence: console mismatch, wrong DTB, wrong memory
  map, cache/SMP issue, or early exception without `earlycon`.
- Reaches `Run /init`: initramfs is valid; continue with rootfs/storage.

## Practical sequence

1. Open the device and locate the debug UART.
2. Capture the stock Android boot.
3. Extract and inventory the stock boot, DTB, LK and preloader.
4. Build current mainline with a tiny initramfs.
5. Boot the same artifacts temporarily through the target handset's fastboot.
6. Write `mt6853-pecm30.dts` from the vendor DT and a nearby mainline platform.
7. Enable UART, timer, clock and power domains.
8. Confirm earlycon and then `/bin/sh`.
9. Add eMMC/UFS, regulators, USB, buttons and sensors one subsystem at a time.

## Milestone

The first mainline bring-up is complete when this command reaches the shell:

```text
Image + mt6853-pecm30.dtb + BusyBox initramfs -> /bin/sh on UART
```
