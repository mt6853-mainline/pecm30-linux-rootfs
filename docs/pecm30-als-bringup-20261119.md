# STK33502 光感/距离传感器 bring-up（PECM30 / MT6853）

整理日期：2026-11-19 深夜。内核 `7.3.0-00055-g3eb8974ab7f6-dirty` + 未提交改动，
`fastboot boot artifacts/boot-mainline.img` 真机验证。

## 结论

| 项目 | 结果 |
|---|---|
| 器件确认 | i2c1 (0x11d20000) 上 **0x46**，`dumpsys sensorservice` 里是 `stk33502 LIGHT` / `stk33502 PROXIMITY` |
| Chip ID | 寄存器 `0x3E = 0x51`，正好等于上游 `stk3310.c` 的 `STK3335_CHIP_ID_VAL` |
| 访问协议 | **不支持 repeated-start**：写寄存器地址后必须 STOP，再单独发读传输 |
| 驱动 | 自写 `linux/drivers/iio/light/stk33502.c`（`CONFIG_STK33502=y`），IIO 光感 + 距离 |
| 实测 | 遮住屏幕顶部：`als` 由 5 → 0、`ps` 由 226 → 294~322；松手后恢复。出厂默认配置下 `als≈1300`、`ps≈330`，数值持续小抖动（说明在测量） |

## 协议：为什么"扫得到、读不到"

`i2c_transfer` 里把 `{写寄存器地址}{读数据}` 合成一次传输（repeated start）时，
这颗芯片一律 NACK，内核返回 `ENXIO`；把两次传输拆开（中间有 STOP）就正常。
这也是它不能直接用上游 `stk3310` 驱动的原因 —— 那个驱动走 regmap，
regmap 必然是 write+restart+read。

`pecm30-i2c-scan` 因此新增：

```
pecm30-i2c-scan reg2 BUS ADDR REG [N]   # 写 REG 后 STOP，再单独读
pecm30-i2c-scan rd   BUS ADDR N         # 裸读
pecm30-i2c-scan wr   BUS ADDR B0 [B1..] # 直接写字节
```

（同时去掉了 `I2C_SLAVE`：DT 里已声明的地址会返回 `EBUSY`，而每条消息自带地址。）

## 寄存器地图（与 STK3310 家族一致，实测核对）

| 寄存器 | 用途 | 冷启动实测值 |
|---|---|---|
| 0x00 | STATE：bit0=EN_PS，bit1=EN_ALS | 0x00（standby） |
| 0x01 | PSCTRL | 0x33 |
| 0x02 | ALSCTRL | 0x32 |
| 0x04 | INT | 0x00 |
| 0x06/0x07 | PS 高阈值 | 0x03 0x20 = 800 |
| 0x08/0x09 | PS 低阈值 | 0x02 0xbc = 700 |
| 0x10 | FLAG（bit7 ALS 数据就绪，bit0 NF） | 0x81（使能后） |
| 0x11/0x12 | PS 数据（MSB/LSB） | 0x00 0x00 → 远离时约 226~330 |
| 0x13/0x14 | ALS 数据（MSB/LSB） | 0x00 0x00 → 见实测 |
| 0x15/0x16 | ALS 第二通道（IR） | 0x03 0x0c |
| 0x3E | Chip ID | **0x51** |
| 0xF2 / 0xF6 | 版本类 | 0x62 / 0x82 |

驱动的 `IIO_CHAN_INFO_SCALE` 按 ALSCTRL/PSCTRL 的 gain 字段（bit5:4）取
STK3310 家族的 `{6.4, 1.6, 0.4, 0.1}` lx/LSB 表；default 配置（0x32 → gain=3）
下报 `0.1`，`als≈1300` 对应一百多 lx，量级合理。

## 实测记录

### 1. 遮光响应（用户现场配合，每秒采样，共 104 个点）

```
t=0..28   als 5, ps 226      # 正常环境光
t=29..39  als 0, ps 294..322 # 手指盖住屏幕顶部
t=40..50  als 6, ps 226      # 拿开
t=51..63  als 0, ps 260..286 # 第二次盖住
t=64..103 als 5, ps 228      # 拿开
```

`als` 归零、`ps` 上升、松手恢复 —— 光感与距离两路都在工作。

### 2. 出厂默认配置（重新冷启动，未写入任何寄存器）

```
ctrl(0x02)=0x32  →  in_illuminance_scale = 0.1
als = 1303 1273 1279 1535     # 轻微波动 = 正在测量
ps  = 333 327 335 334
```

### 3. ALSCTRL 扫描（同一环境，各停 3 s）

| ALSCTRL | als raw | 说明 |
|---|---|---|
| 0x30 / 0x20 / 0x10 | 320 / 322 / 326 | 高 2 位（bit5:4）对计数几乎无影响 |
| 0x13 | 2609 | 低 4 位 = 3 |
| 0x2b / 0x1b | 20654 / 20910 | 低 4 位 = 11 |

低 4 位明显是**积分时间**，且档位不是线性的 2^n（0→3 约 ×8，0→11 约 ×64），
与 STK3310 的 IT 表并不完全一致。因此驱动**不去改 ALSCTRL**，
沿用 bootloader/厂商留下的默认值，避免把量纲搞乱。

## 待办 / 已知限制

* **绝对 lux 未校准**：gain→lx/LSB 表沿用 STK3310 家族，只做到量级合理；
  若要准确，需要用照度计对照（Android 侧 `stk33502 LIGHT` 的 lux 也可作为参考，
  但 `dumpsys sensorservice` 只在有应用监听时才产生事件，本轮没抓到）。
* 只做了轮询（`INDIO_DIRECT_MODE`），没有接 EINT11 中断和 near/far 事件；
  `ps` 阈值（800/700）仍是对端默认值。
* 距离通道报原始计数（scale=1），没有做厂商的 `ps_dirty_limit` / 自校准。

## 顺带确认（Android 侧）

`dumpsys sensorservice` 的完整清单存到
`reference/notes/pecm30-android-sensor-list-20261119.txt`：24 个 h/w 传感器里，
物理器件就是 **lsm6dsm（加速度+陀螺）、mmc5603（磁力）、stk33502（光感+距离）**，
全部由 SCP 固件驱动 —— 与 IMU 只能随 SCP 上线的结论一致。
