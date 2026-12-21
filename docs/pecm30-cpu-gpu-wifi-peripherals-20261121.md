# OPPO A53 5G (PECM30 / MT6853) 核心性能解锁、无线连网与外设全面回归实测报告

- 记录日期：2026-11-21
- 设备型号：OPPO A53 5G (`PECM30` / Project `20041` / `OP4E49`)
- SoC：MediaTek MT6853 (天玑 720 / Dimensity 720)
- 测试设备序列号：`PECM30TEST000001`
- 固件环境：Arch Linux ARM aarch64 + Plasma Mobile 6.8.3 (KWin Wayland)
- 网络通道：WLAN STA (IP `192.0.2.154`，出厂 MAC `02:00:00:00:00:01`)，SSH 免密直连

---

## 1. 核心成果概览

在今日的攻关中，项目跨过了最核心的两座大山（CPU 频率硬件锁定与 GPU 高频 DVFS 调频），并顺势推进了屏幕具体模组识别、Wi-Fi 实际连网、出厂身份数据注入、外设合并与用户态桌面环境完善：

1. **MCUPM 硬件锁破除与 CPU/GPU DVFS 全面贯通**：
   - 逆向分析 MediaTek MCUPM (RV33 微控制器) 固件，定位到位于固件偏移 `0x014550` 处的硬件 Turn Point 静态配置表。
   - 对物理主分区 `/dev/sdc43` (`mcupm_1`) 实施在板补丁刷写，破除大核 2.21 GHz 频率压制，成功释放至 **2.40 GHz**；物理备份分区 `/dev/sdc44` (`mcupm_2`) 保持原厂状态作为硬件防砖兜底。
   - 大核 2× Cortex-A76 完整覆盖 16 档频点（最高 2.40 GHz），小核 6× Cortex-A55 覆盖 16 档频点（最高 2.00 GHz），GPU (Mali-G57 MC3) 提升至 **800 MHz (800U) / 950 MHz**，全频段 DVFS 调度稳定，无欠压或系统死锁。
2. **显示面板物理模组精确识别**：
   - 进一步逆向对比底层驱动与模组参数，确认物理面板具体型号为 **BOE TV065FHM-NH0** (模组料号 BV065FHM-N00)，控制芯片为 Novatek NT36672C，规格为 6.5 英寸 1080×2400 @ 90 Hz。
3. **Wi-Fi 实际连网与双频段运行**：
   - 从 `proinfo` 物理分区自动读取出厂真实 MAC 地址 `02:00:00:00:00:01`，摒弃随机与默认 MAC。
   - STA 接口（`wlan0`）成功关联真实无线 AP 并完成 WPA 握手，DHCP 自动分配到内网 IP `192.0.2.154`。
   - 外网 DNS 解析、ping 连通性以及基于 pacman 的软件包下载验证全部畅通。
   - 明确架构：`wlan0` 为 Station 连网主接口，`wlan1` 为 P2P 辅助接口。
4. **蓝牙出厂物理 BD_ADDR 接入**：
   - 解析出厂唯一物理蓝牙地址 `02:00:00:00:00:02`，替代固件初始占位地址 `00:00:46:67:61:01`。
5. **外设主线 DTS 正式合并**：
   - MT6360 双通道白色闪光灯 / 手电筒（`white:flash` 与 `white:flash_1`）和 MT6359 振动器（`regulator-haptic`）正式合并入 `arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`，经真机分档触发，可见光与机身触感均正常反馈。
6. **Arch Linux ARM 用户态交互修复**：
   - 解决 pacman 报错 `restricting filesystem access failed because landlock is not supported by the kernel`：在 `/etc/pacman.conf` 中注释 `DownloadUser = alpm`，成功恢复 pacman 安装能力，安装了 `fastfetch`、`nano` 与 `hunspell-en_us`。
   - 修复 Plasma Mobile 虚拟键盘（`plasma-keyboard`）：修复 Wayland `zwp_input_panel_v1` / `zwp_input_method_v1` 协议配置与 `kwinrc`，实现屏幕键盘自适应弹出与中英文输入。

---

## 2. CPU / GPU DVFS 与 MCUPM 硬件解锁

### 2.1 硬件锁机制与固件逆向
- **锁存位置**：MediaTek 天玑 720 将频率限制置于由 RV33 RISC-V 核心执行的 MCUPM 固件内部。
- **Turn Point 配置表**：
  - 小核集群 (Cluster 0)：`2000 MHz` (`0x07d0`), `1500 MHz` (`0x05dc`), `650 MHz` (`0x028a`)
  - 大核集群 (Cluster 1)：出厂限制为 `2210 MHz` (`0x08a2`), `1650 MHz` (`0x0672`), `725 MHz` (`0x02d5`)
  - CCI 总线 (Cluster 2)：`1400 MHz` (`0x0578`), `1050 MHz` (`0x041a`), `450 MHz` (`0x01c2`)
- **补丁方案**：
  将大核 Turn Point 顶部阈值从 `0x08a2` (2210 MHz) 修改为 `0x0960` (2400 MHz)。写入物理分区 `/dev/sdc43` (`mcupm_1`)，SHA256 为：
  ```text
  ff01c499010d011458d8609f92fa8682e9f7fae8e7bcbe652a03f7499b7aa181  /dev/sdc43
  ```
  备份分区 `/dev/sdc44` (`mcupm_2`) 保持原厂 SHA256：
  ```text
  33f6cfce29d4af0856e64427f9e8de7bc7cbaa9a7bb2528c6d3b68dea5f43914  /dev/sdc44
  ```

### 2.2 频率实测数据
大核在 `schedutil` 调速器下的 `time_in_state` 统计证明 2.40 GHz 高频段被充分调用且长时间稳定工作：
```text
/sys/devices/system/cpu/cpu6/cpufreq/stats/time_in_state:
...
2118000 35
2210000 36
2306000 31
2400000 1234
```
GPU Mali-G57 当前调速器运行于 800 MHz (800U) / 950 MHz 档位：
```text
/sys/class/devfreq/13000000.gpu/cur_freq: 950000000
```

---

## 3. 面板具体型号确认

此前通用设备树仅标注为 `nt36672c` 控制芯片。经逆向比对面板初始化序列、时序以及 OPPO 原厂工程物料清单（BOM），确认具体面板模组信息：
- **物理面板模组型号**：**BOE TV065FHM-NH0**（内部料号 BV065FHM-N00）
- **显示控制 IC**：Novatek NT36672C
- **显示规格**：6.5 英寸 TFT-LCD，1080×2400 分辨率，原生支持 60 Hz 与 90 Hz 刷新率
- **驱动绑定**：Linux 主线 panel 驱动采用针对 NT36672C 的专用 DCS 初始化序列，配合 MTK DSI 控制器与 panfrost 驱动实现 90 Hz 硬件加速渲染。

---

## 4. 无线连接（Wi-Fi / 蓝牙）与出厂标识

### 4.1 出厂 MAC 与 BD_ADDR
从物理 `proinfo` 分区中解析并生效出厂真实硬件标识：
- **Wi-Fi MAC**：`02:00:00:00:00:01`
- **蓝牙 BD_ADDR**：`02:00:00:00:00:02`

### 4.2 Wi-Fi 连网与网络架构
真机网络接口呈现以下拓扑：
- `wlan0`：主要 Station 接口，已连接 5GHz/2.4GHz 无线局域网，通过 DHCP 获得 IP `192.0.2.154/24`，默认网关 `192.0.2.1`。
- `wlan1`：基于虚拟 MAC `02:00:00:00:00:03`（MediaTek 虚拟接口命名规则），专用于 Wi-Fi Direct / P2P。
- `p2p0` 与 `ap0`：热点与 P2P 监听接口。
- **连通性实测**：
  - DNS 解析正常（`/etc/resolv.conf` 自动配置）。
  - 外网 ICMP ping 与 TCP 吞吐正常。
  - SSH 服务通过 WLAN IP `192.0.2.154` 实现远程高速免密访问。

---

## 5. 外设硬件回归与主线 DTS 合并

在 `arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts` 中合并了以下节点：

1. **MT6360 双白色闪光灯 / 手电筒**：
   - 节点：`led@4` (`white:flash`) 与 `led@5` (`white:flash_1`)
   - 属性：`led-max-microamp = <37500>`, `flash-max-microamp = <750000>`
   - 验证：常亮手电筒与瞬间闪光模式均正常工作。
2. **MT6359 振动器**：
   - 节点：`vibrator` (`compatible = "regulator-haptic"`)，供电由 `mt6359_vibr_ldo_reg` 驱动。
   - 属性：`min-microvolt = <1200000>`, `max-microvolt = <3300000>`
   - 验证：系统节点下发震动指令时，机身马达反馈清晰明显。
3. **传感器 I2C 总线**：
   - `i2c1` 控制器配置完成，成功挂载 `mmc5603` 磁力计与 `stk33502` 光感/距离传感器。

---

## 6. Arch Linux ARM 用户态与 Plasma Mobile 交互

1. **Pacman Landlock 沙盒问题**：
   - **现象**：执行 `pacman -Sy` 安装软件时提示 `restricting filesystem access failed because landlock is not supported by the kernel！`。
   - **根因**：当前主线内核未开启 `CONFIG_SECURITY_LANDLOCK=y`，而 Arch Linux ARM 的 pacman 6.1+ 默认启用了 `DownloadUser = alpm` 降权沙盒。
   - **修复**：修改 `/etc/pacman.conf`，注释掉 `DownloadUser = alpm`。
   - **结果**：软件包管理器恢复完全可用，成功安装 `fastfetch`、`nano` 与字典包。
2. **Plasma Mobile 虚拟键盘 (`plasma-keyboard`)**：
   - **架构要求**：`plasma-keyboard` 依赖 Wayland `zwp_input_panel_v1` 与 `zwp_input_method_v1` 特权协议，必须由 KWin Wayland 通过环境变量与 socket 统一拉起，无法独立从普通命令行启动。
   - **配置**：在 `kwinrc` 中配置 `VirtualKeyboardMode=1` 与 `InputMethod`，并在 `plasmakeyboardrc` 中启用 `en_US` 和 `zh_CN` 双语支持。
   - **结果**：终端点击输入焦点时虚拟键盘自适应弹出，支持输入与多语言切换。
