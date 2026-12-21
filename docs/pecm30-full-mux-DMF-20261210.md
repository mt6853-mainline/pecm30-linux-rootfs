# 完整 MUX 被动取证：新405字节包确认为DMF网络信息

后续已完成一次真实源时钟REQ/ACK及归还，on/off1、PM17/noirq14、原进程/owner未变，见
[真实源时钟验收](pecm30-source-clock-real-20261210.md)。本页以下保持清醒采样当时的0计数事实。

## 新证据，不改写旧唤醒包

目标仍是serial `PECM30TEST000001`、boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303，
原V12包、MM68345/NRestarts1、MUX21362/NRestarts0及MD/owner/SCP实例未变。
本轮仅做180秒清醒态被动采样，没有再次睡眠、复位、发送附加AT或启用蜂窝IP。

旧AT接收诊断每个物理包只打印前64字节，无法解码405字节包。核对原始n_gsm源码和模块后，
新控制器临时设置其现成 `debug=4`（DBG_DATA），取得完整收发hex dump；没有启用会影响
载波语义的DBG_CD_ON位2，没有修改内核或模块，也没有裸开MM持有的任何TTY。

| 项目 | 实测 |
| --- | --- |
| RX | 2772字节，181个物理包；完整MUX日志字节数与独立驱动计数完全一致 |
| TX | 2940字节；完整MUX日志字节数与独立驱动计数完全一致 |
| 新大包 | 物理405字节，DLCI2 UIH帧，AT文本398字节，帧头FCS和完整长度通过 |
| 新通知 | `+EDMFAPP: 20000,203,...`，窗口内此通道只有这一帧 |
| 普通MM流量 | 仅CGATT、COPS格式/查询、CEREG及CESQ；逐字节TX帧已重新拼回完整命令，无EDMFAPP请求或未完成命令 |
| 异常/PM | exception0，PM17/noirq14、kernel17/0及原owners保持不变 |

新通知的内核接收时间为27092.904308秒。相邻历史同长度物理包在25288.271144和
23483.779291秒，间隔约1804.63/1804.49秒；历史包没有完整payload，不能把“同长度、相近
周期”冒充内容证明。本轮没有睡眠，因而也不构成一次新的“该报告造成唤醒”实测。
原RTC300仍是物理MD提前唤醒、payload未捕获，**不能回填为已确认EDMFAPP**。

## 本机原厂RIL对照

IDA MCP只读分析的是本机采集的libmtk-ril.so，SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`，没有修改数据库或固件。

- `0x399b38 RmcNetworkUrcHandler::handleDmfNetworkInfo` 将EDMFAPP作为DMF网络信息处理，
  分离第一项和余下字符串，记录 `EDMFAPP NWInfo` 并交给TelCore。
- 原Android已有的radio日志也记录同类 `20000,203` 报告；不是只有Linux出现。
- `0x416efc requestSetNecReportPeriod` 对上层正整数乘1800，再格式化
  `AT+EDMFAPP=2,5,%d`；上层0或负值直接报data error。它不证明0是合法关闭值，也没有
  提供当前周期查询和恢复原值的办法。
- `0x4171e0 requestSetNecConfig` 发送 `AT+EDMFAPP=2,4,%u`，参数命名moduleId；
  当前未证明0的语义，不能猜作总开关。另一个getDmfNwData发送带字符串的20000/203请求，
  不是通知周期查询。

因此本轮没有照抄setter、延长周期、盲发关闭、屏蔽物理MD IRQ，或新增已经存在的MM忽略
处理。AP忽略URC不等于能消除它已经触发的物理唤醒。后续须先找清实际配置/查询与恢复
契约，再判断是否需要把它纳入睡眠期通知策略，不能只为让300秒窗口全绿而关闭未知功能。

## 收尾与证据

- 控制器 `scripts/pecm30-md-passive-mux-trace.py` SHA
  `dffece70a0fe8f35d8f37b2278ef0d1358ff830a6be500a683ba88a32caf14a3`，默认离线。
  固定serial/boot/generation、原模块和PM17观察器hash，复用现有PM锁；一次路径不可重放。
- 实机unit `pecm30-passive-full-MUX-v1-5521` exit0；180秒主采样、220秒运行上限及独立
  240秒恢复timer均已终止/GC。实际 `debug=0`、`at_rx_dump=0`、RTC空、PM_test none、
  八核/USB configured/WLAN/NR注册正常，四sleep target仍masked，原V16窗口失败保留。
- 私有原始归档 `artifacts/pecm30-md-recovery-20261210/device-passive-full-MUX-v1.tar.gz`，
  SHA `c5a677de72ab8bc5ab45698bf249228ab83503e2a620f560ad98e1b2246bc544`。
- 含实际最终health/units/policy的私有检查点 `device-passive-full-MUX-v1-checkpoint.tar.gz`，
  SHA `d4b1bacdc622c8ab6b7430cc0e97098696f8f709c25806025ddebbf38beaeb09`。
- `ida-own-ril-EDMFAPP-v1.json` SHA
  `62931c95171e348ec7fa85ce0c043b0fb25fd5d964fafc04affdae3d2faa4522`。
- `scripts/analyze-pecm30-full-mux.py` 严格校验hex偏移、完整帧和帧头FCS，分别处理RX/TX，
  重组逐字符发送的AT命令；旧64字节解码器未放宽。解码报告为
  `passive-full-MUX-v1-analysis-v2.json`，SHA
  `fbafdacd57a86b573ed38d7b4856d6f71052c7dc1d67e8240ff64e26cbf23ce9`。
- 15项新测试含真实归档回放、原厂反编译、全量字节/命令校验及成功/中断恢复。首次测试
  误要求正常MM的TX累计不变，已修为独立核对实际+2940，同时保留全部PM/故障/owner不变断言。
- 全量102套件/556项Python测试通过、失败0；`full-regression-full-MUX-v1.log` SHA
  `421408fc43d238de307459024ceb792fe31221b6d41a9498dbc7df82a5ec7a54`。

以上不是最低功耗或完整异常恢复闭环。source-clock真实请求仍0，下一项仍需补齐安全故障
收尾后才允许实机REQ/ACK；完整MD异常/自然失网、弱覆盖/跨小区、SA/NSA、新整套软件冷启动
和待机耗电未完成。无人值守继续禁止短信/通话/蜂窝联网；完整目标保持active。
