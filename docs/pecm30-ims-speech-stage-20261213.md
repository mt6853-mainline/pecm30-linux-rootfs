# PECM30 IMS：语音冷包与继承权限（2026-12-13）

接 [语音冷启动](pecm30-ims-tty-20261213.md)。**仅使用 `out/pecm30-ims-speech-stage-20261213/stage-v3` 做后续离线复核。** `stage-v1`、`stage-v2` 是未修复继承集的中间产物。没有上传或安装候选，没有改手机系统服务配置。以下不是实际 IMS 注册或通话结果。

## 现场发现与修正

手机原 MM 和其余四个线程实测 `CapInh=0x200000`，而 MUX 的 `CapInh=0`。`pecm30-speech-platform.c:193` 校验所有继承位必须为 0；即使给 MM 的许可、有效和边界集合恰好含必要五项，也会被这一条件拒绝。此问题发生在启用语音的路径，不能用于解释旧版未注册。

在同一台 #304 上用瞬时只读 `cat /proc/self/status` 复现，不启动第二个 MM。沿用原有两项权限和 NoNewPrivileges，分别加入 ProtectSystem、ProtectHome 或 PrivateTmp，继承仍为零；单独加入 MM 的 `RestrictAddressFamilies=AF_NETLINK AF_UNIX AF_QIPCRTR` 即出现上述继承位。完整限制下连续两次经 `setpriv --inh-caps=-all` 后，继承与 ambient 均为 0，E/P/B 仍为 `0x201000`。这是当前设备上的对照结果，不推断其它版本的 systemd 行为。

保留地址族和其他限制。语音版复用原 `40-pecm30-ims-stop.conf`，保留停止命令和 150 秒超时，在同一文件里固定五项权限并重设启动命令为 `setpriv --inh-caps=-all -- /usr/bin/ModemManager`。无需另加 60 号配置。手机隔离用户命名空间（虚拟 root 映射非特权 UID 1000，无真实设备、网络、系统总线或 `/sys/module`）复现五项权限：I 从 `0x200000` 变为 0，A=0，E/P/B=`0x2210c0`，NNP=1。只执行权限取样，不运行真实 MM。主机 `systemd-analyze verify` 解析原始单元与候选配置，验证启动和停止命令、权限集合。真机正在运行的 MM 仍是原配置。

## 文件与启动核验

`scripts/build-pecm30-ims-speech-stage.py` 固定第 19 版 29 项输入、语音 overlay、#305 两镜像和内核。来源仍为实机 LHIF-v1，不需要先安装被动包。`/usr/bin/ModemManager`、`/usr/bin/setpriv`、原服务单元哈希已在手机和本地 ARM64 rootfs 逐个比对；事务和正常检查复核这三项，不交换它们。

- 35 项私有包。delta `85f3c9887310d21eca19af6d15046490197fc18ee789ab4581009581a48c680c`，bundle `2058ed51ddcde348c9bb184542b12cc65bd2b08be6feabbe4a2f187b32c34842`。构建记录和私有验证结果在 `artifacts/pecm30-ims-speech-stage-20261213/`。
- `loader → runtime → plugin → pins → speech → service → bundle`，随后发布头；反向先撤头。只允许单一语音版本，保留原 74 项清单、锁、启动代次、独立 MD 断电、无旧 DMA/loader、旧意图存档、五块 NV 只读与哈希、全部服务屏蔽等检查。交换时逐次检查语音、媒体和路由目录的属组、模式、未知标记与锁；阻塞或遗留记录均不清理。服务文件 0644，其他六项 0600。仅支持同一隔离启动中的反向文件回退，不是正常启动后热回滚。
- 独立 `pecm30-ims-speech-check.py` 不会安装文件、发 AT、启动 IMS 或打开音频设备。复核已发布安装、回退原件、#305、MM/MUX 权限隔离、插件映射、已驻网无普通数据、MDOTA、NV、EREG、同一次 TTY 交还与实际 MM 锁/fd、冷启动语音 `claimed-idle`、音量参数 0、48 kHz、未尝试通话。两次采样之间复核安装。单独的 `claimed-idle` 不代表已注册、已协商音频或可通话。

## 复现

```sh
stage=out/pecm30-ims-speech-stage-20261213/stage-v3
python3 -IB scripts/build-pecm30-ims-speech-stage.py --verify-only "$stage"
python3 -IB scripts/test-pecm30-ims-park-isolated.py --speech-stage -v
python3 -IB scripts/test-pecm30-ims-park-isolated.py --withdraw
python3 -IB scripts/test-pecm30-ims-park-isolated.py --earlybind
python3 -IB scripts/test-pecm30-ims-normal-check.py
```

新版 20 项通过。在沙箱中用真实音频组映射、`renameat2`、文件锁和子进程强制退出，检查七个文件与头的安装和回退共 16 处中断，逐次恢复并核验原件。原 `verify_bundle`、`verify_pack` 在交换前后及回退后通过。还覆盖额外配置、依赖被替换、媒体忙、未完成意图、错误权限、错误语音状态、过期证明。两版旧安装各 15 项通过（各跳过 5 项语音专用用例），原只读检查 11 项通过。MM 冷语音状态正例基于原状态加受控字段，非真机正例；当前 #304 实机按预期被内核检查拒绝。

## 仍需验证

目标仍是 #304、74 项原文件、三份故障意图、DMA 代次 2，未注册。原五块 NV 及 12 月 11 日现状备份复核通过；没有合并 COW、切 USB 角色、强停 DMA、重启、发短信、拨号或做联网测试。当前缺少独立冷关停证明，不复用旧授权或对在运行的旧版本执行 `run=0`。下一步是验证冷语音实际插件与初始占用、退役及通话生命周期之间的交接。现有助手只支持初次空闲，不可把通话中状态当成初始空闲继续放行。
