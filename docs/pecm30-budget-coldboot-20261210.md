# 恢复预算正式软件：完整冷启动与供电资源归还验收

> 后续已按用户允许跳过不可测场景的要求完成本轮无人值守收尾，见
> [五项目标验收与跳过清单](pecm30-radio-goal-closeout-20261210.md)。
> 本页冷启动证据不变；跳过不算通过，硬故障自治恢复等真实实现限制仍明确保留。

## 最新结论

2026-12-10，目标 `PECM30TEST000001` 已从86fd/PM8实例有序退出并临时启动一次。
**当前正式bundle33c8/插件8a28的完整新冷启动、自动BROM/HS2/AT/MUX/MM及NR驻网通过。**
没有刷分区、改NV或固件、切USB角色、修改AP IMU所有权，没有短信、通话或蜂窝IP/PDP/APN测试。

| 当前身份 | 已实测值 |
| --- | --- |
| boot / 内核 | `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7` / #303 / `7.3.0-00055-g3eb8974ab7f6-dirty` |
| 安装bundle | `33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5`，未再修改 |
| 实际MM插件 | `8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100`，映射inode526767 |
| MM / MUX | MM2924/start4133、MUX2877/start4050，NRestarts0/0、modem0 |
| 新provider inode | owner43669、MD44378、SCP44047、logger44259、sensor44329、n_gsm44838 |
| Owner | generation1/released0、stage6/ref2/12CCF/3rails、ready/pinned/fault0、source1 |
| 新PM世代 | driver0/noirq0、kernel success0/fail0；本实例未请求睡眠，不是清零旧8 |
| 最新检查点 | source7619/7619、users0/pendingN/error0/awakeN；允许自然增长，不清零 |
| 网络 / 策略 | 自动全RAT、NR/home/attached/recent正信号、bearer空、默认路由仅WLAN |

四个正式服务 `pecm30-radio-start`、`pecm30-radio-ready`、MM和MUX均active，启动/ready任务已退出0。
主机单次watcher已成功退出，没有待执行复位、临时启动或睡眠。
八核在线、USB configured/device、WLAN up，RTC空、PM_test none、trace/debug0，四sleep target仍masked。

## 有序关停和资源归还不是裸重启

新 `build-pecm30-budget-coldboot.py` 只绑定已实证的86fd/PM8前驱、当前bundle及新MM30291，
沿用冻结的原有冷关停、保护/隔离、双SCP reset、资源释放、RTC/WDT和精确序列号host watcher。
没有改动供电算法、模块或固件，也没有放宽旧observer接受新boot。

实际13个步骤依次通过：

1. 先mask MM并确认有效；记录MM30291的实际journal cursor。
2. 正常停止MM，**只接受该cursor之后新出现的EREG0恢复日志**，确认租约删除和MM退出，才停止MUX。
3. 排空sensor/logger/n_gsm，确认MD没有依赖引用，再detach MD。
4. 用同一已验证模块完成MD off及保护/隔离ACK；不把卸载成功当作断电证明。
5. 双SCP核reset及客户端排空通过，然后释放原generation1。
6. 实际released_generation1、**refcnt/CCF/rails全部0**，source21685/21685、fault0；未清除历史计数。
7. 再验证RTC fastboot标记、WDT状态/读回和新鲜host nonce，才提交一次系统复位。
8. 主机确认同序列号、非fastbootd后，只执行一次已验收镜像的 `fastboot boot`，没有flash或第二次reset。

临时镜像SHA256 `fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`。
原86fd的PM8、睡眠证据、模块身份、EREG归还、所有关停步骤及真实21685对源请求均保留。
“资源引用可归还”已有此次物理证明，但**不等于运行中最低SoC态或待机功耗已完成**。

## 新冷启动的独立证明

host watcher不以“SSH回来了”或安装文件hash代替验收，同时核验：

- 新boot、原内核/镜像与安装bundle，四正式服务和新MM/MUX的真实状态、退出码及NRestarts0。
- 新boot自己的BROM ready、HS2/启动AT和自动注册原始记录，source1新generation1及平衡源请求。
- 新MM2924确实映射插件inode526767，不只是磁盘上存在8a28文件。
- 新MM原生EREG5读回及root保护的真实排他持久租约，绑定本次新boot/owner43669/MD44378/generation1。
- 新PM0/noirq0/内核0/0、无data owner、bearer空、WLAN唯一路由、RTC空及八核。

新runtime自己的 `stock-scp-ccism.json` 为 `stock-SCP-CCISM-not-negotiated`，
SHM_INIT/MD_STATE/ring_initialized均false，driver支持标志N。没有为测试强开未协商CCISM路径。
本轮未重新抓取完整SCP日志，不能把旧boot的“无零长度错误”日志归到新boot。

**同一8a28插件此前的真实LTE→自动NR及24.916764078秒标准睡眠证据仍有效，但属于旧86fd实例。**
本次新cca实例证明自动NR冷启动，未再重复LTE往返、睡眠或业务测试；不把旧PM8带到新boot。

## 当前唯一只读入口

```sh
sudo -n python /var/lib/pecm30-recovery-budget-20261210/cold-observe-v1/pecm30-budget-cold-state.py \
  --execute --expect-boot-id cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7
```

SHA256 `e56c843d016213071834984da8998677425f8dcc4ed7dab9b7692812a2c4b0f0`。
这里execute只进行只读验收，不睡眠、不发AT、不复位；默认和错误boot不访问硬件。
核验新冷启动receipt、三个新启动记录、六个新module inode、MM/MUX进程/starttime、实际插件映射、
原生租约、stock/source健康及精确PM0连续性。返回actual_new_cold_boot_verified=true。
旧86fd/PM8及更早reader应拒绝当前设备，不改宽；新cold controller也已消费，不得重放。

持久检查点 `/var/lib/pecm30-recovery-budget-20261210/checkpoint-budget-cold-v1/{health,units,policy}.json`。

## SA/NSA：新增原机RIL证据及后续判据

通过IDA MCP只读分析本机 `libmtk-ril.so`（SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`），未改数据库/二进制/设备设置：

- `convertPSNetworkType` `0x3a2870`：原厂EGREG的PS类型位图0x8000映射Android NR20，
  0x4000仍映射LTE14；不能把该位图直接当成标准CEREG的十进制AcT。
- `handlePsNetworkStateChanged` `0x3987f4` 与 `requestDataRegistrationState` `0x37be58`：
  NR限制、可用性、display rule、LTE连接状态和SCG变化分别处理。显示5G图标与实际NR辅连接不是同一证明。
- `checkNrCapability` `0x3a8004`：还受允许网络类型、卡槽、E5GOPT和ENDC能力影响；
  `(E5GOPT & ~2) == 5` 接受5/7这一事实不是实际NSA连接证据。
- 本机旧只读 `EGREG?` 样本仅有n/stat，没有这些扩展字段；不能从该样本虚构PS位图。
- 官方TS27.007 Rel15的COPS AcT13注记描述的是小区支持E-UTRA/NR双连接及EPS核心，
  仍不能单凭13证明UE已有活跃SCG；generic `5gnr` 也不足以验收完整SA/NSA场景。

后续具备对应场景时，可通过MM自己的network端口接入有实际能力依据的EGREG/SCG/NR物理状态观察，区分能力、
驻留和连接，不抢TTY、不盲写E5GOPT/ENDC开关、不用短信或PDP业务制造场景。
此处原厂库版本早于运行MD，因此先核对本机实际回复，不直接移植所有原厂setter。

## 目标审计

LTE驻网、标准LTE/NR、正式自动启动、新插件跨对象预算/退避、原生EREG租约和在线MD睡眠
已有各自实机或实际C证据；本轮补齐最新整套正式软件冷启动。随后按用户授权，将自然失网、
弱覆盖/跨小区、完整SA/NSA、多小时稳定性及实际待机耗电等条件不足的测试明确列为跳过，
不再作为重复实测的阻塞项。本轮无人值守“尽量完成”收尾口径见[目标验收矩阵](pecm30-radio-goal-closeout-20261210.md)。
完整MD异常/WDT自治恢复与data-owner协同仍未实现；最低SoC态未证明，12CCF/3rails和
clk_ignore_unused限制仍在。这些不因跳过测试而变为已完成。USB Full下电池支路电流不等于整机功耗。
不以主动COPS=2注销冒充自然失网，不以正常有序复位冒充MD异常恢复，不宣称基带全功能完成。

## 封存证据与验证

以下位于 `artifacts/pecm30-md-recovery-20261210/`；含原始设备/SIM/网络信息的档案和日志全部mode600，
持久存工作区和/var/lib，不放/tmp、不公开分发。

| 文件 | SHA256 |
| --- | --- |
| `device-budget-coldboot-v1.tar.gz` | `d6760d88d9a32fc05c8925b403535a6b4469118123af05cc9b969278da7470b2` |
| `device-budget-cold-checkpoint-v1.tar.gz` | `47b6ec6de5713d4e752a9f1d0ede2203a4d57091dda6b96d7eaaaa69866dbbc4` |
| `budget-coldboot-host-v1/new-boot-accepted.json` | `9ccdd8b01dc8c6b433eb76e0240683ab878859554fb19580f3c9818a883f46cb` |
| `ida-own-ril-NR-architecture-v1.json` | `c9b01c9b97c0167d902d9d6f1101790e3dd2c9969be658a04da99a9a63dea986` |
| `ida-own-ril-ENDC-gate-v1.json` | `cfc081fc5098b4c51c294519c71d349691cd879cb3f891978c1ade1e096f89e3` |
| `full-regression-budget-cold-v1.log` | `d5e2b629a054625459a91bdcc644d13b24dd518cd6d9f384711d3b21d1df6447` |

**117套件/729项回归通过、失败0。** 新增8项含每个关停/RTC步骤失败必须阻止reset、
新鲜EREG日志门禁、真实冷启动档案回放、新映射/租约和PM0 observer检查。
py_compile与linux diff --check通过。原历史证据、失败或故障计数均未改写。
