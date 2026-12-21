# PECM30 USB ACM 恢复：补齐 MT6853 PHY 会话输入

日期：2026-12-02；目标 serial `PECM30TEST000001`。

## 现场证据

用户照片显示 RAM BusyBox 运行超过 200 秒，gadget 已绑定
`11201000.usb`，但 UDC 为 `not attached`。Type-C 当前选中
`host [device]`、`source [sink]`，partner absent。GPIO9 的 IRQ 24
计数为 4；随后用户确认每次重新插拔同一根 A→C 数据线会增加 4。
所以不能继续按 IRQ 完全不触发或整个内核停机处理。

TCPM 缓存尾部停在约 2.7 秒的 `SNK_ATTACH_WAIT -> SNK_UNATTACHED`
和 `Start toggling`。每十秒重显的是缓存，并非每十秒重新发生这些转换。
Type-C 未附着与 USB2 设备会话是否有效需要分开判断。
原图私有归档：`artifacts/pecm30-busybox-linkdiag-20261202/private/`。

## 源码差异与修正

用户本地 OPPO MT6853 源码仓库 `reference/oppo-kernel-mt6853`，
HEAD `0322de2fc` 的 `drivers/phy/mediatek/phy-mtk-mt6853.c`：

- 初始化显式设置 `FORCE_VBUSVALID`、`FORCE_AVALID`、`FORCE_SESSEND`；
- 恢复供电时设置 `RG_VBUSVALID=1`、`RG_AVALID=1`、`RG_SESSEND=0`。

对应 `phy-mtk-ssusb-reg.h` 的三项 FORCE 位分别为 DTM1 的 13、10、12 位。
主线 generic-v2 原先只设置 RG 值，没有设置这三个输入选择位，可能依赖
LK 遗留状态，RG 写入不一定实际驱动 MAC 的会话输入。

`phy-mtk-tphy.c` 新增 MT6853 专用匹配和 `force_vbus_signals` quirk，
在 PHY power-on/off 内同时初始化输入选择与有效值；其他 SoC 保持原逻辑。
板级 DT 原本已有 `mediatek,mt6853-tphy`，无需修改 DTB。
binding 补入该 compatible，并保留 generic-v2 fallback。

**这里设置的是片内 PHY 的 VBUS/会话输入，不是向 USB 接口输出 5V。**
没有改 IDDIG、USB role、TCPM、MT6360 OTG boost 或 MTU3 force-vbus。
主机/设备角色仍走原来的自动切换路径，尚未重新验收 OTG 场景。

## 单变量启动与实测

与上一版 linkdiag 对比：配置、源/成品 DTB、ramdisk、cmdline 哈希均相同，
只有 kernel payload 改变。增量构建只重编译 T-PHY 对象及版本/链接产物。

| 镜像 | SHA256 |
| --- | --- |
| `artifacts/boot-busybox-usb-phy-vbus-20261202.img` | `82e6866148406f5cd26b9a34431b5262e9a9b62bf5ad3262a8f46fe1088633e7` |
| `artifacts/boot-rootfs-phy-vbus-debug-20261202.img` | `b2bcacfb6f0ab0e1b3af8843db9356e185165faf4e45ffeac2d300339666f0bf` |

新 kernel SHA256：
`60081f5b2148f27f56e48fc7045885e3bcbe3be3e316b51c6f9599db3254a4d6`，
实机为 `#295`。两次均核对精确 serial 和 bootloader fastboot，只临时启动。

BusyBox 在约 6 秒已取得 ACM shell，约 370 秒仍可读写：

```text
UDC state=configured
current_speed=high-speed
usb_role=device
PHY DTM1=0x00003424
MTU3 misc=0x80000000, devctl=0x99, u2ctrl=0x18c8
Type-C partner=absent
TCPC ROLE_CTRL=0x4f, CC_STATUS=0x10, POWER_STATUS=0x0c
TCPC ALERT=0x0200, ALERT_MASK=0x007f
```

主机 `cdc_acm` 绑定两个接口，按固定 serial 选到 `/dev/ttyACM0`。
MAC misc 未设置 `VBUS_FRC_EN|VBUS_ON`，但 devctl 已从旧版 `0x81`
变为 `0x99`。CC 仍 open、partner absent，USB2 ACM 却已正常工作；
这直接区分了此次 MAC/PHY 会话问题和仍待排查的 Type-C 附着问题。
没有据此判定线缆损坏，也没有将 Type-C/PD 完整功能标成修复。

随后从用户手动进入的 fastboot 启动同一内核的现有 rootfs，未重装：

- ext4 `/dev/sdc61` 正常挂载，systemd 进入 `running`，无失败 unit/排队 job；
- `sysinit.target`、`multi-user.target`、NetworkManager、sshd 均 active；
- WLAN 获取 `192.0.2.159/24`；旧 `.145` 不是此次地址；
- 经 ACM 取得 SSH 公钥后固定 host key，WLAN SSH 实际登录成功；
  同时核对出厂 MAC `02:00:00:00:00:01` 和同一 boot ID，避免误连其他设备；
- UDC configured、角色 device；连续 60 秒七次串口命令往返均通过；
- SSH 复查时 uptime 已达 30 分钟，systemd 仍 running、ACM 仍 configured；
- sleep targets masked，旧 watchdog 服务 masked；未启动桌面或测试睡眠。

以上两版仍保留 `regulator_ignore_unused`、`clk_ignore_unused`。
**已恢复调试通道，不代表供电补齐、不依赖 LK 或 suspend 全部完成。**

证据：

- `artifacts/pecm30-usb-phy-vbus-20261202/`：差异、构建和主机检查；
- `artifacts/pecm30-usb-phy-vbus-live-20261202-210635/`：BusyBox 实测；
- `artifacts/pecm30-current-rootfs-phy-vbus-run.path`：rootfs 实测目录指针。

## 本地验证与下一步

`test-mt6853-usb-phy.py` 提取真实驱动 helper，以模拟 MMIO 验证
4096 种 VBUS 状态组合、16384 次角色转换，检查输入位初始化、
power-on/off 接入、其他 SoC 行为及无关寄存器位保留。
32 项 USB、6 项 rootfs 检查通过，ARM64 内核构建及 diff whitespace 检查通过。
binding 已做 YAML 和 compatible 检查；本机无 dtschema，未声称完整 schema 验证。

下一步先保持 ACM/WLAN 稳定，逐项定位未使用 regulator/clock 的真实 consumer，
再对照移除全局保留参数。Type-C attach、OTG 回归、Plasma 桌面、RTC 与
分级睡眠需分别验证，不通过本次 ACM 恢复推断成功。
