# PECM30 真实语音后端组合（2026-12-12）

## 状态

新增 `scripts/pecm30-speech-backend.c/.h`，提供具体 `Pecm30SpeechBackendOps` 实例，
真正调用已有会话、预约、guard、参数、transport、PCM 和原生路由组件，不再只有可注入接口。
已完成本地组合/生命周期联测和 ARM64 插件构建，**未在生产代码实例化、正式绑定或部署**。

本轮没有连接手机、AT、声音、短信、拨号、蜂窝连接、重启、刷写、USB 角色或权限改动。
没有访问/修改目标 NV 原分区、活动 COW 或备份；原 APN 成对冷包与维护窗口未改。
最后已知实机仍为 v24/faulted，IMS 注册没有新成功证据，完整 IMS/VoLTE/VoNR 目标未完成。

## 组合流程

1. 显式构造只复制配置/引用和私有 journal 目录 fd，不打开音频/基带通道。配置绑定原物理 scope、固定参数池、可信 system bus/helper、profile、rate 与 ACK 期限。
2. Start 先只读发现 Hostless 的真实 card/device，并解析可信桌面会话；缺失旧内核能力时，不继续写路由或共享内存。
3. 在任何 channel 初始化前独占创建持久 owner 意图，随后由已有 prepare 完成原 Alive/ACK、SHM/USIP、managed CLAIM、固定参数复制及读回。
4. 通过原认证 helper 获取标准 ReserveDevice，显式新鲜核验；持有媒体 EX guard，扫描所有媒体 FE 的实际可用数，拒绝其它占用。
5. 原生 route 锁定相关控制，先将完整旧值快照交给 journal checkpoint；持久化成功后才进行第一项输出静音/路由写入。随后准备并启动双向 Hostless PCM，输出仍静音。
6. 持久记录 ON 意图，只发送一次 ON；软件 enqueue 不是成功。收到实际 AF20 后，核对当前内核 call/transaction/ACK 参数、共享状态和参数 cursor。
7. 再次核验标准预约与会话，核对双向 PCM RUNNING 和路由状态，才显式解静音并返回 ACTIVE 证明。
8. Stop 先输出静音、记录并请求取消/停止，刷新预约后单次发送 OFF；等待实际 AF21 和匹配内核事务，才能 RESET。
9. 正常停止双向 PCM、恢复原始路由快照，然后释放标准预约和媒体 guard。最终内核 IDLE/清零索引及所有 per-call 义务消除后，才返回停止证明。

物理 scope、journal、guard/预约和实际 PCM/route 在各边界重验。
活动阶段也持续观察内核/PCM/路由并刷新预约；所有异步回调绑定原 operation 和原 context，迟到完成只排空，不推进新操作。
活动健康查询未完成时的挂断先排空该查询，再进入停止，不改掉回调所属代际而留下假 pending。

同一冷世代只进行一次 Alive/managed 初始化；后续调用在已 RESET 的原 fd 上重新选择并复制固定参数，
call/transaction 保持单调，不重发 Alive、不重格式化共享内存、不假装新 owner。
原生路由/PCM 对象按每次调用创建及正常清理，原 speech channel 和其持久 owner 意图保持。

## 启动中取消的真实证明

不能为了满足旧 ACTIVE 证明规则，在已经请求挂断后短暂解静音。

- ON 尚未发布：使用内核的 `ON_CANCELLED` 与 CANCEL/RESET 回执，之后正常停止音频/还卡。
- ON 已发布：等真实 AF20，维持输出静音，完成 OFF/AF21/RESET 和实际音频收尾；不伪造 `ON_CANCELLED`。

生命周期新增第二条“启动期间已完整停止”证明，仍要求原 scope、单调非零 call/transaction、
真正 AF21、IDLE、正常共享状态、无开放 PCM/活动 route，且必须确实存在上层停止请求。
未发布取消仍保留原严格 marker/索引/PCM 规则；两种证明不能互相冒充。

具体后端通过新增的可选 fault-handler 契约，把活动运行故障立即传回生命周期；
MM 原生代理转发该契约，故障立即撤销 audio-ready，不等下一次 Setup/Cleanup 请求。
生命周期销毁前清掉回调，避免 raw userdata 形成环引用或在销毁后被继续调用。

## 持久意图与路由快照

调用者必须预先提供长期存放的专用 root:0700 目录 fd，正式接入应使用固定 `/var/lib` 位置而非 `/tmp`。
组件持有私有 CLOEXEC 复制 fd，创建/验证 root:0600、单链接、空的 `owner.lock` 并持有独占 flock。
在打开已有 ownership lock 前先验证其类型/模式/大小，拒绝 symlink/FIFO/其它节点。

- 任何已有 `intent` 或 `intent.next` 均拒绝接管，不根据 PID 不在、文件阶段字符串或新 boot 自行删除。
- 首次意图用 O_EXCL 新事务文件、完整写入/文件 fsync、排他 link 发布，再清事务名并 fsync 目录。
- 后续更新用新事务文件和 `RENAME_EXCHANGE`，验证换出的原文件 inode/权限/字节确实属于自己后才清理。
- 每个物理边界验证私有目录、锁 inode、原 owner record 的身份及完整字节；中断/换文件/错误权限等失败保留证据。
- 每条记录包含绑定、epoch/generation、独立 owner nonce、单调序列、阶段、当前/预期 call/transaction 及内核阶段/ACK。
- route checkpoint 额外包含匹配的 card/profile/scope 与完整原始 typed control inventory；不在首次静音后才补记旧值。
- 支持 Btrfs 的已链接目录 nlink=1，不错误要求所有文件系统目录 nlink>=2；文件仍严格要求单链接。

失败仅做仍可确认的输出减害静音和 PCM 停止，**不回放未知路由、不释放正常还卡证明、不清持久意图**。
活着的后端保留预约/guard 等未完成义务。对象销毁最终会关闭 fd，不能把这种关闭当作恢复完成。
目前尚未把该 journal 接到媒体/服务的崩溃启动门禁：**意图文件本身并不会自动阻止 PipeWire 或非配合 raw ALSA 客户端重开设备**。
没有自动读取旧 journal 回放控制值，也没有证明真实断电/进程死亡的整套恢复行为。

## 显式退役

`pecm30_speech_backend_retire()` 仅允许正常停止、无 per-call 义务的原 owner 执行。
持久写入退役意图后，使用上一阶段的内核 RELEASE 回执，确认通道正常关闭，再移除自己的 intent 并 fsync。
真实 ring 暂忙只有在 transport 已证明同一未变 IDLE owner 时才可由调用者稍后重试；不自动循环重发，不放行新的 Start。
其它退役失败保持故障并通知生命周期。不会删除原 IMS 配置/通知/承载租约，不回写 NV/COW，也不释放整机 MD generation。

普通每次挂断不执行 terminal RELEASE；同一个冷世代仍可再次调用。
最终服务退出/物理维护前的退役入口尚未正式接入，不能将普通 CleanupAudio 成功等同整机 MD 已释放。

## 本地验证和边界

- 新 `test-pecm30-speech-backend.py`：9组直接编译生产组合 C 的 ASan/UBSan 测试，使用真实 GTask/context、真实文件系统 journal/锁/link/exchange/fsync。
- 各组件操作和硬件/会话结果为明确 fixture；会调用真实构造器、协议编码和生命周期，但不把 fixture ACK、控制或 PCM 状态当作手机验收。
- 测试在独立 user/mount/network namespace、私有无声卡 `/dev` 内运行。持久测试材料与日志在 `out`/`artifacts`；D-Bus 只用隔离 namespace 的临时 `/tmp` tmpfs socket，不占用宿主长期资料目录。
- 覆盖重复调用只准备一次、正常退役及 busy 重试、启动中已发布/未发布/尚未 ON 三种取消、部分阶段失败保留意图、活动健康检查与停止竞态、ACK 超时不重发。
- 真正生命周期＋新后端联测证明取消不需要解静音、异步 provider 故障立即撤销 ready，以及外部 thread-default context 改变后仍在原 context 完成。
- 已有/中断 journal、symlink/FIFO ownership lock、错误目录权限均在 channel 尝试前被拒绝。
- 生命周期16组、route13组、MM 5项（含93组 IMS/32组 private-D-Bus）、transport/prepare/PCM/42组内核 speech port/guard/预约/session/bus，以及 NV10项、APN冷包24项、维护23项回归通过。
- 最终 ARM64 插件 Werror 构建、符号/动态依赖核验通过，保留 libasound 依赖，无未解析 pecm30 内部符号；Clang 静态分析最终无诊断。

最终未部署候选：`out/pecm30-speech-backend-20261212/mm-v2/libmm-plugin-pecm30.so`，
SHA256 `3e38bc5f53dd30cb29e70d18c186a07fcc3f4b09ecd4f41048628381b957d64b`。
89项 candidate source manifest 已逐文件核对；v1为早期本地构建，不作为最终候选。
证据在 `artifacts/pecm30-speech-backend-20261212/`，以 `final-*.log`、`static-analysis-v2.log`、`candidate-validation.log` 和 `verification.json` 为准。

## 剩余工作

1. 将具体实例接到 MM 的真实启动条件和呼叫策略，使用固定 serial/boot/MD generation/epoch/健康与 NV 只读门禁；默认不自动绑定。
2. 接入正式维护退役、服务退出/进程死亡的媒体门禁与原代际物理释放后的 journal 处理，完成相应故障/崩溃验证。
3. 核对所需最小 RAWIO/用户总线 helper 权限，和匹配 kernel/MD speech 模块、helper、媒体配置、插件/worker/NV保护底座组成新的精确冷包；现有冷包不能直接热换本候选。
4. 固定 profile/rate 已可配置，协商策略和运行中增益/静音/路由更新仍需组合；不以当前起停联测宣称完整 VoLTE/VoNR 音频已可用。
5. IMS/APN 运行候选仍需新的明确维护窗口验证初始化/注册。当前故障现场不热换、不 Start/Stop/Recover，不追加短信、拨号或普通数据测试。

`native_speech_concrete_backend_ops_implemented`、组合媒体屏障、checkpoint、异步故障桥和显式退役为 true；
`native_speech_backend_installed`、`native_speech_backend_automatic_bind`、`native_speech_maintenance_retire_wired`、
`native_speech_shutdown_coverage_complete`、`voice_audio_implemented` 与 hardware-validated 仍为 false。
这里的组合媒体屏障针对标准预约及配合的 helper，不是全部 raw ALSA 客户端的硬排他证明。
完整目标继续，未标记成功。
