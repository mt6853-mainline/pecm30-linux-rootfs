# PECM30 传感器 / SCP 现状（2026-11-23）

本文件记录在 Android 侧重新核对传感器链路、并从运行内核里解出 MT6853
SCP mailbox/IPI 表后的结论。旧文档
`pecm30-sensor-bus-investigation-20261119.md` 里“旧 mainline 日志
`st_lsm6dsx_i2c 2-006a: failed to clear shub page` 说明器件已在 AP I2C2
上被探测到”的推断是**错误的**，以本文件为准。

> **2026-12-05 后续进展：** SCP 固件已在主线内核上真正启动，并完成 CCCI
> `SHM_INIT -> RBREADY -> MD_STATE` 握手。关键修正是把 `core0 DRAM_ADDR`
> 设为 LK 的 `0x97d00000/0x13cd`（不是 `0x8f000000`），loader 源改为
> `0x97b00000`。默认时钟下 `RBREADY` 约 74 秒，之后稳定。SCP DVFS、
> `reserve-memory-scp_share`、CHRE/nanohub 和持久化驱动仍未完成；IMU 继续
> 走 AP SPI2 直驱。详见
> [pecm30-scp-bringup-20261205.md](pecm30-scp-bringup-20261205.md)。

> **2026-11-23 后续进展：** LSM6DSM 已在 **AP SPI2 mode 3** 上直接驱动
> 成功，`WHO_AM_I(0x0f)=0x6a`，IIO `lsm6dsm_accel` / `lsm6dsm_gyro`、
> GPIO3/EINT3 中断和 104 Hz FIFO 均实测通过。SCP/CHRE **不再是 IMU 的
> 前置条件**；本文的 SCP/IPI 分析仍适用于其它传感器或将来统一的
> sensor hub 方案。完整 bring-up 见
> [pecm30-imu-lsm6dsm-bringup-20261123.md](pecm30-imu-lsm6dsm-bringup-20261123.md)。

## 结论先行

| 项目 | 结论 |
|---|---|
| 传感器驱动方（Android） | SCP 固件 + CHRE/nanohub；AP 侧没有 IIO 传感器驱动 |
| 传感器驱动方（mainline） | LSM6DSM 已由 AP SPI2 + `st_lsm6dsx` 直接驱动；其它 SCP 传感器仍需后续 SCP 栈 |
| 传感器协议（Android） | CHRE / nanohub（不是 MTK sensorhub 2.0） |
| LSM6DSM 的 AP I2C 地址 | 不存在；AP i2c0..i2c11 全部扫不到 0x6a/0x6b |
| AP i2c2 | 相机总线，pad = GPIO101/102（runtime DT `scl-gpio-id=0x65`、`sda-gpio-id=0x66`） |
| IMU 物理通道 | AP SPI2，pad = GPIO24..27；Android 下 SCP 用 mode 2 (`SCP_SPI2_*`)，mainline 改回 mode 1 (`SPI2_*`) 即可由 AP 直接访问。已实测 mode 3、`WHO_AM_I=0x6a` |
| IMU 中断 | `eint_num=3` → GPIO3（GPIO3 的 EINT 号就是 3） |
| 当前设备内核 | 4.14.186-by-sanba（第三方重打包，运行正常） |
| 固件 | 2021 原厂 `scp1.img` 与本机当前 scp1 都是 CHRE（`chre_ipi_init`、`spichre.c`） |

## Android 侧实测

设备：序列号 `PECM30TEST000001`，fingerprint 为
`OPPO/PECM30/OP4E49:10/SP1A.210812.016/1609467314:user/release-keys`
（这台机器的 `ro.build.version.release` 属性被改为 `16`，以 fingerprint 为准），
内核 `4.14.186-by-sanba`。

* `dumpsys sensorservice`：24 个 h/w sensor，其中
  * `lsm6dsm ACCELEROMETER` 80 ms 周期正常出数（静止约 `-0.17, -0.04, 10.0`）；
  * `lsm6dsm GYROSCOPE` 正常；
  * `mmc5603 MAGNETOMETER`、`stk33502 LIGHT/PROXIMITY` 正常。
* `dmesg`：`mtk_nanohub` / `hf_manager` / `scp_init` / `scp_A_set_ready()` /
  `SCP_EVENT_READY event send cfg data` / `mtk_nanohub_send_dram_info_to_hub success`。
* 运行内核没有 `CONFIG_DEBUG_FS`、`CONFIG_DEVMEM`、`CONFIG_I2C_CHARDEV`，
  所以不能在 Android 里直接读 pinmux/I2C 寄存器；但 `/proc/kallsyms` 可用
  （root 下把 `kptr_restrict` 置 0 即可拿到真实地址）。

### AP 总线核对

* `/sys/bus/i2c/devices`：i2c-2 只有相机 `0x1a/0x50/0x72`，没有 IMU。
* `i2c2` 的 runtime DT 明确写了 `scl-gpio-id=<0x65>`（GPIO101）、
  `sda-gpio-id=<0x66>`（GPIO102）。
* 软件 I2C 在 GPIO101/102 上扫 0x6a/0x6b 全 NACK；GPIO101/102 空闲为高，
  说明总线有上拉、但 IMU 不在 AP I2C2 上。
* `i2c10@11015000` / `i2c11@11017000` 是 `mediatek,i2c` + `fifo_only`
  的 sensor-hub 控制器（id=10/11，IRQ SPI 122/123），但对应 pad
  GPIO115..118 在 LK 之后是低电平（无上拉），也不是 IMU 总线。

### 为什么怀疑 SCP SPI2

* 启动后 LK 留下的 pinmux：GPIO99/100 = `SCP_SCL0/SDA0`，
  GPIO24..27 = `SCP_SPI2_CK/CS/MO/MI`。
* GPIO25（SPI CS）为空闲高，GPIO24/26/27 为低，符合一条空闲 SPI 总线。
* 厂商配置 `gsensor_2`：`sensor_name=4 (LSM6DSM)`、`i2c_num=2`、
  `config_miso=0`、`eint_num=3`。LSM6DSM 本身同时支持 I2C 和 SPI。
* AP spi2 用同一组 pad（mode 1）读 `WHO_AM_I` 全 0；最合理的解释是
  **IMU 供电/复位由 SCP 控制，mainline 下器件未上电**，而不是总线上没有器件。

## 从运行内核解出的 MT6853 SCP 配置

Android boot 分区只读 dump 到 `artifacts/android-sensors-20261123/boot-android.img`，
`unpack_bootimg` + `gunzip` 后得到 raw arm64 `Image`；用
`offset = symbol - _text` 把 kallsyms 映射到 Image。
`scripts/analyze-android-scp-tables.py` 可重复解出下列表。

### SCP 寄存器（runtime DT `scp@10500000`）

```
SRAM      0x10500000 + 0xc0000
cfg       0x10724000 + 0x1000
clk       0x10721000 + 0x1000
core0     0x10730000 + 0x1000
core1     0x10740000 + 0x1000
L1C       0x10760000 + 0x40000
cfg_sec   0x107a5000 + 0x4
mbox0..4  0x107fb000 / 0x107fc000 / 0x107fd000 / 0x107fe000 / 0x107ff000
          (每个 +0x100 base、+0x100 set、+0x10c clr、+0x20/24/28/2c/30 init)
IRQ       GIC SPI 434..440 = ipc0, ipc1, mbox0..mbox4
```

SCP 共享内存：`0x8f000000 + 0x300000`（no-map，Android dmesg 打印
`scp_reserve_mem_of_init 0x8f000000 0x300000`）。

### mbox / IPI 表

`scp_mbox_pin_recv`（16 项，stride 0x70）：

```
id  1 mbox0  2 words      id  2 mbox0 26 words
id  7 mbox1  2 words      id  8 mbox1 10 words
id  9 mbox1  1 word       id 10 mbox1  2 words
id 27 mbox1  2 words      id 28 mbox1  5 words
id  5 mbox1  1 word (resp)
id 12 mbox2 30 words
id 20 mbox3 10 words      id 21 mbox3  6 words
id 22 mbox3  1 word       id 23 mbox3  2 words
id 15 mbox3  1 word (resp)
id 25 mbox4 30 words
```

`scp_mbox_pin_send`（13 项，stride 0x60）：

```
id  0 mbox0  9 words
id  3 mbox1  2 words      id  4 mbox1  1 word
id  5 mbox1  2 words      id  6 mbox1  1 word
id 26 mbox1  9 words
id 11 mbox2 34 words
id 14 mbox3  1 word       id 15 mbox3  2 words
id 16 mbox3  1 word       id 17 mbox3  6 words
id 18 mbox3  2 words
id 24 mbox4 34 words
```

### legacy IPI / CHRE 通道

`scp_ipi_legacy_id` 静态结构（地址 `scp_ipi_legacy_id`，0x18 字节）：

```
mbox2: send id 11 / recv id 12
mbox4: send id 24 / recv id 25
slot:  send 34 words / recv 30 words
```

`scp_legacy_ipi_init()` 只注册 recv id 12 和 25；`scp_ipi_send()` 走
mbox2 id 11。反汇编 `nanohub_ipi_write/read` 可见：

```
nanohub_ipi_write(buf,len) -> scp_ipi_send(id=1, buf, len, 0, 0)
nanohub_ipi_read(buf,len)  -> scp_ipi_send(id=2, buf, 4, 0, 0)
```

也就是说 nanohub 的 message type 1/2 被装进 legacy 消息头，由 SCP 侧
`chre_scp_rx` / `chre_ipi` 分发；SCP 固件里的 `chre_ipi_init`、
`chre_fw_ipi`、`chre_dram`、`spichre.c` 都证明了这一点。

## 固件

| 文件 | 大小 | 说明 |
|---|---|---|
| `PECM30domestic_11_C.05_2021123013430000/scp1.img` | 732448 B | 原厂 2021，GFH `tinysys-scp-RV55_A`，CHRE |
| `artifacts/android-sensors-20261123/scp1-device.img` | 6 MiB 分区 | 当前设备，payload 约 `0xbdaad`，其余 0xFF 填充 |
| `artifacts/android-sensors-20261123/scp2-device.img` | 6 MiB 分区 | 同上 |

两份固件都含 `chre_ipi_init`、`chre_scp_rx`、`drivers/common/spi/v01/src/spichre.c`，
说明 **MT6853 的传感器栈从 2021 起就是 CHRE**，不是 xaga 的 sensorhub 2.0。

## 对 mainline 的影响

* xaga（MT6895）主线的 `mediatek,scp-sensorhub` 方案**不能直接复用**。
* 对 **LSM6DSM accel/gyro**：不需要 SCP；AP SPI2 mode 3 已实测可用。
* 对仍依赖 SCP 的传感器（以及将来统一的 sensor hub 方案），需要的最小栈：
  1. MT6853 SCP（RV55）remoteproc/loader；
  2. MTK tinysys mbox + IPI 驱动（上表就是 MT6853 的准确 pin 表）；
  3. CHRE/nanohub host transport（Google 的 nanohub 协议 + MTK legacy IPI glue）。
* mainline 目前缺少：
  * `clk-mt6853-infracfg.c` 没有 SCP_SYS/SCP 相关 gate；
  * `mt6853-pm-domains.h` 没有 SCP 电源域；
  * DT 没有 SCP 节点 / reserved memory；
  * 没有 MTK GFH 固件解析与 RV55 loader；
  * 没有 CHRE transport。

## 下一步（按优先级）

1. **先让 SCP 跑起来**：对照 xaga 的 `drivers/misc/mediatek/scp/rv` 与
   `mtk_tinysys_ipi`，用本文件的寄存器/IRQ/mbox 表补 MT6853 的时钟、
   电源域、DT 节点和 reserved memory；目标是看到 SCP 从复位出来并产生
   mailbox 中断/ready 消息。
2. **接 CHRE transport**：先用 legacy id 11/12（mbox2）实现最小
   “send/recv 一条消息”，再按 nanohub/CHRE host 协议发
   `sensor list` / `enable accel+gyro` / 收 sample。
3. ~~**并行验证“SCP SPI2 + 独立供电”假设**~~ **已完成（2026-11-23）**：
   AP SPI2 + GPIO24..27 mode 1 + **SPI mode 3** 即可直接读到
   `WHO_AM_I=0x6a`；`st_lsm6dsx` IIO accel/gyro、EINT3 和 104 Hz FIFO
   均已验证。早期 mode 0 读全 0，不是器件缺失或电源问题。

## 产物

* `artifacts/android-sensors-20261123/`：dmesg、interrupts、kallsyms、
  sensorservice、boot-android.img、scp1/scp2 dump、解出的表。
* `scripts/analyze-android-scp-tables.py`：从任意 Android boot Image +
  kallsyms 解 mbox/IPI 表。
