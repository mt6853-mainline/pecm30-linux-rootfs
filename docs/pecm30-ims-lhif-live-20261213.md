# PECM30 IMS 专用 Q3 实机记录（2026-12-13）

上接 [LHIF 候选](pecm30-ims-lhif-20261213.md)。私有原始证据 `artifacts/pecm30-ims-lhif-live-20261213/`，不要对外分发日志、租约或存档。使用用户持续委托下的独立安装窗口，不复用此前许可；两次临时启动和一次注册诊断已用完。未刷分区、切换 USB 角色、拨号、发送短信、做音频或普通联网测试。

## 部署

两次交接均记录 MD off、SCP reset、RTC/WDT 校验。原 #304/v11 → 临时隔离 #304（服务 masked，恢复并确认 5 个块设备只读位，全量哈希通过后才换 4 个文件）→ 正常 #304。隔离退出的 SSH 超时不作成败依据，正常启动后取回 `isolated-result.json` 和 `maintenance.tar` 复核。只读标志不跨重启继承。`lhif-active.json` 是新头，保留旧头和 COW；未热换 MM、MUX 或 MD。`debug-shell.service` 仍失败，不据此声称 ACM 可用。

- 差分清单 `b460fa21aedd7a7b8d557164f415890f089d2f7aa435ee3c09a2181d25155f4d`，bundle `da9bcf2f841fce0d74ecac6c9bb4beb8d4c21eca03910bfc1c2a2ae359de57d7`。
- 实机复核启动 ID、进程启动时刻、模块和插件、原机 MDOTA、NV 只读与哈希、普通数据关闭及 WLAN 默认路由。注册前 LTE 驻网，feature 3、VoPS、短信 IP 能力、报告配置均通过检查；不代表 IMS 已注册。

## 单次注册（开机后秒，来自各日志，跨日志时序不单独证明因果）

| 时间 | 观测 |
| --- | --- |
| 230.284 | 独立 netns，IMS 专用 DMA 开始。 |
| 232.292–232.300 | 2 口选择 IMS、44 口 transport 100 ifup family 2，LHIF 0/3 result=0、reply=0。 |
| 232.724–232.875 | 私有接口真实配置链路本地地址；45 口 up 获接受，helper 复核确认。 |
| 233.296 | 通道 0 收到 96 字节，首字节 0x60。旧驱动按 IPv4 偏移读 byte 9 和 2–3，不能把 128 当作 ICMPv6 类型或认定收到 RA。唯一的 RX 被丢弃。 |
| 298.071–298.333 | 此前三次 CIREG 都是 2,0,0；随后 NW DETACH 和 transport 100 ifdown，真实撤销地址并置 DOWN。 |
| 298.444–298.492 | `registration.log:317` 发出下线确认，下一行 **CME 5636**；MM 结束操作并断开 helper，后者记录 uncertain。不是 ACK 丢包、不是 OK。 |
| 298.912 | 后续请求 netif 1、queue 3 返回 -95，晚于本次失败。未证明实际新 transport，不扩大放行范围。 |

`Start(volte-sms)` 约 68.86 秒报错，恢复 INFO。AP TX 0 仅是该 DMA 的计数，无法据此估算基带 IMS 流量。未把 NW DETACH 当作显式去激活成功；[旧数据路径](pecm30-cellular-ready-20261208.md)遇到同一下线拒绝时还有匹配 AID、DEACT 和 OK，本轮没有。

## 故障边界

同一 boot 复查：MM 故障意图、原两份同事务租约、模块身份及 NV 哈希仍成立。接口 DOWN、地址空，IRQ 和 DMA 仍运行，AP TX 为零。旧 MM 在终结错误时未清 `net->pending` 和 `net->event`，聚合 `command-pending` 仍为真，不能据此声称还有在途命令，也不能据此放行重试。驱动 `run=0` 最终会复位共享 DPMAIF 硬件；未证明基带释放、出现新的映射请求，不执行这个写入、不卸载模块、不删租约、不重放注册。
