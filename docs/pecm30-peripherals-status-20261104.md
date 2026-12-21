# PECM30 外设适配进展（2026-11-04）

本轮完成按键接线修正、MT6360 PMU 中断/ADC 接入、MT6853 GPIO 输入配置，以及
MT6359 RTC 年份转换修复。最初完成本地构建和回归后，已按用户后续指令进行了#52真机测试；
RTC和MT6360 ADC实测结果、单位修复及仍待验证项目见
[真机测试记录](pecm30-peripherals-hardware-test-20261104.md)。
随后新增的MT6359 AUXADC修复也已在#53完成真机验证，三条电池电压采样路径各20次读取一致，
详见[MT6359真机记录](pecm30-pmic-auxadc-hardware-test-20261104.md)。
未使用flash命令，未设置硬件RTC时间；测试后关机请求已执行，完整断电未确认。
后续#54已在本地补齐GPIO上下拉、普通驱动强度及触摸引脚准备，尚未实机测试，
见[GPIO与触摸基础本地适配](pecm30-pinctrl-local-20261104.md)。

## 按实际硬件确定接线

以 `device-info/runtime-dt/runtime.dts` 为板级依据，该文件的固件序列号是
`PECM30TEST000001`。通用 OPPO MT6853 DT 中的部分 GPIO 数值与 PECM30 不同。

| 功能 | PECM30 接线 | 本轮实现 |
|---|---|---|
| 电源键 | MT6359P PWRKEY | PMIC 按键驱动，KEY_POWER |
| 音量上键 | MT6359P HOMEKEY | PMIC 按键驱动，KEY_VOLUMEUP |
| 音量下键 | GPIO80，低有效 | gpio-keys，32 ms 去抖 |
| MT6360 PMU IRQB | GPIO10，低有效 | 电平低触发，建立 MFD 中断域 |
| MT6360 PD_IRQB | GPIO9，低有效 | 正确记录接线，TCPC 节点暂禁用 |
| MT6359 RTC | PMIC RTC IRQ64 | 继承上一轮已实测的中断路径，修正年月转换 |

厂商 `kpd.c` 在 `kpd-sw-rstkey == KEY_VOLUMEUP` 时使用 PMIC HOMEKEY，不请求
GPIO1 音量上键，并关闭矩阵扫描。因此删除此前的矩阵音量上键映射，禁用矩阵
keypad，避免重复/错误上报。PMIC 子节点按 power、home 排序，匹配现有驱动索引。

新增 `mediatek,mt6359p-keys` 匹配数据，沿用已核实的 TOPSTATUS `0x2a`、
PWRKEY 位1、HOMEKEY 位3，以及 PSC_TOP_INT_CON0 `0x910` 的按下/松开中断位。
主兼容串选择 P 型数据，`mediatek,mt6359-keys` 后备串用于现有 MFD 子节点匹配。

MT6359P 的长按复位通过 CPSWKEY `0xa3a` 解锁（`0x4729`），使用 STRUP_CON12
`0xa12` 的位12–15；通用按键驱动的 TOP_RST_MISC 配置不能直接套用。本轮 P 型
数据不提供该通用复位寄存器，因此按键 probe 保留固件长按复位策略。
绑定禁止对 P 型指定 `mediatek,long-press-mode` 和 `power-off-time-sec`；
没有声称实现 Linux 可配置的长按复位。其他旧兼容串的行为保持原样。

## GPIO 输入寄存器

从固定版本厂商 pinctrl 源码移植完整 IES、SMT 表，各覆盖 GPIO0–202，共406项。
保留 MediaTek 原版权。只添加已核实的输入使能/施密特触发支持，不引入未经核实
的上拉、下拉或驱动强度配置。

新增8个 IOCFG 寄存器区，GPIO 和 EINT 仍在各自位置，EINT 位于 reg 列表最后：

| 区域 | 地址 |
|---|---|
| GPIO / iocfg0 | 0x10005000 |
| IOCFG_RB | **0x11c30000** |
| IOCFG_RM | 0x11c20000 |
| IOCFG_BM | 0x11d10000 |
| IOCFG_BL | 0x11d30000 |
| IOCFG_BR | 0x11d40000 |
| IOCFG_LM | 0x11e20000 |
| IOCFG_RT | 0x11ea0000 |
| IOCFG_TL | 0x11f30000 |
| EINT | 0x1000b000 |

每区大小0x1000。RB 使用 PECM30 运行时 DT 的0x11c30000，厂商 C 文件注释中的
0x11c00000不作为地址依据。为 GPIO10、GPIO9、GPIO80 分别定义 GPIO mux、输入
使能和施密特触发 pinctrl 状态；GPIO9 的状态随禁用的 TCPC 保持不启用。

## MT6360

PMU 接入 GPIO10 中断后，现有 MFD 为充电器、ADC、稳压器分发硬件中断。
添加 `mediatek,mt6360-adc` 节点和模块配置，使用现有主线驱动。
IRQB 的低有效方向由厂商 falling-edge IRQ 代码及主线 MT6360 绑定交叉核实；
主线 regmap IRQ 路径使用 level-low，避免遗漏持续有效的 IRQB。

**保留 `regulator` 单数节点名**：当前 `mt6360-regulator.c` 的
`regulators_node` 明确查找该名称；不能只按 MFD 绑定示例重命名，导致供电约束丢失。
本轮没有改动任何已有电源轨电压或开关约束，也没有增加电池充电电流/终止电压设置。

TCPC 记录 GPIO9/PD_IRQB，但 `status = "disabled"`。USB 仍使用此前已验证的强制
设备模式。后续要把 USB role switch、VBUS/OTG 控制和充电策略连通后，才能启用
TCPC。运行时厂商 PD 数据为5V/1.5A source，以及两个5V/2A、5V/3A sink条目；
本轮未将这些厂商条目直接声明为已支持的主线 PD 能力。

## RTC 年份

原驱动把原始年字段直接解释为自1900年起的年份，再由 RTC core 用128年范围
平移到1968年后的窗口。这与本机厂商固件“原始年0对应1968年”的编码不同，导致
2086年及日期偏移。

新增 MT6359 专用 RTC 数据：`year_offset = 68`。时间和闹钟的读取均加68，写入均
减68；声明1968-01-01至2095-12-31范围，不再使用旧的循环范围偏移。旧 MT6358、
MT6397 等数据保持原范围逻辑。写时间/闹钟同时避免原地修改调用者的月份/星期。
本机已有 `mediatek,mt6359-rtc` 主兼容串，无须修改共用 mt6359.dtsi。

修复只改变编码解释，本轮未向手机写 RTC。仍需后续实机核对日期及短时闹钟。

## 本地验证

记录目录：`out/device-tests/20261104-peripherals/`。
本地构建快照、配置、DTB、三个模块和 SHA256 清单位于该目录的 `local-build/`；
它们尚未打包为 boot 镜像。

- 驱动对象、PECM30 DTB 和完整 Image 构建通过；内核版本为 **#52**。
- ADC、industrialio-triggered-buffer、kfifo_buf 三个模块构建和 modpost 通过。
  首次只构建 ADC 时缺少 IIO 模块符号，补齐依赖后已解决。
- pinctrl、PMIC keys 的 `dt_binding_check` 和示例检查通过。
- 编译后 DTB 的相关 schema 检查没有新增错误；共用 mt6359.dtsi 上已有的
  `#sound-dai-cells` MFD 绑定警告仍存在，保存在 `dtb-schema.log`。
- 对 P 型按键添加不支持的长按配置，schema 按预期拒绝，记录见
  `schema-negative-keys.log`。
- `scripts/test-pecm30-rtc.py` 编译并执行实际驱动函数：验证全部128年、闰日、
  1968/2095边界、2026回归、跨年读数重试、时间/闹钟往返、旧型号范围和所有
  regmap 调用失败出口，启用 undefined/bounds sanitizer。
- `scripts/test-pecm30-pmic-keys.py` 执行实际初始化和 IRQ 函数：验证两键全部
  debounce 位组合、四个按下/松开 IRQ、输入键码、P 型不读写长按复位配置，
  以及旧兼容串原有行为，同样启用 sanitizer。
- 对照厂商表逐项验证全部406个 IES/SMT 字段；对照本机运行时 DT 核验10个
  寄存器区，并回读最终 DTB 的键码、GPIO、中断和 ADC 节点。
  证据和源文件 SHA256 在 `hardware-source-audit.json`。
- `git diff --check` 通过。

可复现配置增量为 `scripts/configs/pecm30-peripherals.config`；在已验证 PECM30
配置上合并并运行 olddefconfig。当前构建已启用 ADC 为模块。模块需要连同上述
两个 IIO 依赖一起放入后续测试 initramfs。未覆盖 `artifacts/boot-mainline.img`。

## 后续实机验证

1. 只在 PECM30 `PECM30TEST000001` 上临时 RAM 启动，保留硬件 watchdog 返回机制。
   确认原生 DRM 正常控制台仍显示，默认60Hz，面板不超过90Hz，不自动显示测试图。
2. 读取 RTC 当前日期与系统基准比较，不自动写时钟；重复上一轮短时闹钟测试。
3. 观察 PMIC/MT6360 父中断空闲计数，确认没有中断风暴；检查各子驱动 probe。
4. 有人操作时检查三个实体键的按下/松开与去抖。不要用长按强制重启代替普通按键
   测试，固件复位配置的保存已由本地无写入回归覆盖。
5. 加载 ADC 和 IIO 依赖后读取 VBUS/VBAT/温度等通道，核对量程、单位和合理性；
   充电策略和电池状态仍需后续适配，不能把“ADC 可读”写成“充电适配完成”。

## 参考来源

厂商仓库 `Osilvfe/android_kernel_oppo_mt6853`，固定提交
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`：

- `drivers/pinctrl/mediatek/pinctrl-mt6853.c`
- `drivers/input/keyboard/mediatek/kpd.c`
- `drivers/input/keyboard/mediatek/mt6853/hal_kpd.c`
- `drivers/misc/mediatek/include/mt-plat/mt6853/include/mach/upmu_hw.h`
  （头文件实际为 MT6359P 定义）
- `drivers/misc/mediatek/rtc/mtk_rtc_common.c`
- `drivers/misc/mediatek/pmic/mt6360/pmu/mt6360_pmu_irq.c`

已下载参考文件保存在 `out/vendor-mt6853-pinctrl/` 和
`out/vendor-mt6853-peripherals/`；具体 SHA256 见审计 JSON。
