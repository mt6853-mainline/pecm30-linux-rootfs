# PECM30 原生语音路由组件（2026-12-12）

## 当前结论

新增 `scripts/pecm30-speech-route.c/.h`，实现真正调用 libasound control API 的显式语音路由组件，
并接入 MM speech 构建器；候选仅本地编译、未实例化、未部署。
它不是完整 `Pecm30SpeechBackendOps`，也没有证明 IMS 注册或实机通话音频成功。

本轮没有连接手机、AT、发声、短信、拨号、蜂窝连接、部署、重启、USB 角色或权限修改。
没有访问/修改 NV 原分区、活动 COW、备份或原 APN 冷包/维护窗口。
最后已知实机为 v24/faulted；本轮未重新观测，不能声称获得新的实机注册/停机证明。

## 为什么不用另一个 UCM manager

官方 alsa-lib 与内核已确认 control 锁归属于具体 fd，而非 PID。
另开 raw control fd 加锁后，UCM 自己的 control fd 也会被挡住；新 manager 显示 Inactive 也不证明 PipeWire 让出了卡。
本组件直接在同一个私有 raw ALSA control handle 上锁定、读写和读回，不增加路由服务，
不切换或修改现有 HiFi UCM，也不把新 `SectionUseCase` 文件当作卡所有权解决方案。

这是一条原生通话路由实现路径，不是“UCM VoiceCall 已完成”的宣称。
构建清单单独报告 `native_speech_alsa_route_implemented=true`，UCM manager、完整后端和组合所有权字段仍为 false。

## 行为和门禁

- 构造零 I/O；固定卡 ID `mt6853mt6359`，卡号必须匹配 PCM 发现结果，拒绝默认 PCM/全局 alias、非 HW control 或身份变化。
- 用私有 `snd_config_load_string`/`snd_ctl_open_lconf`，静态配置不引用用户的 `.asoundrc` 或 UCM 全局 alias。
- 枚举并锁定四个 ADDA DL 和五个 PCM2 PB mixer 的全部输入，包括当前源码中的89个连接；另有25个固定 codec/输出/输入控制，共114项。
- 必须找到全部13个 speech matrix 连接及全部固定控制；拒绝重复名字/numid、非 MIXER/indexed 控制、错误类型/通道数/增益范围、不可写/volatile、失锁或不是当前 fd owner 等情形。
- 全部锁、schema、enum 标签、范围合法的原始值及快照就绪后才开始写。存在原有 MD 连接时拒绝接管，不清理未知通话现场。
- 先将 Speaker/Earpiece/Headphone 三个输出引脚全部置0并读回，再修改其余路由；四种 profile 均以输出静音状态完成 prepare。
- 所有相关 AFE mixer 的其它输入置0，避免把媒体 DL 或 ADDA 反馈混入 MD；只开启选定的 PCM2↔ADDA 连接。
- enum 按唯一精确标签解析，不猜数字序号；所有写入都在原 fd 锁下比较当前值、重验授权、写入并读回。未匹配的外部修改导致故障，不覆盖成“恢复成功”。
- 输出1为听筒、2为扬声器、4为4-pole耳机、8为3-pole耳机；仅4选择 AIN1/左前放耳机麦克风，1/2/8选择 AIN0/右前放机身主麦克风。副麦关闭。
- 下行采用 MD PCM2 CH1 的单声道复制，按端点送到 ADDA DL1/2 或 DL3/4；上行将所选主麦通道送到 PCM2 PB1/2，不擅自启用副麦或媒体注入。它仍是待实机验证的通话通路，不宣称已验证双麦处理或声学效果。
- 初始模拟输出/输入增益均0。MT6359 输出0是驱动标注的最低 -10dB 档，不是静音，也不等于已验证的安全声压；真正的输出静音依靠三个端点开关，当前未在设备调用。
- `set_muted(false)` 是单独的显式操作，要求当前 route 完整读回且通过 UNMUTE 授权；构造/prepare 不会自动启声。
- 正常恢复要求先显式输出静音，再通过 RESTORE 授权。先恢复非输出快照，最后恢复输出引脚，再解锁/关闭；任何写入、解锁、关闭或 provider/期限错误都不生成 restored 回执。
- 每个显式阶段保持原单调时钟期限，不随逐控制写入/验证延长；这是 I/O 边界检查，不是可以强行中断内核阻塞 ioctl 的硬超时。

## 组合授权尚未完成

组件只持有一个可信的内部 `Pecm30SpeechRouteAuthorize` 回调，不自行解析桌面会话、请求 ReserveDevice、
取得媒体 EX guard、排空媒体 FE、查询 MD ACK 或停止 PCM。
未来真实后端必须把这些现有组件组合后提供授权：

- PREPARE：匹配物理代际、标准让卡完成、媒体 guard/排空成立、MD/PCM 在允许准备的状态。
- UNMUTE：同一代际的参数、MD ON ACK、双向 Hostless PCM 及卡所有权均有实际证明。
- RESTORE：已输出静音，MD OFF/RESET 与双向 PCM 正常停止有实际证明，媒体预约/guard 仍保持。
- MUTE：至少仍能证明对应物理卡和自己持有的控制 fd 锁；可以用于故障减害，不能伪造成全栈恢复。

**目前没有生产级回调实例，构建只链接组件，生产代码也没有 `route_new()` 调用。**
测试中的授权函数是明确的 fixture，不是手机 MD/PCM/预约已经通过的证据。
control 锁不阻止所有非配合进程打开其它 FE，guard 也不是全卡硬排他；不能据本组件报告完整所有权屏障完成。

## 异常收尾与局限

`force_quiet()` 只尝试关闭并读回仍由自己 fd 锁定的三个输出引脚，某一路失败仍尝试其它可确认的门。
成功只代表这次输出门的零值读回；对象保持 FAULTED，不允许再次解静音，不恢复媒体快照、不清故障。
正常 `free()` 不回放快照或启用旧高增益，只在身份/锁仍可验证时做这种有限输出静音，然后关闭 handle。
失代、失锁或原 owner 不可用时不会向未知硬件写入。

这里的“静音”专指模拟输出门，不是麦克风隐私静音、MD OFF、PCM 停流、speech channel 终止或完整资源释放。
真实后端还须保持失败意图和预约，处理进程崩溃后的路由快照/恢复门禁；组件 destructor 的 best effort 不替代这些义务。

## 验证与候选

- `test-pecm30-speech-route.py` 3项通过，含12组直接编译生产 C 的 ASan/UBSan 测试。
- fixture 的89个 matrix 名字从当前真实内核九组 mixer 数组提取；codec 路径及最低增益另与当前 MT6359 和原已用耳机 helper 对照。
- 测试使用真实 libasound config/id/value 类型及比较函数；HW 控制枚举、锁、读写与授权为明确 fixture。运行于 bubblewrap 私有 `/dev`/网络 namespace，没有声卡供打开，不把它当作真实 ALSA kernel/control 或目标硬件验证。
- 覆盖四 profile/快照恢复、24种首次写入前失败、部分写入/失代、动作授权、外部改值/失锁、恢复失败、紧急静音、部分解静音故障、单调期限及线程/生命周期。
- MM 5项回归通过，含原93组 IMS、32组 private-D-Bus，以及既有 speech 组合边界；PCM/prepare/transport/42组内核 speech port/生命周期/guard/预约/session/bus 和 NV 只读门禁回归通过。
- route 库和含新组件的 MM 插件 ARM64 Werror 通过，无编译警告；插件保留 `libasound.so.2` 依赖，没有未解析的 pecm30 内部符号。Clang 静态分析无诊断。

最终候选（均未安装；v1为早期本地版本）：

| 文件 | SHA256 |
| --- | --- |
| `out/pecm30-speech-route-20261212/candidate-v2/libpecm30-speech-route.a` | `01e6048a717c517f9607496cde8814c22269b0fdf1e0e79bf64592315f3217d3` |
| `out/pecm30-speech-route-20261212/mm-v2/libmm-plugin-pecm30.so` | `a3714e77a1cc134c64584cf1c55559066a6d01fb01db086927eae6bc17021e1b` |

证据：`artifacts/pecm30-speech-route-20261212/`，最终记录为 `final-*.log`、`static-analysis-final.log`、`candidate-validation.log`、`verification.json`。
源 manifest 已逐文件核对（库5项、插件87项）；敏感目录/文件0700/0600。

下一步应实际组合完整 BackendOps 与持久失败收尾，而不是再增加同类孤立 helper。
IMS/APN 成对候选的运行验证仍需新的明确维护授权，沿已有两阶段流程，不热换当前故障会话，也不追加业务测试。
完整 IMS/VoLTE/VoNR 目标继续，未标记成功。
