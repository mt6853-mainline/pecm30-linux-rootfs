# PECM30 语音通道正常终止原语（2026-12-12）

## 结论

本轮补齐内核与 GIO transport 的显式正常终止入口，全部工作在本地完成，候选未部署。
它修复的是“成功 OFF/RESET 后关闭 speech fd 仍无条件触发 `EOWNERDEAD`”这一生命周期缺口，
不是 IMS 注册成功，也不是完整 VoiceCall/VoLTE/VoNR 后端。

未连接手机、发 AT、发声、发送短信、拨号、建立蜂窝连接、重启、卸载模块或修改权限。
未访问或修改原五个 NV 分区及活动 COW，未更新或回写备份。
最近一次实机只读预检仍见 v24/faulted、IMS 未注册；本轮没有新的实机状态证明。
原 APN 冷包、维护窗口、新授权门禁及固定哈希不变。

## 实现与证明边界

- UAPI 保持原 64 字节 ABI，新增 `PECM30_SPEECH_CALL_RELEASE`（`P/0x5b`）与 `RELEASED` 回执位；旧内核不支持时返回错误，用户态不降级为普通关闭成功。
- 仍要求 `CAP_SYS_RAWIO`、唯一 fd owner、原 epoch/resource generation 与当前 call/transaction 完整匹配。
- 接受条件：managed 且未受 legacy 操作污染，处于 IDLE，无参数准备、voice-started、pending 控制、软件 TX/RX 或 SHM 操作义务；实际 q0 TX/RX ring 均已消费。
- 有过语音 ON 或参数复制时，必须先通过既有匹配 OFF ACK/取消启动及 RESET 路径；RELEASE 不替调用者发送 OFF、确认 MD ACK 或修复现场。
- 接受前只读复核 USIP/CCCI 布局、AP/MD busy 位和六个已归零的 CCCI 索引，并再次核对队列、物理身份和代际。不会在 RELEASE 中清索引、格式化或写共享内存。
- 内核在原 `at_tx_lock` 与 IRQ 状态锁边界原子终止 owner；关闭 fd 不再把这个已显式终止的 owner 当作异常死亡，也不取消或丢弃队列。
- fd 关闭前仍保留独占槽位；本次加载的 speech 通道终止后禁止重开。不会清 ready/attempted、复位 call ID、伪装新 epoch 或把旧内存当作新初始化。
- 正常多次通话仍使用同一个长寿命 fd 的 OFF→RESET→下一次参数准备流程；不要求每次通话后执行终止或重启。RELEASE 是 owner 退役原语，不是每次挂断的替代品。
- 阻塞 reader 的等待条件包含终止位，终止不等待 reader 持有的 read mutex；唤醒后返回 `ESHUTDOWN`，避免停机相互等待。
- 丢失回执、复制期间失代、错误/迟到 ACK、终止后再次收到 speech 包均保留故障，不洗错或重用。原来的未显式终止/legacy/部分启动关闭策略不放宽。

用户态只接受完整、匹配的终止回执，随后移除 receiver、拒绝继续 send/ioctl。
普通 `close()` 不自动调用 RELEASE；没有回执仍保留 uncertain，关闭 fd 失败也不被终止回执掩盖。
内核因短暂忙碌拒绝时，只有再次查询到相同 IDLE managed owner、相同事务及有效物理 provider 才允许调用者稍后重试；不自动重发，不把 busy 误认作 quiet。

**终止回执不是 PCM、UCM 路由、功放或整机 MD 资源释放证明。**
它只是该 speech 通道的终止事实；后续迟到包仍会让内核报错，不提供永久物理静默保证。
PCM 双向停止、静音路由收尾、媒体让卡与预约释放还必须由完整后端真实执行和验证。
MM 的 `native_speech_backend_installed`、`voice_audio_implemented`、`native_speech_normal_channel_release_supported` 仍为 false。
prepare 的高层正常收尾也仍为 false，只单独报告 transport 终止原语已存在。

## 本地验证

- `test-pecm30-speech-port.py`：8项 Python 测试，包含42组真实内核函数/生产 include 提取后的 ASan/UBSan 测试，不是仅用布尔模型模拟释放。
- 覆盖完整 ON/ACK/OFF/ACK/RESET/RELEASE、取消未发布 ON、全部非 IDLE phase、软件义务、硬件 ring 未消费、六索引未归零、布局损坏、权限与代际、实际读取中的状态变化、回执丢失、迟到包、阻塞 reader 及排空后重试。
- `test-pecm30-speech-transport.py`：26组真实 GIO、sequenced-packet fd 与明确 ioctl fixture；覆盖回执字段、物理 provider 变化、未完 enqueue、旧内核、关闭失败和 busy 后新鲜证据。
- 原 call 6项、prepare（6组参数池＋7组准备流程）、生命周期/PCM/媒体 guard/预约/session/bus 及 MM bridge 回归通过。
- MM 回归包括93组原生 IMS、32组 private-D-Bus 及现有 speech 接入/停机/接口测试，未把原语变成已安装后端。
- NV 启动只读门禁10项、APN成对冷包24项、维护23项回归通过，均为本地 fixture，不访问手机。
- ARM64 模块按 #303 的 `7.3.0-00055-g3eb8974ab7f6-dirty` 构建，保留 `pecm30-md-resource-owner` 依赖；transport/prepare/MM 按既有 Werror 配置编译。模块 W=1 和用户态构建均无编译警告；transport Clang 静态分析无诊断。

证据在 `artifacts/pecm30-speech-terminal-release-20261212/`。
以 `final-*.log`、`transport-v2-static-analysis.log` 和 `final-verification.json` 为最终记录；保留的早期失败/旧版本日志不是最终验收依据。
各候选 source manifest 已逐文件核对，目录/敏感证据为0700/0600。

## 未部署候选

| 文件（相对于 `out/pecm30-speech-terminal-release-20261212/`） | SHA256 |
| --- | --- |
| `module-v1/pecm30-md-loader.ko` | `fd4b6b27bdea98a1b3aea6442e3aaf06098feb346fe93a63204d7a829b50a360` |
| `transport-v2/libpecm30-speech-transport.a` | `f1a3b513666c415e8568559d6f9a2f6a30874f858eb9a1f311d87b502d81130e` |
| `prepare-v2/libpecm30-speech-prepare.a` | `2da75b0f7661af66f97e682bef77bdf3eaac6c812030f1c3e0e68095a0d11962` |
| `mm-v2/libmm-plugin-pecm30.so` | `478e9a1b21dd941a681ecb5643c2eb8388b71dd08175dea77305363f41b36562` |

`transport-v1/mm-v1` 是较早的本地构建，不作为最终用户态候选。模块代码未随其后 busy 回执改动变化，模块 v1 仍有效。
这些文件不组成已授权、可直接热换的完整发布包；旧手机会话没有 `/dev/ccci_aud`/Hostless_Speech 或相应权限，不得拿它们现场试音频。

## 后续缺口

1. 静音的独立 VoiceCall 路由及控制身份/路由收尾验证，不修改已可用 HiFi 默认媒体音量。
2. 将会话认证、标准让卡、媒体 EX 排空、双向 PCM、MD ON/OFF/RESET 和终止原语组合成真正的 `Pecm30SpeechBackendOps`，区分每次挂断与最终 owner 退役。
3. IMS/APN 成对候选仍需新的明确维护授权后，按已有两阶段流程冷部署并仅做初始化/注册诊断；不自行追加短信、拨号或普通数据测试。

完整目标继续，未标记成功。
