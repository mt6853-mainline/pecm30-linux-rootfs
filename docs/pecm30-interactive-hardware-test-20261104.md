# PECM30 #55 实体按键与外设回归

2026-11-04，在 PECM30 / OP4E49（`PECM30TEST000001`）上使用
`fastboot boot` 临时启动 #55。未刷写分区，未挂载手机存储分区。

用户确认屏幕**正常显示 Linux 控制台**。DRM 状态为原生 mediatekdrmfb、
1080×2400、标称60 Hz，扫描缓冲由 fbcon 分配；没有自动显示测试图。
本镜像的 GPU、触摸 SPI4 父节点和触摸子节点均禁用。

## 实体按键

`pecm30-input-watch` 只读取 evdev，没有注入按键。

| 实体键 | 设备 | 按下 / 松开 | 未配对 / 重复 |
|---|---|---|---|
| 电源 | mtk-pmic-keys / event0，KEY_POWER 116 | 4 / 4 | 0 / 0 |
| 音量上 | mtk-pmic-keys / event0，KEY_VOLUMEUP 115 | 4 / 4 | 0 / 0 |
| 音量下 | gpio-keys / event1，KEY_VOLUMEDOWN 114 | 3 / 3 | 0 / 0 |

所有按键在退出时均已松开，没有 SYN_DROPPED。最初一组电源与音量上操作存在
重叠，随后也捕获了独立操作。用户只看到音量下在控制台输出中括号，这是控制台
处理按键的表现；evdev 已证明另外两个键同样工作。
这次验证了短按事件，未覆盖正式去抖评估、长按复位或休眠唤醒。

## RTC、电压与空闲中断

- RTC 日期为2026-11-04；连续三次5秒闹钟实测 **4.997、5.000、5.000秒**，
  事件均为0x1a0。退出时关闭测试闹钟，未设置硬件时间。
- MT6359 阻抗 VBAT、常规 BATADC、MT6360 VBAT 各采样10次，共30个有效样本。
  范围分别为4228.583–4229.160、4228.390–4228.967、4230.000 mV；
  所有样本最大跨度1.610 mV。未进行外部仪表校准，不代表 SOC、NTC 已完成。
- 10秒空闲前后，MT6360父IRQ、PMIC父IRQ、RTC及所有按键IRQ计数不变。
- boot、lk、lk2 SHA256 与原始基线一致。

第一次 ADC 采集按猜测的设备名匹配，没有取得样本；有效结果在
`battery-crosscheck-fixed.log` 和 `battery-measurements.json`。
旧 `idle-irq-watch.log` 最后的 BusyBox tail 选项错误已通过分开的 before/after
日志重新采集，判定依据为这两份成功完成的日志。

## 镜像与记录

镜像：[`ram-04-interactive-keys/boot.img`](../out/device-tests/20261104-peripherals/ram-04-interactive-keys/boot.img)。

SHA256：`817455f137a75331774a6b3f016c620e41d87f1bec170971e566ef3ed94f8fc3`。
这是带1200秒硬件看门狗返回期限的测试镜像，未覆盖日常镜像。

原始记录在 [`ram-04-interactive-keys/`](../out/device-tests/20261104-peripherals/ram-04-interactive-keys/)：

- `boot-session.json`、`fastboot-boot.log`、`shell-identity.log`
- `key-events.log`、`rtc-alarm-test.log`、`battery-measurements.json`
- `idle-irq-before.log`、`idle-irq-after.log`、`display-and-tail.log`
- `pre-return-check.log`、`return-watchdog-stop.log`、`validation-state.json`

采集后核对 PID122 的完整命令行，停止该看门狗喂狗进程，使硬件复位。
用户报告手机正在启动或已进入 Android，主机尚未重新确认 Android ADB。
用户随后要求继续触摸测试并表示稍后接回，因此本次尚未执行最终关机。
触摸驱动依然没有实机证据；后续专用 #56 镜像的结果单独记录。
