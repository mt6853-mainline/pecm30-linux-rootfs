# PECM30：返回 Linux 后的基带启动隔离（2026-12-09）

**23:58 更新**：保持同一 boot 与 MD/SCP，原厂顺序的 Linux LTE/home/attached
对照及第二版 MM LTE→自动 NR 往返已通过，NR 信号显示恢复。共享环全零仍在，
未发送短信、拨号或蜂窝 IP；自动启动、恢复与整机 PM 继续。
见[最新验收与剩余目标](pecm30-lte-and-radio-unattended-20261209.md)。

**23:20 +08:00 更新**：SCP logger、共享 GPR 和 legacy SENSOR INIT_DONE 已整合进
15 文件冻结启动包，在新 boot `94a5724d-d8ee-4d35-9205-006e998676f0` 单次入口
实测通过，真实 RBREADY 为 17 ms。新日志实际产出 8110 字节，五邮箱全空，
SCP 空闲睡眠及一次 A1/A2 唤醒后再次睡眠已验证；MM/SIM/NR 与 AP IMU 正常。
这是受控交接后的子系统验收，ring 零长度、LTE/短信/通话、整机 suspend 和
普通开机自动基带仍需独立补齐。详见[服务整合与证据](pecm30-scp-services-20261209.md)。

最新续作：用户重新插拔后取得真实fastboot，临时启动并取回旧交接日志。首次候选
因NC SMEM只保留3 MiB而被预检拒绝；修正至原机LK要求的11 MiB后，按用户要求
完成一次新的受控远程复位和临时启动。**WLAN SSH在线，LK/BROM、真实HS1/HS2、
迟到SCP RBREADY及基本AT已通过，MM/SIM和中国移动NR驻网已恢复；LTE/短信仍未验收。**
没有重放旧boot交接、绕过内存门禁或启用数据；详见文末最新实测。

## 交接前Linux快照

目标 `PECM30TEST000001` 已正常从 Android 重启到 fastboot，再临时启动
`boot-rootfs-vconsole-safe-20261207.img`；没有刷分区或直接写TOPRGU。
镜像SHA256为 `2486c341e4a4d65ba9b9923cd04aa905a9e5cad0d517ab8165b9e06b7212e9da`。
当前为Linux #303，boot ID `3aeb0d5a-84dd-4310-9e42-b854d7a82e44`，
WLAN SSH `192.0.2.159` 正常。

**本次基带启动停在HS1之前，尚未执行Linux的LTE序列对照。**
08:51 UTC读回 `hs1_ack_value=0`、`ccism_hs2_seen=N`、`fs_requests=0`、
`md_exceptions=0`、AT TX/RX均0。不能将SMC返回0、设备节点已创建或SCP就绪
当作MD启动成功，更不能把本轮记成LTE驻网失败。

ModemManager保持runtime mask/inactive，MUX未启动；DPMAIF未加载、没有
ccmni0，默认路由仅WLAN。没有短信、呼叫、APN激活或蜂窝IP测试。
nvdata/protect1/protect2/nvcfg均为 `ro,norecovery` 挂载，没有恢复或改写NV。
Linux尚不能读SIM不是Android IMEI再次丢失的证据；最后Android快照仍正常。

## 已执行的隔离

| 操作 | 实际结果与限制 |
| --- | --- |
| 一次本次启动的初始化入口 | 核验loader、runtime脚本及DPMAIF文件hash；启动前loader/DPMAIF均不存在。沿用既有 `--cold-scp` 启动配方，未通过真实HS2门禁即停止，没有再调用一次冷恢复 |
| MD镜像/电源检查 | 镜像复制完成，10个时钟请求成功，VMODEM/SRAM825mV、VRFDIG700mV，MTCMOS ACK正常；仍无HS1，不将这些局部结果合并成启动通过 |
| SCP首次SHM_INIT | 不复位SCP/MD，固定共享区 `0x8e0bd000`；10ms收到pin9、slot18、md0/op0/value2的真实RBREADY |
| 一次只读BROM诊断 | 三个固定请求 `[6,2] / [6,3] / [6,2]`，flags为1/1/1/1、done为0/1/1/1；没有调用写性的boot-status或LK release |
| 有界源时钟请求 | 按本机OPPO源码的MDSRC接口做10秒请求/归还，另先挂90秒设备端兜底；无HS1，结束software held=0、timer停止。ACK读回为-16，不能把软件held标志当作实际时钟ACK成功 |
| 修正版SCP BOOTING通知 | 发MD_STATE_FOR_USER=1，不伪报READY=2；1ms发送被消费，awake lock/unlock均返回0，但MD仍无HS1 |

当前DT没有显式保留LK export页，旧LK reader因此按门禁拒绝，未绕过保留区
检查去读任意RAM。新的BROM采样是**镜像已由固定loader复制后的AP只读故障诊断**，
单独核验TEE主副本、LK、模块hash/vermagic及本次boot/loader状态，使用本次boot
专属O_EXCL标记，只执行一次。没有改旧reader/首次启动门禁，也不据此宣称
本轮LK release已执行、认证新鲜度独立证明或允许新的MD写操作。

`5443000c/53320000`、AP source低字节0在历史记录中也出现，不能单独认定
它们就是故障。ATF日志同时含周期性的其他SMC不支持记录，不把它们直接归因
给本轮基带命令。此次仍未单变量定位MD无HS1的根因。

## 实际修复：SCP探针的awake配对

旧 `artifacts/pecm30-scp-probe-kmod-20261205/pecm30-scp-probe.c` 中
`send_md_state_msg()`最后打印unlock，却再次执行 `awake_lock()`；即使
`skip_awake=1`也会执行这一隐藏加锁。SHM发送后的非skip分支也用错同一函数。

按用户本机OPPO源码及已有反汇编，正确协议是：加锁写A1并等bit0清零，
解锁写A2并等bit1清零，两者均检查A0状态码、最后清除各自请求。新诊断副本位于
`out/pecm30-scp-ccism-20261209/module/pecm30-scp-probe.c`，保留历史源码不覆盖。
另为MD_STATE发送补上pending邮箱拒绝、加锁失败停止、发送消费有界检查、
超时也解锁及函数错误返回；不增加复位、固件重载或共享区清零。

已在本次Linux热加载此修正版并只发一次BOOTING通知，模块SHA256：
`25d60fde7ee624eec37fdf7e2dbc13d275adf8f3dd69c63b006a4c02b4109ac8`。
修正版保存在设备私有证据目录，未替换默认冷启动入口或历史boot镜像。
日志证明该次发送消费和配对成功，不证明这项缺陷就是MD无HS1的根因。
原探针init仍不是完整生产驱动，不能脱离真实返回/读回日志，只用insmod退出码验收。

## 本地验证与后续

- `scripts/test-pecm30-scp-awake.py`：抽取实际C函数执行19项检查，含A1/A2配对、
  状态码、ACK方向、超时、邮箱竞争、发送失败解锁、skip无隐藏加锁；UBSan/bounds通过。
- `scripts/pecm30-lte-reference-check.py`：只解析文件，不访问设备；11项回归检查
  原配置第三/四项、自动/手动及显示格式恢复、E5GOPT7、真实LTE/home与小区字段。
  偏好切换成功永远不自动记为实际LTE或短信成功。
- 上述两套加BROM只读9项、AT helper18项，共40项Python回归通过；BROM实际C
  helper另含15项查询检查与9项序列号检查。两个新模块W=1构建无警告，shell检查通过。

下一步优先核对本次冷启动与此前成功热态的MD首次放行/供电时序；不再把
`E5GOPT=1`或短信重发当作启动修复。先取得真实HS1→HS2→AT/SIM/注册，再在
E5GOPT7和自动选网下只切ERAT3/0，确认LTE后立即恢复本次基线。
当前不追加MD/SCP复位，也不通过Android直接软件复位交接来碰运气。

## 09:35 UTC续作：原厂供电核对与交接对照镜像

### 已核实，不据此误判根因

- 从本机OPPO参考仓库的Git对象取回未检出的
  `drivers/clk/mediatek/clk-mt6853-pg.c`。MD1时钟`.prepare`解除VDNR/MD bus
  保护，`.enable`才解除BUCK隔离、释放RESET并设置PWR_ON；原厂显式省略
  释放保护后的ACK等待。因此不能把现有loader先解除保护再上电判为顺序错误，
  没有用另一套尚未部署的genpd helper替换现场。历史成功热态与本轮失败的
  即时保护读数同为 `e768108e/f0101004 -> e768108e/f0000000`。
- 一次固定AP remap只读采样：`0x10043000..0x10043020`两次各九字均为零。
  核验serial、本次boot、TEE主/备用ATF、LK、loader hash及无HS1状态，独立
  O_EXCL marker防重放。没有SMC、MD寄存器访问、remap写入或LK保留页绕过；
  模块采样后正常卸载。**与12月4日相同，仍不能区分真实零配置和非安全不可见，
  不能据此重写remap或宣称已定位根因。**
- 当前安全镜像header直接指向真实DTB，没有项目此前的显式LK首次release
  阶段，也没有LK导出页保留。这是镜像静态事实，不证明本次boot绝未通过其他
  原厂路径release；post-load BROM flags全1也不能独立证明首次交接的新鲜度。

### 已完成本地准备，尚未启动

`build-pecm30-modem-lk-release-boot.py --safe-rootfs`只接受固定SHA的
vconsole-safe输入，逐字节保留当前kernel/ramdisk，只增加LK阶段及DT中的
`0x4c5d3000/0x1000` no-map保留页，不退回早期rootfs或BusyBox镜像。

```text
out/pecm30-lte-reference-20261209/safe-lk-stage/boot-rootfs-safe-lk-release-20261209.img
SHA256 72ea5420949aabc8fb4daf3882c3c65287da087e4ce00cfdd9cdbba867b916df
kernel SHA256 428d0385873ae8cac773e4009975fcdf8ece57697d2328e4de0ff120081782fe
ramdisk SHA256 d205bc10f5b80c70568783e21687523527d448a6e6f054a0d4a6162178683070
stage 0x511fd000, 344 bytes
```

DTB从175837压缩到44837字节，递归比较全部节点属性，仅新增保留页的
`reg/no-map`两项；原供电、显示、USB和WLAN属性不变。构建临时目录也改用
工作区out。首次构建因相对输出路径的manifest转换失败，已前置路径规范化并
重建；不完整产物单独留为`.manifest-failed`，不是候选或部署成功记录。

`pecm30-modem-lk-stage-status.py --require-release`新增严格门禁：magic/version
正确，entered/DTB/source/power/SMC五阶段齐全，无未知flags，SMC返回0且未跳过
release。缺项、setup-only和失败均拒绝；仍不输出MD就绪或启动授权。

验证：安全镜像6项、阶段门禁7项；新候选/历史镜像各4项Unicorn仿真，运行真实
LK helper、阶段代码和原厂MTCMOS函数，核对复制、SMC参数、跳过/错误和handoff。
另复跑平台、remap、LTE、awake、BROM、AT回归，remap模块W=1构建无警告。
主机仿真不是实机验收，也不据此判断HS1已修复。

### 下一次实机顺序

1. 保留本次失败现场，不追加冷恢复或直接TOPRGU复位；能够有序进入fastboot时，
   仅对固定serial临时boot候选，不写boot/LK等分区。
2. 新boot先检查保留页和`--require-release`，再做该boot的一次性BROM门禁；
   失败即停，不靠反复release或SMC重试。
3. 交接证据完整后才执行一次有记录的MD初始化，使用awake配对修正版SCP探针。
   旧默认runtime仍指向旧probe，不可直接当成修正版入口复用。
4. 真实HS1→HS2→AT/SIM/注册恢复后，才在E5GOPT7和自动选网下单独切ERAT3/0。
   继续不开数据、不发送短信或呼叫。

结束于同一boot ID，WLAN在线，HS1/HS2、FS与AT计数未变化；MM保持runtime
masked/inactive，MUX/DPMAIF未启动。没有重启手机或修改默认启动入口，
新镜像仅本地构建，**尚未证明它能解决HS1缺失**。

## 10:05 UTC续作：严格SCP验收与一次性启动入口

设备仍为同一Linux boot，未出现目标fastboot/ADB。核对现有复位脚本后确认，
旧路径仍是直接TOPRGU回Android；正常reboot/bootloader交接并没有可靠验收。
本轮没有执行这条路径，也没有因等待fastboot而重放MD/SCP冷恢复。

### 修正第二处假成功路径

旧SHM_INIT只要邮箱出现任意中断便返回成功，还会清除其他通知；awake加锁失败
也可能继续清共享区、发消息，module init最终又忽略发送错误。这些是代码缺陷，
**不解释本轮发生在HS1之前的卡住，不能把它们认定为根因。**

`out/pecm30-scp-ccism-20261209/module/pecm30-scp-probe.c`现在：

- 发送前及加锁后再次拒绝已有请求；只允许清已知startup-ready bit15，
  不清除其他未处理通知。加锁失败不清共享区、不发消息。
- SHM_INIT必须TX已消费，并收到pin9、slot18的真实md0/op0/value2 RBREADY；
  其他中断、错误payload及未消费TX不能通过，ACK只清自己的bit9。
- SHM_INIT和MD_STATE各自有界等待、正确配对unlock；错误向module init传播，
  失败卸掉映射，不再用insmod退出0伪装发送成功。
- 新增只读 `shm_init_ok` / `md_state_ok`；仅完整发送、验证及解锁通过后为Y。

新模块SHA256：
`68804750c5e62d7ca349b93e18edd74803cfde56a8c29e5dd0346a010e7d9e9e`。
只本地构建并保存，**没有替换当前已加载的旧探针，也没有再发SHM_INIT**。
抽取实际C函数的45项检查和3项Python检查通过，含邮箱竞争、错误payload、
超时、保留其他通知、跳过awake与解锁失败；W=1构建无警告。

### 已安装但未执行的新入口

`scripts/pecm30-md-stage-start.py`默认只输出离线计划；实际执行必须指定新boot ID。
它按顺序检查固定serial、显式LK release、全部MD内存保留及iomem隔离、
现有owner、12个固定文件SHA/模块vermagic、TEE；然后才创建本boot的独占目录，
做一次BROM门禁、只读NV挂载和一次原有SCP/MD初始化。已有owner或重复目录即拒绝，
失败/超时保留现场，不自动复位、重试、启动数据或发送短信。

runtime增加显式“已验证probe”和“受保护SCP工件目录”参数；使用时必须先读回
`shm_init_ok=Y`才写ccism_done，`md_state_ok=Y`才发AT/ATI/CGMR。
默认旧调用保持原样。当前系统 `/usr/local/sbin/pecm30-md-runtime-test` 的旧SHA
`ea499c49...`未变，没有另加自动服务或改开机入口。

12文件包安装于root保护目录：
`/var/lib/pecm30-lte-reference-20261209/verified-start/`。
SCP工件来自本机原有文件，loader/BROM模块和固件SHA均按已知值核对，未下载第三方固件。
设备端完整校验通过。当前旧boot执行 `--preflight-only` 按预期以
“LK export page is not explicitly reserved”停止，**没有创建runs目录、加载新模块、
重发BROM或触碰MD启动**；这只是拒绝旧现场的负向验收，不是新启动通过。

新增启动入口16项离线检查通过；合并本轮相关97项Python回归、新旧各4项启动
仿真，全部通过，ShellCheck/语法通过。当前仍无HS1，MM masked/inactive、
DPMAIF未运行、FS/AT计数0，默认路由仅WLAN。

下一项实机仍需要先手动回fastboot；只临时启动上节候选，出现新boot后可运行：

```sh
sudo python3 /var/lib/pecm30-lte-reference-20261209/verified-start/pecm30-md-stage-start.py \
  --execute --expect-boot-id "$(cat /proc/sys/kernel/random/boot_id)"
```

该入口最多验收到真实HS2和三条AT回复，不把它扩大为SIM/注册、LTE或短信通过。

## 用户授权自主操作后的受控交接

用户明确“你自行操作即可”后，没有重用旧的Linux→Android裸复位流程，也没有
写misc/BCB或刷boot/LK。按本机OPPO源码及已安装LK二进制补齐了直达fastboot标志：

- 原厂 `drivers/watchdog/mtk_wdt.c` 的bootloader分支设置NONRST_REG2 bit2，
  并调用 `rtc_mark_fast()`；RTC表使用PDN1 bit13。
- IDA确认已安装LK的 `0x4c420528` 读取PMIC `0x5b4` bit13；
  `0x4c404a94`据此设置boot mode 99，并经 `0x4c4204e8`只清该标志。
  新增Unicorn检查运行这些真实字节，其他启动选择器/PMIC访问采用桩；3项通过，
  只能证明该分支语义，不证明物理重启或USB成功。
- 新显式模块 `pecm30-fastboot-handoff` 不含系统复位或分区接口：先要求MD主ACK
  已关、PWR_ON/RESET_B清零、BUCK隔离和两级bus保护到位，再向SCP双核发reset
  assert并等请求位清零，最后在现有RTC锁下只设置/触发/读回PDN1 bit13。

### 实际执行和一次门禁修正

约10:18–10:19 UTC，按固定serial、旧boot ID、模块/工件SHA、MM/MUX停机、
无DPMAIF及FS/AT计数0等门禁，卸旧SCP探针、停止MD AP服务，**只做一次MD关停**。
读回主ACK 0、PWR_CON=8、BUCK=3、bus/VDNR保护已置位。

首版额外要求secondary power-status bit0清零而拒绝继续；没有加载handoff模块、
写RTC或复位。原厂MD1电源函数只看primary status，secondary bit0不属于该MD
关停门禁；两次相隔3秒的只读采样证实primary已关、secondary仍置位。
按原厂单主ACK修正门禁，保留首版失败证据，使用另一个独占resume目录续作，
**没有再执行一次MD关停，更没有重做冷恢复**。

修正版模块SHA256：
`419ad3f6095bc317962c300fdb1990edab2909e7de810bab9f4969475a8d37cf`。
实际日志确认SCP reset请求已消费、RTC marked=Y、PDN1 `0→8192`，
NONRST_REG2 `0x4c002000→0x4c002004`。保存设备端结果/dmesg并sync后，
只写一次SWRST key。这里是受控硬件交接尝试，**不是正常Linux reboot验收**。

### 尚未通过的部分

SSH随后超时，主机没有枚举到目标fastboot或ADB。目标此前所在的hub端口
`1-5` port3状态为not attached、disable=0、over-current count=0；内核同时有
Cannot enable/枚举失败记录，且部分记录早于复位，不能据此认定是新镜像、线材
或某一供电轨故障。主机当前无免密root权限，未强制操作整个hub或其他USB设备。
没有切手机USB角色，也没有再次触发复位。

已做有界目标serial枚举等待，仅在发现真实bootloader fastboot并再次核对镜像
SHA后才允许一次临时boot；未发现目标时不执行boot。**目前候选未运行，没有
新boot的LK/BROM/HS1/HS2验收，不能将RTC标志读回或SSH断开当作启动成功。**
设备私有证据已在复位前sync，但断联后尚未拉回；主机已保存复位前SSH输出、
原厂源码/IDA依据、两个门禁版本、构建/测试记录和USB日志，不能冒称已取回设备
最终日志。等链路恢复后先读回现场，再按既有一次性入口验证，不盲目追加复位。

新增handoff实际C29项、2项Python及LK分支3项检查通过，模块W=1构建无警告。
蜂窝数据、短信和呼叫均未执行；基带业务仍未恢复。

## 后续实测：完整内存隔离与HS1/HS2恢复

### 首次候选的实际拒绝

本轮开始只读枚举时目标仍不可达；主机日志证明它在上一轮等待结束后曾短暂出现，
不能反过来声称上一轮已发出boot。用户再次插拔后，首次只读fastboot查询遇到
USB protocol error，没有发送镜像；随后确认固定serial和`is-userspace: no`，
约10:41 UTC仅临时启动SHA256为`72ea5420...`的原候选一次。

新boot `8325010b-96f2-4279-a4fa-c8f290ff1a2b`的WLAN SSH恢复，LK状态完整
`flags=0x3ff`、SMC返回0，但一次性入口的纯预检拒绝内存布局，未执行BROM查询
或创建启动runs目录，更未启动MD/SCP。读回原机LK的20项tag确认：

- `smem_layout.ap_md1`仍要求`0x8e000000 / 0xb00000`，包含原厂扩展区域。
- 安全rootfs镜像的DT却只保留`0x300000`；实机`0x8e300000..0x8eafffff`确属
  System RAM。这是镜像遗漏，不能缩小检查器期望值或在运行中强行reserve。
- `--safe-rootfs`此前只增加LK导出页，完整保留了这个旧DT缺陷。已修改构建器，
  在核验原节点地址、3 MiB大小、compatible、no-map、不可复用及启用状态后，
  只将NC的reg扩至11 MiB；源DTS同步修正，避免以后重新构建又退回3 MiB。

### 关电ACK缺陷的独立修复

loader的`poll_mask()`原先使用`!!(value & mask) == set`，对三位VDNR保护
只要任一ACK出现就会允许关电；本机OPPO `clk-mt6853-pg.c`要求整个ACK mask匹配。
现改为`(value & mask) == (set ? mask : 0)`，保留原清零等待、超时及上电时序。

新增测试抽取实际C的`poll_mask/md1_power_off`执行：全部子集、延迟到齐、
清零等待、无关位、超时、失败不写MTCMOS/隔离及成功写入顺序，共29项。
修复前真实断言失败，修复后ASan/UBSan通过，模块W=1构建无警告。
新模块SHA256为`ff10f45df2e1dbbf310772411d89922cfcac3e004de93e0a9e14461d8db57200`。
这是已证实的关电保护缺陷，**不是已经单变量证实的旧HS1失败根因**。

### 新的受控交接及修正镜像

用户明确要求自行复位后，只针对上述新boot，先核验无MD/SCP owner、无本boot
BROM/初始化尝试和服务停机，再用修正版loader关停/隔离MD。主ACK=0、PWR_CON=8、
BUCK=3及完整bus/VDNR保护通过后，确认SCP reset请求消费，写回RTC/WDT fastboot
标志，sync后仅发起一次硬件复位。这不是重放旧boot的失败marker或Linux→Android
裸复位，也不是完整通用reboot关停验收。

这次主机实际取得同serial的bootloader fastboot，确认`is-userspace: no`后，
只临时启动以下修正候选，没有flash任何分区：

```text
out/pecm30-lte-reference-20261209/safe-lk-full-md/boot-rootfs-safe-lk-full-md-20261209.img
SHA256 01551cb379444084b8987acf5dcb109314b0cc2522d812e373380b88a1e83e02
```

相对首次候选，kernel、ramdisk、阶段代码及地址完全相同，DTB大小也不变；
唯一节点属性差异是NC SMEM的reg大小。新boot为
`bb0fb7f5-1e42-42b7-a928-a27ea049fcc2`，WLAN仍为`192.0.2.159`。
实机`/proc/iomem`确认`8e000000-8eafffff : reserved`，所有MD保留区预检通过。
原始交接和这次交接的设备日志均已实际通过只读tar取回，不再只是主机前置输出。

新包保存在`/var/lib/pecm30-lte-reference-20261209/verified-start-exact-ack/`，
12文件重新固定SHA，只替换loader及启动入口；入口从自身受保护目录找冻结包，
避免安装到新目录后仍误用旧目录的模块。旧包和旧marker保持原样。

### 真正通过的阶段与新的停止点

只运行新boot的一次性入口一次，实际日志为：

```text
LK stage flags=0x3ff / smc_result=0
BROM flag_words=1,1,1,1 / done_words=0,1,1,1
104.585s: MD HS1 query，feature pattern=49434343
104.638s: hs1 ack=00008001
107.201s: HS2 control packet (data1=0, seq=32769)
107.277s: SCP SHM_INIT sent payload=0000/0002/8e0bd000
110.694s: SHM_INIT verified=0 waited=2000ms; ret=-110
```

这证明本轮不再停在HS1之前，但候选同时补了LK阶段/内存隔离并使用关电修正，
不能把某一个变化冒称为旧故障的唯一根因。严格SCP探针正确传播超时并卸掉映射，
启动入口保留failed-no-automatic-retry，没有重跑、重置SCP或放宽成功条件。
`ccism_done=0`，没有发送虚假的CCISM完成或MD READY通知。

只读复核时，真实HS2仍为Y、MD异常0、FS请求2781、AT TX0/RX5、source held0；
RX计数不能当作AT命令验收。MM masked/inactive，MUX未运行，DPMAIF未加载，
默认路由仅WLAN。nvdata/protect1/protect2/nvcfg均为ro,norecovery；未发短信、
拨号、启用APN/IMS或发送蜂窝IP，不承诺运营商控制面绝无计费。

### SCP下一步的只读线索

超时后固定地址读回：发送pin0已消费，接收IRQ/slot18均为0；没有把startup-ready
bit15、请求消费或awake成功算成RBREADY。SCP PC仍在`0x19e24`，trace写指针推进。
已取回完整只读TCM快照，用本轮固定TCM字节重新反汇编，而不是复用不匹配的旧
`scp1-code.bin`/IDA库；新ELF只用于静态分析，未写回设备。

当前数据结构`TCM 0x8fa80`含控制器号2、SCP本地基址`0x7002c000`、传输长度2，
TX缓冲`0xa4f80`首字节为`0x8f`；PC循环读取控制器`+0x20`的bit0。
这与LSM6DSM的SPI WHO_AM_I读命令相符，而本机IMU已由AP SPI2/IIO接管。
**这是传感器SPI传输/时钟/归属的线索，不是已证实的SCP失败根因**；SCP本地地址
到AP物理地址也不能直接按固定偏移猜。只读采样没有切pinmux、解绑IIO、启停总线
或写该SPI控制器，没有为追求AT通过绕过SCP门禁。

下一步应核实该控制器映射、时钟及AP/SCP所有权，再设计单变量、有回退的对照；
当前boot的初始化和SHM请求不重放。先恢复真实RBREADY→CCISM_DONE→AT/SIM，
再继续Android原厂ERAT3/0的LTE对照，仍不开普通数据或自动短信。

### 随后：迟到回复接续及NR控制面恢复

只读clock summary确认AP `infra_spi2`关闭，GPIO24..27仍由`11012000.spi`以
func1持有。按驱动源码核对runtime_resume只开时钟后，做过一次有20秒alarm和
finally回退的`power/control=on`对照，没有SPI传输、pinmux或邮箱写入。
**该对照的第一份、尚未开时钟的快照就已出现pin9=512、slot18=0/2**，因此
不能将随后收到回复归功于时钟；已恢复原auto/suspended，没有重复对照。
此前2秒同步等待确实未收到，而实际回复迟到；精确到达时刻没有连续采样。

新增仅适用当前boot的`late-shm-resume-once.py`，先核验原失败记录、固定文件SHA、
所有保留区、真实HS2/MD异常0、服务/通道独占及三份稳定邮箱快照。要求完整匹配：

```text
原发送slot0 = 00020000 / 8e0bd000
发送pending = 0
接收slot18 = 00000000 / 00000002
接收pending = 00000200（不能混有其他通知）
```

纯预检没有确认或发送任何请求。显式执行时先创建当前boot专属独占目录，再只
确认自己的pin9，读回IRQ已清零，然后才给loader的`ccism_done`置1；用原严格SCP
模块发送实际HS2对应的MD READY并读回`md_state_ok=Y`，最后仅发AT/ATI/CGMR。
没有重新发送SHM_INIT、清共享区、改原失败文件或重启SCP/MD。新增4项离线检查
涵盖每个邮箱字、其他通知拒绝及禁止重放/复位路径；实际一次接续成功，三条AT
均有完整OK，固件版本为MOLY.NR15.R3.TC16.S.PR2.SP.V1.P57，异常0。
这不是把原同步启动错误改成成功；失败历史保留，新增的接续结果单独保存。

初次只读CPIN在EFUN/CFUN均0时返回ERROR，不记成读卡损坏。随后核验原已部署的
native n_gsm和七口holder的SHA/vermagic、无现有MUX owner、无DPMAIF/ccmni0，
只建立一次原生CMUX，再恢复原ModemManager服务。约11:04 UTC正常初始化后，
真实MM对象为`registered`、3GPP为`home/attached`、运营商46000/China Mobile、
实际接入`5gnr`，SIM/0对象正常，bearers为空；NM显示gsmtty1为gsm/disconnected。
没有激活PDP/APN/IMS，DPMAIF/ccmni0仍不存在，两个蜂窝profile均autoconnect=no，
计费诊断profile仍root-only、never-default，默认路由仅WLAN。未发送短信、拨号
或蜂窝IP，四个NV挂载仍ro,norecovery，SPI2的runtime PM保持auto。

本轮把当前boot控制面恢复到可驻NR的状态，但自动冷启动的异步SCP等待/接续
尚未正式收敛，仍需处理，而不是把当前boot专用MMIO脚本变成长期启动方案。
LTE单独ERAT3/0的原厂序列对照及真实短信发送/接收仍未执行或验收。

本地验证包括10项安全镜像测试、17项启动入口测试、29项实际C关电检查及既有
协议/保留区/握手回归；新旧安全镜像各4项实际LK/stage仿真通过，DTS和模块
W=1构建无警告。主机测试不代替尚未通过的SCP、AT、SIM或业务实测。

私有证据在 `artifacts/pecm30-lte-reference-20261209/`，设备原始目录与tar、
只读查询、真实通知日志、源码/构建/测试快照及SHA256SUMS均持久保存，不放 `/tmp`。

## 再续作：把迟到回复收进一次性启动流程

### 正式异步接收，而非重放请求

新增严格探针的显式 `async_shm=1` 模式，保留原同步模式兼容。异步模式在映射
寄存器之前拒绝与reset/release、时钟/资源SMC、固件重载、MD_STATE、观察确认等
副作用混用；必须显式send并启用真实awake和回复确认。

只发送一次SHM_INIT，空邮箱和awake后的所有权检查保持不变。发送后最多2秒
确认TX被消费，然后配对释放awake；不会为等迟到回复持锁10分钟。module init
返回pending，不冒充成功。短delayed_work每10毫秒检查：

- 原发送slot/payload仍完整相同，TX仍为空；有新owner或payload变化立即失败。
- 只接受pin9的md0/op0/value2真实RBREADY，确认只写自己的pin9并读回清零；
  同时出现的其他通知保留，不清整个邮箱。
- 从实际发送开始采用单调时钟绝对deadline，最长600000毫秒；无重发、reset、
  共享区二次清零或超时后偷偷继续。pending/error/elapsed/consumed均只读导出。
- 卸载在任何iounmap前调用disable_delayed_work_sync，禁止自重排并同步排空；
  尚未完成的接收记ECANCELED，不再访问已卸载映射。

`pecm30-scp-wait.py`只读状态并留存逐秒证据，同时要求真实HS2及MD异常0；
只有pending=N、ok=Y、error=0、TX消费证据完整才允许runtime继续CCISM_DONE，
之后仍须真实MD READY消费和AT/ATI/CGMR完整OK。它不做邮箱MMIO或发送。
runtime失败及TERM/INT/HUP退出会记录接收状态并卸探针；父入口给出780秒总
门限，超时先TERM整个独立子进程组，必要时KILL，并另有pending接收取消兜底。
不再沿用只能等150秒的外层门限。失败marker和不自动重试的行为保持不变。

### 本地回归与无副作用实测

实际C提取测试由45增至89项，覆盖五分钟迟到仍只发送一次、awake提前归还、
三字段错误、原请求改写、TX重新被占、绝对deadline、ACK读回失败、取消及禁止
worker重排。启动入口22项、接收/runtime 5项通过；包含真实shell失败门禁、
TERM/HUP接收清理及真实子进程组超时清理，不只有源码字符串检查。
原关电实际C29项及保留区/BROM/LK/AT/MUX/短信等相关离线回归通过，模块W=1
构建通过。这些不代替新boot的实际握手、LTE或短信验收。

新冻结包为设备 `/var/lib/pecm30-scp-async-20261209/verified-start-async/`，
13个文件由pins.json逐一固定，原包和旧runs完全保留；loader和固件未变化。
新SCP模块SHA256：
`c89da473bca0837f2de3124178f245731cce451127e2b1b64075424812ffc969`。

复位前仍为旧boot `bb0fb7f5-1e42-42b7-a928-a27ea049fcc2`，WLAN
`192.0.2.159`，MM registered/home/attached、实际5gnr、bearer空。
核验旧探针仅为已完成的MD_STATE通知后卸载它；新模块首先以非法组合验证早期
EINVAL拒绝且未留下owner，再以send=0、send_md_state=0、probe=0加载并读回全部
新状态初值，随后卸载。没有发SHM/MD IPC、改时钟或共享区，MD仍HS2=Y/ex=0，
MM仍registered。这只证明新模块ABI和无副作用装卸，**不是异步握手已实测通过**。

### 再次受控交接：目前未完成新boot验收

为完整冷启动验收，19:28 +08:00左右按该boot固定身份、包SHA、保留区、无数据
接口/bearer和正常MD状态的门禁，只执行一次有序交接：停止MM/MUX，卸AP服务，
使用原已验证的精确ACK loader关停MD，确认primary ACK=0、PWR_CON=8、BUCK=3、
bus/VDNR全部保护到位，再确认SCP reset、RTC PDN1 0→8192及WDT fastboot标记，
保存设备日志/sync后仅写一次复位key。没有裸复位运行中的MD，也没有回Android。

主机已取得完整复位前的SSH输出，之后SSH断开，目标尚未重新枚举为fastboot，
也没有ADB/ACM恢复。因此**没有发送临时boot命令，没有新boot ID，也未运行新包
入口**。不能把前置标记读回算作实际fastboot成功，不能继续把复位前的NR注册
写成当前在线。设备端交接最终日志暂未拉回，主机输出与离线证据已持久保存。
不重复复位、不强行操作整个hub、不切USB角色；恢复后先取回现场，确认同一
serial真实bootloader fastboot，再只临时启动已有完整内存候选一次并验收新包。

本轮没有蜂窝IP、APN/IMS、短信提交、拨号或NV分区写入。最新证据另存在
`artifacts/pecm30-scp-async-20261209/`，避免覆盖上一轮的SHA256SUMS及现场。

### 恢复USB后：完整自动握手实测通过

用户说明前次等待时USB曾被误拔，重新插回后19:43 +08:00实际枚举到固定serial
`PECM30TEST000001`，`is-userspace: no`、product为`k6853v1_64_6360`。
这次确认了真实fastboot，不需要再复位。不能继续把上一轮没有USB枚举归因为
固件交接失败，也不能由此证明普通Linux reboot或所有交接场景都已通过。

重新核对镜像SHA后，只发送一次临时boot命令，没有刷任何分区：

```text
out/pecm30-lte-reference-20261209/safe-lk-full-md/boot-rootfs-safe-lk-full-md-20261209.img
SHA256 01551cb379444084b8987acf5dcb109314b0cc2522d812e373380b88a1e83e02
boot ID 0115ba4e-c004-4005-b9f4-7735a4c0608b
WLAN SSH 192.0.2.159；主机ACM /dev/ttyACM0
```

新boot核对固定serial、所有MD保留区、LK release flags=0x3ff、冻结13文件SHA
与vermagic，预检通过；`8e000000-8eafffff : reserved`。实际取回上一轮受控
交接的设备端result/dmesg，不再只有主机复位前输出。

只执行新包的一次性入口一次，以独立transient systemd unit承载，外层810秒
上限、不自动重启，保留原入口780秒及内层600秒门限。实际内核时序为：

```text
 85.051700s  HS1 ACK=0x8001
 87.667525s  actual HS2 control packet
 87.754903s  SHM_INIT sent: md0/op2/0x8e0bd000（全boot仅一次）
 87.770422s  awake unlock ret=0
195.828133s  async SHM_INIT result=0, elapsed=108071ms, TX consumed
196.464655s  MD READY awake lock
196.472162s  MD READY consumed=1
196.472250s  awake unlock ret=0
```

109份逐秒接收记录从pending=Y/ok=N/error=-115，自动转为
pending=N/ok=Y/error=0/consumed=Y；随后CCISM_DONE和实际MD READY通过，
AT、ATI、CGMR三条均收到完整OK。unit正常退出0，入口结果为
`HS2-and-AT-verified-not-registered`，真实HS2=Y、MD异常0、AT TX=3。
保留该阶段结果原样，不能在之后MM驻网后把它改写成入口自动注册成功。

注意runtime随后卸掉SHM探针，并重载成只发MD READY的新实例；其当前
`shm_init_ok=N`是新实例初值，不代表前一笔握手失败。SHM验收应读已保存的
`runtime/shm-receive.jsonl`，MD READY看当前`md_state_ok=Y`，不能因此重发SHM。

本次没有使用旧boot的late-shm-resume脚本，也没有人工确认邮箱、重发SHM、
追加SCP/MD reset、临时保SPI2时钟或修改引脚；SPI2仍为auto。
只读采样前90秒仍常见PC=0x19e24/0x19e20及空接收邮箱，不能据此宣布死机；
真实回复后来由正式worker自行接收，证明2秒门限不足，但不证明长延迟的
固件内部根因已经修复。IDA数据库字节SHA已确认与固定TCM一致；该区直接
get_disassembly仍会渲染为.word，未将其当成可靠反汇编或新根因证据。

### 继续恢复原生控制面及安全验收

握手成功后核验原已部署的native n_gsm/MUX SHA及模块vermagic、无现有holder、
无DPMAIF/ccmni0、两个蜂窝profile均autoconnect=no，再只建立一次原生MUX并
恢复ModemManager。19:49–19:50 +08:00实际MM/SIM状态为：

- ModemManager和pecm30-gsm-mux均active，SIM/0 active=yes。
- 中国移动46000，registered/home/attached，实际接入5gnr，MD异常0、source held0。
- bearers为空，DPMAIF未加载、ccmni0不存在，默认路由只有wlan0；NV四分区仍为
  ro,norecovery且来源与真实partlabel逐一匹配。未启APN/IMS、发蜂窝IP、短信或呼叫。

设备端另建独占native-control目录，存入机器核验的acceptance.json、MM/SIM JSON、
路由、profile和dmesg；同时核验新包SHA未变、全boot仅一条SHM_INIT、AT三次OK、
内层成功与MM真实注册，原始runs、unit journal及交接日志均已通过tar实际取回。
证据在 `artifacts/pecm30-scp-async-20261209/cold-start-20261209T1944/`；
旧SHA清单和旧失败/接续历史不覆盖，新证据使用另外的SHA256SUMS.cold-start。

因此，本轮通过的是**受控交接后一次完整内存镜像启动，以及单次入口自动完成
HS1→HS2→真实SCP回复→CCISM_DONE→MD READY→基本AT，并恢复MM/SIM/NR控制面**。
不是电池冷上电、普通重启的普适验收，也不是普通开机自动启用基带；冻结包仍是
显式一次性入口。没有为增加重复次数再次打断已恢复的设备。后续可优化约108秒
的SCP等待原因，再继续LTE及短信对照；LTE/短信/通话不因本轮通过而改成可用。

### 21:45 续作：108秒等待已定位，所有权隔离对照通过

原版包在boot `b5a8d106-09b7-4c03-b310-24b904322849`再次完整自动启动通过，
真实RBREADY等待108108ms；本次取得从SCP启动开始的TCM环形日志，而非旧Android
共享区残留。SCP在BMI160、LSM6DSM和LSM6DSO串行SPI探测中共阻塞约123秒，
之后才进行后续app初始化和CCCI回复。固定TCM的IDA解码与实际运行结构也吻合。

AP已使用同一IMU，不能把引脚临时切给SCP。新策略在SCP reset期间复制原配置
到保留RAM私有副本，只去掉IMU分组声明，并严格校验原件不变、AP驱动已绑定、
指针读回和固定板级身份。旧包/固件文件不改，新包显式`--ap-owned-imu`启用。

一次有序MD/SCP关停、真实fastboot和相同镜像临时启动后，新boot
`b2893448-7774-4b8c-9d12-790483887f42`真实SHM回复仅19ms，整个boot只发送
一笔SHM_INIT。HS2、CCISM_DONE、MD READY和AT三项通过，入口unit退出0；
AP加速度/陀螺仪三轴读取通过，临时释放后已恢复iio-sensor-proxy。现场快照
确认原配置与上一boot完全相同，私有副本只有offset4变化，固件真正加载了副本。

随后原生MUX/MM恢复，中国移动registered/home/attached、实际5gnr、SIM正常、
MD异常0、无bearer/DPMAIF/ccmni0，默认路由只有WLAN；没有APN/IMS、IP、短信
或呼叫业务，没有刷分区或切USB角色。logger INIT/ipi_bsy和ring7零长度写入
错误在原版与新策略均存在，保留为独立待办；不将本次启动提速当作LTE/短信、
完整SCP PM或普通开机自动基带验收。详见
[根因、实现、测试与完整证据](pecm30-scp-latency-20261209.md)。
