# 语音冷启动镜像与被动资格包（2026-12-12）

> 历史版本：本页 149 项 schema v1 缺少 `route.lock` 所需的 `pecm30-audio.conf`，隔离镜像也未屏蔽用户管理器。后续的 [schema v2](pecm30-speech-cold-transaction-20261212.md) 也因启动校验失败作废。当前 schema v3 及被动两阶段维护见[最新记录](pecm30-speech-terminal-mm-20261212.md)。

## 本次结果

已实际重编 #304 内核和匹配的 speech MD 模块，生成正常/隔离启动镜像，并将新 MM、同版 APN worker、媒体门禁、派生 ALSA monitor/jack helper、真实 bus helper 与28个参数 blob 组成149项自包含离线资格包。

**这还不是可部署的最终 speech release。** 包的 `deployment_eligible=false`、`speech_installer_included=false`；没有新的安装/回退事务或媒体用户服务停机证明。目标 IMS 仍未证明注册，不能将资格包、编译或模拟器通过当作 VoLTE/VoNR 成功。

本轮没有连接/重启手机、部署、刷分区、切 USB 角色、发 AT/声音/短信/拨号或启用移动数据；没有访问目标原 NV、活动 COW 或备份。最后已知 #303/v24/faulted 是历史观测，不是本轮重新查询到的实时状态。新维护窗口仍未获答复，本轮不复用旧许可。

## 内核与启动布局

旧 #303 Image 没有 `Hostless_Speech`，不能只装用户态或新的 MD 模块。已保留旧 Image，再使用原 `linux/out/second` 配置编译：

```sh
make -C linux O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j8 Image
```

- 新内核：`#304 SMP PREEMPT Sat Dec 12 18:45:52 CST 2026`，release 仍为 `7.3.0-00055-g3eb8974ab7f6-dirty`。
- Image SHA256：`beb69d6e04aa963d67cb9634d8cab6dfa3b04c028efbe0adb7e51d285bb6dfae`；确有 `Hostless_Speech`。
- config 前后字节相同，未修改 linux 源码，原72项工作区修改保留。
- **构建还重新编译了已有 `drivers/pmdomain/mediatek/mtk-pm-domains.c`，不声称新 Image 只包含语音差异。** 新内核尚未启动验证；既有模块 release 相同不等于全部 ABI 已证明，当前未启用 MODVERSIONS。
- 旧/新 Image、config、UTS、autoconf、Module.symvers 快照在 `out/pecm30-speech-cold-20261212/kernel/`；逐个重编源的 SHA 与构建日志见 `artifacts/pecm30-speech-cold-20261212/kernel-qualification.json`。

`scripts/build-pecm30-speech-boot.py` 从 pin 的 radio 启动镜像提取原 ramdisk、DTB 和 LK stage，仅替换 raw ARM64 Image。先检查 Image 魔数、text_offset/flags 与 BSS 不撞 ramdisk，再重算所有追加偏移、Thumb trampoline、stage 地址及 Android boot ID。

原 LK stage 必须先由现有工具链逐字节复现，重定位后仍为344字节；不改 MD release 算法或 LK 分区。完整 header 除 kernel_size、boot ID 和隔离 cmdline 外不得变化；正常 DTB 与原版相同，隔离版只改 `/chosen/bootargs`。ramdisk 始终与原安全版本逐字节一致。

最终镜像在 `out/pecm30-speech-cold-20261212/boot-v3/`：

- `normal.img` SHA256：`202aeb2ecf898ff9b2068107a23584b2b050649ccce4b563738c5ebac6d6a4de`。
- `masked.img` SHA256：`830af35f1a52edf311bbfd194cafae80935803641c47c0d9b974a14a0a608378`。
- 隔离版额外 mask 原四个 radio/MM unit 和 display-manager；**mask display-manager 不能代替用户 WP/PipeWire/jack 确实停机的证明**。
- v1 是失败构建目录；v2 是早期 metadata 版本；后续只引用 v3，没有覆盖旧输出。

匹配新 build tree 的 MD 模块在 `md-module-v1/`，SHA256 为 `61d256722f83f6662eae5cc5634e977ff6c012d8ed214e202c398fcf9044afc1`；保持原 persistent resource-owner 依赖，未加自动 ACK/ON。

## 离线资格包

工具：`scripts/build-pecm30-speech-cold-payload.py`，只允许在专用 `out/` 下使用新目录，不安装或操作设备。

最终产物：`out/pecm30-speech-cold-20261212/payload-v2/`。
外部 manifest SHA256：`fc2eb924698abc7f028c880cc80b8c20b8c0187f8c9132e611907f9f1f349a10`。
v1/v2 的149项文件及 manifest 完全相同，重复构建产生同一身份；没有覆盖 v1。

目录内容：

- `prerequisite/apn/`：原 APN 成对冷包的完整 pin 文件，包含原 NV 保护 floor、旧交接与原事务控制器；未篡改原包或把新 payload 伪装成原 APN package。
- `candidate/bundle/`：保留原保护 floor、resource-owner 及其它原资产；只更新 speech MD、显式 `speech_port=0` runtime、对应 pins 和完整 bundle manifest。
- `candidate/install/`：新平台 MM、与共享 APN 核心一致的 worker、真实 helper、媒体 gate/checker、派生 monitor/jack、29个 pool 文件和 disabled 配置。
- `policy/`：媒体加载片段与尚不安装的 MM capability drop-in。
- `boot/`：#304 正常/隔离镜像及 pin manifest。
- `provenance/`：八份原输入 manifest。MM/MD UAPI、共享控制/USIP header、MM/gate latch/protocol、MM/helper 协议与 worker/catalog 身份另做跨组件复核。

包内 `/etc/pecm30-speech.ini` 为 `schema=1/enabled=false`，与唯一 `speech_port=0` 成对。没有生成启用版，避免安装 disabled 工厂却提前开启 speech 接收口、无人消费 Alive/请求而积压队列。下一步须将显式冷 opt-in、通道所有权和初始化期限一起闭环，不能只手改两个开关。

target mode/user/group 与 runtime 目录规划分开记录；包内文件0600、目录0700。私有 owner0700、公共 root:audio2750/lock0640 是未来安装器的严格约束，**本轮未在手机创建这些目录**。未知 intent/latch/文件必须拒绝，不通过 tmpfiles 删除或接管。

NV floor 在原 prerequisite 中完整保留；`NV_floor_retained_on_rollback=true` 是新 release 不得放松的发布约束，**不是新 speech 回退已实现或执行的证明**。旧 APN 文件事务不能直接当新 payload 的安装器使用。

显式离线验包：

```sh
python3 out/pecm30-speech-cold-20261212/qualification-v1-verifier.py \
  --verify out/pecm30-speech-cold-20261212/payload-v2 \
  --expect-sha256 fc2eb924698abc7f028c880cc80b8c20b8c0187f8c9132e611907f9f1f349a10
```

验包只读包自身，不重新打开工作区原构建候选、不导入包内控制器、不访问 `/dev`、目标 NV 或 SSH；外部 SHA 必须显式给出。逐项检查 SHA/长度/唯一普通文件/模式、精确目录与完整 inventory，拒绝额外空目录、symlink/hardlink、混版资产、未声明策略与 scope 变化。

## 加载与权限证据

新增 `pecm30-speech-media-order.conf` 使用 WP 官方支持的 fragment 数组追加和组件 rule merge：

`support.dbus → support.reserve-device → support.pecm30-speech-media-gate → monitor.alsa`。

ALSA monitor 原 `support.client-context` 与官方 Lua rule 加入的 `support.lua-scripting` 均保留；不是把 gate 当一个晚加载且无依赖的可选组件。gate 缺失则 monitor 的强依赖不满足，不降级为未受保护的目标卡。

使用真实 WpConf 和 hash-pin 的官方0.5.19 `component_rule_match_cb` 测试 merged 配置，验证其它所有组件不变。主机库0.5.21；目标库0.5.19 的 ARM64 gate 已在前轮编译，本轮没有把主机配置测试当作目标运行加载验收。官方源通过7890从 PipeWire/wireplumber 的0.5.19 tag取得，保存在 `out/pecm30-speech-cold-20261212/official-wp/`。

capability drop-in 先 reset `CapabilityBoundingSet`，再精确列出 NET_ADMIN/SYS_ADMIN/RAWIO/SETUID/SETGID，同时清 ambient、设置 NNP；仅放在 policy，不给 passive MM 额外权限。真实 systemd-analyze 语法检查及独立 user/mount/net namespace 内的 root `exec` 均通过：E/P/B=`0x2210c0`、I/A=0、NNP1。后者只是内核 exec 语义验证，不是目标 PID1 单元合并/线程权限或初始 user namespace 的驱动授权验收。

## 验证与剩余项

证据目录：`artifacts/pecm30-speech-cold-20261212/`。

- 新启动测试9项，覆盖 kernel/ramdisk/trampoline/stage/header/boot ID/padding/FDT/布局/pin/输出路径拒绝；两镜像各运行原 LK Unicorn 的4项真实指令模拟，包含成功、已 load MD、SMC 错误路径及所有旧寄存器断言。
- 新 payload 测试16项，覆盖自包含只读验包、跨组件一致性、源/配置 pin、篡改/重新哈希仍不能启用、目录/模式/hardlink/symlink/额外成员拒绝、安装路径穿越在任何包外读取前拒绝、真实配置 merge、capability reset、root exec 与 systemd 语法检查；C fixture 使用 ASan/UBSan，未禁 LSan。
- 旧 masked boot10项、APN冷包24项、speech port42组内核实现、媒体 gate3项（含认证15组/策略12组）、平台工厂7组及原 NV启动保护10项回归通过。
- 未对手机做注册、声音、短信、通话或联网验收；IMS/VoLTE/VoNR 不标记成功。

下一项是与同一 payload 绑定的冷安装/回退事务：在新隔离物理代际中先确认原 NV保护底座，再证明所有媒体用户服务停止、严验/预置新目录和锁、备份权限与文件、原子交换并能处理中断；回退保留原 NV floor，不删除未知 marker。随后才是统一启用策略、维护最终退役与获授权窗口内的部署/注册诊断。运行中采样率/路由协商等缺口仍按平台文档保留，不能以被动资格包替代完整目标。
