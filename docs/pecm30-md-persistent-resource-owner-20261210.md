# PECM30：持久MD资源owner与实机只读验证

## 当前结论与边界

前一轮确认bootstrap MD模块的regulator和CCF引用在卸载后丢失，不能直接反复重载，
也不能给module exit添加无条件断电。本轮已实现持久引用持有模块，并把独立候选MD的
实际时钟/供电调用委托给它；不是只写了一个未接入候选的helper。

**尚未用新MD候选启动基带、申请资源租约或实机执行归还，也未完成完整异常恢复。**
仅新owner的无启用get/put构造/卸载路径已实机验证，不改在线MD/SCP。
启动资产清单/打包、有序恢复控制器、ATF source-clock和数据owner协调仍待补齐。

目标 `PECM30TEST000001`，仍为boot `0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f` / #303。
线上MD `5b154988`、SCP `a064a13f`、wrapper `dd87931a`、bundle `2cb1f812`、CB插件不变；
原MM2943/MUX2873、原kernel/registered/BROM记录保持，NRestarts0、NR/home/attached、
bearer空、默认路由WLAN。PM仍success9/fail0、driver suspend/resume9/noirq8、故障0。
本轮没有新增睡眠、MD/SCP复位、短信、通话或蜂窝IP测试。

## 持久owner的实现

候选源码位于 `out/pecm30-md-resource-owner-20261210/module/`：

- `pecm30-md-resource-owner.c`：固定板型/序列号，独立持有三路regulator和十二路CCF
  句柄；构造只get/map，不enable、不设置电压、不写电源控制寄存器。
- `pecm30-md-owner-core.h`：受锁保护的世代/阶段和私有enable计数，失败保留句柄。
- `pecm30-md-resource-api.h`：MD候选的begin、gate、TOP、boot rails、VRFDIG及状态接口。
- `pecm30-md-loader.c`：从已验收q6源码派生，真正调用上述API，不再自行取得/丢弃引用。

供电仍沿用本机已经实测的VSRAM_MD=`vproc_gpu`、VMODEM=`vproc_vpu`、VRFDIG=`vpu`，
取得时拒绝重复provider，不新增猜测映射。时钟仍为原十个MD gate和两个TOP alias，
不涉及CONN CCIF4_AP，不设置parent/rate。供电设置仍按原路径为825/825/700mV，
不是以本轮只读采样值擅自重新设计电压。

复用 `mt6853-md-resources.h` 的源字段恢复、私有供电引用归还、cold-state和失败锁止。
为了在模块中复用，`mt6853-md-power.h` 五个头文件函数改为static inline，**仅限定符
改变，未改电源序列**。候选内两份基础helper与工作区内核源码逐字节一致。

### 获取与阶段

MD候选先走原flight/off序列并确认MD off；power_off_only仍在begin前返回，不会新开
租约。begin再确认完整cold/off状态，保存原TOP/INFRACFG/SPM源字段，建立新世代，
独立owner取得自身module引用。随后沿用原MD路径的源字段设置、gate、TOP和供电顺序。

阶段依次为IDLE→SNAPSHOT→GATES→AXI→DPMAIF→BOOT_RAILS→SUPPLIES_READY。
最后一个名称只表示资源已启用，不表示HS2/驻网通过。重复、错世代或乱序调用会拒绝；
每次成功enable才计入自己的引用，部分失败转FAULT并保留已取得的资源。

新MD初始化失败或普通卸载时只停原服务/TTY/IRQ，独立owner仍持有句柄并自pin；
MD的symbol依赖退出不会丢掉这些引用。正确归还后才允许下一个世代，不重复enable
已有租约。若CCF启用失败，候选明确停止，不再用直接写gate寄存器兜底绕过引用管理。

### 归还门禁与故障保留

唯一写接口为root-only `release_generation`；必须匹配当前世代，并在owner锁内证明：

1. owner自pin存在，module_refcount恰为1，没有仍依赖它的客户端，包括power_off_only实例。
2. MD power ACK/off/reset/buck isolation、两组完整bus protection均符合cold-state。
3. 两个SCP core的release bit为0、assert命令bit已清，不由此接口写SCP reset。

通过后才反序归还自身取得的CCF enable、恢复自己保存的源字段、归还自己的供电enable；
不force_disable、不平掉继承/其他消费者计数。归还成功后释放自pin；普通rmmod不会
绕过仍启用或故障状态。MMIO/disable/源状态异常会锁止并保留未归还的资源，不自动重试。

**module引用门禁不能代替所有数据owner协调。** DPMAIF、bearer、NM自动连接、MM/MUX、
SCP接收者和未完成ATF source-clock请求仍须由完整外层生命周期协调；尤其ATF请求
状态目前仍在原MD实现中，不能丢掉其状态后声称parent已管理全部安全固件资源。
这些是后续接入的硬条件，当前没有用此候选执行在线MD卸载或冷恢复。

## 本地真实代码验证

新增102个实际C场景，复用127个原有资源检查，并增加47个归还状态检查：

- 三个连续世代，enable/disable成对，保留其他消费者的rail/clock引用。
- 每个可报告的获取/启用和归还失败位置，持有对象、失败锁止和不重复修改。
- MD on、保护不完整、SCP未复位、仍有客户端、世代过期、阶段错误及计数上溢。
- 完整归还、重复归还拒绝、部分启用失败后的已确认off清理；ASan/UBSan通过。

源码差量测试核对MD的全部static函数：只改变四个资源委托函数和初始化函数；
IRQ/PM/TTY、FS/NV、固件/共享环等其他函数体逐字节不变。
另核对实际constructor不启用资源、固定身份检查先于ioremap、provider去重和真实module引用门禁。

两个模块均以正确 #303 构建目录、ARM64 W=1完成无warning构建，modinfo确认MD候选
真实依赖 `pecm30-md-resource-owner`，没有用忽略undefined符号的方式制造可加载产物。

构建命令中的 `O=out/second` 是相对 `linux/` 的路径，即 `linux/out/second`，不是
工作区根下另一份 `out/second`。早期enum参数类型错误和误用后者导致的Module.symvers
缺失日志均保留；修正后使用完整符号表，不启用KBUILD_MODPOST_WARN。
最新完整聚焦回归255项Python测试/42套件通过，不把这些数量说成硬件测试次数。

## 实机只读provider验证

一次性控制器先核对原counter9、同一原生owner和启动记录、无数据owner、固定模块
哈希、无RTC/trace、同一PM锁，然后仅加载新owner，**没有加载新MD候选**。
加载期间所有generation/enable/touched/pin均为0，仅available=Y。
清理只在这些状态及refcnt=0重新确认后卸载，遇未知状态不会force rmmod。

| 证据 | 实际结果 |
| --- | --- |
| 三个regulator provider open计数 | 各1→2→1，取得和归还完整 |
| `vpu` / `vproc_vpu` / `vproc_gpu` use计数 | 1 / 2 / 2，前/中/后不变 |
| 十二路时钟 | enable/prepare/protect前/中/后完全相同 |
| 模块状态 | generation、clock_enables、rail_enables、source_touched=0，pinned=N |
| PM及原生owner | 前后原始记录/owner/PM stats相同，原MM/MUX未重启 |
| 清理 | unit成功结束，新owner已卸载，无仍运行任务 |

provider瞬时电压采样为vpu650mV、vproc_vpu575mV、vproc_gpu825mV，三次相同。
它们不同于旧启动后立即读回的700/825mV；本轮没有写电压，也没有把运行期读值强制
改回启动值。该差异的运行期控制关系仍须核对，不据旧电压约束宣称全程固定电压。

本次证明的仅是无启用get/put和映射清理，以及未干扰当前基带，不证明真实租约、
供电/时钟关断、SCP复位状态门禁、MD重新启动或异常恢复已实机通过。

## 固定产物与后续

| 产物 | SHA256 |
| --- | --- |
| 新owner模块 | `19a814b4b4c7db8d636497b9f44acb9f1a268099f60d4bf351baf9eba5d06015` |
| 新MD候选模块 | `a23f02227884514ff055af72da6adcacbf6f5ebc9f1451e2b3c0e99b9e23c542` |
| 新MD候选源码 | `522d59fd42f09181927d9a26450aeed3c78994003fd5c4a0f651462df6689029` |
| owner源码 | `994124699b37f5fd370952c643b699cc882f704a58f426743f2c9c03bf0707fe` |
| owner core | `67521a30c402f457532f71e5ad8907f5e1fa43ce5c4a1f54e81fe202794224f7` |
| 只读控制器 | `394797ded7186d0130edca5fa30410fd72ee6d11d313435794aa3bd9b808a1db` |
| 实机原始归档 | `516ee0b063b404f73345bb3cebf6da1bfa91781424597784d204eedd64fd6739` |

下一步先完成ATF/data-owner安全交接与完整包资产清单、parent加载顺序及失败回退，
再单次有序启动新MD验证HS2/AT/MM/LTE/NR和资源世代，之后才验证有序归还/同boot恢复。
不能直接把a23f0222替换到现有包或重放once-per-boot启动器。SCP清理包仍仅本地4ff4286b，
没有随本轮只读owner测试部署；旧0e02启动、睡眠和交接证据不删除、不重放。

完整目标仍active；自然失网、长待机功耗、300秒连续窗口、MD WDT、SA/NSA和跨覆盖
仍有剩余。无人值守继续不做短信/通话/蜂窝IP，不写NV/分区/USB角色，不改firmware
指令或AP IMU所有权。长期资料在 `artifacts/pecm30-md-resource-owner-20261210/`
及设备同名 `/var/lib/.../inspect/`，原始归档含私有信息，不公开分发、不放/tmp。
