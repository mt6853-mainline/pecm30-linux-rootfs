# PECM30 IMS / 普通数据共享 APN 准备（2026-12-12）

本页保留共享 owner 实现阶段记录；后续冷包和保留 NV 保护的回退见
[成对冷包续作](pecm30-ims-apn-cold-20261212.md)，仍未部署或验证 IMS 注册。

## 结论与边界

补齐了前一阶段阻塞发布的普通数据清表问题，但没有部署、注册成功或业务验收。
这是本地实现与主机替身验证，不代表 IMS、VoLTE 或 VoNR 已可用。

本轮没有连接手机、发送 AT、重启、切换 USB 角色或启用蜂窝数据，未发短信/拨号/出声。
原 NV 分区与活动 COW 均未操作；当前备份仍是
`backups/pecm30-nv-current-20261211T123730Z/`，不是实验前备份。
运行现场只引用 12 月 11 日最后只读记录：v24 / faulted；没有声称本轮重新验证了现场或块只读。
旧会话不得热换、删租约或盲目恢复；此前维护窗口授权不视为新增重启授权。

## 连接流程

`build-pecm30-ims-core.py` 在生成的原生数据 bearer 中接入维护源码
`mm-bearer-apn-pecm30.inc`，不直接修改旧候选或部署目录。

1. 先保存自身连接任务，调用现有 MM 进程内共享 APN owner，准备 DEFAULT / `cmnet`。
2. 使用同一原厂 DLCI1，执行四步具名更新；保留 IMS profile，不发送无参数 `EAPNSET`。
3. 完整接受解锁并删除自身 APN 意图后，返回此次准备最初绑定的物理身份。
4. C 再核对当前身份，才初始化数据端口并启动 `--execute` worker。
5. 私有管道首先发送 `APN_READY\tcmnet\t1\t<canonical-base64-binding>`。
6. worker 独立核对回执，在此之前不发 AT，不启动 DMA，不改 sysctl/网卡。

binding 格式为 `boot_uuid:固定序列号:owner模块inode:loader模块inode:generation`。
成功回执保存在请求 GTask 中，不在回调时重新读取当前身份冒充原准备结果。
worker 检查唯一目标序列号、规范 UUID、正数和范围、root 所有的模块目录及 MD 异常状态。
每条 AT、结果消费、健康检查及每项网卡/DMA 改动前再次核对物理代际；失代拒绝操作新设备。
`prepared-mask` 和回执仅证明该请求收到完整接受/解锁，不是 APN 表读回；profile 共存尚未获实机证明。

## 共存、取消与故障

- 不引入新服务、D-Bus 控制入口或自动重试；APN owner 仍为单事务，无队列。
- APN 忙碌或前置拒绝返回原错误，不覆盖既有任务；未启动数据的 bearer 不被标记为已消耗。
- 准备期间取消或断开，等待自身四步准备完整解锁，然后取消连接；不启动 worker/PDP/DMA。
- 解锁失败或不确定时，保留意图并返回失败，不把断开报告为清理成功。
- dispose 后迟到的 APN 回调不得启动 worker，也不对共享 owner 盲目 abort/unlock。
- IMS 在最后一次只读探测完成、领取配置租约前再检查 APN，避免查询期间出现的并发窗口。
- 自身成功回执不因另一个 profile 随后开始准备而失效；但原物理绑定仍须匹配。
- 自身 IMS 清理已证明时，可释放自己的租约；若别人的 APN 仍忙或不确定，Stop/Disable 返回错误，保留别人的状态，不伪造全局 quiet、不粘死自身控制器。
- 父层 disable 前再次检查所有权，防止异步回调期间新 APN 事务绕过门禁。
- 孤立 APN 意图即使文件可读，也必须返回明确错误，不能出现 false 但无 GError 的假清理成功。

## worker 与旧版本混用保护

原生 worker 只保留三条已知数据策略命令，不再调用含清表操作的 `PLAN.prepare_commands()`，
也不再独立执行 `EAPNLOCK=0`。激活/停用普通 PDN 所需的 `EAPNACT` 保留，默认不执行。

MM C relay 和 Python transport 双侧使用精确命令白名单，拒绝 APN 表操作、复合 AT、
其它 profile 激活、拨号和未知命令。新 worker 没有新版父进程回执时，超时或取消后零 AT/DMA 退出。
旧 worker 即使误配新版父进程，也不能通过 relay 发出清表或表锁命令。
其它独立 legacy/offline 脚本的通用 PLAN 没有在本轮迁移，不能声称全仓库清表逻辑已删除。

## 验证与候选

- `test-pecm30-apn.py`：3 项 Python、13 组实际 APN 后端 C 回调、10 组真实文件租约/死亡/命名空间检查。
- `test-pecm30-apn-shared.py`：3 项 Python；7 组实际数据准备 C 回调；双语言精确白名单一致；真实私有管道回执。
- `test-pecm30-cellular-mm.py`：34 项，包括无回执/失代零操作、身份读取、合成连接/停用及 3094 个既有协议检查。
- `test-pecm30-ims-core.py`：6 项 Python，含 93 组原生 IMS C 检查；新增并发前置拒绝可重试、自身回执与他人事务共存、停止时忙碌不假故障、disable 回调窗口。
- private D-Bus 32 组、speech 协调与 5 项 Python、transport 7 项、旧 v24 冷包 30 项回归通过。
- ARM64 核心与 speech 均以既有 Werror 构建通过。

有效本地候选：`out/pecm30-ims-apn-shared-20261212/candidate-v2/`、
`out/pecm30-ims-apn-shared-20261212/speech-v2/`。本轮 v1 候选已被替代，不能部署。
核心与 speech 为两个替代插件，不可同时加载；speech 完整硬件后端/正常通道释放仍未闭环。
证据、源快照和 SHA256 在 `artifacts/pecm30-ims-apn-shared-20261212/`，目录700/文件600。
C 数据准备测试使用真实维护回调，但端口/worker 启动为替身；完整射频和实际 PDP 业务没有测试。

## 下一道门禁

本候选同时更改插件和 worker，旧 v24 插件单文件发布流程不能直接使用。
下一阶段需新建成对冷部署包及针对当前现场的只读 handoff/回退校验，不能复用旧授权、旧启动身份或修改旧包。
打包时必须纳入已有的五分区启动前只读保护，验证标签/尺寸/挂载和 RO 后才能进入 BROM/MD；
不得把一次启动的 BLKROSET 当作跨重启或 Android 的永久保护，也不能恢复/合并 COW。
新的维护窗口获准后才可隔离安装和正常启动，先只验证 APN/IMS 初始化与注册，不自动追加短信/通话/普通数据测试。

完整目标仍包括 IMS 注册、NR 短信以及 VoLTE/VoNR speech 生命周期；本轮没有将目标缩减或标记成功。
