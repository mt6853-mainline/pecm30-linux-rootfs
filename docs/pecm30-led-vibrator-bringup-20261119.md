# MT6360 闪光灯/指示灯与振动器 bring-up（PECM30 / MT6853）

整理日期：2026-11-19 晚。内核 `7.3.0-00055-g3eb8974ab7f6-dirty` + 本轮未提交改动，
全部用 `fastboot boot artifacts/boot-mainline.img` 临时启动验证。

## 结论

| 功能 | 状态 | 关键证据 |
|---|---|---|
| MT6360 FLASH1/2（手电筒 + 闪光） | 驱动/DT 打通，寄存器行为正确 | `white:flash-1`、`white:flash-2` 出现；`FLEDEN(0x37E) 0x00→0x0a`、`FLEDITOR1(0x375)=0x01`；strobe 无 fault |
| MT6360 RGB 指示灯（ISINK1..3） | 驱动/DT 打通，寄存器行为正确 | `rgb:indicator` 出现；`RGBEN(0x380) 0x08→0x88`、`ISNK1(0x381) 0xc0→0xcc`，关灯恢复原值 |
| MT6359 VIBR 振动器 | 驱动/DT 打通，电压随力度变化 | `/dev/input/event1 = "regulator-haptic"`；`vibr` 轨 full=3300 mV、0x4000=1800 mV、松开后关闭 |

"打通"指 Linux 侧整条路径可用且 PMIC 寄存器/稳压器按预期动作。

**现场确认（用户 2026-11-19 亲自观察/感受）**：闪光灯确实闪、手电筒常亮、
振动可分强弱档 —— 手电筒 + 闪光灯 + 振动器三项按"已实测"记录。
本机**没有呼吸/通知灯**，RGB ISINK 寄存器虽可编程但整机未贴该 LED，
DT 里的 `multi-led@0` 作为硬件资料保留（将来换同 SoC 机型可直接用）。

## 改动

### 配置（`linux/out/second/.config`）

```
CONFIG_LEDS_CLASS_FLASH=y        # 原 =m，initramfs 不加载模块
CONFIG_LEDS_CLASS_MULTICOLOR=y   # 原 =m
CONFIG_LEDS_MT6360=y             # 原未启用
CONFIG_INPUT_REGULATOR_HAPTIC=y
CONFIG_INPUT_FF_MEMLESS=y        # 由 REGULATOR_HAPTIC select
```

### DT（`mt6853-pecm30.dts`）

* 新增 `#include <dt-bindings/leds/common.h>`。
* `&i2c5/pmic@34` 下新增 `led` 子节点（`mediatek,mt6360-led`），
  挂 `multi-led@0`（RGB，ISINK1..3，24 mA）+ `led@4`/`led@5`（FLASH1/2）。
  电流取厂商 runtime DT 的 `fled{1,2}_tor_cur = <0x927c>`（37.5 mA）、
  `fled{1,2}_strb_cur = <0xb71b0>`（750 mA）、`fled_strb_tout = <0x4e0>`（1248 ms）。
* 顶层新增 `vibrator` 节点（`regulator-haptic` + `haptic-supply = <&mt6359_vibr_ldo_reg>`，
  1200–3300 mV）。厂商节点是 `mediatek,vibrator`（`vib_vol = <9>`），
  说明电机直接吃 MT6359 VIBR 轨，中间没有 GPIO/PWM 门控，所以用通用
  regulator-haptic 驱动即可。

### 新工具

`scripts/pecm30-vibrate.c` → `initramfs/bin/pecm30-vibrate`（静态链接）：
自动找带 `FF_RUMBLE` 的 input 设备、上传效果、播放、擦除。

```
pecm30-vibrate -t 600 -m 0xffff      # 600 ms 满力度
pecm30-vibrate -t 2500 -m 0x4000     # 半力度
```

## 实测记录

### 闪光灯 / 手电筒

```
# cat /sys/class/leds/white:flash-1/max_brightness        → 2   (25 mA + 12500 µA/LSB)
# cat /sys/class/leds/white:flash-1/max_flash_brightness  → 750000
# cat /sys/class/leds/white:flash-1/max_flash_timeout     → 1248000
```

通过 `/sys/kernel/debug/regmap/5-0034/registers` 读 PMIC 真实寄存器：

| 动作 | `0x37E` FLEDEN | `0x375` FLEDITOR1 | `0x3E9` FLEDSTAT1 |
|---|---|---|---|
| 关闭 | `0x00` | `0x01` | `0x00` |
| 手电筒 `brightness=2` | `0x0a` | `0x01` | `0x00` |

`0x0a = TORCHEN(BIT3) | FLCSEN1(BIT1)`，与驱动 `mt6360_torch_brightness_set`
的写法一致；FLEDSTAT1 无 LVF/short 位。

**已知坑**：本内核没开 `CONFIG_V4L2_FLASH_LED_CLASS`，`flash_strobe=1` 之后
`priv->fled_strobe_used` 不会自动清零，再开手电筒会返回 `-EBUSY`
（`/sys/class/leds/white:flash-N/brightness` 写入无效、寄存器不变）。
测试顺序必须先写 `flash_strobe=0` 再测手电筒：

```
echo 1 > /sys/class/leds/white:flash-1/flash_strobe
echo 0 > /sys/class/leds/white:flash-1/flash_strobe   # 释放 strobe 锁
```

### RGB 指示灯

```
# echo "12 0 0" > /sys/class/leds/rgb:indicator/multi_intensity
# echo 12      > /sys/class/leds/rgb:indicator/brightness
```

`RGBEN(0x380) 0x08→0x88`、`ISNK1(0x381) 0xc0→0xcc`；关灯后均回到原值。
`multi_max_intensity = 12 12 12`（2 mA/LSB，24 mA 上限）。

### 振动器

```
# dmesg | grep haptic
input: regulator-haptic as /devices/platform/vibrator/input/input1

# pecm30-vibrate -t 2500 -m 0xffff & sleep 1; \
  grep -i vibr /sys/kernel/debug/regulator/regulator_summary
    vibr                1  1  0 unknown  3300mV  0mA  1200mV  3300mV
       vibrator-haptic  1                          0mA  3299mV  3300mV

# pecm30-vibrate -t 2500 -m 0x4000 & sleep 1; ...
    vibr                1  1  0 unknown  1800mV  0mA  1200mV  3300mV
```

`use count` 0→1、轨电压按力度缩放（0xffff→3300 mV，0x4000→1800 mV），
效果结束后驱动把轨关掉（`regulator_haptic_play_effect` magnitude=0 分支）。

## 待办

* 是否启用 `CONFIG_V4L2_FLASH_LED_CLASS`，让相机闪光与 strobe 超时自动释放。
* 相机侧的闪光灯集成（V4L2 subdev）尚未接。
* RGB ISINK 已确认整机未贴片，`multi-led@0` 仅作资料保留。
