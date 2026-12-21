# PECM30：normal CCIF 物理唤醒与第二次 RTC 深睡

后续已完成120/300秒请求的连续两轮测试，当前counter9；清理候选已打包但未部署。
最新状态见[长窗口、重复恢复与资源生命周期](pecm30-radio-long-sleep-and-lifetime-20261210.md)。

## 60秒阶段结论

目标仍为 serial `PECM30TEST000001`，boot
`0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f` / #303；MD `5b154988`、SCP `a064a13f`、
wrapper `dd87931a`、bundle `2cb1f812` 和 CB MM 插件均未更换。
LTE-only/home/attached/有效信号 → 原全 RAT/NR 的往返已经实测通过，不能再写作
“Linux 只证明 NR、LTE 仍停留搜索”。当前恢复原模式、NR/home/attached、recent signal36。
基础 LTE 驻网不等于 LTE 数据面、跨覆盖、弱信号或 SA/NSA 已验收。

在首次13.503514155秒RTC深睡之后，新增一个物理MD唤醒证据和另一次RTC窗口通过。
当时kernel success7/fail0，driver attempts/suspend/resume7、noirq6、refused0，fault/
exception均0；原MM2943和MUX2873、原启动/BROM记录不变，NRestarts0。
四个sleep target仍masked，未启用自动睡眠。

## 原30/60/120/300秒系列：第一轮提前唤醒后停止

`pecm30-radio-sleep-series.py` 只接受冻结的首轮RTC深睡结果与连续counter/owner，
每轮均要求真实CLOCK_BOOTTIME相对MONOTONIC增加、唯一RTC子IRQ、alarm自然触发，
并要求正常MM的新TX及物理RX。任一失败立即停止，不重试、不删除旧证据。

实际第一轮30秒请求：

| 项目 | 实际结果 |
| --- | --- |
| 本轮实际暂停 | 25.699381079秒 |
| `pm_wakeup_irq` | 133 → 223 |
| IRQ223来源 | `MT_SYSIRQ 194 Level pecm30-md-ccif`，normal而非exception |
| 唯一RTC子IRQ | 3 → 3，未触发 |
| 返回时RTC alarm | 仍为本轮设置值，随后仅清理自己的alarm |
| 本轮恢复收包 | 实际AT RX409字节 |
| 当时PM累计 | suspend/resume6、noirq5、kernel success6/fail0 |

该轮原始结果仍是 `failed-no-retry`，**不算30秒RTC窗口通过**；60/120/300秒均未由
该系列执行。独立只读审计 `pecm30-radio-ccif-wake-proof.py` 才将它认定为
`physical-normal-CCIF-wake-and-native-owners-verified`，没有改写原失败结果。

物理证明来自同一轮实际deep entry/exit、时钟增量、内核记录的真实唤醒IRQ及未触发
RTC，不是 `enable_irq_wake()` 返回成功。内核 `irq_pm_handle_wakeup()` 通过
`pm_system_irq_wakeup()` 记录该来源。这里没有验证MD WDT SPI78或物理电源键。

## 接收诊断与独立60秒RTC请求

先做75秒有恢复保护的AP侧 `at_rx_dump` 只读接收采样，只看到正常MM的CEREG/CESQ/
CGATT/COPS后台查询回复，没有复现409字节唤醒帧。之后新建一次独立60秒RTC请求，
严格以前一轮counter6和原owner为前序，不重放已停止系列。
两次采样均未发送额外AT命令、未裸开MM持有的端口、未改基带屏幕状态或上报策略。

独立60秒请求的结果：

| 项目 | 实际结果 |
| --- | --- |
| 结果 | `online-MD-RTC-window-and-native-owners-verified` |
| CLOCK_BOOTTIME前/后 | 2793738853319 / 2852855696480 ns |
| CLOCK_MONOTONIC前/后 | 2749535558703 / 2750646631939 ns |
| 本轮实际暂停 | 58.005769925秒 |
| 唯一RTC子IRQ | 4 → 5 |
| 返回时RTC alarm | 空，确已自然触发 |
| `pm_wakeup_irq` | 223 → 133，PMIC父IRQ，与RTC子IRQ增量一并判断 |
| 当前PM累计 | suspend/resume7、noirq6、kernel success7/fail0 |

60秒为RTC整数秒的设置请求，不冒称实际暂停恰好60.000秒；严格判据同时核对设置后
剩余窗口和时钟增量。本次没有复现normal CCIF早醒，也没有取得足以解码前次409字节
帧的本轮接收payload，故**该包具体AT内容仍未知**，不能据此猜测或发送屏幕状态命令。

采样服务已成功结束；EXIT恢复与150秒兜底timer均核对：`at_rx_dump=0`，restored标记
存在，timer inactive，RTC alarm为空，没有留下trace或新自动睡眠策略。
恢复后另做有界只读观察，约3.01秒内正常MM TX增加56字节、物理RX增加10包/116字节、
normal IRQ增加10，故障仍0；不是仅从MM缓存读取registered。该采样没有发命令或数据。

## SCP同boot清理候选：仅本地，不是恢复已实现

`out/pecm30-scp-cleanup-20261210/module/` 从已验收模板源码做最小映射生命周期修正：

- 部分 `ioremap` 失败时调用统一清理再返回ENOMEM。
- `scp_pwr_unmap()` 补回遗漏的 `stage_mem`，清空全部14个映射指针，重复清理安全。
- `core1` 原本已经正确unmap，不存在这次新修复core1泄漏的结论。
- 不改变供电顺序、firmware指令、板级模板或AP/SCP IMU策略。

18个实际C场景、ASan/UBSan、2项Python回归和ARM64 W=1构建通过。
源码SHA256 `22306aaa16a7ae33833c61fd66868b6d128038a6ad84009b6c53d8beb238e8d6`，
候选模块 `725cbce86a2625449d243739a7d855172108207ea44eb4709d301c3c8cf158b8`。
此阶段候选尚未打包；后续已严格差量打包，尚未部署/加载，线上SCP仍为 `a064a13f`。这只是异常恢复的前置修正，
不能称同boot基带重启、WDT或data-owner协调已经闭环。

## 验证与剩余范围

最新完整聚焦回归为206项Python测试/35套件通过，覆盖旧178项与新的系列门禁、
物理唤醒只读审计、SCP清理、两份接收采样保护；不是206次硬件测试。
失败的早期测试日志及旧封存检查点保持原样。

仍待完成：更长/多轮系列、拔线真实待机功耗、自然失网/跨小区、异常恢复及
data-owner协调、MD WDT SPI78、SA/NSA和弱覆盖体验。无人值守时跳过物理电源键、
拔线等需人工配合项目。不用 `COPS=2` 冒充自然失网，不用旧数据面成功替代本版验收。
本轮无短信、通话、蜂窝IP测试，无分区/NV/USB角色写入。

证据保存在工作区以下目录及设备同名 `/var/lib/`，不依赖 `/tmp`：

- `artifacts/pecm30-radio-sleep-series-20261210/`
- `artifacts/pecm30-radio-wake-rx-20261210/`
- `artifacts/pecm30-radio-suspend-rx-20261210/`
- `artifacts/pecm30-scp-cleanup-20261210/`

原始归档含设备/SIM私有信息，不公开分发。当前完整目标仍未完成。
