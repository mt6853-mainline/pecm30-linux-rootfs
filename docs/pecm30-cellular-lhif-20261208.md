# PECM30 移动数据：LHIF 握手修复与新阻塞（2026-12-08）

后续本地排查已确认原机 basic MUX 的 DLCI 1/45/44 映射，补齐帧/EIF 离线 codec、
捕获空 PIT 的安全回放与更完整的只读超时诊断；未部署或发送蜂窝流量，空 PIT
根因仍未解决。见 [PIT 与 MUX 本地续作](pecm30-cellular-pit-mux-20261208.md)。

## 当前结论

目标序列号 `PECM30TEST000001`，#303 内核，通过 WLAN SSH 操作。
**已修复 EAPNACT 无最终回复的直接原因，尚未打通蜂窝 IP 或 MM bearer。**
补齐 RPC 后，六次有明确代码/诊断差异的实测均收到
`+CGEV: ME PDN ACT 1,2`、`OK`，耗时约 0.34–0.52 秒。
这只验证 AT 激活阶段；不能把它当作 EPDN 接口绑定、完整 PDP 生命周期或上网验收。

首轮成功回复同一批读取中还包含 `+EIF: ... ifup ...`，旧解析器把 OK 后的这条
已知 URC 当作歧义并停止。已增加白名单及真实帧形状的回归，不从 EIF 猜测网关、
MTU、AID 或直接开放数据。之后进入 `EPDN ... "ifst",20`，但接收路径触发保护，
没有获得完整 EPDN 结果、配置 source 或开启公网探测。

结束前已明确冷恢复并重新注册，复验最终模块的零 IP 字节门控、owner pin、
晚绑定 source 和 10 秒自动停止均通过；随后默认参数重新加载。
当前 MM `registered/home/attached`、无 bearer、异常 0；DMA/probe OFF、source 未绑定、
ccmni0 DOWN/unmanaged、无地址或残留 netns，默认路由仍只有 wlan0。

## 真正漏掉的控制面握手

先按原机 RIL 的 900 秒期限完整等待一次：DMA 保持运行、probe 关闭，
EAPNACT 仍无最终回复，TX/RX 字节均 0。由此排除“只是原来的 8 秒太短”
作为这次无回复的充分解释；不是靠增大期限获得激活成功。

内核日志显示，激活后约半秒收到 RPC `0x400D`，却被 loader 当成未知请求丢弃。
原机官方 MT6853 源码给出准确语义：

- `eccci/port/port_rpc.h`：`IPC_RPC_CCCI_LHIF_MAPPING = 0x400D`。
- 输入恰为一个 8 字节参数：两个 u32，分别是 `net_if` 和 `lhif_q`。
- `port_rpc.c::ccci_rpc_remap_queue()`：LHIF queue 2 对应普通数据 TX queue 0；
  queue 3 对应 IMS TX queue 3。
- 原厂成功回复为两个长度 4、值 0 的参数，RPC response ID 为 `0xFFFF400D`。

本机实际请求为 **netif 0、LHIF queue 2**。新 loader 严格检查参数长度与数量，
临时获取 DPMAIF 的导出回调；只有对应网卡确实存在、DMA 正常、普通队列匹配、
probe 未开启且未使用时才确认。没有 driver、接口不匹配或 IMS/未知队列时明确
返回错误，不假装已重映射；回调不启动 DMA、不开 gate、不修改地址或预算。
运行中的模块引用保护保持不变。

实测 `rpc_lhif_requests=1 / netif=0 / queue=2 / result=0`，随后即返回 AID 与 OK，
基带异常计数始终为 0。没有重试旧的索引 1、CGACT 或 MIPC 通道 217。

## 接收端的新定位

EPDN 等待期间，DMA 收到一个 96 字节包并按关闭的 gate 丢弃，TX 字节仍为 0。
然后 producer 前进到 3，而第三项 PIT 全零：

```text
index=2 producer=3 words=00000000/00000000/00000000/00000000
ao2=00020003 ao3=04020001 pd8=00030002
head0=0000006b/00000000/00000000/00000000
head1=00600000/<DMA-address-low>/00000001/00000001
```

已按官方接收循环修正 message 元数据的生命周期：它可被后续 payload 复用，
不能每收到一个完整包就忘掉 channel/checksum；不完整分片仍然拒绝。
这项修正有回归，但**没有解决这个全零 PIT**。

新增发布序号检查：未写好的描述符不进入 BAT 查找，不被跳过，也不返还它的
credit。最多被动等 2 秒，仍未完成就明确停止 DMA。
实测仍为 `expected=2 observed=0`，现在报告 publication timeout，而不是先误报
无 message 或损坏 BAT；这同样是定位和保护，不是接收成功。

另做一次 coherent descriptor 内存限制到 32 位的单变量对照，实际 PIT 地址
`0xf3780000`，仍出现同样超时，否定“仅仅因为环在 4 GiB 以上”的解释。
该限制已撤回，恢复原来的 40 位 mask；失败模块和证据单独归档，未当作修复保留。

没有吞掉零描述符、伪造 dummy/IG、放宽地址校验、复用已使用的 gate、扩大预算，
也没有强卸载活跃 DMA。

## 原机 NetAgent 的后续要求

IDA 还确认，当前 RIL 的 NetAgent 通过 `/dev/radio/pttynwcmd` 和 `pttynwurc`
处理 EIF，不是简单读取 raw-netd。它先配置真实接口/地址，再通过独立通道发送
`AT+EIF=<transIntfId>,"ifst","up",<address type>`。
因此“解析时允许 EIF URC”不等于已经实现 NetAgent，不能直接盲发 up 确认，
也不能在 EPDN 尚未结束时并发插入另一条 AT。

原机 `gsm0710muxd` 已从此前只读提取的现有 vendor 镜像中取出到工作区，
没有下载其他人的固件，没有实际打开 CMUX。
下一步先核对 MT6297 软件/dummy PIT 的发布路径，再补真实 MUX/NetAgent 协作；
仍须验证 EPDN、MTU、绑定地址、受限真实收发与关闭，然后才开放 MM bearer。

## 工具、验证与安装

- EAPNACT/EPDN 按原机 RIL 使用 900 秒事务期限；普通快速命令仍为 8 秒。
- 长等待期间检查 MD 异常和 DMA run/fault，接收缓冲有 32 KiB 上限。
- 对已知 AID 的清理先关 gate、关闭链路，再处理同步的关闭 AT，最后停 DMA；
  未同步通道不再发 AT，由操作者明确冷恢复，不自动重试或复位。
- 新增 AT/codec/adapter/CCIF/driver 回归；Python 共 66 项通过，两端各
  24,012 组 driver 检查、88,832 组 descriptor 检查通过，两个模块 W=1 构建通过。
- DPMAIF runtime 脚本 ShellCheck 通过；旧 MD runtime 的既有 SC2034 未改，
  其检查显式排除该项，不冒称无警告。

设备新安装目录 `/usr/local/lib/pecm30-cellular-lhif-20261208/`，未改自动加载、
boot/initramfs 或 MM 插件。新 loader SHA256：
`054149a8fe2112137644f8bd63ab3b045ee8a157597faaa185637a36b7184da7`。
最终 DPMAIF SHA256：
`b52cb7021b6a4df521ec2b5544b4bccf23577a1918ad00f0139416a59e569f9e`。

## 证据与流量边界

主机永久证据：`artifacts/pecm30-cellular-pdp900-20261208/` 与
`artifacts/pecm30-cellular-lhif-20261208/`；未覆盖之前的 index0 失败记录。
每次真实激活都有单独结果；新实验依据明确，执行器自身仍不重试。
失败后都确认 DMA idle、正常卸载、仅删除本次无进程的 netns，再明确冷恢复。

所有激活均未到公网 probe 分支：没有发送公网 ICMP/DNS/HTTP/TLS、下载或测速。
部分轮次有网络主动下行的 96 字节并被丢弃，不能称 RX 始终为 0，
也不能把 host 计数包装成运营商计费的绝对保证。30 MB 卡继续受保护。
最终恢复记录和零流量保护复验见 `final-recovery.log`、`final-zero.log` 与
`final-state.log`。
