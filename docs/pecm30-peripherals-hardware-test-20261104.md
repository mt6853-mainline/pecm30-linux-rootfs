# PECM30 外设真机测试与后续修复（2026-11-04）

PECM30 `PECM30TEST000001` 已通过 `fastboot boot` 临时启动内核 **#52**。
RTC 年份修复及三次闹钟实测通过，MT6360 中断域和11个 ADC 通道正常工作。
测试发现的 MT6360 ADC 单位错误已修正，并在同一设备上热重载模块后复测通过。
随后继续修正 MT6359 AUXADC，并已在后续 **#53** 真机测试中验证；
后续结果见[MT6359真机记录](pecm30-pmic-auxadc-hardware-test-20261104.md)。

## 实测项目

| 项目 | 结果 |
|---|---|
| RTC 日期 | 2026-11-04，与主机当前日期一致，不再报告2086年 |
| RTC 5秒闹钟 | 连续3次通过：4.776、5.000、5.000秒 |
| RTC 用户态事件 | 三次均为0x1a0，包含RTC_IRQF、RTC_AF |
| RTC 子中断 | Linux IRQ150 / PMIC硬件IRQ64，计数0→3 |
| MT6360 PMU中断 | GPIO/EINT10 → Linux IRQ25 → mt6360_irqs |
| MT6360 中断计数 | 启动后和结束均为1，没有持续中断 |
| ADC 模块 | ADC和两个IIO依赖模块加载成功，修复模块热重载成功 |
| ADC 读取 | 修复前、后分别覆盖11通道×10次读取，没有超时或读取错误 |
| 原生 DRM | fbcon / FB62，1080×2400，标称60Hz，未切换测试图 |
| 按键 | PMIC电源/音量上、GPIO80音量下注册；20秒监听窗口无输入事件 |

本轮没有设置 RTC 当前时间；测试结束已关闭测试闹钟。原生 DRM 状态来自内核
和 debugfs，**没有把该状态当作本轮人工观察屏幕正常的证据**。
音量键 IRQ 在其他时段有计数增加，但未同步记录人工操作，不能据此声称三个
实体键已逐一验证。电源键、去抖手感和 suspend/resume 唤醒仍待专门测试。

## 实测发现并修正 MT6360 ADC 单位

原驱动的电压/电流 scale 是1250、2500、6250等微单位系数，却以 IIO 的
mV/mA 单位直接输出，导致按标准接口计算的数值大1000倍。温度 scale 及 offset
也不符合 IIO 的毫摄氏度、先加 offset 再乘 scale 的约定。

修正后电压/电流 scale 分母为1000；芯片温度使用 scale1050mC和
raw offset `-1600/21`，对应厂商公式：

```text
T[mC] = raw * 1050 - 80000
```

依据为同一固定厂商提交的
`drivers/misc/mediatek/pmic/mt6360/pmu/mt6360_pmu_adc.c` 中换算公式，以及
Linux `Documentation/ABI/testing/sysfs-bus-iio` 的单位定义。
新增 `scripts/test-mt6360-adc-scale.py` 直接测试实际回调，覆盖11通道、64种
AICR配置、温度截距和寄存器读取失败。

修复模块在主机和设备上校验同一 SHA256 后加载：
`7bdd0f33fdd2a872f30059ab85db556e0d817e237919da8131235be4796f3b73`。
热重载后读取结果：

| 通道 | 10次采样范围 |
|---|---|
| VBUS / DIV5 | 5062.5–5068.75mV |
| VBUS / DIV2 | 5067.5–5072.5mV |
| VBAT | 4292.5mV |
| VSYS | 4377.5mV |
| IBUS | 97.5–117.5mA |
| IBAT | 0mA |
| 芯片温度 | 31.3°C |

这是寄存器读取和数值合理性验证，没有外部仪表校准。IBAT为0不代表已完成电池
电流、充电状态或电量算法验证；本轮没有修改充电电流、终止电压等充电策略。

## 随后推进 MT6359 AUXADC

本轮原始采样记录中，常规BATADC为22353，阻抗采样VBAT为55120（0xd750）。
厂商 MT6359P 寄存器头文件明确：IMP3的位15是RDY，数据范围为0x7fff。
因此55120必须先去掉RDY位，得到22352，与常规采样一致。

已修改 `mt6359-auxadc.c`：

- MT6358/MT6359 阻抗电压回调按通道有效位数屏蔽状态位。
- scale 分母包含 `分压比的分母 × 2^ADC有效位数`，不再直接返回满量程电压。

对捕获样本，正确换算为 `22352 × 6300 / 32768 ≈ 4297.412mV`。
新测试 `scripts/test-mt6359-auxadc.py` 执行实际回调，验证原始样本、12/15位
分辨率、分压比、旧MT6358路径及超时/复位/错误出口。完整内核 **#53** 构建通过。

上述本地重放之后，**MT6359修复已在#53实机验证通过**，详见后续真机记录。
本地重放真实样本本身不等于新内核上机。
PMIC温度通道还需要单独核实物理单位和校准；IBAT的检测电阻/增益校准、
电池SOC和NTC温度曲线也没有完成，不能将ADC电压读取写成完整电池驱动支持。

## 分区与测试结束

临时内核没有挂载手机存储分区。结束时启动相关分区哈希与原始基线一致：

- boot / sdc52：`583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550`
- lk / sdc50、lk2 / sdc51：
  `cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15`

通过停止已核实身份的测试看门狗喂狗进程，设备返回 Android。确认型号和启动
完成后，执行 `adb -s PECM30TEST000001 shell 'sync; reboot -p'`，返回0。
ADB/fastboot退出，但同一USB口仍有`0e8d:20ff`、同一序列号的HID接口。
因此 **关机请求已执行，完整断电未获确认**；与上一轮情况一致。

首次fastboot传输遇到USB断开，第二次传输及临时启动成功；两次日志均已保留。
内核日志包含既有bootloader参数和未适配外设等提示，不能说整个系统“没有任何
警告”；本轮未观察到panic、Oops或ADC读取错误。

## 证据与镜像

`out/device-tests/20261104-peripherals/ram-01-peripherals/` 为实际启动的测试目录：

- `initial-hardware.log`、`rtc-alarm-test.log`、`idle-input-watch.log`
- `adc-initial.log`、`adc-repeat.log`、`adc-units-fixed.log`、`adc-fixed-repeat.log`
- `adc-fixed-measurements.json`、`final-hardware.log`、`validation-state.json`
- `mt6360-adc-units-fixed.ko`、`adc-units.patch`、`adc-fixed-upload.log`
- `return-to-android.log`、`poweroff-state.json`、Android关机日志

ram-01的boot.img内含修复前ADC模块；实测过程将修复模块加载到RAM。
`ram-02-peripherals-adc-units/boot.img` 包含已修复的ADC模块和同一#52内核，
供复现使用。**ram-02这个完整打包镜像没有再启动过**，模块通过ram-01的热重载
实测；manifest已记录这个区别。
#53的MT6359修复独立保存在`pmic-auxadc-local-build/`，不与上述已验证镜像混用。
