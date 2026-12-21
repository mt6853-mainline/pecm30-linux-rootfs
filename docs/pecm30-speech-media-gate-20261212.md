# 语音崩溃后的持久媒体门禁（2026-12-12）

后续已本地补齐运行中 WP 的认证绑定与失效撤销，见[运行中门禁认证](pecm30-speech-media-attestation-20261212.md)。本文候选哈希、计数和“认证未实现”描述保留为前一阶段记录，不能覆盖后续进展；仍未部署或证明 IMS/VoLTE/VoNR 可用。

## 当前结论

已本地实现逐通话持久阻断、接入真实 Speech BackendOps，并生成 WirePlumber 原生模块、派生官方 ALSA monitor 和 jack helper 候选。**尚未部署，不能声称运行中的手机已受到这套门禁保护，也不能声称 IMS/VoLTE/VoNR 已可用。**

本轮没有连接手机、重启、安装、刷分区、切 USB 角色、发送 AT、声音、短信、拨号或联网测试；未访问目标原 NV 分区或活动 COW。最后实机观测仍是维护文档记录的 v24/faulted 现场，不是本轮新观测。

五个原 NV 分区只读约束不变。现有 `backups/pecm30-nv-current-20261211T123730Z/` 是当前五分区完整备份，不是可验证的实验前备份；不回写、不合并 COW。下次接触设备仍须重新验证块只读，不能假定上次 BLKROSET 跨重启有效。

## 修补的缺口

ReserveDevice、进程 fd/control lock 和 `/run/pecm30-audio/route.lock` 会随 MM 退出释放。原 WirePlumber 已运行时可重新取得预约并重建 ALSA device；仅加服务启动 Condition、PID 存活检查或依赖临时锁不能阻止它。

原私有 `intent` 代表整个冷世代的长期 speech channel owner，正常两次通话之间也应保留。不能将“任何私有 intent 存在”作为禁用媒体的条件。

本次另设逐通话的公共 latch：

- `/var/lib/pecm30-speech-media`：root:audio **2750**，SGID 使低 capability 的 root MM 创建文件继承 audio 组，无需 CAP_CHOWN。
- `owner.lock`：预置 root:audio **0640** 的空单链接普通文件；不锁定时表示没有正在提交的 writer，不代表物理语音已停止。
- `blocked` / `blocked.next`：root:audio **0640**，内容仅为 schema 和随机 owner UUID，不公开 SIM、号码或私有路由快照。
- 不修改既有 `/run/pecm30-audio` 的 0750 权限及 HiFi UCM，不引入新的常驻路由 daemon。

## 后端写入和释放顺序

`scripts/pecm30-speech-media-latch.c` 提供真实文件系统 reader/writer；`scripts/pecm30-speech-backend.c` 直接使用它，非只在测试或安装脚本中检查。

1. 显式配置目录 fd、绝对目录路径和 audio gid；复制 fd，验证 root/组/模式/类型/链接数和空锁。已有 marker 或 pending 一律拒绝接管，不自动删除。
2. 取得标准预约与 EX 媒体 guard，检查媒体 FE 空闲，完成私有完整路由快照的持久 checkpoint。
3. 首项 AFE/control 写入前，EX 锁定公共 writer，EXCL 创建 `blocked.next`，fsync 内容，以 RENAME_NOREPLACE 发布 `blocked`，fsync 目录并核对自身 inode/完整字节。
4. 活动边界继续核对目录 fd 与具名路径、锁身份、marker 身份和完整字节。目录被移走/替换也拒绝继续。
5. 仅正常 RESET、双向 PCM stop 和路由恢复均完成后，仍持预约与 guard 时先持久记录 `media-unblock-intent`，再严格移除自己的 marker 并 fsync。
6. 此后才交还预约与 guard。正常 idle 的私有 owner intent 保留，媒体可以恢复；显式 channel retire 仍另行处理。

任一不确定失败不自动移除 marker。析构只关 fd；不把进程死亡、boot 改变、预约重新取得、busy=0 或锁释放当作恢复证明。写入/发布中断保留 pending/marker，清理前的崩溃不会因临时锁消失而自行放行。

清理末尾 unlink 已完成、但目录 fsync 失败属于特殊边界：本进程继续 faulted/持锁；退出后实际是否仍有 marker 由文件系统决定。此时真实 PCM/路由清理已先完成，不能将它描述成“任何 I/O 错误都能永久保留 marker”。私有意图仍保留。

## 配合的媒体端

`scripts/pecm30-wireplumber-media-gate.c` 是正式 WpPlugin 接口的候选，提供同步 `media-allowed` action 和 `changed` signal。每次 action 重新检查安全目录、锁和 marker，不根据缓存放行；缺目录、组解析失败、权限异常、pending、读取错误或 writer 忙都阻断。目录及其父目录的 GFileMonitor 用于主动撤设备/尝试恢复，不是唯一安全检查。

`scripts/build-pecm30-speech-media-gate.py` 核对官方 0.5.19 ALSA monitor 的固定 SHA 后派生，不修改参考原件：

- 只给 PECM30 目标卡加门禁，其他卡保持原行为；缺模块或目标卡缺标准预约时 fail closed。
- 在设备创建、节点创建、设备/节点异步激活完成、延迟 profile 恢复前同步复核；目标卡禁用未纳入门禁的 split PCM 路径。
- 监视世代、父 monitor、设备创建 attempt 和实际对象身份共同隔离迟到回调；旧设备完成回调不能抹掉新设备。
- latch 变化可撤掉已经存在或正在激活的目标设备；清除后仅在自己的 RD 状态为 acquired 时重建，不抢 MM 预约。
- 物理移除清除对应缓存；旧 monitor/旧预约通知不能重建同编号的新卡。
- 派生 jack helper 在原有 guard 和 WP 预约所有者检查内调用同一个只读 checker；源 rootfs 中的现用 helper 未改写。

只读 checker 不依赖 libwireplumber。它不建立 D-Bus/ALSA 连接，也不创建、修改或删除 marker。这里只覆盖配合的媒体策略/helper，**不是内核对所有 raw ALSA 客户端的硬排他**。

## 本地验证与候选

最终证据：`artifacts/pecm30-speech-media-gate-20261212/`，以 `final-*.log`、`regression-*.log`、`candidate-validation.json` 和 `verification.json` 为准。

- 6组实际 C 文件系统测试：重复通话、实际子进程死亡、三处 fsync 失败、已有/不安全 marker、内容/锁篡改及具名目录替换。
- 10组真实 BackendOps 状态机/私有 journal/公共 latch 联测；硬件、session、预约边界仍为明确 fixture。新增四类启动/恢复失败后的析构测试，实际确认公共 writer flock 已释放后 marker 仍阻断且不可接管；不是手机崩溃验收。
- 1组真实 WpPlugin action、启停和真实 GFileMonitor 测试，另验证 checker 的 clear/blocked/参数错误返回码。
- 10组完整派生 Lua monitor 测试，SPA/PipeWire/RD 明确使用 fixture：缺模块、清除后恢复、崩溃后重获预约、迟到激活、旧 monitor、节点回调、延迟 profile 等。
- 路由13、生命周期16、transport26、内核 port42、准备/PCM/guard/预约/session、MM5（含 IMS93 / D-Bus32）、NV10、APN 冷包24和维护23回归通过。
- ASan/UBSan、ARM64 Werror/链接、91项 MM source manifest、直接拷贝源码及模块/可执行文件哈希核验通过；最终静态分析0诊断。
- 实际插件测试宿主 WP 为0.5.21；目标0.5.19 sysroot完成交叉编译。未连接 PipeWire daemon、真实声卡或手机；无声卡/网络 namespace 中运行，D-Bus 临时 socket 使用私有 tmpfs，资料保存在 out/artifacts。

最终媒体候选：`out/pecm30-speech-media-gate-20261212/candidate-v4/`。

- WP 模块 SHA256：`0dee72c1cf92559ae72d5e1ec4a12db9bc65ae23c822db79de2235ca09ce69f3`。
- 只读 checker SHA256：`95dd11372b52f3c2a1f953aff49038fdafdda36e9f501e1f3440f7b551cf0506`。
- 成对源码、派生 monitor/helper 和仅创建目录/空锁的 tmpfiles 候选均有 manifest；没有安装动作和自动清除 marker 的规则。

MM 候选：`out/pecm30-speech-media-gate-20261212/mm-v2/libmm-plugin-pecm30.so`。
SHA256：`81544dc47e6d0d7b71bb5b44c7836418c84c45814cdcaa5aa827639783e985e2`。
无未解析 pecm30 符号，保留 libasound 依赖；仍默认不实例化/绑定后端。

## 仍须完成，不能跳过

1. **运行中门禁的认证证明**：不能只看磁盘已有新文件。须经原预约的认证 user bus，确认实际 WP 服务 MainPID/unique owner、当前 monitor policy 和实际 ALSA card index 均已绑定门禁；旧未打补丁 WP 必须使语音启动失败。当前尚未实现，不能部署并启用后端。
2. **一致冷包**：模块须先于派生 monitor 加载；checker/helper、公共目录预置、MM 插件和既有 NV 保护/APN worker 必须整体验包。当前仅独立候选，`cold_package_integrated=false`，旧 APN 冷包并不包含这些新语音候选。
3. 正式 MM 实例化、协商参数/输出策略、维护最终退役及未知 marker 的物理代际恢复流程。不得用 PID 消失或删文件代替真实恢复证明。
4. IMS APN 新版的两阶段窗口仍未执行；不能复用已用完的旧许可或把 goal 自动续作视为新窗口授权。注册、VoLTE/VoNR 音频与业务验收仍未证明。
