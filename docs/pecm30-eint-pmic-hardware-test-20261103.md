# PECM30 EINT / PMIC / RTC 报警真机测试（2026-11-03）

PECM30 `PECM30TEST000001` 已用 `fastboot boot` 临时启动内核 #51。
EINT、PMIC 中断域、RTC 报警 IRQ 均正常注册，连续三次报警通过；GPU
离屏回归通过，屏幕保留正常原生 DRM 控制台。

## 中断测试结果

| 项目 | 结果 |
| --- | --- |
| EINT / PMIC 父中断 | EINT118 → Linux IRQ133，正常注册 |
| PMIC RTC 子中断 | 硬件 IRQ64 → Linux IRQ150，正常注册 |
| GPIO 中断描述 | 使用虚拟 pin208，物理 GPIO118 不参与 |
| 连续报警 | 三次，每次设置在 RTC 当前时间的 5 秒后 |
| 实测等待 | 4.341、5.000、5.000 秒；首轮包含当前秒的小数部分 |
| 用户态事件 | 三次均为 `0x1a0`，包含 RTC_IRQF 和 RTC_AF |
| RTC IRQ 计数 | 0 → 3 |
| PMIC 父 IRQ 计数 | 0 → 12，结束后保持稳定 |
| 测试结束 | 程序返回 0，报警已关闭，没有写 RTC 当前时间 |

启动不再出现 `Failed to add EINT` 或 `Failed to request alarm IRQ`。
结束后的两次空闲快照中，RTC 计数保持 3、父中断计数保持 12，没有持续中断。

测试程序为 `scripts/pecm30-rtc-alarm.c`，使用 RTC_RD_TIME、RTC_WKALM_SET、
RTC_WKALM_RD 和 poll/read 核验时间、回读、IRQ 标志及实际等待时长。
发现已有启用的报警时会拒绝覆盖；本轮初始报警为关闭状态。它不会调用
RTC_SET_TIME，退出时关闭测试报警。

## 显示、GPU 与启动分区

原生 DRM 保持 FB62 / fbcon、1080×2400、标称 60 Hz，没有切换测试图，
最高模式仍为标称 90 Hz。GPU 自动加载后，Panfrost 的 12 帧 AFBC 默认配置
离屏检查通过，49152 个像素匹配；随后 runtime 状态为 suspended。
本轮没有发现 kernel panic、Oops、GPU fault 或作业超时。

从当前主线系统读取 GPT 分区名称，确认 lk、lk2、boot 分别为 sdc50、
sdc51、sdc52。三个分区 SHA-256 与此前保存的原始基线一致：

- boot：`583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550`
- lk、lk2：`cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15`

Android 的 ADB root 被系统设置禁用，本轮没有改变该设置；分区校验在
临时主线系统完成。没有使用 flash 命令；临时主线测试没有挂载或写入用户
数据分区。

## 产物与限制

测试目录为 `out/device-tests/20261103-eint/ram-01-eint-rtc/`。
镜像 SHA-256：`ff2ce4c20043caf368b3e257a3a6e5de6f918e4f8edd612d69c0604b394a905e`。
`initial-hardware.log`、`rtc-alarm-test.log`、`idle-baseline.log`、
`final-hardware.log` 保存中断、报警、显示、GPU、分区哈希和内核日志。
机器可读结论为 `validation-state.json`，源码快照位于 `source-tools/`。

这轮验证了系统运行期间的报警 IRQ，尚未测试系统 suspend/resume 唤醒。
RTC 年份仍报告 2086，而 Android 系统时间为 2026；已有 RTC range/epoch
解释问题仍需单独修复。本轮没有用修改硬件时钟来掩盖这个问题。

按用户无人值守要求，测试结束后通过测试看门狗返回 Android，再执行正常
关机。关机命令、Android 日志和 USB 退出观察单独保存在该测试目录；最终
关机结果以 `poweroff-state.json` 为准。

关机请求 `adb -s PECM30TEST000001 shell 'sync; reboot -p'` 返回 0，日志显示
Android 已开始卸载存储，ADB / fastboot 均退出。但此后同一序列号仍枚举为
`0e8d:20ff`、单一 HID 接口，不能确认已完全关机，也不能仅凭该接口判断为
关机充电模式。主机 USB 端口断电控制需要不可用的 root 权限，本轮未改变
端口供电。因此 `poweroff_verified` 保持 false，最终状态是关机请求已执行、
完全关机未获确认；没有把调试接口退出当作关机完成。
