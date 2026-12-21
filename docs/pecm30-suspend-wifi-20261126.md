# PECM30 整机 suspend/resume、面板供电与 Wi‑Fi 恢复排查

日期：**2026-11-26**
内核：`7.3.0-00055-g3eb8974ab7f6-dirty`
运行环境：Arch Linux ARM + Plasma Mobile，WLAN SSH `alarm@192.0.2.145`。

> **2026-11-27 更新**：后续复现的“Wi‑Fi 打不开”并不是本文件的 suspend 问题。
> 驱动与固件初始化日志均成功，实际是 `systemd-rfkill` 持久化的 soft block
> 与 NetworkManager `WirelessEnabled=false`。修复与证据见
> [Wi‑Fi rfkill 持久化排查](pecm30-wifi-rfkill-persistence-20261127.md)。
>
> **2026-11-27 睡眠状态修正**：新的实测确认 `freeze` 可以成功返回，
> 但 `mem` 仍会被 `Wakeup pending` 早醒中止；关闭 CONNSYS/USB wakeup
> 后能睡下去，却未按 RTC 闹钟唤醒。因此本文件第 1 节“`freeze` 与 `mem`
> 都能进入并返回”只适用于早期一次未保留完整唤醒源的测试，不能当作
> deep suspend 已完成的结论。最新记录见
> [供电补齐与系统睡眠实测](pecm30-power-supply-suspend-20261127.md)。

## 1. 结论摘要

- 面板 I/O 与正负偏压已从“继承 LK 常开”改为内核 GPIO 管理：GPIO41（`panel-io`）、GPIO137/138（`panel-bias-positive/negative`），三者 `regulator-boot-on` 但不再 `regulator-always-on`。KDE DPMS 关屏后三路 regulator `use=0`、GPIO41/86/137/138 全低；开屏重新上电并读回 `DCS power mode 0x9c`。
- `rtcwake -m freeze` 与 `-m mem` 都能进入并返回，系统不卡死。用户确认“没卡住”，真正的问题是 **resume 后 Wi‑Fi 失效**；由于 WLAN SSH 是唯一远程通道，表现为整机掉线。
- Wi‑Fi 失效根因：`MT6853_POWER_DOMAIN_CONN` 为 `MTK_SCPD_KEEP_DEFAULT_OFF`。mainline 的 `genpd_sync_power_off()` 在系统 suspend 时只检查“域内设备是否都已 suspend”和 `GENPD_FLAG_ALWAYS_ON`，**不检查 runtime PM usage count**。CONN 域内只有 `mtk-consys` 一个设备，consys suspend 后该域被断电；而 Wi‑Fi/BT MCU 固件只在 `mtk_consys_hw_init()`（probe）里写入 EMI 并释放复位，resume 不会重放，MAC 驱动仍持有旧状态，于是 `wlan0` 存在但没有流量。
- 参考 xaga（MT6895）vendor conninfra `consys_platform_spm_conn_ctrl_mt6893()`：上电时 `pm_runtime_get_sync()` + `device_init_wakeup(dev, true)`，下电时 `device_init_wakeup(dev, false)` + `pm_runtime_put_sync()`。
- 修复：CONN 域增加 `MTK_SCPD_ACTIVE_WAKEUP`，`mtk-consys` probe 成功后调用 `device_init_wakeup(dev, true)`。这样 `genpd_finish_suspend()` 命中 `device_awake_path(dev) && genpd_is_active_wakeup(genpd)` 分支，跳过 CONN 断电；Wi‑Fi IRQ 仍通过 `enable_irq_wake()` 具备唤醒能力。

## 2. 面板供电

`arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：

```dts
panel_io:  regulator-fixed, gpio = <&pio 41  GPIO_ACTIVE_HIGH>, regulator-boot-on;
panel_pos: regulator-fixed, gpio = <&pio 137 GPIO_ACTIVE_HIGH>, regulator-boot-on;
panel_neg: regulator-fixed, gpio = <&pio 138 GPIO_ACTIVE_HIGH>, regulator-boot-on;
```

- 去掉 `regulator-always-on`，保留 `regulator-boot-on`，避免内核接管瞬间切断 LK 已经点亮的屏。
- 新增 GPIO41/137/138/86 的正式 pinctrl 节点；GPIO86 为面板 reset。
- BOE NT36672C 驱动现有 `vddio -> vsp -> vsn` 顺序已覆盖真正的上下电。
- 验证：KDE DPMS 需要设置
  `XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus WAYLAND_DISPLAY=wayland-1`
  后执行 `kscreen-doctor --dpms off/on`。直接写 `/sys/class/drm/card0-DSI-1/dpms` 是只读的。

## 3. Wi‑Fi resume 修复

### 3.1 代码

`drivers/pmdomain/mediatek/mt6853-pm-domains.h`：

```c
[MT6853_POWER_DOMAIN_CONN] = {
        ...
        .caps = MTK_SCPD_KEEP_DEFAULT_OFF | MTK_SCPD_ACTIVE_WAKEUP,
},
```

`drivers/soc/mediatek/mtk-consys.c`：

```c
/* probe 成功后 */
device_init_wakeup(dev, true);

/* remove */
device_init_wakeup(&pdev->dev, false);

/* 可选诊断：suspend/resume 打印 HIF_ON / MCU PC */
static const struct dev_pm_ops mtk_consys_pm_ops = {
        .suspend = mtk_consys_suspend,
        .resume  = mtk_consys_resume,
};
```

`mtk_consys_resume()` 连续两次读 `0x18007104`（HIF_ON，MCU PC 采样），相同则打印 `[MCU PC FROZEN]`，用于确认 MCU 是否真的活过 suspend。

### 3.2 为什么不是 `MTK_SCPD_ALWAYS_ON`

`ALWAYS_ON` 会让 CONN 在运行时也永不掉电，代价是 Wi‑Fi/BT 全关时仍常供电。`ACTIVE_WAKEUP` + `device_init_wakeup()` 只在 suspend 阶段阻止断电，运行时仍由 runtime PM 决定，和 vendor 行为一致。

### 3.3 已验证 / 待验证

- 已编译通过：`mtk-consys.o`、`mtk-pm-domains.o`、完整 `Image`。
- 测试镜像：`artifacts/boot-rootfs-desktop-connwake1.img`
  - SHA256：`ba03d204d41a3dca58a661e20b2057fae7d0c4418e7427d6e77b4776553f4416`
  - 含 #279 OTG 代码，未回退 USB role switching。
- 待实机验证：`freeze` 与 `mem` 各一次，resume 后检查 `wlan0` 能否 ping 网关、`mtk_wlan_consys/state`、`dmesg` 中 `[MCU PC FROZEN]` 是否出现。

## 4. 复现与采集

设备侧脚本：`scripts/pecm30-wifi-resume-device.sh`

```sh
sudo nohup /tmp/pecm30-wifi-resume-device.sh freeze 20 \
    >/var/log/pecm30-wifi-resume.out 2>&1 &
```

脚本会：清空 `/var/log/pecm30-wifi-resume.log`、抓取 BEFORE 快照、起 `dmesg -w` 后台流、执行 `rtcwake -m freeze -s 20`、resume 后再次抓取 CONNSYS/网络/dmesg 快照，并检查默认网关是否可达。它不切换 USB role、不重启手机。

主机侧：`scripts/pecm30-wifi-resume-run.sh freeze 20`，SSH 上传并后台运行设备脚本；SSH 在 suspend 时断开，resume 后自动重连并把 `/var/log/pecm30-wifi-resume.log` 拉回 `artifacts/`。

如果 resume 后 Wi‑Fi 没回来，需冷启动到 fastboot，用 initramfs shell 挂载 `PARTLABEL=linux` 读取该日志。

## 5. USB ACM/ECM 掉线的恢复

本次排查中出现了“USB 一直插着，但主机 `lsusb` 完全没有手机”的状态。不是 ACM 驱动缺失（`CONFIG_USB_CONFIGFS_ACM=y`、`CONFIG_USB_CONFIGFS_ECM=y`、`CONFIG_USB_MTU3_DUAL_ROLE=y` 均为内建），而是 MT6360 TCPC 的 DRP 翻转引擎在 host/source 状态下停住，MTU3 不注册 UDC，gadget 无法 bind。

恢复步骤：

1. 拔掉 USB 线。
2. 长按电源键 10–15 秒，直到完全黑屏、彻底断电。
3. 插回 USB，按住音量下 + 电源进入 fastboot。
4. `fastboot boot artifacts/boot-rootfs-desktop-connwake1.img`。

`fastboot boot` 只是热重启，不能替代第 2 步；TCPC 与 CONNSYS 的状态可能跨热重启保留。日常不要手写 `usb_role`。

## 6. 相关文件

- `linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`
- `linux/drivers/pmdomain/mediatek/mt6853-pm-domains.h`
- `linux/drivers/pmdomain/mediatek/mtk-pm-domains.c`
- `linux/drivers/soc/mediatek/mtk-consys.c`
- `linux/drivers/misc/mediatek/connectivity/wlan_consys/mtk_wlan_consys.c`
- `scripts/pecm30-wifi-resume-device.sh`
- `scripts/pecm30-wifi-resume-run.sh`
