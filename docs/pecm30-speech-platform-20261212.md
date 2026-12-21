# 冷启动语音平台装配与 MM 绑定（2026-12-12）

后续进展：已实际构建含 Hostless_Speech 的 #304、新 MD 模块和149项被动资格包，并校验 WP 依赖顺序与跨组件协议；仍未部署、没有新 speech 安装/回退事务或完整启用策略。见[冷镜像和资格包](pecm30-speech-cold-20261212.md)。下文为本阶段原始装配记录，不因后续离线打包变为实机成功。

## 本次完成与边界

已补齐真实 `Pecm30SpeechPlatform` 工厂、物理/NV/权限门禁、固定参数池装配及 MM 的一次性冷 opt-in 绑定入口。此前具体 BackendOps 虽已实现，生产代码仍未实例化；现在代码能从真实平台资源构造后端，经原 MM 原生代理进入真实生命周期绑定。

**本轮未部署、未在手机实例化、没有启用配置或修改运行 MM 权限。** 完整一致冷包、采样率/输出协商、维护最终退役和实机验收仍未完成，不能据本地绑定称 IMS/VoLTE/VoNR 可用。没有连接手机、AT、声音、短信、拨号、联网、重启、刷写或 USB 角色操作；未访问目标原 NV、活动 COW 或备份。

## 实际装配入口

- 新组件：`scripts/pecm30-speech-platform.c/.h`。
- MM 适配：`scripts/mm-speech-platform-pecm30.c/.h`，由生成插件的 `setup_ports` 在原 `pecm30_mm_speech_setup` 后调用；dispose 先撤平台引用，再走原生命周期析构。
- `pecm30_mm_speech_snapshot` 新增 `cold-platform`，只描述 bootstrap 的 passive/bound/failed/disposed、初始 epoch/generation 与失败原因；不是活动音频、驻网或注册证明。
- 默认 `/etc/pecm30-speech.ini` 不存在即 passive；显式 disabled 也不解析模块、参数池或 NV，不创建后端。
- 每个 MM 对象仅尝试一次。配置缺失/disabled/失败后，不会因为热改配置、模块恢复或再次 setup_ports 就自动附着；不能将故障场景变成隐式重试。

**自动绑定的代码已实现，但只有冷 opt-in 的条件路径可达。** metadata 中 `native_speech_backend_automatic_bind=true` 不表示默认启用或已安装到手机；`native_speech_enabled_by_default=false`、`backend_installed=false` 仍保持。

安全的 disabled 配置形状仅为：

```ini
[speech]
schema=1
enabled=false
```

本轮不安装任何配置，也不提供执行 enabled=true 的部署步骤。显式 bring-up 配置需要精确九项：schema、enabled、policy、catalog-sha256、sample-rate、output-device、volume、operation-timeout-ms、ack-timeout-ms；只接受固定 `fixed-profile-bringup` 策略。profile 为1/2/4/8、rate为8000/16000/32000/48000，volume为0..6，期限有上限。它不是协商结果，也没有运行中路由/音量更新接口。

## 绑定前及运行边界的门禁

1. 配置须 root:0600、单链接普通文件，路径逐级 root-controlled/无共享写/无软链；同一 pinned fd 有界读取并比较前后元数据，不关闭后换路径再读。重复/缺少/未知 key 或 schema 不接受。
2. 使用 MM 的既有 system-bus connection，不从环境重新找总线。固定调用现有 `pecm30_ims_control_binding_load`，保留原 serial/boot/MD module incarnation 依据；序列号必须是 `PECM30TEST000001`，不根据 VID/PID 猜机器。
3. 从实际 loader `speech_epoch`、owner `generation` 和 loader `resource_generation` 读回正数、相互匹配；不假设 epoch=1 或 generation=1。pin 两份 parameters 目录身份，后续持续复核具名目录与原 binding。
4. 复核 owner available/pinned/client_ready、未 release_attempted、无 last_error/fault_events；loader speech_port/online、未 released、无 speech_fault/md_exceptions/md_src_error、HS2/IRQ ready，以及 **fs_write_inplace=0**。初始 speech_client 必须为N；后续自己的已打开 client 可以为Y。
5. 五个原 NV 块以 O_RDONLY/CLOEXEC pin，要求 root 拥有、非 world-writable 的不同块设备、尺寸匹配。每个物理操作边界都再次核对 fd/当前标签身份、BLKGETSIZE64 和 BLKROGET=1。只读状态丢失即拒绝，不调用 BLKROSET、修权限、读取原 NV payload、回写或合并 COW。
6. 私有 journal 固定 `/var/lib/pecm30-speech-owner`、root:0700。任何 intent/intent.next 均拒绝接管；已有 owner.lock 只接受 root:0600 空单链接普通文件，并只读检查是否仍被占用。真正 EX owner claim 仍在原后端开始 channel 初始化前进行。
7. 参数池固定 `/usr/lib/pecm30-speech/parameters`，使用外部配置 pin 的 catalog SHA；沿用 serial/source/layout/profile 验证，并在绑定前提前读验所选49,152字节 blob，避免坏包直到 kernel claim 后才暴露。
8. helper 固定 `/usr/local/libexec/pecm30-speech-bus-helper`，要求 root-controlled、普通、单链接、可执行且无 set-ID 位；此阶段不执行 helper。公共目录仍是共享协议的 `/var/lib/pecm30-speech-media`，继续使用持久 latch 与运行中 WP 认证。

真正 `lifecycle_bind` 会再经原 MM 物理代理及 BackendOps.validate 完整复核。装配与最终绑定之间发生 epoch/代际变化会失败，不能发布一个旧的已绑定状态。

仅装配/绑定不会打开 ALSA 或 `/dev/ccci_aud`，不发送 Alive/ACK/ON/OFF，不创建 owner intent/公共 latch，也不启动用户总线 helper；这些仍由显式呼叫音频 Setup 及既有后端状态机负责。

## 最小权限约束

平台组件只检查、不授予权限：要求 UID/EUID0、NoNewPrivileges=1，有效/允许/bounding **精确为 `0x002210c0`**，继承/ambient 为0：

- 保留现有 MM 的 NET_ADMIN、SYS_ADMIN。
- 仅为新 speech port 与现有跨 UID helper 增加 SYS_RAWIO、SETUID、SETGID。
- 不接受额外的 SYS_PTRACE、DAC、KILL、SETPCAP 等位；每次实际物理边界重验，不用“某时曾有”作证明。

最后已知运行 MM 仍是 `0x201000`，且旧内核没有新 speech/Hostless 通路；**不能直接热装/热加权限来绕过本门禁**。最终冷包还须审计 systemd 的 reset/merge 语义、root exec 的 bounding/inheritable/ambient 及全部工作线程继承，不能只照抄一个 capability 数字。

## 本地验证

证据：`artifacts/pecm30-speech-platform-20261212/`，以 `final-*.log`、`candidate-validation.json`、`verification.json` 为准。

- 新7组实际平台工厂/MM代理/生命周期/后端构造联测：缺配置与 disabled 零 NV 查询、热改不重试；真实 catalog/blob；非1的 epoch5/generation7；五个 RO 位、epoch/代际/fs_write_inplace 失效；13种初始 provider/NV 问题；十种配置、journal、helper、坏 blob/catalog 场景；所需能力丢失；最终 bind 时漂移及失败不重试。
- GObject MM 对象、物理 binding loader 和 NV 块元数据/ioctl 是明确 fixture；普通文件伪装块仅在测试翻译单元中发生，任何非 BLKROGET/BLKGETSIZE64 的 ioctl 都使测试失败。不把 fixture 当真实设备只读验收。
- 平台/参数池/后端、持久媒体检查、MM原生代理及生命周期 C 均为生产实现；真实 GIO/私有 D-Bus、文件权限/路径、capget/prctl、bounding/ambient 与 NoNewPrivileges 在独立 user/mount/net namespace 内实际执行。所有 GIO worker 在权限收敛之后创建，ASan/UBSan/LSan 未禁用；测试进程为 LSan 显式保持 dumpable，不改生产 MM。
- helper 是未执行的 executable fixture，`/dev` 无真实声卡/基带/块设备，没有调用 Start；namespace 中的 SYS_RAWIO 不证明初始 user namespace 的驱动 capable() 或手机授权已经验收。
- 原 MM5（含IMS93/D-Bus32）、后端11、WP认证15/策略12、latch6、预约/session/guard/路由/生命周期/transport/prepare/PCM、port42、NV10、APN冷包24和维护23回归通过。
- ARM64 插件 Werror、96项 source manifest /44个直接拷贝源/二进制 SHA 与链接核验通过；保留 libasound，无未解析 pecm30 符号。平台核心 Clang 静态分析0诊断。

最终候选：`out/pecm30-speech-platform-20261212/mm-v2/libmm-plugin-pecm30.so`。
SHA256：`e2cba5481071bda0f800a9280bdd7d396ca7cbaa347da91bc89a32837efa8447`。
linux 原72项修改未动；没有安装新配置/helper/目录/插件/内核，也没有改变原 APN 冷包、维护窗口和启动许可。

## 剩余闭环

本次补的是**实际装配/条件绑定及运行门禁**，不是整个可部署音频闭环。

1. 下一项将固定路径的 pool/helper/目录、匹配 WP module/派生 monitor/helper 与新 MM/worker/NV floor、匹配的 kernel/MD speech 模块组成一致冷包；目前 `native_speech_media_gate_bundle_integrated=false`，旧 APN 包不能承载本候选。
2. 固定 bring-up profile/rate 之外的真实协商、输出选择、运行中增益/静音/路由控制仍缺；不能以固定16000 Hz/听筒为完整 VoLTE/VoNR 策略。
3. 平台显式 retire 仅转交已有正常 terminal RELEASE；新/未打开 channel 不会伪造退役成功。正式维护/服务退出仍未接上最终退役与物理代际释放，shutdown_coverage_complete=false；析构只保留原故障意图，不自动清 marker/旧 journal。
4. IMS/APN 新冷窗口及注册验证仍未执行；不热换故障会话，不复用旧许可，不追加短信、通话、联网测试。完整目标仍未完成。
