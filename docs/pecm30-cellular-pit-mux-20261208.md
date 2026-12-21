# PECM30：PIT 与 NetAgent/MUX 本地续作（2026-12-08）

后续已完成真实 MUX/NetAgent up 与 EPDN 接口/IPv4 实测，仍因 MTU、down 确认和
raw 退出问题未达到联网前就绪。本文为此前离线阶段记录，最新见
[运行时进展](pecm30-cellular-mux-runtime-20261208.md)。

## 结论与边界

本轮完成两条线的本地排查及离线准备，**没有操作手机，也没有发送蜂窝流量**。
没有证明第三项空 PIT 的根因已经修复，没有打通 EPDN 或公网，没有部署新模块。
上轮设备最终状态及已安装模块仍以
[LHIF 实测记录](pecm30-cellular-lhif-20261208.md) 为准；本轮未重新读取设备状态。

## 1. MT6297 PIT 发布与 dummy

核对原机官方 `eccci/mt6853/ccci_config.h`、`ccci_hif_dpmaif.c/.h` 与
`dpmaif_drv.c`，确认：

- MT6853 使用 `MT6297`、`_HW_REORDER_SW_WORKAROUND_`，没有启用
  `_E1_SB_SW_WORKAROUND_`。正常生产指针确实是 `AO_DL_PIT_STA2` 低 16 位；
  不能因另一个条件分支读取 `PD_DL_STA8` 高 16 位就直接替换。
- 描述符是 16 字节，footer 的低 16 位是 `pit_seq`、bit16 为 IG、bit23 为
  dummy reload。官方正常 RX 循环不检验 `pit_seq`，因此现有序号保护不能被称为
  已经证明的通用发布协议，也不能照搬 t7xx 的不同序号/回卷规则。
- 官方只有在 IG=1 时走 dummy 路径。捕获的第三项全零，IG、地址和长度都为 0，
  不是可以跳过的合法 dummy。初始 1024 个 dummy 的分配索引与 MD 通知，本地
  初始化已经实现，不能把重复添加这些写入当作修复。
- 真正的 reload 标记才会触发暂停 RX、补充分配索引、更新 MD dummy 计数和通知。
  此次空项没有这个标记，不应人为触发 reload。

新增实际驱动函数的捕获回放：`0x6b` message、96 字节 payload、第三项全零，
以及原实测的 `ao2=00020003 / ao3=04020001 / pd8=00030002`。
native ASan/UBSan 与 AArch64/QEMU 都确认：只消费前两项、关闭 gate 下丢弃 96
字节、第三项不返还 credit、不算 dummy、不跳读，达到原有 2 秒期限后停止。
这是安全回归，**不是在模型里证明实际发布问题消失**。

超时诊断现在额外记录当前和下一项的四个 word，以及 ao2/ao3/pd8/MD dummy
寄存器；只读下一项，不消费它，不包含 IP payload。用于下次区分“空项被硬件
清零”“footer 仍是初始化的 ffff”“相邻项是否写入”与软件 dummy 计数问题。
没有改变 producer、等待时间、DMA 地址宽度、预算或 gate。

本地诊断模块：
`artifacts/pecm30-cellular-lhif-20261208/pit-local-diagnostic-dpmaif.ko`，SHA256
`8310d6281208ea76b3f0c3124aa42cd1246c4c2b8c24f8033cbfcf57461db88e`。
它没有替代上轮设备安装目录里的模块，也不应被标作实机修复版。

## 2. 原机 MUX 与 NetAgent 协作

从此前原机只读 vendor 镜像读取 `etc/init/gsm0710muxd.rc`，实际服务参数是：

```text
/vendor/bin/gsm0710muxd -s /dev/ttyC0 -f 512 -n 8 -m basic
```

这确定了实际使用 **basic 模式**，不能仅凭二进制中另一个分支的
`AT+CMUX=1` 字符串就选择 advanced 模式。
IDA 对原机 `gsm0710muxd` 的四套 SIM 数量通道表均确认：

| 用途 | 原机 PTY | DLCI |
| --- | --- | --- |
| SIM0 数据请求代理 | `/dev/radio/pttycmd4` | 1 |
| NetAgent 命令 | `/dev/radio/pttynwcmd` | 45 |
| NetAgent URC | `/dev/radio/pttynwurc` | 44 |

basic 格式为 `F9/address/control/length/payload/FCS/F9`，N1=512，长度可能占
1 或 2 字节。UIH 的 FCS 校验地址、control 和长度，不覆盖 payload；已与原机
`0x5030` 的完整 256 项 FCS 表比对，不把它当作 payload 完整性认证。
原机先建立控制/逻辑通道，SABM|PF 为 0x3f；帧编解码通过不代表完成建立握手。

新增 `scripts/pecm30-netagent-codec.py`，只实现纯本地的完整 basic 帧编解码和
`+EIF: ... ifup ...` 解析，不打开 TTY/socket、不启动服务、不发 CMUX/AT。
12 项测试覆盖原厂四套映射、完整 FCS 表、0..512 全部长度、控制帧、内嵌 F9、
截断/坏帧、接口范围和真实双栈 EIF 帧形状。

另确认 EIF IPv6 是 **16 个十六进制字节以冒号分隔**，与 EPDN 的 **16 个十进制
字节以点分隔**不是同一种格式，不能共用旧 EPDN 地址解析器。
EIF 只表达接口事件，不含可据此放行探测的完整 MTU/PDP 绑定信息。

原机 RIL 确实先配置接口与真实地址，然后通过独立 NetAgent 命令通道确认：

```text
AT+EIF=<transIntfId>,"ifst","up",<family>
```

本轮没有发送这条确认，也没有在现有单通道 EPDN 等待期间插入另一条 AT。
尚待实现的是可靠的多通道 transport、控制通道/MSC 与 PTY 生命周期、独立事务
应答归属、失败收尾，以及配置成功之后的实际 NetAgent 确认。
当前 #303 配置 `CONFIG_N_GSM` 未启用；不能假定内核已有可直接使用的 MUX。
NetAgent 缺失是否导致这次空 PIT，仍只是待验证的关联，不是已证实因果。

## 验证与下一步

- 8 套 Python 测试共 78 项通过。
- native/AArch64 各 24,022 组实际 driver 检查、88,832 组 descriptor 检查通过。
- 新 DPMAIF 模块 `W=1` 交叉构建通过；没有修改 loader、MM 插件、boot 或自动加载。
- 下一步先完成 MUX transport 的离线生命周期回归，再做独立通道的低风险 AT
  验证；必要的 PIT 新对照使用本轮诊断模块，明确单次激活、不自动重试。
- 仍须完整验证 EPDN/接口/地址/MTU，才允许原约束下的最多 3 个数字 IPv4 ICMP；
  不开放 DNS/HTTP/TLS、下载、测速或桌面自动连接，继续保护 30 MB SIM。

证据均保存在 `artifacts/pecm30-cellular-lhif-20261208/`：
`pit-source-audit.json`、`mux-protocol-evidence.json`、`mux-analysis.txt`、
`netagent-analysis.json`、`vendor-mux/gsm0710muxd.rc` 与
`pit-mux-local-regressions.log`。原先实机结果和模块未覆盖。
