# PECM30 IMS：补充普通语音呼叫列表（2026-12-13）

接 [#305 隔离安装和注册状态](pecm30-ims-early-20261213.md)。**本轮是尚未部署的 MM 插件候选，不是 VoLTE/VoNR 业务验收。** 没有向活动 MM 发送指令，未启用语音、短信、音频和普通数据，也未再次尝试 IMS 注册。

## 依据与问题

只用原机 `vendor-ril/live/libmtk-ril.so`（SHA256 `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`）的 IDA 数据库副本。私有证据在 `artifacts/pecm30-ims-voice-20261213/`。

- `ril-voice.json`：`0x310434` 普通轮询区分 CLCCS/CLCC，并存在有 IMS 通话时普通轮询返回空的分支。`0x24a3b8` 单独处理 IMS 呼叫列表。之前插件把 ECPI 仅用作 CLCC 重读的触发器。MM 1.24.2 `src/mm-iface-modem-voice.c` 的 `report_all_calls_foreach` 会把没有出现在成功列表里的已知呼叫判为终止。这是代码路径上的缺口，不能据此断言当前固件每次都返回空列表。
- `0x30abc8` 分派 `EAIC` 和 `ECPI`，`0x30b57c` 处理来电预告，`0x30afc0` 处理呼叫进度。`ril-state.json` 的 `0x24b724` 将第六字段 20–39 送 IMS 分支，`0x1fa0fc` 区分视频、会议等。只实现已确认的普通模式 20。`ril-extra.json` 的 `0x24c318` 以 EAIC 的第一个字段、第四个字段处理 ID 与模式；`0x25375c` 是模式 20 的 130 事件路径。
- `ril-ims-call.json` 的 `0x24cfd4`、`ril-state.json` 的 `0x1fa030`、`ril-state-values.json` 中的 `0x1561a0` 对照表以及 MM `src/mm-modem-helpers.c` 的呼叫状态映射支持：130 拨号中，2 对方振铃，6 接通，131 保持，132 恢复，133 移除；0 对已有来电条目按是否有活动呼叫区分振铃和等待。`0x251ee8` 使用 Android 数据注册状态、无线技术和 WFC 状态更新呼叫 RAT，不能把这些枚举直接套到原始 EIREG 的第六个整数，也不能用 NR 驻网代替 VoNR 成功证明。

## 接入

1. `scripts/mm-ims-control-pecm30.c` 仅在配置已接受、已注册且有语音能力、专用接口已确认、未停机、租约与原始六口绑定有效时返回会话代次。1、2、44、45 口可提供语音事件；5、58 仍须保持原对象，但不是此处理器的事件源。重复注册正通知不改代次；重新取得注册后代次递增。
2. `scripts/pecm30-ims-voice.h` 严格限定单行、字段数和 ID，处理 1–7 号槽位，拒绝无起点的接通/保持/恢复。EAIC 只短暂保留来电种子，不创建 MM 来电，不应答。30 秒是本地有效期限制，不是厂商常量。EAIC 之后须有同 ID 模式 20 的 ECPI 0 才补入。号码、名称和 SIP 地址不写入槽位、诊断或新增日志。（**2026-12-14 更新**：为修来电号码 unknown，`Pecm30VoiceSlot` 现仅在内存保存号码并在 `MMCallInfo.number` 上报，仍不写日志/诊断；见 `docs/pecm30-calls-app-20261214.md` §5.6。）
3. `scripts/mm-ims-voice-pecm30.inc` 调用父类原列表查询，成功时仅补缺失项；同编号的 CLCC 条目优先并取消该槽位的回退，避免已由 CLCC 接管的通话在之后重现。父类失败不冒充成功空列表。查询在途期间如有新状态、关闭语音或更换注册代次，丢弃旧结果。保留既有事件合并与重读机制。若快速振铃/接通先于列表重读，仅在事件号码为纯数字或带前导加号且与唯一尚未编号的本机拨号对象精确相同、目标编号未占用时，绑定现有对象的编号，不创建主叫对象或替用户发起通话。
4. `scripts/build-pecm30-mm-speech.py` 把处理器接入实际 MM 插件的 Voice 接口。`mm-voice.patch` 对照上版，98 个候选源中改动 3 个、增加 2 个。`abi.json` 验证新增的六个 MM 符号由与目标进程及手机文件哈希相同的 ModemManager 提供。未启用自动录音、播音、呼叫或 IMS 启动。

## 验证与部署边界

- `counts.json`：13 套 147 项，含 ASan/UBSan 回调、六口换代、旧包及新包分别 15 项安装/回滚保护。测试 `scripts/test-pecm30-ims-voice.py` 使用本地 MM 的枚举与 `MMCallInfo` 布局，实际 GLib 异步回调和候选状态机，父类与呼叫对象是模拟的。`scripts/test-pecm30-ims-park-isolated.py --voice` 用真实私有文件副本和模拟硬件验证本版冷安装，上一版 delta 和残留事务均拒绝。
- `phone-voice-final.log`：手机隔离环境 7 项，输入均为合成数据，不可见基带、声卡、系统总线或 TUN。`tun.log`：另一次 23 项控制器与私有 TUN 回放，模拟 AT 和 DMA，未接入真实蜂窝网络。`device.log` 和 `backup.log` 复核现场与现状备份；未写原始 NV、未合并 COW、未切 USB 角色、未复位或刷分区。
- 当前 `out/pecm30-ims-voice-20261213/mm-v3` 的 ARM64 插件 SHA256 `dae56aa6b889b8472580072c280203db0f92c8e400a9b1023287460df3d074a9`。`delta-v1` 为 `602efada0d08db57b920e538759e5172de6b0e27b58a6a55997c862bdf6cefbe`，bundle `109b8f68143ce344e1bd2bed88ffd729bb4755fac8b4323ac403333cbf6f42de`。`stage-v1` 为 29 项私有包，仍从实际 LHIF-v1 一次冷交换，不需要先安装上一个候选。沿用 #305 的内核和原始 NV 保护；包内安装器只接受新版 delta。核验 `python3 -IB scripts/build-pecm30-ims-voice.py --verify-only`。

**仍未覆盖**：实机注册、实际通知所在端口及字段形状、来电策略与原厂 `requestSetCallIndication` 的应答、缺失终止通知后的恢复、视频/会议与 SRVCC、语音媒体和端到端业务。仅查明 `ril-eaic.json` 的 `0x311c74` 存在按策略发送 EAIC 的分支，没有猜测参数或自动接受/拒绝来电。仍需先独立冷关停 #304 活动 DMA，再验证新启动和专用 IMS 注册；不能用 #305 的隔离安装器处理旧活动会话。
