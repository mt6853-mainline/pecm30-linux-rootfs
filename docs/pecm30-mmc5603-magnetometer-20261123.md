# PECM30 / MT6853 MMC5603 磁力计校准与航向验证（2026-11-23）

## 结论先行

| 项目 | 结果 |
|---|---|
| 器件 | Memsic MMC5603，AP I²C1，地址 `0x30` |
| 产品 ID | `PRODUCT_ID(0x39) = 0x10` |
| 数据格式 | 20 位 offset-binary；不是早期驱动假设的 16 位有符号数 |
| 偏置消除 | SET/RESET 双测，`H = (SET - RESET) / 2`，实测正常 |
| 硬磁圆心 | `(-21079.5, +118.2)` LSB |
| 水平场半径 | `3013.2` LSB，约 `18.83 µT` |
| 完整转圈 | 航向连续变化 `363.3°` 并闭环，Z 轴陀螺方向与转向一致 |
| 方向矩阵 | `0,-1,0; 1,0,0; 0,0,1`，即 `x'=-raw_y, y'=+raw_x, z'=+raw_z` |
| 机身静置航向 | 扣除硬磁后约 `341°`；当时机头只是大致朝北，未作为精确绝对北向验收 |
| 驱动状态 | 已编译进 `boot-mainline.img`；最终 DT/驱动尚未在实机重启验证 |

MMC5603 本身和 AP I²C1 通路均正常。此前“水平旋转时数据几乎不变”不是器件无响应：
机体安装造成的硬磁偏置约 `-132 µT / +0.7 µT`，远大于约 `19 µT` 的水平地磁分量，
不扣圆心时航向会几乎锁死。扣除完整转圈拟合出的圆心后，航向能够连续扫过一整圈。

## 数据格式与驱动修正

MMC5603 的输出为 20 位 offset-binary。寄存器先给出每轴高 16 位，`X2/Y2/Z2`
再给出每轴低 4 位：

```text
raw = (MSB[x] << 12) | (MSB[x+1] << 4) | (LSB >> 4)
value = raw - 524288
scale = 0.0625 mG/LSB = 6.25 nT/LSB
```

旧驱动把前两个字节当作 16 位有符号数，得到过
`31641 / -87 / 30002` 一类假值；该结果不能继续作为 MMC5603 的验收数据。

自写驱动 `linux/drivers/iio/magnetometer/mmc5603.c` 现在执行：

1. 写入 `CTRL0.SET`，等待至少 1 ms，再启动单次测量；
2. 读取 `STATUS.M_meas_done` 后读取 9 字节；
3. 对 `CTRL0.RESET` 重复一次；
4. 以两次结果之差的一半作为磁场值；
5. 从 raw 中减去 DT 给出的每轴硬磁偏置。

DT 节点：

```dts
magnetometer@30 {
	compatible = "memsic,mmc5603";
	reg = <0x30>;
	mount-matrix = "0", "-1", "0",
		       "1", "0", "0",
		       "0", "0", "1";
	memsic,hard-iron-offset = <(-21080) 118 0>;
};
```

驱动同时导出 `in_magn_{x,y,z}_calibbias`，可在运行时读写同样的偏置；
`mount_matrix` 属性由 `iio_read_mount_matrix()` 读取。

## 校准与方向判读

对完整一圈的 23 个原始点做平面圆拟合：

```text
centre = (-21079.545, +118.229) LSB
radius = 3013.201 LSB = 18.833 µT
Z mean = -43632.8 LSB = -272.7 µT
```

Android 运行时 DT 中实际装料对应 `msensor_2`：

```dts
sensor_name = <2>;   /* MMC5603 */
i2c_num = <0>;
i2c_addr = <0x30>;
direction = <3>;
```

按 MTK `direction=3` 的坐标映射，并用“机头大致朝北”的静置点做符号核对，
Linux 侧最终矩阵为：

```text
device_x = -raw_y
device_y = +raw_x
device_z = +raw_z
```

航向按 `atan2(-device_x, device_y)` 计算，顺时针增大。扣除圆心后的首点：

```text
centered raw = (+3121.0, -1073.5)
device field = (+6.71 µT, +19.51 µT)
horizontal   = 20.63 µT
heading      = 341.0°
```

同一次顺时针整圈的解包航向从 `341.0°` 增至 `704.3°`，即变化 `363.3°`；
回到起始姿态附近的点为 `340.4–344.3°`。因此矩阵不会引入反向旋转或象限跳变。

## 实测数据与工具

采集原始文件：

- `artifacts/pecm30-mag-manual-rotation-20261123.txt`：用于圆拟合的完整转圈；
- `artifacts/pecm30-mag-manual-calibrated-20261123.txt`：带 `-21080/118` 硬磁偏置的闭环转圈；
- `artifacts/pecm30-mag-final-analysis-20261123.txt`：按最终矩阵重算的权威航向表。

原始采集文件中的 `heading` 列生成于最终符号约定确定之前，不能直接引用；
最终航向以重算文件为准，首点 `341.0°`、整圈解包变化 `363.3°`。

主机与设备侧脚本：

```text
tools/pecm30-mag-sample.py
/home/alarm/pecm30-mag-sample.py
```

脚本直接通过 `i2ctransfer` 操作 MMC5603，执行 SET/RESET、等待状态位，并同步打印
LSM6DSM 加速度和陀螺仪，用于判别转向、倾角和航向是否一致。运行时它会暂停
`iio-sensor-proxy`，退出后恢复。

## 产物与验证命令

| 文件 | SHA256 | 状态 |
|---|---|---|
| `artifacts/boot-mainline.img` | `27b168f371f7b7c67e3f1ca30984e7555af6875a49499dd884dbc116b109d658` | 含最终 MMC5603 驱动、100 kHz I²C1、硬磁偏置和方向矩阵 |
| `artifacts/boot-rootfs-desktop-sensors6.img` | `bc6db356b6b477390229a5ec317e07eea1a2e986088eaa7e1febefe9559d38ee` | 当前待实机验证的 rootfs RAM 启动镜像；`sensors5` 已过时 |

仅允许 RAM 启动，不刷写任何分区：

```sh
fastboot -s PECM30TEST000001 boot artifacts/boot-rootfs-desktop-sensors6.img
```

启动后检查：

```sh
sudo dmesg | grep -Ei 'mmc5603|stk33502|i2c1|enxio'
cat /sys/bus/iio/devices/iio:device*/name
cat /sys/bus/iio/devices/iio:device*/mount_matrix
cat /sys/bus/iio/devices/iio:device*/in_magn_x_calibbias
cat /sys/bus/iio/devices/iio:device*/in_magn_y_calibbias
cat /sys/bus/iio/devices/iio:device*/in_magn_z_calibbias
```

期望 MMC5603 的 `calibbias` 为 `-21080 / 118 / 0`，矩阵为
`0, -1, 0; 1, 0, 0; 0, 0, 1`。

## 仍未完成 / 边界

* 最终驱动、DT 和 100 kHz I²C1 只在本地编译通过，尚未用 `sensors6` 实机启动验证。
* 绝对北向只做过“大致朝北”的人工参照，未做精确北向或与 Android 同姿态逐点比对。
* 硬磁只拟合了水平面 X/Y；Z 轴约 `-272.7 µT` 的静止偏置尚未校准，不能当作真实地磁垂直分量。
* 软铁矩阵仍为单位阵；圆拟合残差 RMS 约 `298 LSB`，足够验证功能，但不是精密罗盘校准。
* 驱动目前是 direct-mode raw。`iio-sensor-proxy` 把磁力计注册为系统 Compass 需要
  `in_rot_from_north_magnetic_tilt_comp_en` 等 scan element；当前 KDE 不会自动出现罗盘设备。
* STK33502 在当前旧镜像中仍因 I²C1 为 400 kHz 而报 `-ENXIO`。DTS 已改为 100 kHz，
  但必须等 `sensors6` 启动后重新检查 `id 0x51`、ALS 和 PS。
