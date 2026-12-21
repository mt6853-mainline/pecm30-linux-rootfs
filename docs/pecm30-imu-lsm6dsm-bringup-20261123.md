# PECM30 / MT6853 LSM6DSM 加速度计与陀螺仪主线 Bring-up（2026-11-23）

## 结论先行

| 项目 | 结果 |
|---|---|
| 器件 | ST LSM6DSM，`WHO_AM_I(0x0f) = 0x6a` |
| 物理总线 | AP **SPI2**（`0x11012000`），CS0，GPIO24..27 mode 1 |
| SPI 模式 | **mode 3**（`spi-cpol` + `spi-cpha`），1 MHz |
| 中断 | GPIO3 / EINT3，`IRQ_TYPE_EDGE_RISING`，注册名 `lsm6dsx` |
| 内核驱动 | `CONFIG_IIO_ST_LSM6DSX=y`、`CONFIG_IIO_ST_LSM6DSX_SPI=y` |
| IIO 设备 | `lsm6dsm_accel`、`lsm6dsm_gyro` |
| FIFO / 中断 | 104 Hz 下 1 秒 104 次中断，`/dev/iio:device4` 连续出数 |
| 方向矩阵 | `0,1,0; 1,0,0; 0,0,-1`：`x'=+y, y'=+x, z'=-z`，竖屏/左右横屏/屏幕朝上平放均已实测 |
| SCP 依赖 | **不再需要**；IMU 可完全由 AP 直接驱动 |

这台机器的 IMU 在 Android 下由 SCP/CHRE/nanohub 驱动，但物理连线是
LSM6DSM 的 SPI 接口接到 GPIO24..27。把这些 pad 从 LK 留下的
`SCP_SPI2_*`（mode 2）改回 AP 的 `SPI2_*`（mode 1）后，AP SPI2
可以直接访问器件，不需要先移植 SCP。

## 硬件与 DT 证据

Android 运行时 DT 的 `odm/gsensor_2`：

```dts
gsensor_2 {
	status = "okay";
	sensor_name = <4>;	/* LSM6DSM */
	i2c_num = <2>;
	i2c_addr = <0>;
	direction = <7>;
	eint_num = <3>;
	config_miso = <0>;
};
```

判读依据：

* `config_miso` 只出现在 `gsensor_1/2/3`，磁力计、光感/距离等 I2C 传感器
  都没有该属性；这是 SPI 器件的旁证。
* 三个 gsensor 候选都是 `i2c_num = <2>`、`i2c_addr = <0>`、`eint_num = <3>`，
  与 MTK 传感器配置中“把总线号统一放在 `i2c_num` 字段”的习惯一致；
  这里实际对应 SPI2 / CS0。
* Android 下 AP `spi2` 控制器已注册，但 `/proc/interrupts` 中
  `11012000.spi2` 计数长期为 0，说明 Android 的 AP 侧没有走这条总线，
  IMU 由 SCP 固件直接访问。
* LK 启动后 GPIO24..27 的 pinmux 是 mode 2（`SCP_SPI2_CK/CS/MO/MI`）；
  mainline pinctrl 表中同一组 pad 的 mode 1 是 `SPI2_CLK/CSB/MO/MI`。

`direction = <7>` 的 MTK 坐标表可在同平台传感器核心源码
`hf_manager.c` 中直接核对：`sign = {-1,-1,-1}`、`map = {1,0,2}`，即
Android 输出为 `[-raw_y, -raw_x, -raw_z]`。Linux 的
`iio-sensor-proxy` 使用与 Android 加速度计相反的 Y 轴判向约定，因此
最终矩阵在其基础上修正为 `[+raw_y, +raw_x, -raw_z]`。

## 关键排查过程

早期在 mainline 下用 spidev 读 `WHO_AM_I` 得到全 `0x00`，曾误判为
“AP SPI2 上没有器件”或“runtime PM 未唤醒”。最终定位到两个独立问题：

1. 必须使用 **SPI mode 3**。同一时刻 mode 0 读 `0x0f` 返回 `0x00`，
   mode 3 返回 `0x6a`；100 kHz 和 1 MHz 结果一致。
2. runtime PM 的 `suspended` 状态不是根因。最终 IIO 实测时
   `11012000.spi/power/runtime_status` 仍是 `suspended`，读写和 FIFO
   都正常。之前的“强制 `power/control=on` 后才出现非零值”只是与
   mode 切换同时发生，属于相关性误判。

`regmap-spi` 总线自带 `read_flag_mask = 0x80`，因此 `st_lsm6dsx` 的
`regmap_read(hw->regmap, 0x0f, ...)` 会正确发出 `0x8f` 读命令，
不需要额外修改驱动。

## 内核配置

```text
CONFIG_IIO_ST_LSM6DSX=y
CONFIG_IIO_ST_LSM6DSX_I2C=y
CONFIG_IIO_ST_LSM6DSX_SPI=y
```

原配置中 `CONFIG_IIO_ST_LSM6DSX_SPI=m`，本次改为内置，避免 initramfs
或 rootfs 额外携带 `.ko`。内核版本 `7.3.0-00055-g3eb8974ab7f6-dirty #270`。

## DTS 节点

`arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：

```dts
&spi2 {
	pinctrl-names = "default";
	pinctrl-0 = <&spi2_pins>;
	status = "okay";

	imu@0 {
		compatible = "st,lsm6dsm";
		reg = <0>;
		spi-max-frequency = <1000000>;
		spi-cpol;
		spi-cpha;
		interrupt-parent = <&pio>;
		interrupts = <3 IRQ_TYPE_EDGE_RISING>;
		mount-matrix = "0", "1", "0",
			       "1", "0", "0",
			       "0", "0", "-1";
	};
};
```

`spi2_pins` 使用 GPIO24..27 的 mode 1；MISO 打开 `input-enable`。

## 实测结果

IIO 设备：

```text
/sys/bus/iio/devices/iio:device3  lsm6dsm_gyro
/sys/bus/iio/devices/iio:device4  lsm6dsm_accel
```

静止平放时的一轮 raw 值（未应用 mount-matrix）：

```text
acc  x=-193   y=241    z=-16211
gyro x=-129   y=-238   z=219
```

换算：

```text
in_accel_scale  = 0.000598205   (±2 g)
in_anglvel_scale= 0.000152716   (±250 dps)
```

`acc_z * scale ≈ -9.70 m/s²`，符合重力；陀螺仪静止值在零偏附近。

中断与 FIFO：

```text
18: ... mt-eint 3 Edge lsm6dsx
```

把采样率设为 104 Hz、打开 accel buffer 后，1 秒内该中断计数为 104；
从 `/dev/iio:device4` 连续读到：

```text
00000000  99 fd b8 ff 79 c0 00 00  8f 6c 95 b4 b6 ad ea 18
00000010  95 fd ba ff 82 c0 00 00  8f 6c 95 b4 b6 ad ea 18
```

即 x≈-615/-619、y≈-72/-70、z≈-16263/-16254，随后是 64-bit timestamp。
陀螺仪 buffer 同样正常，`in_anglvel_*` 样本与 raw 读数一致。

方向矩阵属性：

```text
# cat /sys/bus/iio/devices/iio:device4/mount_matrix
0, 1, 0; 1, 0, 0; 0, 0, -1
```

方向验收同时借助 `iio-sensor-proxy` 的 D-Bus 属性完成：

* 正常竖屏、顶部朝上：`AccelerometerOrientation = "normal"`，KDE
  `Rotation: 1`（normal）且显示方向正确；
* 左右横屏：旋转方向正确，不再出现左右互换；
* 屏幕朝上平放：`AccelerometerTilt = "face-up"`，raw `acc_z≈-16211`
  经矩阵后变为正 Z。

调试过程中曾用 `/run/udev/rules.d/` 的临时 `ACCEL_MOUNT_MATRIX`
属性热覆盖矩阵，无需重启即可验证；该规则只用于调试，重启后消失，
最终值以 DTS 为准。

## 产物

| 文件 | SHA256 | 说明 |
|---|---|---|
| `artifacts/boot-mainline.img` | `1fb99782252de4521405792628c3322b2284fbc7e7725d60b9c4dd99e7700a67` | 含最终 IMU 矩阵的 initramfs 诊断镜像 |
| `artifacts/boot-rootfs-desktop.img` | `5184111ed9e8b2f3acc0711650016e9968838a43a7ccbc412844e3e3d4f08c6b` | 最终 rootfs 桌面启动镜像 |
| `artifacts/boot-rootfs-charging.img` | 同上 | 同上 |
| `artifacts/boot-rootfs-desktop-pre-imu.img` | `9e7e494678001dc4548724db0d051abb0ace3ec15752caf7e4314179e2dd788f` | 改动前备份 |

## 复现

```sh
./scripts/build-pecm30-boot.sh --skip-kernel
adb reboot bootloader
fastboot -s PECM30TEST000001 boot artifacts/boot-mainline.img

./scripts/pecm30-console.py --cmd 'ls /sys/bus/iio/devices; \
  cat /sys/bus/iio/devices/iio:device4/in_accel_z_raw; \
  grep lsm6dsx /proc/interrupts'
```

## 仍未完成 / 后续

* **2026-11-27 更新：** `vdd` / `vddio` 已显式绑定到 MT6359P 常开的
  `VIO18`，不再使用 dummy regulator；测试镜像同时移除了
  `regulator_ignore_unused`。尚待在实机上确认该映射并跑全外设回归。
* SCP/CHRE 仍可作为其它传感器（例如部分工厂校准、计步）的长期方案，
  但 LSM6DSM 的 accel/gyro 已不依赖它。
