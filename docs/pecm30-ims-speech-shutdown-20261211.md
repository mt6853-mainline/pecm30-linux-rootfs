# PECM30 IMS 停止入口与语音收尾（2026-12-11）

## 当前状态

后续已实现并链接显式 GIO 传输层，但未注册真实 backend，见[传输与权限续作](pecm30-speech-transport-20261211.md)；本页保留停止入口阶段记录。

**已在独立候选的 IMS 控制器底层统一加入 speech barrier，覆盖普通 Stop、PrepareShutdown、Recover、内部注册回退和网络拒绝清理；本地验证通过，未部署。**
承接[原生 MM 生命周期桥接](pecm30-mm-speech-20261211.md)。
不再只保护 base modem disable，避免预停用 helper 先关闭 IMS、后关闭音频的顺序漏洞。
实际 ccci_aud/ALSA/UCM backend 仍未实现或注册，正常 channel/resource owner 释放仍不支持；IMS 仍未注册，完整目标未完成。
`native_speech_control_stop_barrier=true`、`native_speech_recovery_barrier=true` 仅表示源码接入，
`native_speech_shutdown_coverage_complete=false` / hardware_validated=false 保留，没有把本地替身测试等同完整关闭验收。

本轮仅 WLAN SSH 读取缓存/文件状态，没有 AT、音频握手、软件部署、服务启停、加载模块、复位或 USB 角色操作。
没有发送短信、拨号、播放声音、建立 IMS 连接或启用普通数据；没有复用已用完的单次冷恢复许可。

## 控制器底层接入

只扩展 `build-pecm30-mm-speech.py` 生成的独立控制器，旧 `build-pecm30-ims-core.py` 和原控制器源码均未改。
新增 `mm-speech-ims-pecm30.inc`，三个统一边界：

1. `ims_control_begin_stop()`：停止意图立即禁止新音频 setup；等待既有 AT/bearer 请求及真实音频 OFF，才能进入原 IMS STOPPING。
2. `ims_control_finish_clean()`：包括尚未取得 IMS lease 的提前失败，也必须先收尾本对象拥有的音频，不能直接完成任务。
3. `IMS_COMMAND_RECOVERY_BASELINE`：原 quiet v2 双租约预检/接管后，先收尾音频，再发恢复同步查询；通知队列仍暂停，不提前确认。

Recover 的文件所有权接管仍发生在音频 barrier 前，这是原持久租约协议的元数据变更，不是 MD 停用成功或硬件 quiet。
busy、legacy、不同事务或失代记录仍由原预检拒绝；本轮没有为当前实机 busy=1 会话增加绕过入口。

音频成功必须来自原生命周期的实际完成门禁：AF21/IDLE、同一 call/新 transaction、SHM flags19/cursor0、PCM/路由关闭。
完成后再核对 IMS controller generation 与物理 binding，不能让旧回调续写到替换后的控制器。
未安装 backend 时保持原同步流程，但不把“没有本对象音频需要清理”写成 `call-quiet-known=true`。

## 并发、恢复与故障

- guard 覆盖完整 IMS off、未注册读回、报告恢复及退订；全部完成才解除，不在单个 OFF ACK 后就放行新音频。
- 音频超时、坏 proof、失代或后端失败使控制器 fault，保留双租约，不发送 IMS off；迟到音频结果仍 drain，不恢复清理。
- 音频已 quiet、但后续 IMS off 超时，也保留 guard，避免在未知 IMS 状态下开启新音频。
- 原 GTask、D-Bus 授权、native operation lock 和合并等待者保留；授权拒绝不会触碰音频，多个停止请求共享实际 OFF。
- Recover 等待音频时收到 PDN reject 只记录停止意图；必须先完成原恢复 baseline 同步，不能跳过它直接发送 off 或冲刷通知。
- 等待音频被计入 command-pending/needs-stop；另增缓存 `speech-stop-pending` / `speech-start-inhibited`，不把它暴露成 AT 已发送。
- 等待中的 passive audio stop 不能被另一次 Recover 替换；controller dispose 后迟到结果不会驱动新 owner。

新增持有生命周期引用、但不持有 modem GObject 的 `Pecm30SpeechStartGuard` token。
base disable 和控制器都使用 token，避免控制器持有 owner 自引用或依赖 GObject qdata 的销毁顺序。
最终释放 token 不代表正常硬件释放；活动后端仍遵守 request_stop/故障保留规则，不清 `speech_attempted`，不改 owner 释放能力。

这是正常 AP 清理路径的排序，不是 SIGKILL、provider 消失、外部 MD reset 或所有异常的完整自治恢复证明。
真实 backend 仍需监控物理世代、音频端口、PCM 错误和意外 MD 事件，不能因新增 guard 就提前启用通话。

## 验证及候选

`test-pecm30-mm-speech.py` 5 项通过，运行生成后的真实 C 控制器/bridge：

- 原 bridge/disable 12 组；原 IMS 控制器69组及 private Unix D-Bus27组回归通过。
- 新12组 controller+有状态音频替身：停止排序、四类坏完成、配置在途、内部注册超时、pre-lease失败、passive音频、恢复同步及reject、dispose迟到、IMS故障保留guard、恢复deadline、重复恢复拒绝、完整base disable组合。
- 新5组 private Unix D-Bus：Stop/PrepareShutdown持锁到真正收尾、授权拒绝无音频动作、网络拒绝与关闭合并、失败通知全部等待者、Recover暂停确认至音频及baseline完成。

`test-pecm30-speech-lifecycle.py` 的13组通过，新增 token 比 owner 活得更久、却不阻止 owner 真正 finalization 的两种状态检查。
上述 C/GIO 测试使用 ASan/UBSan；原 IMS builder 六项回归亦通过，含真实文件租约、进程崩溃/恢复及接收测试。
音频 proof、PCM、AT/MD 与授权调度仍是明确替身；没有因此证明 MD 接受、实际 Polkit、运营商注册或通话可用。

首轮新组合 harness 曾遗漏展开 `.inc`，新增 D-Bus harness 曾遇到嵌套 main/include 路径问题，均仅修正新 harness；原日志保留。
另纠正新测试把原厂 confirm 错称 ack、以及误把跨5/58口并行报文当严格串行末条的问题；没有改原协议或削弱真实排序断言。

最终候选：`out/pecm30-ims-speech-shutdown-20261211/candidate-v2/libmm-plugin-pecm30.so`。
SHA256：`adb8d39d1593600dbdacca456dc00768d7ab6d9ddde2839fcbca06d75d1ab003`。
完整 AArch64 `-Wall -Wextra -Werror` 构建通过，stderr为空。
候选未部署、没有并入旧六文件冷包，也没有替换文件后重新标记原 pin。

## 现场与下一步

先核对固定 serial `PECM30TEST000001`；本轮只读 JSON 与上一阶段最终快照逐字一致：
原 cca99c0c boot/#303、v19、MM106065/MUX2877、双租约/ready/plugin/bundle及provider inode均不变。
控制/承载仍 faulted，通知 busy=1，IMS未注册；MD exception0，WLAN唯一路由，无ccmni0。

下一步实现真实 ccci_aud GIO transport、已验证参数池、ALSA Hostless/VoiceCall UCM backend 及正常资源释放，再接运营商注册。
真实5/58冷传输、MD接受与运行时校准仍需后续受控窗口；不能从当前故障会话热换、删记录或冒充 quiet。
证据：`artifacts/pecm30-ims-speech-shutdown-20261211/`，目录700/文件600，旧封存资料不修改。
