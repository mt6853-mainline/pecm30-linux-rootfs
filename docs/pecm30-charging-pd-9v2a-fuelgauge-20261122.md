# MediaTek MT6853 (OPPO A53 5G / PECM30) USB-PD 9V 2A & GM3.0 Fuel Gauging

## 1. 概述与核心改进

针对用户提出的两个核心需求：
1. **电量跳变问题（从 91% 突跳至 97%）与原厂算法对齐**：
   - 深入分析 MediaTek GM3.0（Gauge Meter 3.0）与 Android 电源管理机制。
   - 提取 PECM30 原厂 DTB 中针对 OPPO BLP805（4040 mAh / 4.40V 高压电芯）的 **100 点完整实测 OCV 标定表**（`battery0_profile_t1`），将其完整注入主线设备树 `ocv-capacity-table-0`。
   - 在驱动层（`mt6360_charger.c`）实现**单调性过滤（Monotonicity Filter）**与**步进平滑限速（Rate Limiter / Pacing）**及**库仑积分（Coulomb Integration）**，杜绝电量骤跳或回弹。
2. **USB-PD 最高支持功率与 9V 2A（18W）快充适配**：
   - 确认 MT6360 芯片规格支持最高 13.4V 输入与 3.25A 输入限流，但由于 BLP805 单电芯热损耗与倍率限制，原厂最大快充规格为 **9V 2A（18W）**。
   - 在设备树 TCPC `connector` 中补充 `PDO_FIXED_HIGHER_CAP` 标志并添加 `PDO_FIXED(9000, 2000, 0)` 接收能力，操作功率设定为 18W。
   - 在充电器驱动中实现动态协商监听：当检测到 9V PD 契约时，动态将 MIVR（最低输入电压调节）提升至 8.1V，AICR 设为 2.0A；拔出或 5V 时自动复位回 4.4V。

---

## 2. 电量突跳原因剖析与 GM3.0 对齐

### 2.1 为什么之前会“突然跑到 97%”？
- **高压电芯高 SOC 区间极平缓**：
  BLP805 是一款 4.40V（标称限制 4.385V）高压锂电池。根据原厂标定数据：
  - 90% SOC 对应 OCV：4249.2 mV
  - 95% SOC 对应 OCV：4308.0 mV
  - 97% SOC 对应 OCV：4332.2 mV
  - 100% SOC 对应 OCV：4367.8 mV
  在 90% 到 100% 之间，电池开路电压仅变化约 118 mV，平均每 1% 电量仅对应约 11.8 mV。
- **动态极化与瞬时查表缺陷**：
  充电过程中，电芯内部存在电化学极化和浓差极化。即使通过 $I \times R$ 扣除内阻压降，充电阶段电芯的表面电压依然显著高于完全静置平衡态的真实 OCV。如果直接根据瞬时电压计算百分比，一旦充电器进入 CV 浮充段或电流波动，计算结果就会瞬间从 91% 突跳到 97% 甚至 99%，停充后又跌回 94%。

### 2.2 原厂 MediaTek GM3.0 机制
MediaTek GM3.0 算法采取了“双层跟踪与平滑滤波”：
1. **硬件/底层 SOC (`raw_soc`)**：由库仑计数（Coulomb Counter，通过 MT6359 `PMIC_FGADC` 积分电流）与 OCV 锚定共同决定。
2. **用户界面 SOC (`ui_soc`)**：面向用户显示与 UPower/Android Health 服务的平滑数值：
   - **单调性约束（Monotonicity）**：
     - 充电状态下：`ui_soc` **绝对不允许减小**（无论瞬时电压如何剧烈波动或插拔线，电量只能增加或保持）。
     - 放电状态下：`ui_soc` **绝对不允许增大**（无论负载瞬态减轻如何回弹，电量只能减少或保持）。
   - **步进速率限制（Pacing Rate-Limiter）**：
     - 限制单次变化幅度最多 $\pm 1\%$。
     - 每次步进必须满足最小时间间隔或库仑积分阈值：
       - 充电时：至少间隔 20~25 秒（或库仑计检测到充入 $\ge 1\%$ 电量即 $40.4\text{ mAh} = 145.44\text{ As}$），才允许递增 1%。
       - 放电时：至少间隔 30 秒（或库仑计检测到放出 $\ge 1\%$ 电量），才允许递减 1%。
   - **满电锁存（Full Charge Latch）**：
     - 当充电器到达截止电流（EOC）并进入 `POWER_SUPPLY_STATUS_FULL` 时，`ui_soc` 平滑过渡到 100% 并保持住（`KEEP_100_PERCENT`），直到拔线放电一定容量后才开始下降。

### 2.3 主线驱动实现代码结构
在 `linux/drivers/power/supply/mt6360_charger.c` 中：
```c
#define BATT_1PCT_UAS (145440000LL)

static int mt6360_battery_get_capacity(struct mt6360_chg_info *mci)
{
    ...
    if (chg_status == POWER_SUPPLY_STATUS_FULL) {
        if (mci->ui_soc < 100 && elapsed_ms >= 15000) {
            mci->ui_soc++;
            mci->last_soc_update = now;
            mci->coulomb_charge_uas = 0;
        }
    } else if (chg_status == POWER_SUPPLY_STATUS_CHARGING) {
        /* 单调非递减 + 限速步进 */
        if (mci->ui_soc < 100 && target_soc > mci->ui_soc) {
            if (elapsed_ms >= 20000 || mci->coulomb_charge_uas >= BATT_1PCT_UAS) {
                mci->ui_soc++;
                mci->last_soc_update = now;
                mci->coulomb_charge_uas = 0;
            }
        }
    } else {
        /* 单调非递增 + 限速步进 */
        if (mci->ui_soc > 0 && target_soc < mci->ui_soc) {
            if (elapsed_ms >= 30000 || mci->coulomb_charge_uas <= -BATT_1PCT_UAS || v_ocv_uv <= 3400000) {
                mci->ui_soc--;
                mci->last_soc_update = now;
                mci->coulomb_charge_uas = 0;
            }
        }
    }
    mci->ui_soc = clamp(mci->ui_soc, 0, 100);
    return mci->ui_soc;
}
```

---

## 3. USB-PD 9V 2A 协商配置

### 3.1 DTS 节点配置 (`mt6853-pecm30.dts`)
```dts
tcpc: tcpc {
    compatible = "mediatek,mt6360-tcpc";
    pinctrl-names = "default";
    pinctrl-0 = <&mt6360_pd_irq_pins>;
    interrupt-parent = <&pio>;
    interrupts = <9 IRQ_TYPE_LEVEL_LOW>;
    interrupt-names = "PD_IRQB";
    status = "okay";

    connector {
        compatible = "usb-c-connector";
        label = "USB-C";
        data-role = "dual";
        power-role = "sink";
        try-power-role = "sink";
        op-sink-microwatt = <18000000>;

        sink-pdos = <PDO_FIXED(5000, 3000,
                     PDO_FIXED_DUAL_ROLE |
                     PDO_FIXED_DATA_SWAP |
                     PDO_FIXED_HIGHER_CAP)
                 PDO_FIXED(9000, 2000, 0)>;
    };
};
```
- `PDO_FIXED_HIGHER_CAP`（Bit 28）告知充电头此设备支持并请求大于 5V 的供电。
- `PDO_FIXED(9000, 2000, 0)` 明确声明支持 9V 2000mA 固定电压输入。
- `op-sink-microwatt = <18000000>` 请求 18W 额定供电功率。
- 为 GPIO 9 配置 `bias-pull-up;`，保证开漏中断信号稳定。

### 3.2 充电器动态策略调整
在 `mt6360_charger_external_power_changed()` 中：
```c
if (pd_volt >= 8000000) {
    /* 9V 契约：限流至 2.0A，MIVR 设为 8.1V（防止电压跌落造成适配器复位） */
    if (pd_cur > 2000000)
        pd_cur = 2000000;
    mci->mivr = 8100000;
} else {
    /* 5V 契约：限流至 3.0A，MIVR 设为 4.4V */
    if (pd_cur > 3000000)
        pd_cur = 3000000;
    mci->mivr = 4400000;
}
```

---

## 4. 硬件根因诊断与 TCPC 中断修复

### 4.1 故障现象诊断
在插入 PD 充电器后，驱动未能自动触发 PD 协商，日志停留在 `SNK_UNATTACHED`，且 `/proc/interrupts` 中 `mt-eint 9 Level mt6360-tcpc` 中断计数为 0。

通过 I2C 深度探测与寄存器转储发现：
1. **TCPC 寄存器状态正常捕获到物理连接**：
   - 寄存器 `0x1d`（`CC_STATUS`）读取为 `0x03`（CC1 检出 Rp 默认/高功率广播）。
   - 寄存器 `0x1e`（`POWER_STATUS`）读取为 `0x0d`（VBUS Present，且正在从 VBUS 取电）。
   - 寄存器 `0x10`（`ALERT`）读取为 `0x0200` / `0x0078`（事件已发生）。
2. **核心根因：ALERT_MASK 被硬编码屏蔽**：
   - 寄存器 `0x12/0x13`（`TCPC_ALERT_MASK`）读取为 `0x0000`！
   - 原因：上游内核在 `mt6360_tcpc_init()` 中写入了 `TCPC_ALERT_MASK = 0` 进行复位屏蔽，但在 `tcpci_init()` 或 `mt6360_tcpc_probe()` 注册后**从未向硬件回写实际的事件掩码**。
   - 硬件 MT6360 由于全部事件被屏蔽，因此**从不主动拉低 PD_IRQB 中断线**，导致 GPIO 9 保持为高电平（1），内核中断永不触发。
3. **中断触发方式与引脚物理特性**：
   - 原厂 DTBO（`recovery.dtbo`）第 45 号片段明确指定：
     `interrupt-parent = <&pio>; interrupts = <0x09 0x02>;`（`0x02` 即 `IRQ_TYPE_EDGE_FALLING`）。
   - 此前主线设备树误设为 `IRQ_TYPE_LEVEL_LOW`。由于 I2C 读取存在毫秒级时延，电平触发会导致中断退出前引脚仍处于低电平，瞬间引发数十万次中断风暴（`irq 24: nobody cared`）。修改为**下降沿触发（`IRQ_TYPE_EDGE_FALLING`）**与原厂完全一致，彻底杜绝风暴。

### 4.2 代码级修复
1. `linux/drivers/usb/typec/tcpm/tcpci.c`：
   在 `tcpci_init()` 完成掩码计算后，向硬件写入 `TCPC_ALERT_MASK`：
   ```c
   tcpci->alert_mask = reg;
   return tcpci_write16(tcpci, TCPC_ALERT_MASK, reg);
   ```
2. `linux/drivers/usb/typec/tcpm/tcpci_mt6360.c`：
   在 probe 完成后显式解除警报掩码：
   ```c
   ret = mt6360_tcpc_write16(mti->tdata.regmap, TCPC_ALERT_MASK,
                             TCPC_ALERT_TX_SUCCESS | TCPC_ALERT_TX_DISCARDED |
                             TCPC_ALERT_TX_FAILED | TCPC_ALERT_RX_HARD_RST |
                             TCPC_ALERT_RX_STATUS | TCPC_ALERT_POWER_STATUS |
                             TCPC_ALERT_CC_STATUS);
   ```
3. `linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：
   将 `tcpc` 中断改为下降沿触发：
   ```dts
   interrupts = <9 IRQ_TYPE_EDGE_FALLING>;
   ```

---

## 5. 现网实测全闭环验证

在解除 `ALERT_MASK` 屏蔽并激活后，系统在毫秒级内完成与外部 PD 适配器的交互：

### 5.1 USB-PD 协商报文日志（`dmesg` / `tcpm`）
```text
[  912.064987]  PDO 2: type 0, 12000 mV, 2000 mA []
[  912.064991]  PDO 3: type 0, 15000 mV, 3000 mA []
[  912.064996]  PDO 4: type 0, 20000 mV, 3250 mA []
[  912.065000]  PDO 5: type 3, PPS 5500-20000 mV, 3000 mA
[  912.065440] state change SNK_WAIT_CAPABILITIES -> SNK_NEGOTIATE_CAPABILITIES
[  912.065476] Requesting PDO 1: 9000 mV, 2000 mA
[  912.065480] PD TX, header: 0x1082
[  912.067131] PD TX complete, status: 0
[  912.070864] PD RX, header: 0x3a3 [1]
[  912.070869] state change SNK_NEGOTIATE_CAPABILITIES -> SNK_TRANSITION_SINK
[  912.211385] PD RX, header: 0x5a6 [1]
[  912.211393] Setting voltage/current limit 9000 mV 2000 mA
[  912.211417] state change SNK_TRANSITION_SINK -> SNK_READY [rev3 POWER_NEGOTIATION]
[  912.211623] AMS POWER_NEGOTIATION finished
```

### 5.2 电源子系统节点实时状态 (`sysfs`)
- **TCPC PD 接收器**（`tcpm-source-psy-mt6360-tcpc.6.auto`）：
  - `POWER_SUPPLY_ONLINE=1`
  - `POWER_SUPPLY_VOLTAGE_NOW=9000000` (9.0V)
  - `POWER_SUPPLY_CURRENT_MAX=2000000` (2.0A)
  - `POWER_SUPPLY_USB_TYPE=C PD [PD_PPS]`
- **MT6360 开关充电器**（`mt6360-chg.3.auto`）：
  - `POWER_SUPPLY_INPUT_VOLTAGE_LIMIT=8100000` (8.1V MIVR 动态防跌落门限)
  - `POWER_SUPPLY_INPUT_CURRENT_LIMIT=2000000` (2.0A AICR 动态输入限流)
  - `POWER_SUPPLY_CONSTANT_CHARGE_CURRENT=2000000` (2.0A 恒流充电)
  - `POWER_SUPPLY_STATUS=Full`
- **BLP805 电池状态**（`battery`）：
  - `POWER_SUPPLY_STATUS=Full`
  - `POWER_SUPPLY_CAPACITY=100`（经过 GM3.0 平滑步进并锁存满电）
  - `POWER_SUPPLY_VOLTAGE_NOW=4318000` (4.318V)
  - `POWER_SUPPLY_MODEL_NAME=BLP805`
  - `POWER_SUPPLY_MANUFACTURER=OPPO`

### 5.3 锁屏界面实机截图
- **截图**：实机截图未随仓库发布。
- 顶部状态栏清晰显示满电电池图标及 100% 满电充饱标志。

---

## 6. 最终镜像与启动指引

### 6.1 镜像文件
- **路径**：`artifacts/boot-rootfs-charging.img`
- **大小**：52,480,000 字节
- **SHA256**：`9e7e494678001dc4548724db0d051abb0ace3ec15752caf7e4314179e2dd788f`
- **最新统一镜像**：2026-11-22 22:11 的音频修复构建位于 `out/pecm30-audio-boot.img`，SHA256 为 `32a50538d24abaafa9ce00807788fcd05fc731b1ef4645d5917bdb01c81117f2`，已包含本报告的充电与电量修改。

### 6.2 启动方式
该镜像已内嵌完整的 GM3.0 平滑电量算法与 9V 2A PD 快充驱动逻辑，随时可通过 fastboot 进行 RAM boot：
```bash
fastboot -s PECM30TEST000001 boot out/pecm30-audio-boot.img
```
