# PECM30：长窗口、重复恢复与资源生命周期

后续已实现持久CCF/供电owner及委托调用的新MD候选，并完成owner只读get/put实机
加载/卸载；尚未申请真实资源租约或加载新MD，运行基线和counter9不变。
见[持久资源owner的实现与验证边界](pecm30-md-persistent-resource-owner-20261210.md)。

## 当前实机状态

目标 `PECM30TEST000001`，SSH `alarm@192.0.2.159`；仍为boot
`0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f` / #303。
MD `5b154988`、SCP `a064a13f`、wrapper `dd87931a`、bundle `2cb1f812` 和CB插件不变。
原MM2943/MUX2873、原kernel/registered/BROM记录保持，NRestarts0。
当前NR/home/attached、recent signal36、bearer空，默认路由只经WLAN。

同一boot累计四级PM调试及五次真正deep；kernel success9/fail0、driver attempts/
suspend/resume9、noirq8、refused0，IRQ/TTY/PM fault和MD exception均0。
CPU0-7，trace0、RTC alarm空，四sleep target仍masked、freeze_filesystems0。
不把累计success9误写成9次真正deep。

## 本轮两次请求：完整RTC窗口与MD提前唤醒分别记录

`pecm30-radio-long-sleep.py` 固定已通过60秒请求的结果/after哈希、原boot/package/
owner及连续counter7，使用同一PM文件锁和已验收的单次sysfs写/RTC清理实现。
只执行一次120/300秒计划，不重放原30/60/120/300秒失败系列，也没有失败重试。

| 请求 | 实际暂停 | 唤醒证明 | 恢复后的正常原生收发 |
| --- | --- | --- | --- |
| 120秒 | 118.379085699秒 | RTC子IRQ5→6，alarm自然清空，当前轮deep entry/exit，无debug等待 | 约2.01秒内TX+56字节、物理RX+10包/115字节、IRQ+8 |
| 300秒 | 76.234349927秒 | normal CCIF IRQ223/MT_SYSIRQ194，RTC子IRQ6未变、alarm仍armed；本轮实际RX405字节 | 约3.00秒内TX+434字节、物理RX+20包/279字节、IRQ+20 |

第二轮原始 `result.json` 仍是 `failed-no-retry`、`requested_window_verified=false`。
独立物理证明核对同轮时钟、IRQ owner、RTC未触发、实际接收、PM回调、原owner和
非debug deep日志后，另存 `physical-wake-proof.json`，不改写原结果或冒称睡满300秒。
只有这类完整证明，且原始拒绝恰为“提前唤醒”时，才可记录实际恢复成功；未知IRQ、
缺包、回调/owner异常、清理或取证失败均中止。两轮都要求新TX和物理RX后才记录结果。

服务 `pecm30-radio-long-sleep-0e02` 已终止且Result=success，但计划总结果明确为
`physical-wake-recovery-verified-long-RTC-windows-still-incomplete`，不是两个完整RTC
窗口均通过。**300秒连续窗口仍未验收**，也不把正常基带唤醒本身当成基带故障。
自己的未触发alarm已清空，未留下trace、timer或新睡眠策略。

包括前序在内，已证明三次RTC唤醒（实际13.5035/58.0058/118.3791秒）与两次normal
CCIF物理唤醒（实际25.6994/76.2343秒）。这提升了重复恢复证据，不证明多小时稳定性、
拔线功耗、物理电源键或MD WDT SPI78。

## SCP清理包：已本地构建，未部署

`build-pecm30-radio-scp-cleanup.py` 从当前已验收模板包生成严格差量：

- 只替换 `assets/scp-pwr2.ko` 及其 `pins.json` 项。
- 仅增加 `scp_mapping_cleanup=idempotent-mapping-unwind-v1` 注记。
- 固件、板级模板、AP-IMU策略、MD模块、wrapper、插件、服务和安装文件不变。
- 输入包/模块哈希、全部原资产、vermagic及模板/所有权接口先校验，再创建全新输出。

候选仍是部分ioremap失败回收、补stage_mem、清空14指针的原本地修正；core1原已释放。
输出 `out/pecm30-scp-cleanup-20261210/staging/`，bundle manifest SHA256：
`4ff4286bf41e7ec060323c6592fd02888f450049ed78d1adfe2f41f4ab86da20`。
SCP模块仍为 `725cbce86a2625449d243739a7d855172108207ea44eb4709d301c3c8cf158b8`。
5项实际打包/差量拒绝测试及包内全量SHA核对通过。**没有上传、交换或加载该包**，
不把打包成功说成同boot硬件恢复已实现。

## 异常恢复的另一个真实缺口：bootstrap资源生命周期

当前MD源码 `out/pecm30-md-unowned-ims-20261210/module/pecm30-md-loader.c`，SHA256
`6eabe69e909e9ee3ed9d51ece70a5c8f3e90477647ce9efa3f11119f92740f04`：

- `enable_md_boot_rails()` 获取/启用VSRAM_MD和VMODEM，部分失败没有完整归还。
- `enable_vrfdig()` 明确按bootstrap-only保留VRF12句柄；此前不能直接put仍enabled
  的句柄，不能把这个历史修正反改成无条件put。
- 全文件没有真正的regulator_disable/put调用；`md_loader_exit()` 只停服务/TTY/IRQ，
  不归还这些供电引用，重新加载会丢失旧实例的句柄归属。
- CCF取得/启用的MD gate和TOP时钟也没有配套disable/put；TOP句柄未持久保存。

因此只补SCP unmap仍不能宣称完整MD冷恢复闭环，也不能在普通module exit末尾随手
disable：MD仍运行时断rail/clock会制造新的故障。需要明确硬件owner持有引用，并在
MM/MUX停机、数据owner协调、SCP接收者排空、MD关电/隔离ACK和SCP reset全部证实后，
才能反序归还自己取得的资源；任一步未知必须保留资源和故障锁止，不继续盲目重试。

工作区已有未接入运行路径的 `linux/drivers/pmdomain/mediatek/mt6853-md-resources.h`，
提供cold/off检查、资源引用与失败锁止，可复用而非重新猜电源序列。它仍缺当前bootstrap
路径中的完整CCF/ATF/flight/并发生命周期集成；新恢复世代也必须另记原始证据，不能
删除once-per-boot记录来重放旧启动器。当前没有据此卸载/复位在线MD或SCP。

## 原机RIL只读分析：屏幕状态不是一个通用ESCREENSTATE开关

IDA实例 `e24b8a5d5b43` 使用本机已采集 `libmtk-ril.so`，SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。
本轮只查xref/反编译，不修改数据库、二进制、firmware或基带设置：

- `0x37601c notifyEPDGScreenState()` 中的 `AT+ESCREENSTATE` 属ePDG/MobileWifi路径，
  不能当成通用蜂窝睡眠命令。
- `0x383a0c requestScreenState()` 实际调用NetworkState和SignalStrength两组URC过滤。
- `0x38ffb0 setUnsolResponseFilterSignalStrength()` 根据状态使用ECSQ=1/0；
  `0x3901e0` 的网络过滤按原机条件调整多类URC，不能直接整体套用到当前MM。
- EINFO两个字符串的xref落在 `0x2ea720` OEM构造函数，是初始化/警告上报设置，
  不是此处的screen callback。
- `updateEndcCapability()` 查询ECAPABILITY只表明能力，不能把它当作实际NSA连接证明；
  PS类型转换也不足以单独完成SA/NSA场景验收。

两次唤醒包的具体AT内容仍未取得，本轮trace为0，不能据长度405/409猜包或禁用关键
注册上报。未来PM通知应通过MM自有端口/原生生命周期接入，不建裸TTY旁路。

## 验证与剩余

229项Python回归/38套件通过，含真实文件打包、原始device归档独立重放、C/GLib及
既有实际C ASan/UBSan场景；不是229次硬件测试。失败的第一版夹具日志保留。
两轮原始文件、runner/审计器和正常运行只读状态已拉回工作区，未重写旧封存检查点。

原完整目标保持active：LTE基础驻网/模式往返和stock CCISM协商已通过，但自然失网、
完整异常恢复/data-owner协调、MD WDT、SA/NSA、弱覆盖/跨小区、300秒连续窗口及
真实长待机功耗仍待完成。无人值守不做短信/通话/蜂窝IP，不写NV/分区/USB角色，
不改firmware指令或AP IMU所有权；需要人工拔线/按键的场景继续跳过。

最新证据与后续入口：`artifacts/pecm30-radio-long-sleep-20261210/`，设备对应
`/var/lib/pecm30-radio-long-sleep-20261210/`。原始归档含私有信息，不公开分发、不放/tmp。
