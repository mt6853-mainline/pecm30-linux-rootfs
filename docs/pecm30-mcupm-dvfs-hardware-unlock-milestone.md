# OPPO A53 5G (PECM30 / MT6853) MCUPM 硬件锁破除与 2.40 GHz 全链路验证报告

## 1. 核心成果概述

本阶段成功实施了对 OPPO A53 5G (`PECM30` / MT6853 天玑 720) 硬件微控制器（MCUPM）物理分区的逆向工程与在板刷写，破除了原厂对大核频率的硬件限制，完成了全链路验证：

1. **MCUPM 物理固件成功打补丁并刷入**：
   - 物理主分区 `/dev/sdc43` (`mcupm_1`, 1MB) 刷入了大核 Top Turn Point 提升至 **2400 MHz**（`0x0960`）的固件。
   - 物理备份分区 `/dev/sdc44` (`mcupm_2`, 1MB) 保持原厂状态完好未动，作为硬件级砖机兜底。
2. **BootROM -> Preloader -> ATF -> LK 加载链验证通过**：
   - 在安全启动关闭状态下，Preloader 成功加载 `/dev/sdc43`，RSA 证书验证直接放行（`cert vfy(0 ms)`），并将固件部署到 DRAM `0x7C000000` 释放 MCUPM 复位。
3. **真实负载与桌面全频段稳定运行**：
   - **大核 (CPU6–CPU7)**：由 2.21 GHz 硬件上限解锁并稳定运行至 **2.40 GHz**，`schedutil` 调速器 16 档完整调度。
   - **小核 (CPU0–CPU5)**：16 档完整调度，最高达 **2.00 GHz**。
   - **GPU (Mali-G57 MC3)**：`simple_ondemand` 调速器 8 档完整调度，最高达 **950 MHz**。
   - **显示与图形桌面**：Plasma Mobile (`kwin_wayland` / `plasmashell`) 保持原生 **1080x2400 @ 90Hz** 稳定加速渲染。

（MCUPM 2400MHz 调频与桌面实机验证截图未随仓库发布。）

---

## 2. 逆向工程与硬件架构深度结论

在此前分析中，我们系统梳理了天玑 720 (MT6853) 的三级启动固件与 DVFS 调度机制，得出了决定性的结论：

### A. eFuse 与 SegCode 的处理层级
- **Preloader (位于 `boot1`)**：是全系统中**唯一定义并直接读取物理 eFuse** 的阶段。Preloader 读取晶圆分箱 eFuse 寄存器得到 `SegCode`（天玑 720 分箱代码），并将初始 Picachu 电压/频率拟合曲线参数写入 DRAM `picachu@5ff00000`。
- **MCUPM (`tinysys-mcupm-RV33_A`, 32位 RISC-V 协处理器)**：**并不直接访问物理 eFuse**。MCUPM 负责控制物理 PMIC 供电轨（`vproc1`, `vproc2`, `vsram_proc1`, `vsram_proc2`）与硬件跳频寄存器（MMIO `0x1011b000`、`0x1011c000`、`0x0c530000`）。
- **LK (Little Kernel)**：仅做日志与转储记录，在启动流程上晚于 MCUPM 数百毫秒，无权且无法在硬件早期初始化 DVFS。

### B. 为什么刷其他机型镜像无效，而直接改 MCUPM 必定可行
- 如果直接刷入天玑 800U 的未修改镜像，因 `boot1` 中的 Preloader 依然读取物理 eFuse 并把 720 的 `SegCode` 传入共享内存，固件在读取后依然会压制频率。
- 但在 `mcupm_1` 固件中，包含一个独立的硬件 Turn Point 静态配置表（位于文件偏移 `0x014550`）：
  - **小核集群 (Cluster 0)**：`2000 MHz` (`0x07d0`), `1500 MHz` (`0x05dc`), `650 MHz` (`0x028a`)
  - **大核集群 (Cluster 1)**：原厂写死为 **`2210 MHz`** (`0x08a2`), `1650 MHz` (`0x0672`), `725 MHz` (`0x02d5`)
  - **CCI 总线 (Cluster 2)**：`1400 MHz` (`0x0578`), `1050 MHz` (`0x041a`), `450 MHz` (`0x01c2`)
- 通过将大核集群顶部转折点从 `0x08a2` (2210) 补丁修改为 `0x0960` (2400)，直接消除了固件内部对大核升频的 Turn Point 限制。

---

## 3. 实机校验数据与硬件指纹

### A. 物理分区哈希比对
在设备端执行校验，确认主分区为补丁固件、副分区为原厂固件：
```bash
[root@pecm30 ~]# sha256sum /dev/sdc43 /dev/sdc44
ff01c499010d011458d8609f92fa8682e9f7fae8e7bcbe652a03f7499b7aa181  /dev/sdc43 (mcupm_1, Patched 2400MHz)
33f6cfce29d4af0856e64427f9e8de7bc7cbaa9a7bb2528c6d3b68dea5f43914  /dev/sdc44 (mcupm_2, Factory Stock)
```

### B. 内核系统版本与运行时间
```bash
[root@pecm30 ~]# uname -a && uptime
Linux pecm30 7.3.0-00055-g3eb8974ab7f6-dirty #251 SMP PREEMPT Sat Nov 21 20:20:50 CST 2026 aarch64 GNU/Linux
 13:45:39 up 7 min,  3 users,  load average: 0.06, 0.20, 0.14
```

### C. 大核 2.40 GHz 真实频段停留统计 (`time_in_state`)
```bash
[root@pecm30 ~]# cat /sys/devices/system/cpu/cpu6/cpufreq/stats/time_in_state | tail -n 8
1534000 47
1650000 47
1837000 72
1993000 56
2118000 35
2210000 36
2306000 31
2400000 1234
```
> 大核在调度器压力下顺利冲顶并在 2.40 GHz 下稳定执行了 1234 个 tick，未发生任何降频或供电欠压宕机。

### D. GPU 与显示子系统状态
```bash
[root@pecm30 ~]# cat /sys/class/devfreq/13000000.gpu/cur_freq
950000000
[root@pecm30 ~]# cat /sys/class/graphics/fb0/virtual_size
1080,2400
```
Mali-G57 处于最高 950 MHz 性能档，Wayland 会话正常渲染。

---

## 4. 固件恢复与应急预案

由于始终严守主线只用 `fastboot boot` 瞬态加载、不刷写 `boot`/`recovery`，且保留了 `/dev/sdc44`：
- 若后续有任何需要恢复官方出厂 MCUPM，只需在系统内一行命令写回：
  ```bash
  dd if=/dev/sdc44 of=/dev/sdc43 bs=4096 conv=fsync
  ```
- 手机物理 `boot1` 未受任何触碰，BootROM 和 Preloader 拥有绝对硬件级防砖保障。
