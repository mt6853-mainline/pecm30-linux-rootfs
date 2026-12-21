# PECM30 基带：电源/时钟平台层与 LK 状态交接

日期：2026-12-04。承接[本轮 LK 启动记录恢复](pecm30-modem-lk-export-20261204.md)。

后续：[ATF 只读查询与 BROM 前置条件](pecm30-modem-brom-20261204.md)。
已热加载只读诊断：四项 BROM flags 为 0，未通过交接门禁；找到本机 Android
供电记录并确认当前 VRFDIG off。BOOT_STATUS 实际写寄存器，未将它当作只读查询。

## 当前结论

**完成默认不启用的 MD 冷态电源路径、CCIF/DPMAIF 时钟描述和 #304 本地构建；
实机只读确认，LK 留下的 MD 电源实际上仍为 ON，不能直接按冷启动接管。**

#304 尚未部署，设备继续运行 #303 和 LK 导出诊断 DT，boot ID 仍为
`4d4eea5d-b026-405d-ba83-7df0da5a8083`。本轮没有重启、刷分区、改变供电、
切换 USB role、发送 SMC 或访问 MD/CCIF 寄存器、NV、SIM 和蜂窝业务。
仅上传了只读脚本；没有部署模块或启用 MD domain。

证据目录：`artifacts/pecm30-modem-platform-20261204/`。

## 实机：电源已开，不等于 MD 已完成启动

新增 `scripts/pecm30-modem-platform-read.py`。要求显式
`--inspect-ap-registers --expect-boot-id`，校验板型、固定 serial、boot ID、
DT 精确地址/大小/compatible、地址转换和 System RAM 非重叠后，才只读映射
TOPCKGEN、INFRACFG 和 SPM 三个 AP 侧页面，只复制白名单中的 15 个寄存器。
没有映射 `0x10209000/0x1020a000` 或任何 DPMAIF/MD 侧窗口。

`live-ap-registers.json` 两轮采样一致：

| 项目 | 读数 | 能证明的状态 |
| --- | --- | --- |
| SPM PWR_STATUS / 2ND | `0xf83d0b43 / 0xf83d0b43` | MD bit0 为 1 |
| MD1_PWR_CON | `0xd` | PWR_ON、PWR_RST_B 为 1 |
| MD_EXT_BUCK_ISO_CON | `0` | 两项外部 buck isolation 未置位 |
| MD top/VDNR bus protection | `0xe768100e / 0xf0000000` | MD 对应 protection 均未置位 |
| MD_SRCCLKENA | `0x01000000` | Linux 尚未配置原厂要求的低八位 `0x21` |
| AXI / DPMAIF mux | index 2 / 3 | 分别选 mainpll_d7_d2 / mainpll_d4_d2 |
| DPMAIF TOP gate | bit31 = 0 | TOP gate 未关闭 |

这些是电源/门控状态，不是 BROM PASS、CPU 正在执行、固件认证通过或无线
业务可用的证明。也没有因此放开 CCIF MMIO 访问。

原厂 `modem_sys1.c:md_cd_start()` 首次启动先调用 `md_start_platform()`；
MT6853 实现轮询 `MD_POWER_CONFIG/MD_CHECK_DONE`、取 CHECK_FLAG/BOOT_STATUS，
然后关闭继承的 MD 电源，才进入正常 power-on、MPU 和 kernel boot-up 流程。
因此下一项是**有 ATF ABI 依据的 LK→Linux 所有权交接**，而不是直接对
当前 ON 状态再次执行冷启动，或借用没有获得过的 CCF 引用执行 unprepare。

## 代码：冷态 MD 电源序列

`linux/drivers/pmdomain/mediatek/mt6853-md-power.h` 实现独立低层序列，由
SCPSYS 的新 MT6853 专用 capability 选择；其余 SoC/既有域保持原路径。
power binding 在既有 0..7 后追加 MD=8，没有重排既有 ID。

- 上电前仅检查 cold/off、reset asserted、buck isolation 与两组 protection；
  任一不符返回 `-EBUSY`，不写寄存器。本轮实测继承状态也已加入拒绝测试。
- 上电依次解除 buck isolation bit0/1、置 PWR_RST_B、置 PWR_ON、等待
  主 PWR_STATUS bit0，再依次释放 VDNR/top protection。与原厂一样，
  release 不等 clear ACK，且不操作 PWR_ON_2ND、SRAM PDN 或普通域隔离位。
- 下电依次 assert top/VDNR protection 并等待 ACK，清 PWR_ON 并等待 off，
  再置 buck isolation bit0/1，最后清 PWR_RST_B。不是通用 modem helper
  中先 isolate/reset 再等待 off 的顺序。
- 每项 regmap 访问检查错误，所有 ACK 等待有一秒超时。上电失败仅执行
  一次受控回滚；回滚/下电失败即锁止后续 power 操作并要求保留 owner
  资源直到重启，不继续猜测硬件状态或自动重试。
- 只有本 helper 成功获得的电源状态才能被其 power-off；拒绝关闭继承状态。

**正式 DTS 没有新增 MD domain 节点或消费者，所以该路径目前不会注册和执行。**
它不是完整 CCCI 驱动，也不是已验收的 MD 电源闭环。PMIC、电压、TOP clock
mode、MD_SRCCLKENA、SPM source-clock、flight mode、ATF/MPU 仍须由明确的
MD owner 按外层顺序管理。专用域拒绝私自配置 supply/clock，避免通用清理
绕过故障锁止。不能只加一个 DT 节点就把它当作可安全使用的基带驱动。

## 代码：CCIF/DPMAIF 时钟

clock binding 只追加 ID。新增：

- TOP AXI、DPMAIF mux、输出 alias 和所需 PLL 分频支路。
- CCIF0/1/2 AP/MD、CCIF4/5 MD、DPMAIF_MAIN 和 CLDMA_BCLK 共十个 gate；
  下游 DT 证实 `infra-dpmaif-blk-clk` 对应 CLDMA_BCLK，不能按名称猜门控。
- CCIF/CLDMA 使用实际 `axi_ck` parent，DPMAIF 使用 `dpmaif_main_ck`。

新 mux 不向上游传播 set_rate，也不允许按频率请求自动 reparent；未调用
set_rate/set_parent 或启用 gate。现有 CONNSYS 使用的 CCIF4_AP 分支未改。
共享 PLL 仍是已有的只读实现，保留 `clk_ignore_unused`，并未完成时钟清理。

AXI 的有效 slot6 仍按原厂保留为 osc_d4→ulposc；当前没有实现 ulposc 根源，
没有伪造其频率或把该槽替换为晶振。本次实机 slot2 不依赖它，但不能声称
所有低功耗 parent 已完整支持。

## PMIC 命名陷阱

用户已有 OPPO 下游源码快照 commit
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`，本地 origin 为用户镜像
`https://github.com/Osilvfe/android_kernel_oppo_mt6853.git`，没有新下载第三方源码。

其 `mt6853_defconfig` 选择 MT6359P + MT6315：`vmd1_pmic_setting_on()`
会走 MT6315 S3 设置，并恢复 MT6359P VPU/VRFDIG 的记录值。
MT6853 分支恢复 S3 vbuck4 后再恢复 vbuck1；不是直接套普通 MT6359 的
VMODEM + VSRAM_MD 设置，更不能把 MT6359 的 GPU SRAM 轨接给 MD。

当前 DTS 将 S3 vbuck1/3/4 命名为 vproc_vpu/vproc_md/vproc_gpu，实机分别
读到 825/775/825 mV；这些 Linux 名称不是板级接线证据。此次没有修改名称、
请求电压或接入 MD supply。需要以原机的配置/运行证据进一步确认，而不是
按看似对应的 `vproc_md` 名字直接绑定。

## 构建与验证

独立构建目录 `out/pecm30-modem-platform-20261204/kernel`，从 #303 reflink
复制，配置仅改变 LOCALVERSION。完整 Image、modules 和板级 DTB 编译通过，
日志无 warning/error；实际 generated UTS_VERSION 为 #304。

```text
release: 7.3.0-modem-platform-20261204-00055-g3eb8974ab7f6-dirty
Image SHA256: 4738cf65460eaa07cdc45d73b5533dc8e6001e72b988c2c1c788d97c4edbb188
```

未打包/启动该内核、未向 rootfs 安装它的模块。#303 Image 和两个既有 boot
镜像的散列不变；新模块 vermagic 与新 release 匹配，不混用 #303 模块。

| 本地检查 | 结果 |
| --- | --- |
| 新平台测试 | 12 个 Python 用例通过，含真实 C helper 的 102 项 trace/失败路径检查 |
| bootinfo/MPU 与新板级 DTB | 44 项通过 |
| LK reader 与已部署诊断 DTB | 10 项通过 |
| rootfs / PM audit | 10 / 15 项通过 |
| git diff --check / Python 编译 | 通过 |

C 测试替换 regmap API，验证真实 helper 的访问顺序、API 错误、ACK 缺位、
超时、单次回滚、重复请求拒绝与 fault latch，不模拟实际电气状态、regmap
内部事务、真实一秒时延、ATF 或 genpd core，不能代替实机电源验收。

另尝试了旧 `test-mt6853-power-domains.py`，它仍是六域历史夹具，当前既有
CONN/AUDIO 描述缺少其 host stub 所需的 MT8192 常量，编译未通过。
没有将该旧测试计为通过，也没有为本轮任务顺带重写旧夹具。

下一阶段：确认 ATF 只读 BROM/status 请求和 PMIC 真实映射，设计不会错误
归还时钟/电源引用的首次交接；完成后再启用 domain/CCIF owner、受控 release
和 HS1/HS2。FS/RPC、AT/SIM、注册、通话与数据仍分别未验收。
