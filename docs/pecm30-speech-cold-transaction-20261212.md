# PECM30 IMS 隔离安装与语音空闲通道（2026-12-12）

> **已作废：禁止使用 `release-v1/payload-v3` 启动或部署。** 旧包内的 radio 脚本仅接受 12 个安装路径，而候选清单有 50 个，`verify_bundle()` 在启动前必然拒绝。下文为历史文件事务测试，不是可启动证明。新被动包、开发包与两阶段控制器见[后续记录](pecm30-speech-terminal-mm-20261212.md)。

## 当前边界

本地有两个不同产物：`release-v1` 是 **被动** 的文件安装候选，`mm-idle-v1` 是新增空闲握手的 **开发** 插件。后者没有替换前者的任何 pin。两者都未在手机部署，不能据此认为 IMS 注册或 NR 短信、VoLTE、VoNR 可用。

同日 `readonly-target-v2.json` 核对了固定序列号、旧 boot `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`、现用软件和进程。实际 bundle 仍为 `0b318f32…`，不是已安装保护底座的版本；系统 audio GID 为 995。原 jack helper、WP ALSA monitor、WP 主配置及 MM unit 的哈希已固定。目标没有 `pecm30-audio.conf` 与 `/run/pecm30-audio`，不能假定新 helper 所需的锁会自动存在。此次快照未读原 NV/COW，也未复测块只读位。

保留 `backups/pecm30-nv-current-20261211T123730Z/` 中的 176 MiB 当前备份，不视为已证明的实验前备份。未修改手机、重启、发 AT、测试短信/通话/联网、打开声卡、切换 USB 角色、修改原分区或活动 COW。不能热换旧 faulted 会话、删租约或用旧窗口执行新操作。

## 被动包和隔离安装器

所有路径相对于 `out/pecm30-speech-cold-20261212/`：

| 产物 | SHA256 |
| --- | --- |
| `boot-v4/masked.img` | `ceb8b44875a320f2e2a205a00a0cb67896391eee336714444e362fc1656d6205` |
| `boot-v4/normal.img` | `202aeb2ecf898ff9b2068107a23584b2b050649ccce4b563738c5ebac6d6a4de` |
| `payload-v3/speech-payload.json` | `ba81267e72319d5022ffcad2b01bc8f054a08438fe24915644369d2be2286f24` |
| `release-v1/release.json` | `7796352c5cedfb5c4b43feb5538c1fd5a9bd4d50cdd97074b8eff1da8a3d0226` |

两镜像仍为先前的 #304（含已有电源域重编），没有启动验证。仅隔离版额外屏蔽 `user@.service`，防止登录带起用户态音频。schema v2 增加同版 tmpfiles 规则，运行时目录 `/run/pecm30-audio` 为 0750 root:audio，`route.lock` 为 0640 root:audio；MM 插件维持 0600。公共持久锁先发布，tmpfiles 配置最后装、回退最先撤。隔离安装不手工创建易失节点，正常启动需由 systemd-tmpfiles 创建。工厂 disabled、`speech_port=0`，不授予额外权限。

仅离线验证，不读取任何设备：

```sh
base=out/pecm30-speech-cold-20261212
python3 -IB "$base/release-v1/pecm30-speech-cold-release.py" \
  --verify "$base/release-v1" \
  --expect-release-sha256 7796352c5cedfb5c4b43feb5538c1fd5a9bd4d50cdd97074b8eff1da8a3d0226
```

`payload` 本身仍为 `deployment_eligible=false`，不带安装器。外层 `scripts/pecm30-speech-cold-release.py` 仅实现隔离文件阶段，不发起物理停机或复位。默认 CLI 不执行操作。模板固定 `approved=false`，授权必须是单独私有文件，明确绑定新 release、源 boot、双镜像及范围；不接受旧 APN 授权。另需同一窗口的 source-attempt、物理释放与一次交接证据，无 failure 或第二次交接记录。文件阶段绑定唯一隔离 boot，不因新 boot 自动续跑。

1. `InactiveSpeechGuard.scope()` 核对固定序列号、全新 boot、#304 完整版本、六项 mask、实际 systemd 状态、用户管理器模板、进程和 ALSA fd、无旧 provider/租约和无蜂窝自动连接。仅 stat ALSA，不打开声卡；没有用户总线不能单独证明媒体停止。
2. 首次进入授权的隔离文件阶段才可调用受固定哈希约束的原保护函数。仅以只读 fd 核对五分区，必要时将内核块只读位设为 1，绝无置 0；随后独立检查设备身份、大小、标签、挂载、RO 和完整哈希。日常 guard 仅复查、绝不修复。RO 丢失、失代、缺任一证明即停止；不在失去保护后自动回滚。该位本身不跨重启，不能把 Linux 保护说成 Android 也已受保护。
3. 在同一 `deployment.lock` 内从已完成的 v24 head 进入 `NvFloorTransaction`，只换启动保护与 pins；再直接安装 speech MM、同版共享 APN worker、MD 和媒体资产，不经过中间 APN 插件。回退只能回到受保护的 v24。原底座 journal 及新 speech head 分开，避免把 APN 控制器当作 speech 安装器。
4. `ColdSpeechTransaction` 预先同步私有计划、种子及标记；交换保留原 inode，新增项不覆盖，按两端 inode、内容和权限判定恢复位置。终态包括新建目录，不能只看文件；已完成的安装或者回退若目录错位则拒绝自动修补。未知文件、未封存准备目录或锁冲突不清除、不接管。仅模拟进程退出，不声称模拟了存储断电。

## 独立开发插件：先消费 Alive，通话才复制参数

`mm-idle-v1/libmm-plugin-pecm30.so`：`3f905d519d1d4e67619189265f82e365087794d1258cc801d38a4bb792311c6f`。`source-manifest.json`：`63c376cb856ad026a32e949bd3124a246d5030d8cf085e94009515daceaf756d`。

原通话准备会在 CLAIM 后立刻复制参数，使内核 `speech_call_release_ready()` 因参数仍有效或游标非零拒绝空闲 RELEASE。新 `pecm30_speech_prepare_claim_idle()` 同样先校验固定参数源、监听 Alive、初始化共享区、回复 ACK，等实际发布再 CLAIM，但不做参数复制。读回必须为 managed idle、无 pending、两个区 flags=19、写游标及通话/事务 ID 为 0；不能把仅入队的 ACK 当作完成。

`pecm30_speech_platform_begin_idle_claim()` 是显式异步入口，返回 true 仅表示调度。后端先写通道意图，完成后复核物理身份和内核，再写 `channel-idle`；不创建 PCM、用户会话、预约或路由，不发 ON，不把握手标为音频就绪。随后可直接正常退役，或由首次显式 Setup 沿原 refresh 路径复制参数。重复、过期、失代、游标改变、迟到回调不产生第二个 owner。平台尚未自动调用该入口；不能仅把 `speech_port` 改为 1。

## 验证与缺口

证据在 `artifacts/pecm30-speech-cold-transaction-20261212/`，以 `verification.json` 中对应源码和最终日志为准。

- 文件测试 14 项（12 项常规 + 55 个正向、54 个反向边界各一项），真实命名空间、文件系统交换、进程退出、tmpfiles 重放。另 7 项 release 测试覆盖跨阶段连续五次退出、旧插件和 worker 恢复、模板拒绝、来源证明、限一次保护和失去 RO 后停止。
- guard 11 项，含真实 systemd-debug-generator 模板 mask。硬件、NV 元数据/ioctl、服务状态、物理交接由替身提供；不把测试授权或来源证明用于实际设备。
- 实际 GIO/transport/prepare 的 8 组场景含空闲握手与零 ID 释放；后端 13 组含未通话退役、首次使用复用、超时、失代和迟到完成。使用合成 socket、ioctl 或组件替身，无真实音频或通信业务。
- 启动、验包、旧 APN 冷包和维护、NV 保护、speech port、媒体、平台、MM、IMS 核心和私有 D-Bus 回归通过。ARM64 编译不等于设备加载。

仍需把物理来源和第二次交接绑定到新 release，验证真实隔离启动与正常启动；把语音接管时限和统一 opt-in、正常退出与最终退役、路由和采样率协商接入同一版本。IMS 原生 APN 准备与注册尚未获实机证明，新窗口无授权，目标继续。禁止以此执行短信、通话或联网测试。
