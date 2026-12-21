# PECM30 Wi-Fi 可行性评估（2026-11-19）

## 结论

本机 Wi-Fi 是 **CONNSYS 内建**的（`wifi@18000000` + MT6631 A-die），厂商驱动
`wlan_drv_gen4m.ko` **完全闭源**，OPPO 发布的内核源码树里没有任何 wlan 代码，
上游内核也没有对应驱动。所以"扫到 AP、连上、跑 DHCP"不是补几个寄存器的事，
而是需要一个**整层 802.11 驱动**（厂商那份 .ko 是 4.6 MB 的目标码）。

已经能自己走通、并且已经在 mainline 上跑通的部分是：CONNSYS 上电、MCU/BT/Wi-Fi
三份固件搬进 EMI、MCU 起来（`0x18002600 = 0x1d1e`）、RF 版本与 A-die 识别、
BT 全链路。也就是说**硬件和固件这一半是好的，缺的是 AP 侧的 Wi-Fi 主机驱动**。

## 三条硬事实（都可复现）

1. **厂商驱动没有源码。** `reference/oppo-kernel-mt6853`（OPPO MT6853 4.14
   `android-12` 源码）只有 `drivers/misc/mediatek/connectivity/{bt,common}`，
   全树 `find` 不到任何 `wlan*`/`wifi*` 目录，也搜不到 `glRegisterBus`、
   `wlanProbe`、`wlan_drv_gen4m` 等符号。Wi-Fi 只以
   `device-info/conn_modules/wlan_drv_gen4m.ko` 目标码形式存在
   （`vermagic: 4.14.186+ … modversions aarch64`，`depends: wmt_drv,wmt_chrdev_wifi`，
   sha256 `f1cbf1d2…3695`）。
2. **没有"发一条 WMT 命令就把 Wi-Fi 点亮"的捷径。** 厂商 `wmt_func.c` 里
   `wmt_func_wifi_on()` 在 `WMT_CHIP_TYPE_SOC` 分支（本机就是 SOC 形态，不是 SDIO
   COMBO）直接回调 `mtk_wcn_wlan_probe()`，也就是**去加载闭源 wlan 驱动**；
   只有 COMBO 形态才发 WMT Wi-Fi func-ctrl。BT 用的那条 STP 通道能给我们的只有
   BT 任务，拿不到 Wi-Fi。
3. **上游没有可复用的驱动。** 本树 `drivers/net/wireless/mediatek/` 只有
   `mt76`（7603/7615/7915/7921/7925/7996 这些独立或 PCIe/USB 芯片）和 `mt7601u`；
   没有匹配 `mediatek,wifi` / `mediatek,mt6853-wifi` / MT6631 / gen4m 的驱动。
   新版上游的 MT7986 SoC 形态虽然也是"AP 侧 PDMA + MCU 命令"，但它是
   **AP 自己把 WM/WA 双固件搬进 WF MAC SRAM 再放核**；本机是
   **CONNSYS MCU 跑 soc2_0_ram_wifi ram code**，AP 只挂 PDMA —— 可当参考层，
   不能直接套。

## 参考项目核查：MT6895-Mainline/linux

> **2026-11-19 23:40 更正：这个仓库的 `6.18-mt6895-xiaomi-xaga` 分支里已经有完整的
> Wi-Fi 移植，见下一节。下面 7.2 分支的结论仍然成立（7.2 分支没带）。**

- 默认分支 `7.2-mt6895-xiaomi-xaga`，2026-11-18 仍在更新。
- `arch/arm64/boot/dts/mediatek/mt6895-xiaomi-xaga.dts` **只有 DT 节点**
  （`consys@18000000` / `wifi@18000000` / `bt@18000000` / `connfem`），
  注释自己写明：节点是 "copied from downstream mt6895.dts … so the downstream
  fullmac driver can find the reserved EMI/DMA areas" —— 意思是**给下游驱动铺路**，
  不是他们自己写了驱动。
- 该仓库 `drivers/net/wireless/mediatek/` 只有上游 `mt76`、`mt7601u`；
  `drivers/misc/` 下没有 `mediatek`；`drivers/bluetooth/` 只有上游 btmtk 家族；
  org 仓库列表（linux / initramfs / quirks / libfprint / fpc1540-ta /
  vaapi-mtk-vcp / rootfs / mtk-mod-tee-nogz / mtk-ccci-userspace /
  modemmanager-mtk-soc / libcamera）里**没有 Wi-Fi 项目**。
- 结论（仅就 `7.2-mt6895-xiaomi-xaga` 而言）：该分支只铺了 DT，没有驱动代码。

## 关键发现：6.18 分支带完整 gen4m + conninfra 移植

`6.18-mt6895-xiaomi-xaga` 分支的 `drivers/misc/mediatek/connectivity/` 下有：

| 目录 | 内容 |
|---|---|
| `wlan_drv_gen4m/` | **厂商 gen4m 驱动源码**：`chips/ common/ mgmt/ nic/ nan/ os/ include/ wlan_service/ dvt/`，外加 `Makefile.openwrt`、`Makefile.x86`、`build_wlan_drv.mk` |
| `wlan_adaptor/` | `wifi_pwr_on.c`、`wmt_cdev_wifi.c`、`wlan_ring.c`、`fw_log_wifi.c`；导出 `mtk_wcn_wlan_reg()` / `mtk_wcn_wlan_unreg()` / `mtk_wcn_wlan_func_ctrl()` |
| `conninfra/` | 连接基础设施（`base/ conf/ core/ drv_init/ platform/ src/ include/`） |
| `connadp/ connfem/ compat/` | 适配层、FEM/ANTSEL、兼容垫片 |

证据链：

- `connectivity/Kconfig`：`MTK_COMBO`（help 写明 "downstream MediaTek connectivity
  stack for MT6895 (CONNAC2X2 SOC7_0)"）、`MTK_COMBO_CHIP_CONSYS_6895`、
  `MTK_COMBO_WIFI`。
- `arch/arm64/configs/xaga.config` 里这三项都是 `=y`，并带 `CONFIG_CFG80211=y`、
  `CONFIG_MAC80211=y`。
- 提交历史：`2026-08-28 misc/mediatek: add MT6895 connectivity and WiFi driver port`，
  其后只有一条 `2026-08-25 conninfra: consys_hw: bound the g_hw_init_done wait`。
- `chips/` 目录：`common, connac, mt6632, mt7663, mt7668, mt7915, mt7961, soc2_1x1,
  soc2_2x2, soc3_0, soc5_0, soc7_0`；`Makefile` 的 `WLAN_CHIP_LIST` 用
  `-UCONNAC -USOC2_1X1 -USOC2_2X2 -UMT7915 -USOC3_0 -USOC5_0 -USOC7_0` 选芯片。
- 源文件头是 `SPDX-License-Identifier: GPL-2.0` + `Copyright (c) 2019 MediaTek Inc.`，
  不是逆向产物。
- **它支持 `_HIF_AXI`（SoC 形态）**：`chips/soc2_1x1/soc2_1x1.c` 的
  `bus2chip_cr_mapping` 就写着 `CONN_HIF (PDMA)`、`CONN_HIF_ON (HOST_CSR)`、
  `WF_UMAC_TOP (PLE/PSE/PP)`、`WF_PHY`、`WF_LMAC_TOP`、`WF_SYSRAM`、`MCU_SYSRAM`
  —— 和我们这台机的 0x18000000 结构同族。

对本项目的意义：**路线 B 从"没有源码"变成"有可参考的完整源码"**。差别在于
MT6895 用 `conninfra`（mbox 模型）做连接域的电源/总线控制，而 MT6853 用
`wmt/consys`（我们自己的 `mtk-consys.c` + BTIF/STP）。要补的就是这一层 glue：
MT6895 的 `wlan_adaptor` 提供 `mtk_wcn_wlan_func_ctrl()` 给 wmt 侧调用，
我们这边等价物是"由 `mtk-consys` 负责 paldo/放核，再回调 gen4m 的 probe"。

仍未确定的两点：① 本机该用哪张 chip 表（`soc2_1x1` 还是 `connac`，我们自己的
vendor .ko 里是 `mt66xx_chip_info_connac2x2`）；② MT6853 的 Wi-Fi 固件由 CONNSYS
MCU 装载，所以 gen4m 的 `fw_dl_ops` 走不到，要确认它的 MCU 握手能接受"固件已就位"。

## 三条路线

| 路线 | 内容 | 代价 | 风险 |
|---|---|---|---|
| A 自己写主机驱动 | 以 `mt76` 的 `mt7915`/`mt7986` MAC 层为骨架，重写 AXI/PDMA HIF + MCU 命令层，先做 scan/connect | 数月（`source` 量级：厂商 .ko 约 4.6 MB 目标码） | 最高，且中间态无法验收 |
| B 移植厂商 gen4m 源码 | **有源码可参考**：参考仓库 `6.18` 分支内嵌 gen4m + wlan_adaptor + conninfra（GPL-2.0，MediaTek 版权头）。我们的树里没有，同 SoC 其它厂商 Release 也只有 `connectivity/{bt,common}` | 需把 conninfra 那层换成我们的 `mtk-consys`，并选定芯片 flavor | 高，但路径明确；见[移植计划](../reference/mt6895-wifi-port/PLAN-20261119.md) |
| C USB 主机 + USB Wi-Fi/以太网 dongle | 上游有现成驱动（mt7601u/rtl8xxxu/cdc_ether 等）；MT6895 项目已验证 `usb-role-switch` + 充电器 OTG 升压的写法，本机 MT6853 同为 mtu3 + 充电器 OTG，机理一致 | 1–2 天 | 低；缺点是要占用唯一的 USB 口（调试通道会断） |

**建议**：按用户决定走 **B**（参考 6.18 分支的移植）。第一步不是写代码，而是
**把参考树镜像到本机**——本机 `github.com`/`codeload` 全部 504，`api.github.com`
只有 60 次/小时，抓不动上千个文件。骨架（`mtk_wlan_consys` glue）已经落地并随
内核编译通过，源码一到位就能接上。C 保留作为"先让这台机上网"的兜底。

## 已经落地的 Wi-Fi 侧状态（本轮）

- `wifi@18000000` 节点、1 MiB CSR 窗口、IRQ 377、`wifi_mem` 6 MiB
  （`0xbe000000`）保留内存、`vcn33_1/2` 供电都已在 DT 里就位。
- CONNSYS 启动时把 `soc2_0_ram_wifi_3c_1_hdr.bin`（252836 B，头
  `2104151247000000ALPS`）搬到 EMI 偏移 `0x1d0000`，并把入口 `0xf01d0000`
  写进 MCU 寄存器 `0x18002508`；BT 侧同款入口是 `0xf0110000` / `0x18002504`。
- 新增只读诊断 `debugfs/mtk_consys/wf`：打印 MCU 的 BT/Wi-Fi 固件入口、
  `hif_on`，以及厂商 `connac2x2ShowHifInfo()` 读取的那几个 WF CSR
  （`0x1800713c`、`0x180bc010..0x180bc020`、`0x180c1144`）。
  它只读、不上电、不放核，用来记录"没有主机驱动时 WF 块的真实状态"。

## 如果继续走 A/B，里程碑怎么切

| 里程碑 | 内容 | 怎么算过 |
|---|---|---|
| M1 | `mtk_consys/wf` 读数稳定、与厂商 .ko 的期望一致；确认 WF 块在 CONNSYS 供电后是否应答 | 同一地址连续多次读一致，且与 vendor `asicGetChipID` 路径读到的 ID 匹配 |
| M2 | 在 wifi_mem 里建 PDMA TX/RX 环（对照 `axiAllocHifMem`/`axiDmaSetup`/`halWpdmaInitTxRing`） | 环基址/长度与厂商日志一致，HIF 中断能进 |
| M3 | 通过 MCU 命令通道取回固件版本（gen4m `nicCmdEventQuerySwVersion`） | 拿到非零版本号 |
| M4 | 挂 `cfg80211`/`mac80211`，做被动扫描 | `iw dev wlan0 scan` 有 BSS |

## 固定参考值

| 项目 | 值 |
|---|---|
| Wi-Fi 固件 | `soc2_0_ram_wifi_3c_1_hdr.bin`，252836 B，sha256 `0fde01bc…8904` |
| 厂商驱动 | `wlan_drv_gen4m.ko`，4851654 B，sha256 `f1cbf1d2…3695` |
| 固件 EMI 偏移 / 入口 | `0x1d0000` / `0xf01d0000`（寄存器 `0x18002508`） |
| BT 固件 EMI 偏移 / 入口 | `0x110000` / `0xf0110000`（寄存器 `0x18002504`） |
| Wi-Fi CR 窗口 | `0x18000000` + 1 MiB，GIC SPI 377 |
| Wi-Fi 保留内存 | `0xbe000000` + 6 MiB（`shared-dma-pool`） |

RE 细节（符号地址、probe 流程、寄存器偏移）见
[gen4m 结构笔记](../reference/notes/pecm30-wlan-gen4m-architecture-20261119.md)。
