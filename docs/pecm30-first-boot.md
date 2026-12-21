# PECM30 first mainline boot artifact

## Current build

The diagnostic payload uses upstream Linux `v7.3`, a modular MT6853
SoC/board device tree (`mt6853.dtsi` + `mt6853-pecm30.dts`), and an enhanced
BusyBox initramfs with USB Gadget (ACM+ECM) and SimpleDRM framebuffer console.
It intentionally does not use Caihong firmware or Qualcomm drivers.  Stock LK
is only a temporary diagnostic launcher, not the intended long-term bootloader.

Boot chain:

```text
BROM -> stock preloader/ATF/LK -> Android boot v2 -> mainline Image.gz -> SimpleDRM / BusyBox
```

## Evidence

Root ADB provided the authoritative runtime FDT and command line:

* `device-info/runtime-dt/fdt`
* `device-info/runtime-dt/runtime.dts`
* `device-info/runtime-dt/cmdline.txt`

The runtime FDT confirmed the stock/LK reservations, which are fully mirrored in
`mt6853-pecm30.dts`:

* RAM console: `0x4d000000/0x10000`
* pstore region: `0x4d010000/0xe0000` (console `0x40000`, pmsg `0x10000`)
* ATF reservation: `0x4ce00000/0x200000` (prevents PSCI memory corruption)
* TEE reservations: `0x7c100000/0x3b00000`, `0x7fc00000/0x200000`
* SPM, SSPM, MCUPM, ADSP, Modem (MD), and DRAMC calibration reservations
* LK framebuffer range: `0x7a210000/0x1df0000` (1080x2400 panel)

Because this phone has no connected UART:
1. Stock pstore region is declared in mainline DT as a compatible `ramoops` node
   with the identical console/pmsg layout.
2. A `simple-framebuffer` node at `0x7a210000` combined with `CONFIG_DRM_SIMPLEDRM=y`
   outputs the kernel console and Tux logo directly onto the device display.
3. MediaTek Watchdog is enabled (`CONFIG_MEDIATEK_WATCHDOG=y`) to service the
   hardware watchdog armed by LK and prevent spurious resets.
4. The initramfs configures a USB composite gadget (ACM serial on `/dev/ttyGS0`
   and ECM Ethernet at `192.168.42.1` with a port 23 shell) in the background
   whenever UDC becomes available, without blocking the console.

## Automated Build & Packaging

Run the all-in-one packaging script:

```sh
scripts/build-pecm30-boot.sh
```

Or manually perform individual steps:

Kernel (use absolute `O=` paths consistently):

```sh
make -C linux \
  O="${KERNEL_OUT}" \
  ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- Image.gz dtbs
```

Set `KERNEL_OUT` to the kernel output directory, for example
`$PWD/linux/out/second`. The kernel tree is maintained in the separate
`mt6853-mainline/linux` repository.

The base configuration is stored as `artifacts/pecm30-v7.3.config`.  The final
built configuration is `linux/out/second/.config`.  In addition to ARM64,
GIC/PSCI, the ARM timer, MTK UART, initramfs and RAM pstore, it enables
`CONFIG_MEDIATEK_WATCHDOG=y`, `CONFIG_DRM_SIMPLEDRM=y`, `CONFIG_SYSFB_SIMPLEFB=y`,
`SCSI_UFS_MEDIATEK=y`, MTU3/XHCI, USB configfs, MTK MMC and the MTK XS-PHY.

Build the initramfs with:

```sh
scripts/build-initramfs.sh initramfs out/pecm30-initramfs.cpio.gz
```

Package:

```sh
mkbootimg --header_version 2 --pagesize 2048 \
  --kernel linux/out/second/arch/arm64/boot/Image.gz \
  --dtb linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb \
  --ramdisk out/pecm30-initramfs.cpio.gz \
  --cmdline 'console=ttyS0,921600n1 console=tty0 rdinit=/init ignore_loglevel clk_ignore_unused ramoops.mem_address=0x4d010000 ramoops.mem_size=0xe0000 ramoops.console_size=0x40000 ramoops.pmsg_size=0x10000' \
  --base 0x40000000 --kernel_offset 0x00080000 \
  --ramdisk_offset 0x07c80000 --tags_offset 0x0bc80000 \
  --dtb_offset 0x0bc80000 \
  --output artifacts/boot-mainline.img
```

The addresses are copied from the stock boot image, verified with
`unpack_bootimg`.  After rebuilding, inspect the image and confirm:

```text
kernel load address: 0x40080000
ramdisk load address: 0x47c80000
tags/dtb address: 0x4bc80000
header version: 2
```

## Interpreting a no-UART boot

After a `fastboot boot` test returns to Android, collect:

```sh
adb shell su -c 'cat /proc/cmdline'
adb shell su -c 'ls -la /sys/fs/pstore'
adb shell su -c 'cat /sys/fs/pstore/console-ramoops*'
adb shell su -c 'cat /sys/fs/pstore/pmsg-ramoops*'
```

Interpret the evidence conservatively:

* No mainline console text and unchanged stock text: Linux probably did not
  initialize or overwrite the pstore region, so the failure is at or before
  early kernel start.
* Mainline console text ending abruptly: Linux reached the corresponding
  initialization step; use the last messages and reboot reason to narrow the
  failure.
* `[pecm30-init] initramfs reached`: the payload, DTB, memory setup, serial
  console setup and initramfs unpacking all worked enough to enter userspace.
* `[pecm30-init] pstore mounted`: the ramoops node was accepted and pstore was
  mounted by init.

## Test and recover

### Device firmware state

On 2026-10-26 the active `boot` partition was re-read directly from the device.
It is Android 12 / 2024-07 and differs from both the Android 11 OFP boot image
and the earlier backup:

```text
current device boot: device-info/current-boot/boot-current-20261026170700.img
SHA-256: 583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550
active boot -> /dev/block/sdc52
```

This current image is now the restore target for any boot-partition test.  The
older stock image remains preserved as a separate fallback.

### 2026-10-26 fastboot boot result

The device was unlocked (`fastboot getvar unlocked` returned `yes`).  A test
used only RAM execution, with no partition write:

```sh
fastboot boot artifacts/boot-mainline.img
```

The 15 MiB payload transferred successfully and the host received:

```text
Sending 'boot.img' (15264 KB)  OKAY
Booting
FAILED (Status read failed (No such device))
```

Subsequent static analysis of the exact device LK image proved that stock LK
does not register a standard `fastboot boot` command.  Its registered command
table has `download:`, `flash:`, `getvar:`, `continue`, reboot commands and OEM
commands, but no standalone `boot`.  Therefore this test exercised an
unsupported LK operation, not the mainline payload.  See
`docs/firmware/PECM30/lk/fastboot-boot-support.md` for the image, load address
and command-table evidence.

USB then disappeared.  After the device returned to Android, root ADB showed:

```text
ro.boot.bootreason=lk_crash
/sys/fs/pstore/console-ramoops
```

The stock kernel ramoops was archived in
`device-info/fastboot-boot-failure/`.  Its final entries are the stock kernel's
shutdown trace before the requested reboot to bootloader.  Stock ramoops does
not contain the subsequent LK execution, so it proves the reset was classified
as an LK crash but does not reveal the LK fault location.

The current stock boot backup is:

```text
backups/boot-stock-20261026152527.img
SHA-256 25572694120cfd1d576394141dea9e054cbafdb673ba012beb4d3d4718ffcb7a
```

Before flashing, keep the device connected and run:

```sh
adb reboot bootloader
fastboot devices
```

Do not retry `fastboot boot` on stock LK; the exact LK image proves the
standard command is absent.  For a boot-image experiment, flash only after the
current image has been preserved:

```sh
fastboot flash boot artifacts/boot-mainline.img
```

If the device does not reach fastboot/userspace, recover with:

```sh
fastboot flash boot backups/boot-stock-20261026152527.img
```

After a successful mainline boot, mount pstore and copy it before rebooting:

```sh
mkdir -p /pstore
mount -t pstore pstore /pstore
cat /pstore/console-ramoops-0
```
