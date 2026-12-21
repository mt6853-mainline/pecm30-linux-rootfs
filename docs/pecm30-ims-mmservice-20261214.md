# PECM30 IMS：非测试版守护进程与 VoPS 插件的冷安装候选（2026-12-14）

接 [音频状态复核](pecm30-ims-incall-20261214.md) 和 [VoPS 时序](pecm30-ims-vops-order-20261214.md)。目标手机仍运行系统包 `modemmanager 1.24.2-2`，PID 4594，正式插件 `dda778bd`。没有更换服务、重启、刷写、启用数据、注册 IMS、拨号、发短信或打开声卡。

## 运行边界

`/usr/bin/ModemManager` 由 pacman 管理，且原关停、网络助手要求 `/proc/<pid>/exe` 对外仍显示这一绝对路径。新候选不覆盖包管理文件。正式的非测试版可执行文件预存在 `/var/lib/pecm30-mm-incall-bab35d4c/ModemManager`，`BindReadOnlyPaths` 仅把它映射进 MM 单元。保持已有 `setpriv`、能力上限和正常 `ExecStop`。`ExecStartPre` 核实同一 inode、二进制、插件与 `libmm-glib` 目标及摘要。冷安装、正常检查仍验证宿主包管理文件；检查运行时还要求进程实际映射候选 inode 与摘要，不能仅凭路径放行。系统升级时应先核对绑定和依赖，不应长期遮盖更新的 MM。

`scripts/tests/pecm30-mm-incall-sandbox.py` 在手机 bwrap 中分别装载系统组合、新 MM 配原插件、新 MM 配新插件。三组通过私有总线所有者、真实插件映射、无 modem 对象及正常退出检查，未使用测试版或 `--test-enable`。临时 systemd 单元使用独立网络、设备、总线及挂载，清空能力。宿主侧看到候选进程的 exe 路径仍为 `/usr/bin/ModemManager`，inode 为私有候选而非系统文件。首次限制到 AF_UNIX 时接口枚举失败；加入 AF_NETLINK 后通过。另以临时单元运行从候选服务提取的预检命令：旧 MM 配新插件、新 MM 配旧插件均返回 1，正确组合返回 0。不是正式单元启动证明。

## 文件与回退

`python3 -IB scripts/build-pecm30-ims-mmservice.py --verify-only` 复核 `out/pecm30-ims-mmservice-20261214/stage-v1`，delta `5c310f3305b107e9e0972e7874b9f571784f0ed7207f9e777ce10dd7da6b76a9`。手机 `/var/lib/pecm30-ims-speech-5c310f33` 仅预存。与 `10198453` 同以 `dda778bd` 为前代，二选一，不可串行安装。候选依次交换插件、服务、bundle，要求 `[3,true]` 以及发布回执。守护进程由单元引用，不属于三个交换目标；回退服务后不再引用它。不要把回放专用 `.guest` 用到正式系统。

实机只读核对 74 项前代文件、真实祖先回执及三项回退件、五块 NV 只读和全量哈希。当前启动和系统 MM 均被新发布验证器拒绝，符合预期。`scripts/tests/pecm30-mmservice-replay.py` 在手机独立 tmpfs 中使用 74 项复制件与模拟祖先 inode 和物理隔离条件，在每次交换后中断子进程，分别检查 `[1,false]`、`[2,false]`、`[3,false]`，恢复发布并回退，副本 74 项 inode 与摘要全部复原。未以模拟结果代替正式冷安装或真实运营商验证。

私有证据 `artifacts/pecm30-ims-mmservice-20261214/`。下一轮需要新鲜、绑定当前 boot 的正常退役和两次隔离交接；不能重放以前的关停脚本。安装后应复核实际 MM 映射与所有权、四项只读检查和未注册状态，不自动发起注册。
