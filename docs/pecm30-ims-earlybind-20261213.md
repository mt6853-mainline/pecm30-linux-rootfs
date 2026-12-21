# PECM30 IMS：监听启用期间的主叫编号（2026-12-13）

接 [启用窗口](pecm30-ims-voicearm-20261213.md) 和 [双无限寿命前缀](pecm30-ims-infinite-20261213.md)。本轮仅修复主叫对象匹配；不更改呼叫发起、接听、号码展现、注册、制式或媒体策略。

## 失配原因

`reference/ModemManager-1.24.2/src/mm-base-call.c:250` 在启动请求前将主叫对象置于 DIALING。`src/mm-iface-modem-voice.c:199` 的匹配器检查编号、号码、方向和状态。若 CLCC 未提供此 IMS 条目，ECPI 补录不携带号码，且第一份快照已经振铃或接通，无编号的拨号对象就无法匹配。`report_all_calls_foreach` 会将未匹配的已有对象判为终止。此前启用结束后能按严格号码匹配绑定，启用在途却只保留状态而遗漏编号。`before.log` 中快速振铃、快速接通、第二条进度才提供号码三项均失败。这是构造时序，不代表已捕获真实电话。

## 变更

`scripts/mm-ims-voice-pecm30.inc` 沿用现有模式 20 解析。只有进度携带严格号码且当时恰有唯一未编号的同号码拨号对象，才暂存该对象的弱引用，监听号码变化，不缓存号码或原始报文。启用成功之前不修改对象。终结成功后重新检查注册代次、对象、方向、状态、唯一性和编号占用。对象销毁替换、号码变化、同一对象对应多个编号、释放、换代、取消和失败均不能通过旧候选补编号；任务结束即断开临时监听。未放宽号码匹配，不凭国际前缀或类型字段猜测，不发送额外命令。

## 验证

- `artifacts/pecm30-ims-earlybind-20261213/counts.json`：本地 12 套 133 项，语音套件含 12 个新增子场景。测试从本机 MM 1.24.2 提取实际 `match_single_call_info`，模拟对象读写；同一条无号码进度在缺编号时匹配失败，补编号后匹配成功。`serial.log` 包含真实串口与 CLCC 解析器的 182 种语音分片。
- `phone-voice.log`：在目标机无设备沙箱运行 ARM64 测试程序，40 项合成回放通过。`load-*.log`：完整候选由私有 MM 用虚拟端口在 5 种配置装载，均未注册并正常退出。没有访问真实调制解调器进行通信测试。
- `out/pecm30-ims-earlybind-20261213/stage-v1` 为 29 项私有包。98 项插件源对比仅语音适配文件变化。插件 `38c2e8f7852e95ab96c37ae939d887c9baec2d18f4bf57e12ae336784f5559b0`，delta `02f1869cb788ab4bbe13ee87a4cffb306ea592a96bbb834beb4ed58b45905761`，bundle `b3459c6c6598e28383fdbb215b7808cf005eef753b19cf3ba5a49f8cd6bb00a9`。保留上版前缀策略与被动音频。前后两版各 15 项隔离安装和回退测试通过。

```sh
python3 -IB scripts/test-pecm30-ims-voice.py -vk early_outgoing
python3 -IB scripts/build-pecm30-ims-incoming.py --earlybind --verify-only
```

## 现场

`live.log`：USB 恢复，主机 1-2 序列号匹配，手机 UDC 显示 configured。SSH 主机密钥、序列号、boot、安装快照、原始 NV 五块只读与哈希均已核对。`backup.log` 是 12 月 11 日现状备份。#304 LHIF-v1 仍未注册，AP TX 0、RX 192；旧 DMA 仍运行，无 `ims_hold` 或 `ims_stop`。USB 恢复不等于物理关停证明。未更换活动模块、删除租约、合并 COW、切 USB 角色、重启、刷写或尝试真实注册、短信、语音、音频和蜂窝联网。部署仍需独立冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换。
