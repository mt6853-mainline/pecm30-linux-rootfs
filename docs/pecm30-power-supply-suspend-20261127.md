# PECM30 供电补齐与系统睡眠实测（2026-11-27）

当前设备：OPPO PECM30 / MT6853，固定序列号 `PECM30TEST000001`。
基线内核：`7.3.0-00055-g3eb8974ab7f6-dirty #283`。
调试通道：WLAN SSH `alarm@192.0.2.145` + USB CDC-ACM。

**12-03 后续 #302：已补齐 GPU SRAM 供电消费者与耦合，推进到 Plasma
桌面四级 pm_test、默认唤醒策略的 systemd/logind deep（最长实测 302 秒），
软件锁屏及静音播放/丢弃采集流恢复通过。物理按键/拔线/正常关机重启按
无人值守要求跳过；全局 clock 参数仍在，当前 CPU DVFS 未恢复。
见 [桌面电源管理验收](pecm30-pm-desktop-20261203.md)。下文保留旧阶段事实。**

**最新状态（2026-12-03）：VRF12 在板级显式保持后已去掉全局 regulator
保电；#300 进一步补齐 PSCI 下线后的厂商物理关核握手，CPU 下线/恢复问题
已完成实机对照。四级 pm_test 全通过；s2idle 实测 21 秒，deep 连续三轮
请求 25 秒、实际 26 秒，由 RTC 唤醒，CPU/ACM/WLAN 在同一启动中恢复。
未刷分区、未切 USB 角色；clk_ignore_unused 仍保留，未宣称功耗或所有
LK 依赖已闭环。见 [最新供电/睡眠续测](pecm30-power-cpuhp-20261203.md)。
以下保留历史实测，不代表当前仍失败。**

## 1. 结论摘要

- 面板三路供电已由 GPIO regulator 管理，不再依赖 LK 常开：
  `panel-io`(GPIO41)、`panel-bias-positive`(GPIO137)、
  `panel-bias-negative`(GPIO138)。
- `regulator-dummy` 上剩余的唯一明确 consumer 是 LSM6DSM：
  `spi2.0-vdd` 与 `spi2.0-vddio`。已把两路都显式绑到 MT6359P 常开的
  1.8 V IO 轨 `VIO18`，并加入注释说明板上两路传感器电源共用该轨。
- 已生成移除 `regulator_ignore_unused` 的测试镜像；`clk_ignore_unused`
  暂未移除，避免把供电验证和时钟验证混在一起。
- `freeze`（s2idle）可以进入并返回。一次未解绑 UDC 的基线测试被
  mtu3 的 `ip sleep failed` / `-EBUSY` 挡住；解绑 UDC 后 `freeze` 成功，
  WLAN 保持在线、resume 后 ACM 可重新绑定。
- `mem`（deep）可以进入 suspend，但目前会在 CPU freeze 前被
  `Wakeup pending` 立即中止。关闭充电器/TCPC、蓝牙后仍是同一现象；
  关闭 CONNSYS/USB wakeup 后系统确实睡下去，但 25 秒 RTC 闹钟没有把它
  唤醒，设备离线。**因此 deep suspend/resume 还不能标记为完成。**
- 已定位并修复 mtu3 的一个状态问题：系统 suspend 做 soft-disconnect 后，
  `softconnect` 仍为真，`ssusb_gadget_ip_sleep_check()` 误以为 D+ 仍上拉，
  于是一直等 IP sleep 并超时。新增 `soft_disconnected` 状态后，系统
  suspend 的 soft-disconnect 路径会跳过这个错误的等待；resume 时恢复。
  这使“USB 线插着充电时也能 suspend”不再依赖用户空间解绑 UDC。
- 为下一次定位“谁把系统叫醒”，已打开
  `CONFIG_PM_DEBUG=y`、`CONFIG_PM_ADVANCED_DEBUG=y`、
  `CONFIG_PM_SLEEP_DEBUG=y`，新镜像会在唤醒路径打印
  `Triggering wakeup from IRQ N`。
- 约 32 秒复位已通过清除 MT6360 AP watchdog reset enable 得到缓解，
  寄存器证据见 §4.5。旧 `Watchdog enabled` 日志是注册时无条件打印，
  不能据此确认 TOPRGU 的硬件使能状态。2026-11-30 本地排查及新的测试
  保护条件见 [本地诊断记录](pecm30-local-diagnostics-20261130.md)。

## 2. 供电改动

`linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：

```dts
imu@0 {
	compatible = "st,lsm6dsm";
	...
	/* The stock board ties both sensor rails to the always-on 1.8 V
	 * IO supply.  Model them explicitly so regulator_ignore_unused is
	 * not needed to keep the IMU alive.
	 */
	vdd-supply = <&mt6359_vio18_ldo_reg>;
	vddio-supply = <&mt6359_vio18_ldo_reg>;
};
```

依据：

- 基线 `regulator_summary` 中 `regulator-dummy` 只剩
  `spi2.0-vdd` / `spi2.0-vddio` 两个 consumer。
- 原厂 Android runtime 与主线 runtime 中 `vio18` 都是 enabled、1.8 V；
  原厂传感器驱动 `lsm6dsm_secondary.c` 本身不控电，说明该轨由板级常开供电，
  不是由 SCP/传感器驱动动态开关。
- SPI2 的 IO 电平也属于 1.8 V IO 域，因此 `VIO18` 至少是 VDDIO 的合理归属。
  VDD 与 VDDIO 在该板上共用同一 1.8 V 轨，采用同一 phandle 表达。

说明：触摸屏 noflash 驱动没有 `regulator_get()`，其供电跟随面板
`panel-io` 的上下电时序；因此触摸节点继续不声明独立 PMIC supply，避免
凭空创建一条不存在的 VTP 轨。原厂 runtime 中的 `vtouch-supply = VTP`
属于通用 `goodix,touch` 节点，不是本机实际使用的 `oplus,tp_noflash`
节点。

### 2.1 CONNSYS LDO 电压范围（消除 LK 残留）

`mt6359.dtsi` 中 `ldo_vcn33_1` / `ldo_vcn33_2` 原来只有
`regulator-name`，没有 `regulator-min/max-microvolt`。regulator core
因此得到 `0..0 mV` 的约束；`mtk-consys` 上电时的
`regulator_set_voltage(3.3 V / 2.8 V)` 被拒绝，日志为：

```
vcn33_1: voltage operation not allowed
vcn33_2: voltage operation not allowed
```

两路实际停在 LK 留下的 3.5 V，且 `regulator_summary` 的约束也是
`0..0 mV`。原厂 Android/runtime 与 boot DTS 给出的范围是
`2800000..3500000`，其中 `vcn33_1_bt` 为 3.3 V、`vcn33_2_*` 为 2.8 V。

PECM30 DTS 现已显式补齐：

```dts
&mt6359_vcn33_1_ldo_reg {
	regulator-min-microvolt = <2800000>;
	regulator-max-microvolt = <3500000>;
};

&mt6359_vcn33_2_ldo_reg {
	regulator-min-microvolt = <2800000>;
	regulator-max-microvolt = <3500000>;
};
```

没有加 `regulator-always-on`：CONNSYS 仍按自己的上电时序
`set_voltage -> enable`，睡眠时也可以正常关闭这两路。

preflight 现在会同时检查：

- dmesg 中是否还有 `vcn33_[12]: voltage operation not allowed`；
- `regulator_summary` 中两路约束是否已变为 `2800..3500mV`；
- 已启用（use count > 0）时实际电压是否分别为 3.3 V / 2.8 V。
- `/sys/power/state` 是否包含 `mem`，且 `mem_sleep` 中存在 `[deep]`。

供电项不满足会输出 `RESULT: POWER FAIL`；没有 PSCI deep 会输出
`RESULT: DEEP FAIL`。两者都会阻止进入 suspend 测试。

测试镜像的 cmdline 已去掉 `regulator_ignore_unused`：

```
earlycon console=ttyS0,921600n1 console=tty0 consoleblank=0 \
root=PARTLABEL=linux rootfstype=ext4 rootwait rw init=/sbin/init \
clk_ignore_unused log_buf_len=8M systemd.unit=graphical.target \
systemd.debug_shell=ttyGS0
```

## 3. mtu3 suspend 修复

改动文件：

- `linux/drivers/usb/mtu3/mtu3.h`
- `linux/drivers/usb/mtu3/mtu3_core.c`

新增 `struct mtu3::soft_disconnected`：

- `ssusb_gadget_suspend()` 在系统 suspend 执行 soft-disconnect 时置位。
- `ssusb_gadget_ip_sleep_check()` 在 soft-disconnect 状态下不再把
  “D+ 仍上拉”当作 IP 可睡眠的前提。
- `ssusb_gadget_resume()` 恢复 D+ 后清位。

修复前基线日志：

```
PM: suspend entry (s2idle)
mtu3 11201000.usb: gadget (high-speed) pullup D- [...]
mtu3 11201000.usb: ip sleep failed!!!
mtu3 11201000.usb: gadget (high-speed) pullup D+ [...]
mtu3 11201000.usb: PM: dpm_run_callback(): platform_pm_suspend returns -16
PM: Some devices failed to suspend
```

这说明 USB 线插着时系统完全无法 suspend。用户空间解绑 UDC 可绕过，
但不应作为长期方案；内核修复后应直接验证。

## 4. 睡眠实测记录

### 4.1 解绑 UDC 的 `freeze`

设备侧：

```sh
GADGET=/sys/kernel/config/usb_gadget/pecm30
echo '' > $GADGET/UDC
rtcwake -m freeze -s 15
echo 11201000.usb > $GADGET/UDC
```

结果：

- `suspend_stats`: `success: 1`
- `PM: suspend entry (s2idle)` -> `PM: suspend exit`
- resume 后 `wlan0` 仍为 `192.0.2.145`，ping 网关成功
- `mtk-consys`: `consys_ready: yes`, `wifi_power: on`
- ACM gadget 重新绑定成功
- 但只停留约 1 秒，不是完整的 RTC 闹钟时长

### 4.2 `mem`（deep）与 `Wakeup pending`

未做 UDC 解绑时 deep 先被 mtu3 挡住；解绑后：

```
PM: suspend entry (deep)
mtk-consys 18002000.consys: suspend: hif_on=...
Disabling non-boot CPUs ...
Wakeup pending. Abort CPU freeze
Non-boot CPUs are not disabled
mtk-consys 18002000.consys: resume: ...
PM: suspend exit
```

关闭充电器/TCPC 的 `power/wakeup` 后仍是同样现象；关闭蓝牙
（`rfkill block bluetooth` + `systemctl stop bluetooth`）后仍相同。
这说明不是充电器或 BT HCI workqueue。

随后关闭：

```sh
echo disabled > /sys/devices/platform/soc/18002000.consys/power/wakeup
echo disabled > /sys/devices/platform/soc/11201000.usb/power/wakeup
```

再执行 `rtcwake -m mem -s 25`：

- 系统不再在 CPU freeze 前中止，说明早醒源在 CONNSYS/WLAN 或 USB 一侧
- 但 RTC 闹钟到点后设备没有回来；WLAN 与 USB ACM 均掉线
- 因此这次 deep 测试以设备离线结束，不能算通过

**当前判断：** `mtk-consys`/WLAN wakeup 是早醒的最可能来源；但 RTC
是否能从 deep 唤醒、以及 CONNSYS 域在 deep 下的恢复路径，还需要在设备
恢复后用带 `PM_DEBUG` 的镜像重新验证。

## 4.3 唤醒策略与充电状态修复（2026-11-27 第二轮）

设备在上一轮 deep 测试后 USB/WLAN 全部掉线，无法远程读取唤醒源。离线期间
继续修了两个会污染 suspend 判定的点：

### WLAN IRQ wake 只在 WoWLAN 时启用

`wlan_drv_gen4m` 原来在 `glBusSetIrq()` probe 时无条件
`enable_irq_wake()`。普通联网状态下 WLAN RX/TX IRQ 很频繁，这会让系统在
CPU freeze 前一直收到 wakeup event，表现就是
`Wakeup pending. Abort CPU freeze`。

现在：

- probe 时不再永久开启 WLAN IRQ wake；
- `mtk_cfg80211_suspend()` 只有 `wow != NULL` 时才调用
  `glBusSetIrqWake(..., true)`；
- `mtk_cfg80211_resume()` 调用 `glBusSetIrqWake(..., false)`；
- helper 用 `irqd_is_wakeup_set()` 保持 enable/disable 配对，普通 suspend
  不会在 resume 时对未启用的 IRQ 做 `disable_irq_wake()`。

涉及文件（connectivity 驱动是未跟踪的 vendor 目录）：

```
drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/hif/axi/include/hif.h
drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/hif/axi/axi.c
drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/gl_cfg80211.c
```

### MT6360 CHG_STAT=0x3 是 FAULT，不是非法值

厂商枚举为 `READY/PROGRESS/DONE/FAULT`，`0x3` 是 FAULT。原驱动在
`default` 分支返回 `-EIO`，导致用户态每轮轮询 battery `status` 都打印：

```
power_supply battery: driver failed to report `status' property: -5
```

现在按厂商行为把 FAULT 映射为 `POWER_SUPPLY_STATUS_DISCHARGING`，不再返回
`-EIO`。这不会直接修好 deep wake，但能消除持续的 udev/upower 状态错误，
也让后续日志里不再出现成片的 `-EIO` 噪声。

## 4.4 分级 suspend 自测流程

新增/增强脚本：

- `scripts/pecm30-wifi-resume-device.sh` 支持 `pmtest:devices`、
  `pmtest:processors`、`pmtest:core`、只读的 `preflight` 以及不挂起的
  `rtcalarm`；采集
  `regulator_summary`、`wakeup_sources`、`pm_wakeup_irq`、
  `suspend_stats`、RTC wakealarm/IRQ/wakeup 属性、WoWLAN 状态以及
  WLAN/RTC/USB/TCPC 中断。
- `preflight` 现在直接给供电判定：若 IMU 仍打印 dummy regulator，或
  `spi2.0-vdd/vddio` 在 `regulator_summary` 中仍挂在 `regulator-dummy`
  下，输出 `RESULT: POWER FAIL`；只有父轨为 `vio18` 才输出
  `RESULT: POWER PASS`。
- `rtcalarm` 用 `rtcwake -m no -s 8` 验证 RTC alarm 的完整路径：alarm
  到点后必须自动清空 wakealarm，并且 `mt6397-rtc` 子 IRQ 计数增加。它不进入
  suspend，因此不会让设备失联。
- `scripts/pecm30-sleep-selftest-run.sh` 在主机侧依次跑三个 pm_test 阶段，
  默认不进入真正的 firmware deep sleep；加 `--final` 才做真实 `mem`。
  每次测试先跑 `preflight` 和 `rtcalarm`；供电 FAIL 直接中止，RTC alarm
  自检不通过时跳过 freeze、拒绝 `--final` 真实 deep；pm_test 不设置 RTC
  alarm，使用内核自己的测试阶段延时返回。阶段设置和读回均须成功，否则退出。
- 真实 `mem` 首测会自动关闭 WoWLAN 和 USB system wake，只保留 RTC
  alarm 作为预期唤醒源。这样早醒时可以明确区分“Wi-Fi/USB 流量唤醒”和
  “RTC 路径失败”，不再把两者混在一起。`freeze` 和 pm_test 阶段不改
  这两个唤醒源。
- `scripts/pecm30-boot-wait.sh` 等固定序列号进入 fastboot 后临时启动镜像，
  并等待 rootfs SSH 回来；首次 SSH 探针在同一连接内停狗，随后安装并启用
  `pecm30-watchdog.service`。
- `scripts/pecm30-pstore-fetch.sh` 在强制重启后取回 ramoops 的
  `console-ramoops-*` / `dmesg-ramoops-*`。真实 deep 若卡在
  `suspend_ops->enter()`，`/var/log` 可能来不及落盘，PSTORE 是最后的
  可用证据。

推荐顺序：

```sh
scripts/pecm30-boot-wait.sh artifacts/boot-rootfs-desktop-powersupply6-vcn33-20261127.img
scripts/pecm30-sleep-selftest-run.sh
# 看 devices/processors/core 三份日志后，再决定是否：
scripts/pecm30-sleep-selftest-run.sh --final 25
# 若 --final 后设备失联，强制重启回 rootfs 后立即取回 ramoops：
scripts/pecm30-pstore-fetch.sh
```

`pm_test=devices` 验证所有设备 suspend/resume 回调（含 mtu3、CONNSYS、
WLAN）但不冻结 CPU；`pm_test=processors` 验证 CPU freeze 路径，是
`Wakeup pending` 最常出现的位置；`pm_test=core` 验证 syscore 路径但
**不会**真正调用 `suspend_ops->enter()`。只有 `pm_test=none` 的真实
`mem` 才会进入 firmware deep sleep；分级测试期间驱动回调或 CPU 停机
路径仍可能挂起，不能把“不进入 firmware”理解为保证调试通道始终可用。

Wi‑Fi 尚未恢复、ACM 是唯一通道时，可用 debug-shell 镜像并直接通过
`/dev/ttyACM0` 执行：

```sh
python3 scripts/pecm30-acm-run.py \
  --upload scripts/pecm30-wifi-resume-device.sh /tmp/pecm30-wifi-resume-device.sh \
  --command 'export LOG=/var/log/pecm30-acm-preflight.log; /tmp/pecm30-wifi-resume-device.sh preflight 0; rc=$?; cat "$LOG"; test "$rc" -eq 0'
```

不要用 libusb/pyusb 长期占用 debug shell 的 ACM 接口；解除占用触发 tty
hangup 后，`systemd.debug_shell` 不一定能及时在同一节点恢复。pyserial
直接打开 `/dev/ttyACM0` 不 detach `cdc_acm`，是无人值守测试的稳定通道。

### 4.5 RAM 启动约 32 秒复位：MT6360 AP/CHG watchdog

第一次 preflight 在启动约 31–32 秒后 USB 与 WLAN 同时消失。内核日志中
`mtk-wdt 10007000.watchdog: Watchdog enabled (timeout=31 sec, nowayout=0)`
与失联时刻接近，最初因此判断为 LK 留下的 TOPRGU watchdog。但后续实验
推翻了这个单一结论：

- 每次启动只 magic-close 一次 `/dev/watchdog`，设备仍固定约 32 秒复位；
- 常驻重新 open `/dev/watchdog` 反而会在约 2 秒内复位，因此用户态服务已
  改为一次性 disarm，避免二次启动 TOPRGU；
- 屏蔽 Plasma、只启动 `multi-user.target` 后仍有相同的约 32 秒窗口。

原厂 DT 同时打开了 MT6360 的两个复位源：

```dts
/* vendor mt6360 core */
apwdtrst_en = <1>;

/* vendor mt6360 charger */
en_wdt = <1>;
```

对应寄存器是 `CORE_CTRL2` bit 7（AP watchdog reset enable）和
`CHG_CTRL13` bit 7（charger I2C watchdog enable）。厂商 charger 代码说明
任意 I2C 读写都会喂 CHG watchdog；原厂系统持续轮询电池时不会超时，而
mainline 停止周期访问后就会在约 32 秒后触发复位。mainline 驱动既不喂狗
也没有关闭这两个 bit。

修复位于 `mt6360_charger.c` 的 `mt6360_chg_disable_watchdogs()`：charger
probe 时读取并清除两个 bit，同时打印旧值和新值。2026-11-29 用
`fix1` 镜像临时启动后，增强型 USB gadget `18d1:4ee7` 连续保持超过 **500 秒**
且设备未重启；随后 `fix4` debug shell 的实测寄存器打印为：

```text
mt6360-chg: disabled MT6360 watchdogs:
  CORE_CTRL2 0x82 -> 0x02, CHG_CTRL13 0x52 -> 0x52
```

即 `CORE_CTRL2` 的 bit 7 原本为 1，`CHG_CTRL13` 的 bit 7 原本已经为 0。
因此这次 32 秒复位的直接复位源是 **MT6360 AP watchdog reset
（APWDTRST_EN）**；对 CHG WDT 的清除是防御性处理，避免其他启动链或固件
状态再次打开它。TOPRGU 不再作为唯一根因。

TOPRGU 仍是独立的第二层复位源。`scripts/pecm30-boot-wait.sh` 的 SSH
探针会在同一连接内先 magic-close，`rootfs/archlinuxarm/` 也包含一次性
`pecm30-watchdog.service`。为了在 rootfs 服务尚未安装或无法 SSH 时做
无人值守验证，诊断 DTB 可加入
`mediatek,disable-boot-watchdog;`，`mtk_wdt` probe 会在启动早期停掉已运行
的 bootloader watchdog。该属性只用于 bring-up 镜像，普通生产 DTB 不应
默认设置。

`fix4` 虽然打包了该属性，但 debug shell 的 dmesg 中没有出现预期的
“Stopped bootloader...”记录，说明原实现只在 `WDT_MODE.EN` 已置位时才进入
停狗分支，无法证明 TOPRGU 已被处理。`fix5` 已改为：属性存在就无条件写
`WDT_MODE.EN=0`，并打印 `MODE` 修改前后的值，便于直接判断 LK 是否留下了
运行中的 TOPRGU watchdog。

注意：停狗只用于 RAM 调试启动。真实 deep suspend 的异常恢复仍应依赖
强制重启和 PSTORE，不应把“停狗”当作 suspend/resume 已通过的证据。

## 5. 构建产物

供电补齐镜像（未开 PM debug）：

- `artifacts/boot-rootfs-desktop-powersupply1-20261127.img`
- SHA256: `decb81f5a31102fd03b1178f988562e6824a64466783590a866ccfca9bf57408`
- cmdline 已无 `regulator_ignore_unused`

供电补齐 + mtu3 修复 + PM debug 诊断镜像：

- `artifacts/boot-rootfs-desktop-powersupply3-pmdebug-20261127.img`
- SHA256: `8dd917e971a9ade9bec21b6648e94192fe20320f0ffff0bda3a1e9b619756b0b`
- 含 `CONFIG_PM_DEBUG` / `CONFIG_PM_ADVANCED_DEBUG` / `CONFIG_PM_SLEEP_DEBUG`

`powersupply2` 是同一路线的中间产物；`powersupply3` 额外包含
`mtu3_start()`/`mtu3_stop()` 对 `soft_disconnected` 的清理，避免状态泄漏。

当前推荐镜像（第二轮唤醒/充电修复）：

- `artifacts/boot-rootfs-desktop-powersupply5-chgfault-wlanwake-20261127.img`
- SHA256: `7a057696e7400790199fa6e2e7d7c4b658bbc63625726b1973883b346d6ab029`
- 在 powersupply4 基础上增加：
  - WLAN IRQ wake 配对保护（普通 suspend 不再误 disable）
  - MT6360 CHG_STAT=FAULT 状态映射修复
- 编译日志：`artifacts/pecm30-power-suspend-20261127/build-chgfault-wlanwake-20261127.log`

当前推荐镜像（CONNSYS LDO 约束补齐，内核与 powersupply5 相同，仅 DTB 变化）：

- `artifacts/boot-rootfs-desktop-powersupply6-vcn33-20261127.img`
- SHA256: `b547dcdb816ca84f54a234813b111b20a0cae13b84a1d8bcad77afe6d2b8356e`
- DTB SHA256: `5aa84cdadf3baf41ee956854b1436931253981d671c49108f4fa8202e0103b89`
- cmdline 保持无 `regulator_ignore_unused`

MT6360 双看门狗修复镜像（2026-11-29）：

- `artifacts/boot-rootfs-desktop-wdt6360fix1-20261129.img`
- SHA256: `f4fecf8dce22f1c06106bff5de01bf821ee0a41c074007ab15a7c452f7fe4c9c`
- `artifacts/boot-rootfs-desktop-wdt6360fix1-peripheral-20261129.img`
- SHA256: `93e66481a1c9d79a8ba08b0c656b0f79f039521498b3fa7d710fe295f5bc5a5c`
- 实测 `fix1-peripheral` 启动后 ACM 连续在线超过 500 秒，无 32 秒复位

无人值守 debug shell 镜像（peripheral DTB + 启动早期停 TOPRGU）：

- `artifacts/boot-rootfs-desktop-wdt6360fix4-debug-peripheral-20261129.img`
- SHA256: `330ac621da7574cf7ed82caf908920382825f98d505f8ad74234f4e36fec824b`
- 附带 cmdline `systemd.debug_shell=ttyGS0`，用于没有 WLAN/SSH 时通过 ACM
  直接执行睡眠自测
- `fix4` 实测未打印 TOPRGU 停狗记录，不能视为已停掉 LK watchdog

- `artifacts/boot-rootfs-desktop-wdt6360fix5-debug-peripheral-20261129.img`
- SHA256: `7f8e2a0106aadc4387a71602655d77dff020ea86b4eb667390b4422596491276`
- 修正 `mediatek,disable-boot-watchdog`：属性存在时无条件停狗，并打印
  `MODE` 前后值
- 2026-11-30 实机启动后 ACM/ECM 均未出现 shell，约 274 秒后 USB 直接消失；
  不能作为停狗或 suspend 已通过的证据

- `artifacts/boot-rootfs-desktop-wdt6360fix6-debug-shell-20261130.img`
- SHA256: `da79ce83dfb91e3a856bbfeb08a98ad57f4424336154a07246d0b5b73f8799f4`
- 使用不带 `disable-boot-watchdog` 的普通 DTB，仅保留已实测超过 500 秒的
  MT6360 双 watchdog 修复；同时屏蔽
  `serial-getty@ttyGS0.service`，避免它和 `systemd.debug_shell=ttyGS0`
  抢占同一个 ACM tty
- 2026-11-30 `fastboot boot` 返回 OKAY，但 180 秒内没有出现 ACM；
  随后从 Android 只读取回该次 rootfs journal，确认早期 debug shell 的
  `208/STDIN` / `start-limit-hit`；日志窗口不足以判定整机后续状态或复位。

当前本地修正候选：

- `artifacts/boot-rootfs-desktop-localfix7-debug-20261130.img`
- SHA256: `b4986379f07385049ad73e3903a7ca8b560db8dce21e2d8e7f5b5616b0f9f2d9`
- 使用当前板级 DTB，构建时验证 IMU/VCN33 供电配置；保留 OTG 和默认
  peripheral 策略，自动屏蔽与 debug shell 共用 tty 的 serial-getty。
- 内核包含 watchdog 软件状态位修正；16 项本地回归、内核构建和解包核验
  已通过。2026-11-30 经固定序列号临时启动成功，但初次观察未取得 ACM/SSH，
  尚未执行 RTC 或 suspend；详见本地诊断记录。

2026-12-01 本地诊断候选（尚未启动）：

- `artifacts/boot-rootfs-acm-early-trace2-20261201.img`
- SHA256: `7f2391ec5aa5e8d69c8caccb20eb65da73b8a13942b017c61159177bc9ec1ce7`
- 当前 kernel/供电 DTB、正常 OTG 和默认 peripheral；仅多用户文本模式。
- debug shell 每秒重试且不耗尽启动次数；gadget 在 configfs 后、sysinit
  前运行，通过 Bash trace 输出执行记录，不依赖预先部署 overlay 新脚本。
- 目标 systemd 生成器、排序模型及解包检查通过；USB/选择保护 19 项、
  睡眠保护 16 项主机回归通过。详见 [本地诊断记录](pecm30-local-diagnostics-20261130.md)。

诊断 DTB 副本：

- `out/pecm30-debug-peripheral-wdt.dtb`：peripheral 模式并带
  `mediatek,disable-boot-watchdog`；该副本来自旧 DTB，缺少供电补齐，已弃用
- `out/pecm30-debug-wdt.dtb`：正常 OTG 模式并带同一属性

所有镜像都使用固定序列号 `PECM30TEST000001` 做 `fastboot boot`，不刷写任何分区。

## 6. 设备恢复后的验证顺序

以下留待恢复实机操作，本轮只做本地工作：

1. 若 Android 可访问，先以 `ro,noload` 读取 Linux journal 和
   `/var/lib/systemd/pstore` 归档，并保存当前 live PSTORE；之后
   才临时启动诊断候选。在 fastboot 运行
   `scripts/pecm30-acm-boot-preflight.sh`
   临时启动 trace2 并按固定 USB serial 等待 ACM，绝不手动写 USB 角色。
   优先确认 rootfs 和调试通道可用，再进入睡眠验证；不要使用旧 peripheral
   DTB 副本。overlay 的新版 gadget 阶段日志仍需有访问后单独部署。
2. 先确认基本回归：
   - `regulator_summary` 中 `spi2.0-vdd` / `spi2.0-vddio` 不再挂在
     `regulator-dummy` 下
   - `VIO18` 的 use count 增加且保持 enabled
   - `vcn33_1` / `vcn33_2` 约束为 `2800..3500mV`，已启用时分别为
     3300 mV / 2800 mV，dmesg 不再出现 `voltage operation not allowed`
   - WLAN 能连网，ACM 能登录
   - IMU `lsm6dsm_accel` / `lsm6dsm_gyro` 仍出数
   - 触摸、显示正常
3. 先跑 `scripts/pecm30-sleep-selftest-run.sh`。它会先验证供电和
   RTC alarm，再依次验证 `pm_test=devices/processors/core`；这一步不会
   进入真正 deep sleep，也不会因为 alarm 未触发而失联。
4. 不解除 UDC，再测一次 `rtcwake -m freeze -s 20`，确认 mtu3 修复生效。
5. pm_test 都通过后，运行
   `scripts/pecm30-sleep-selftest-run.sh --final 25` 做真实 deep sleep；
   从日志读取 `Triggering wakeup from IRQ N`、`active wakeup source`、
   `last active wakeup source`、`suspend_stats`。首轮 deep 会主动关闭
   WoWLAN/USB system wake，只让 RTC alarm 唤醒。
6. 若真实 deep 仍不能按 RTC 闹钟回来，优先区分：
   - 没有进入 firmware deep（看 `suspend_ops->enter` 前后日志）
   - 进入了但 RTC 没有唤醒（检查 `rtc0/device/power/wakeup`、
     `pm_wakeup_irq`、`/proc/interrupts` 的 RTC/PMIC 计数）
   - 醒来了但 WLAN/USB/显示没有恢复（看 CONNSYS/WLAN resume 日志）
   不要把“WLAN 有流量就立即唤醒”当成正常 suspend。
7. 若设备失联后被强制重启，先运行
   `scripts/pecm30-pstore-fetch.sh`，再判断是否真的进入了 firmware deep。
   新版会同时收集 live 节点和 systemd archive；live 为空不代表没有
   归档，也不能据此推断前次启动未到 ramoops 初始化。

补充：Xaga 的 6.18 参考分支目前明确有
`arm64: configs: xaga: Disable suspend as not working yet`，因此它只能
作为 CONNSYS/WLAN 电源与 DTS 结构参考，不能作为“deep suspend 已验证”
的依据。

## 7. 相关文件

12-02 晚补充：MT6853 PHY 的三项 VBUS/会话输入选择原本依赖遗留状态，
现已按本地原厂源码补齐，BusyBox 和现有 rootfs 的 ACM 恢复，WLAN
在 `.159` 联网。这只恢复了调试前提，仍保留 `regulator_ignore_unused`
和 `clk_ignore_unused`，没有执行 RTC/suspend，也未验收供电去 LK 依赖。
见 [PHY 会话输入修正](pecm30-usb-phy-vbus-20261202.md)。

- `linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`
- `linux/drivers/usb/mtu3/mtu3.h`
- `linux/drivers/usb/mtu3/mtu3_core.c`
- `scripts/build-pecm30-rootfs-boot.py`
- `scripts/build-pecm30-boot.sh`
- `scripts/pecm30-suspend-usb-detach-device.sh`
- `scripts/pecm30-wifi-resume-device.sh`
- `scripts/pecm30-sleep-selftest-run.sh`
- `scripts/pecm30-pstore-fetch.sh`
- `scripts/pecm30-boot-wait.sh`
- `scripts/pecm30-watchdog-guard.sh`
- `scripts/pecm30-acm-run.py`
- `scripts/pecm30-acm-boot-preflight.sh`
- `scripts/test-pecm30-sleep-local.py`
- `linux/drivers/power/supply/mt6360_charger.c`
- `linux/drivers/watchdog/mtk_wdt.c`
- `linux/drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/hif/axi/axi.c`
- `linux/drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/gl_cfg80211.c`
- `artifacts/pecm30-power-suspend-20261127/`
