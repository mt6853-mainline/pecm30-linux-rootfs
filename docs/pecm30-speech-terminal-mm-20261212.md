# PECM30 IMS 语音终态与两阶段维护（2026-12-12）

> 本文的 `fixed-profile-cold-idle` 和固定 16 kHz 仅为历史调试配置。新自动认领策略及 48 kHz 依据见[原机非蓝牙通话时钟](pecm30-speech-rate-20261212.md)。被动包仍不启用语音。

> 版本更新：本文 `release-v3` 保留为历史对照。包含注册读回和终态时序修正的被动候选为 [release-v4](pecm30-ims-registration-window-20261212.md)，不同 release 不能共用授权。

## 结论

`release-v3` 是唯一纳入本轮两阶段控制器的被动候选，未部署、未预检手机，也没有新授权。旧实机证据是 #303、v24、boot `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0` 的故障会话，不能推断仍在线或已完成关停。新 #304 仍未启动。IMS 注册、NR 短信、VoLTE、VoNR 均不能据本轮离线测试判定可用。

固定机器 `PECM30TEST000001`，不按 VID/PID 或设备数量选择。已复核 `backups/pecm30-nv-current-20261211T123730Z/` 的 SHA256SUMS 及归档 `handoff.json`：nvram、nvdata 各 64 MiB，nvcfg 32 MiB，protect1、protect2 各 8 MiB，内容哈希及大小全部匹配。该副本是 12 月 11 日当时的备份，不能称为实验前或出厂原件；此核验也不能替代现机 RO 读回。

本轮没有连接手机、操作旧租约、发送 AT、切换 USB、刷分区、重启、测试音频/短信/通话/联网，未访问设备原 NV 或活动 COW。原分区只读，不写身份、校准或 NV，不合并 COW。旧 APN 维护预检和授权不能转用到本包。

## 修正的两个阻断

1. **启动前校验。** `release-v1/payload-v3` 的 `installed_files` 有 50 个路径，但原 radio 脚本将 `INSTALLED_NAMES` 固定为 12 个。旧包的外围验包可通过，真正 `verify_bundle()` 却失败。新构建器只对哈希固定的原脚本替换该元组，按实际资产生成精确清单，重新计算脚本和 bundle 哈希，验证时独立重建。没有禁用路径、哈希、模块 vermagic 或依赖检查。私有根内运行真实脚本，替代内核 release，使用实际文件和 `modinfo`；复现旧包拒绝，新被动 50、开发 51 个路径通过。
2. **通道退役。** 内核 `CALL_RELEASE` 成功后立即把 `speech_released` 置 Y，原平台后验仍要求 N。现在仅在已请求退役且 ioctl 成功返回后接受并要求 Y；其他阶段仍要求 N。还需核对原 provider、epoch、generation、NV、receipt 与 close 结果，最后才清 journal。缺少翻转或状态不确定则保留意图，不重发 RELEASE。

## MM 与语音生命周期

默认 disabled 和旧 `fixed-profile-bringup` 不主动握手。显式 `fixed-profile-cold-idle` 绑定后持有独立启动保护，完成 Alive/ACK、双共享区初始化、CLAIM 及 `channel-idle` 核验才允许后续 Setup；不会在握手时复制音频参数、开 PCM 或下发音频 ON。异步失败仍阻止启动，不能单凭静态平台状态认定成功。

普通 IMS Stop、Recover 和普通 disable 不执行不可逆退役。`PrepareShutdown` 才设置永久启动禁止，在语音清理和 IMS 停止均成功且仍持有操作锁时执行最终退役。并发等待者共享同一结果；二次成功请求只复查，不重发释放。speech 候选生成的 ExecStop helper 同时检查关停回复和最终 `GetStatus`，仅接受精确被动或已退役、无 pending、音频未就绪、禁止重开；尝试过音频还须可证实通话静默。没有修改原非 speech helper。

当前只实现正常终态退出，不代表故障会话的语音硬件退役或全部关停路径已覆盖。`native_speech_maintenance_retire_wired=false`，`native_speech_shutdown_coverage_complete=false`。开发版仍为固定 16 kHz、听筒、volume 0，不是实机协商后的路由和采样率。

## 固定产物

ARM64 目录 `out/pecm30-speech-terminal-mm-20261212/mm-v1/`，其余相对于 `out/pecm30-speech-cold-20261212/`。

| 文件 | SHA256 |
| --- | --- |
| `mm-v1/libmm-plugin-pecm30.so` | `0e0bc121f38383bd47841e61a9f3d05ac4a89a19c0cdf47500a5022595b72fe4` |
| `mm-v1/pecm30-ims-shutdown.py` | `30e46e1fac8faeb1fd5f67495d94b90b916036eea3e26744f3e543e7b743ce5e` |
| `mm-v1/source-manifest.json` | `9c9bca7b40888aff2bee6f9b8f90f82bfea0b649591a6e57fc1d8071b46ca6e9` |
| `payload-v4/speech-payload.json` | `7f7016f07c5188c26a958b7b2bc89417978da65babf8d715d721007310e33ff3` |
| `payload-v5/speech-payload.json` | `54dd2ea367cced51ea0b4357fe496c2279255df85963584cf6f3dc140b06df5b` |
| `release-v2/release.json` | `76a16d0682cd4951e469ed76eec4b96a16641637d4d2466e36aaba3a4d7fd6e7` |
| `release-v3/release.json` | `11827db35538eb17b53dd1c591fcec5ccaf05427683a7e409f40adbcf1e681a4` |
| `payload-v4/candidate/bundle/bundle.json` | `9bcf3ff8fd9e011887aa50548fb83522d632d2aeba7738b59c8c0d9b72a78727` |

`payload-v4` 被动 150 项，`speech_port=0`，无额外 MM 权限；`payload-v5` 151 项，必须显式 `--cold-idle` 才可构建或验证，匹配专用 drop-in 和 `speech_port=1`。两包均为 schema v3、`deployment_eligible=false`。`release-v2` 只是过渡文件安装器，不含物理控制器。`release-v3` 固定 `payload-v4` 和已有 #304 `boot-v4` 正常/隔离镜像，不接受 v5，没有重新编译内核。

仅离线验包，不执行交接：

```sh
base=out/pecm30-speech-cold-20261212/release-v3
python3 -IB "$base/pecm30-speech-cold-release.py" --verify "$base" \
  --expect-release-sha256 11827db35538eb17b53dd1c591fcec5ccaf05427683a7e409f40adbcf1e681a4
```

## 两阶段交接

- `scripts/pecm30-speech-cold-release.py` 的默认入口不访问硬件。交接预检、执行和文件阶段都需要与当前 release、源 boot、两镜像、被动候选及操作范围匹配的独立新授权和外部哈希。随包模板保持 `approved=false`。只允许 IMS 初始化与注册诊断，不含普通数据、短信、通话、音频或额外启动。
- 源阶段检查固定身份、旧 bundle、三份故障租约、无 calls/bearers、无 APN/普通数据 owner、MD 健康及原五块只读和全哈希。复用固定哈希的正常退出与物理关停实现，指向本包 `payload/prerequisite/apn/handoff.json`。源物理证明沿用原 APN package，窗口和目录则绑定新 release。准备退出不等于 IMS 已静默。
- 隔离文件阶段仍要求源物理释放、无失败、一次性交接和同一隔离 boot。六项 mask、用户管理器、媒体进程/ALSA fd 均须满足约束。只有首次保护步骤可以对只读打开的块设备设置 RO=1 并读回，不会清除 RO；保护丢失后复检拒绝继续。回退保留保护底座。内核 RO 位不保证跨重启或约束 Android。
- 第二次交接前不调用安装或补装函数。在窗口锁和已有 `deployment.lock` 下，核对保护底座 head/journal、`files-boot.json`、speech 计划及 seal、当前 head、applied、无 rollback/restored、全部 inode/元数据、文件和双向 bundle；物理预检后再次校验。不能用旧 APN 安装 head 代替，也不允许回退后启动新候选。
- 每阶段通过预检并重新核对授权与 NV 后才可持久化一次 attempt，再进入物理执行；失败也不自动重试，第二次交接占用后不再安装或回退。物理控制器只负责现有的一次性交接路径，不会从主机自动发出 fastboot 启动命令。当前没有设备侧新窗口结果。

## 离线验证边界

证据 `artifacts/pecm30-speech-terminal-mm-20261212/verification.json`，最终 188 项 Python 用例（不重复计入过渡 v2 的 7 项）。包括 56 个正向和 55 个反向真实进程退出恢复边界及 5 个跨阶段检查点，另有 MM 私有 D-Bus、8 组语音平台联测、共享 APN、IMS 控制/注册逻辑、NV 只读与新维护回归。核对 96 项 MM 候选源文件、AArch64 ELF，未发现未解析的 PECM30 符号。早期失败日志保留，不计入通过清单。

文件、锁和部分 D-Bus/平台代码真实运行；物理交接、基带、NV 设备节点、ioctl 及真实音频边界仍为替身。未验证 #304 能启动、MM 能接管或运营商接受 IMS 注册。下一步如有新的维护许可，先复核源会话是否仍匹配，再以被动版隔离安装和正常启动，先看稳定注册与能力报告，不把 APN 准备成功或命令 OK 视作已注册。
