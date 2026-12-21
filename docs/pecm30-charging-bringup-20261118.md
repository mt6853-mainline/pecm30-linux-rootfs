# PECM30 充电闭环改造（2026-11-18）

**状态：充电闭环已在真机跑通。**检测→按源限流→使能充电→电流/电压遥测→
由Linux停止与恢复，全部有实测数据；MIVR修正后电池侧确实出现充电电流。
11月18日镜像`2413c59e…abd841`自动验收PASS；11月19日镜像`829aac5d…6bae6d`
复验PASS，并补上"重新使能即恢复整套策略"的行为。
总表见[硬件适配状态](../HARDWARE_STATUS.md)。

## 要解决的问题

此前的“充电可用”其实是被动继承：开机后充电器仍在跑preloader/LK写入的参数，
Linux只是能读在线状态和充电状态，既不限流也不接管开关。这带来两个后果：

1. 整机测试必须一直插着USB，没有可编程的输入限流与充电开关，
   后面的休眠、音频、Wi-Fi压力测试都无法在没有总线供电的情况下做。
2. `MT6360`的充电参数处于未知默认值，行为不可复现。

## 本次改动

| 文件 | 改动 |
|---|---|
| `linux/drivers/power/supply/mt6360_charger.c` | 增加充电策略：VBUS到位即编程MIVR/预充/终止电流/充电电流/输入限流并解除force-sleep；VBUS消失时进入force-sleep停止充电；BC1.2识别完成后按源类型重新限流；新增终止/回充/充满电流中断只做状态通知 |
| 同上 | 修正`mt6360_charger_set_mivr()`写错寄存器：原写`CHG_CTRL3`（IAICR位域），实际VMIVR在`CHG_CTRL6`。旧代码会把输入限流位域写坏 |
| `linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts` | charger节点增加`richtek,charge-current-microamp`等策略属性；启用`tcpc`节点（PD_IRQB接GPIO9） |
| 构建配置 | `CONFIG_TYPEC_TCPM` / `CONFIG_TYPEC_TCPCI` / `CONFIG_TYPEC_MT6360` / `CONFIG_MEDIATEK_MT6360_ADC` 改为`=y`（initramfs无模块加载） |

策略默认值（可被DT覆盖）：

| 参数 | 值 | 说明 |
|---|---|---|
| 充电电流 ICHG | 2.0 A | 实际受输入限流约束 |
| 输入限流 AICR（SDP/未知） | 500 mA | USB 2.0端口预算 |
| 输入限流 AICR（CDP/DCP） | 1.5 A | 带数据/专用充电器 |
| MIVR | 4.4 V | 输入电压跌落门限；高于实际VBUS会把充电电流压到接近0 |
| 预充电流 | 200 mA | |
| 终止电流 IEOC | 150 mA | 与厂商DT一致 |

**充电电压VOREG刻意不改。**本机电池静置实测约4.23 V，说明不是普通4.20 V设定；
沿用引导链写入的值，避免在Linux侧猜错过充。

## 真机已验证（镜像 `85c459713b28f20509bc3ec4ad5eb4211cd50f3c277dadc608fc5a0366df950b`）

| 验证项 | 结果 | 证据 |
|---|---|---|
| 策略生效 | 内核日志两条`charge policy applied`：先按未知源500 mA起，BC1.2识别为`CDP`后改1.5 A | [实机日志](../device-info/charger-20261118/live-20261118-run1-4v6.log) |
| 电源属性 | `online=1`、`status=Charging`、`charge_type=Fast`、`usb_type=[CDP]`；ICHG 2.0 A、AICR 1.5 A、MIVR 4.6 V、IEOC 200 mA、预充 200 mA 全部回读一致 | 同上 |
| 由Linux启停 | `echo 0 > online` → `status=Not charging`；`echo 1 > online` → `status=Charging` | 同上 |
| Type-C | `/sys/class/typec/port0`存在，`power_role=[sink]`、`data_role=[device]`；TCPM另注册`tcpm-source-psy-mt6360-tcpc.6.auto` | 同上 |
| ADC遥测 | MT6360 ADC可读VBUS（4.59 V）、VSYS、VBAT、IBUS、IBAT | 同上 |

**充电电压未被改动：**`constant_charge_voltage`回读为引导链设置的4.38 V，
确认此前不改VOREG的判断是对的（该电池不是4.20 V设定）。

### 本轮发现的两个关键点

1. **`CHG_EN`必须单独置位。**`MT6360_PMU_CHG_CTRL2`bit0是真正的充电使能，
   只清`CHG_CTRL1`的force-sleep不够：芯片仍报`Charging`，但电池侧没有电流。
   厂商`mt6360_chg_enable()`驱动的正是这一位（见`reference/notes/vendor-mt6360_pmu_chg.c`）。
2. **MIVR不能高于实际VBUS。**本机PC端口实测VBUS只有4.59 V，
   原先设4.6 V时输入电压环会把充电电流压到接近0；厂商DT配置用的是4.4 V
   （`reference/notes/vendor-mt6360-6853.dtsi`：`mivr=4400000`、`cv=4350000`、
   `ichg=2000000`、`aicr=500000`、`ieoc=150000`）。已改为4.4 V/150 mA，
   实测见下文“MIVR修正后的实测”。

### MIVR修正后的实测（镜像 `2413c59e…abd841`）

| 指标 | 充电中 | 停止后 |
|---|---|---|
| VBAT（10次、54秒） | 3255→3265 raw，约 +12.5 mV 上升 | 不参与 |
| IBAT（电池侧电流） | 53–64 raw ≈ 133–160 mA | **0** |
| IBUS（输入电流） | 105–106 raw ≈ 265 mA | — |
| VBUS | 703 raw ≈ 4.39 V（被输入电压环压在MIVR 4.4 V附近） | — |

即：PC端口把VBUS压到4.4 V附近，充电电流受输入限流而不是ICHG限制，
所以只有约150 mA；换成5 V/2 A的充电器应能显著提高。停止充电后IBAT归零，
说明开关确实由Linux控制。证据见
[最终验收日志](../device-info/charger-20261118/live-20261118-run3-4v4-final-pass.log)。

### 仍需实测

- 终止（IEOC）与回充点：本机电池接近满电时才可观察，尚未覆盖。
- 安全定时器（厂商配置`safety_timer=12`小时、`en_wdt=1`）尚未实现。
- 换用DCP充电器后的高电流路径与温升。

## 2026-11-19 增量：重新使能即恢复整套策略

### 动机

真机复测时发现一个状态残留问题：`online` 原本只控制 force-sleep，重写 1 只清这一位，
已编程的输入限流、MIVR 等参数原样保留。于是“上一次实验留下的 AICR 500 mA”会跟着
下一次使能一起生效——充电重新开始了，却不是按实际插入的源限流。
对脚本化验收尤其致命：11月18日 run3 最后一步把 AICR 写成 500 mA 收工，
11月19日直接复测时仍读到 500 mA（`usb_type=[CDP]`，限流却是 SDP 的），验收因此判 FAIL。

### 改动

`mt6360_charger_set_property(POWER_SUPPLY_PROP_ONLINE)` 写 1 时不再只清 force-sleep，
而是走完整 `apply_policy()`：按当前 BC1.2 结果重新编程 MIVR／预充／终止／充电电流／
输入限流，最后使能；VBUS 不在时保持关断。写 0 仍然只停充电、不动已编程参数。
这样 `echo 0/1 > online` 既是开关，也是“回到策略定义状态”的重置动作。

### 真机复验（镜像 `829aac5d…6bae6d`，内核 `#193`）

| 验证项 | 结果 |
|---|---|
| 使能即恢复策略 | 先写 AICR 500 mA，再 `online 0→1`：回读 AICR 1.5 A（CDP 策略）、`status=Charging`，日志新增 `charge policy applied: CDP … 1500000 uA aicr` |
| 停止 | `online 0` → `status=Not charging`，IBAT 归零 |
| 恢复 | `online 1` → `status=Charging`，AICR 回到 1.5 A |
| 充电电流 | 10 次采样、54 秒：VBAT 3327→3331 raw，IBAT 86–96 raw，IBUS 137 raw，VBUS 703 raw（约 4.39 V） |
| 限流可写 | 手动写 500 mA 生效并可回读，说明用户态仍能覆盖策略 |
| Type-C／ADC／日志 | `port0` 为 `sink`+`device`；ADC 通道可读；全程无 Oops |

证据：[run6 复验日志](../device-info/charger-20261118/live-20261119-run6-policy-reapply.log)、
[run4 脏状态复现](../device-info/charger-20261118/live-20261118-run4-direct.log)。

### 长时观察（同一#193启动，连续充电36分钟）

验收结束后没有停机，36分钟后回读仍是`online=1`、`status=Charging`、
`aicr=1500000`、`ccc=2000000`，说明写进去的参数没有被芯片侧看门狗/复位改写
（本驱动没有喂狗代码，也没有出现参数回退）；VBAT从3327 raw升到3350 raw，
IBAT维持92–94 raw，VBUS 703 raw。这一条只是同一次启动内的观察，
不能替代"新启动时芯片默认值是否一致"的验证。

### 验收脚本相应加固

- `online` 开关会让本机 USB gadget 重新枚举（控制台与充电共用同一个口），
  `scripts/test-mt6360-charger-live.py` 现在对**任何**步骤在丢失命令行完成标记后
  重连并重试一次，而不是只有停止／恢复两步；
- 接管控制台前要求 gadget 连续存在 10 秒，避开 initramfs 收尾阶段那次 USB 重新枚举
  （11月19日第一次复测就在这个窗口里丢了控制台，采样只采到第 1 个点就中断）；
- 新增 `Charge Reset` 步骤：先写错限流再 `0→1`，直接验证“使能即恢复策略”；
- `scripts/test-mt6360-charger.py` 增加三组主机级用例（脏状态恢复、VBUS 不在时使能、
  写 0 只停充电），并把 `mt6360_get_chrdet_ext_stat()`、`set_property()` 纳入 mock 范围。

## 本地已完成的验证

| 项目 | 结果 |
|---|---|
| 内核与DTB编译 | `./scripts/build-pecm30-boot.sh`通过，无警告；`mt6360_charger.o`、`tcpm.o`、`tcpci.o`、`tcpci_mt6360.o`、`mt6360-adc.o`均内建 |
| 驱动单测 | `python3 scripts/test-mt6360-charger.py`：用mock regmap执行真实策略函数，覆盖SDP/CDP/DCP/未知源限流、MIVR寄存器回归、上下限钳位、使能顺序（输入限流先于解除force-sleep）、拔线只写CHG_CTRL1 |
| 设备树模式校验 | `CHECK_DTBS=1`（dtschema 2026.9）通过：新增charger属性与tcpc的`connector`子节点无告警；现存46条告警为显示/consys等既有项，与本次改动无关 |
| 镜像 | `artifacts/boot-mainline.img`，SHA256 `829aac5d53456d181e997422d85df271dba797c2179068c0aeebdaa51e6bae6d`（内核 `#193`，11月19日真机复验） |
| 回退镜像 | `artifacts/boot-mainline-notcpc.img`，SHA256 `b78a20335d93fe392d6d42d08fb4cbd3806a3b403cd413fecc3da73540b7e41d`（仅关闭TCPC，用于排除TCPM引入的问题） |

补充说明：`tcpci`要求Type-C能力放在`connector`子节点里，直接写在tcpc节点上会得到
`Can't find connector node`并让TCPC探测失败；端口声明为`sink`+`device`，
避免向外部供电。

## 验收判据（真机）

自动化：`python3 scripts/test-mt6360-charger-live.py --force-reboot --keep-running`

手工核对项：

1. `dmesg`出现`charge policy applied: <类型> type, ... uA aicr ...`；
2. `/sys/class/power_supply/<mt6360-chg.*>/`的`online=1`，`usb_type`为`SDP`/`CDP`/`DCP`；
3. `constant_charge_current` 2000000、`input_current_limit`按源类型、`input_voltage_limit` 4400000、
   `charge_term_current` 150000、`precharge_current` 200000，全部与DT一致；
4. `echo 0 > .../online`状态转为`Not charging`，`echo 1 >`恢复；
5. `/sys/class/typec/port0`存在（TCPC已注册，CC状态机在跑）；
6. MT6360 ADC的VBAT/VBUS/IBUS/IBAT可读（`in_voltage4`/`in_voltage3`/`in_current5`/`in_current6`）；
7. 全程无Oops。

## 已知限制

- 没有电池计量：`capacity`/SOC、NTC温度、JEITA降流、充电安全定时器均未实现，
  所以整机仍无“电量百分比”和温度保护策略。
- 未接PD协商到充电策略：TCPC只上报CC/PD状态，输入限流仍按BC1.2源类型，
  没有把PD的PPS/9V契约映射成输入限流与MIVR。
- 数据角色保持强制device模式，未启用OTG宿主。
- 未验证：真正拔插（当前控制台走同一条USB线）、满充终止中断、回充、
  低电量预充段、长时充电温升。
