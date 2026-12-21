# PECM30 CPU/CCI DVFS 本地实现与固件所有权审计

## 范围

本轮按无人值守约束，只读核验实机并推进本地代码、模型和交叉编译。
没有写 CPU PLL、PMIC、MCUPM SRAM/邮箱、USB role 或任何分区，没有
加载候选模块、重启或重新打包镜像。设备仍运行 #302，boot ID：
`86258d15-46d3-4701-8f4a-4520dc3f0fe8`。

证据：`artifacts/pecm30-cpu-dvfs-local-20261203/`。
先前十分钟睡眠验收仍见[电源续测](pecm30-pm-followup-20261203.md)。
本轮**不是** CPU 调频实机验收，不能标记电源管理全部完成。

## 1. MCUPM：存储 ABI 不等于当前所有权

从用户本地 OPPO commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3`
核对 `cpufreq_v1`：

- 启用 `CONFIG_MTK_TINYSYS_MCUPM_SUPPORT` 时，走 hybrid 路径。
  初始化需 `IPI_DVFS_INIT_PTBL` 与 `IPI_DVFS_INIT`；普通频率请求写
  `OFFS_WFI_S` 的 OPP index，不是 AP 无条件直接操作 PLL。
- `0x0011bc00`、长度 `0x1400` 的 SRAM 包含 PVT、请求和报告状态。
- `OFFS_VPROC_CHANGE_STOP` 的 `PAUS` 魔数只在 DFD workaround 中使用。
  该代码不是通用的双向所有权交接协议，不能拿它代替已验证的暂停/恢复。

新增 `scripts/pecm30-mcupm-read.py`，复用板型、serial、boot ID 身份门禁，
只以 O_RDONLY / ACCESS_READ 复制已核实的 SRAM 区域，无写入或邮箱接口。
原始数据与证据解释分开：即使 header、PAUS/ACK 看起来合理，输出的
ownership 仍为 unknown，不会因此授权 AP 写入。

五轮采样 SHA256 均为：
`dbf35dcdd755db5c952bb9198562b50b1170b90e3292936f554e0c427894c8c9`。
header 与原厂 guard 匹配，但与真实硬件状态明显不一致：

| 项目 | SRAM 内容 | 实际寄存器/PMIC |
| --- | --- | --- |
| Little / Big / CCI index | 均为 0，对应 SRAM 表 2000/2000/1400 MHz | 约 1048/725/675 MHz |
| VPROC2 / 逻辑 VPROC1 | 82500 / 75000，原厂接口单位 10 µV | 706250 / 600000 µV |
| VSRAM2 / VSRAM1 | 92500 / 85000，单位 10 µV | 806250 / 750000 µV |
| scheduler_disabled | 1 | 不能据此推导 WFI 请求或整套固件已交接 |
| vproc_stop / vproc_ack | 均为 0 | 没有已完成的交接证据 |

因此这些内容可能是初始化/保留状态或不匹配的运行 ABI；不能把它当成
当前硬件状态，也不能据此认定 MCUPM 已停止。没有试写 request、清 SRAM、
重新发送 INIT 或 PAUS 来验证猜测。

只读核验磁盘固件，主分区仍与既有 2.4 GHz 补丁文件一致，备份仍是原厂：

- mcupm_1：`ff01c499010d011458d8609f92fa8682e9f7fae8e7bcbe652a03f7499b7aa181`。
- mcupm_2：`33f6cfce29d4af0856e64427f9e8de7bc7cbaa9a7bb2528c6d3b68dea5f43914`。

磁盘 hash 不等于运行中固件所有权或当前 OPP 的证明。IDA Assist 本轮
没有初始化端点，未执行数据库/固件修改，也未为此要求用户操作。

## 2. AP-owned CPU 双轨耦合候选

新增 `linux/drivers/soc/mediatek/mt6853-cpu-regulator-coupler.c`，
Kconfig `MTK_MT6853_CPU_COUPLER` **默认关闭**，仅供未来已确认 AP 独占
控制权的路径使用。它不暂停 MCUPM，不注册 cpufreq policies，不接管 PLL。
当前板级 DT 也未增加 CPU 双轨耦合，未将此候选部署到设备。

两对精确命名、独立状态的轨：

- VPROC2 / VSRAM_PROC2：汇总小核与 CCI 等所有核心轨消费者的 min/max vote。
- VGPU11 / VSRAM_PROC1：大核。不会误配 GPU 的 VPROC1 / VSRAM_MD。

实现使用 regulator core 的 coupled consumer lock 串行化共享电压请求，
而不是让 CPU 和 CCI 各自维护互不知情的 SRAM tracking。未来适配器应只
提交核心轨 vote，由该耦合器管理 SRAM，不能又并行启动旧的独立双轨循环。

核心约束与行为：

- core 600..1000 mV，SRAM 750..1000 mV，正常目标 core+100 mV，最大差
  250 mV；在全局 SRAM 上限处按原厂规则钳位。
- 按 6250 µV 网格取整；在任何写入前检查全部消费者/约束的可满足性。
- 升降压均分步保持合法电压差，不先把 SRAM 跨大步直接拉到最终电压。
- 每次写入后按原厂 up=12500 µV/µs、down=5000 µV/µs 加 5 µs 等待，
  再读回确认。即使 I/O 报错也等待可能已生效的写入稳定，不立即操作另一轨。
- 不认识的配对、未 resolve 的 peer、异常起始电压、冲突 vote、非运行态
  suspend voltage 编程均拒绝。没有消费者 vote 时保留当前 core 设置。
- 失败即停止，保留已经到达的安全中间电压，不盲目回写最早的电压对。

`scripts/test-mt6853-cpu-supply.py` 编译实际候选 C 源码，以独立规则
逐步检查 **64,155 组**合法起点/目标转换，另覆盖共享 vote、SRAM vote、
边界/取整、配对门禁、每个 API 故障及写入已生效却返回失败的情况。
模型也检查稳定等待早于下一次读取/写入。
这是软件模型与时序门槛，不是物理电压波形测量或实机稳定性验收。

## 3. 修正通用 MediaTek 调频的失败回退风险

后续已继续处理 CPU/CCI 其他切源/PLL 错误路径和原生双轨失败行为；
新增错误状态锁定，未部署，仍未完成固件所有权或实机调频验收。
模型及边界见[电源前三项续作](pecm30-pm-next123-20261203.md)。

检查 `mediatek-cpufreq.c` 发现：末尾降压失败时，原代码直接切换到
intermediate、恢复旧 PLL 高频，再切回，却没有先恢复支持该频率的电压。
双轨操作可能已部分降压，此时直接回高频不安全。

新增 `mtk_cpufreq_restore_freq()`：先成功恢复
`max(旧电压, intermediate 电压)`，再逐项检查切源、恢复 PLL、切回。
任一步失败不继续后续时钟操作；读取实际时钟更新 current_freq，并清除
失败情况下的旧电压缓存，下一次请求必须重新读取。外层仍返回原始降压错误。

`scripts/test-mt6853-cpufreq-rollback.py` 编译实际 helper，注入电压/每次
时钟操作失败，分别模拟失败前未生效和已经生效，检查不会先升频后补压。
该修正只覆盖上述降压失败分支；其他切源/PLL 异常路径仍需在启用完整
DVFS 前继续审查，不将此局部修正扩大为整个 driver 的失效安全证明。

## 4. 构建与验收边界

早期 object smoke build 使用了历史 `out/second`，该目录配置与当前基线
不同，不能作为 #302 配置兼容性证据。随后改用独立目录
`out/pecm30-cpu-dvfs-build`，从真实基线 `linux/out/second/.config` 复制：

- olddefconfig 默认结果仅新增 `MTK_MT6853_CPU_COUPLER=n`。
- 仅在该独立构建目录显式启用候选，配置差异仅为该新项 `y`。
- `W=1` 交叉编译两个目标 object 通过；没有构建/加载新 Image 或模块。
- 原有 `linux/out/second` 的 Image、DTB、config SHA256 保持 #302 原值。
- **113 项 Python 回归通过**，另有新双轨/回退 C 模型和原有 CPUHP、GPU、
  USB PHY C 模型通过。native rollback checkpatch 为 0 errors/0 warnings；
  新 coupler 为 0 errors/1 warning（缺少 SPDX 头，未擅自新增许可头）。

最终只读状态：同一 #302 boot ID、systemd running、零失败系统服务、
CPU0..7 online、ACM configured、WLAN SSH 可用、tainted=0。
CPU 频率/电压与前述实测不变，仍无 cpufreq policies。

下一步先继续确认运行固件的双向交接或可用 offload ABI；在此之前不
启用 AP-owned 候选、不绕过固件所有权门禁，也不恢复未经重新核实的
旧高频 OPP。正常 reboot/poweroff 和需要人工救回的测试继续跳过。
