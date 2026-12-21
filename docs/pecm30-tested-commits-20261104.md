# PECM30 已实测改动分批提交（2026-11-04）

仓库：`linux/`，分支：`mt6853-v7.3`。本次创建15个本地提交，没有推送。
作者与Signed-off-by均为 `Osilvfe <osilvfe@gmail.com>`。

| 序号 | 提交 | 内容 |
|---|---|---|
| 1 | `1f956b23defe` | pinctrl: mediatek: add MT6853 GPIO and EINT support |
| 2 | `d8b574fd06e3` | pmdomain: mediatek: add MT6853 MFG and retained display domains |
| 3 | `48f4f2ff385d` | clk: mediatek: add MT6853 display, GPU and SPI clocks |
| 4 | `918df28ae2c5` | phy: mediatek: add MT6853 MIPI DSI transmitter |
| 5 | `9f1aba13cb62` | soc: mediatek: add MT6853 display routing and mutex data |
| 6 | `4aad252dde96` | drm/mediatek: support the MT6853 DSC display pipeline |
| 7 | `7f53d9c59328` | drm/panel: add the PECM30 BOE NT36672C panel |
| 8 | `71c86eacd2a2` | drm/panfrost: release MT6853 clock power domains at runtime suspend |
| 9 | `9613b955a260` | mfd: mt6397: defer probe until the parent interrupt is ready |
| 10 | `84fd01ae8fcc` | rtc: mt6397: decode the MT6359 firmware year epoch |
| 11 | `f18bdb8e319e` | Input: mtk-pmic-keys - support MT6359P without changing reset policy |
| 12 | `8a73b47f2db9` | iio: adc: mt6360: correct voltage, current and temperature units |
| 13 | `1306c1fb4cb2` | iio: adc: mt6359: account for resolution and mask impedance status bits |
| 14 | `bf7ea7177142` | Input: add the Novatek NT36672C SPI no-flash touchscreen |
| 15 | `777e625ece58` | arm64: dts: mediatek: wire verified PECM30 display and peripherals |

每个提交正文列出对应实测范围。底层驱动包含正常生命周期与寄存器数据，并未声称每个GPIO、全部时钟/频点或所有错误分支均已上机。
最新触摸证据见[触摸实测](pecm30-touch-test-20261104.md)，总状态见[硬件状态](../HARDWARE_STATUS.md)。

保留在工作区、未提交：

- JDI面板驱动/绑定及对应Kconfig修改。
- 显示PWM兼容项和设备树节点。
- MT6360 USB-C/PD节点及GPIO9 pinctrl组。

共享Kconfig和设备树通过仅修改Git索引分开暂存，工作区原文件内容没有回退或重写。
提交前保存了68个原始改动文件的SHA256，提交后逐个确认内容未变。

根目录不是Git仓库；`HARDWARE_STATUS.md`、`docs/`、`scripts/`和`out/`在本次内核提交之外。
它们仍保留在当前工作区；没有初始化新仓库，也未将固件、镜像或原始大日志加入内核历史。

提交计划、完整哈希与核验记录位于 `out/tested-commits-20261104/`。
