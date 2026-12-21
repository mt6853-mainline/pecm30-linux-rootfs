# 运行中 WirePlumber 媒体门禁认证（2026-12-12）

后续已补本地真实平台装配与 MM 冷 opt-in 绑定，见[冷启动平台装配](pecm30-speech-platform-20261212.md)。本文候选哈希/计数和当时“尚未实现生产实例化”的状态保留为该阶段记录；后续仍未部署或证明完整 IMS/VoLTE/VoNR。

## 结论与边界

上一阶段只有持久 latch/派生策略，不能证明手机正在运行的新策略。本次补齐 **真实 WpPlugin 的只读状态接口、Lua monitor/card 绑定、原预约认证总线上的客户端核验和失效撤销**，并接入原生 Speech BackendOps。

已本地编译、联测和封存；**未部署、未正式实例化/绑定后端，IMS 注册及 VoLTE/VoNR 音频仍未证明**。这不是可信硬件远程证明，也不防御已能在同 UID 的 WP 进程内执行任意代码的攻击者；它解决的是旧/混装/重启后的媒体策略被误当作当前配合方的问题。

本轮没有连接手机、重启、安装、刷分区、切 USB 角色、发送 AT、声音、短信、拨号或联网测试，没有访问目标 NV/COW。原五分区只读、不手改或回写、不合并 COW 的约束不变。旧 v24/faulted 是最后已知实机现场，不是本轮重新观测。

## WP 服务与实际策略绑定

共享定义在 `scripts/pecm30-speech-media-protocol.h`。WP 原生插件复用 **reserve-device 已有的用户总线连接**，不另开 daemon 或连接系统总线：

- 服务、interface：`org.pecm30.SpeechMediaGate1`；路径：`/org/pecm30/SpeechMediaGate1`。
- 唯一外部方法 `GetStatus() -> a{sv}`；`BindingChanged` 只通知结构变化。D-Bus 不提供 bind/unbind、恢复、删 marker 或开音频的方法。
- 服务名以 DO_NOT_QUEUE 请求，不替换现有进程。状态必须包含 protocol、固定 policy ID、固定公共目录、canonical card ID、非零 monitor generation、明确绑定的 ALSA card index 数组和 watch-ready/allowed。
- 派生 Lua 在创建实际 monitor 时调用本地 GObject `bind-monitor`，在 prepare 实际目标卡时调用 `bind-card`；断开/移除分别 unbind。仅安装文件、仅加载模块、仅存在声卡都不会产生合格绑定。
- native generation 与 Lua 的 callback generation 分离；旧 generation 不能解绑新 monitor/card，generation 耗尽会撤销绑定，而不是保留旧证明。
- 文件 latch 变化只触发媒体策略重新检查，不冒充结构变化；否则一次正常发布自己的 latch 就会错误撤销自己的通话。

旧 stock ALSA monitor 不会调用 bind；旧 native module 没有 GetStatus。因此混装、未重启的旧 WP、缺模块或缺目标卡都不能通过新语音门禁。

## 认证预约端的核验

`pecm30_speech_reservation_check_media_gate(require_clear)` 只接受原来已经完成用户总线认证、且仍持有 RD 名称的预约；不能把任意地址构造的 legacy 预约自动升级成已认证会话。

所有步骤使用原预约的同一 GDBusConnection、原 GMainContext、serial 和一次性总期限，均为 NO_AUTO_START 的只读查询：

1. 固定 Gate 服务的 unique owner，向 bus daemon 核对其 Unix UID 等于原图形用户 UID，取得非零真实 PID。
2. 固定用户 `org.freedesktop.systemd1` 的 unique owner，并核对其 Unix UID。
3. 只读 GetUnit 查询 `wireplumber.service`，要求 Unit 的 Id/LoadState/ActiveState/SubState 精确为该服务、loaded/active/running。
4. 要求 Service.MainPID 等于 Gate 服务真实连接 PID；不能由其他进程仅抢服务名或报告相似名字来通过。
5. 在 pinned Gate owner 上读取 GetStatus；严格检查类型、protocol、policy、目录、card ID、非零 generation，以及**唯一一个** card index 与 PCM probe 的实际 card 一致。
6. 首次启动要求 allowed=true；活动/停止中的健康核验允许 allowed=false，因为自己的持久 latch 正常存在。它仍必须满足绑定/监控身份，不能把 blocked 当作 owner 丢失。
7. 再查 Service/Unit、GetUnit 和双方 well-known name owner；最后重验自己的 RD 所有权和原 session。后续检查固定原 PID、owner、unit 和 monitor generation，不接管新 WP。

订阅先于查询建立：Gate/用户 systemd 的 NameOwnerChanged、pinned Gate 的 BindingChanged，以及 pinned manager 的对应 Unit/Service 关键 PropertiesChanged/失效字段都会立即撤销证明。
不接受别的 sender 伪造的同名 signal，也不把无关 systemd 属性通知当故障。读回查询仍保留，不能仅靠信号或旧缓存维持证明。
已固定的 manager 若发送畸形 PropertiesChanged，按不确定状态撤销证明，不将错误签名传给 g_variant_get 导致进程崩溃；该边界也有私有真实总线回归。

失败、取消、超时、物理 scope 变化和迟到回调沿用原故障语义：已交付的 RD 仍保留，fault 传播到后端/生命周期以撤销 audio-ready，不自动释放媒体、换实例或重试原通道。

## 后端接入与公共路径修正

`STEP_START_CHECK` 显式要求 clear 的认证证明；以后原 `reservation_check` 在该预约启用认证后自动继续重验。所有正常 route/PCM/ON 相关授权和 ACTIVE 证明还要求 `live-media-gate-verified=true`；紧急静音仍允许在证明丢失时执行。

同时封住目录混配缺口：后端配置的 public path 必须是共享协议中的 `/var/lib/pecm30-speech-media`，writer 的 fd 必须与具名目录同一 inode。不能认证 WP 的目录 A，却把自身 latch 写到目录 B。reader、writer、server/client 共用目录定义。

这仍是严格 fail-closed，而不是“失败前完全没有资源动作”：现有 channel prepare 可以先于 RD/门禁检查完成。缺认证会阻止首项路由写入、ON 和解静音，并保留原 owner 意图；正式实例化仍须先确认依赖已就绪，避免启动时序竞争，不能拿清意图/删 marker 当回退。

## 本地验证

证据在 `artifacts/pecm30-speech-media-attestation-20261212/`，以 `final-*.log`、`candidate-validation.json`、`verification.json` 为准。

- **15组认证测试**：实际原生 WP server + 原预约 C + 私有真实 D-Bus，包括缺服务、UID/MainPID/Unit/card 错配、多个卡、首启 blocked、活动 blocked 的重复健康查询、真实 owner 消失、绑定撤销、伪造信号、无信号漂移、状态读回后再次核对 MainPID、14种 typed status、超时/取消/物理 scope 改变/迟到回调、并发及 native generation 边界。
- 其中两组真正加载宿主 WP 的 Lua 引擎及 dbus-connection/reserve-device 模块：验证实际 Lua→GObject uint64/bool action 编解码，以及插件 enable 取得 RD 的实际连接，不只调用测试注入的 attach 函数。
- systemd Unit/图形会话认证边界明确为 fixture；私有 bus daemon 报告的 UID/PID、GTask/GIO、文件系统和 WP 原生组件是真实实现。**不能当作手机正在运行的 WP 身份验收**。
- **12组完整派生 ALSA Lua 策略 fixture**、11组真实后端组合/持久记录测试、6组 latch 文件系统、1组原生文件监控，以及既有预约/session/guard/路由/生命周期/transport/prepare/PCM/port42、MM（含 IMS93 / D-Bus32）、NV10、APN冷包24/维护23回归通过。
- ASan/UBSan、ARM64 Werror 的 Gate/checker/MM/预约库均通过；92项 MM source manifest、40个直接拷贝源及全部候选二进制校验通过，无未解析 pecm30 符号，保留 libasound，checker 不依赖 WP。最终静态分析0诊断。
- 宿主 WP 0.5.21，目标0.5.19 sysroot编译；无声卡/网络 namespace，无 PipeWire daemon/手机/真实 logind 或用户 systemd 连接。D-Bus socket 使用私有 tmpfs，长期证据保存在 out/artifacts。

最终候选：

- `out/pecm30-speech-media-attestation-20261212/gate-v2/`，模块 SHA256 `6f4bace02f6261df666bbb6e726f3c4d5097004ca38c915d69b6dbcf0d101816`；checker `16ba715e2e7356324be663b271e2f18133178be413d9739a3785b449171c2209`。
- `out/pecm30-speech-media-attestation-20261212/mm-v4/libmm-plugin-pecm30.so`，SHA256 `a8403041b2b298ebfd7ddb2f1e2a19ec3b16d6163e885571b257f57e41775ee7`。
- `out/pecm30-speech-media-attestation-20261212/reservation-v2/`，库 SHA256 `22afcf8fedde2ecf2206b956159cf9ff3c56253177b7e90035f627cc7917fe42`。

## 剩余工作

运行中认证的代码缺口已补，本地候选不再报告 attestation_implemented=false；但部署、实际绑定、完整 shutdown coverage、业务可用性和 hardware_validated 仍为 false。
下一项是 coherent 冷包/加载顺序与权限、正式 MM 实例化/协商输出和采样率、维护最终退役/未知 marker 的物理代际恢复。目标旧内核仍缺新 speech/Hostless 通路，不能只热装用户态就测试。
旧 APN 冷包没有这些语音组件，插件与 worker/NV保护底座仍必须成对保留；不覆盖活动故障现场或复用已使用的启动许可。IMS 注册和 SMS/VoLTE/VoNR 的完整目标继续，暂不做业务测试。
