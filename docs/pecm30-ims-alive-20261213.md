# PECM30 IMS：真实启动握手和四项只读检查（2026-12-13）

当前正常系统是 #305，boot `8c8385a5-f9e0-4100-a64f-f2cf6940f3e1`，已安装 `87629d55`。语音通道空闲持有，未打开通话音频。NR 驻网不等于 IMS 注册；当前查询明确 `registration-known=true, registered=false`，没有执行注册。

## 定位与修复

在 [上一轮故障系统](pecm30-ims-radiooff-20261213.md) 核对已加载模块的 build ID、发布件和保留内存范围后，只读核对未覆盖的 q0 队列。前后指针和计数一致，RX4 仅以下两帧；未移动指针或保存音频内容。

| 序号 | 消息 | 长度 | 观测 |
| --- | --- | --- | --- |
| 0x8000 | AFA0 | 58 | 0x1234，type 26，32 字节，1/1，AA55/3000 |
| 0x8001 | AF70 | 16 | mailbox，两个参数均为零 |

两个记录在首次 ACK 前交付时，原 `prepare_received` 把第二帧当成另一个 Alive 解析并故障，真实次序已在修正前复现。现在仅在首个受支持的完整 Alive（序号 0x8000、1/1）后接受一次该精确启动通知。没有给 AF70 发送应答，也未将其解释为通话或注册事件。保留未知事件、参数异常、乱序、重复和版本不支持的拒绝。只发送原来的 2FA0。

发布件的 `40-pecm30-ims-stop.conf` 清空显式 `User=`，保留 `SendSIGKILL=no`、地址族约束、五项能力上限和 `NoNewPrivileges`。正常重启后仅两个正式 drop-in；MM UID 0，CapEff/Prm/Bnd 都为 0x2210c0，Inh/Amb 均为零。插件同时包含[配置确认前脱网修正](pecm30-ims-refresh-20261213.md)。六组回归共 44 个 Python 测试通过，包括带 ASan/UBSan 的启动序列测试。

## 冷部署与核验

`scripts/build-pecm30-ims-alive.py` 以原版 `1288451d` 的实际发布回执、交换计划和 74 项文件为起点，保留原事务与备份。独立子事务只交换插件、服务配置、bundle，最后发布。`--verify-only` 可复核本地包；未在手机执行回滚。

1. 原 boot `1f3b1bfd-b4c4-4b65-b891-cd68ccc95a32`：MM 正常退出，未发送任何语音包，无电话、数据承载、DMA 或 IMS 控制租约。关闭射频后两次确认 CFUN 0、CGATT 0、上下文 0–8 均不活动。关闭 MUX，正常释放 MD、SCP 及资源。确认物理掉电并独占锁后，原 `channel-intent` 原件移入该 boot 对应的 `cold-intent` 档案，未删除或冒充正常语音释放。
2. 主机第一轮复位只收到 SSH 断开；凭固定序列号确认 bootloader，临时启动隔离系统 `c5f3468d-9e0d-4f89-8686-3986b7312b68`，取回并核验原机 `result.json` 后才安装。LK 遗留 MD 已关，交换位置 `[0,false] → [3,true]`。
3. 第二次临时启动正常系统。复核两份落盘回执、实际映射插件 `1d0126d23580be39735954fa7d8abf900f46454b58ef8e0e63b57116c77fb4b9`、原始五块 NV 的只读状态及完整哈希。没有刷分区、切 USB 角色或合并 COW。
4. 四个服务 active，`speech_rx_packets=2`、`speech_tx_packets=1`、`speech_rx_rejected=0`，SHM 和 USIP 均 ready，`ims_speech_state=claimed-idle`。未复制通话参数、未启动语音，MD 异常和语音错误均为零。

## 实机检查与边界

只读准入选中 `volte-vonr-sms`，随后在同一 MM 上分别执行 `InspectTransport`、`Refresh`、`InspectProvisioning`、`InspectConfiguration`。每步检查返回及回读，最后再次验证。功能版本 3、multi-IMS 数量 2、VoPS 支持、`sms_over_ip=1`、`report_eimsreginfo_urc=1`。控制器 passive，未启动专用网络助手、DPMAIF 或 `Start`。WLAN 默认路由，无普通 bearer、无通话、无业务测试。配置值不是运营商已开放业务的证明。

本 boot 的一次性检查记录止于 `ready`。**不能重放冷准入或把该记录当作注册授权**；查询后复核使用 `GetStatus` 和 `inspect_status(..., 4, ...)`。后续要验证注册必须另有允许的环境和新鲜会话。尚未证明 IMS 已注册、NR 短信可收发、VoLTE/VoNR 媒体可用或正常通话后释放。当前无需重启。

私有证据 `artifacts/pecm30-ims-alive-20261213/`，构建件 `out/pecm30-ims-alive-20261213/stage-v1/`。历史操作脚本绑定旧 boot，不可重用。
