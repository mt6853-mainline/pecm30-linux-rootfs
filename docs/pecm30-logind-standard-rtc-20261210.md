# 在线基带的标准 logind 调试链与 RTC 深睡验收

## 结论

同一 `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303、V12 包、原 MM/MUX/MD/SCP/owner 上，
标准 logind 的 **devices → platform → processors → core** 调试链及一次 **RTC 真实 deep**
已经通过。真实窗口请求 RTC+30 秒，进入前剩余 27 秒，实际暂停
**24,778,575,540 ns（约 24.78 秒）**；RTC 子 IRQ4→5、alarm 已消费、wake IRQ133。

恢复后同 MM68345 的新 modem5 原生重新查询能力、接管同进程旧对象的租约、恢复/query0、
再设置/query5，重新 NR/home/attached 且信号有效。没有重启 MM 服务、MD、SCP、owner 或
整机，没有短信、拨号、蜂窝 IP、NV、分区、USB 角色、内核或固件修改。

这是**标准用户态路径的一次短 RTC 深睡闭环**，不是长时待机、最低 SoC 电源态、真实电池
耗电或完整 MD 异常自动恢复完成。source-clock 实际请求仍为 0，12CCF/3rails 引用仍保留。

## 本轮实机链

| 阶段 | PM success | noirq | modem 对象 | 证据性质 |
| --- | --- | --- | --- | --- |
| 前一 devices | 10→11 | 8→8 | 0→1 | 标准用户态调试，原记录保留 |
| platform | 11→12 | 8→9 | 1→2 | 原动作通过，独立只读 witness 补验 |
| processors | 12→13 | 9→10 | 2→3 | 标准调试，新 EREG 查询与信号通过 |
| core | 13→14 | 10→11 | 3→4 | 标准调试，新 EREG 查询与信号通过 |
| RTC+30 秒 / none | 14→15 | 11→12 | 4→5 | 真实 Linux deep，RTC 交付及恢复查询通过 |

所有阶段均使用真实 login1 `Suspend(false)`，实际收到 PrepareForSleep，systemd-sleep
冻结/thaw user.slice，MM 默认 full remove/rescan；每个阶段单独保存请求前 journal cursor、
child invocation、前后快照、原生日志、RTC/调试所有权和独立 cleanup timer。恢复后实际
readback5 必须出现在**本次 resuming 之后**，并要求新鲜正信号，不借用旧日志或缓存状态。

RTC 的时钟、子 IRQ 和 alarm 在 systemd 动作返回后、等待 modem 重新探测**之前**采样，
不能靠探测期间迟到的 IRQ 冒充 RTC 唤醒。BOOTTIME−MONOTONIC 的暂停量使用实际值；标准
用户态准备允许有界 10 秒 awake 预算，不能把请求 30 秒说成实际睡满 30 秒。

特别注意：本机 **core 调试**也产生约 5.000 秒 BOOTTIME−MONOTONIC 差值。这仍是
`pm_test=core`，严格记为 debug，不能只凭时钟差宣布真实深睡。RTC 阶段另要求 `pm_test=none`、
选中 deep、RTC 子 IRQ 增加且 alarm 在实际返回时消费。

## 可选唤醒 IRQ 项的验收器错误

第一次 V14 链只执行了 platform。在动作已返回后读取 `/sys/power/pm_wakeup_irq` 得到
`ENODATA (61)`，原控制器因此退出，严格停止了 processors/core/RTC，没有继续下一阶段。
debug 不必产生物理唤醒 IRQ，该诊断项无数据不等于 suspend 失败。

- 原 platform 错误与唯一请求、原源码均保留；错误结果 SHA256 为
  `8f85d0a515d9192ac7d7345b53793dd583371b78b6c565626d0dcd0fc17fee6e`。
- 独立只读 witness 直接读取真实 PM12/noirq9、modem2、同 owner/进程、原生恢复查询、真实
  systemd child invocation，并调用冻结 `PM.verify(..., 'platform')`；没有重做 platform。
- 可选项现在记录 `{irq: null, errno: 61}`，不编造为 0；RTC 必需的子 IRQ/alarm 证据仍严格。
- 新 V15 campaign 以已独立验收的 platform 为前驱，只执行 processors/core/RTC，使用新的
  evidence/runtime/timer 名字；callback 明确带 `--campaign v15`，不改原 PM11 基线重放。

V15 根任务退出 0，unit 记录的运行计时约 69 秒，不能代替含 Linux 暂停的总时间。期间一次 SSH connect timeout 落在暂停窗口；只重读
原任务状态，未再次启动任务或复位。随后原 WLAN IP 恢复，ACM 按固定 serial 再枚举正常。

## 当前权威状态

- serial `PECM30TEST000001`，WLAN SSH `alarm@192.0.2.159`。
- manifest `6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97`；
  plugin `99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b`，本轮未更换。
- MM68345/NRestarts1、MUX21362/NRestarts0；当前 D-Bus modem5，不假定编号为 0。
- 原 MDfcba6745/owner3aa131af/SCP725cbce8，generation2/released1、stage6/refcnt2、
  ready/pinned、12CCF/3rails、fault0；source_requests_on/off0。
- kernel success15/fail0，driver attempts/suspend/resume15、noirq12。15 包含
  **12 debug +1 旧早醒 +2 RTC**，绝不是十五轮真实睡眠。
- NR/home/attached、有效信号、bearer 空、默认路由仅 WLAN；八核、USB configured、trace0、
  PM_test none、RTC 空。四 sleep target masked；所有本轮 controller/timer terminal。

`/etc` 持久 mask 的设备号/inode 全程保持不变；测试仅短窗发布原 vendor target 的受保护
运行时硬链接，独立清理后原 mask 重新生效。未为无人值守测试永久开放桌面自动睡眠。

## 工具和封存

- 新控制器 `scripts/pecm30-logind-radio-series.py` SHA256：
  `f3971dc902c61d244bdc9b2c907409033b4db15398f7fe49114e6fca96f93021`。
  原 V14 执行版单独保存在 `logind-v14-original-series.py`，SHA d8fc69bf…，不覆盖。
- 当前只读入口为设备 `logind-tools-v15/pecm30-logind-series-live.py`，SHA256：
  `3404aae5ea133c8a00f599a764975eac2c2c33264f702988eb44d9384a2eb7a8`。
  `hardware()` 返回 core/device/pm/reader；动态 modem 查询保留，snapshot 限定已封存 PM15/
  noirq12 和 modem5/原 owners。旧 PM11/Modem1 helper 拒绝新状态是正确的旧约束。
- 私有归档 `device-standard-RTC-v15-checkpoint.tar.gz` SHA256：
  `9941e6eae713efecc8ca766d4ce02755ea20d30ea967d04d7a6e6e8b47073903`，含原失败、platform
  witness、V15 三阶段、runtime/lease 所有权、工具及终态；不要公开设备私有信息。
- 控制器 13 项回归实际执行完整 stage 函数的模拟硬件流程，覆盖一次请求、晚到动作保护、
  foreign RTC 保留、失败停止、ENODATA、core debug 不冒充真实睡眠及新 campaign 隔离。
- `test-pecm30-logind-standard-RTC-evidence.py` 直接回放真实归档、冻结 PM verify、实际
  journal/native/RTC 验证函数和 hash lineage，不用 mock 宣称实机成功。
- 完整 **99 套件 / 529 项 Python 测试通过**，既有实际 C 子场景通过；日志
  `full-regression-standard-RTC-v15-v1.log` SHA256 为
  `90e0ec6c6311e7f858b423c95b54a3e4f453f2e855a7bc0af35aedc300d0203e`。

## 仍待完成

下一步接续标准路径的重复/更长 RTC 窗口及物理 MD 唤醒，保留一次性 lineage、失败停止和
独立恢复保护。真正耗电/最低电源态、实际 source-clock REQ/ACK、自然失网/完整 MD 异常与
data-owner 协调、弱覆盖/跨小区、SA/NSA、最新整套软件冷启动仍未验收。
当前版蜂窝数据面未验收；目标仍禁止短信、通话、蜂窝联网。完整 goal 保持 active。
