# PECM30 IMS：专用前缀助手启动检查（2026-12-13）

接 [RA 选项](pecm30-ims-ndopt-20261213.md) 和 [语音监听](pecm30-ims-voicearm-20261213.md)。修复的是候选启动路径，不是对 #304 运营商注册失败原因的认定。没有证据表明历史两份 96 字节数据就是 RA。

## 复现和修改

旧 LHIF 诊断入口使用 `--serve-once`，该助手按 `ims_slaac=0` 启动。旧协议无论是否启用前缀都应答 `READY`。`artifacts/pecm30-ims-prefixgate-20261213/before.log` 记录了模拟控制器接受旧应答后继续发送 `+EMDRSRA=1` 的反例。另一个问题是助手目录若不存在，控制器会直接选择不经过助手的路径。

- `scripts/build-pecm30-mm-speech.py --require-ims-prefix` 在生成的控制器中固定专用策略，并写入清单。`scripts/mm-ims-control-pecm30.c` 对该构建的所有 Start 配置要求 root 所有的 0700 目录和 0600 单链接套接字，不跟随符号链接。在取得命令所有权和发出首条命令前拒绝缺失或错误路径；通过后不再根据路径重新选择旧流程。路径检查不能证明服务存活，后续仍需连接、凭据和协议校验。通用构建的非私有路径和被动观察不变。
- 私有请求和应答改用 `BEGIN-PREFIX-V1 <binding> <transaction>`、`READY-PREFIX-V1`，无版本回退。包内 `delta-v1/isolated/pecm30-ims-private.py` 只接受 `--serve-prefix-once`。确认发起进程和请求后才构造带前缀策略的 DMA；启动前检查策略和接口类型，启动后检查代理使用同一个前缀接口才应答。包内原有模块哈希、build-id、loader 有序关停检查和原始 NV 检查均保留。旧握手失败后保留意图，不下发 RSRA、EIFCONFIG 或激活配置，不自动重试。
- 首次 up 终结只接受带匹配令牌的 `WAIT` 或 `PREFIX`，不能以 `DONE` 静默略过。未见通告仍是等待状态，不能当作全局地址已确认；后续全局地址、更新与下线终结仍走原流程。握手本身不证明已收到前缀或已注册。

## 证据和边界

- `counts.json` 记录 14 套本地 211 项最外层结果，包含 71 项助手/控制器及两版各 15 项隔离安装与回退。`phone-private.log` 为目标机 ARM64 GLib 控制器与包内助手在独立命名空间的 66 项回放：TUN、模拟终端、模拟 DMA；非 RA 场景用无通告模拟，不代表物理网卡。`entry.log` 和 `phone-entry.log` 分别在本地和手机执行包内 main，使用真实 SEQPACKET 与 SO_PEERCRED，正例、PID 不匹配、旧请求各一项；进程映射、硬件和租约均模拟。`phone-{locked,ready,lte,nr,withdrawn}.log` 为实际 MM 加载最终插件、私有总线和虚拟端口，均被动未注册、正常退出。
- 最终构建 `out/pecm30-ims-prefixgate-20261213/mm-v2`，98 项源仅 `mm-ims-control-pecm30.c` 改变。`stage-v1` 为 29 项私有候选；插件 `1acb551ddc913dc44636fa0b1538242a0659402b25bca6ada52cc71560da81f5`，助手 `54da69e87b877066f78222c8218cf7bb1d2aaa7944e090280f94fa071b5b6fa3`，delta `457b0088ffc75c00fd4cef9c676e0b2cf3832af6726aff099bb67234a29f0dd0`，bundle `2b0d7ed876dcbcd649a7e9b2b31bfd04b65fc0733ba19b1a09e5801846de67c5`。`first/` 和 `mm-v1` 仅为未收紧目录检查时的过程记录，不部署。不能换用开发版助手、旧诊断入口、旧授权或旧 PID。没有新增自动启动或注册服务。
- `live.log`：WLAN SSH 已核对固定序列号、主机密钥、启动代次、74 项文件与旧租约，五个原始 NV 块只读且哈希匹配；`backup.log` 为 12 月 11 日现状备份 8 项通过，非实验前备份。USB 未匹配。#304 LHIF-v1 仍未注册、旧 DMA 运行且无有序停机接口，未热换、停机、重启、刷写、合并 COW 或切 USB 角色。未向真实基带发命令，未进行短信、通话、音频、联网或专用注册测试。
- 下一次部署仍需独立物理冷关停，再按 [#305 隔离流程](pecm30-ims-early-20261213.md) 核对并从 LHIF-v1 一次交换。未来正常启动的受控窗口需重新绑定新 boot、MM PID/开始时间和插件哈希，显式使用同一包内前缀助手，先检查监听再进入获准的流程。本轮未执行此步骤，不能据此声称 NR 短信、VoLTE 或 VoNR 已验收。

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --prefixgate --verify-only
python3 -IB scripts/test-pecm30-ims-private.py -v
python3 -IB scripts/test-pecm30-ims-park-isolated.py --prefixgate
bash out/pecm30-ims-prefixgate-20261213/entry.sh local
```
