# PECM30 共享 APN 成对冷包与 NV 保护底座

后续已补受控维护入口，并通过源阶段实机只读预检，见
[受控维护续作](pecm30-ims-apn-maintenance-20261212.md)。仍未安装APN版本或执行重启，本文保留冷包阶段记录。

## 当前结论

本地成对冷包已生成并通过完整文件清单/哈希校验，没有部署、重启或发 AT。
IMS 仍未注册，NR 短信、VoLTE、VoNR 与完整 speech 后端目标没有缩减或标记完成。
新的两阶段维护窗口已单独询问；之前的授权不复用，未获新授权不执行启动切换。

## 只读现场复核

2026-12-11 16:33:20 UTC（本地 12 月 12 日 00:33）通过 WLAN SSH 只读采集：

- 唯一固定序列号 `PECM30TEST000001`，boot `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`，原 #303 内核和 v24 软件。
- MM/MUX PID、starttime、六个 provider inode、generation、插件/worker/MUX 哈希和三份原始租约采集前后一致。
- 无 APN 意图目录，无 calls/bearers，只有 WLAN 默认路由，没有 `ccmni0`；MD 五项健康故障均为0。
- 原五分区只以只读 fd 打开，检查块类型/唯一设备/尺寸、BLKROGET=1，并全量读取176MiB计算SHA；五份均与当前备份相同。
- `fs_write_inplace=0`；没有设置/清除原块 RO 标志，没有写 NV、恢复/合并 COW、重启服务或进行业务测试。

`configuration-control` 当前为 faulted、configuration-accepted=false、engine-off-proved=false、
command-pending=false、durable-intent=true。原注册日志证明启用曾返回 OK，后来清理命令使缓存 accepted 清零，
但没有 engine-off 证明。新的 handoff 同时保留当前具名字段和三份带换行的原租约，不将其重标为 quiet。

证据在 `artifacts/pecm30-ims-apn-cold-20261212/source-readonly.json`、`handoff.json` 与 provenance。
这份备份仍是 12 月 11 日“当前状态备份”，不是实验前或出厂备份；新维护动作前仍须重新核对现场。

## 为什么单独保留保护底座

旧 v24 启动脚本没有五分区块只读门禁。如果回退时把该脚本也恢复，下一次启动会丢失保护。
因此新文件事务分成同一个隔离启动内的两步，不增加设备重启次数：

1. NV 保护底座：只更新启动脚本、对应 pins 和 bundle 元数据，不替换插件/worker，不启动任何硬件。
2. APN 版本：基于受保护 v24，成对更新插件和 worker；普通回退恢复旧插件/worker，但保留底座。

底座事务不提供自动恢复旧无保护脚本的路径。APN 应用失败或回退后，保护脚本仍在，每次正常 Linux 启动重新
验证标签、块类型、唯一设备、尺寸及只读挂载，必要时只执行 BLKROSET=1 并读回，成功后才进入 BROM/MD。
内核块只读位仍仅限本次启动，不能声称跨重启永久有效，更不保证约束 Android；COW 从不回写或合并。

## 启动脚本的实际移植

不能直接把通用 `scripts/pecm30-md-stage-start.py` 覆盖到 v24：通用版缺少 resource-owner 模块、
source-policy、模块依赖验证和启动后的所有者观测；原 v24 pins 有这两项额外资源，直接覆盖甚至会拒绝包清单。

构建器只从已验证的通用版提取 NV 常量、函数和 BROM 前调用，移植进原 v24 启动脚本。
原资源所有者相关逻辑、模块/固件字节和启动参数保持；函数 AST、真实包清单、依赖关系及 NV 失败阻断 BROM 都有测试。

- 派生启动脚本：`83e3fd765645b718c33bc844db0ce5d53dd3f8d4b44d4adef66d3928a6d18fa0`
- 新 pins：`5b5b7f08337707b771bc0b02c7fc589c281256c81db70e4f5c4551a15977e569`

事务核心从旧固定哈希版本精确派生，只把 bundle 更新文件列表设为可配置属性；旧发布脚本/包不修改。
底座使用完整的新清单；APN 版本仍复用既有原子目录 exchange、文件备份、日志、锁及严格恢复校验。

## 包与使用边界

目录：`out/pecm30-ims-apn-cold-20261212/staging-v1/`。

- package SHA256：`eb24217635e077b61a185ecda201dc702e973e458d618735ce5450e437666a8b`
- 受保护 v24 bundle：`613b11e84749a6aa54e3bcd3c39fcc521255efe1ff7acf7f8c7a8feae666282f`
- APN candidate bundle：`8d19c77326abb185f991e11fb408adfa4c5f4841a9643da879920c243ac90d53`

包固定为上一阶段 core 插件 `bbca52b0…` 与 worker `38349168…`，不是 speech 替代插件；不能混装。
默认 CLI 只打印说明，`--check-package` 仅检查本地文件；两者均已执行。
`--preflight-only` 要求新隔离 boot、固定序列号/内核、四个服务命令行 mask、provider/运行意图全无、蜂窝不自动连接；
它会验证或设置原分区只读保护，但不安装文件、不启动基带。缺保护回调或任一 NV 失败均拒绝继续。
存在 APN 目录或悬空同名链接也拒绝；原故障 boot 和三份租约绝不删除或认领。

安装/回退必须显式提供 package SHA 与当前隔离 boot ID，只写受管理的根文件系统文件。
不触发 reboot、服务启停、AT、USB 角色、分区刷写或业务动作；不能用它绕过物理关停维护流程。

## 测试与剩余工作

`scripts/test-pecm30-ims-apn-cold-package.py` 24项通过，含成对安装/恢复、每个文件/exchange中断点、
真实子进程在底座 exchange 后死亡与续作、NV底座禁止撤销、外来文件/备份/head保护、mask/serial/租约门禁、
具名当前状态 handoff、包内实际 NV guard、保持 resource-owner 的真实包校验与 NV失败不进BROM。
另有 NV10项、启动39项、旧 v24 冷包30项回归；上述文件事务和 NV边界测试全部在主机替身根执行。

本地 package verifier 与 SHA256SUMS 全部通过。没有把这些结果当作手机实际安装/冷启动/注册/业务成功。
维护前还要重新对照 source handoff，适配并验证受控物理关停/两阶段启动控制器，不能直接复用针对旧 boot 的 wrapper，
也不能对当前 faulted 会话执行 Start/Stop/Recover 或普通软重启。获新窗口授权后才进入隔离安装与初始化/注册验证。

源码、测试日志、原现场只读快照、handoff、包身份及校验结果保存在同名 artifacts 目录，目录700/文件600。
