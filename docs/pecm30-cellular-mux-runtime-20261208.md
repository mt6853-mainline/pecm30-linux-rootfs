# PECM30：运行时 MUX / NetAgent 与下一阻塞（2026-12-08）

本页记录前序轮次。后续两项已实测推进：显式 IPv4 主机 MTU 策略、基于独立
主去激活证明的下线收尾通过，首次达到 `preprobe_ready=true`；MUX raw 退出
仍未通过。最新状态见 [MTU 与去激活收尾实测](pecm30-cellular-ready-20261208.md)。

## 前序轮次结论

目标 `PECM30TEST000001`、#303，经 WLAN SSH 实测。
**真实 MUX 与 NetAgent up 协作已打通，尚未达到联网测试前的完整就绪状态。**
不是只增加离线 codec：控制通道 0、数据通道 1、NetAgent 45/44 均建立，
1/45 上的独立 AT 真实返回 OK；通过 45 的 `AT+EIFCONFIG=3`、配置后 up 确认
真实通过。EPDN 已返回接口及 IPv4，旧的等待问题在这些控制面轮次没有重现。

仍有明确阻塞：

1. MD 对 `AT+EPDN=1,"mtu"` 返回 ERROR；原机 RIL 另一个只读查询
   `AT+CGCONTRDP=1` 返回两条 DNS 信息行，地址/bearer 字段为空、MTU=0。
   尚无可用于严格放行的 MTU，**不猜 1500、不忽略空字段或任选第一行**。
2. 数据通道关闭返回 `+CGEV: ME PDN DEACT 1` 和 OK，但 NetAgent 的
   `AT+EIF=100,"ifst","down",0` 返回 `CME 5636`。后者未冒充成功；
   该错误的具体含义以及确认时序仍待排查。
3. MUX CLD 已收到响应，随后原始 AT 不回复；无复位的 raw 模式恢复未通过。
   每轮失败后明确确认 DMA idle、正常卸载，才进行 SCP/MD 冷恢复。

`probe_source` 绑定、最终 MTU/host route 校验和 `preprobe_ready` 均未走到。
没有发公网 ICMP、DNS、HTTP/TLS，没有下载或测速，未改 MM bearer 保护。
本轮控制面实测的 DMA TX/RX 字节均 0；不把它包装成运营商计费保证。
此前第三项空 PIT 的问题也**不能因为本轮 RX=0 而宣布修复**。

## 实测修正

- 原机真实 CMUX 切换回复是没有换行的 `+CMUX: READYOK`，冷恢复后还可能带
  命令回显。已按原 muxd 的字符串式握手复核并修正，不再只等待带 CRLF 的 OK。
- 冷启动后先执行有确认的 `ATE0`；流式解析允许回显末尾与响应开头形成的多个
  尾随 CR，但仍拒绝行内 CR/NUL 等注入，不通过删除任意字符伪造合法应答。
- 本机 EIF 实际到达已建立的 DLCI 1，确认仍由独立 DLCI 45 发送；不再硬编码
  “只能在 44 收 URC”。未猜测新的 AT 端口注册命令。
- MUX 事务按预期的响应前缀归属：EPDN 只收 `+EPDN:`，激活/关闭只收对应
  `+CGEV:`，CGCONTRDP 只收其自身前缀；`+EAPNINFO` 等异步通知不再混进结果。
  不通过放宽 AID、地址或 MTU 校验来绕过通知。
- 原厂 RIL 确认 `+EDMFAPP:` 属于网络 URC，裸 AT codec 增加相应白名单回归。
- 本次网络只分配 IPv4；EPDN IPv6 行明确返回 16 个 0 加 `/0`。仅在绑定没有
  已分配 IPv6 时接受这个精确的“未分配”标记；全零地址仍不能作有效源地址。
- NetAgent up 确认前，已在本轮独占 netns 内实际配置 IPv4/32 与 EIF 提供的
  IPv6 link-local/64，并读回内核地址、状态。IPv6 DAD、RS、RA、自动地址生成
  均关闭，添加时使用 `nodad/noprefixroute`；硬门控始终关闭。

实测 EPDN 地址与已配置的 IPv4 一致。`ifst=20` 在 up 确认协作后约
7–76 ms 返回；没有靠延长等待或跳过 PIT 通过。
原 RIL 的 ifdown 地址类型 getter 明确返回 0，因此本轮没有把失败的 down
确认擅自换成猜测的 family=3，也没有重试相同激活命令。

## 新入口与保护

- `scripts/pecm30-modem-mux.py`：显式基本模式握手、流式拆帧、独立事务、
  MSC 流控及关闭/失败状态；默认 dry-run，无自动 PDP 激活。
- `scripts/pecm30-cellular-mux-prepare.py`：一次准备会话，配置后才确认 NetAgent，
  核对 EPDN 绑定；**不实现也不允许 arm_probe/probe 操作**。
- `scripts/pecm30-cellular-device-test.py --prepare-only`：仅准备/校验，不打开门控；
  最终校验读取真实 namespace、地址、MTU、路由、门控、计数和 MD 异常状态。
- `Session.run(probe=False)`：准备后仍执行有状态的关闭与 DMA 清理，不自动重试。
  MUX 或 AT 不同步时保留错误与冷恢复需求，不把残留 netns 当作成功。

三个入口默认都不访问手机。当前 MUX 准备仍会因上述 MTU/关闭问题失败，不能
当作可直接联网的服务；没有加入 boot、自动加载、开机激活或桌面自动连接。

## 结束状态与验证

已明确冷恢复并重新交给 ModemManager，结束时实际核对：

- MM `registered/home/attached`，无 bearer，HS2=Y、MD exceptions=0。
- DPMAIF run/probe OFF、source=0.0.0.0、fault=N，touched/pinned/budget 均 0。
- `ccmni0` DOWN、无地址、无残留 netns；默认路由仍只有 WLAN。
- loader 保持 `054149a8...`；热加载的只读 PIT 诊断模块为 `8310d628...`，
  未刷分区、未重启整机、未切 USB 角色。

10 套测试共 **115 项**通过；native/AArch64 各 24,022 组实际 driver 检查、
88,832 组 descriptor 检查通过。包含 Unix socketpair 的真实 I/O 握手模拟，
但模拟通过不能覆盖上述真实关闭失败。

证据：`artifacts/pecm30-cellular-mux-runtime-20261208/`，包含独立设备结果、
遮蔽 AT 日志、NetAgent 内核地址快照、原机 IDA 依据、最终状态和源码快照。
失败轮次未覆盖。源目录在设备 `/home/alarm/pecm30-mux-runtime-20261208/`，
没有把长期资料放到 `/tmp`。

## 下一步

先完成 MTU 来源的本机/官方策略复核，以及 down 确认、MUX 退出的闭环。
官方 `AP_CCMNI_MTU` 是 AP 最大 RX buffer，不是网络协商的 IPv4 MTU；loader
feature20 已有 `0xdf0`，不能改成 1500 来“补齐”此次查询。
原厂内核 CCMNI 初始化为 1500 也不等于网络确实报告了 1500，应区分主机策略
与协商值，不能偷偷修改验收口径。之后才重新验证 source/MTU/route/关闭门控，
仍停在公网探测之前；目标保持进行中。
