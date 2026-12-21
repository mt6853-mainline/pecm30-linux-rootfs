# 传感器总线定位（PECM30 / MT6853）

整理日期：2026-11-19。内核 #194 及随后的 DT 实验。

> **2026-11-23 更正：** 本文第二轮得出的“AP SPI2 上没有 LSM6DSM、必须等
> SCP 上线”结论已被推翻。实测表明 LSM6DSM 就在 AP SPI2 上，使用 **SPI
> mode 3**，`WHO_AM_I(0x0f) = 0x6a`；mainline 已用 `st,lsm6dsm` +
> `st_lsm6dsx` 驱动，IIO 加速计/陀螺仪与 104 Hz FIFO/IRQ 均通过。
> 详见 [pecm30-imu-lsm6dsm-bringup-20261123.md](pecm30-imu-lsm6dsm-bringup-20261123.md)。
> 下文保留为历史排查记录，与最终结论冲突的段落已就地标注。

> **MMC5603 后续修正：** 本文中的 400 kHz、16 位原始值和未校准结论均已过时。
> 当前 20 位解码、SET/RESET、硬磁圆心、方向矩阵及 100 kHz I²C1 状态见
> [pecm30-mmc5603-magnetometer-20261123.md](pecm30-mmc5603-magnetometer-20261123.md)。

## 结论先行

| 器件 | 总线 | 地址 | 证据 |
|---|---|---|---|
| MMC5603（磁力计） | **AP i2c1**（0x11d20000），pad GPIO99/100 | 0x30 | 读寄存器 0x39 得 0x10（MMC56x3 `PRODUCT_ID`） |
| STK33502（光感+距离） | **AP i2c1**，同上 | 0x46 | 单字节读有 ACK；EE 配置里 `light_1/proximity_1` 同为 0x46 |
| LSM6DSM（加速度+陀螺） | **未定位** | 0x6a/0x6b | 所有 AP 控制器 0x03..0x77 扫描均无应答 |

## 关键突破：pad 被复用给了 SCP

`pinctrl-mtk-mt6853.h` 的 pin 表里，GPIO99/100 有多组功能：

```
99  GPIO99  | 0:GPIO99, 1:SCL1,  2:SCP_SCL0, 3:SCP_SCL1, 7:DBG_MON_B7
100 GPIO100 | 0:GPIO100,1:SDA1,  2:SCP_SDA0, 3:SCP_SDA1, 7:DBG_MON_B8
103 GPIO103 | 0:GPIO103,1:SCL3,  3:SCP_SCL1
104 GPIO104 | 0:GPIO104,1:SDA3,  3:SCP_SDA1
115 GPIO115 | 0:GPIO115,2:SCL10
116 GPIO116 | 0:GPIO116,2:SDA10
117 GPIO117 | 0:GPIO117,2:SCL11
118 GPIO118 | 0:GPIO118,2:SDA11
141 GPIO141 | 0:GPIO141,1:SCL9
142 GPIO142 | 0:GPIO142,1:SDA9
```

开机后（LK 遗留状态）读 mode 寄存器 `0x100053c0` = `0x11122111`，即
pin97=1、pin98=1、**pin99=2、pin100=2**、pin101=1、pin102=1、pin103=1。
也就是说传感器集群的两根线被 mux 成了 **SCP_SCL0/SCP_SDA0**，信号路由给
SCP 的 sensor hub，AP 侧 i2c1 拿不到总线，这也解释了此前"扫 i2c1 必挂死"
的现象（控制器有 START、永远等不到中断）。

把 pad 改回 mode 1（SCL1/SDA1）后总线立刻活了：

```
i2c1 0x30 reg 0x00: 00          # ACK
i2c1 0x30 reg 0x39: 10          # MMC5603 product id
i2c1 (funcs=0x0efe0009): 0x30 0x46
```

因此板上 **SCP 的 i2c 0 号总线物理上就是 AP 的 i2c1 控制器**，厂商 EE 配置里
`i2c_num = 0`（mmc5603、stk33502）与此一一对应。

## 落地改动

`mt6853-pecm30.dts`：

* 新增 `i2c1_pins`（`MTK_PIN_NO(99)|1`、`MTK_PIN_NO(100)|1`，drive 4，
  打开 schmitt），避免依赖 bootloader 留下的 SCP mux。
* `&i2c1` 改为 400 kHz、`status = "okay"`，挂 `magnetometer@30`
  （`memsic,mmc5603`）与 `light-sensor@46`（`sensortek,stk33502`，
  EINT11 下降沿，与 EE 配置 `eint_num = 0x0b` 一致）。
* 实验性：`vcamio`/`vfe28` 加 `regulator-always-on`，用于排查"相机总线上的
  IMU"假设（见下）。

## 已被排除的候选（全部实测）

| 控制器 | pad | 实测结果 |
|---|---|---|
| i2c0 (0x11e00000) | GPIO97/98 mode1 | 0x03..0x77 全 NACK（总线正常、外部上拉在） |
| i2c1 (0x11d20000) | GPIO99/100 mode1 | **0x30、0x46 应答**；无 0x6a |
| i2c2 (0x11d21000) | GPIO101/102 mode1 | 全 NACK，打开 vcamio 后依旧 |
| i2c3 (0x11cb0000) | GPIO103/104 mode1 与 mode3(SCP_SCL1) | 全 NACK |
| i2c3 备用 pad | GPIO24/26 mode3(SCP_SCL1) | 全 NACK |
| i2c3 备用 pad | GPIO109/110 mode3(SCP_SCL1) | 全 NACK |
| i2c4 (0x11d22000) | GPIO105/106 | 0x52/0x54/0x5a（相机侧器件，非 IMU） |
| i2c5 (0x11d00000) | GPIO107/108 | 0x1a/0x34/0x4e/0x64 = subpmic(MT6360) |
| i2c10 (0x11015000) | GPIO115/116 mode0（无上拉） | 寄存器可读写，传输超时 |
| i2c11 (0x11017000) | GPIO117/118 mode0（无上拉） | 同上 |
| GPIO 电源脚 | 128/132/134/135/139 逐个拉高 | i2c3 仍无器件 |

## 仍未解决（2026-11-19 当时状态；已被 2026-11-23 结论取代）

LSM6DSM 在 EE 配置里是 `gsensor_2: sensor_name=4, i2c_num=2, eint_num=3`。
若沿用 `i2c_num = AP i2c(n+1)` 的规律，i2c_num=2 应落到 AP i2c3，但该总线
（含其三种 SCP 备用 pad）全部无应答。剩余可能：

1. IMU 挂在 SCP 的另一条内部总线（SCP SPI0/1/2，GPIO16..27 一组 SCP_SPI 复用）；
2. IMU 供电/复位由 SCP 经 pwrap 直接控制，AP 上电顺序里缺这一路；
3. `i2c_num` 在 SCP 侧是独立编号，与 AP 控制器不呈线性关系。

补充实测（2026-11-19 晚）：

* GPIO16..23 的 mode 全是 7（DBG_MON_*），**不是** SCP_SPI0/1；只有
  GPIO24..27 是 mode 2（SCP_SPI2_CK/CS/MO/MI），即 SCP 只用了一条 SPI 通道。
* GPIO3（EE 配置里 gsensor 的 EINT3）为输入且低电平，无法据此判断器件是否供电。
* 用 AP 的 spi2（0x11012000）驱动 GPIO24..27（mode 2）并挂 spidev，读
  WHO_AM_I(0x0f) 与 0x00..0x08 全为 0x00：**spi2 上没有 LSM6DSM**（或 MISO
  根本没接到这颗控制器）。
* **更正前一轮的错误**：mode 寄存器按每 8 个 pin 一个 32 位字排列，
  pin103 在 `0x100053c0` 的 nibble7，pin104 在 `0x100053d0` 的 nibble0。
  之前只写 `0x100053d0` 并没有改到 pin103，因此"SCP_SCL1 无器件"的结论
  无效，需要按 99/100→i2c10、103/104→i2c11 的对应关系重测。

补充实测（2026-11-19 第二轮，收尾）

* **spi2 那次测试本身是错的**：GPIO24..27 的 mode 2 是 `SCP_SPI2_*`
  （SCP 的 SPI），AP 的 spi2 需要 mode 1（`SPI2_CLK/CSB/MO/MI`）。
  用 `devmem 0x10005330 32 0x11011111` 把 24..27 改回 mode 1 后重测
  `pecm30-spi-read /dev/spidev2.0 0x0f` 与 `0x00..0x08`，**仍然全 0x00**，
  说明 AP spi2 上确实没有 LSM6DSM。

  > 2026-11-23 更正：这段结论错误。真正原因是当时使用 SPI mode 0；
  > 同一硬件、同一 pad，改用 **mode 3** 后 `WHO_AM_I` 立即返回 `0x6a`。
  > 另外 runtime PM 的 `suspended` 也不是根因，成功读取时它仍然是
  > `suspended`。
* **pad 电平判定**（GPIO 输入读到的是 pad 真实电平）：
  DI 寄存器换算 = `0x10005000 + 0x200 + (pin/32)*0x10`，bit = pin%32。
  把 24..27 设成 GPIO（`0x10005330 = 0x11010000`）后：
  * `0x10005200`（pin0..31）= `0x02a09e16` → pin24=0、pin25=1、pin26=0、pin27=0；
  * `0x10005230`（pin96..127）= `0x0007fffe` → pin97..114 全为高（I2C 上拉在），
    pin115..118（SCL10/SDA10/SCL11/SDA11）全为低，与"无上拉"一致。
  pin24/26 没有上拉，而真正的 I2C 总线（99/100 等）都是高电平 →
  **24/26 上没有 I2C 器件**。
* **SCP 固件才是所有传感器的驱动方**：`scp1.img` 里有
  `drivers/common/i2c/v1/src/i2c-mtk.c`（`[I2C-SCP]` 字符串）以及
  `mmc5603 / stk33502 / lsm6dsm / lsm6dso / bmi2 / akm09918` 的全部驱动符号，
  而 SCP 只有 `i2c0`、`i2c1` 两条总线。磁力计能读，是因为它和 SCP 共用
  99/100 这对 pad，AP 抢过来即可；IMU 不在任何 AP 可驱动的 pad 上。
* **结论（已被 2026-11-23 实测推翻）**：当时认为 LSM6DSM 只可能在 SCP
  独占的通道上，并把“让 SCP 在 Linux 上跑起来”当成前置条件。最终结果
  是 AP SPI2 直接可用，SCP 不是 IMU 的前置条件。SCP/CHRE 仍可用于其它
  传感器或长期统一的 sensor hub 方案，但不再是 accel/gyro 的阻塞项。

下一步：抓 Android 侧 `dmesg | grep -i i2c`（SCP 会打印
`[I2C-SCP] ... try to enble i2c CG:0x%x`）确认 SCP 实际打开的 CG/通道，
必要时用 IDA 分析 `scp1.img`（tinysys/RV55）的 `drivers/common/i2c/v1/src/i2c-mtk.c`。

## 其它实测记录（本轮）

* Android 侧 regulator 全表已存 `reference/notes/pecm30-android-regulators-20261119.txt`；
  与 mainline 相比只差 `vs2`（1350 vs 1400 mV）等 Display/DRAM 项，
  由此可以确认**传感器供电不在 MT6359 的常规 regulator 上**。
* Android 侧 `/sys/bus/i2c/devices` 里没有任何 sensor 从设备，说明 sensor 全部
  走 SCP，AP 只看到空的 i2c-0/i2c-1/i2c-9/i2c-10/i2c-11。
* `CONFIG_MMC5603` 在本树（`linux/drivers/iio/magnetometer/`）**没有对应驱动**
  （只有 mmc35240/mmc5633/mmc5983），需要补上游驱动或自写最小 IIO 驱动。

## MMC5603 驱动（本轮新增）

`linux/drivers/iio/magnetometer/mmc5603.c` 是自写的最小 IIO 驱动
（compatible `memsic,mmc5603`，Kconfig 已加 `CONFIG_MMC5603`）：

* probe 读 0x39 得 0x10，软复位后把器件置为 idle；
* `read_raw` 采用"SET 测量 + RESET 测量，取两者半差"做 offset 消除，
  9 字节一次性读出（避免连续模式下跨帧拼接）；
* 实测三轴读数**稳定**（连续三次同一值，抖动 1~2 LSB），说明 I2C 与寄存器
  访问链路正确；
* 数据布局经实测确定为 **16 位有效**：
  `X[15:8] X[7:0] Y[15:8] Y[7:0] Z[15:8] Z[7:0] X[3:0] Y[3:0] Z[3:0]`。
  把末尾 4 个 nibble 拼成 20-bit 会让读数放大 16 倍（曾得到接近满量程的
  ±5e5），改用 `(s16)be16()` 后恢复正常量级；
* 当前实测（设备静止）：`X≈+30163, Y≈-32352, Z≈-602`（LSB，0.0625 mG/LSB），
  即 X/Y 约 ±2 G、Z 约 -38 mG。X/Y 的大偏置是手机内部磁铁造成的硬磁偏差，
  需要用户空间软/硬磁校准，**不是**驱动问题；
* scale 报 `0.000062500`（G/LSB）：IIO 磁力计的 scale 单位是 Gauss，
  `IIO_VAL_INT_PLUS_NANO` 报的是 `62500 nG` = 0.0625 mG = **6.25 nT/LSB**。
  （早前记录里写成"62500 nT/LSB"是错的，数值本身一直是对的。）
  清理版内核复验：`X=+30107, Y=-32338, Z=-628`，与上一版一致。

## STK33502 寄存器访问协议（2026-11-19 晚新发现）

**这颗光感/距离芯片不支持 repeated-start**：`write reg + restart + read` 一定
返回 `ENXIO`（表现为 "扫得到、读不到"），必须在写寄存器地址后发 **STOP**，
再单独发起一次读传输。`pecm30-i2c-scan` 因此新增三种模式：

```
pecm30-i2c-scan reg  BUS ADDR REG [N]   # 传统 repeated-start（对这颗会失败）
pecm30-i2c-scan reg2 BUS ADDR REG [N]   # 写 REG 后 STOP，再单独读（STK33502 用这个）
pecm30-i2c-scan rd   BUS ADDR N         # 裸读 N 字节
pecm30-i2c-scan wr   BUS ADDR B0 [B1..] # 直接写字节
```

同时删掉了 `I2C_SLAVE` 调用：DT 里已声明子节点的地址会返回 `EBUSY`，
而每条 `i2c_msg` 自带地址，`I2C_RDWR` 不需要它。

用 `reg2` 读出的寄存器快照（设备处于 standby，30 秒内完全不变）：

| reg | 值 | 备注 |
|---|---|---|
| 0x00 | 0x00 | 状态/模式，standby |
| 0x01..0x03 | 0x33 0x32 0x60 | 厂商连通性配置里 `sensor-reg = <0x01 0x33 0x03 0x60>` 与之呼应 |
| 0x04..0x05 | 0x00 0x60 | |
| 0x06..0x09 | 0x03 0x20 0x02 0xbc | |
| 0x0a..0x0b | 0xff 0xff | |
| 0x20..0x3d | 0x00 | |
| **0x3e** | **0x51** | 疑似 chip ID |
| 0xf2 / 0xf6 | 0x62 / 0x82 | 疑似版本 |

后续已按 STK3310 家族的寄存器地图写出 `linux/drivers/iio/light/stk33502.c`
并真机验证（遮光时 als 5→0、ps 226→320，松手恢复），详见
[STK33502 bring-up](pecm30-als-bringup-20261119.md)。当时设想的 IDA 分析
（`stk33502_update_ps_cali_data`、`stk33502_dump_reg` 等符号）不再需要，
但绝对 lux 的标定与 PS 自校准参数仍可从中挖。
