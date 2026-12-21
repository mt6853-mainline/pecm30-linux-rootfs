# 标准长睡窗口、物理 MD 唤醒与源时钟只读探针

后续已单次实机REQ/ACK/归还成功，当前源请求on/off1，不再是0。PM17/noirq14、原owner/
MM/MUX及modem7未变；本页记录的V16窗口及execute=0只读阶段保留。当前入口和证据见
[真实源时钟验收](pecm30-source-clock-real-20261210.md)，不能重放旧0计数控制器。

## 实机结果：120 秒通过，300 秒未睡满

同一个 boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303、原 V12 包及 MM/MUX/MD/SCP/owner，
全新 V16 once 链以已封存的标准短 RTC 为前驱，只执行 120/300 秒两个窗口，不重放旧链。

| 请求 | 实测暂停 | 唤醒证据 | 窗口结果 |
| --- | --- | --- | --- |
| RTC+120 秒 | 110,668,581,853 ns | RTC 子 IRQ5→6，alarm 消费，wake IRQ133 | 通过；请求前剩117秒，标准用户态准备计入有界 awake 预算 |
| RTC+300 秒 | 122,113,282,468 ns | RTC 子 IRQ6未变，alarm仍armed，wake IRQ223 | **未睡满，失败保留，未重试** |

300 秒窗口在 systemd 返回后、modem 重新探测前的独立物理采样还证明：normal CCIF IRQ
事件 +1、物理 RX **1 包/405 字节**、native TX 不增；`/proc/interrupts` 把 IRQ223 映射为
`pecm30-md-ccif`。因此这是实际 MD 物理唤醒与恢复，而不是 RTC 送达或缓存驻网假象。
**没有捕获当时的 payload，不能猜测这包就是某种位置、短信、IMS 或其它通知。**

两轮恢复都新建 MM 对象（5→6→7），同一 PID68345/NRestarts1；原生实际 restore/query0、
新 set/query5、重新注册 home/attached 及有效信号通过。MUX21362、原资源/启动记录不变，
kernel 两轮均成功返回。原 `RTC300_full_window_verified=false` 等失败字段原样保留；
独立只读分类只增加“真实暂停及物理 MD 唤醒恢复已证明”，**不将它改成 300 秒通过**。

根任务因严格的窗口判据退出1，MainPID0；这是“未睡满所请求窗口”的验收失败，不是
kernel panic 或恢复失败。两轮均清理自有 alarm/运行时 target，独立 timer 已停止。

## 当前权威状态

- 目标 serial `PECM30TEST000001`，SSH `alarm@192.0.2.159`；当前 modem7，不假定为0。
- manifest `6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97`，
  plugin `99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b`，未更换。
- 原 MDfcba6745/owner3aa131af/SCP725cbce8、generation2/released1、stage6/refcnt2、
  ready/pinned、12CCF/3rails、fault0，source requests on/off 仍0。
- PM attempts/suspend/resume17、noirq14，kernel success17/fail0。17 包含
  **12 debug +1旧极早醒 +3 RTC +1此次物理 MD 提前唤醒**，不是十七次完整 RTC 睡眠。
- NR/home/attached、有效信号、bearer空、默认路由仅WLAN，八核、USB configured、trace0、
  PM_test none、RTC空、四sleep target masked，持久mask inode未改变。
- V16任务和两个 cleanup timer 均终止；没有再次发起睡眠、重启 MM/MD/SCP 或切 USB 角色。

unit 日志的运行计时不能代替包含 Linux 暂停的真实时间；这里使用返回时的
BOOTTIME−MONOTONIC、RTC 子 IRQ、alarm 及实际 PM阶段，不按“unit耗时”判断睡了多久。

## 时钟探针：仅实际只读加载，未发起 SMC

本地增加 `artifacts/pecm30-md-source-probe-20261210/module/`，复用已部署 owner 的 API。
默认 `execute=0` 只读经本机 ATF 确认的 SPM `0x10006430`，不直接写寄存器、供电或时钟。
explicit request 路径只通过现有 owner API 做一次 get/put；失败保留 owner 状态，exit 不
擅自补发 off。固定 board、serial、generation 门禁，17 个实际 C init/exit 场景及 ARM64
W=1 构建通过。

**实机只运行了固定 `execute=0` 的只读 controller：**

- 读回 `source_before=0x40`，REQ bit0/ACK bit4均未置位；其余 held/after 字段在该模式下
  没有测量，不能把默认0当成实际握手结果。
- `execute=N / attempted=N / inspected=Y`；owner 引用 **2→3→2**，CCF/rail启用与资源世代
  不变，source requests on/off始终0、无故障。探针已卸载，原 snapshots/invariants 恢复。
- 模块 SHA256：`9b074202dd8cf5d63895fe3a18c231383daae738e6d3a9e278efeb304e04cca3`。
  只读 controller 固定参数，不提供 `execute=1` 入口。本轮没有实机 REQ/ACK。

这补上了本机 ABI/映射/只读装卸证据，不是源时钟握手或低功耗完成。已核对 owner 代码：
请求超时会保留 issued/wakeup 并进入 FAULT，不能靠 rmmod 或盲发 off 清除；真实请求实验前
还必须准备已验证的 MD有序off/protection/isolation、双SCP reset、资源归还与新世代恢复。
不能在缺少该失败收尾时为了让计数非零而试 SMC。

## 入口、证据与下一步

- 当前只读入口：`logind-tools-v16/pecm30-logind-long-state.py`，SHA256
  `02eb43e19dc1fd0e95071cf0b3164a1ef2a227330253326d753fd5a36cb3d5a6`。
  `hardware()` 返回 core/device/pm/reader，snapshot 明确包含部分窗口结果，限定PM17/noirq14/
  modem7/原owners；旧PM15 helper应拒新状态，不放宽或重放旧控制器。
- 原V15控制器已按 f3971dc9…冻结到 `logind-v15-frozen-series.py`；既有真实RTC归档测试仅改为
  读取同hash冻结副本，验证内容不变。V16实际控制器另封存为 `logind-v16-frozen-series.py`。
- 私有归档 `device-long-RTC-v16-checkpoint.tar.gz` SHA256：
  `197264b5cf53dcb67c047ca3ce261446401036fa42e18921bee19942d02ab71d`，含成功与失败、独立分类、
  返回时物理采样/IRQ映射、源时钟只读装卸、runtime/lease、工具及终态，不公开分享。
- 新证据测试直接重放真实归档与冻结 PM/native/journal/RTC/classifier，拒绝把物理 MD 唤醒
  当作 RTC300 成功；只读探针的实机flags和引用回程也直接核验。
- 已完成全量回归：101套件、541项Python测试通过，失败0；日志
  `artifacts/pecm30-md-recovery-20261210/full-regression-long-RTC-v16-v2.log`，SHA256
  `bd1d19a3cb9b34fe615260a47118f7ee835d20ba115167787a32a84b4913f11a`。

下一步先对周期性/非预期 MD 通知做有界被动取证，明确405字节报文的类型；不能反推未捕获
的旧 payload，也不能禁用 MD 唤醒来凑长睡通过。并继续准备真实时钟请求的安全恢复闭环。
最低SoC态/电池耗电、自然失网/完整MD异常自动恢复、data-owner协调、弱覆盖/跨小区、SA/NSA、
最新整套软件冷启动仍未完成。无短信/通话/蜂窝IP/NV/分区/USB角色/内核替换或固件修改。
