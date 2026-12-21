# PECM30 原生 MM 语音生命周期桥接（2026-12-11）

## 当前状态

后续已在控制器底层补其它正常停止/恢复入口，见[最新停止顺序续作](pecm30-ims-speech-shutdown-20261211.md)；本页记录下述 v4 阶段，不能当作最新候选状态。

**原生 MM setup/cleanup hook、异步生命周期协调及 modem disable 前音频收尾已加入独立候选；仅本地验证，未部署。**
承接[受控语音命令及参数更新](pecm30-ims-speech-controls-20261211.md)。
本轮没有实现或安装真实 ccci_aud/ALSA/UCM backend；`voice_audio_implemented=false`，不能据此声称通话音频已接通。
运营商 IMS 仍未注册，完整目标未完成。

本轮仅通过 WLAN SSH 读取缓存/文件状态，固定 serial `PECM30TEST000001` 在读取前由 cmdline 核验。
没有 AT/音频握手、模块加载、软件部署、服务启停、基带冷恢复、整机复位或 USB 角色切换。
没有发送短信、拨号、播放声音、建立 IMS 连接或启用普通数据，也未复用已用完的单次冷恢复许可。

## 官方 MM 行为与接入点

对照本地官方 `reference/ModemManager-1.24.2/src/mm-iface-modem-voice.c`：

- 使用标准 `setup_in_call_audio_channel` / `cleanup_in_call_audio_channel` 及对应 finish，不增加通话列表轮询或独立服务。
- 官方 DIALING、RINGING_OUT、HELD、ACTIVE 才算 in-call；RINGING_IN/WAITING 不应提前打开语音通道。
- 官方两个 hook 的错误只记 warning、清 error 后继续外层状态机。因此外层 in-call 状态不是实际音频成功证据。
- hook 的可选 `audio_port`、`audio_format` 始终置 NULL，不虚构一个可由外部打开的 MMPort。

新增 `scripts/mm-speech-pecm30.c/.h`；在原插件 setup_ports 创建协调器，dispose 时先收尾 speech，再走原 IMS dispose。
现有 GetStatus 只追加缓存的 `speech-audio` vardict；读取它不探测物理绑定、不打开 PCM、不发 AT 或音频命令。
新 builder 从当前 IMS builder 生成独立候选，未修改旧 IMS builder、运行插件或旧冷包/pin。
生成候选保留原 IMS 控制器、八口锚点、租约、恢复、短信和 quick-suspend 实现。

## 异步协调及证据边界

`scripts/pecm30-speech-lifecycle.c/.h` 是绑定到原 modem GObject 的 GMainContext 协调器，默认 unconfigured。
必须由未来的内部后端显式提供完整 ops、物理 binding、非零 epoch/resource generation 及 100..120000 ms deadline。
原生代理使用实际 `pecm30_ims_control_binding_load()` 在 bind、动作前及完成后核验物理 provider，再执行 child validate。
重复 ACTIVE setup 和 IDLE cleanup 也重新校验，不能用旧缓存绕过失代；失败的 bind 不转移 child 所有权。

成功 setup 必须同时提供：

1. 当前 CALL_INFO/SHM_INFO ABI、epoch/generation，递增 call/transaction、managed ACTIVE、无在途及可接受的实际 ACK。
2. SHM flags 31、AA55/3000，且不存在尚未提交的 staged 参数。
3. 已验证的参数，以及真实打开并运行的 playback/capture PCM 和已启用的路由。

成功 cleanup 必须同一 call、新 transaction、匹配 AF21、IDLE，SHM flags 19 且 write_index=0，双 PCM 与路由均关闭。
上述布尔观察必须来自未来真实 backend；协调器不认证调用者凭空构造的 proof，不能把测试 fixture 当实机读回。
正常 channel/owner 释放能力仍固定 false；call quiet 不等于 fd/resource owner 已释放。

并发与失败处理：

- 合并重复 setup/cleanup；start→stop→start 必须等待旧 start 的实际完成及正常 OFF，再分配新 call。
- pending start 的停止只调用 request_stop，不把取消回调直接当硬件 quiet；stop 期间新的 setup 也可被下一次 stop 撤销。
- 使用附加到原 context 的实际 GSource deadline；完成由 idle source 投递，避免 invoke_full 在工作线程直接执行。
- 超时/坏 proof/失代/后端失败保持 faulted，迟到结果仍 finish/drain，但不清故障或复活旧呼叫。
- dispose 和迟到完成之间保留后端引用；无显式 dispose 的 ACTIVE 最终释放也请求停止，不声称完成正常 OFF。
- 无后端时 setup 明确 NOT_INITIALIZED；cleanup 仅是本对象无后端需要处理的 no-op，`call-quiet-known` 仍 false。

## modem disable 顺序及新竞态修正

新增 `mm-speech-disable-pecm30.inc`：先完成有证据的音频 cleanup，再进入原 `disable_with_ims` 和 parent radio disable。
音频失败、超时或未知停止不能继续关闭 IMS/radio；取消发生在 cleanup 中时仍等待其真实结果，下一边界不再启动 radio disable。

检查发现：若只等待 cleanup，期间新的 setup 会令协调器在 OFF 完成时立即启动下一呼叫，随后 disable 回调却继续关闭基带。
本轮加入可嵌套、由 disable task 持有的 start inhibitor，覆盖 cleanup 和整个 parent disable 的异步寿命；
期间新 setup 返回 BUSY，不能改 desired 或重新启动。task 释放后成对解除，取消前置检查不改变音频。
这个 guard 不修改硬件 quiet，也不代替真实 modem 状态或正常资源释放证明。

**关闭覆盖仍不完整：独立的 IMS Stop/PrepareShutdown、Recover 及控制器内部回退尚未统一经过 speech 收尾。**
本轮只接入 base modem disable 的顺序，`native_speech_shutdown_coverage_complete=false`。
在补齐这些路径前不能注册真实 backend 或把本候选作为可通话部署包；不能用 helper 先关 IMS、后收尾音频来绕过次序。

## 验证与候选

- `test-pecm30-speech-lifecycle.py`：12 组实际 C/GIO 流程，含 26 种坏 proof、真实 deadline、工作线程回调、迟到完成、finalize、后端失败及重复请求失代。
- `test-pecm30-mm-speech.py`：5 项 Python 测试，其中 12 组实际 bridge/disable 流程验证物理绑定代理、child 所有权、被动快照、关闭顺序、start inhibitor、取消及错误。
- 同一新生成 observer 链接实际被动 speech bridge 后，原 69 组 IMS 控制器及 27 组 private Unix D-Bus 流程通过，没有修改旧基线测试。
- 上述 C/GIO 测试均使用 ASan/UBSan；真实 MM 类型和 hook 签名由完整 AArch64 插件构建验证。
- 原 speech-controls 8 项及 speech-port 8 项/31 组实际 C 回归通过，未修改前序内核候选。

所有后端 proof、AT/MD/PCM 与授权调度替身都明确是本地 fixture；private bus 不是实机系统总线/Polkit 验收。
首轮新 Python 测试中的“全 observer 不许 timer”和官方函数名称断言不符合现有源，已修正；原失败日志保留，没有改旧代码让它通过。

最终候选：`out/pecm30-mm-speech-20261211/candidate-v4/libmm-plugin-pecm30.so`。
SHA256：`1ddfb2a38e9a9294dbe2252fe2aee80f00a8474b2112c7de1f44634a491a229f`。
AArch64 `-Wall -Wextra -Werror` 完整构建通过、stderr 为空，无未解析的 pecm30 内部符号。
v2 是未加入 disable start inhibitor 的中间版本，不使用；v4 仍只是未安装 backend 的本地候选。
没有并入旧六文件冷包，更未替换其文件或重新标记 pin。

## 实机与下一步

本轮只读快照与上一阶段最终 JSON **逐字一致**：

- 原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7` / #303，MM106065/start2394951、MUX2877/start4050。
- 原运行 v19、插件/ready/bundle/双租约哈希与六个 provider inode 不变；控制/承载 faulted、通知 busy=1。
- IMS 未注册，MD exception0，WLAN 唯一路由，无 ccmni0。

下一步先统一其它 IMS 停止/回退入口，再实现并注册真实 ccci_aud GIO transport、验证参数池、ALSA Hostless/VoiceCall UCM backend 和正常 owner 释放。
实际 MD 接受、Android 运行时校准、5/58 冷传输及运营商注册仍需后续受控启动窗口；不删除故障租约、冒充 quiet 或热换当前会话。
证据与源快照位于 `artifacts/pecm30-mm-speech-20261211/`，目录700/文件600；长期资料不放 `/tmp`。
