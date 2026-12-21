# PECM30：MM 生命周期恢复与主动注销对照

本文件封存9e14插件与注销失败阶段。后续cb975b04的选网意图门禁已部署，
并从本机原厂二进制确认SCP-CCISM未启用，见[最新恢复与原厂基线订正](pecm30-radio-auto-recovery-stock-ccism-20261210.md)。

## LTE 状态和本轮边界

固定 serial `PECM30TEST000001`，boot
`738f9bcd-5953-44ef-aab1-9b065dcf2a98`，内核 #303。本轮没有重启硬件，
没有短信、通话、蜂窝 IP 测试，也没有启动整机睡眠。

**LTE 基础驻网已经通过，不再是“Linux 只确认 NR 驻网”。** 上一阶段在两个
boot 实际通过 LTE-only → 自动全 RAT/NR 往返，独立检查真实接入技术、
home/attached 和有效信号；见[恢复与 CCISM 边界](pecm30-radio-recovery-and-ccism-boundary-20261210.md)。
这不是 LTE 数据业务、弱覆盖重选、自动移动性或 SA/NSA 的完整验收。

当前仍缺少的基带闭环：

- 自然失网后的自动恢复，以及有 bearer/DPMAIF owner 时的恢复协调。
- CCISM 零长度共享环的根因和修复；LTE 成功不能证明共享环已好。
- 在线 MD 的整机 suspend/wake、CCIF 唤醒 IRQ、主机 PM 握手和待机功耗。
- 自动 LTE/NR 切换、SA/NSA、跨覆盖/跨小区稳定性及手动选网。
- 常规不限次的数据连接生命周期；历史限量 IPv4/MM/NM 成功仍保留，
  但本轮不启用数据，不能新增业务验收。

## MM 与 ready 服务的自动恢复已实测

原问题是独立重启 MM 后不会自动重新拉起依赖它的 ready 单元。现在：

- MM drop-in 增加 `Wants=pecm30-radio-ready.service`。
- ready 增加 `PartOf=ModemManager.service`，原有启动排序与只读验收保持。
- unit-only 升级器只允许这两个单元变化，核对原包全部资产 hash，
  本地及设备均先做 systemd 排序检查，再原子更新；安装自身不重启硬件 owner。

实机测试没有手工启动 ready，也没有 watchdog 介入：

| 测试 | MM PID | 结果 |
|---|---|---|
| 正常 restart MM | 2827 → 8007 | 自动重建 MM 注册与 ready 验收 |
| SIGKILL MM | 8007 → 8433 | systemd on-abort 自动重启，NRestarts 0 → 1，ready 自动重验 |

两轮 kernel/BROM/首次 registered 记录 SHA、kernel-start 时间和 MUX PID 均不变。
因此证明的是 **MM 进程级恢复**，不是 MD 崩溃恢复或自然失网恢复。

## 主动注销对照的含义

为了不抢占 MM 持有的 `gsmtty3/59`，诊断命令经标准 MM Command 接口路由到
MM 自有的 network DLCI3；沿用上游的授权和 debug 门禁，不开旁路裸 TTY。
未知命令交给父接口；修改类命令还需通过 data-owner 与并发保护。
验收脚本额外只允许 COPS/CEREG/CGATT 查询及一次 COPS=2。

v1 在发送任何 AT 或注销之前因 ready 的暂态 activating 被错误当作失败而退出，
没有 injection-intent；已保留原文件和日志。等待逻辑已修正并有离线回归。
v2 另用独立证据目录和清理 timer，不复用 v1 的 once-only 标记。

v2 确实收到以下真实响应：

```text
before: +COPS: 0,0,"China Mobile",11
after:  +COPS: 2
        +CEREG: 3,4,"580032","220522001",11,0,0
        +CGATT: 0
```

观察中 MM 为 enabled、registration unknown、packet service detached；当前恢复
策略只对 idle/searching 计时，不对 unknown 发起恢复。**这不能算自动恢复通过，
也不能直接等同自然失网的缺陷：COPS=2 是主动注销，不是保持自动选网的覆盖丢失。**
后续处理 unknown 之前必须核对选网意图、MM 启用/RF 状态和 owner，不能简单扩大
状态白名单，从而覆盖用户主动注销或关闭无线电的意图。

本次对照有独立 720 秒清理 timer；只有在未发生手工恢复或 watchdog 介入时，
才允许创建 accepted。最终结果与恢复后的普通 MM 状态须一起保留。

最终 330 秒观察超时，result 为 `deregistration-recovery-test-failed`。
原控制器随后调用一次标准 `--3gpp-register-home`，底层 EOPS=0 后选网回到 0，
但 60 秒内未重新注册，返回 Network timeout。这个异常还使原 cleanup 在删除
debug override 前退出；其 manual-network-restore 标记又阻止安全重入，
不能把该清理器当作无条件可靠回退。原文件、失败结果和完整日志均未覆盖。

之后经 MM 标准模式接口执行一次 LTE-only → 原全 RAT 的人工恢复；实际读回
LTE `CEREG stat=1/AcT=7`、`CGATT=1`，再恢复 NR/home/attached。这再次确认
LTE 基础驻网可用，但**不计入自动恢复成功**。
独立的 `restore-deregister-v2-debug-once.py` 核验原控制器 hash、已退出状态、
同一 serial/boot/bundle、无 data owner 和原始硬件记录，在同一事务锁内仅移除
已知 debug override 并重启普通 MM；不重发注销/注册或复位命令。

最终已核验普通 MM 无 `--debug`、ready active、原全 RAT/NR/home/attached、
bearer 空，kernel/BROM/首次注册记录与 MUX PID 未变；cleanup-complete 存在，
独立 timer 已停止，accepted 不存在。失败证据与人工清理成功分别保留。
后续控制器必须把已知 override 的回收放进异常安全的 finally，并测试超时及
已存在 manual 标记的分支；本轮只做了现场安全回收，没有宣称旧清理器已修好。

## CCISM awake 快照补证

本轮只用一对原有 A1/A2 请求：sleep_debug 4 → A1 ACK a0 → awake=1 →
A2 ACK a0 → sleep_debug=4。前后均 NR/home/attached、bearer 空。

在真实 awake 窗口读得：

- CCISM context base `0x9e0bd000`、ring `0x9e0bd008`。
- MPU 软件描述项 10 的区间为 `0x9e0bd000..0x9e0cd000`，
  logger 对应项 8 为 `0x9f000000..0x9f300000`。
- ring 源表首项仍为 16384/1024，未猜写尺寸、游标或 header。
- 保存 786432 字节 awake TCM，SHA256
  `e0fc7f1e0c6a7493d6035134a982db69193e3d4ac3f93ccbf63a27c55d79fc74`。

软件表不是独立 MPU CSR 权限读回，不能据此排除 MPU/EMI；导出的 16 行中只有
前 12 行具有已识别的连续描述项布局，不把后面的任意内存都解释为 MPU 项。
上一阶段已证明 AP 共享区在 CCISM_DONE/MD_STATE 前全零，本轮未修复此问题。

## 当前部署和证据

当前完整包为 `out/pecm30-radio-service-recovery-20261210/network-staging/`。
插件 SHA256：`9e14a367461e687d17174801dc6f1aae7c3b4b9da8a60681e0a1a88a855660b0`。
归档包 SHA256：`ce3e3d3e1e17f8a62c0fc842624a977bcb81280104af95c80474750260b0bcdb`。
插件升级只重启 MM，保留 MUX、MD、SCP 和同一 boot；没有刷写分区或 NV。

证据根为 `artifacts/pecm30-radio-service-recovery-20261210/`，设备对应目录在
`/var/lib/pecm30-radio-service-recovery-20261210/`。旧 a55 插件与旧完整包保留为
前阶段验收快照，不回写其源码或 hash。本轮聚焦回归共 34 项 Python 测试通过，
其中运行了 4 组实际 C/GLib ASan/UBSan 场景；不把离线测试算作覆盖场景实测。
