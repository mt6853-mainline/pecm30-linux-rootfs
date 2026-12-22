# PECM30 Linux mainline bring-up

Sanitized publication snapshot of the PECM30 (OPPO A72, MediaTek MT6853 /
Dimensity 720) mainline Linux userspace, Arch Linux ARM / Plasma Mobile rootfs
overlay, build scripts and hardware bring-up notes.

## Related repositories

- `mt6853-mainline/linux` — kernel tree, branch `pecm30-v7.3`
- `mt6853-mainline/initramfs` — BusyBox-based early-boot initramfs and tools
- `mt6853-mainline/modemmanager-mt6853` — ModemManager PECM30 plugin and speech helpers

## Repository layout

- `rootfs/archlinuxarm/` — device overlay: systemd units, NetworkManager,
  ALSA/UCM, WirePlumber, USB gadget and NVRAM helpers
- `scripts/` — build, packaging, diagnostic, verification and historical
  bring-up scripts
- `tools/` — small helper tools (source only)
- [Camera setup](docs/pecm30-camera-dip-20261222.md) — optional libcamera 0.7.2 patches and ISP5/DIP configuration
- `docs/` — bring-up reports, extracted text/DTS evidence and test notes
- `HARDWARE_STATUS.md` — current hardware matrix and known limitations
- `source-provenance.md` — provenance and publication notes
- `config/dependencies.env` — example environment and host-tool reference

## Building the rootfs and boot image

The base Arch Linux ARM archive, matching kernel modules, extracted firmware,
touch firmware and per-device Wi-Fi NVRAM are not part of this repository and
must be supplied by the user. See `docs/pecm30-rootfs-plasma-mobile.md` for the
full procedure and validation boundaries.

```sh
FIRMWARE_DIR=/path/to/firmware \
TOUCH_FIRMWARE=/path/to/FW_NF_NT36672C_BOE.img \
NVRAM_WIFI=/path/to/nvdata/WIFI \
KERNEL_OUT="$PWD/linux/out/second" \
PROFILE=plasma-mobile ROOT_PARTLABEL=linux \
scripts/pecm30-rootfs-rootless.sh scripts/build-pecm30-rootfs.sh \
  out/pecm30-rootfs/staging \
  reference/rootfs/ArchLinuxARM-aarch64-latest.tar.gz \
  out/pecm30-rootfs-modules

scripts/pecm30-rootfs-rootless.sh scripts/package-pecm30-rootfs-image.sh \
  out/pecm30-rootfs/staging out/pecm30-rootfs/release

scripts/build-pecm30-rootfs-boot.py out/pecm30-rootfs/release/boot-rootfs-linux.img \
  --root-partlabel linux \
  --firmware-dir /path/to/firmware
```

`KERNEL_OUT`, `FIRMWARE_DIR`, `TOUCH_FIRMWARE` and `NVRAM_WIFI` are optional
build-script overrides; when a firmware input is omitted it is skipped with a
notice. `build-pecm30-rootfs-boot.py` accepts `--firmware-dir` or
`PECM30_FIRMWARE_DIR`; if neither is supplied it packages an empty
`lib/firmware` tree, which is only suitable for offline image tests.

## Firmware and device data

This repository intentionally does not track firmware images, `.dtb`/`.dtbo`
binaries, kernel modules, boot images, NVRAM/calibration data, device keys or
screenshots containing identifiers. Hardware serial numbers, phone numbers,
IMSI/ICCID values, MAC addresses, SSIDs and host paths in historical notes were
replaced with placeholders such as `PECM30TEST000001`, `13800000000`,
`460000000000000`, `192.0.2.x` and `02:00:00:00:00:xx`.

## Status and checks

See `HARDWARE_STATUS.md` for the current feature matrix. Many host-side tests
under `scripts/` require a built kernel, rootfs or real device and skip or fail
when those inputs are absent. CI runs `scripts/check-publication.py`, which
checks Python/shell syntax and rejects binaries, firmware, backups and local
host paths.

## License

See `LICENSE`. Individual files retain their original SPDX/license headers.
