# PECM30 GPIO 与触摸基础适配：本地构建 #54

日期：2026-11-04。**本轮仅本地开发，没有启动、连接调试或操作手机。**
最新整机实测仍为 #53；#54 的构建和寄存器模拟回归不算硬件功能验证。
后续#55已新增SPI no-flash驱动候选和固件提取，见
[触摸驱动本地记录](pecm30-touch-local-20261104.md)。本文保留#54阶段的状态。

## 完成的驱动改动

在已有 GPIO mux、方向、数据、IES、SMT 支持之上，为 MT6853 pinctrl 补齐：

| 寄存器结构 | 范围 | 接入方式 |
|---|---|---|
| PU / PD | 175 个物理 GPIO | 标准 bias-disable、bias-pull-up、bias-pull-down |
| PUPD / R0 / R1 | GPIO65–76、79–82、119–130，共28脚 | 使用 MTK_PUPD_SET_R1R0_00/01/10/11，选择关闭或电阻组合 |
| 普通驱动强度 | 202 个物理 GPIO | 标准 drive-strength，以 mA 表示 |

移植六张厂商寄存器表，共636项；保留 MediaTek 原版权。继续使用已经核实的
IOCFG 地址，其中 RB 为本机运行时 DT 的 **0x11c30000**，不采用厂商 C 注释中
不符的地址。物理 GPIO0–202 与虚拟 EINT pin203–211 仍明确分开。
虚拟 pin 不接受 pad 上下拉和驱动强度配置。

驱动强度使用主线 `mtk_pinconf_drive_set_rev1/get_rev1`，按现有 pin descriptor 的
DRV_GRP4 进行 mA 与寄存器码换算。3位字段接受2、4、6、8、10、12、14、16 mA；
GPIO119–124 的字段只有2位，因此最高8 mA。厂商表未提供 GPIO151 的驱动字段，
本轮继续返回不支持，没有推测补地址。

部分脚共享驱动字段，例如 GPIO14/15、GPIO119/120/121。配置其中一脚会影响
同组其他脚，不能当作独立电流设置。I²C 增强驱动字段、专用微安档位及 slew-rate
尚未接入，也没有为现有 PMIC 中断和音量下键额外更改上下拉策略。

PUPD/R1/R0 脚需要显式使用101、102、103等选择码；单写布尔 pull-up/down
不能替代其电阻选择。100或 bias-disable 关闭上下拉，不为选择码宣称未经核验的
实际电阻值。绑定说明及示例已同步。

## 按本机证据修正触摸基础配置

`device-info/post-fastboot-boot/dmesg.txt` 的6670–6774行包含实际驱动 probe、
芯片返回 ID、固件选择与加载成功记录，不只依据通用 DT 的 compatible 判断型号。

| 项目 | 已有原机证据 |
|---|---|
| 芯片 / 模组 | Novatek NT36672C no-flash，BOE |
| 总线 | SPI4 / CS0，控制器0x11018000，mode 0，最高9.6 MHz |
| SPI 引脚 | GPIO12=MISO、13=MOSI、97=CLK、98=CS；均 mux2 |
| IRQ / reset | GPIO14，下降沿；GPIO43，低电平复位 |
| 固件路径 | tp/20041/FW_NF_NT36672C_BOE.img |
| 历史固件状态 | 原机 probe 返回 ID 0c 00 00 72 66 03；128 KiB固件加载成功，版本04 |

本地 DTS 新增 SPI、IRQ、reset 三组 pinctrl 定义，移除错误的
`rohm,dh2228fv` / spidev 占位设备。SPI4 暂禁用，避免把触摸芯片当任意 SPI 设备
访问；触摸驱动接入后再启用。因此本轮没有建立主线触摸输入设备。

厂商 DT 的 SPI drive-strength 为原始码4，固定版本厂商
`mtk_pinconf_drive_set_direct_val` 确认直接写寄存器；主线配置使用10 mA，使
DRV_GRP4 换算后的寄存器码仍为4。IRQ 组采用普通 PU/PD 的布尔 pull-up，
没有照抄厂商 DT 的遗留数值11。reset 组只选择 mux，电平时序留给后续驱动管理。
由于 SPI4 禁用，这些触摸组尚未应用到硬件。

**触摸仍未适配完成。**主线现有 `novatek-nvt-ts` 是 I²C 驱动，不能直接绑定这颗
SPI no-flash 芯片。后续还需固件上传、芯片识别、触摸报文、IRQ、面板复位协作及
休眠恢复；当前 SPI 时钟仍是 clk26m 占位，不能据本轮结果认定 SPI 传输速率准确。
原机日志中的供电使用 dummy regulator，不能据此确定真实供电轨或声称供电管理完成。

## 本地验证

- pinctrl 对象、PECM30 DTB、完整 Image 构建通过，内核版本 **#54**。
- pinctrl 的 dt_binding_check、示例编译、实际 DTB 定向 schema 检查通过。
- 对实际 DTB 临时加入3 mA驱动强度、遗留 pull 值11、无效电阻选择104，schema
  均按预期拒绝；只修改临时副本。
- `scripts/test-mt6853-pinctrl.py` 对照固定版本厂商参考，逐项核验12张表，
  包含已有 mux、方向、数据及 IES/SMT 表。
- 主机 C 回归抽取并执行实际 MediaTek 寄存器访问、bias、drive 函数及本机 SoC
  数据。7,738组字段/数值用例核验地址、位位置、相邻位保留和读回；另覆盖全部
  GPIO的上下拉、电阻选择、mA换算、2位限制、共享字段、非法参数无写入、
  GPIO151及虚拟pin拒绝。启用 undefined/bounds sanitizer。
- 编译后 DTB 回读确认四个SPI mux、10 mA属性、IRQ/reset脚、SPI4禁用且没有
  spidev子设备。`git diff --check` 通过。

构建快照与机器可读清单位于
[`pinctrl-local-build/`](../out/device-tests/20261104-peripherals/pinctrl-local-build/)，
包含 Image、DTB、配置、驱动/绑定/DTS副本和验证结果。
没有生成新的boot镜像，也没有覆盖已实测的#53镜像或日常 artifacts。

复现主机回归：

```sh
python3 scripts/test-mt6853-pinctrl.py
```

## 参考来源

厂商仓库固定提交：`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`。

- [MT6853寄存器表](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/pinctrl/mediatek/pinctrl-mt6853.c)
- [厂商pinconf实现](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/pinctrl/mediatek/pinctrl-mtk-common-v2.c)
- [本机运行时DT](../device-info/runtime-dt/runtime.dts)
- [本机原有内核日志](../device-info/post-fastboot-boot/dmesg.txt)

参考文件已缓存至 `out/vendor-mt6853-pinctrl/`。回归脚本验证寄存器参考文件SHA256：
`bd19ca89f19b3a398c16a5ea3479be513a8b286217107496df41f00935a5e36f`。
