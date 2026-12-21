# PECM30 SCP 固件启动与 CCCI 握手（2026-12-05）

2026-12-10 重要订正：本机原厂 ACK handler 的二进制实际是空实现，SCP-CCISM
未启用；旧文中把通用初始化路径视为本机原厂必需流程、把 Android 热态视为已
初始化该环的说法不再成立。历史实测保留，最新配置/IDA/现场协商证据和待启动
修复见[原厂 CCISM 基线订正](pecm30-radio-auto-recovery-stock-ccism-20261210.md)。

内核：`7.3.0-00055-g3eb8974ab7f6-dirty #303`。
探针：`artifacts/pecm30-scp-probe-kmod-20261205/pecm30-scp-probe.c`。
本文件只记录 SCP（sensor co-processor）启动链；不涉及 CHRE/nanohub 传感器协议。

## 结论

- SCP 固件已能从 TCM 启动，并完成 CCCI 的
  `SHM_INIT -> RBREADY -> MD_STATE` 全流程。
- 默认时钟下 `RBREADY` 约 **74 秒**到达；随后 3 分钟观察稳定，
  `mbox1_clr` 一直为 0，SCP 不再重发 `RBREADY`。
- 两个关键修正是：
  1. `core0 DRAM_ADDR/DRAM_SIZE` 必须是 **`0x97d00000 / 0x13cd`**，
     不是 Android 的 `scp_share` `0x8f000000`。
  2. loader 源使用 LK 的 **`0x97b00000`**，而不是 CCISM 的 `0x8e010000`；
     这样发送 `SHM_INIT` 前清 CCISM 不会再破坏 loader。
- 当前 SCP 很可能仍跑在 26 MHz；Android 的 `scp_dvfs` 会校准到
  250/330/400 MHz。DVFS 尚未接入，因此 74 秒启动时间还有很大优化空间。

## LK 原始 SCP 布局

来自 `device-info/test-boot-20261101-3/pl_lk` 的 LK 日志：

| 区域 | 地址 | 大小 |
|---|---|---|
| loader | `0x97b00000` | `0x4000` |
| firmware | `0x97b04000` | `0xb6600` |
| A_dram | `0x97d00000` | `0x13cd`（5069 字节） |
| A_dram backup | `0x97d01400` | - |
| sensor_data_addr | `0x97f00000` | - |
| SCP share（Android 动态保留） | `0x8f000000` | `0x300000` |
| CCISM SCP | `0x8e010000` | 探针按 `0x8000` 清零 |

LK 的 `scp_region_info` 关键字段：

```text
ap_loader_start       0x97b00000
ap_loader_size        0x4000
ap_firmware_start     0x97b04000
ap_firmware_size      0xb6600
ap_dram_start         0x97d00000
ap_dram_size          0x13cd
ap_dram_backup_start  0x97d01400
sensor_data_addr      0x97f00000
```

主线 DT 已补上 `reserve-memory-scp_share`：
`scp-share@8f000000 { reg = <0x0 0x8f000000 0x0 0x300000>; no-map; }`，
DTB 已编译通过；当前运行内核尚未重启验证。CCCI 启动本身不需要
`0x8f000000`，但后续 CHRE/nanohub 需要它作为 AP<->SCP 共享 DRAM。

## 启动与握手流程

探针实际使用的参数：

```bash
sudo insmod pecm30-scp-probe.ko \
  probe=0 smc_req=1 enable_sram=1 force_clk_enable=1 \
  release_core=1 assert_reset=1 reload_loader=1 \
  loader_src=0x97b00000 loader_size=0x4000 \
  preload_firmware=1 firmware_src=0x97b04000 firmware_size=0xb6600 \
  dram_addr=0x97d00000 dram_size=0x13cd \
  post_release_ms=3000 dump_tbuf=1 \
  send=1 send_md_state=1 md_state=0 \
  clear_ccism=1 poll_ms=30000 recv_timeout_ms=300000 \
  ack_reply=1 observe_ms=180000 observe_poll_ms=30000
```

步骤：

1. 断言 SCP reset，把 `0x97b00000` 的 16 KiB loader 写入 TCM，
   并把 firmware 预装到 `TCM + 0x4000`；region info 的
   `ap_loader_start/ap_firmware_start/ap_dram_start/ap_dram_size`
   同步改成实际值。
2. 设置 `core0 DRAM_ADDR=0x97d00000`、`DRAM_SIZE=0x13cd`，释放 core0。
3. 等待 `mbox1_clr` 的 ready pin 15（`0x8000`）。
4. 清零 CCISM SCP `0x8e010000 + 0x8000`。
5. 在 mbox1 slot 0 写入 `ccci_ipi_msg{md_id=0, op_id=2, data=0x8e010000}`，
   置 send pin 0。
6. 等待 recv pin 9（`0x200`），读取 slot 18/19。
   实测为 `raw=00000000/00000002`，即 `md_id=0, op_id=0 (SCP_STATE),
   data=2 (RBREADY)`。
7. 清 pin 9，然后在 mbox1 slot 0 发送
   `ccci_ipi_msg{md_id=0, op_id=1 (MD_STATE), data=0}`。
8. 之后 SCP 进入稳定运行，不再重发 `RBREADY`。

## 实测证据

`artifacts/pecm30-scp-probe-kmod-20261205/dmesg-20261205-scp-full-auto.log`：

```text
[14744.556899] tcm-after-loader: 04c0006f 97b00000 00004000 97b04000 ...
[14747.615089] post-release mbox1 set=00000000 clr=00008000 ready_bit=1
[14747.616213] SHM_INIT sent payload=0000/0002/8e010000
[14867.585490] send result waited=74310ms clr=00000200 set=00000000 recv_bit=1
[14867.585697] reply slot=18 md=0 op=0 value=00000002 raw=00000000/00000002
[14867.585709] acked reply clr now=00000000
[14867.585727] MD_STATE sent payload=0000/0001/00000000
[15061.199019] obs 120000ms clr=00000000 set=00000000 pc=000129da tbptr=00001818 slot=00000000/00000002
```

`reply slot` 在整个 3 分钟观察窗口只出现一次；`clr` 始终为 0，
说明 `MD_STATE` 已满足 SCP 的状态机，`RBREADY` 不再重试。

## 尚未完成

- **SCP DVFS**：当前未接 `scp_dvfs`，默认时钟下启动约 74 秒。
  接入 250/330/400 MHz 后应显著缩短。
- **持久化驱动**：当前是 one-shot probe；还需要 mailbox IRQ、
  常驻 worker 和 CCCI port 层，才能长期服务 SCP。
- **`reserve-memory-scp_share`**：DT 已补 `0x8f000000 + 0x300000` 的
  `no-map` 保留，DTB 已编译；待下次启动验证实际保留结果。
- **CHRE/nanohub**：SCP 固件是 CHRE；要接传感器还需要 nanohub
  主机协议和对应 IPI 通道。IMU 仍走 AP SPI2 直驱，不依赖 SCP。
- **MD 联动**：`MD_STATE` 目前发 0（INVALID）。等 MD runtime 可用后，
  应按 `ccci_fsm_get_md_state_for_user()` 发送 1/2/3。

## 安全边界

本轮没有刷 `boot/recovery/LK/GPT`，没有改分区，没有切 USB role；
只通过临时模块读写 SCP TCM/寄存器、mbox 和 CCISM。

## 2026-12-06 补充：冷启动现状（已修正早期判断）

早期从 Linux 冷启动时观察到 TCM 读回全 0、写入疑似被丢弃，于是曾判断
SCP SRAM 供电/隔离必须由 Android/LK 预先建立。后续探针否定了这个结论：
stage2 的 AO 握手、stage3 的 SMC 资源请求之后，TCM 的 32/16/8 位读写
均成功，冷态扫描也能读到大量非零字。**真正还缺的是正确的 SCP 核启动
与 TCM 镜像，而不是“TCM 完全不可写”。**

当前冷态证据：

- `core0` 可读，`DRAM_ADDR/DRAM_SIZE` 已是 `0x97d00000/0x13cd`；
- `core0 STATUS(+0x70)=0`、`PC/LR/SP=0`，说明核没有进入运行状态；
- `clkreg` 的 `clk_en=0x00030007`、SRAM PDN 寄存器为 0，基本时钟门已开；
- 之前 `tcm-boot-20261206.bin` 只是“运行中 TCM + 改入口字”，其中包含
  SCP 的运行时数据页，不是合法冷启动镜像。

因此短期验证仍可沿用 Android 热重启路径验证 CCCI，但冷启动目标已经明确为：
用干净的 loader+firmware 镜像复现原厂 full-reset，并修正 AO 握手/复位时序。

长期方案仍是补主线 SCP 电源域/clock gate（或 remoteproc）驱动。

## 2026-12-06 补充二：原厂 SCP 上电/复位时序（从 vendor 4.14 内核逆向）

为了让 SCP 在 Linux **冷启动**下可用（不需要先跑一次 Android），
把原厂 4.14 内核中的 SCP 时序逐条还原。以下地址/偏移均以
`work/stock-android-kernel-20261206/Image.sanba`（与
`artifacts/android-sensors-20261123/kallsyms.txt` 同源）为基准：
`file_off = kallsyms_addr - 0xffffff8490680000`。

### 1. 三个 ioremap 窗口与全局表

`scp_device_probe` 按 DT `reg` 顺序把前 8 个窗口存到全局
`0xffffff8494912000 + {0x88,0x90,0x98,0xa8,0xb0,0xc0,0xa0,0xb8}`：

| 全局偏移 | DT reg-name | 物理地址 |
|---|---|---|
| `+0x88` | `scp_sram_base` | `0x10500000` |
| `+0x90` | `scp_cfgreg` | `0x10724000` |
| `+0x98` | `scp_clkreg` | `0x10721000` |
| `+0xa8` | `scp_cfgreg_core0` | `0x10730000` |
| `+0xb0` | `scp_cfgreg_core1` | `0x10740000` |
| `+0xc0` | `scp_bus_tracker` | `0x10752000` |
| `+0xa0` | `scp_l1creg` | `0x10760000` |
| `+0xb8` | `scp_cfgreg_sec` | `0x107a5000` |
| `+0x80` | （`scpsys` 节点 reg[0]） | `0x10001000` |

注意：`scp_enable_sram` 的 SRAM PDN 写的是 **clkreg `0x10721000`**
（+0x2c/+0x80/+0x84/+0x94），与我们探针此前的假设一致；
`core0` 是 `0x10730000`（+0x0 释放复位、+0x4 断言复位、+0x44/+0x48
DRAM 地址/长度、+0x54 `SCP_A_GENERAL_REG5`/`CORE0_REBOOT`、
+0x70 `CORE0_STATUS`，bit1 为 `B_CORE_HALT`）。

### 2. `scp_enable_sram()`（=`0xffffff84915184d0`）

```c
for (mask = 0xffffffff; mask; ) {
        mask >>= 1;
        writel(mask, clkreg + 0x80);
        writel(mask, clkreg + 0x84);
}
writel(0, clkreg + 0x2c);
writel(0, clkreg + 0x94);
```

### 3. `scp_awake_lock(0)` / `scp_awake_unlock(0)`（SCP AO 握手）

写 **INFRACFG_AO `0x10001000`**：

```c
/* lock（请求 SCP 保持 awake）*/
writel(0xa1, infra + 0xb14);
while (((v = readl(infra + 0xb14)) & 0xf0) != 0xa0 || (v & BIT(0)))
        udelay(42950);          /* bit0 清零前每约 43 ms 重试 */
writel(0xa1, infra + 0xb18);

/* unlock */
writel(0xa2, infra + 0xb14);
/* 等 (v & 0xf0) == 0xa0 且 bit1 清零 */
writel(0xa2, infra + 0xb18);
```

注意方向：原厂等的是对应 ACK 位**清零**，不是置位。旧探针按“置位即
ACK”实现，会把 `b14` 的瞬时 `0xa1/0xa2` 误判为成功，实际没有完成握手。
超时路径只写 `clkreg+0x98 = 0x10000`，随后排队 SCP reset；并不在本函数里
写 `core0+0x34`（此前的反编译记录有误）。
LK payload 的 SCP 寄存器表（`0x4c4d787c` 起，见下表）同样包含
`0x10001b14/0x10`，可交叉印证该寄存器属于 SCP 子系统。

### 4. `scp_sys_reset_ws()`（=`0xffffff8491512ec0`）顺序

1. `scp_resource_req(1)` → SMC `0xc2000232`；
2. `scp_pll_ctrl_set(1, 26)`（走 clock framework，把 SCP 时钟切到 26 MHz）；
3. 按 reset type 分支：
   - type=1：只写 `core0+0x4 = 1`；
   - 其他：先等 `core0+0x70` bit1（`B_CORE_HALT`），再写
     `core0+0x4 = 1`、`core0+0x54 = 1`；
4. `scp_sys_full_reset()`（清 TCM、按 region_info 重载）；
5. `core0+0x44 = dram_addr`、`core0+0x48 = dram_size`；
6. `core0+0x0 = 1`（释放复位，开始运行）。

`+0x54` 是通用寄存器 `SCP_A_GENERAL_REG5`，在 XAGA/vendor 头文件中命名为
`SCP_GPR_CORE0_REBOOT`，不是只读的 halt 状态位。现场日志里“读回仍为 1”
不能单独证明核已 halt，必须同时看 `+0x70`、`PC/LR/SP` 和 mbox ready pin。

### 5. `scp_init()`（=`0xffffff8493354310`，module_init）顺序

`scp_dvfs_init()` → `wait_scp_dvfs_init_done()` →
`scp_pll_ctrl_set(1, 26)` → `scp_resource_req(1)` →
注册 platform driver（`scp_device_probe` 才 ioremap）。

### 6. LK payload 中的 SCP 寄存器窗口表

`0x4c4d787c`（每项 `{addr, len}`）：

```text
10721000 120 | 10724000 170 | 10730000 180 | 10732000 260 | 10733000 120
10750000 330 | 10751000 010 | 10751400 070 | 10752000 340 | 107a5000 110
10001b14 010
```

### 7. 探针更新

`out/scp-pwr/scp-pwr.c` 已重写为按原厂顺序分阶段执行：

- stage1 只 dump（SPM `0x10006000`、INFRACFG_AO、clkreg、cfg、core0、
  mbox0、SRAM 首 4 字）；
- stage2 `scp_awake_lock` 握手；
- stage3 SMC `scp_resource_req(0/1)`；
- stage4 断言复位 + `scp_enable_sram` 递增掩码 + SRAM 读写测试；
  其中 wait-clear 只作诊断：vendor type=1 路径写 `core0+0x4` 后 readl
  结果被丢弃，并不轮询自清零，type!=1/3 才补写 `+0x54`；
- stage5 释放复位 + 再测；
- stage6 `scp_awake_unlock`。

阶段之间都 dump + 读写测试，冷启动下到底卡在哪一步可以直接从
`dmesg | grep scp-pwr` 看出来。

### 8. TOPCKGEN `CLK_CFG_0` 的 SCP mux（从 vendor clk 表解码）

`clk_mt6853_top_probe`（`0xffffff8490dd2410`）注册了 62 个 mux
（表 `0xffffff8492389ec0`）和 21 个 gate（表 `0xffffff849238ae40`）。
mux 表每项 0x40 字节，字段：`id`、`num_parents=4`、
`mux_ofs/set_ofs/clr_ofs/upd_ofs`、`mux_shift/mux_width`、`upd_shift`。

| clock id | mux 寄存器 | shift | width | update |
|---|---|---|---|---|
| `0x99` | `0x10000010` | 0 | 3 | `BIT(0)@0x10000004` |
| `0x9a` | `0x10000010` | 8 | 2 | `BIT(1)` |
| **`0x9b` = CLK_TOP_SCP_SEL** | **`0x10000010`** | **16** | **3** | **`BIT(2)`** |
| `0x9c` | `0x10000010` | 24 | 3 | `BIT(3)` |

DT `scp_dvfs { clocks = <&topckgen 0x9b> ... }` 正好对应 id `0x9b`。
20261205 的探针已经用的是 shift 16 + `BIT(2)` update（`TOP_SCP_MUX_SHIFT`），
所以“把 scp_sel 改成 26 MHz 无效”是真的无效：热态 `top_cfg0=0x03000202`
里 SCP mux 本来就是 0（26 MHz）。**冷启动缺的不是这个 mux。**

### 9. 冷启动上电疑点与下次实验

热态（Android 遗留）与冷态的 SCP 内部寄存器几乎一致（`clk_sw=0x100`、
`clk_en=0x30007`、`clk_safe=0x3`、SRAM PD 全 0、`cfg=0x200`），
但冷态 TCM 读写被丢弃、core0 PC=0。因此最可能是 **SCP 总线/MTCMOS
电源门控未打开**（vendor 内核本身不做这个动作，它依赖 LK/ATF 的
上电结果），而不是时钟 mux。

新探针 `out/scp-pwr/scp-pwr.c` 现在会 dump：
SPM `0x10006000`、INFRACFG_AO `0x10001000+0xb00`、
TOPCKGEN `0x10000000`、SYSON `0x10720000`、clkreg/cfg/core0/mbox0。
下次设备回来时先跑热态与冷态各一次，对比出具体哪个 gate/pwr 位不同，
再决定是否补 `pmdomain`/clock gate 驱动；不要在电源门控未知时直接
整机睡眠或尝试休眠 SCP。

## 2026-12-06（设备离线，纯本地）：冷启动目标被证实可行 + LK/原厂结构澄清

设备本轮在 Android 侧但 USB 已拔（`lsusb` 无 0e8d/22d9），无法 `fastboot boot`，
以下全部是本地逆向结论与探针升级。

### 1. 关键证据：原厂内核从**冷启动**自己就把 SCP 拉起来了

`artifacts/android-sensors-20261123/dmesg.txt`（Android 正常开机日志）里
`scp_init` 是 initcall，在 **2.27 s** 时完成整条链路，与 LK 无关：

```text
[SCP] sram base = ... c0000 / cfg / clkctrl / cfg_core0 ... / scpreg.scp_tcmsize = 786432
[SCP] core_0 enable
[SCP] scpreg.scpsys = ...
[SCP] scp_region_info = <sram virt> + 0x4      <-- region_info 就在 TCM 偏移 4
[SCP] loader image mem: virt:... - ...+0x4000  <-- loader 16 KB
[SCP] scp_ap_dram_virt map: 0x97d00000 + 0x13cd
[SCP] reset_scp: done                          <-- 冷启动成功
```

结论：**SRAM 可写 + 内核侧复位释放是原厂冷启动的正常路径**，我们复现
`scp_enable_sram` / `scp_sys_reset_ws` 的方向是对的；“必须靠 LK/Android 遗留”
只是我们复现不完整时的现象，不是硬件限制。

### 2. 原厂 `scp_device_probe` 只做 ioremap，`scpsys_device_probe` 只 map 0x10001000

`scp_device_probe`（`0xffffff8491513a40`）依次 `platform_get_resource` +
`devm_ioremap_resource` 8 个窗口（+0x88 sram、+0x90 cfg、+0x98 clk、
+0xa8 core0、+0xb0 core1、+0xc0 bus_tracker、+0xa0 l1c、+0xb8 cfg_sec），
然后 `request_threaded_irq` 两次、`mtk_mbox_probe` ×5（`+0x0/0xe8/0x1d0/
+0x2b8/0x3a0` 对应 mbox0..4）、`mtk_ipi_device_register`（29 个 IPI）、
`ulposc_cali_init`。**没有任何 clk_enable / pm_runtime / power-domain 操作。**

`scpsys_device_probe`（`0xffffff84915142f0`）只把 `0x10001000` 映射到
全局 `scpreg+0x80`，同样不做上电。⇒ SCP 的上电/复位完全由
`scp_enable_sram()` + `scp_awake_lock()` + `scp_sys_reset_ws()` 这三段
裸寄存器序列完成，也就是我们探针照抄的那三段。

### 3. `scp_resource_req()` 的实际用法

`scp_resource_req`（`0xffffff8491518690`，SMC `0xc2000232`）全部调用点：

| 调用点 | 参数 | 时机 |
| --- | --- | --- |
| `scp_init` | 1 | 注册驱动前 |
| `scp_sys_reset_ws` | 1 | 复位前 |
| `scp_A_ready_ipi_handler` | 0 | SCP 报 ready 后释放 |
| `/proc/scp_dvfs/resrc_req` | 0..7 | 调试用 |

即原厂只用 0/1，resource 2（26 M）/3（BUS）在内核里**没有**使用点；不必指望
SMC 去开总线电源。

### 4. LK 侧结论（`lk.img` 静态分析）

- `lk.img` 是 **ARM32**，文件头 0x200 字节，**加载基址 0x4c400000**
  （用绝对字面量分布验证；`lk_main_dtb` 在文件 0xfb890 → VA `0x4c4fb890`）。
- 镜像里自带 LK 自己的 DT：解出为 `work/lk_main.dts`（源文件
  `work/lk-mt6853.img`）。其中 `scp@10500000` **status = "okay"、
  core_0 = "enable"、scp_sramSize = <0xc0000>**，另有
  `reserve-memory-scp_share`（0x300000 @ 0x50000000+）与 `scp_infra`、
  `scp_dvfs`、`scp_par_clk: syson@0x10720000`。
- LK 代码里有 `load_scp` / `load_scp_image` / `platform_fdt_scp` /
  `scp_region_info->{ap_loader_start,ap_firmware_start,ap_dram_start,...}` /
  `[SCP] load_scp_image %s %d bytes` 等字符串，说明 LK 会**把固件装进 DRAM**
  并填 `scp_region_info`；但它**不启动 SCP 核**（没有 core0 reset 释放）。
- 该 build 里 `"Turn on SCP"/"Turn off SCP"/"oem scp_status"`（fastboot oem
  scpctl 的文案）在二进制中**没有任何绝对指针引用**，即这些命令可能是死代码，
  不要指望 `fastboot oem scpctl` 能改状态。
- 结论修正：从 `fastboot boot` 进 Linux 时 SCP 核确实未启动，但 TCM 本身
  在 AO/SMC 步骤后可读写；不能再用“TCM 写被丢弃”解释所有失败。

### 5. 探针 v2（`out/scp-pwr/scp-pwr.c`，已编译）

在原分阶段基础上补充，保证下次设备回来能一次定位：

- **TCM 内容扫描**（`scan=1`）：统计 0xc0000 窗口里非零字数量 + 前 8 个
  非零地址/值。若冷启动读到大量非零 ⇒ SRAM 有电、只是我们写的被覆盖；
  全零 ⇒ 供电/隔离。
- 写测试增加 **16 bit / 8 bit** 宽度与 32 bit 六点，区分“总线宽度/字节使能”
  与“整体不上电”。
- SMC 依次请求 **0/1/2/3**，把 a0/a1/a2 打出来（补齐之前只测 0/1）。
- `mbox0_init`（0x107fb100）与 `mbox1_init`（0x107fc100）直接读数，和热态
  基线 `0x000ba100/0x000ba200` 对比。
- **`fw_load=1 fw=/lib/firmware/scp-tcm.bin`**：写入干净冷启动镜像
  `tcm-coldboot-20261206.bin`（786432 B，loader `0x0/0x4000` + firmware
  `0x4000/0xb6600`，`region_info` 使用成功热启动探针的值），先清 TCM、
  回读校验和，再设置 DRAM 地址/长度、可选 `core0+0x8=0xff`，释放 reset
  并分两次（+50 ms、+250 ms）打印 `core0 status/pc/lr/sp`。

### 6. 下次设备回来的一键流程

```sh
# 普通镜像（含 rootfs + SSH），逐 stage 看 TCM 何时变可写
work/scp-coldboot-playbook.sh 6 artifacts/boot-rootfs-modem-clockfix-20261205.img
```

playbook 会先运行 `work/build-scp-coldboot-image.py` 生成干净镜像，再部署
`scp-tcm.bin` 到 `/lib/firmware/`，最后跑
`stage=5 fw_load=1 reset_mode=1`，产出
`work/scp-coldboot-<ts>/stage5-fw.log`。

若 SSH 上不来（USB ACM/WLAN 都炸时），使用 pre-rootfs `/init` 镜像，
而不是依赖切换根目录后的 systemd unit。当前有效顺序是先启动
`boot-rootfs-scpearly-rootsafe-20261206i.img` 验证 rootfs 切换，再启动
`boot-rootfs-scpearly-matrix-20261206j.img` 跑 SCP 矩阵。旧的
`d/e/f/g` systemd 早期镜像不能用于冷启动结论，原因见第 13 节。

### 7. ATF 侧：SMC `0xc2000232` 做了什么（`tee1.img` = ATF）

`tee1.img` 头部 `size=0x35e00 name="atf"`，是 BL31；SMC 分派表在文件 0xe53c
（VA `0x5460e53c`，ATF 基址 0x54600000）。`0xc2000232` 命中后只做：

```c
/* x0 = SMC arg0（内核传的 resource id）*/
if (feature_disabled_or_zero) return 0;
w1 = ((id & 1) << 1) | (((id >> 1) & 1) << 2) | ((id & 4) ? 8 : 0);
if (w1) hook->enable(w1);   /* [fn+8]  */
else    hook->disable();    /* [fn+16] */
```

也就是说内核传的 id 是**位掩码**，ATF 把它左移一位后交给平台 hook（PSMC/PMIC
侧的资源请求），本身不碰 SCP 寄存器。⇒ 指望“SMC 请求 id 3 打开 SCP 总线”没有
依据，resource 2/3 在内核里也从不使用。

### 8. 参考基线数据（下次比对用）

| 文件 | 用途 | 大小 | SHA-256 前缀 | 32-bit 累加和 |
|---|---|---:|---|---:|
| `dram-after-loader-20261205.bin` | 成功热启动后 `0x97b00000` 的 DRAM 快照，含展开后的 RV55 loader+firmware | 1048576 | `c8bf1783...` | - |
| `tcm-after-loader-20261205.bin` | 早期 TCM 快照；`+0x4000` 不是 RV55 代码，**不能做冷启动源** | 786432 | `50a8b449...` | `7b768407` |
| `tcm-coldboot-20261206.bin` | 由 `dram-after-loader` 重建的干净冷启动镜像 | 786432 | `6ef65ab8...` | `48557bea` |
| `tcm-live-20261205.bin` | 运行中 SCP 的 TCM 快照，**只能做差分，不能启动** | 786432 | `b6685453...` | `00795f09` |

`work/build-scp-coldboot-image.py` 现在从 `dram-after-loader-20261205.bin`
取 loader 和 firmware，把 `region_info` 写成成功热启动时的值
（loader=`0x97b00000`、firmware=`0x97b04000`、firmware_size=0、
DRAM=`0x97d00000/0x13cd`），并清空 firmware 之后的尾部。

2026-12-06 本地复核发现：旧的 `tcm-after-loader` 在 `+0x4000` 处解码为
AArch64，而成功的 `scp-dram-live`/`dram-after-loader` 在 `+0x4000` 处是
合法的 RV55 代码（首字 `0x3ae410ef`，`PC=0x19e24` 也在其中）。因此旧的
冷启动镜像实际上把核释放进了非 SCP 数据，`PC=0`/无 ready pin 不能归因于
供电。新镜像构建时会校验 `+0x4000` 首字，stage5 也会回读
`TCM+0x4000` 并打印 TCM `sum32/nonzero`；应回读 `sum32=48557bea`。
不要再部署 `tcm-after-loader`、`tcm-live` 或旧的 `tcm-boot`。
- LK 逆向产物：`work/lk-mt6853.img`（副本）、`work/lk_main.dtb/.dts`
  （LK 自带 DTB）、`work/lk.img.i64`（IDA 数据库，ARM32/0x4c400000）。

### 9. `scp_awake_lock/unlock()` 逐字核对（已修正）

反汇编确认的循环是“等 ACK 位清零”，不是“等 ACK 位置位”：

```c
/* lock */
writel(0xa1, infra + 0xb14);
for (retry = 0x1869f; retry; retry--) {
        v = readl(infra + 0xb14);
        if ((v & 0xf0) != 0xa0)
                break;                  /* 状态码错误 */
        if (!(v & BIT(0)))
                break;                  /* bit0 清零 = ACK */
        udelay(0xa7c6);                 /* 约 43 ms 后重试 */
}
writel(0xa1, infra + 0xb18);            /* 成功/超时都会写 */
/* 超时恢复：只写 clk+0x98=0x10000，然后排队 reset */

/* unlock 相同，只是检查 BIT(1) 清零并写 0xa2 */
```

探针现在使用 `awake_timeout_ms=2000` 的有界轮询；超时后默认
`awake_recover=1` 只写 `clk+0x98=0x10000`，不再写 `core0+0x34`。
现场旧的 `ACK after 0us` 日志全部是上述反向判断造成的假成功。

### 10. 早期镜像（新，已构建）

| 镜像 | 内容 | 用途 |
| --- | --- | --- |
| `artifacts/boot-rootfs-scpearly-20261206d.img` | sysinit 前跑 `scp-pwr stage=1` | USB/SSH 全挂时也能拿到冷态寄存器快照 |
| `artifacts/boot-rootfs-scpearly-full-20261206b.img` | sysinit 前跑 `stage=5 fw_load=1`（TCM 镜像打进 initramfs） | 在最早时刻尝试完整冷启动 SCP，输出 `SCP-EARLY-DONE` |

构建脚本：`work/build-scpearly-20261206.sh`、`work/build-scpearly-full-20261206.sh`。

### 11. 逆向注意：`Image.sanba` 的 `.data` 指针全部是 0

核对时发现 `of_match_clk_mt6853`、`scpsys_of_ids`、`init_mm`、`init_task` 的
指针字段在文件里全是 0（`init_task` 只剩 `usage=-1/flags=1` 这类整数）。
即这个从 `boot-unpack/kernel`（gzip）解出来的 62.8 MB Image **只保留代码和
整数常量；含绝对地址的字段（表项里的 name/regs 指针、of_match 的 compatible
指针）都被清零**（很可能是厂商打包时去掉重定位段的产物）。

影响：

- 代码（`bl` / `adrp+add` / 立即数）完全可信——之前所有函数时序、
  `scp_awake_lock`、`scp_sys_reset_ws` 的结论不受影响；
- **纯整数常量表**（如 TOPCKGEN mux 表的 id/shift/width）可信；
- **含指针的表**（`struct mtk_gate` 的 name/regs、of_match、platform_driver）
  不能用这个 Image 解，读出来只会是 0。`clk_mt6853_scp_par_probe` 只能确认
  “注册 1 个 gate”，无法从镜像里拿到它的寄存器偏移；要么从 LK 源码/官方
  开源 clk 驱动拿，要么以后在设备上枚举。

### 12. 2026-12-06 本地复核：6.18 参考与探针修正

用 `MT6895-Mainline/linux` 的 `6.18-mt6895-xiaomi-xaga` 分支
`drivers/remoteproc/mtk_scp.c` 做交叉核对，得到三点可直接用于 MT6853 的
结构性结论（MT6895 使用同代 VCP/SCP IP）：

1. 上游驱动在加载前先 `scp_reset_assert()`，再打开 SRAM 电源、写 MPU
   默认属性，然后写 ELF 段；释放 reset 后等待 SCP init IPI，超时则重新
   断言 reset。我们的冷启动探针现在同样先断言、再 `sram_pdn_on()`。
2. 上游的 core0 MEM_ATT_PREDEF 是 `reg_base + 0x10008`（MT6853 对应
   `0x10730008`），加载前写 `0xff`。旧探针没有写这个寄存器；新探针
   提供 `mpu_enable=1` 单变量开关，设备回来后先与 `mpu_enable=0` 对照。
3. 上游把 `+0x54` 定义为 `SCP_A_GENERAL_REG5`/`SCP_GPR_CORE0_REBOOT`
   一类通用寄存器；它不是 `core0+0x70` 的 `CORE0_STATUS`。判断核是否
   halt 应读 `+0x70` bit1，而不是读 `+0x54`。

当前探针关键参数：

```text
fw_load=1 fw=/lib/firmware/scp-tcm.bin
reset_mode=1        # 1=vendor type1；2=先等 HALT 再写 +4/+54
mpu_enable=1        # 写 core0+0x08=0xff
dram_addr=0x97d00000 dram_size=0x13cd
```

截至本文件更新时设备未枚举（`adb`/`fastboot`/`lsusb` 均无目标序列号），
以上冷启动改动尚未在真机验证；不要在文档中把热态 CCCI 成功误写成冷启动成功。

### 13. 2026-12-06 补充三：旧失败轮次归因、早期镜像与单变量对照

复核 `work/scp-coldboot-20261206-131910/stage5-fw.log` 后确认：该轮
`/lib/firmware/scp-tcm.bin` 的回读校验和是 **`00795f09`**，对应运行期
`tcm-live-20261205.bin`，不是新冷启动镜像。该轮 `PC=0`、无 ready pin
只能说明“运行期 TCM 快照不能启动”，不能用于判断新镜像或供电路径。

当前探针增加了停机现场信息：

- `stage5-release{,+500ms,+3s}` 打印 `core state/gated/halt/pc/lr`；
- 若 PC 落在 TCM 范围内，打印 `PC-4/PC/PC+4/PC+8` 的指令字；
- `ready_poll_ms` 窗口内继续打印 `mbox1_clr`、PC、core status；
- 早期服务把完整日志写入 `/var/log/scp-early-last.log` 并 `sync`，
  同时把关键行输出到 `/dev/console`，因此 ACM/SSH 再次失联时可在
  下一次 Linux 启动后读取持久化日志。

复核还发现先前 `d/e/f/g` 的结构性错误：模块和 TCM 被打进 initramfs，
但触发它们的 systemd unit 要等 `switch_root` 进入磁盘 rootfs 后才运行；
磁盘 rootfs 的 `/lib/firmware/` 没有这两个文件，因此这些镜像实际上没有
执行 SCP 冷启动，不能作为任何供电路径的结论。后续镜像改为由 pre-rootfs
`/init` 直接执行矩阵，再挂载 `PARTLABEL=linux` 并切换根目录。

已构建的早期镜像（均内嵌同一 `.ko` 和校验通过的 TCM 镜像）：

| 镜像 | 关键参数 | SHA-256 |
| --- | --- | --- |
| `artifacts/boot-rootfs-scpearly-matrix-20261206h.img` | pre-rootfs `/init` + 矩阵，无早期 ACM；已启动但 9 分钟内 USB/SSH 未恢复 | `7c3201e0...` |
| `artifacts/boot-rootfs-scpearly-rootsafe-20261206i.img` | pre-rootfs `/init` + 早期 ACM，`pecm30.scp_matrix=0`，只验证 rootfs 切换 | `c3ae91fd...` |
| `artifacts/boot-rootfs-scpearly-matrix-20261206j.img` | pre-rootfs `/init` + 早期 ACM + 完整矩阵 | `d00a8481...` |

第一版 `i`（`009d801c...`）启动后屏幕停在 `/init: line 175` 报错、
USB 不枚举。根因是该 BusyBox 构建没有 `--install` applet：
`/init` 开头的 `busybox --install -s /bin` 失败，`sleep`、`mount`、
`grep` 等全部不存在，`/init` 在任何 ACM 建立前就退出到救援 shell。
打包脚本现在会显式创建所需 applet 的 symlink（`bin/<applet> -> busybox`），
`/init` 不再调用 `--install`；`i/j` 已用该修复重建。

新镜像内嵌的 `scp-pwr.ko` 均为
`08fa6577775a5a18ba55fa940a5a7b5a59c3e7d93b8de59513aafc9cf01fd81d`，
TCM 镜像均为
`6ef65ab8edeaded89b6470d838bc58f621e13401f44a946a60e0cd18868aec74`。

设备回来时先启动 `i`：若早期 ACM 出现并能正常切到 systemd，说明
pre-rootfs 到磁盘 rootfs 的路径成立；随后启动 `j`。矩阵按下面顺序执行，
每轮日志在
`/run/scp-<name>.log`，汇总在 `/var/log/scp-early-last.log`，
并识别 `SCP-MATRIX-OK <name>` 后立即停止，不再重置 SCP：

1. `dram0`：`dram_restore=0`，保留 LK/启动前 DRAM 现场；
2. `restore`：`dram_restore=1`，使用 `+ROUNDUP(size,1024)` 备份回滚；
3. `mpu0`：`dram_restore=0 mpu_enable=0`，排除 MPU 预定义属性；
4. `awake1`：补上 `scp_awake_lock(0)`，对齐原厂三段上电序列；
5. `reset2`：`reset_mode=2`，走 vendor 的“等 halt 再写 +0x4/+0x54”分支。

设备在 Android 或 fastboot 时可执行：

```sh
IMG=artifacts/boot-rootfs-scpearly-rootsafe-20261206i.img work/scp-matrix-boot.sh
work/scp-matrix-boot.sh  # 默认 j，完整矩阵
```

脚本只接受序列号 `PECM30TEST000001`，仅执行 `fastboot boot`；SSH
默认尝试 `alarm@192.0.2.159` 和 `alarm@192.0.2.145`（可用 `HOSTS=` 覆盖），成功后把
`/var/log/scp-early-last.log` 和相关 dmesg 拉回 `work/scp-matrix-<ts>/`。

需要手工单变量复验时，先启动 `i` 排除切换路径，再按以下顺序用 `j` 的
矩阵定位；不要再用 `d/e/f/g`：

1. `dram0`：不恢复 DRAM 备份；
2. `restore`：恢复 `dram_addr+ROUNDUP(size,1024)` 的备份；
3. `mpu0`：关闭 MPU 预定义属性，排除 `core0+0x08=0xff`；
4. 每次都先看 `TCM+0x4000=3ae410ef`、`tcm sum32=48557bea`，
   再看 `core state` 的 `gated/halt` 与 PC 窗口。

这些镜像只做 `fastboot boot`，不写分区、不切换 USB role。`h` 启动后设备
未再枚举，`i/j` 尚未获得真机结果；在出现 ready pin/IPI 之前不得宣称冷启动成功。

---

## 2026-12-06（下午）：冷启动真机成功，SCP IPI RBREADY 打通

### 1. 首轮有效结果

`j`（pre-rootfs `/init` + 矩阵）在真机 `PECM30TEST000001` 上启动后：

- `SCP-MATRIX-OK dram0`：第一轮 `dram_restore=0` 就出现 ready pin；
- `mbox1_clr=0x8000`，且发送前已执行过 stale IRQ clear；
- `stage5-release` 起 `pc=0x19e24 lr=0x19d86 sp=0x85310 status=0`
  （`gated=0 halt=0`），`+500ms`、`+3s` PC 不变、TCM 指令窗口正常，
  说明 core0 确实在运行而不是读到残留位；
- 随后 `SCP-MATRIX-OK` 立即停止，后面的 `restore/mpu0/awake1/reset2`
  变体未执行。

### 2. `/init` 的两个真实 bug（已修）

1. 该 BusyBox 构建没有 `--install` applet，旧 `/init` 开头的
   `busybox --install -s /bin` 失败，`sleep/mount/grep/...` 全不存在；
   屏幕停在 `/init: line 175: sleep: not found`。
   打包脚本现在显式生成 `bin/<applet> -> busybox` 的 symlink。
2. pre-rootfs 早期 gadget `pecm30_early` 一直占用 UDC，
   `switch_root` 后 systemd 的 `pecm30` gadget 无法再绑定（EBUSY）。
   `/init` 现在在停掉临时 getty 后先清空 `pecm30_early/UDC`。

修复后 `i` 已验证：早期 ACM 出现 → `switch_root` → systemd → WLAN SSH 可用。
自定义 cmdline 现在带 `androidboot.serialno=PECM30TEST000001`，
早期/系统 gadget 都报告真实序列号，md-loader 的 `target_serial()` 也能通过。

### 3. SCP IPI：地址必须用 `0x8e0bd000`

`md-loader` 依赖 SCP 的 CCISM 初始化。旧的探针默认把 SHM_INIT 的 data
写成 `0x8e010000`；热态（Android 已启动过 SCP/CCISM）下这个错误地址
被“已经初始化”掩盖，看起来能工作。冷启动下必须使用
`SMEM_USER_CCISM_SCP` 的真实 AP 物理地址：

```text
NC base          0x8e0ad000
CCISM_SCP        +0x10000  =  0x8e0bd000  (32 KiB)
MD view          0x400bd000
```

证据：`md1_6297_noncacheable_fat[]` 与运行时特性表
（`RUNTIME_DATA` 在 AP `0x8e0bb800`，偏移 `0xe800`）互相吻合。
用 `ccism_base=0x8e0bd000` 重发后，SCP 仍在 10 ms 内回
`reply slot=18 op=0 value=2 (RBREADY)`，随后 `MD_STATE` 被接受。

### 4. 冷启动到 modem 的实测链路

在同一台冷启动系统上（SCP 由本探针拉起）：

1. `scp-pwr.ko stage=5 ...` → ready pin；
2. `pecm30-scp-probe.ko send=1 ccism_base=0x8e0bd000` → RBREADY + MD_STATE；
3. `md-loader-diag.ko release=1 hs1_action=2 ...` → MD 正常 HS1，
   FS 全量 NVRAM 读取，走到 `nvram_io.c 3437` 写回断言；
4. 若沿用旧地址 `0x8e010000` + 干净 rootfs，MD 会在 HS1 前停约 289 s，
   这正是“SCP 已有 ready pin 但 CCISM 未初始化”的表现。

`j` 的早期矩阵现在会自动执行第 2 步（`ccism_base=0x8e0bd000`，
`recv_timeout_ms=120000`，等待 SCP 固件初始化完成）。

### 5. 下一步

- 用新 `j` 从干净重启复验“早期 IPI OK”；
- 挂载 nvdata 只读 + rootfs overlay（`/mnt/nvdata`）后，
  以 `ctl4_reply=1 ccism_done=1` 重跑 md-loader，目标进入运行态并复现
  q5 URC（`+EIMSGEO` / `+EWIFIRSSITHRCFG`）；
- 之后再做 AP→MD 的 AT/DHL port-open 与 SIM 路径。

---

## 2026-12-06（晚）：冷启动 IPI 复验与状态厘清

### 1. 更正前面“冷启动 IPI 已打通”的表述

上面第 3 节里“用 `ccism_base=0x8e0bd000` 重发后 SCP 在 10 ms 内回
`reply slot=18 op=0 value=2`”是在**热态**（Android 已把 SCP/CCISM 初始化过、
SCP 由原厂流程拉起）取得的，不是本探针冷启动的结果。冷启动的唯一实测是
`work/scp-j2-run-160230`：

```text
stage5-release core0 status=00000000 gated=0 halt=0 pc=00019e24 lr=00019d86 sp=00085310
SCP-MATRIX-OK dram0
SHM_INIT sent payload=0000/0002/8e010000     <-- 旧地址
wait 0ms clr=00000000 set=00000000 ... slot=00000000/00000000
send result waited=30000ms clr=00000000 ... send_shm_init ret=-110
SCP-IPI-FAIL
```

关键点：写入 `mbox1_set` 后 0 ms 读回已经是 **0**，而热态对照
`dmesg-20261205-scp-rbready-74s.log` 在同一位置读到 `set=00000001`
（随即被 SCP 清零、PC 跳到 `0x0f282` 再回到 `0x19e24`）。也就是说
**冷启动时 SCP 在微秒级就消费了 pin0**，j2 失败的原因是只等了 30 s：
同一份热态日志里 `RBREADY` 是在约 **120 s** 才回来的
（`14294.49` 发送，`14414.52` 收到 `slot=18 value=2`）。

所以结论应改成：
- 冷启动 SCP 会消费 AP→SCP pin0，`0x19e24` 只是它等 CCISM 任务初始化时的
  轮询循环；
- 早期 IPI 不能在 30 s 内判定失败，至少等 120–240 s；
- `ccism_base` 到底用 `0x8e010000` 还是 `0x8e0bd000`，需要在新镜像里各自
  实测（热态两次都能回 RBREADY，冷态还没有对照）。

### 2. 冷启动后 core0 的真实状态

`pc=0x19e24` 落到固件文件偏移 `0x15e24`（固件装在 TCM+0x4000）：

```text
15e22: c.lw  a1, 0x4(a1)
15e24: c.lw  a1, 0x20(a1)      <-- PC 停在这里
15e26: c.andi a1, 1
15e28: c.beqz a1, -0xa         <-- 自旋等待 bit0
```

即 SCP 固件在一个“轮询某个结构 +0x20 的 bit0”的循环里打转，期间
`tbuf wptr` 仍在变化（`0x0c0c/0x1818/0x1414/0x2020/0x3030`），说明核在
运行、只是没有进入 CCISM 任务。这与“后期（系统跑 1 小时后）冷启动得到
`pc=0x484a0` + `status=0x3(gated=1 halt=1)`”不同，后者是 WFI 空闲 + 核
已 halt，属于无法补救的状态。

固件里也能对上这些行为：`[MBOX ISR]pin table err, status=%x`、
`[CCCI%d/state]MD state = %d`、`IPI %d reply fail (%d)` 等字符串证明
mbox ISR + pin table + CCCI 状态机都在 SCP 固件内；mbox ISR 以 0x40 字节
的 pin 表项轮询（固件地址约 `0x75e88` 起，`entry[0] & 0xf == mbox id`，
高 2 位是 pin 号）。

### 3. 新镜像 `k`

`artifacts/boot-rootfs-scpearly-matrix-20261206k.img`
（sha256 `d6032579...`，构建脚本 `work/build-scpearly-matrix-20261206.sh`）：

- 矩阵首选 `dram0`（`dram_restore=0`，冷启动时 LK 刚把 loader 装进 TCM，
  DRAM 里的 loader/firmware 是原始的，不需要 restore）；
- IPI 第一步用 `ccism_base=0x8e0bd000`、`recv_timeout_ms=240000`；
- 失败后第二步换回 `ccism_base=0x8e010000`、`clear_ccism=0`，再等 180 s；
- 最后再 insmod 一次 `dump_tbuf=1`，把 SCP 自己的 trace 环拉回来。

判定成功仍以 `reply slot=18 ... value=00000002 (RBREADY)` 为准。

### 4. 运维记录

- `systemctl reboot --reboot-argument=bootloader` 这次没有进 fastboot：
  sshd 先停掉，随后系统停在“WLAN 仍在、USB gadget 仍在、sshd/ACM 都没有”
  的半关机状态（PING 正常、22 端口 refused），无法远程复位，需要人工
  长按电源+音量上键。
- 之后每次 `fastboot boot` 前先确认 `fastboot devices` 的序列号是
  `PECM30TEST000001`。
- 一键流程：`work/modem-scp-k-run.sh`（fastboot boot → 等 SSH →
  拉早期日志 → 若 `SCP-IPI-OK` 则跑 md-loader `ctl4_reply=1` 并收集
  dmesg//dev/ccci_at）。

## 2026-12-06（深夜）：活动系统上重试冷启动与 stage/DRAM 恢复

在已启动的 Linux 上直接加载新版 `scp-pwr.ko`（带 `stage_restore`），
不再走 initramfs，得到以下对照：

- `stage_restore=1, dram_restore=0`：
  - staging 首字由 `0410006b` 恢复为 `04c0006f`，写入 1 MiB 成功；
  - release 后 core0 `status=00000000 gated=0 halt=0`，loader 跑到
    `tbptr=0x2828`（与成功热状态日志相同），ready pin 也置位；
  - 但最终 `pc=000484a0`、`tbptr` 不再前进，mbox pin0 一直不被消费。
- `stage_restore=1, dram_restore=1`：
  - release 后 core0 也是 `status=0`，但 loader 很早就停在
    `pc=00001000`（异常向量表入口）、`tbptr=00000404`。
  - `dram_restore` 实际是把 `dram+0x1400` 的备份搬回 `dram+0`；这份备份
    很可能已被之前的实验污染，恢复后反而破坏 loader。

反汇编确认：

- `0x484a0` 不是死机，而是 idle 循环：
  `lui a0,0xb2; wfi; lw a1,-0x38c(a0); addi a1,1; sw; j`
  （计数变量在 TCM `0xb1c74`）。
- `0x19e24` 位于关中断的临界区附近（`csrr mstatus; csrci mstatus,8; ...`），
  才是成功日志里等待 CCISM 任务的自旋点。

结论：之前 `dmesg-20261205-scp-full-auto.log` /
`dmesg-20261205-scp-rbready-74s.log` 的成功，都是 **SCP 已经在运行** 的
“热重释放”（`after-sram pc != 0`，DRAM 已由更早的 LK/Android 启动初始化）。
从 Linux 做真正的冷启动，还缺 LK 初始化出来的 DRAM/CCISM 状态；反复
`dram_restore` 已把现场破坏。

另外从设备读出了原厂 `scp1`/`scp2` 分区（`artifacts/scp1-20261206.img`）：

- 头部 magic `0x58881688`，名字 `tinysys-scp-RV55_A`，镜像大小 `0xba600`；
- payload 从 `+0x200` 开始，正好是 loader `0x4000` + firmware `0xb6600`；
- 与本地 `tcm-coldboot-20261206.bin` 只差 loader 头部的 region 字段
  （原厂为 0，运行时由 LK 填写）。

下一步采用热路径：构建 `scp_matrix=0` 的镜像（不 reset SCP），让 LK 启动
的 SCP 保持运行，再从用户态发 `SHM_INIT`。已生成
`artifacts/boot-rootfs-scpearly-hot-20261206s.img`
（SHA256 `4c6fdd608bfdee8990189bdae66971846b8f78d957bf48af2fbf17bf86e652c5`）、
脚本 `work/modem-scp-hot-run.sh`，fastboot watcher 已指向该路径。

## 2026-12-06 23:xx：冷启动真正打通（推翻前一节结论）

> 2026-12-09 修正：本节把 core0+44/+48 当作固件堆的解释已被原厂源码及实机
> MPU 推翻。它们是共享保留 DRAM 地址/大小，应为 8f000000/300000；固件堆
> 97d00000/13cd 仍留在 region-info，不改变。旧 SHM 成功不代表 logger/共享 MPU
> 完整。见[共享内存、日志及通知接收](pecm30-scp-services-20261209.md)。

上一节的“冷启动失败”已定位为**现场污染**而不是缺 LK 状态：
`0x97b00000` 的 DRAM 窗口被 `dram-after-loader-*.bin`（全 0）覆盖后，
loader 从 `ap_firmware_start` 取到空镜像 → `pc=0x1000` 异常。

把**完整原厂 payload（`0xba600`）+ A_dram 镜像（`0x13cd`）**写回
`0x97b00000 / 0x97d00000`、并让 `core0+0x44/0x48` 继续指向 DRAM 堆
`0x97d00000/0x13cd` 后，SCP 从 Linux 冷启动成功：
`SHM_INIT → RBREADY(2)` 仅 10 ms，随后 `MD_STATE` 与 md-loader
HS1/HS2 均 ret=0。

新配方、命令与 LK 反汇编参考见
[PECM30：从 Linux 冷启动 SCP](pecm30-scp-coldboot-20261206.md)。
