# realme V5 (RMX2111) Mainline Linux 7.3 Status

Bring-up notes and current hardware status for the **realme V5 (RMX2111 /
Project `20611` / MediaTek MT6853 / Dimensity 720)**.

## Device & Repository Branches

- **Device**: realme V5 (`RMX2111`, Project `20611`), 8 GiB LPDDR4X
- **Display**: 1080×2400 JDI NT36672C LCD (`60/90 Hz`, `jdi,nt36672c`)
- **Touchscreen**: Novatek NT36672C SPI no-flash (`spi4.0`, `tp/20611/FW_NF_NT36672C_JDI.img`)
- **GPU**: ARM Mali-G57 MC3 (Valhall JM, native `panfrost`)
- **Kernel**: `mt6853-mainline/linux`, branch `rmx2111-v7.3`, config `rmx2111_defconfig`
- **Initramfs**: `mt6853-mainline/initramfs`, branch `rmx2111` (`scripts/rmx2111-sdboot-init`)

## Hardware Matrix

| Subsystem | Status | Notes |
| --- | --- | --- |
| Boot / DTB | Working | Embedded DTB (`CONFIG_RMX2111_EMBEDDED_DTB=y`) bypasses stock LK DTBO override; packed `Image.gz` + SD-boot initramfs is ~23 MiB (`<= 32 MiB` `boot` partition limit). |
| Display (`dsi0`) | Working | 1080×2400 JDI NT36672C at 60 Hz (`59.43 Hz`) and 90 Hz (`89.15 Hz`); one-shot seamless LK handoff and DPMS off→on hardware reset recovery (`GPIO86`). `ovl0` (`14005000.ovl`) and `rdma0` (`14007000.rdma`) are mapped through MT6853 MM M4U (`14016000.m4u`, 32-bit IOVA → 35-bit PA `oas=35`) + SMI (`smi_common@14002000`, `larb0@14003000`, `larb1@14004000`), eliminating `swiotlb buffer is full` bounce warnings on 8 GiB RAM. |
| Touchscreen (`spi4.0`) | Working | NT36672C SPI DMA single 78-byte event read without `set_page` in IRQ; Schmitt trigger on SPI4 pins, `GPIO33` reset + `GPIO43` high, 120 ns CS hold/inactive timing; reloads firmware cleanly on DPMS off→on. |
| GPU (`panfrost`) | Working | Native Mesa 25.0.7 Panfrost (`Mali-G57`, OpenGL ES 3.1 / desktop OpenGL 3.1). `gpu_opp_table` exposes `390 / 520 / 650 / 730 / 800 MHz` (`800 MHz @ 775 mV`, `mt6853_mfgpll_div_table` keeps `postdiv=4` up to `950 MHz`; stock RMX2111 Preloader/MCUPM hardware-rejects `MFGPLL_CON1 > 802 MHz`, so `850 / 932 / 950 MHz` remain deleted). Verified `glmark2-es2-wayland`: `100%` scale @ `730 MHz` Score 725 (`build` 726 / `texture` 726); `250%` scale (`1296×2664`) shader suite (`refract/shadow/ideas`): `520 MHz` 108 → `730 MHz` 124 → `800 MHz` 129 (`ideas` 204 → 237 → 251 FPS). |
| Desktop (Phosh) | Working | `gles2` (Panfrost) default with automatic `pixman` crash fallback, `90 Hz` (`wlr-randr`), `250%` scaling (`scale = 2.5`). |
| Video Player (`mpv`) | Working | Dual-kernel `scripts/rmx-mpv` wrapper uses native Panfrost OpenGL Wayland (`--vo=gpu --gpu-context=wayland --gpu-api=opengl`) and native V4L2 M2M hardware decoding (`--vd=h264_v4l2m2m,hevc_v4l2m2m,` when `/dev/vcu` exists) on mainline 7.3 with zero app-side `LD_PRELOAD` (no `librmx_v4l2_ion.so` or `malisx2_icd.json`). |
| Hardware Video Codecs (`vcodec-vcu`) | Working | Verified on kernel `#48` with native `/dev/vcu`, `/dev/video6` (`mtk-vcodec-dec`), `/dev/video7` (`mtk-vcodec-enc`), 32-bit `vpud` (`fw=0.2.14`), and clean refcounted `librmx_vpud_props.so` ION→dma-buf token bridge (zero app `LD_PRELOAD`, zero `17030000.jpegenc`/camera/M4U regressions, `12/12` back-to-back stress test clean, `GCE_PA_PAGE` errors `0`, zero `vb2_buffer_done` `WARN_ON` on `mpv` exit). **VDEC** (native linear NV12 auto-detile with `dma_sync_single_for_device`, geometry-gated `res_chg_pending`, and non-poisoning `job_abort`): H.264 720p30 (`PSNR y:inf u:inf v:inf`), H.264 1080p30, HEVC 720p30 (`PSNR=inf`), HEVC 1080p30, VP8 720p30 (`PSNR=inf`), VP9 720p30 (`PSNR=inf`). **VENC** (`JOINED_WITH_1ST_FRAME` only; caches and prepends HEVC VPS/SPS/PPS onto frame 0 / keyframes, zero orphan 30B/79B header packets, zero `Non-monotonous DTS`): H.264 & HEVC 720p30 self-encode→self-decode roundtrips verified `RC=0` (90/90 frames, `PSNR y:inf u:inf v:inf`), 1080p30 H.264 & HEVC roundtrips verified `RC=0`. `mpv` H.264/HEVC playback & exit verified `RC=0` with zero kernel warnings. |
| Backlight | Working | `/sys/class/backlight/14013000.dsi.0` (`max_brightness = 4095`); `rmx-brightness-daemon` auto-discovers `/sys/class/backlight/*` on mainline. |
| Audio (`mt6853_mt6359`) | Working | Unified `hw:0,0` (`DL1`) ALSA UCM2 (`MediaTek/mt6853-mt6359/HiFi.conf`) with `ConflictingDevice` across `Speaker`, `Earpiece`, and `Headphone`, bare hardware `PlaybackVolume` bindings (`Lineout Volume`, `Handset Volume`, `Headset Volume`), and `-10 dB` (`0`) enable/disable gain floor to suppress unplug bursts; WirePlumber 0.4 Lua rule keeps `api.alsa.disable-mmap = true` scoped to `mt6853_mt6359`. Loudspeaker playback, internal microphone capture (`arecord hw:0,10`), `aw87339` PA, and 3.5 mm jack auto-switch verified live. |
| Bluetooth (`hci0`) | Working | `btmtkuart` HCI 5.2 scanning verified live; factory `BT_Addr` extracted from `proinfo` offset 104 via `bootstrap_bt_addr()` in `rmx2111-sdboot-init` and confirmed active on cold boot. |
| Wi-Fi (`wlan0`) | Working | MT6631 CONNSYS STA association and networking; factory NVRAM read-only from `nvdata`. |
| Sensors (`iio-sensor-proxy`) | Working | `lsm6dsm` accel/gyro (`mount-matrix` calibrated to RMX2111 stock `direction=3`: `0, 1, 0; -1, 0, 0; 0, 0, 1`), `mmc5603` magnetometer (`direction=2`: `-1, 0, 0; 0, -1, 0; 0, 0, 1`, PECM30 unit-specific `hard-iron-offset` removed), `stk33502` ALS (`6.4–38.4 lux` live, auto-brightness claimed) & proximity (`PROXIMITY_NEAR_LEVEL=220` in `81-rmx2111-sensors.rules`, open-air `~172–174` vs face-near `206–324`). |
| Flash LED (`white:flash`) | Working | Dual MT6360 flash LEDs (`white:flash`, `white:flash_1`) pulse verified live. |
| Haptics (`regulator-haptic`) | Working | MT6359 `vibr` LDO (`1.2 V` → `2.8 V`) `FF_RUMBLE` double-pulse verified live. |
| Keys / RTC / USB-C PD / Poweroff | Working | `mtk-pmic-keys` (handles separate MT6359 press/release IRQs and synthesizes complete press+release taps if released before threaded wake handler runs), `gpio-keys`, `rtc0` accurate date/time, `mt6360-tcpc` Type-C PD partner detection. On kernel `#49`, RMX2111 advertises `5V/3A` (15 W) PD only (matching its 5 V-only VOOC 4.0 board OVP, eliminating 27 W/9 V ↔ 5 V oscillation), and `mt6360_charger` syncs `tcpm-source-psy-*` via `power_supply_reg_notifier()` (no probe deadlock) with `ichg = 3.0 A`, `dcp = 2.0 A`, `vinovp = 6.5 V` — verified live at **5 V 2.7 A (13.5 W)** on a 27 W+ PD charger. `rtc-mt6397` registers MT6359 `RTC_PDN1` reboot notifier (`FAST_BOOT=BIT(13)` / `FAC_RESET=BIT(4)`) and `SYS_OFF_MODE_POWER_OFF` handler (`RTC_BBPU` LPSD clear + `MT6359_PSEQ_ELR1` shutdown delay + `RTC_BBPU_RELOAD` + `MT6359_PPCCTL0` `RG_PWRHOLD=0`, matching 4.14 `hal_rtc_bbpu_pwdn()` / `PMIC_POWER_HOLD(0)`). Paired with dual-kernel `scripts/rmx-reboot` CLI and `scripts/rmx-reboot-gui` Phosh app (no UFS partition writes). Unplugged cold battery `poweroff` verified on kernel `#48`. |
| Fast Charging (VOOC 4.0) | Working | `oplus_rk826_vooc` (`i2c7@0x0a`, `GPIO40/32/76/132/64/63/134`, `asic_id=1` under pull-down) with shared `i2c7` bus pause/refresh arbitration in `bq27xxx_battery`, `mtk_tphy_bc11_switch()`, `mt6360_charger` `DPDM_CTRL=0x13`/`USBCHGEN=1`/VOOC suspend & AICR helpers, and dynamic `request_irq`/`free_irq` on `GPIO63` (satisfying Linux 7.3 `gpiolib` `FLAG_USED_AS_IRQ`). Verified live on `#58` (cleaned up in `#59`) with the original 65 W SuperVOOC adapter (`0x14`) + original 5-pin A-to-C cable: full `0x52` → `0x5e`/`0x14` → `0x58` handshake, steady **5.50 A (`5494–5504 mA`) @ 4.315–4.449 V** (~24.5 W battery-side / ~28–30 W input) across `68% → 76%` SOC, automatic step-down to **5.0 A (`4978–4982 mA`)** at `76%` SOC, zero `bq27541-0` I2C errors, and clean restore to `NORMAL_CHARGER_MODE` / PC USB `SDP`. |
| SD Card (`&mmc1`) | Working | Real MT6853 MSDC1 clock tree wired on kernel `#60`: `CLK_TOP_MSDCPLL_D2` (`192 MHz`) → `CLK_TOP_MSDC30_1_SEL` → `CLK_TOP_MSDC30_1` (`source`), `CLK_INFRA_MSDC1` (`156 MHz`, `hclk`), and `CLK_INFRA_MSDC1_SRC` (`source_cg`), with `msdc1_pins_uhs`, `max-frequency = <200000000>`, `cap-sd-highspeed`, and UHS-I (`sd-uhs-sdr12`/`sdr25`/`sdr50`/`sdr104`/`ddr50`, 1.8 V via `mt6360_ldo3`) enabled. Verified live on the 8 GiB Class 6 dual-partition card (`p2` ext4 `/`, `p1` vfat `/mnt/sd`): negotiated spec-compliant **High Speed (`48 MHz`, 3.3 V, 4-bit)** with `22.6 MB/s` direct read and `7.1 MB/s` direct vfat write (up from `2.0 MB/s` on `#59`), zero CRC/tuning/I/O errors, runtime PM clock gating verified (`enable_count=0` when idle); slot is now UHS-I-ready (up to `192 MHz` SDR104) for U1/U3/A2 cards. |
| USB Host / OTG | Working | Verified live on mainline 7.3 (`mtu3` `drd=auto` + `mt6360-tcpc` + `usb-otg-vbus`): automatic DRP role switching works with USB keyboard (HID), iPhone (`lsusb` Apple device), and USB flash drive (`lsblk` partitions). Dual-kernel `rmx-usb-mode` updated to drive `/sys/class/typec/port0/port_type` cleanly (keeping `g1/UDC` bound on mainline and pulsing `sink` → `dual` on `source`/`host` exit because `tcpm_port_type_set()` ignores `DRP` while connected), with repeated manual OTG ↔ Gadget switching verified live. |
| USB Gadget | Working | ACM+ECM composite (`18d1:4ee7`), `usb0` (`192.168.42.2/24`) + `/dev/ttyACM0` serial shell. `/sbin/rmx-usb-net` (`scripts/rmx-usb-net`, invoked from `/init` and its watchdog) starts BusyBox `udhcpd` (`192.168.42.10–50/24`, no gateway/DNS push) so host NetworkManager connects automatically without hijacking default routing; `rmx2111-sdboot-init` pins locally-administered ECM MACs (`02:11:22:33:44:66` host / `02:11:22:33:44:65` device) to prevent new `Wired connection N` profiles across reboots. |
| Battery / Fuel Gauge | Working | `ti,bq27541@55` on `i2c7` (`100 kHz`, `GPIO111/112` pinctrl) probed cleanly and reports hardware SOC, voltage, current, learned full capacity (`~19.15 Wh`), and real battery temperature (e.g. `35.9 °C`); synthetic `mt6360` `battery` psy dropped so UPower `DisplayDevice` tracks `bq27541-0` exclusively. |
| Cameras | Working | All 5 sensors + AF VCM + ISP5/DIP/JPEG verified end-to-end on kernel `#34` (`mtk_isp5.rrzo_primary=1`, physical CMA path unaffected by display M4U) with patched `libcamera 0.7.2` (`0001..0022`, `libgstlibcamera.so`) and native GTK4/Libadwaita `rmx-camera` Phosh app: `s5kgm1st` (48MP main + `dw9719` AF / `mtk-isp5-afo`, VF `1600x1200` 60.2 fps / still `4000x3000` 30.0 fps, `AfMode`/`AfTrigger`/`AfWindows`), `s5k3p9sp` (16MP front via `GPIO38` MIPI switch, VF `1600x1200` 30.0 fps / still `4640x3488` 30.0 fps), `hi846` (8MP 2-lane ultrawide, VF `1600x1200` 30.0 fps / still `3264x2448` 30.0 fps), `gc02k0` (2MP macro, VF `1280x960` 30.4 fps / still `1600x1200` 30.4 fps), and `ov02b1b` (2MP mono, VF `1280x960` 30.2 fps / still `1600x1200` 30.2 fps). All 10/10 `cam` modes (`YVU420/sYCC` via `mtk-dip`), 5/5 `rmx-camera --test-shot` upright JPEG captures, and live Phosh GLES2 viewfinder verified with zero errors. |
| GNSS (GPS / BeiDou / GLONASS / Galileo) | Working | MT6853/MT6631 CONNSYS GPS over shared BTIF/STP + WMT (`CONFIG_MTK_GPS_STP=y`, kernel `#65`): `GPIO87` external L1 LNA pinctrl (`func0 output-low` ↔ `func2 GPS_L1_ELNA_EN`, PECM30-safe optional lookup in `mtk-consys.c`), refcounted BTIF/STP transport + serialized TX/ACK + full-set STP RX state machine (3-bit task ID, CRC-16 check, `0x7f` RESYNC, seq dedup) + STP task 2 + `WMT op=0x32` in `btmtkuart.c`, `8250_of.c` `mtk_btif_handle_irq()` fix (raised RX drain bound `256 → 4096` and dropped destructive `UART_FCR=0x02` flush that corrupted frames `>256 B`), and `/dev/stpgps` + `/dev/gps_emi` (`consys_mem + 0x310000`, `0xF0000`) in `mtk_stpgps.c`. Userspace reuses isolated 64-bit Bionic `/opt/rmx-gnss` (`mnld` extracted locally from user backup, zero blobs in git) via `scripts/rmx-gnss`, exposing `/dev/rmx-gnss`, GeoClue `[network-nmea]` `nmea-socket=/run/rmx-gnss/nmea.sock`, and on-demand `gpsd 3.22` (`127.0.0.1:2947`, no boot autostart). Verified live indoors: `RF calibration completed` (560 B CRC-16 OK), 230 NMEA 0183 sentences / 15 `sv_reports` in 15 s, `gpsd` JSON (`NMEA0183`/`TPV`) + NMEA + `nmea.sock`, BT-OFF independence, concurrent `hci0`/`wlan0` with zero STP/CRC/BT errors, and clean zero-drain stop (`mnld`/`gpsd` exited, `GPIO87` back to `func0`); outdoor satellite fix pending. |
| Fingerprint | Not implemented | Side-mounted fingerprint sensor DTS/driver not yet wired up. |
| Cellular / Modem | Not implemented | Reserved memory regions present; ModemManager/RIL integration not yet tested on RMX2111. |
| Suspend-to-RAM | Working (`s2idle` default) | Verified on kernel `#46`–`#48`: `mt6853-cpuhp` sets default `mem_sleep` to `[s2idle] deep` (matching stock `suspend-method = "s2idle"`, avoiding broken `PSCI SYSTEM_SUSPEND`). Direct `echo mem > /sys/power/state` (no script override, `+8s` RTC wakealarm, `ok=1 fail=0`, ~7.3s wake) and `elogind` (`loginctl suspend` via `scripts/50-rmx-sleep`, `+10s` RTC wake, `ok=1 fail=0`, zero `HandlePowerKeyLongPress` warning after removing unsupported key from `/etc/elogind/logind.conf.d/10-rmx2111.conf`) both resume cleanly with `wlan0` associated (5 GHz 234 Mbps), `phoc`/`phosh` alive, M4U suspended on DPMS blank, post-resume `h264_v4l2m2m` encode+decode `RC=0`, `17030000.jpegenc`, and 5/5 `cam -l` healthy. `mtk-pmic-keys` updated to prevent swallowed/stuck Power-key wake taps on MT6359. Unplugged physical Power Key wake verified on kernel `#48`. |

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
- **`rmx-mpv`**: On Panfrost, skip `librmx_v4l2_ion.so` and `malisx2_icd.json`, run `--vo=gpu --gpu-context=wayland --gpu-api=opengl`, and enable native `--vd=h264_v4l2m2m,hevc_v4l2m2m,` when `/dev/vcu` exists.
- **Audio**: Install `MediaTek/mt6853-mt6359`, `conf.d/mt6853mt6359`, and
  `conf.d/mt8192_mt6359` without touching 4.14's `conf.d/mt6853-mt6359/`; add
  WirePlumber 0.4 rule setting `api.alsa.disable-mmap = true` only for
  `alsa.card_name == "mt6853_mt6359"`.
- **Sensors**: When `/dev/hf_manager` is absent, trigger
  `udevadm trigger --subsystem-match=iio --action=add` and start
  `/usr/sbin/iio-sensor-proxy`; configure `PROXIMITY_NEAR_LEVEL` for `stk33502`
  in `/etc/udev/rules.d/81-rmx2111-sensors.rules`.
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

## Pending Optimizations / Roadmap

- **Fast Charging**:
  - Phase 1 (done, kernel `#49`): Fixed 9V/27W PD ↔ 5V OVP oscillation and verified stable **5V 2.7A (13.5W)** USB-PD charging (with `dcp = 2.0 A`, `ichg = 3.0 A`, `vinovp = 6.5 V`, and notifier-based `tcpm` → `mt6360-chg` sync).
  - Phase 2 (done, kernel `#58`/`#59`): 30W Dart / VOOC 4.0 direct charging (`oplus_rk826_vooc` at `i2c7@0x0a`) verified live at **5.50 A @ 4.315–4.449 V** (~24.5 W battery-side / ~28–30 W input) with auto step-down to **5.0 A** at `76%` SOC.
- **High Priority**:
  - CPU deep idle (`cpuidle` `idle-states` in `mt6853.dtsi`) + power-gating cleanup (remove `clk_ignore_unused`/`ignore_loglevel`, resolve `mtk-power-controller` `sync_state()` pending on `postmask0`/`dither0`/`dsc0`, evaluate CONNSYS suspend power).
  - SoC LVTS thermal sensors & `thermal-zones` / `cooling-maps` (`CONFIG_MTK_LVTS_THERMAL=y`).
  - Enable Bluetooth Low Energy (`CONFIG_BT_LE=y` in `rmx2111_defconfig`) and verify BT A2DP/HFP audio.
- **Medium Priority**:
  - Hardware video codec enhancements: zero-copy DMA-BUF / GPU detile to cut VDEC CPU usage; GStreamer & Firefox/Chromium V4L2-M2M integration.
  - Camera enhancements: hardware-encoded video recording (`libcamera` → GStreamer → `h264_v4l2m2m`/`hevc_v4l2m2m`), ISP/IPA tuning (CCM/AWB/LSC/low-light AE) for all 5 sensors, flash sync, and silencing `dw9719` `-6` log when power rail is off.
  - Audio details: 3.5 mm headset mic & inline buttons (`accdet`), BT audio, `mt6359` DT `dmic-mode` / `audio-routing` cleanup.
  - Wi-Fi / CONNSYS cleanup: optional `txpowerctrl.cfg` warning (`-2`) and `s2idle` resume `[MCU PC FROZEN]` log.
- **Low Priority**:
  - Trim unused non-MTK platform drivers from `rmx2111_defconfig` to shrink `boot.img` and speed up builds.
  - Evaluate enabling `&ovl_2l0` (multi-plane overlay), ZRAM tuning, and minor upstream naming cleanups.

*(Fingerprint and Cellular/Modem remain separate unimplemented subsystems.)*
