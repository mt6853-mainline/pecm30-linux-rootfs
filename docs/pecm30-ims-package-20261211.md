# PECM30 IMS 被动整包部署、回退与原生接口验证（2026-12-11）

> 后续已部署 v19，并实机读回 provisioning；首次 Start 在58口订阅超时，当前持有 faulted/busy 租约。
> 本页 v18/passive 为该阶段记录，非最新运行状态；见[运营商与首次注册诊断](pecm30-ims-operator-20261211.md)。
> 再后续的 probe 开/关日志证明，MM后来持有fd不能保证58全生命周期；原“无需MUX anchor”推断不充分，
> 新冷启动候选改为原MUX全程持有，尚未部署，见[传输续作](pecm30-ims-transport-20261211.md)。

## 最新结果

**被动 IMS 候选已真实部署，原包回退及再次部署通过。IMS 尚未注册，完整 IMS 目标未完成。**
没有进行短信、拨号或蜂窝上网业务测试，也没有调用 IMS Start、订阅开启或启用配置。
本轮新增的实机 IMS 诊断仅是授权后的只读 Refresh；不是以 NR 驻网、配置 OK 或版本读回冒充 IMS 注册。

| 项目 | 当前证据 |
| --- | --- |
| 手机/boot/kernel | 固定 `PECM30TEST000001`，同 cca99c0c/#303 |
| 整包目录 | 主机 `out/pecm30-ims-package-20261211/staging-v2/`；手机 `/var/lib/pecm30-ims-package-20261211/staging-v2/` |
| package.json SHA256 | `4a1839ae496e7dc0062b383a3267d72bc120618ca8a6d68282751d9172679610` |
| 已安装 bundle SHA256 | `9481269f7615ab66a93780fadd58634a0e9ab6ec15a14fcbde92fc478008c959` |
| 实际插件/native候选 | `a14c810967f623fca97a4bd8b9d0e3cc29bb2e2f83d2a766014813b3e911fd17` / candidate-v18 |
| 最新事务 | `099b8ce7-7e1c-4d8d-b5b4-37affa742b76`，phase=accepted，mask/临时udev规则均已清理 |
| 当前 MM / MUX | MM97335/start2196199；MUX2877/start4050、ready内容保持不变 |
| 模块与资源 | owner43669/MD44378/SCP44047/logger44259/sensor44329/n_gsm44838，generation1/released0 |
| 最新源状态 | source37420/37420、users0/pendingN/awakeN/error0/fault0，MD exception0；计数自然增长，未清零 |
| 通常驻网/数据 | 缓存 registered/home/attached、LTE+NR(49152)，bearer/呼叫空，WLAN唯一路由，无ccmni0/DPMAIF |
| 实际 IMS 前置 | feature-version3、multi-ims2、VOPS=true、reporting0、registration-known=true、registered=false |
| IMS 配置/承载 | config passive、无意图/命令/配置接受，58口未订阅、通知状态仍unknown；不声称全局engine off |

四个原有正式服务 active/ExecMainStatus0，MM/MUX NRestarts0。仅重启 MM，未停止 MUX、重载
MD/SCP/n_gsm、复位整机、刷分区、改 NV、切 USB 角色或请求睡眠。没有声音播放。
本轮不把旧33c8/8a28的冷启动/睡眠证据当作新包已通过冷启动/睡眠验收。

## 为什么不重启 MUX

检查真实代码和设备后确认：`gsmtty58` 节点原本已由现有 n_gsm 实例创建，MM 原生插件可用
NONE_NO_GENERIC 类型接管它，关闭 generic init，并持有自己的串口 lease。
因此不需要另开 AT daemon，也不需要为了多一个口停止/重建原七口 MUX。

v18 保持 MUX 脚本字节不变（`87dd90d6…`），boot ready仍记录原七个 anchor。
**当前 MM 实际持有1/2/3/5/44/45/58/59共8个设备 fd**；58口的探测/事件/启停仍属于 MM。
这修正了 v17 构建器不必要地要求 MUX 也永久打开58口的打包策略，不是遗漏 IMS 承载口。

## 整包范围和事务

以实际已验收的33c8完整包为基线，所有固件、模块、供电/启动策略原样保留。
安装清单只改变/增加插件、78-udev规则、IMS shutdown helper和现有 MM 服务的40-drop-in，
同时扩展本包 `pecm30-radio-boot.py` 的固定安装清单并更新完整 bundle pin。
不在旧清单中偷换二进制；原包和新包均完整校验。

- 控制器默认仅输出计划。执行需固定手机、原boot、显式package SHA256、已知前驱、无数据
  owner/自动蜂窝连接、无bearer/呼叫/在途短信、真实EREG租约和原MUX/MD模块世代。
- 全局排他锁跨事务ID串行化安装/回退，持久 active receipt 拦截旧 watchdog 操作新事务；
  未完成的前驱必须先恢复，不能换事务号覆盖它。
- 先备份文件和完整运行包，并 fsync，再接管持久 MM mask。mask 用预记录 inode 的 symlink
  原子发布，只能移除本事务的 mask；进程中断不会让半包被 MM 自动激活。
- 标准原生 disable 归还 EREG 后，必须在新 journal cursor 之后看到当前 PID 的真实恢复日志，
  且记录已删除/进程退出，才允许替换。新 MM 还需先走授权 PrepareShutdown 的原生收尾。
  从未拥有 IMS 变化时成功仅表示无本控制器残留，不是全局引擎 off。
- 安装文件逐个原子写入，整个启动包用 renameat2 exchange 交换；中途退出按允许的旧/新
  哈希识别进度。回退恢复旧文件权限，并删除本包新加的 helper/drop-in；未知文件、坏备份或
  被替换的路径拒绝覆盖。不会调用旧的裸安装脚本或“先杀MM再赌恢复”。
- 先在 MM stopped/masked 状态刷新 udev，再启动。回退时用临时的、带所有权记录的规则清除
  58口残留 ID_MM 标签并设 ignore；再次升级清除 sticky ignore。实际回退已看到仅剩 ignore=1，
  再次部署已证明 MM 可重新持有58口。临时规则在刷新后删除并重载，不留永久服务。
- 启动验收检查真实插件映射 inode、原生 IMS 接口/passive、实际58 fd、EREG租约/锁、数据门禁
  以及原MUX/MD物理世代。420秒临时watchdog只在未接受且仍拥有部署head时尝试回退；正常路径已取消。

## 三次真实软件切换

1. MM54427/33c8/8a28 → MM94600/9481/a14c。GetStatus 和真实授权 Refresh 成功，读取版本3、
   multi-ims2、VOPS正、未注册；没有应用 IMS 配置。
2. 显式 `--revert` 真实归还原包：MM95731，33c8/8a28和旧规则哈希完全恢复，新helper/drop-in
   删除，58口旧标签清理。新 MM 的 PrepareShutdown/helper 在这条路径实际完成，而不是只做fixture。
3. 再次完整部署 → MM97335/9481/a14c；重新 Refresh 的当前世代仍未注册，配置保持passive。
   两个事务的模块inode/MD世代/MUX PID一致，当前head为第二次部署，旧watchdog不能覆盖它。

首轮事务为 `9b12e4ca-6f2c-46f3-b815-df2fb7dd0664`，现 restored-accepted。
首次上传/预检组合命令返回1且无输出，未触碰安装文件；只读核查确认包已完整存在且hash正确，
随后由root在已校验目录执行预检通过。初次退出的确切步骤未确认，不归因于硬件或连接。
staging-v1 仅预检，后续全局锁/head保护完善后的 staging-v2 才实际执行，旧材料保留。

## 使用与边界

当前已接受包不能再次直接 `--execute` 覆盖；开发后续包时先显式回到认可的基线，或实现新的
受控前驱版本。当前包的回退命令需要其原事务和boot：

```sh
sudo python3 /var/lib/pecm30-ims-package-20261211/staging-v2/upgrade-pecm30-ims-bundle.py \
  --revert --expect-package-sha256 4a1839ae496e7dc0062b383a3267d72bc120618ca8a6d68282751d9172679610 \
  --expect-boot-id cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7 \
  --transaction /var/lib/pecm30-ims-upgrades/099b8ce7-7e1c-4d8d-b5b4-37affa742b76
```

`--rollback` 是未接受事务的watchdog入口，不会撤销已接受版本；`--revert` 才是显式回退。
跨boot硬件重放仍拒绝：若掉电时处于半包/持久mask，需单独制定新的离线恢复流程，不能直接
放宽原boot检查。实机未测试kill进程、掉电或异常固件的watchdog恢复，也未声称任意崩溃均可自治。
本轮只验证默认被动和只读前置，以及无 IMS 意图的正常关闭；**Start、活动会话 Stop、Recover、
真实 IMS 注册/业务与通话音频仍没有实机验收**。旧 engine off 完成问题未因本轮成功而消失。

## 本地验证与后续

- `scripts/test-pecm30-ims-package.py`：18项离线测试，包括真实文件/renameat2、10个真实子进程
  中断点（4安装文件＋bundle交换、4回退文件＋交换）、幂等回退、未知状态拒绝、全局锁/head、
  mask所有权、udev属性清理，以及模拟运行时验收失败的完整文件回退。
- 57项原生核心C、24项private D-Bus、双方各9项真实租约、真实控制器/双文件系统崩溃联测、
  14项接收、11项helper、原telephony9项和ARM64 Werror构建通过。fixture不是业务验收。
- 实机已额外验证 GetStatus、授权 Refresh、无意图 PrepareShutdown、整包正常安装/回退/再安装。

证据在 `artifacts/pecm30-ims-package-20261211/`：完整事务journal/新鲜停止日志、三次切换、最终
MM/FD/缓存状态及模块/源计数、候选与源码清单、测试/编译、SHA256SUMS；目录700/文件600。
不在 `/tmp` 存长期材料，旧封存候选/证据未覆盖。

下一步继续运营商 IMS 策略/PCO/P-CSCF和完整注册链，以及 IMS短信提交、呼叫控制、MD speech/
UCM生命周期；维持不做短信/拨号/蜂窝上网业务测试的边界。目标仍是完整 IMS，不是仅“接口可见”。
