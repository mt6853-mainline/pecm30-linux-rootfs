# PECM30：MTU 策略与去激活收尾实测（2026-12-08）

同日后续已补齐显式冷恢复 supervisor，并通过整轮联网前准备/恢复；原生 raw
退出仍未修复，后续限量测试入口仅离线验证/默认 dry-run。最新边界见
[联网前准备闭环](pecm30-cellular-pretest-closure-20261208.md)。本页保留1/2项实测快照。

## 本轮结果

按“快速进行 1、2”完成 MTU 来源策略和 NetAgent 下线收尾两项。
目标序列号 `PECM30TEST000001`、#303，WLAN SSH；一次有具体修正的准备实测
首次得到 **`preprobe_ready=true`**，准备及 PDP/DMA/netns 清理通过。
这不是联网成功：发送门一直关闭，没有公网 ICMP、DNS、HTTP/TLS 或下载。

- 实际激活得到 AID 1，NetAgent 配置后 up ACK 为 OK。
- EPDN 实际分配 IPv4，IPv6 为明确的未分配标记，MD MTU 为 0。
- 真实内核读回 `ccmni0` 的 MTU=1500、min=68、max=1500；记录为
  `official-ccmni-host-default`、`network_reported=false`，没有伪造网络报告。
- 动态 `probe_source` 绑定、IPv4/32、MTU、到数字目标的单条 host route 均实际
  配置并读回校验；路由源地址与 EPDN 一致，网卡位于本轮独占 netns。
- `AT+EAPNACT=0,1,1` 得到匹配的 `+CGEV: ME PDN DEACT 1` 和 OK；
  收到同一 transport 的 ifdown，内核 link DOWN，门控关闭。
- down ACK 仍真实返回 `CME 5636`，**没有记为 ACK 成功**。仅结合上述独立证据
  完成去激活，记录 `down_acknowledged=false`、
  `down_completed_by_deactivation=true` 及警告。
- 清理后 `pending_aids=[]`、`cleanup_errors=[]`，DMA idle、无残留 netns。
  全轮 DPMAIF TX/RX/budget 均 0，MD exceptions=0；不据此承诺运营商零计费。

## 1. MTU 策略的依据和边界

此前“MD 不报告 MTU 即一律不能完成准备”的假设过严，本轮根据原机和官方
源码明确修正，而非静默跳过检查。

原机 RIL `RmcDcCommonReqHandler::updatePdnInformation`（`0x325a68`）在有效
地址/接口完成后已设置成功；只有开启对应特性且 IPv6/双栈时才调用
`queryAndUpdateMtu`，查询失败也不是整个 PDN 建立失败的必要条件。
本轮有效绑定是 IPv4-only、MTU0，不再强发已证实不支持的 EPDN MTU 查询，
也不把 CGCONTRDP 中 DNS-only、空地址/bearer、MTU0 的行伪装为有效协商值。

OPPO MT6853 原厂内核参考为用户镜像
`reference/oppo-kernel-mt6853`，HEAD
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`：

- `ccmni.h` 定义 `CCMNI_MTU=1500`，blob
  `fe647f801ce7561ee13fbc9fb16a6cfd7044c1b1`。
- `ccmni.c::ccmni_dev_init` 初始化为该值，`ccmni_change_mtu` 拒绝超过该值，blob
  `6c4e8f13c3feee193b372250d5d19e75a8861bc4`。
- AOSP Android 12 官方 `DataConnection.checkSetMtu` 允许网络值缺失时使用
  APN/主机策略；来源和原文件校验见 `reference/android12-network-policy/README.md`。
  AOSP 默认 1500 **不证明**原机 OEM overlay、运营商或网络也报告 1500。

实现仅在已验证的 IPv4-only、MD MTU0 分支采用显式主机默认，并要求实际
namespace 所有权及内核当前值、上下限一致。有真实 NetAgent MTU 事件时优先
保留并核对该值，例如 1440 不会被 1500 覆盖；策略选定后出现冲突则失败。
非零 MD MTU、双栈仍保留严格查询和一致性校验。结果及 `preprobe.json` 保存
完整 MTU provenance。`AP_CCMNI_MTU` 仍是 AP 最大 RX buffer，未改 feature20。

## 2. 下线 ACK 与主去激活分离

原机 `netagent_io_get_addr_type`（`0x43cc90`）对 ifdown 返回 family0；
没有换成猜测的 family3。`confirmInterfaceState`（`0x420abc`）发送失败只记录
错误，最终释放 command；`configureNetworkInterface`（`0x41a348`）置 link DOWN、
重置 MTU，并在确认发送失败时仍删除 transport 和 PDN 信息。

实现保留 up ACK 的严格要求。只针对实际出现的 down `CME 5636` 延后判断，
必须同时有匹配的主通道 AID/DEACT/OK、已配置 transport 的 ifdown、内核 DOWN、
关闭的发送门，才完成清理；主回复未到时不提前算成功。错 AID/transport、
缺 DEACT、主通道失败、link 仍 UP、门开着或其他 ACK 错误均不放行，不自动重试。
没有推测 5636 的语义，也没有把拒绝的 ACK 改写为 OK。

## 仍未解决

MUX 退出后的 raw AT 仍不响应：先前 CLD 有响应但 raw 验证失败，另一次没有
PDP/DMA 的 control-DISC 对照也失败。本轮准备/去激活可通过，但退出后
`raw_restored=false`、helper exit=1、`cold_recovery_required=true`，不能称为
无复位的完整会话闭环，也不恢复 MM 到不确定的 transport。

因此目标仍进行中：后续需解决或明确管理 MUX 所有权/退出，再做真实 IP/RX
验收与 MM bearer 数据集成。此前空 PIT 根因未通过本轮 RX=0 得到验证。
本轮结束先确认 DMA run/touched/pinned=0、正常卸载 DPMAIF，再显式 SCP/MD
冷恢复并重新加载保护模块，恢复 MM 基线；未重启整机、未刷分区、未切 USB 角色。

## 回归和证据

10 套测试共 **130 项**通过；native/AArch64 各 24,022 组 driver、88,832 组
descriptor 检查通过。新增覆盖主机 MTU 来源、NetAgent 优先、非零/双栈严格路径、
失败清理，以及 down ACK 先到/主证明缺失/错接口/开门/其他错误等拒绝场景。

持久证据在 `artifacts/pecm30-cellular-ready-20261208/`：

- `protocol-evidence.json`：原机 IDA 调用条件和下线路径摘录。
- `device/preparation-policy-down/`：真实 result、MTU policy、NetAgent、
  preprobe 地址/路由/门控快照与 AT 日志，包含警告和 raw 恢复失败。
- `device/mux-control-disc.json`：不激活 PDP 的另一退出对照，仍失败。
- `device/after-preparation.log`、`device/final-state.json`：准备后及冷恢复后的状态。
- `local-regressions.log`、`source/`、`SHA256SUMS`：回归和本轮实际源码快照。

证据可能包含分配地址/原始无线信息，目录限制为私有；未覆盖先前历史证据。
