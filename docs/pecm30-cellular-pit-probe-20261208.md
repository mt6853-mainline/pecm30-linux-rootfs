# PECM30：限量公网验证与 PIT 根因修复（2026-12-08）

## 结果与边界

目标 `PECM30TEST000001`，#303，通过 WLAN SSH 操作。
**首次验证真实蜂窝 IPv4 小包往返：驱动发送 3 个 44 字节请求，全部完成回收，
收到 `1.1.1.1` 的 2 个匹配应答，RTT 约 274–280 ms。**
这不是吞吐、长期稳定性、首包可靠性或正式 MM bearer 的验收。
不继续发送测试流量，不开放 DNS/HTTP、桌面自动连接或普通应用数据。

成功轮的实际计数：

| 项目 | 实测 |
| --- | --- |
| TX packets / bytes / reclaimed | 3 / 132 / 3 |
| DMA RX bytes | 184 |
| 递交 IP 栈的 RX packets / bytes | 2 / 88 |
| 匹配 ICMP replies | 2，序号 2、3 |
| IRQ / MD exceptions | 6 / 0 |
| PIT read / fault | 6 / 0 |
| PDP、DMA、netns 清理 | 完成，无 pending AID / cleanup error |

184 字节 RX 包括先到达并被门控丢弃的 96 字节 IPv6 包，以及两个 44 字节 IPv4
应答。没有为接收这个 IPv6 包开放 IPv6 或发送 IPv6 应答。
第一包没有收到匹配应答，原因仍未单独定位，不能宣称零丢包。

## PIT 的直接根因

原来的 `dpmaif_hw_start()` 在 MD 已完成 HS2 并注册之后，重新执行共享 DPMAIF
AO/PD 全局复位，**清掉了 MD 固件已经配置好的接收硬件状态**。
不是一定要发送公网流量才能证明这次覆盖：零流量对照已经直接观察到：

```text
冷恢复、DMA OFF：MD_DL_RB_PIT_INIT=4000008f
原启动、DMA ON ：MD_DL_RB_PIT_INIT=00000000，TX/RX budget=0
再次冷恢复     ：MD_DL_RB_PIT_INIT=4000008f
```

此前故障轮的完整相邻项进一步表明，并非只缺一次内存屏障：

```text
index 0: message，seq=0
index 1: payload，96 bytes，seq=1
index 2: 00000000/00000000/00000000/40000000
index 3: message，seq=2
index 4: payload，44 bytes，seq=3
index 5: 全零
index 6: message，seq=4
index 7: payload，44 bytes，seq=5
index 8: 全零
producer=9，AP 消费停在 index=2
```

不把这些空项猜作合法 dummy、不伪造 IG、不跳到下一项、不放宽序号、地址或长度
校验。修正硬件生命周期后，MD 接收配置在整个运行窗口保持 `4000008f`，AP
消费正常的 6 项 message/payload，PIT 超时消失，并收到真实公网回复。

参考依据仍是用户提供的 OPPO MT6853 官方源码镜像，HEAD
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`：

- `ccci_hif.c::ccci_hif_state_notification()` 在 `BOOT_WAITING_FOR_HS1` 启动 DPMAIF。
- `ccci_hif_dpmaif.c::dpmaif_start()` 编程 AP 队列，但不执行全局复位；全局复位
  位于整个 HIF 的停止生命周期，而不是已上线 MD 的每次 AP 队列启动。
- `MD_DL_RB_PIT_INIT` 的 bit7 是原厂 dummy/reorder 路径使用的 Force EN。
  本轮不回写猜测的 `4000008f` 魔数，而是保留固件自己的完整初始化。

本地旧 stock kernel 的 IDA 交叉核对也确认 16 字节 PIT、AO producer 和 IG 路径；
这是已有镜像的静态证据，不冒充本轮进入 Android 重新采集。

## 修正与保护

- 移除 **start** 中的共享复位；保留 stop 的 idle 检查、缓冲保留、self-pin 和
  既有停止复位，不绕过停机保护。
- 在触碰硬件或 self-pin 前，只读检查 AP 仲裁/UL idle、四个 TX 索引、PIT
  索引/使能以及 MD Force EN；状态不新鲜时拒绝启动，不通过复位抢占。
- 因现有 stop 仍复位共享块，下一轮必须冷恢复 MD 接收初始化；即使未来原生
  raw 恢复成功，也不能把它误当作 MD 接收配置仍有效。supervisor 已加入检查。
- 新增 `md_pit_init` 状态、少量无地址的 RX 类型/长度诊断和只读相邻 PIT 快照。
  没有记录 IP payload，也没有进行 modem RAM peek、MPU 修改或固件写入。

另修复一项独立的 UL 错误分类：首次窗口的 `ul=00008000` 实际是 MT6297 queue0
`MD_PWR_NOTREADY` 信息通知，原厂说明自动唤醒后继续运行；旧代码却将其当作
致命错误停 DMA。现在只把 UL length error 当作该路径的致命错误，DL 原有错误
仍严格保护；增加两类 not-ready 计数，混合出现真正错误时仍然停机。
成功轮未触发 not-ready 通知，分类本身另有捕获值及组合位离线回归，不能把它
说成此次 PIT 消失的单变量原因。

## 限量过程与实际流量

四个有明确诊断/代码差异的窗口，每次驱动最多接纳三个指定 ICMP 请求；没有
自动重试 PDP 激活。另一次未指定目标参数的启动在 preflight 被拒绝，无激活、
无开窗；零流量复位对照未激活 PDP、未打开 IP gate。

| 窗口 | TX bytes | RX bytes | 结果 |
| --- | ---: | ---: | --- |
| 原诊断模块 | 88 | 0 | UL 0x8000 被误判致命 |
| 修正中断分类 | 132 | 96 | PIT index2 超时 |
| 增加只读 PIT 快照 | 132 | 96 | 捕获完整相邻项 |
| 去除启动复位 | 132 | 184 | 2 个真实 ICMP 回复，PIT 无错误 |
| 合计 | 484 | 376 | 主机观察合计 **860 字节** |

所有窗口保持 10 秒 gate、RX+TX 65536 字节观察预算、固定源/目标/ID/序号、
隔离 netns 和 host route；默认路由始终仅 WLAN。
**860 字节不是运营商账单保证**，无线信令和到达基带但未被 AP 统计的下行不在此内。

保留的 ping 原日志显示 5 次发送尝试，不能篡改为 3。当时命令同时使用 `-c3`
和 `-w5`，iputils deadline 语义会继续尝试等待足够回复；驱动只放行序号 1..3，
其余被拒绝。已去掉 `-w`，保留 `-c3 -W1`、外层 6 秒超时和内核 10 秒门控。
此命令调整在成功窗口之后完成并离线验证，没有为了验证命令再消耗蜂窝流量。

## 收尾、模块和剩余任务

成功窗口 `replay_passed=true`、`probe_summary={requests:3,replies:2,irq_observed:true}`；
其入口仍 `passed=false`，原因是原生 MUX→raw 未恢复，**不是掩盖数据路径失败**。
确认 gate 关闭、DMA idle、AT 无 owner、MM 停止并正常卸载 DPMAIF 后，已显式
SCP/MD 冷恢复，重载修正模块，恢复 MM 并复核：

- `registered/home/attached`，无 bearer、无 netns，ccmni0 DOWN/无地址。
- `run=probe=faulted=N`，source0、预算/计数0、HS2=Y、exceptions0。
- `md_pit_init=4000008f`，默认路由仅 WLAN。

正式保存的修正模块（未修改自动加载、boot/initramfs 或 MM 插件）：

```text
/usr/local/lib/pecm30-cellular-pit-20261208/pecm30-dpmaif.ko
SHA256 c0ce9ca140b2f1ce4500924473b16496938c9ab34b6aca830746a95a6f1f0e43
```

准备 supervisor 已固定此 SHA；旧 `8310d628…` 诊断模块仅保留为失败历史，不再作为
新准备基线。loader 未变。最终 helper 只执行默认 dry-run 和只读基线验证，未把
新的整轮 supervisor 声称为再次实测通过。

10 套 **148 项**离线回归通过，native/AArch64 各 25,078 组 driver 和 88,832 组
descriptor 检查通过，模块 `W=1` 构建无警告。新增共享复位模型、MD 配置保留、
不新鲜硬件拒绝、真实空项回放、IRQ 分类及缺失 MD 初始化时的恢复回归。

永久私有证据：`artifacts/pecm30-cellular-pit-probe-20261208/`。
包含各轮原始日志/计数、`reset-zero/` 对照、成功轮、显式恢复、最终基线、源码、
模块、IDA 静态证据、回归及 SHA256 清单。设备证据完整保存于其 `device/` 下。
仍未完成：原生 MUX 退出、首包丢失原因、正式 MM bearer 数据接入及长期稳定性。
