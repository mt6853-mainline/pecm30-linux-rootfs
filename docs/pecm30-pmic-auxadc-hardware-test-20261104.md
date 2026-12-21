# PECM30 MT6359 AUXADC 真机验证（2026-11-04）

内核 **#53** 已在 PECM30 `PECM30TEST000001` 上用 `fastboot boot` 临时启动。
新增的 MT6359 AUXADC 分辨率换算和电池电压状态位修复均已完成实机验证。
没有刷写分区，没有设置RTC当前时间，屏幕保留原生DRM正常控制台配置。

## 电池电压验证

同时读取三条路径各20次，共60个电池电压样本：

| 采样路径 | 实测范围 |
|---|---|
| MT6359 常规BATADC | 4299.719–4300.296mV |
| MT6359 阻抗VBAT | 4299.719–4300.296mV |
| MT6360 VBAT | 4300.000–4301.250mV |

MT6359 两条路径最大差0.385mV，与 MT6360 的最大差1.531mV。
所有MT6359原始值均落在有效15位范围内，不再带RDY位；两条路径的scale均为
`0.192260742`mV/LSB（即6300/32768），没有先前漏除分辨率的问题。
第一次单独读取时，常规和阻抗采样均为22368。

读取过程中没有返回错误或转换超时。这验证了实际转换路径和跨PMIC数值一致性，
没有使用外部仪表进行绝对精度校准。Android启动前的`dumpsys battery`只报告
`voltage: 4`，其单位/精度不适合作为mV对照，因此未用于判定通过。
返回Android后另存的`voltage_now`原始输出为4060，与临时内核采样存在差异；
采样时刻、负载和接口单位未统一，没有据此推导绝对校准精度。

## 回归与稳定性

- RTC日期仍为2026-11-04。连续三次5秒闹钟通过，实测4.238、5.000、5.000秒，
  事件均为0x1a0，RTC IRQ计数0→3。退出时关闭了测试闹钟。
- MT6360 ADC及IIO依赖从本次镜像冷启动后加载成功，没有沿用上一轮RAM中的模块。
- 10秒空闲对照中：MT6360父IRQ保持1，PMIC父IRQ保持6，RTC IRQ保持3；
  电源键、音量上和音量下的IRQ均保持0。没有观察到中断风暴或无操作键事件。
- 原生DRM状态保持fbcon / FB62、1080×2400、标称60Hz，未显示测试图。
  本轮未进行人工视觉确认或三个实体键逐键操作验证。
- 日志未见panic、Oops或BUG；bootloader及其他尚未适配外设的既有提示仍保留。
- boot、lk、lk2分区SHA256仍与原始基线一致。临时内核没有挂载手机存储分区。

电池SOC、电流增益/检测电阻、NTC曲线、PMIC温度校准与系统休眠唤醒不属于本轮
已验证范围，不能把本轮结果解释成完整电池或充电驱动适配完成。

## 产物和证据

已实测镜像：
`out/device-tests/20261104-peripherals/pmic-auxadc-local-build/boot.img`

SHA256：
`4f337b2db0c9e2cfb876fd4bb6826f42351b7e205d3a5118ebe789a10a47031a`

该目录保留了构建时的源代码、配置和模块快照，manifest已更新为已上机。
镜像使用480秒硬件看门狗返回机制，适用于临时测试，不替代无返回定时器的日常镜像。

本轮记录目录：`out/device-tests/20261104-peripherals/ram-03-pmic-auxadc/`。

- `android-before.log`、`fastboot-boot.log`、`initial-hardware.log`
- `pmic-adc-initial.log`、`battery-crosscheck.log`、`battery-measurements.json`
- `rtc-alarm-test.log`、`final-hardware.log`、`validation-state.json`
- `return-to-android.log`、`android-battery-after.log`、`poweroff-state.json`

采集结束后通过测试看门狗返回Android，确认型号和启动完成后，在12:51:41执行
`adb -s PECM30TEST000001 shell 'sync; reboot -p'`，返回0。ADB/fastboot退出，
随后同一序列号再次枚举为`0e8d:20ff`、单一HID接口。

**关机请求已执行，完整断电未获确认**。`poweroff_verified`和
`usb_departure_verified`均为false；USB状态保存在`usb-after-shutdown.json`。
没有把调试接口退出当作关机完成，也没有遗留后台测试或关机监控进程。
