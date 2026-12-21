# Source provenance

This repository is a sanitized publication snapshot of the PECM30 (OPPO A72 /
MT6853) mainline bring-up work. Firmware images, NVRAM/calibration data, built
binaries, device-specific secrets and third-party proprietary payloads are not
included.

| Asset | Upstream / origin | What is included |
|---|---|---|
| Linux kernel | `mt6853-mainline/linux`, branch `pecm30-v7.3` | Not duplicated here; image, DTB and modules are consumed from a separate kernel checkout |
| Initramfs and early-boot tools | `mt6853-mainline/initramfs` | Not duplicated here; documented as a separate repository |
| ModemManager plugin | `mt6853-mainline/modemmanager-mt6853` | Not duplicated here; referenced for cellular voice/SMS/IMS notes |
| Arch Linux ARM base | `https://os.archlinuxarm.org/` | Supplied by the user at build time; never committed |
| PECM30 rootfs scripts and overlay | This repository | Source scripts, systemd/NetworkManager/ALSA/WirePlumber configuration and documentation |
| Firmware and calibration inputs | Extracted by the user from their own handset | Never committed; supplied at build time through `FIRMWARE_DIR`, `TOUCH_FIRMWARE` and `NVRAM_WIFI` |

Historical evidence files keep their original dates and observations. Hardware
identifiers, phone numbers, IMSI/ICCID values, MAC addresses, SSIDs and local
paths in the snapshot were replaced with documentation/test placeholders such
as `PECM30TEST000001`, `13800000000`, `460000000000000`, `192.0.2.x` and
`02:00:00:00:00:xx`. No binary firmware, kernel module, boot image, backup or
device calibration blob is tracked in this repository.
