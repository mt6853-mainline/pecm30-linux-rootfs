# PECM30 EINT / PMIC 中断链路（2026-11-03）

后续真机测试已通过：EINT118、PMIC 中断域和 RTC alarm IRQ 均正常注册，
三次 5 秒报警均收到中断，测试报警已关闭，控制台保持正常。
RTC 年份解释和系统休眠唤醒仍待单独处理。详见
[真机记录](pecm30-eint-pmic-hardware-test-20261103.md)。

用户已经目视确认 GPU 色带、棋盘格显示正常，并要求恢复正常控制台、继续
推进其他驱动。控制台已经恢复，显示测试程序退出码为 0。后续 GPU 自动启动
源码只加载模块和进行离屏校验，保留正常控制台；本轮没有替换发布镜像。

## 修正前的真机基线

此前内核 #50 的原始日志显示：

- pinctrl 报 `Failed to add EINT`。
- PMIC 没有父 IRQ，因而没有建立中断域；RTC 的硬件中断编号 64 没有转换
  为 Linux IRQ，最终 request_irq 返回 `-EINVAL`。
- `/proc/interrupts` 没有 EINT 和 RTC 中断项，RTC 报警 IRQ 不可用。
- RTC 读到 2086 年，时钟年份解释仍待单独核实；本轮没有写 RTC 时间。

原内核只读记录为 `out/device-tests/20261103-eint/old-kernel-baseline.log`。

## 已实现的本地修正

`device-info/runtime-dt/runtime.dts` 与原厂 boot DT 均给出 EINT 寄存器位于
`0x1000b000`，汇总中断为 GIC SPI212，PMIC 父中断为 EINT118、level-high。
固定版本的原厂 MT6853 pinctrl 源码提供了对应的 pin/EINT 表；来源和哈希为
`docs/hardware/pecm30-eint-source-provenance.json`。

旧占位表错误地把所有 GPIO 编号当作同编号 EINT，并把 AP 中断数量写为 203。
原厂表实际为 128 个 EINT：物理 GPIO0–96 可作同编号中断，部分内部信号由
虚拟 pin 表示。**PMIC 的 EINT118 对应虚拟 GPIO208，物理 GPIO118 没有 EINT。**
直接把 PMIC 连接到旧表会误配置物理引脚，因此本轮一并完成以下修正：

- 引入原厂完整的 212 个 pin 描述，保留其 MediaTek 版权及作者信息。
- AP EINT 数量改为 128；消抖周期采用与原厂编码一致的 156、313、625、1250、
  20000、40000、80000、160000、320000、640000 µs 表，复用相同数值的公共表。
- 给 pinctrl 增加缺失的 EINT 寄存器资源，供公共中断驱动建立中断域。
- 原先错误放在 EINT 地址上的 sysirq 节点移至原厂 GIC 第三段指出的
  `0x0c53d668`；本轮保留现有直接 GIC 路由，不切换全平台中断父节点。
- 板级 PMIC 节点增加 EINT118 父中断，由 MFD 中断域为 RTC 等子设备转换 IRQ。
- MFD 在父 IRQ 返回 `-EPROBE_DEFER` 时也延迟探测，避免提前创建缺少中断域
  的子设备。
- 增加 MT6853 GPIO/EINT 绑定。

本轮没有启用尚未核实的 PMIC 按键配置，也没有扩展 GPIO 电气配置寄存器表。
内部 PMIC 中断使用虚拟 pin，不会改变物理 GPIO118 的复用和方向。

## 验证与后续

pinctrl、MFD 对象与板级 DTB 编译通过。完整 pin 表与固定版本原厂表逐项
一致；编译后的 DTB 已核实 GPIO/EINT/sysirq 地址、父中断 phandle 和触发类型。
绑定的 lint、schema、示例检查，以及 pinctrl / sysirq 的实际 DTB 校验通过。
`git diff --check` 通过。

PMIC schema 仍报告共享 `mt6359.dtsi` 中既有的 `#sound-dai-cells` 属性问题；
旧镜像和本轮 DTB 报告一致，没有增加新诊断。引入的原厂 header 保留原排版，
checkpatch 有原厂宏排版检查项；按用户要求使用 `//` SPDX 前缀还会触发 header
注释格式警告，编译没有错误。

证据、源码快照和机器可读状态位于 `out/device-tests/20261103-eint/`。
本节为先前本地验证记录；后续内核 #51 已完成报警 IRQ 真机验证，详见顶部
链接。系统休眠唤醒、RTC 年份解释、PMIC 按键和 MT6360 中断接入仍未完成。
