# PECM30：实机 NR 注册后的停用故障（2026-12-14）

接 [NR 注册](pecm30-ims-nr-live-20261214.md) 和 [关停顺序](pecm30-ims-continuity-20261214.md)。目标仍在正常 #305 boot `ec17b3da-190d-4d70-b298-7e429d4def15`。本轮只请求了一次 D-Bus `Stop`，没有停 MM、MUX 或切换制式；**当前已不再注册**。此前重复读到 SIP 200 和相同 revision，不能据此宣布续注册通过。

## 实机证据

`artifacts/pecm30-ims-lte-live-20261214/` 保存 `nr-before.json`、`nr-stop.stderr`、`stop-triage.json`、`sequence.jsonl`、`post-nv-health.json`。`nr-release.json` 为空，不存在成功回执。`artifacts/pecm30-ims-continuity-20261214/observed.jsonl` 的只读观察已经结束。按本机单调时间计：

| 相对 Stop | 事件 |
| --- | --- |
| 之前 | 注册回执后 2076 秒仍为 NR、服务 5、接口 100 代次 1、前缀已确认。默认 WLAN，无普通承载。 |
| +5.210 至 +5.556 秒 | 助手应用下线、确认本地配置并交给 MM 发送。 |
| +5.796 至 +6.053 秒 | 终结拒绝，随后 `holding → held → uncertain`。`ims_hold=1`、`lhif_mapping=N`、`run=Y`，这不是释放。 |
| +32.002 秒 | 内核输出 MD MCU `Fatal Error (0x305, 0x8888041b, 0xcccccccc)`。这是异常日志时间，并非证明固件何时开始异常。 |

观察中 `EIREG` 状态从 1 变 0、RAT 由 5 变 10、扩展由 2 经 3 到 1，`ESIPREGINFO` 0/200 变 0/0。`private-network-detached=false`；配置和通知均故障，确认计数 4、队列 0、两个意图保留、助手退出。没有记录此次原始 CME 数字，不能套用上次 #304 的 5636。语音之前无操作、无通话；后续 `md_exceptions=1`、`svc_irq_fault=-110`、`speech_fault=-5`、`ims_speech_state=unconfirmed`。原始 NV 五块仍只读且全量哈希一致；未合并 COW、发短信、拨号或开普通移动数据。

## 原机对照及下一步

核验原机 RIL SHA256 `7349eb16…`。IDA：`0x43cc90` 对命令 102 明确返回地址族 0；`0x41a348` 将下线方向和该值交给 `0x420abc`，有效映射下经 `0x43be08` 分配，`0x43fc64` 格式化。现有 `down,0` 与该路径一致，不凭猜测改成 2。原厂读到一行响应后有记录并返回 0 的路径，不能将其视为基带明确接受，更不能把所有错误升级为成功。MD 镜像 `b1f6cccc…` 未直接命中该四字节小端常量，尚不能归因于承载超时、NV 或接口确认中的任一项。

LTE 预备工具已存放在手机 `/var/lib/pecm30-ims-lte-window-baa1b143`，未执行模式变更。`artifacts/pecm30-ims-lte-prepare-20261214/` 有离线回退 10 项及 ARM64 模拟插件 `Stop`、`GetStatus`、7 种不安全状态拒绝、语音退役记录。模拟成功路径不能替代实际失败。新窗口要求全新启动、无活动 IMS/DMA、同一 MM 持有者、安全回退；`handoff.py` 还要求正常释放证据，不适用当前故障。#305 的 `ims_stop` 要求无 MD 异常、无语音未确认状态，本次不能按普通隔离停机处理。不得重试 Stop、清理意图、热换或强制卸载 DMA。先核对基带异常路径和原厂响应处理，再安排受支持的冷恢复。

## 留存错误码（仅本地）

MM 1.24.2 `src/mm-error-helpers.c` 将未列举的数字 CME 映射为通用错误 100，并在固定前缀后的十进制文本中保留原数字。此前控制器只留下 `private-interface-rejected`。`scripts/mm-ims-control-pecm30.c` 在确认是移动设备拒绝、且完成所属命令检查时，保留 `private-interface-mm-error`；只有严格匹配该格式、范围为 0 至 65535 的纯十进制数才增加 `private-interface-cme`。不输出原始字符串、不将 100 反推为 5636、不把拒绝视为成功，未改变下线或隔离动作。

`artifacts/pecm30-ims-stop-fault-20261214/`：原版缺字段的负对照、新版拒绝专项 9 项、全套控制器 119 项、核心 6 项和 D-Bus 1 项通过。新增测试中的 5636 是合成样本。此变更尚未部署，不可推断本次实机原始拒绝码或异常根因。`ril-*.json` 保存本机 RIL 对照；`health.json` 再次核对 5 块只读原始 NV、无普通承载和无呼叫。`private-owner.tar` 是本 boot 私有持有者和事件记录的本地备份，不分发、不作下次启动的租约、不代表已释放。
