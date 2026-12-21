# PECM30 mainline boot analysis

## Evidence

The stock PECM30 firmware provides these boot facts:

- `preloader.img` initializes the MT6853 DRAM and loads LK.
- `lk.img`/`lk2.img` implement Android boot loading, DTBO selection, AVB and
  fastboot. The LK strings also show MediaTek mblock reservation handling.
- `boot.img` uses Android boot-image header v2:
  - kernel: `0x40080000`
  - ramdisk: `0x47c80000`
  - tags/DTB: `0x4bc80000`
  - page size: `2048`
  - stock kernel: gzip-compressed AArch64 image
- The embedded stock DTB targets `MT6853`, exposes ARM PSCI, GIC-v3 and the
  ARM architectural timer.
- Debug UART is `apuart0` at `0x11002000`, compatible with the upstream
  `mediatek,mt6577-uart` driver. The stock command line selects
  `console=ttyS0,921600n1`.
- The fixed 26 MHz clock is already represented in vendor DT and is sufficient
  for early UART if the bootloader leaves the console clock enabled.

## Recommended first path

Keep MediaTek preloader and stock LK for the first mainline boot. Replace only
the Android boot payload:

```text
BROM -> preloader -> stock LK -> Android boot v2 -> mainline Linux
```

Package:

1. mainline `Image.gz`
2. the stock boot DTB for the first smoke test
3. a tiny BusyBox initramfs containing `/bin/sh`

This uses LK's existing DRAM-reservation, DTBO and boot-image handling. It also
keeps the most difficult SoC portions—DRAM and early power/clock setup—under the
control of firmware that is known to work on PECM30.

This LK is Android-specific rather than a generic mainline bootloader. It does
not provide an upstream-friendly console handoff, but it does accept a boot v2
payload and performs MediaTek runtime DT patching. Treat it as a temporary
payload launcher while determining whether the CPU ever reaches the kernel.

The smoke-test command line should be:

```text
earlycon console=ttyS0,921600n1 ignore_loglevel rdinit=/bin/sh
```

If the stock DT does not attach the MediaTek 8250 earlycon, add a `serial0`
alias and `stdout-path = &apuart0` to a copied DTB, or move directly to the
minimal DT.

## Minimal DT scope

For the first true mainline DT, include only:

- eight CPU nodes with PSCI enable-method
- PSCI `smc`
- GIC-v3
- ARM architectural timer at 13 MHz
- `0x40000000` memory node
- 26 MHz fixed clock
- UART at `0x11002000`
- chosen console and stdout-path

Do not copy the entire vendor DT into mainline. Most MT6853 vendor compatibles
have no upstream drivers. In particular, current mainline does not yet have a
complete MT6853 clock, pinctrl or SCPSYS implementation.

## Kernel configuration

Start from `defconfig` and verify:

```text
CONFIG_ARCH_MEDIATEK=y
CONFIG_SERIAL_8250=y
CONFIG_SERIAL_8250_CONSOLE=y
CONFIG_SERIAL_8250_MTK=y
CONFIG_BLK_DEV_INITRD=y
CONFIG_RD_GZIP=y
CONFIG_DEVTMPFS=y
CONFIG_DEVTMPFS_MOUNT=y
CONFIG_TMPFS=y
```

## Boot-image construction

Use the stock header values:

```sh
mkbootimg \
  --header_version 2 \
  --pagesize 2048 \
  --kernel Image.gz \
  --dtb mt6853-pecm30.dtb \
  --ramdisk initramfs.cpio.gz \
  --cmdline 'earlycon console=ttyS0,921600n1 ignore_loglevel rdinit=/bin/sh' \
  --base 0x40000000 \
  --kernel_offset 0x00080000 \
  --ramdisk_offset 0x07c80000 \
  --tags_offset 0x0bc80000 \
  --output boot-mainline.img
```

Keep the stock `boot.img`. Unlock the bootloader before flashing the test image.
If fastboot exposes `boot`, use it first; otherwise flash only the `boot`
partition after backing it up.

## Decision points

- Use vendor DT first: best chance of preserving runtime reservations.
- Use minimal DT next: cleanest mainline baseline and easier upstreaming.
- Do not replace preloader during bring-up.
- Treat mainline U-Boot as a later port, not the first experiment.

## No-UART debug strategy

PECM30 has no accessible UART. Physical serial probing is therefore not a
prerequisite, but first-boot feedback must come from a persistent channel:

1. `expdb` / `proinfo` snapshot: dump these before and after a boot attempt.
2. MT-KEDUMP metadata: LK contains `RAM_CONSOLE`, `SYS_PSTORE_RAW`,
   `SYS_RAMCONSOLE_RAW`, `ramoops.mem_address`, `ramoops.mem_size`,
   `ramoops.console_size` and `ramoops.pmsg_size` strings. Extract the runtime
   DTB from a failed boot rather than assuming the static DTB already contains
   those values.
3. Android ramoops: stock userspace explicitly mounts `/sys/fs/pstore` and
   exposes `console-ramoops-0` and `pmsg-ramoops-0`, so a persistent memory
   region exists.
4. USB `meta`/factory mode: LK supports META and factory modes; they can prove
   whether boot selection and device enumeration work even without Android.
5. BusyBox shell service over USB ADB or a USB Ethernet gadget must be added to
   the first initramfs. Build ADB into the first kernel and use a deterministic
   USB VID/PID/product string.
6. For a first panic, enable `pstore/ramoops` using the LK-provided runtime
   address and read the record after reboot. `reserve_mem` should not replace
   the address supplied by LK because CPU-early kernels and DSP/modem regions
   may overlap.

The practical debug ladder is:

```text
stock boot still starts -> flash patched mainline boot -> power cycle ->
restore/inspect expdb and proinfo -> check fastboot and recovery -> check USB
modes -> read pstore/ramoops after a successful or panic reboot
```

If even USB and dump metadata disappear after flashing mainline, the failure is
probably earlier than normal kernel driver probing: wrong payload type, DTB
address/reservation overlap, cache/PSCI issue, or an early exception. Recheck the
boot image first with a stock kernel and the modified ramdisk before touching
more of the platform.

## First success criterion

Mainline support is bootable when this reaches a UART shell:

```text
stock preloader + stock LK + mainline Image.gz + mt6853 DT + initramfs -> /bin/sh
```

Without UART, amend this to mean a persistent shell accessible over USB ADB or
USB networking, with earlier failures recoverable through fastboot/BROM and later
failures observable through `expdb`/pstore. The expected final bring-up command
line is therefore:

```text
console=ramoops ramoops.mem_address=<LK-runtime-address> ramoops.mem_size=<LK-runtime-size> ramoops.console_size=<LK-runtime-console-size> ramoops.pmsg_size=<LK-runtime-pmsg-size> rdinit=/init
```
