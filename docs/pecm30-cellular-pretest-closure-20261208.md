# PECM30 联网测试前准备闭环（2026-12-08）

后续已按用户授权执行限量公网验证，定位并修复 start 共享复位清除 MD 接收配置
的 PIT 根因，首次收到两个真实 IPv4 应答；原生 MUX 退出和正式 bearer 仍未完成。
最新模块/流量/证据见 [限量验证与 PIT 修复](pecm30-cellular-pit-probe-20261208.md)。
本页保留此前尚未执行公网探测时的准备阶段记录。

## 验证边界

本阶段终点是**完成联网前准备并能安全收尾**，不是证明已经上网。
原生 MUX→raw 退出仍有缺陷，现以明确授权、严格确认 DMA idle 后的 SCP/MD
冷恢复完成 transport 生命周期；不把它记为原生退出修复。
MM bearer 数据保护保持不变，没有自动连接、开机激活或开放普通应用流量。

`scripts/pecm30-cellular-prepare-session.py` 已实际整轮验证：

1. 核对目标序列号 `PECM30TEST000001`、模块 SHA/name/vermagic、注册/附着、
   无 bearer、无 namespace、未使用的 DMA/门控；记录实际 helper SHA。
2. 停 MM，运行一次 MUX/NetAgent 准备：PDP 激活、EIF up 确认、EPDN 地址、
   显式 MTU 来源、动态 source、隔离 netns、host route 和关闭的门控均通过。
3. 主 DEACT/OK、同 transport ifdown、内核 DOWN 证明去激活；down CME5636
   仍保留为警告，不冒充 ACK 成功。PDP/DMA/netns 清理通过。
4. 原生 raw 验证失败如实保留（子 helper exit=1）；复核 run/touched/pinned=0、
   probe=N、AT 无其他 owner、MM 未重启，**正常**卸载 DPMAIF 后才显式冷恢复。
5. 重载原保护模块，MM 回到 registered/home/attached、无 bearer；source=0，
   DMA/probe OFF、网卡 DOWN/无地址、无 netns，默认路由仅 WLAN，异常0。

实测 supervisor `passed=true`、`preparation_verified=true`、
`transport_recovery_verified=true`，同时 `native_raw_restored=false`、
`cold_recovery_performed=true`。两种恢复方式没有混为一谈。
新 supervisor 不发送公网包；只有显式 `--execute --recover-cold` 加绝对模块和
新证据路径才执行。默认 dry-run；不强卸载、不自动重试激活或失败的恢复。
unload 被拒绝、DMA/AT 有 owner、namespace 状态不清楚时停止，不继续 reset。
恢复失败不会启动 MM 去使用不确定的 transport，也不会给出通过结论。

## 原生关闭的进一步定位

- 原 muxd `watchdog` 的 close_devices 分支确实发送 `C3 01`；
  `shutdown_devices(0)` 发送 `C1 01` 是 peer-closing 应答，不能混用。
- 原机 `start_muxer/poll_modem_ready` 有 10/20 秒等待，AT chat 使用单独的
  command/CR 写入、最多两次裸 AT 同步。本轮无 PDP 对照按证据分别验证：
  CLD 后被动等20秒仍无 raw 回复；新 SABM0 没有 UA；原机式裸 AT/CR 同步也
  无回复。主机 q5 TX read pointer 正常推进，MD exceptions=0。
  因此不能再只通过加长等待或重复同一关闭指令“修复”。
- ETSI TS 27.010 5.8.2 要求关闭各 DLCI 后 CLD 并恢复 AT；原始资料来自官方，
  位于 `reference/3gpp-ts-27.010/`。标准要求不是本机已实现的证据。
- 原机 MD1ROM 是 **nanoMIPS**。旧 ARM 配置的数据库不适用于此分析。
  新副本 `out/pecm30-modem-mux-analysis/md1rom-cmux.bin.i64` 使用 mipsl、
  `MIPS_ENCODING="nanoMIPS"`、mips16=1、32位、代码别名 0x90000000。
  本机 Hex-Rays 对该架构返回 unsupported（-31），本轮依据是实际反汇编，
  不是虚构的 C 伪码或完整固件符号表。
- `0x90152886` 的 CLD 分支发送应答后，经 `0x901528F8` 发送内部
  `0x3F69` 给 UART task；`0x90153F7E` 进入异步关闭，`0x3F6A` 确认后才由
  `0x90152B90` 发送 `0x3F62` 交回 RMMI。收到线上的 C1 不等于这串内部交还
  已完成；这为按 modem 生命周期持有 MUX 提供了后续排查方向。
  **尚无运行时 RAM 状态证明具体停在哪一步**，不修改固件或猜 ACK。
- 候选上下文的只读 RAM 检查分别得到 EFAULT / 用户进程 SIGBUS，映射未获
  验证，已停止该路径；不改 MPU、不用内核 peek 绕过，也不把候选地址当事实。
  其后设备仍在线并通过完整准备/恢复复验。

## 首次限量测试入口已准备，未执行

`scripts/pecm30-cellular-mux-probe.py` 是后续显式授权才运行的测试入口，默认
dry-run，不启动硬件。需同时提供 `--execute --probe-ip --accept-byte-budget 65536`
及新的绝对证据路径。当前仅部署并执行了它的默认 dry-run。

- 复用已验证的 MUX/NetAgent/EPDN 与 namespace 配置，而非退回会卡住的裸 AT。
- planner 无论准备模式或未来探测模式，均先读回真实 source/地址/MTU/路由和
  关闭的发送门；验证失败绝不 arm。prepare 专用 backend 仍无条件拒绝 probe。
- 单独的 probe backend 才允许一次开窗，固定数字 IPv4 `1.1.1.1`、3 个 ICMP、
  payload16、ID6853、10秒 gate、RX+TX 总预算65536；禁止任意命令、DNS/HTTP、
  重复开窗/发送或跳过 preprobe 验证。
- RX/TX、完成回收、计数、异常和超限仍严格检查；失败不会当成功。
  原生退出仍失败时记录 cold_recovery_required，不能据子 helper 的结果直接
  重启 MM；按上述 idle/正常卸载条件恢复，不重发激活。

**真实 IP、RX/PIT、网络回复、吞吐以及正式 MM bearer 数据接入仍未验收**。
尤其不能用本轮 RX0 证明此前的空 PIT 已修复。后续限量测试可能揭示数据面问题；
本轮不提前替这些结果做成功结论，也不声称主机计数0保证运营商零计费。

## 回归与复核证据

12 套 **149 项**离线回归通过；native/AArch64 各 24,022 组 driver、88,832 组
descriptor 检查通过。新增恢复顺序/拒绝路径、真实校验前不得 arm、固定命令和
完整合成成功/失败计划；后者始终标注 synthetic，不冒充真实公网收发。

证据目录 `artifacts/pecm30-cellular-mux-close-20261208/`（私有）：

- `device/supervised-final/`：最终 helper SHA、实际 prepare/preprobe/AT/NetAgent、
  子进程原生退出失败、显式冷恢复和最终 MM/DMA/路由状态。
- `device/supervised-prepare/`：首次 supervisor 整轮实测，未被覆盖。
- `device/guard20.json`、`device/after-cld-sabm.json`、
  `device/stock-raw-resync.json`：无 PDP 的退出对照。
- `original-mux-lifecycle.json`、`firmware-close-disassembly.json`：原机依据。
- `local-regressions-final.log`、`source/`、`completion-audit.json`、`SHA256SUMS`：
  最终回归、源码快照与逐项审计。固件/日志不公开。
