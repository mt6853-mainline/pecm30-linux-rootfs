# PECM30 IMS：普通及 IMS 短信确认与状态报告（2026-12-13）

接 [注册与地址监护](pecm30-ims-watch-20261213.md)。**新版未部署，实机未注册 IMS。** 未进行真实短信、拨号、音频、蜂窝联网或再次注册测试。此前将确认命令按普通/IMS 承载区分的结论错误。这里修正的是收到通知之后的行为，并非 NR 下没有收到通知的原因。

## 原机证据

只分析目标手机提取的 `libmtk-ril.so`（SHA256 `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`）。私有证据位于 `artifacts/pecm30-ims-route-20261213`。`ril-indications.json` 中 `0x3c4958` 区分四个前缀。`ril-dispatch-asm.json` 逐项核对，传给 `setValue(0x4e, ...)` 的 `RfxVariant` 起始字段始终为 2，而 **+8 处**才是状态值：

| 通知 | 处理函数 | 状态值 | 解析与正确认 |
| --- | --- | --- | --- |
| `CMT`、`EIMSCMT` | `0x3c4b50`、`0x3c4c60` | 1 | `onNewSms` → `CNMA` |
| `CDS`、`EIMSCDS` | `0x3c4d70`、`0x3c4e80` | 2 | `onNewSmsStatusReport` → `ECDSCNMA` |

`ril-route.json` 中 `0x3b2f38` 和 `0x3b4830` 均读取相同键并按上表选择。`0x3c5b14` 读取一个整数作为状态报告的 TPDU 长度；与 `0x3c5838` 的两字段 IMS 来信不同。`0x3c2494` 以首字节的 SMSC 长度计算 TPDU 长度。原厂遇到长度不符时可只警告，候选则拒绝确认。`0x29ef70` 和 `0x3b2860` 仍支持沿用 GSM 提交路径，不添加新发送或重试命令。

## 接收与验证

- `scripts/pecm30-ims-sms-receive.c` 按类别匹配，验证状态报告长度、MTI、地址和必要时戳空间，并要求 MM 返回相符的 PDU 类型。只有私有归档和 MM 接纳均成功才排入原 5 口的有界确认队列。相同类型、相同 PDU 跨端口和普通/IMS 前缀共享去重记录，成功后三秒内抑制重复，再次出现可重新确认，不重复创建对象。状态报告不等于投递成功，不按可能重复的参考号自动更改某一条发信状态。
- 在注册专用匹配器前为通用 `mm_3gpp_cds_regex_get()` 预留位置。MM 1.24.2 `mm-port-serial-at.c` 对新正则前插，重设同模式只更新回调，已匹配的内容会从缓冲区移除。避免父类后续启用把普通 CDS 抢走。没有打开新串口或改变 CNMI。
- `before-all-ports.log`、`before-status-all-ports.log` 分别证明旧版合成 EIMSCMT 确认错误、未接纳 EIMSCDS。`counts.json` 为本地 13 套 143 项，包括接收器、DLCI5 并发、接口回放与四版安装回滚验证。`phone.log` 为手机无设备、无总线沙箱 26 项模拟回调，不是空口结果。
- `python3 -IB scripts/test-pecm30-ims-report.py` 使用本地 `reference/ModemManager-1.24.2`，只编译测试依赖，未更改参考树。`mm-port.log` 对两种 SMSC 长度验证真实解码的参考号、状态及两个时间戳。使用未打开的真实 MM 串口对象、候选正则和长度校验器回放分片 CDS、相邻 EIMSCDS，检查两种初始处理器顺序均保留完整 `OK`；不连接实际硬件。`mm-original.log` 为原始解码套件 28 项。首次本地 Meson 配置缺少 `udevdir`，显式设置后通过。

## 产物和现场

`out/pecm30-ims-route-20261213/mm-v1` 相比 watch 的 98 个候选源仅更改接收 C 文件。插件 SHA256 `d28b90fabfe402909cd347e5506c771d5d2e54de39b628f4cd2269cadfa493a3`；delta `4eb0c76d2dfd04df0450f4e4a1eabfaa22f697c406f8ae10042cfe4b368f8ddd`；bundle `7ff37600bfbe4f3f8b8eb50c897af3ca3879b1984556bbfef2e8dbd68c47ae68`。核验 `python3 -IB scripts/build-pecm30-ims-route.py --verify-only`。沿用 #305 的 29 项私有冷安装包，安装器拒绝前三版及残留事务。不能将单独接收器构建或中间测试插件直接替换到实机。

回放后 USB 未匹配，固定序列号、启动代次和主机密钥匹配的 WLAN SSH 仍可用。`live.log` 对只读快照逐字节核验：74 项安装文件、三份意图、五个只读 NV 的哈希及旧 DMA 第二代均与归档相同。`backup.log` 仅证明 2026-12-11 现状备份八项通过。未合并 COW、改角色、移除租约、刷写或复位。旧驱动无有序停机接口，须先独立冷关停再走 [#305 隔离交换](pecm30-ims-early-20261213.md)。真实注册、NR 短信、VoLTE、VoNR 和语音媒体仍未验收。
