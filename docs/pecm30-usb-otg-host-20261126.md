# PECM30 USB2 OTG Host 路径排查记录

日期：**2026-11-26**

运行基线：`7.3.0-00055-g3eb8974ab7f6-dirty #279`，WLAN SSH `alarm@192.0.2.145`。

## 1. 结论

- MTU3 的 USB2 host 路径与 xHCI 控制器已接通，USB2 root hub 实际有 **1 个端口**。
- 本机 IPPC 报告 U3 端口数为 0，DTS 也设置 `mediatek,u3p-dis-msk = <1>`，因此没有 USB3 host 端口是硬件/板级配置的预期结果。
- 启动日志中的 `xhci-mtk 11200000.usb: USB0 root hub has no ports` 说的是 USB3 root hub（`maj_rev` 默认 0），不是 USB2 root hub，不能据此判断 USB2 host 失败。
- MT6360 TCPM 最终注册成功。启动早期的 `Failed to register tcpci port` 是 MTU3 role-switch 尚未注册时的 `-EPROBE_DEFER`，不是永久失败。
- 2026-11-26 插拔复核发现 `PD_IRQB` 的 IRQ 计数为 0、GPIO9 持续为低，说明有未处理的 alert 把 IRQ 线拉住。根因是 alert 在 threaded IRQ 安装前已经拉低，下降沿被错过；已在 probe 完成解掩码后主动调用一次 `tcpci_irq()` 清掉启动阶段挂起事件。修复后 IRQ 计数恢复正常，TPCP 的 `ALERT=0x2200` 只剩 FAULT/EXTENDED 两位（都在 mask 之外），IRQ 线保持高电平。
- 2026-11-26 19:57 已在 Kernel #278 上确认 OTG host 的完整硬件路径可用：临时直接操作 MT6360 TCPC 寄存器后，OTG 转接头进入 source 角色，CHERRY USB HID 成功枚举。
- 根因不是 MTU3/xHCI，而是 MT6360 的 DRP 翻转引擎在 VBUS 在位时启动，或在 `DRP+Rd` 状态下遇到拔出后会停住。重新写 `TCPC_ROLE_CTRL` 并发送 `TCPC_CMD_LOOK4CONNECTION` 可恢复翻转。
- Kernel #279 已把这套恢复动作放进 `tcpci_mt6360` 驱动，在 VBUS `present -> absent` 时触发；`usbotg6` 镜像已通过 `fastboot boot` 实测，场景 A（PC VBUS -> 拔出 -> OTG）和场景 C（host 状态拔插重枚举）均自动通过。
- 测试时仍不得直接写 `usb_role` 强切角色。手工成功验证只写 TCPC 寄存器，最终 OTG 角色由 TCPM 自动完成。

## 2. 寄存器与设备树证据

### 2.1 xHCI 能力寄存器

在运行系统上只读映射 `0x11200000`：

```text
CAPBASE=01100020 HCC=01400f99 HCSP1=0100020f
HCSP2=00000004 DB=00000800 RTS=00000600
EXT_START=500
cap @500: 02000002 20425355 30180101 00000000 id=2 next=00
```

- `HCSPARAMS1[31:24] = 1`：MaxPorts 为 1。
- 扩展能力位于 `0x500`，是 Supported Protocol Capability。
- revision `0x02000002`：USB 2.0 协议。
- name string `0x20425355`：`"USB "`。
- port info `0x30180101`：`Port Offset=1`、`Port Count=1`、`PSI Count=3`。

### 2.2 root hub 与端口状态

```text
/:  Bus 001.Port 001: Dev 001, Class=root_hub, Driver=xhci-mtk/1p, 480M
port01/portsc: 0x0a000280 Speed=0 Link=Disabled PP WCE WOE
```

- `xhci-mtk/1p` 与 `maxchild=1` 证明 USB2 root hub 有 1 个端口。
- 采集时 `CCS=0`、`Link=Disabled`，说明当时没有接 OTG 外设；`PP=1` 说明端口电源已打开。

## 3. 为什么没有 USB3

IPPC 只读寄存器：

```text
SSUSB_IP_XHCI_CAP = 0x00000100
```

- `CAP_U3_PORT_NUM = 0`。
- `CAP_U2_PORT_NUM = 1`。

MTU3 启动日志也确认：

```text
mtu3 11201000.usb: u3p_dis_msk: 1
mtu3 11201000.usb: usb3-drd: 0
mtu3 11201000.usb: max_speed: high-speed
```

因此当前目标只能是 **USB2 OTG host**；USB3 xHCI root hub 无端口不是新回归。

## 4. TCPM 早期日志

启动时可见：

```text
mt6360-tcpc mt6360-tcpc.6.auto: Failed to register tcpci port
```

但随后 `/sys/class/typec/port0` 正常注册，且当前连接 SDP 时状态为：

```text
data_role: host [device]
power_role: source [sink]
port_type: [dual] source sink
```

根因是 `tcpm_register_port()` 通过 connector graph 找 MTU3 role-switch 时，MTU3 尚未 probe 完成，返回 `-EPROBE_DEFER`。驱动已改为 `dev_err_probe()`，让正常的 defer 不再打印为硬失败。

另有启动时序问题：如果 MT6360 在 IRQ 注册前已经产生 alert，`PD_IRQB` 会一直保持低电平；下降沿触发的中断不会补发，导致 TCPM 此后完全收不到插拔事件。修复前 GPIO9 为低、`/proc/interrupts` 中 `mt-eint 9` 计数为 0；修复后的 TCPC 寄存器（I2C `0x4e`）为：

```text
TCPC_ALERT        = 0x2200  # FAULT | EXTENDED_STATUS，均不在 mask 内
TCPC_ALERT_MASK   = 0x007f  # CC/POWER/RX/TX/RX_HARD_RST
TCPC_ROLE_CONTROL = 0x064a  # CC1/CC2 = Rp 1.5A，DRP toggling
TCPC_CC_STATUS    = 0x0810  # CC1/CC2 open，无接入
TCPC_POWER_STATUS = 0x8008  # VBUS_DET
GPIO9             = high
```

> **地址纠错（2026-11-26）**：早期记录里的 `TCPC_ALERT=0x0878`、`TCPC_ALERT_MASK=0x221a`、`TCPC_CC_STATUS=0x0552`、`TCPC_POWER_STATUS=0xc605` 实际是从 I2C `0x34` 读到的 PMU/charger 寄存器，不是 TCPC。MT6360 MFD 将 TCPC 映射在 I2C `0x4e`（`MT6360_TCPC_SLAVEID`），`0x34` 只是 PMU。上述旧值已作废，不能再用作 TCPC 状态证据。

修复方式是在 alert mask 写回后主动调用一次 `tcpci_irq()`，消费启动阶段已挂起的事件并释放 IRQ 线；后续物理插拔仍由下降沿中断触发。

Kernel #278 实测结果：

```text
#278 启动后首次检查: IRQ 24 count = 9
GPIO9: high
随后一次物理插拔: IRQ 24 count 9 -> 10
```

说明中断线已释放，后续 CC/VBUS 事件可以送达 TCPM；原始 `Failed to register tcpci port` 也不再出现。

自动角色路径由 TCPM 完成：

```text
Attached.SRC -> tcpm_set_roles(..., TYPEC_SOURCE, TYPEC_HOST)
             -> usb_role_switch_set_role(..., USB_ROLE_HOST)
Attached.SNK -> usb_role_switch_set_role(..., USB_ROLE_DEVICE)
```

所以不需要用户态服务手动写角色。

## 5. 安全测试方法

禁止执行：

```sh
echo host   > /sys/class/usb_role/11201000.usb-role-switch/role
echo device > /sys/class/usb_role/11201000.usb-role-switch/role
```

只读监控脚本：

```sh
TIMEOUT=150 ./scripts/pecm30-otg-monitor.sh
```

操作顺序：

1. 拔掉与 PC 相连的 USB 数据线。
2. 接上 USB-C OTG 转接头和目标 USB 外设。
3. 等待脚本检测到物理插拔触发的角色变化。
4. 脚本只读取 `usb_role`、Type-C 状态、xHCI 端口、`lsusb`、regulator 与 dmesg，不写角色。

2026-11-26 早先两次监控均未观察到 `usb_role` 从 `device` 切到 `host`。Kernel #278 的 TCPM 日志在物理插入时出现 `CC2 connected -> SNK_ATTACH_WAIT -> disconnected`，说明当时插入物在 CC 上表现为 source/Rp 或 VBUS 源，而不是 OTG sink/Rd。正确的 USB-C OTG 转接头必须让手机进入 source 角色；普通数据线、仅充电线、缺少 Rd 的廉价转接头都不会触发 host。

随后定位到 MT6360 TCPC 的 DRP 引擎停转问题。Kernel #278 上先只读确认 `TCPC_ROLE_CTRL=0x064a`（DRP+Rd）且 `CC_STATUS` 停在 `0x0810`，再把低字节写成 `0x45`（DRP+Rp）并发送 `TCPC_CMD_LOOK4CONNECTION`。芯片立即恢复翻转并检测到 `CC2=RD`，TCPM 随后自动完成 source/host 切换。最终实测证据：

```text
usb_role          = host
typec data_role   = [host] device
typec power_role  = [source] sink
orientation       = reverse
portsc            = 0x00000603 Speed=1 Link=U0 CCS PP PED
lsusb             = 046a:01b7 CHERRY MX-LP 2.1 Dongle
input             = Keyboard / Mouse / Dongle 全部注册
usb-otg-vbus      = enable count 1, 5000mV
TCPM              = SRC_SEND_CAPABILITIES -> SRC_READY
```

这证明 USB2 OTG host、5V boost、xHCI 端口和 HID 输入链路均已打通。随后 #279 已把上述 TCPC 恢复动作移入驱动，下面记录自动路径的实测结果。

### 5.1 Kernel #279 自动路径实测（2026-11-26 21:19–21:23）

场景 A：先以 PC 数据线连接启动，初始状态为 `usb_role=device`、Type-C `sink`/`device`、`TCPC_ROLE_CTRL=0x064f`。拔掉 PC 线后改接 OTG 转接头与 CHERRY 接收器，未写 `usb_role`、未执行任何寄存器写操作，状态自动变为：

```text
usb_role          = host
typec data_role   = [host] device
typec power_role  = [source] sink
xhci portsc       = 0x00000603 Speed=1 Link=U0 CCS PP PED
lsusb             = 046a:01b7 CHERRY MX-LP 2.1 Dongle (Bus 001 Device 002)
TCPC_ROLE_CONTROL = 0x0605
TCPC_CC_STATUS    = 0x0c08
TCPC_POWER_STATUS = 0x800c
usb-otg-vbus      = 5000mV
```

场景 C：保持 OTG 转接头与接收器连接，拔掉再插回转接头。采样在 21:22:47 观察到 `usb_role=device`，21:22:49 自动回到 `usb_role=host`；`lsusb` 从 Device 002 重新枚举为 Device 003，dmesg 对应 `USB disconnect, device number 2` 与 `new full-speed USB device number 3`。最终 `TCPC_ROLE_CONTROL=0x0615`，HID 三个 input 设备均重新注册。

采集目录：

- `artifacts/otg-20261126-211957/`：场景 A，角色切换前后、主机就绪与最终状态。
- `artifacts/otg-replug-20261126-212110/`：场景 C，逐秒角色/CC/USB 采样、dmesg 与最终状态。

场景 B（完全无 VBUS 冷启动后直接接 OTG）没有单独做一次断电冷启动；它与场景 A 的关键差异只在于启动时没有先进入 sink。当前 #279 已在更困难的“VBUS 先存在再拔出”路径上自动通过。

## 6. 镜像

| 镜像 | 状态 | SHA256 |
|---|---|---|
| `artifacts/boot-rootfs-desktop-usbotg3.img` | #276，USB2 host 初次打通 | `0d29cd2e0052e080545039b8d4796b6a427995781763e4592410e33b6fa6cf59` |
| `artifacts/boot-rootfs-desktop-usbotg4.img` | 删除无效 `max-ports` quirk，规范 TCPM defer 日志 | `553f65d5ba7d63353cda39647577f6f9f61e74913744330cd255299769419e08` |
| `artifacts/boot-rootfs-desktop-usbotg5.img` | #278；增加 TCPC 启动 alert 消费；手工重启 DRP 后 HID 枚举成功 | `dc6c7ba9ca96c16b1657ab5ff791601341ded5942b5b7843b9fdb15d2f223606` |
| `artifacts/boot-rootfs-desktop-usbotg6.img` | #279；VBUS 移除后自动重启 DRP，场景 A/C 实测通过 | `c990bc041b5d3957e48e7e2dfea5d8182d428f5a22137f0bd9d825b327a27b3f` |

`usbotg5` 已通过 `fastboot boot` 临时启动验证，**boot/recovery 分区未刷写**。`usbotg6` 也已通过 `fastboot boot` 启动，确认运行 `#279`，并完成自动 OTG 切换与重插复测。

## 7. 2026-11-26 采样中断与待机疑点

- 18:28（主机时间；设备时钟慢 8 小时，显示为 10:28）进行一次 250ms 间隔的只读采样，使用正确的 TCPC 地址 I2C `0x4e`。采到 8 秒后 SSH 数据流停在半条命令上，之后主机仍能 ping 通 192.0.2.145，但 22 端口的 banner/认证均无响应；`nosuchuser` 也无法完成认证。
- 同一时间用户进行了多次物理拔插，但采样里 `CC_STATUS` 始终是 `0x0810`（CC1/CC2 open），`usb_role=device`，说明这些插入没有被 TCPM 处理。
- 已尝试向 WiFi MAC `02:00:00:00:00:01` 发送 WoWLAN magic packet，未能唤醒。
- 现象更符合系统进入 suspend/待机后由 WiFi 固件 ARP offload 应答 ping：CPU 不处理新 SSH 会话，Type-C 插入也不是唤醒源，因此插拔完全丢失。也不能完全排除 udev/logind 用户态卡死，需下次启动后确认。
- 后续测试必须在保持唤醒的条件下进行，例如先执行 `systemd-inhibit --what=idle:sleep --why=otg-test sleep infinity &`，或临时屏蔽 suspend；同时检查 Type-C connector/GPIO 的 `wakeup` 属性，必要时把 PD_IRQB 配成唤醒源。

## 8. TCPC 寄存器读取地址（重要）

MT6360 是多 slave 的 MFD：

| 功能 | I2C 地址 |
|---|---|
| TCPC | `0x4e` |
| PMU / charger | `0x34` |
| PMIC | `0x1a` |
| LDO | `0x64` |

读取 TCPC 的 ALERT/CC/POWER/ROLE_CONTROL 必须用 `i2cget -f -y <bus> 0x4e <reg> w`。`0x34` 上同编号的寄存器属于 PMU/charger，数值完全不同。

## 9. 2026-11-26 19:35–19:37 复现：插 OTG 转接头触发系统级卡死

本次启动已执行 `systemctl mask --runtime sleep.target suspend.target hibernate.target hybrid-sleep.target`，确认 `systemd is-enabled` 返回 `masked`，因此可以排除 idle suspend 因素。

采样（每约 0.6 秒，直接读 TCPC `0x4e`）：

```text
11:35:44 role=device ori=unknown cc=0x0c10 ps=0x800c rc=0x064f al=0x0200 irq=2 chg=1
   ...  电脑数据线仍连接，VBUS 在，CC 打开
11:37:09 role=device ori=unknown cc=0x0c10 ps=0x800c rc=0x064a al=0x2200 irq=3 chg=0
   ...  拔掉电脑线，VBUS 消失，IRQ 正常上报 VBUS_DISCNCT
11:37:09 role=device ori=unknown cc=0x0810 ps=0x8008 rc=0x064a al=0x2200 irq=3 chg=0
   ...  稳定为空闲状态
（此时插入 OTG 转接头）
（采样 SSH 会话从第一条命令起就没有输出；ping 仍然通，SSH banner 仍能返回，但 publickey 认证挂起，
  nosuchuser 认证同样挂起）
```

- 两次出现（18:28、19:37）都发生在 OTG 转接头插入的瞬间，且都伴随用户态命令流中断；ping 与 TCP 握手仍由内核完成。
- 这次 sleep/suspend 已被 runtime mask，排除了待机导致的“假死”。
- 现象更像是插入后某个内核路径（TCPM → role-switch → MT6360 OTG boost / I2C）把 udev/logind 或 I2C 总线卡住，sshd 在认证阶段等 NSS/PAM 时被连带阻塞。
- 下一步利用 DTS 中已有的 `ramoops@4d010000`（`CONFIG_PSTORE_RAM=y`）在强制重启后读取 `/sys/fs/pstore/` 与 `/var/lib/systemd/pstore/`，看本次卡死期间内核是否打印了 RCU stall、I2C timeout 或调用栈。
- 另注：当时电脑数据线在 VBUS 上电时 `CC_STATUS=0x0c10`（CC 全开）。早期将它直接解释为线缆缺少 CC 接法，但仅凭采样不能排除 TCPC 配置/状态问题；合规 A→C 线应在 C 插头提供 Rp，并不需要贯穿到 A 端的 CC 线芯。未做电气检测，不能认定线缆损坏。12-02 在 partner 仍 absent 时，补齐 PHY 输入选择已恢复 USB2 ACM，见 [PHY 会话输入修正](pecm30-usb-phy-vbus-20261202.md)。

## 10. 2026-11-26 最终结论与 #279 workaround

MT6360 的 Type-C 状态机与标准 TCPC 有一处实际差异：DRP 翻转引擎在以下两种情况下会停止，并且不会自行恢复：

1. 以 `DRP+Rd` 启动后，VBUS 曾经在位，随后 VBUS 被移除；
2. OTG 转接头插入后角色已经切到 source，拔出转接头又回到空闲状态。

停止时 `TCPC_ROLE_CTRL` 仍可能显示 DRP 位，`CC_STATUS` 却固定为 `0x0810`（两路 CC open），所以 TCPM 看起来“角色正常”，但物理上永远不会检测到 Rd。此前观察到的“插入即卡死/无响应”也是这个状态的表现，而不是 xHCI 或 MTU3 死锁。

Kernel #279 的驱动修改位于 `drivers/usb/typec/tcpm/tcpci_mt6360.c`：

- `mt6360_irq()` 在调用 `tcpci_irq()` 前后读取 `TCPC_POWER_STATUS.VBUS_PRES`；
- 检测到 `vbus_present: 1 -> 0` 时调用 `mt6360_restart_drp_toggling()`；
- 该函数仅在 `TCPC_ROLE_CTRL.DRP` 置位时重写寄存器，并发送 `TCPC_CMD_LOOK4CONNECTION`；
- probe 阶段初始化 `vbus_present`，避免首次拔出被误判成上升沿。

实测结果：

1. 先接 PC 数据线启动，再拔掉 PC 线，接 OTG 转接头：**通过**，自动进入 host 并枚举 CHERRY HID；
2. 无 VBUS 冷启动后直接接 OTG 转接头：**未单独冷启动复测**；场景 1 已覆盖 VBUS 先存在再消失的困难路径；
3. host 状态拔掉 OTG 转接头，再插回：**通过**，约 2 秒内恢复 host，USB device 2 -> 3 重新枚举；
4. 全程未写 `usb_role`，只观察 TCPM 自动切换。

`artifacts/boot-rootfs-desktop-usbotg6.img` 已由 `#279` 内核打包并实机启动验证。USB2 OTG host 的自动 source/host 切换、5V boost、HID 枚举与 host 状态重插均已验收；仅剩余一次完全无 VBUS 的断电冷启动复测。
