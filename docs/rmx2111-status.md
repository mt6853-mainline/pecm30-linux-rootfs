# realme V5 (RMX2111) Mainline Linux 7.3 Status

Bring-up notes and current hardware status for the **realme V5 (RMX2111 /
Project `20611` / MediaTek MT6853 / Dimensity 720)**.

## Device & Repository Branches

- **Device**: realme V5 (`RMX2111`, Project `20611`), 8 GiB LPDDR4X
- **Display**: 1080×2400 JDI NT36672C LCD (`60/90 Hz`, `realme,rmx2111-jdi-nt36672c`)
- **Touchscreen**: Novatek NT36672C SPI no-flash (`spi4.0`, `tp/20611/FW_NF_NT36672C_JDI.img`)
- **GPU**: ARM Mali-G57 MC3 (Valhall JM, native `panfrost`)
- **Kernel**: `mt6853-mainline/linux`, branch `rmx2111-v7.3`, config `rmx2111_defconfig`
- **Initramfs**: `mt6853-mainline/initramfs`, branch `rmx2111` (`scripts/rmx2111-sdboot-init`)

## Hardware Matrix

| Subsystem | Status | Notes |
| --- | --- | --- |
| Boot / DTB | Working | Embedded DTB (`CONFIG_RMX2111_EMBEDDED_DTB=y`) bypasses stock LK DTBO override; packed `Image.gz` + SD-boot initramfs is ~23 MiB (`<= 32 MiB` `boot` partition limit). |
| Display (`dsi0`) | Working | 1080×2400 JDI NT36672C at 60 Hz (`59.43 Hz`) and 90 Hz (`89.15 Hz`); one-shot seamless LK handoff and DPMS off→on hardware reset recovery (`GPIO86`). |
| Touchscreen (`spi4.0`) | Working | NT36672C SPI DMA single 78-byte event read without `set_page` in IRQ; Schmitt trigger on SPI4 pins, `GPIO33` reset + `GPIO43` high, 120 ns CS hold/inactive timing; reloads firmware cleanly on DPMS off→on. |
| GPU (`panfrost`) | Working | Native Mesa 25.0.7 Panfrost (`Mali-G57`, OpenGL ES 3.1). `gpu_opp_table` limited to validated `390 / 520 / 650 / 730 MHz` (`simple_ondemand` with MT6853 GPU mux fix). `glmark2-es2-wayland`: `build` 726 FPS / `texture` 726 FPS / Score 725. |
| Desktop (Phosh) | Working | `gles2` (Panfrost) default with automatic `pixman` crash fallback, `90 Hz` (`wlr-randr`), `250%` scaling (`scale = 2.5`). |
| Backlight | Working | `/sys/class/backlight/14013000.dsi.0` (`max_brightness = 4095`). |
| Wi-Fi (`wlan0`) | Working | MT6631 CONNSYS STA association and networking; factory NVRAM read-only from `nvdata`. |
| USB Gadget | Working | ACM+ECM composite (`18d1:4ee7`), `usb0` + `/dev/ttyACM0` serial shell. |
| Audio | Enumerated, pending test | `mt6853_mt6359` sound card, headset jack, and `aw87339` PA node present. |
| Bluetooth (`hci0`) | Enumerated, pending test | `btmtkuart` initializes cleanly; scanning/pairing/audio pending test. |
| Battery / Charging / USB-C | Enumerated, pending test | MT6360 charger, ADC, TCPC, and `battery` power supply report voltage/capacity/charging status. |
| Sensors / Keys / Haptics | Enumerated, pending test | IIO devices (`lsm6dsm`, `mmc5603`, `stk33502`), `mtk-pmic-keys`, `gpio-keys`, `regulator-haptic` present. |
| Cameras | Not implemented | Disabled in `mt6853-rmx2111.dts` (different sensors from PECM30). Upstream ISP5/DIP/JPEG encoder support can be reused. |
| Fingerprint | Not implemented | Side-mounted fingerprint sensor DTS/driver not yet wired up. |
| Cellular / Modem / GNSS | Not implemented | Reserved memory regions present; ModemManager/RIL integration not yet tested on RMX2111. |
| Suspend-to-RAM | Not verified | Only display DPMS off→on has been tested so far. |

### Known Minor Issue

- Under large Wayland scanout allocations (e.g., `glmark2`), `mediatek-disp-ovl` logs `swiotlb buffer is full (sz: 2-9 MiB)` warnings in `dmesg`. Rendering and compositor stability are unaffected; DMA mask / IOMMU wiring should be audited separately.

## Kernel Build

```sh
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- O=out/kernel rmx2111_defconfig
make -j8 ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- O=out/kernel mediatek/mt6853-rmx2111.dtb
touch arch/arm64/kernel/rmx2111-dtb.S
make -j8 ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- O=out/kernel Image.gz
```

Repack into a header-v2 `boot.img` using the stock boot header parameters and
ensure the output stays `<= 32 MiB`.

## Userspace Notes (Dual-Kernel 7.3 / 4.14 Compatibility)

- **Panfrost vs. Zink (`gles2`)**: When `/sys/class/drm/renderD128/device/driver`
  resolves to `panfrost`, skip 4.14 `zink-env.sh` overrides (`GALLIUM_DRIVER=zink`,
  `MESA_LOADER_DRIVER_OVERRIDE=zink`, `WLR_DRM_NO_MODIFIERS=1`, and any 4.14
  `dma-buf` `LD_PRELOAD` shim) so Phoc uses native Mesa Panfrost.
- **Backlight discovery**: Check `/sys/class/backlight/lcd-backlight` and
  `/sys/class/leds/lcd-backlight` first, then fall back to scanning
  `/sys/class/backlight/*` (matches `14013000.dsi.0` on mainline 7.3).
- **Default 90 Hz & 250% scaling**:
  - `phoc.ini`:
    ```ini
    [output:DSI-1]
    scale = 2.5
    ```
  - Apply `1080x2400@89.149002Hz` via `wlr-randr --output DSI-1 --mode 1080x2400@89.149002Hz` at session startup.
