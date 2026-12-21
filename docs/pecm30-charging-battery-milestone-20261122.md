# MT6853 PECM30 (OPPO A53 5G) 供电、充电与电池管理子系统完工报告

> [!NOTE]
> 本报告记录了在联发科天玑 720 (MT6853) / OPPO A53 5G (`PECM30`) 主线 Linux 内核上完成的供电、Type-C 协议栈与电池电量计管理子系统实现与桌面集成。

---

## 一、子系统架构概览

```
  +-----------------------------------------------------------+
  |              Plasma Mobile / UPower (User Space)          |
  +-----------------------------------------------------------+
                                | sysfs / uevents
                                v
  +-----------------------------------------------------------+
  |               Linux Power Supply Subsystem                |
  |  +--------------------+  +-----------------------------+  |
  |  | /sys/class/...     |  | /sys/class/power_supply/    |  |
  |  | .../battery        |  | .../mt6360-chg.3.auto       |  |
  |  | (BLP805 4040mAh)   |  | (Switching Charger)         |  |
  |  +--------------------+  +-----------------------------+  |
  +-----------------------------------------------------------+
           |                |                      |
           |                |                      v
           |                |          +----------------------+
           |                |          | Type-C TCPCI / TCPM  |
           |                |          | (mt6360-tcpc.6.auto) |
           |                |          +----------------------+
           v                v                      |
  +--------------------+  +-----------------------------------+
  | MT6359 PMIC AUXADC |  | MT6360 PMIC (Sub-PMIC & Charger)  |
  | - VBAT (Ch 12)     |  | - MIVR / AICR / ICHG Controls     |
  | - IBAT (Ch 13)     |  | - BC1.2 (SDP / CDP / DCP) Detect  |
  | - TEMP (Ch 1)      |  | - Hardware Attach / Detach IRQ    |
  +--------------------+  +-----------------------------------+
```

---

## 二、关键驱动与设备树实现

### 1. BLP805 电池模型（`simple-battery`）
- **标称容量**：4040 mAh（15.554 Wh）
- **设计电压**：3.40 V ~ 4.38 V
- **51 点精密 OCV 查表曲线**：基于 OPPO 官方 BLP805 电池曲线构建（4.368V 对应 100% 至 2.894V 对应 0%），通过内核 `power_supply_batinfo_ocv2cap()` 在当前工作温度与端电压下实时解算出精确的剩余电量百分比。

### 2. MT6360 充电驱动增强 (`drivers/power/supply/mt6360_charger.c`)
- **硬件中断驱动**：注册 `attach_i`、`chrdet_ext_evt`、`chg_termi`、`chg_rechgi`、`chg_ieoci` 等硬件中断，当充放电状态改变时即时向桌面广播 `power_supply_changed`。
- **精密电流与电量统计**：
  - 绑定 MT6359 AUXADC 的 `batt_i` IIO 通道，支持毫安级有符号电流采样（充电为正，放电为负）。
  - 导出 `POWER_SUPPLY_PROP_CHARGE_FULL` 与 `POWER_SUPPLY_PROP_CHARGE_NOW`。
  - UPower 可据此自动计算实时充电/放电功率（W）以及充满预估时间。
- **Type-C 供电合约与 AICR 动态联动**：
  - 监听 Type-C TCPM 供电角色的 `CURRENT_MAX` 变更。
  - 自动根据协商速率（标准 500mA、CDP/DCP 1.5A、PD 最高 3.0A）动态配置 MT6360 的输入限流寄存器（AICR）。

### 3. Type-C TCPCI 规范化
- 在设备树中规范 `connector` 节点为单一标准 5V 3A Fixed Sink PDO，兼容全部 USB-C 及 USB-PD 供电设备协商。

---

## 三、现场实测数据

```yaml
Battery:
  Native Path: /sys/class/power_supply/battery
  Model: BLP805 (OPPO)
  Status: Charging
  Health: Good
  Capacity: 99%
  Voltage: 4.373 V
  Current: +122.8 mA (充电阶段末期恒压微电流)
  Temperature: 29.1 °C
  Energy: 17.518 Wh
  Power Rate: 0.531 W

Charger:
  Native Path: /sys/class/power_supply/mt6360-chg.3.auto
  Status: Charging
  Charge Type: Fast
  Input Current Limit (AICR): 1500 mA (CDP 下游充电端口自动识别)
  Constant Charge Voltage: 4380 mV

UPower Integration:
  DisplayDevice Percentage: 99%
  Icon: battery-full-charging-symbolic
  Time to Full: ~20 minutes
```

---

## 四、验证截图

- **桌面锁屏实测**：实机截图未随仓库发布。
  - 状态栏右上角常驻显示 **99%** 及闪电充电状态图标。
