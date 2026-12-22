# PECM30 前后相机 + 硬件 ISP 启动计划（2026-12-14 起）

最新进展（2026-12-22）：[四摄 P1、DIP P2、libcamera、连续测光和画质修复](pecm30-camera-dip-20261222.md)。以下为历史记录。

状态（2026-12-15 凌晨）：**M1 完成（4 槽 chip ID 全读出）**，**M1.5 完成（CAM 电源域/camsys_main 门控/CAMTG 时钟已进主线驱动并上机验证）**，
**M2 完成（seninf+CSI2+CAMSV3 IMGO DMA 把主摄 RAW10 写进内存；格式已解；实拍对照确认：测试图 768、闪光灯下有中心亮斑，见 §3.3/§3.4）** → 下一步 M3（主线 V4L2 驱动 + ISP5.0）。

## 1. 硬件盘点（来自 Android 运行时 DT `device-info/runtime-dt/runtime.dts` + 原厂 `imgsensor_hwcfg_mt6853.c`，项目号 20041）

`kd_camera_hw1@1a004000` 的 `cam*_enable_sensor` 与 `gImgEepromInfo_20041`：

| 槽 | 传感器 (vendor 名) | 芯片 ID | 8-bit 写地址 | 7-bit 地址 | I2C 总线 (runtime DT) | MCLK pin | RST pin | AVDD(2.8V) | DVDD | DOVDD(1.8V) |
|---|---|---|---|---|---|---|---|---|---|---|
| cam0 主 | `ov16a10_mipi_raw` | 0x561641 (regs 0x300a/b/c) | 0x6C | 0x36 | i2c2 @0x1a (100 kHz) | GPIO49 (CMMCLK0, fn1) | GPIO54 | GPIO53 外部 LDO (`cam0_ldo_vcama`, 高有效) | vcn13 (1.2 V) | vcamio |
| cam1 前 | **实测是 `imx355_mipi_raw_lafite`**（`s5k4h7_mipi_raw` 为另一料号，本机不通） | IMX355 0x0355 (regs 0x0016/0x0017)；S5K4H7 0x487B (0x0000/1) | IMX355 0x34；S5K4H7 0x20 | IMX355 **0x1a**；S5K4H7 0x10 | i2c4 | GPIO52 (CMMCLK3, fn1) | GPIO60 | vtp (mt6360 ldo2) | vcn13 (1.2 V 足够) | vcamio |
| cam2 后副(单色) | `gc02m1b_mipi_mono1` | 0x02e1 (regs 0xf0/0xf1, raw+1) | 0x6E | 0x37 | **i2c8** | GPIO50 (CMMCLK1, fn1) | GPIO56 | vtp | — | vcamio |
| cam3 后副 | `gc02k0_mipi_raw` | 0x2385 (regs 0xf0/0xf1, &0xffef) | 0x6E | 0x37 | **i2c4** | GPIO51 (CMMCLK2, fn1) | GPIO58 | vtp | — | vcamio |

补充：
- AF 马达供电 `vcammainaf` = VMCH（mt6360 ldo5）；主摄 AF 在 i2c2 0x72。
- 四路传感器供电：`cam*_vcamio = vcamio`(mt6359 ldo_vcamio, 1.8 V)、`cam0_vcamd/cam1_vcamd = vcn13`
  (mt6359 ldo_vcn13, 主线上目前 min=max=1.3 V 配置在 `mt6853-pecm30.dts` 的 `&mt6359_vcn13_ldo_reg`)、
  `cam1/2/3_vcama = VTP`(mt6360 ldo2)、`cam0` AVDD = GPIO53 控制的 LDO。
- 原厂上电时序（`imgsensor_hwcfg_mt6853.c` `sensor_power_sequence_20041`）：
  - ov16a10：RST↓ → AVDD → DVDD → DOVDD → MCLK → RST↑(5 ms)
  - s5k4h7：MCLK → RST↓ → DOVDD → AVDD → DVDD(1.1 V) → RST↑(5 ms)
  - gc02m1b：RST↓ → DOVDD → AVDD → MCLK → RST↑
  - gc02k0：RST↓ → DOVDD → AVDD → MCLK → RST↑
  - 全部 MCLK = 24 MHz（camtg 选择 `univpll_192m_d8`，`camtg_sel` 父源索引 1）。
- pinmux（主线 pinctrl-mtk-mt6853.h 已具备这些 function）：
  - GPIO49..52 = CMMCLK0..3（function 1）
  - GPIO53 = cam0 vcama LDO 使能（GPIO 输出）
  - GPIO54/56/58/60 = cam0..cam3 RST（GPIO 输出）
- 相机子系统寄存器（runtime.dts）：
  - seninf1..6 @ 0x1a004000..0x1a009000，seninf_top @0x1a004000
  - camsys @0x1a000000（主）、camsys_a @0x1a04f000、camsys_b @0x1a06f000、camsys_c @0x1a08f000
  - camsv3..8 @0x1a092000..0x1a097000
  - camsys_main/rawa/rawb 是 `mediatek,mt6853-camsys_*` syscon 时钟节点
- 原厂 ISP 版本 = ISP 5.0（`drivers/misc/mediatek/cameraisp/src/mt6853`）。
- I2C 总线归属来自 runtime DT 的 imgsensor client 节点，**不是** `@0x..` 后缀：
  `camera_main@i2c2`(DEV_0→MAIN→cam0)、`camera_sub@i2c4`(DEV_1→SUB→cam1)、
  `camera_main_two@i2c8`(DEV_2→MAIN2→cam2)、`camera_sub_two@i2c4`(DEV_3→SUB2→cam3)。
  v2 模块曾把 cam2/cam3 的总线写反（i2c4/i2c8 互换），导致这两个槽一直无 ACK。
- 原厂该项目 20041 的 `cust_mt6853_camera_20041.dtsi` **没有** `cam*_pnd*` pinctrl，
  `imgsensor_custom_config_20041` 里 PDN 虽标 GPIO 但 lookup 失败即 no-op —— 本机没有 PDN 引脚。
- Android 侧 `ro.boot.opt_sim_count` 等与本任务无关；相机在 Android 上正常。

## 2. 主线上缺什么（当前 `linux/` 7.3.0-00055）

1. **时钟**：topckgen 的 `camtg_sel`(CLK_CFG_4=0x50, lsb24, width3, update 0x04 bit19) 及 `camsys_main` 门控
   （camsys_main 0x1a000000: set 0x4/clr 0x8/sta 0x0，bit 7=CAMTG，bit 8=SENINF，bit 6=CAM，bit 10..12=CAMSV1..3）
   都没有进主线 clk 驱动（`clk-mt6853-gpu.c` 只移植了 GPU/audio/spi 等源）。
   → 参考 stock：`clk-mt6853.c`（topckgen camtg）、`clk-mt6853-cam_m.c` / `-cam_ra.c` / `-cam_rb.c`。
2. **电源域**：主线 `mt6853-pm-domains.h` 无 CAM / CAM_RAWA / CAM_RAWB / ISP / ISP2。
   现有数值（stock `clk-mt6853-pg.c`）：CAM ctl 0x35C sta bit23、RAWA 0x360 / bit24、RAWB 0x364 / bit25、
   ISP 0x330 / bit12、ISP2 0x334 / bit13；SRAM PDN bit8 / ACK bit12；
   CAM bus-prot 用 PROTECTEN_2(0x2d4?)/MM/1/VDNR 等，需要按 stock 逐条搬。
   当前实测寄存器：SPM PWR_STATUS=0xf83d0b43（CAM/RAWA/RAWB 全 0，**关**），camsys 寄存器读 0。
3. **设备树**：`mt6853.dtsi` 完全没有 camera 节点（seninf/camsys/camsv），`mt6853-pecm30.dts` 也没开 i2c2/4/8，
   只有 i2c1/5/6/7 有 `/dev/i2c-*`。本次先补 i2c 总线（为传感器探测）。
4. **驱动**：主线没有 MT6853 的 seninf(CSI-2 RX)、camsys(ISP5.0)、camsv 驱动；也没有这些 sensor 驱动的 V4L2 版本
   （主线有通用 `imx355.c`；ov16a10/s5k4h7/gc02m1b/gc02k0 需要新写）。
   可借鉴：
   - xaga 主线树 `reference/mt6895-mainline-linux-72`（分支 7.2-mt6895-xiaomi-xaga）里有
     `drivers/media/platform/mtk-isp/camsys/isp7_1/`（seninf + camsys + camsv，ISP7.1 寄存器），
     以及 `mtk_cam-seninf-*`、`mtk_cam-sv-*` —— 架构可参考，但寄存器是 ISP7.1，MT6853 是 ISP5.0，需要重写。
   - stock 内核 `reference/oppo-kernel-mt6853`（git 对象里有全树）：
     `drivers/misc/mediatek/cameraisp`、`drivers/misc/mediatek/imgsensor`、`drivers/misc/mediatek/jpeg` 等。
5. **Kconfig**：`out/second/.config` 目前没有 `CONFIG_MEDIA_SUPPORT` 等。

## 3. 分阶段计划

- **M0 侦察**（本轮）：硬件表、寄存器、参考路径。✅ 本文档。
- **M1 传感器可探测**：补 DT i2c2/4/8 + 相机引脚 pinctrl；写一个诊断模块（`out/pecm30-camprobe-20261215/`）
  上电（vcamio/vcn13/VTP/GPIO53）、拉 RST、读 4 个传感器的 chip ID。✅ **2026-12-15 完成**（v3，见 §3.1）。
- **M2 CSI-2 收帧（CAMSV 直通，不含 ISP）**：seninf 选路/PHY + camsv 把 raw 写入内存，
  在用户态把 RAW10 转成 PPM 看图。这一阶段不依赖 ISP 驱动。
- **M3 硬件 ISP（camsys RAWA/RB, ISP5.0）**：把 ISP 的 CQ/IMG 通路描出来，先做最小 RAW→YUV 直出。
- **M4 完整相机栈**：V4L2 media graph、3A 用户态（可用 libcamera 或自写），前后摄切换。

### 3.1 M1 结果（2026-12-15，模块 v3）

镜像：`out/pecm30-camera-probe-20261215/boot/normal.img`（内核 #305 + i2c2/4/8 DTB）。
诊断模块：`out/pecm30-camprobe-20261215/pecm30-camprobe.c`（v2 备份 `pecm30-camprobe-v2.c`），
证据：`artifacts/pecm30-camera-probe-20261215/m1-v3-all4-ok.txt`。

```
cam0 ov16a10 chip id=0x561641 expect=0x561641 OK
cam1 imx355  addr 0x1a chip id=0x0355 expect=0x0355 OK
cam2 gc02m1b addr 0x37 raw=0x02e0 id=0x02e1 expect=0x02e1 OK
cam3 gc02k0  addr 0x37 raw=0x2385 id=0x2385 expect=0x2385 OK
```

模块做了什么（全部是诊断性裸寄存器访问，后续要变成主线驱动）：
- 电源：vcamio 1.8 V、vcn13（已是 1.2 V，不再需要改 regulator 表 —— IMX355 DVDD=1.2 V，
  原 S5K4H7 的 1.1 V 需求不存在了）、VTP(mt6360 ldo2) 2.8 V、cam0 AVDD=GPIO53。
- SPM CAM 域：`CAM_PWR_CON`(0x35c) 清 SRAM_PDN → 清 bus protect → PWR_ON/ON_2ND →
  清 ISO/CLK_DIS、置 RST_B；PWR_STATUS(0x16c)/2ND(0x170) bit23 置位。
  注：清 SRAM_PDN 后 `SRAM_PDN_ACK`(bit12) 一直为 1（日志告警），但实测域已上电可读传感器，待查。
- 时钟：TOPCKGEN `CLK_CFG_4`(0x50, bit24 camtg_sel)、`CLK_CFG_5`(0x60, camtg2..5_sel，
  分别对应 GPIO49..52=CMMCLK0..3 → camtg/camtg2/camtg3/camtg4 → **camtg4=GPIO52 给 cam1**)、
  选父源 1 (`univpll_192m_d8`=24 MHz)、`CLK_CFG_UPDATE`(0x04) bit19..23 提交；
  `camsys_main`(0x1a000000) 门控是 setclr（写 CLR 0x8 开 CAM|CAMTG，读 sta 0x0 bit6/7 清零）。
- 引脚：GPIO49..52 pinmux=IOCFG0 0x300+(pin/8)*0x10 nibble=1（CMMCLK 功能），驱动电流 4 mA；
  RST GPIO54/60/56/58 由 gpiochip 申请后拉高 5 ms 读 ID 再拉低。

### 3.2 M1.5 结果（2026-12-15，主线化 + 实机验证）

镜像 `out/pecm30-camera-m15-20261215/boot4/normal.img`（内核 #306：Image `e9bba6e0…`、DTB `6d036ad0…`，fastboot 临时启动）。
证据：`artifacts/pecm30-camera-20261215/m15-camclk-dmesg.txt`、`m15-clk-summary.txt`。

已进主线（未提交，工作区改动）：
- `drivers/pmdomain/mediatek/mt6853-pm-domains.h`：新增 CAM/RAWA/RAWB 域（ctl 0x35c/0x360/0x364、PWR_STATUS bit23/24/25、
  SRAM_PDN bit8/ack bit12；CAM 5 步 bus-protect：assert PROT_2 bit0 → MM 0|2 → PROT_1 bit22 → MM 1|3 → VDNR bit19，
  release 反向，clear ack 按原厂 IGNORE）。
- `include/dt-bindings/power/mediatek,mt6853-power.h`：CAM=9 / CAM_RAWA=10 / CAM_RAWB=11。
- `arch/arm64/boot/dts/mediatek/mt6853.dtsi`：spm 下新增三个 power-domain 子节点；
  `camsys_main: syscon@1a000000` 挂 `power-domains = <&spm MT6853_POWER_DOMAIN_CAM>`。
- `drivers/clk/mediatek/clk-mt6853-gpu.c`（topckgen）：cam_sel / camtg_sel / camtg2..5_sel（父源含 univpll_192m_d8=24 MHz）、
  univpll_192m_* 因子、CLK_TOP_CAM/CAMTG/CAMTG2..5 输出。
- `drivers/clk/mediatek/clk-mt6853-cam.c`（`CONFIG_COMMON_CLK_MT6853_CAMSYS`）：`mediatek,mt6853-camsys_main` 门控 16 个
  （CAM/CAMTG/SENINF/CAMSV1..3/LARB13/14/CCU0/1/MRAW0…）。
- `include/dt-bindings/clock/mt6853-clk.h`：TOPCK 64..88 + `CLK_CAM_M_*` 0..15。

实测结果（boot `4efe14eb…`）：
- `pm_genpd_summary`：`cam on`（`1a000000.syscon` 挂 cam 域，driver=`clk-mt6853-cam_m`）；
  SPM `PWR_STATUS=f8bd0bff`（bit23=1）、`CAM_PWR_CON=0x0000000d`（RST_B|PWR_ON|ON_2ND）、`RAWA/RAWB=0x1112`（仍关）。
  主线 `scpsys_power_on` 序列（ctl_pwrseq_on → sram_enable → bus_protect_disable）在 CAM 域可用，SRAM_PDN_ACK 正常清零。
- `out/pecm30-camclk-20261215/pecm30-camclk-test.ko`（主线 CCF）：5 个 `camtg*_sel` `clk_set_rate(24000000)` 全部
  parent=`univpll_192m_d8`、rate=24 MHz；`cam_m_cam`/`cam_m_camtg`/`cam_m_seninf` `clk_prepare_enable` 成功，
  `CAMSYS STA 0x000fffff → 0x000ffe3f`（bit6/7/8 清零）。
- 小问题（不影响）：`osc_d4` 的父名 `ulposc` 主线没有（orphan）；i2c2/4/8 仍 100 kHz（原厂 400 kHz）。

### 3.3 M2 结果（2026-12-15 深夜，诊断模块 `out/pecm30-camcap-20261215/pecm30-camcap.c`）

镜像仍是 #306（`out/pecm30-camera-m15-20261215/boot4/normal.img`，`fastboot boot` 临时启动，不刷分区）；
模块经 `out/pecm30-ims-early-20261213/kbuild` 树编译。**以下全是裸寄存器诊断模块验证，还没主线化。**

1. **CAMSV3 IMGO DMA 真正写内存**（之前 buffer 全 0 的根因）：
   - 回放 `MODULE_EN=0x40000015` 时 DB_EN(bit30)=0，之后**没有 0→1 shadow-bank DB load**，TG_VF/QG 一直在 shadow。
   - 修复（参数 `do_db=1`）：回放完 `MODULE_EN` bit30 0→1，再写 `TG_PATH_CFG(0x140)` bit8 `DB_LOAD_DIS` 1→0（对应 xaga ISP7.1 的
     `mtk_cam_sv_toggle_db` / `toggle_tg_db`）；每轮轮询写 `0x014=1`（`TOP_FBC_CNT_SET.RCNT_INC1`，`do_rcnt=1`）。
   - 成功时：`camsv3 t=.. int_st=0x..41 frmsize=0x12000bb1 inter=..`，`TG_INTER_ST` 计数 ~28fps；`buffer nonzero words 4308466/4308992`。
2. **主图 VC0 通路**（参数 `image_mode=1`，默认 0）：之前快照里的 CAMSV2/cam mux5 采的是 **PD VC1**（288×1496）。
   - `SENINF+0x404`（cam mux5 源）改指向 seninf mux0；`SENINF+0x434`=0x002b0003（VC0/DT 0x2b）；
     `SENINF+0x554`=0x0bb01200（chk size 4608×2992）；`SENINF+0x410` CAM_MUX_IRQ_EN 清 bit0（0xe021→0xe020）。
   - CAMSV3：`TG_GRAB_PXL=4608<<16`、`XSIZE=0x167f`(5759)、`YSIZE=0xbaf`(2991)、`STRIDE=0x8071680`（低 16 位 0x1680=5760）。
     帧长 17,235,968 B（PAGE_ALIGN 后，实际 5760×2992=17,233,920）。
3. **帧格式已确定：MTK packed RAW10 = 40-bit 小端位流，不是 MIPI CSI-2 RAW10 布局。**
   - 5 字节 = 4 像素，`v = b0 | b1<<8 | ... | b4<<32`（40-bit LE），`p[n] = (v >> 10n) & 0x3ff`。
   - 这是 12-15 早先已经用对的解（均值 64.00/std 0.61）。今天另试了按 MIPI CSI-2 布局（4 MSB 字节 + 1 LSB 共享字节）解，
     得到的是无意义的乱值（1%/50%/99% = 0/16/1008），确认 CAMSV 的 PAK 输出是 MTK 的 LE 位流布局。
     注意用 numpy 解时必须用 uint64，uint32 左移 32 会溢出丢 b4。
   - 解码脚本：`out/pecm30-camcap-20261215/decode_mtk_raw10.py`（`--layout le10` / `csi10`，可出 PNG/PPM）。
4. **当前图像：均匀黑场（黑电平 64）**。`camcap-img.raw` 均值 64.00、std 0.61、p1/p99 = 63/65。
   - 增益生效：写 `0x3508/0x3509=0x0f00`（15x，`s_gain`）后 std 0.61→3.25、均值仍 64（`camcap-gain.raw`）。
   - 曝光生效：写 `0x3500..02` + `0x380e/f`（`s_shutter=20000`，VTS 20016）后帧率从 ~28 fps 降到 ~5 fps（帧间隔 ~200 ms），
     但均值仍 64 —— 说明不是曝光/增益没写进去，而是**没有光进来**（或传感器未真正曝光）。
   - 传感器寄存器实测（`keep_power=1` 后 i2c2@0x36）：`0x3500..02=00 0f 48`（slim 表原值 3912 行，≈VTS 3920）、
     `0x3508=01 0x3509=00`（1x）、`0x350a=01`、`0x380c/d=0x0352`(850)、`0x380e/f=0x0f50`(3920)、`0x0100=01`（streaming）。
   - 试过：手电筒两种 LED（`white:flash`、`white:flash_1` 的 `flash_brightness`/`flash_strobe`，以及 `white:flash/brightness=2`）
     抓帧，均值都仍 64；`s_reg=0x3503 s_val=0`（0x3503 上电默认 0xa8，vendor 表没写它，疑似 AEC 控制）→ 仍 64；
     `s_shutter=20000` + `s_gain=0x0f00` 同时拉满 → std 3.20（和只开 15x 的 3.25 一样，没有长时间曝光应有的 shot noise 增长）→ **完全没有光**。
   - 开 sensor test pattern（`0x3019=0xf0,0x4308=1`，`s_testpat=1`）后数据变成**全 0**（不是 64），说明测试图生效；
     但颜色寄存器 `0x4300/02/04/06` 写 0x20/0x40/0x80/0xC0 后读回仍是 0（`0x3019=0xf0,0x4308=0x01` 读回正常）→ 颜色寄存器写不进，待查。
   - 结论：数据通路 OK、增益 OK、曝光/帧长 OK、测试图 OK；**问题基本就是「场景没有光」**——需把主摄对光再抓一帧。
   - 模块新增参数：`s_reg`/`s_val`（任意 sensor 寄存器写+读回）、`s_testpat`/`tp_b,tp_gb,tp_gr,tp_r`、`fbc1_ovr`。
   - 证据 dmesg：`artifacts/pecm30-camera-20261215/m2-camsv3-capture-dmesg.txt`；帧文件：`out/pecm30-camcap-20261215/camcap-*.raw`。
   - 另外验证过：`fbc1_ovr=0x8000`（FBC_MODE=0）→ DMA 一个字节都不写（buffer 全 0）；必须保持快照值 `0x8c00`
     （FBC_EN|FBC_MODE|bit10）。`fbc2` 每次变（是 FBC 计数器不是配置）。

### 3.4 M2 收尾：实拍对照组（2026-12-15 02:2x）

1. **Android 对照（判定"黑"是不是环境）**：同一时刻用 LineageOS Aperture 拍两张（`adb shell input tap 540 2018`）：
   - 关闪光：`out/cam-android-shot-20261215.jpg` mean 3.5/255、p99 9 → 基本全黑（房间确实很暗）。
   - 开闪光：`out/cam-android-flash-20261215.jpg` mean 47.85/255、p99 123 → 有画面。
   - 结论：**环境很暗，Linux 的 64 黑场本身不是 bug**；要证明"有光"，需要用闪光灯/强光。
2. **Linux test pattern 实拍（数据通路 + sensor 数字部分已证明）**：
   `insmod pecm30-camcap.ko image_mode=1 s_testpat=1 tp_b=0x3f tp_gb=0x3f tp_gr=0x3f tp_r=0x3f`
   → `out/pecm30-camcap-20261215/camcap-tp3.raw` **均值 768.00（uniform）、std 1.46**。
   纠正 §3.3 的记录：之前"颜色寄存器写不进"是因为读回时 `0x4300` 读回 0x03（不是 0，读的其实是掩码后值），**颜色寄存器是可以写的**；
   之前全 0 只是因为 vendor 自己的 test-pattern 序列把颜色写成 0。
3. **Linux 闪光灯（strobe）实拍：真的有光**：
   `echo 1 > /sys/class/leds/white:flash/flash_strobe`（`flash_brightness=750000`）→ 立刻 insmod `image_mode=1 s_gain=0x0f00`
   → `out/pecm30-camcap-20261215/camcap-strobe.raw` **mean 68.41、std 5.07，中心 4 块 69.7/71.2 vs 边缘 66.5**（有中心亮斑梯度）。
   → **光路、像素阵列、曝光、增益、CSI2、CAMSV3 全链路已证实出真实图像**（不再是纯黑电平）。
4. **手电筒电流太小**：`white:flash/brightness=2`（ITORCH=1 ≈37.5 mA）在 15x 增益下仍看不出（64.38），
   ALS 读数 10→12 无变化，MT6360 `FLEDSTAT1`(0x3e9/3ea) 读到 0x3008（bit3 = FLEDLVF 低电压标志）。
   只有 flash strobe 档（750 mA）能压过暗环境 → 后续测试取亮场景里优先用 strobe 档或让场景有恒光。
5. **注意**：**开机后第一次 insmod 有时 CSI2 `pktcnt=0`（收不到包），rmmod 再 insmod 一次就正常**（本次复现一次）。
   目前只是诊断模块现象，主线化时要查清（sensor 上电/stream on 的时序或 seninf 侧状态）。

关键命令（设备上）：`rmmod pecm30_camcap; insmod /home/alarm/pecm30-camcap.ko image_mode=1 dump_path=/home/alarm/camcap.raw`；
`keep_power=1` 留电后可用 `sudo i2ctransfer -f -y 2 w2@0x36 0xXX 0xYY r1` 读 sensor 寄存器（模块占着电源/时钟）。

### 3.5 M2.5 结果：前摄 imx355 打通（2026-12-15 傍晚）

Android 前摄（`imx355_mipi_raw_lafite`, i2c4@0x1a, ID 0x0355）走的是 **ISP CAM_A 主路**（日志只有 CAM_A P1_SOF/DON，没有 CAMSV），
所以先照后摄的“CAMSV 直通”思路在 Linux 侧把前摄 raw 抓出来。两处根因修好后一次成功：

1. **表生成器错误跳过 seninf 寄存器**（`work/vendor-cam-20261215/android/gen_camcap_tables_front.py` 的 `seninf_skip`）：
   旧版把 `0x1a004064`（=1，前摄的 SENINF top 路径使能；后摄对应 `0x1a004068=1`，后摄表有）、
   `0x1a006d04`（=0x1f0200，seninf3 的 SENINF_MUX_CTRL_1）、`0x1a006a68/6a6c`（=0x400/0x800，CSI2_CH2/CH3_CTRL）
   都跳过了 → mux 不输出，`seninf3 pktcnt=0`。现在只跳过真正的状态/计数器（`0x1a006ac8` CSI2 IRQ status、`0x1a006adc` pktcnt）。
2. **sensor 初始化表要用原厂 lafite 版本**，不能沿用主线 `linux/drivers/media/i2c/imx355.c`（PLL 60/2、2880 Mbps、3280x2464）：
   现在用原厂 `sensor_init_setting_array`（38 项）+ `custom4_setting_array`（52 项，**3264x1840**, y start 312），
   对应 Android 前摄预览的 seninf mux 期望尺寸 `0x7300cc0`（=3264x1840）。
   原厂源：`git -C reference/oppo-kernel-mt6853 show HEAD:drivers/misc/mediatek/imgsensor/src/mt6853/camera_project/k6853v1_64_6360/imx355_mipi_raw_lafite/imx355mipiraw_Sensor.c`
   （存档副本 `work/vendor-cam-20261215/android/imx355lafite_Sensor.c`）。

验证结果（`fastboot boot` 临时 Linux，诊断模块 `out/pecm30-camcap-20261215/pecm30-camcap.ko`）：

- `cam_slot=1 stage=1`：`imx355 chip id 0x0355`；sensor 表 err=0；**`csi2 pktcnt` 从 0 开始持续增长**
  （`0x14b → 0x5f1 → ... → 0x0992065c`），`CSI2_IRQ_STATUS=0x324`（bit2 ECC_NO_ERR、bit5 CRC_CORRECT、bit8 FS_RECEIVE、bit9 FE_RECEIVE），
  **无错误位**（bit0 frame sync err/bit1 ID err 均为 0）。
  证据：`artifacts/pecm30-camera-20261215/front-fix1-camcap-dmesg.txt`
- `cam_slot=1 stage=2 image_mode=1`：复用后摄的 CAMSV 路线
  （`cam_mux5 src=seninf mux0`：`0x1a004404` nibble2 5→0；`0x1a004434=0x002b0003`（VC0/DT 0x2b，vc/dt en）；
  `0x1a004554=0x07300cc0`；`0x1a004410: 0xe001 → 0xe020`（开 cam mux5、关 cam mux0））
  → `camsv3 TG frmsize=0x0cc00731`（3264×1841，按 1840 抓）、`TG_INTER_ST` 逐帧递增，
  **buffer 1,876,785 / 1,876,992 非零**，帧 7,507,968 B。
  解码：`python3 out/pecm30-camcap-20261215/decode_mtk_raw10.py camcap-front1.raw --width 3264 --height 1840 --layout le10 --stats`
  → **mean 65.60 std 5.52 p1/p50/p99 = 63/65/92**，PNG 能看出真实场景（桌面/显示器边缘）。
  证据：`artifacts/pecm30-camera-20261215/front-fix2-stage2-dmesg.txt`、`out/pecm30-camcap-20261215/camcap-front1.{raw,png}`
- 注意：**这条 CAMSV 路由是我们改的，Android 前摄本来走 cam mux0 → CAM_A(ISP)**。也就是说前摄的“硬件 ISP（CAM_A）”还没做，
  本节的出图证明的是 sensor + CSI2 + seninf + cam mux + CAMSV DMA 全链路。

### 3.6 M3 进行中：硬件 ISP5.0 CAM_A（2026-12-15 晚，诊断模块 `out/pecm30-ispcap-20261215/`）

目标：把 Android 前摄的 **cam mux0 → CAM_A(ISP5.0, 0x1a030000) → IMGO** 路径在主线搬通。
诊断模块：`out/pecm30-ispcap-20261215/pecm30-ispcap.c`（由 camcap 改写，`cam_slot=1 stage=2`，`isp_tables_front.h` 为
`camreg-front-stream2.txt` 里 `## CAM 1a030000` 的 2269 条回放表，生成脚本
`work/vendor-cam-20261215/android/gen_ispcap_table.py`；跳过 CQ_*/*BASE_ADDR/*STATUS 等）。

已确认的事实：

- **寄存器映射**：本机 CAM_A 用 `work/vendor-cam-20261215/.../mt6853/inc/cam_regs.h` 的偏移（不是 isp50_cam_regs.h）。
  `ISP_PWR`=0x330/0x334、`CAM_RAWA/B`=0x360/0x364，加 `camsys_a`(0x1a04f000)/`camsys_b`(0x1a06f000) 门控后
  `cam1` 可读写（2151+ 非零寄存器）。
- **SMI**：`larb16`(0x1a00f000) 按 vendor 配置（`CMD_THRT=0x370256`、OSTDL、NONSEC domain=2）。`larb16` 的
  `stat/irq_st/busy` 全 0 → 一有 DMA 就会看见。
- **回放+CQ/DB 全开（快照态）**：TG 在跑（`TG_INTER_ST` 逐帧递增、`CTL_RAW_INT_STATUS` 反复 0x43=VS|TG1|SOF），
  但 **IMGO buffer 全 0** —— 我们的 direct 写（CTL_DMA_EN=1、IMGO base/尺寸）没被 latching。
- **ISP 切直接模式（`isp_reset=1` + `clr_db=1` 清 CTL_MISC bit4 + `clr_cq=1` 清 CQ_EN/CQ_THR*_CTL）**：
  第一次真的写出了数据 —— `buffer 6496/1876992 dword 非零`，前 6.37 行按 `le10` 解出 **mean 64.8、p50 64** 的
  有效黑电平行（`out/pecm30-ispcap-20261215/ispcap.raw`，3264×1840 stride 4080）。**CAM_A→IMGO→DRAM 链路通了。**
  但 TG 只跑 **1 帧**就置 `CTL_RAW_INT_STATUS bit4 = TG_ERR_ST` 并停回 idle（`TG_INTER_ST[13:8]=1`），只写出了 6 行。
- **危险（已踩）**：`isp_reset` 后若沿用快照里的 `CTL_DMA2_EN=0x308`（LSCI/CQI_R1/R2）和 `DMA_FRAME_HEADER_EN1=0x217f700`，
  而所有 `*_BASE_ADDR` 都被生成器跳过（=0），会把总线/内核挂死（USB 还在但 ACM/ECM/WLAN 都不响应，只能强制重启）。
  现在模块在回放后**无条件清零** `CTL_DMA2_EN` 和 `DMA_FRAME_HEADER_EN1`。
- 关键寄存器语义（来自 vendor 注释 + xaga mainline ISP7.1 驱动 `mtk_cam-raw.c`）：
  `CTL_MISC bit4 = CTL_DB_EN`（双缓冲开关；`&~0x10` 关闭=直接写生效，随后 `|0x10` 的 0→1 边沿等于一次 DB commit）；
  `TG_PATH_CFG bit8 = TG_DB_LOAD_DIS`（TG 自己的 DB 装载开关；vendor 停流时先 `|=0x100`，起流前 `&=~0x100`）；
  vendor 的 CQ-recover 顺序：停 TG → DB off →（CQ immediate trigger）→ DB 0→1 边沿 → TG_PATH_CFG bit8 清 0 →
  `TG_SEN_MODE|=1`、`TG_VF_CON|=1`；停 VF 后要轮询 `TG_VF_CON` 写回值一致。xaga 正常流用的是 CQ continuous
  + `CQ_DB_EN|CQ_DB_LOAD_MODE` + `toggle_db()`。

- **inner 视图**：DT 里另有一个 `cam1_inner@1a038000`（= `cam1 + 0x8000`，`mediatek,cam1_inner`）窗口，
  就是厂商说的 inner/active 寄存器视图（vendor 用 `ISP_CAM_A_INNER_IDX`）。模块已 ioremap 它，并加了
  `inner_view=1`（开机后/回放后/db_commit 后打印 outer 与 inner 的 MISC/CQ_EN/CQ_THR0/DMA_EN/IMGO_BASE 对照）、
  `inner_wr=1`（把 CTL_DMA_EN + IMGO base/xsize/stride 直接写 inner 视图）两个参数。
  待验证假设：新上电后 inner 是复位值（0），只有 outer 被我们回放；DB_EN 打开时按帧 DB load 才会 outer→inner。
- **Android 快照里 outer vs inner 对比**（`camreg-front-stream2.txt` 的 `## CAM 1a030000` / `## CAM 1a038000`）：
  两边非零数 2343 / 2340，只有 50 个寄存器不同（多是动态寄存器、CQ 写入指针、计数器）。
  我们关心的 `CTL_MISC`(0x54)=0x00120075、`CAMCQ_CQ_EN`(0x200)=0x112、`CQ_THR0_CTL`(0x210)=0x21、
  `TG_SEN_MODE`(0x1f00)=0x16001、`TG_PATH_CFG`(0x1f10)=0x8000、`IMGO_BASE`(0x4820)=0xfe035000、
  `CTL_EN`(0x4)=0x071effef、`CTL_DMA_EN`(0x14)=0x000bf385 **全部 outer == inner**；只有 `CQ_THR0_BASEADDR`(0x214)
  outer=0xfdeb0000 / inner=0xfdf8f000 这种“写入指针 vs 生效值”的少量差异。
  → 正常串流时每帧 DB load 一直在把 outer 刷进 inner，且这由 **CQ continuous** 驱动；我们没有 CQ，
  所以 **不触发 DB load 时写 outer 的 IMGO 参数永远进不了 inner**（这就解释了“快照态 buffer 全 0 / 直接模式写 outer 生效”）。
  最小可行解 = 手动 `CTL_MISC bit4` 0→1 做一次 DB load（`db_commit=1`），另加 `inner_replay=1` 把整张回放表直接写进 inner 作对照。
- **`dump_phys`**：模块新增 `dump_phys=<phys> dump_phys_len=0x20000 dump_phys_path=<file>`，
  开机早期 `memremap` 把物理地址整段 dump 到文件。用途：趁内存还没被复用，抓 Android 留下的 CQ ring
  （快照里 `CQ_THR0_BASEADDR=0xfdeb0000`、`CQ_THR1_BASE=0xfdeae000`、还有一批 `0xfdeaxxxx` 的 CQI/FH 地址），
  拿到 ISP5.0 CQ 描述符真实格式。

待解/下一批对照（模块已加参数，设备重启后逐个试）：
1. **DB 模式 + 手动 commit（首选，最安全）**：`isp_reset=0 direct_mode=0 clr_db=0 clr_cq=1 clr_dma2=1 db_commit=1 tg_restart=0 inner_view=1`。
   回放快照（DB_EN 保持 1，TG 在快照态本来就能连续跑），清 CQ/DMA2/FH，写 IMGO，再 `CTL_MISC bit4` 0→1 做一次
   DB load。看 inner 视图是否变成我们的 IMGO base、buffer 是否整帧有数据、`int_st` 是否还是 0x43（无 GBERR/TG_ERR）。
   **这条直接类比 M2 的 CAMSV 成功经验**（§3.3：CAMSV `MODULE_EN` bit30 0→1 + `TG_PATH_CFG` bit8 1→0 之后 buffer 才不全 0），
   对应到 CAM_A 就是 `db_commit=1`（CTL_MISC bit4 0→1）+ `tg_db_dis=1 tg_db_commit=1`（TG_PATH_CFG bit8 1→0）；
   变体：`... tg_db_dis=1 db_commit=1 tg_db_commit=1 tg_restart=0`。
2. `inner_wr=1`（把 IMGO 参数直接写 inner 视图，绕过 DB）/ `inner_replay=1`（把整张回放表也写 inner）配合选项 1 的其它参数。
3. `tg_db_dis=1`（清 DB 前先 `TG_PATH_CFG|=0x100`）→ 看 TG_ERR 是否消失（xaga 停流顺序就是这么做的）。
4. `vendor_restart=1`（停 VF 并轮询、DB off、编程、DB 0→1 边沿、清 TG_PATH_CFG bit8、重开 CMOS/VF）。
5. 若都不过，就退回 **CQ continuous 真实现**：自己分配 CQ ring，按 ISP5.0 CQ 描述符格式填寄存器表，
   `CQ_THR0_CTL=0x21`、`CQ_THR0_BASEADDR`、`CAMCQ_CQ_EN`、`CTL_START.CQ_THR0_START`（vendor `CQ_Recover_middle` 流程）。
   格式线索先靠 `dump_phys` 抓 Android 现存 ring，必要时再反汇编 `libcamdrv_isp.so`（`ISP_DRV_CAM::cqRingBuf` /
   `CQ_Allocate_method1` / `CQ_SetContent`）。
6. `write_ysize` 仍默认 0（快照里 IMGO_YSIZE=0；已证实写 0x72f 也能出数据，需再确认哪个正确）。
7. **注意**：`work/vendor-cam-20261215/{isp50_cam_regs.h,...}` 是 isp_50 另一套偏移（CTL_MISC=0x14 等），
   本机验证过的是 `cameraisp/src/mt6853/inc/cam_regs.h` 的 mt6853 映射，别混。

## 4. 下一步（M3）

0. ~~**M2 收尾**~~ 已完成，见 §3.4：测试图 768、闪光灯中心亮斑，链路有真实光信号。
   ~~**前摄 M2.5**~~ 已完成，见 §3.5：imx355 经 seninf3/CSI2 收包 + CAMSV 抓 3264×1840 raw 出真图。
   **下一步就是 M3：硬件 ISP5.0（CAM_A / camsys RAWA+RB）**——把 Android 前摄走 cam mux0 → CAM_A 的 ISP 寄存器路径搬出来，
   先做最小 RAW→YUV/RAW 直出（或 ISP bypass），目标是前摄走 ISP、后摄也能复用。

1. （已完成的 M2 细节见 §3.3；下面是最初的线索，保留备查）**M2 CAMSV 直通收帧**（seninf 选路 + MIPI PHY + camsv 写 RAW10 到内存；用户态转 PPM）。已收集线索：
   - CAMSV 寄存器（`cameraisp/src/isp_50/inc/cam_regs.h`，基址 0x1a090000..0x1a097000）：
     `MODULE_EN=0x510`、`INT_EN=0x518`、`INT_STATUS=0x51C`、`SW_CTL=0x520`、`FBC_IMGO_CTL1/2=0x110/0x114`、
     `IMGO_BASE_ADDR=0x020`、`TG_SEN_MODE=0x230`、`TG_VF_CON=0x234`、`TG_INTER_ST=0x26C`、`TG_TIME_STAMP=0x2A0`。
     `isp_50/camera_isp.c` 的 CAMSV 骨架：`SW_CTL` 0x4→0→0x1 等 0x3 再 0（IMGO_RST_TRIG）、`TG_SEN_MODE` 清 bit0、
     `TG_VF_CON` 控制取帧、`INT_STATUS/INT_EN`、IRQ 处理。IMGO_XSIZE/YSIZE/STRIDE/CON 在 kernel 无宏（HAL 写）。
   - SENINF（`seninf.c` dump 的偏移）：top `0x0010/0x0014`=SENINF_TOP_MUX_CTROL_0/1；cam mux `0x0400..0x040C`、
     `0x0420+` MUXn_OPT、`0x04A0/0x04A8` IRQ EN/ST、`0x0500+` CHK_CTL、`0x0508+` CHK_RES；
     每路 seninf（0x1a004000..0x1a009000，与 seninf_top 同基址）：`CTRL=+0x200`、`CSI2_CTRL=+0x210`、`CSI2_EN=+0xA00`、
     `CSI2_IRQ_STATUS=+0xAC8`、`CSI2_PACKET_CNT=+0xADC`、`MUX_CTRL_0=+0xD00`、`MUX_IRQ_STATUS=+0xD18`、`MUX_SIZE=+0xD30`。
     原厂内核不编程 seninf（`/dev/seninf` 只 mmap）；需参考 `vendor.img` 的 `libcam.halsensor.so`/`libcam.halisp.so`
     （/vendor/lib64）或运行时寄存器对照来反推初始化序列。
   - 参考架构：`reference/mt6895-mainline-linux-72`（7.2 分支）`drivers/media/platform/mtk-isp/camsys/isp7_1/cam/`
     （ISP7.1 寄存器不同，数据流/media/vb2 结构可参考）。
   - sensor：主线有 `drivers/media/i2c/imx355.c`（CONFIG 未开）；ov16a10/gc02m1b/gc02k0 写 V4L2 驱动，
     原厂 init 表在 `imgsensor/src/common/v1_1/<sensor>/`。
2. **M3 ISP5.0**（camsys RAWA/RB，寄存器 `cameraisp/src/isp_50`）。
3. 传感器供电/复位/MCLK 主线化：sensor 节点用 regulator+gpio+`camtg*_sel` 时钟，i2c 400 kHz。

## 5. 主要风险

- CAM 电源域 + 时钟没进主线前，MCLK 可能起不来；传感器是否能只靠 DOVDD 响应 I2C 未证实。
- ISP5.0 寄存器文档只有 stock 源码（`cameraisp`），把一堆 vendor 胶水拆成主线 V4L2 驱动工作量大。
- 不要动 USB 角色/不刷分区；重启仍按既有受控流程（TOPRGU 软复位 → adb → fastboot boot）。

### 3.7 M3 突破：硬件 ISP5.0 CAM_A **首次整帧出图**（2026-12-15 13:48）

**结论：`ctl_en_ovr=0x071effaf`（清 CTL_EN bit6）+ `db_commit=1` → TG_ERR 消失，IMGO 写出完整一帧 3264×1840 RAW10。**

成功 run 的完整参数（`work/ispcap-20261215/run.sh ce-no6 ...`）：
```
cold_reset=1 isp_reset=0 direct_mode=0 tg_restart=0 db_commit=1 write_ysize=1 mon_ms=200   (ctl_en_clr 默认 0x40；等价旧写法 ctl_en_ovr=0x071effaf)
```
> **更正（2026-12-15 14:00 复核）**：**`skip_dyn` 必须为 0（默认）**。旧记录里的 `skip_dyn=1` 是错的——
> 带 `skip_dyn=1` 时 buffer 恒为 0（本轮 fix1/fix2/v1/v2/v3 全部 0 次复现；改回默认 0 后 d3/d4/d5 连续 3 次 1876800 字）。
> 另外当前模块默认 `ctl_en_clr=0x40`（回放时清 CTL_EN bit6），不必再手传 `ctl_en_ovr`。
结果：`monitor done: tg_err_polls=0`；buffer 非零 dword **1876800 / 1876992**（几乎整帧）；
RAW `out/pecm30-ispcap-20261215/ispcap-ce-no6.raw`，PNG `ispcap-ce-no6.png`；
`decode_mtk_raw10.py --width 3264 --height 1840 --layout le10` → mean 141.81 / std 141.77 / p50 98 / p99 1023。
**PNG 肉眼确认是真实场景**（房间日光灯管、显示器边缘、窗帘/箱子）→ 硬件 ISP CAM_A → IMGO 全链路首次出图。

**TG_ERR 根因定位过程**（诊断参数 `skip_lo`/`skip_hi` + `ctl_en_ovr`）：
1. 用 `skip_lo/skip_hi` 对 2269 条回放表做二分：跳过 `[0x0000,0x0100)` → **无 TG_ERR**；逐段收敛到**只有 CTL_EN(0x04)**。
2. 对 CTL_EN 位二分（基线 `0x071effef`，置位 bits 0-3,5-15,17-20,24-26）：
   - `0x0000ffef` → TG_ERR；`0x071e0000` → 无
   - `0x000000ef` → TG_ERR；`0x0000ff00` → 无
   - `0x000000e0` → TG_ERR；`0x0000000f` → 无
   - **`0x00000040`（bit6）→ TG_ERR；bit5(0x20)/bit7(0x80) → 无**
3. 只清 bit6（`0x071effaf`）+ `db_commit=1` → 整帧出图（见上）。

**未决**：CTL_EN bit6 是哪个 module（vendor `cam_regs.h` 没有 CTL_EN 位定义，`libcamdrv_isp.so` 里也无字符串；待 IDA / 反推）。
目前看关掉 bit6 不影响出图（原始 RAW 是完整可取用的）。

**新发现的危险（已踩，2026-12-15 13:48）**：**连续两次 insmod（先 rmmod 再 insmod）把整机挂死**——
成功那轮后 ISP 仍上电、TG/DMA 仍在跑（`pecm30_ispcap_exit()` 只释放 gpio/regulator，不停 TG、不关 DMA、不断 ISP 电源），
第二次 insmod 的 `cold_reset=1` 在 DMA 活跃时直接切 ISP 电源域 → 设备 WLAN/SSH 和 USB 枚举全部消失（`22d9` 不见、
`192.0.2.159` 无 ping）。需要人工长按电源键复位。
**修法（待做）**：模块 exit / 错误路径必须 teardown：停 TG（`TG_VF_CON`/`TG_SEN_MODE` 或 `TG_PATH_CFG`）、
清 `CTL_DMA_EN`/`CTL_DMA2_EN`、等 IMGO 停、再 `spm_domain_off` ISP/ISP2/CAM_RAWA/CAM_RAWB；重复 run 才安全。
（另：`db_commit=0 db_vs=1`、`hold_tg_off=1 + tg_restart=1` 的 DB toggle 时机实验都仍 TG_ERR，确认不是时机问题。）

其它已确认的点（本轮）：
- DB load 语义：`CTL_MISC` bit4 0→1 边沿把 outer 全量灌进 inner；`regdump_path` 已验证 post 时 inner≈outer。
  自然状态下 inner 的 TG 块跟随 VS；只有显式 toggle 才把 CTL_EN/DMA_EN/IMGO block 也带进去（这才引爆 bit6 的 TG_ERR）。
- `diag: imgo_err=0xffff0000`（warning 字段含义待核，不影响出帧）。
- 成功 run 寄存器备份：`out/pecm30-ispcap-20261215/regdump-rd1.*`（db_commit 那次）、`regdump-rd2.*`（无 toggle）。
- 源码备份：`pecm30-ispcap.c.good-20261215-no6`（成功时的全部改动）。

**2026-12-15 13:53–13:57 模块加固（14:10 已实机复验：连续 25+ 次 insmod 无挂死，teardown 有效）**
- `pecm30-ispcap.c` 新增 `isp_teardown()`：stop sensor → `isp_tg_stop(1)` → 清 `CTL_DMA_EN`/`CTL_DMA2_EN`(0x18)/`DMA_FRAME_HEADER_EN1`(0x40bc) →
  轮询 `larb16 busy`(0xc4) → camsys gates off → `spm_domain_off` ISP/ISP2/CAM_RAWA/CAM_RAWB。`module_exit` 和 init 的 `out:` 路径都会调用
  （用 `isp_active` 标志防止重复）；`module_exit` 还会补回 regulator off / cam_domain_off。
- `ctl_en_clr` 新参数（默认 **0x40**）：回放写 CTL_EN(0x04) 时自动 `&= ~ctl_en_clr`，不再需要手动传 `ctl_en_ovr=0x071effaf`。
  `ctl_en_ovr` 仍保留（如果 >=0 就先覆盖再清）。
- 新增后摄回放表 `isp_tables_rear.h`（来自 `camreg-stream.txt` 的 `## CAM 1a030000`，2294 条，CTL_EN=0x0517ffef），
  `cam_slot=0` 时自动用 rear 表（`cam_slot=1` 用 front 表）。核对后摄快照：CAM_A VF_CON=1 在跑、CAM_B VF_CON=0 只是配置残留
  （所以后摄主路也在 CAM_A）。后摄默认尺寸 4608×2992。
- 编译通过（`pecm30-ispcap.ko` 254→271 KB，含 rear 表）。
- **设备状态（14:10 更新）**：13:48 挂死后经人工复位恢复；已按上面参数连跑多次确认：
  teardown 之后 `rmmod`+`insmod` 反复 25+ 次不再挂死，前摄 1876800 字整帧稳定复现。
- 后摄结果见 §3.8（`cam_slot=0` 走 ISP CAM_A 也出图了）。


### 3.8 M3 后摄 ov16a10 走 ISP5.0 CAM_A 首次出图（2026-12-15 14:15–14:40）

诊断模块仍是 `out/pecm30-ispcap-20261215/pecm30-ispcap.c`；`cam_slot=0` 自动用后摄回放表 `isp_tables_rear.h`
（`camreg-stream.txt` 的 `## CAM 1a030000`，2294 条）。helper：`work/ispcap-20261215/rear_try.sh <tag> [params...]`。

**结论：后摄 ov16a10（seninf5/CSI2 → cam mux0 → ISP5.0 CAM_A → IMGO）也跑通了：2360×2992 RAW10，
传感器 test pattern 经 ISP 输出 p50/p99=768（值正确）。**

打开后摄 ISP 的两个关键点：

1. **CTL_EN(0x04) bit1 清掉（`ctl_en_clr=0x2`）**：不清时 TG_ERR（14 ms 内 FRMSIZE=0x12000001，只抓 1 行）；
   清后 TG 正常逐帧（FRMSIZE=0x12000bb1=4608×2992，`tg_err_polls=0`）。
   前摄清的是 bit6、后摄清 bit1 —— 两个不同的位（都等反推是哪个 module）。
2. **IMG 尺寸必须与后摄快照里 DIP 的配置一致：2360 宽，不是 4608**。
   - 快照证据：`0x384=0x0937`(宽−1=2359)、`0x388=0xbb0`(高 2992)、`0x1688=0x0bb00938`(2992×2360)、
     `0x540=0x49b`(1179=2360/2−1)、`0x544=0xbaf`(2991)；而 `0x2ac4=0x11ff`(4608−1)/`0x2ac8=0xbb0` 是 TG 抓取侧的 4608 全宽。
     → Android 这帧的 **DIP 通路被配成 2360×2992**（快照 IMGO_XSIZE=0xb8f≈2368 px 也对得上）。
   - 对照：`img_w=4608` → TG 正常但 IMGO 每帧只写 1 行（1440 字=1×5760 B）+ DMA_ERR；
     `img_w=2368`（照抄快照 xsize 0xb8f）→ 仍只 1 行；**`img_w=2360 img_h=2992` → 写出整帧**。
   - 成功参数（`rear_try.sh h2360x2992 img_w=2360 img_h=2992`）：
     `cam_slot=0 cold_reset=1 isp_reset=0 direct_mode=0 db_commit=1 write_ysize=1 mon_ms=120 ctl_en_clr=0x2 img_w=2360 img_h=2992`
     （14:30 起模块里已做成默认：`cam_slot=0` 且未改 img_w/img_h 时自动 2360×2992，`ctl_en_clr` 默认 0x40 在后摄自动换成 0x2；
     即 `run.sh rdef cam_slot=0 cold_reset=1 isp_reset=0 direct_mode=0 db_commit=1 write_ysize=1 mon_ms=120` 即可）。
   - 反向验证：`img_w=2360 img_h=3200` 仍只到 2912 行（与 ysize 无关）；`img_w=4608`/`2368` 只写 1 行。
     → `tg_err_polls=0`；buffer 非零字 **2148418 / 2214912**（stride 2960、xsize 0xb85、ysize 0xbaf），行 0..2911 有数据。
   - 证据：`out/pecm30-ispcap-20261215/ispcap-h2360x2992.raw`（暗室黑场 mean 62.3/std 10.4）；
     `ispcap-h2360g.raw`（`s_gain=0x0f00` → p99 65→73、max 80→93，增益生效）；
     **`ispcap-h2360tp.raw`（`s_testpat=1 tp_*=0x3f` → mean 747.2、p50/p99=768，全链值正确）**。

**仍有的小问题（下一步）**：

- 每帧 `dma_err_polls=1`（`IMGO_ERR=0xffff0004`，bit2），帧写到 **2912 行就停**（2992−80=2912；`img_h=2912` 时 2912 行都有数据但 dma_err 仍 1）。
  快照里找不到 2912 这个常数，怀疑是 DIP 侧输出窗口/行延迟（或 3A 相关动态量）所致，待查。
- 该快照是 Android 的 2360 宽（预览类）配置；要全宽 4608，得把 DIP 的窗口/缩放
  （0x384/0x388/0x1688/0x2744/0x540/0x544…）一并改成 4608，后续和 3A/驱动化一起做。
- 与前摄一样，仍是诊断模块 + 寄存器回放；主线 V4L2/seninf/camsv/sensor 驱动未做。

### 3.9 M3 收尾：后摄"像素预算"量化（2026-12-15 14:35–15:20）

上一节说"后摄 2360×2992 整帧"是**不准确**的：2360 宽实际只写 2912/2992 行。本节把后摄
IMGO 写出的限制量化清楚，并给出当前可用的最完整配置（2300×2992 整帧）。

**模块新参数**（`out/pecm30-ispcap-20261215/pecm30-ispcap.c`，已编译）：
- `stop_after_mon=1`：监控结束后先停 TG + 清 `CTL_DMA_EN` 再读 buffer（排除"读太早/采样竞态"）。
- `stride_ovr=<bytes>`：覆盖 IMGO stride（buffer 同步按它分配）。
- `ov1_off/ov1_val/ov2_off/ov2_val`：replay 后、DB commit 前写 CAM_A **outer** 任意寄存器。
  已验证写入会随 DB commit 进 inner：`ov1_off=0x482c ov1_val=0x3e7` → `after db` 行显示
  `outer XSIZE=0x3e7 | inner XSIZE=0x3e7`（该 run 只写 1 行 + DMA_ERR×4）。
- 备份：`pecm30-ispcap.c.bak-before-freeze`。

**已排除的解释（单变量实验，全部 `cam_slot=0` 默认参数 + 相应覆盖）**：

| 假设 | 实验 | 结果 |
|---|---|---|
| 采样竞态 | `stop_after_mon=1` | 与不停一致：2148418 字、末字节 8616960（2912 行）|
| 时间/吞吐 | `s_shutter=4200`（vts 4216，帧 ~29.7 ms）、`s_shutter=8000`（vts 8016，**帧 ~76 ms**，by `TG_INTER_ST` 帧号 0→1 间隔 76 ms）| 仍 2912 行，**与帧周期无关** |
| `img_h` / YSIZE | `img_h=3200`；`write_ysize=1` | 仍 2912 行 |
| stride | `stride_ovr=2950` → 2908 行；`stride_ovr=5760` → 2912 行 | **行数几乎不变**（≈同样像素数）|
| `xsize+1 == stride` 必挂 | `img_w=2304 stride_ovr=2888/2912` | 仍只 1 行 + DMA_ERR×4 → 否 |
| DIP 窗口 | `ov1_off=0x384 ov1_val=0x8ff`、`ov1_off=0x1688 ov1_val=0x0bb008ff`（+`0x384=0x8ff`）| 行数不变（注：这次 0x384 写成 0x000008ff，hi 字段=0；要按快照格式写 (w-1)<<16，尚未重试）|
| CTL_FMT_SEL 低位（pixel-bus/throughput 猜想）| `ov1_off=0x48 ov1_val=0x0148149{1,2,3}` | 无变化 |

**宽度扫描**（`mon_ms=120`，stride 自动 = `(w*10/8+15)&~15`，全部 `tg_err_polls=0`）：

| img_w | xsize | stride | 写出行数 | dma_err_polls | 备注 |
|---|---|---|---|---|---|
| 1180 | 0x5c2 | 1488 | 2992（整帧）| 1 | 对照 |
| 1800 | 0x8c9 | 2256 | 2992 | 1 | 对照 |
| 2300 | 0xb3a | 2880 | **2992**（整帧）| 1 | **当前最完整** |
| 2303 | 0xb3e | 2880 | **2992** | 1 | 边界内 |
| 2304 | 0xb3f | 2880 | **1 行** | 4 | 刚好 = 预算值 |
| 2340 | 0xb6c | 2928 | 2943 | 1 | |
| 2360 | 0xb85 | 2960 | 2912 | 1 | 原"整帧"配置 |
| 2368 | 0xb8f | 2960 | 1 行 | — | |
| 4608 | 0x11ff | 5760 | 1 行 | — | |

**结论（数据）**：截断情况下 `行数 × img_w ≈ 6.87–6.89 Mpix`，且与 stride、帧期、YSIZE 无关；
`2304 × 2992 = 6,893,568 = 4608 × 2992 / 2` 正好是这个"预算"，2303 及以下（整帧 ≤ 预算）能写满，
2304 恰好等于预算时反而 1 行 + DMA_ERR，>2304 的宽度按预算等比例截断。
→ 像是 **IMGO 每帧最多输出 ≈ TG 输入像素的一半**（一半是 6.89 Mpix）。
尚未定位到具体寄存器/机制；嫌疑方向：ISP 相对输入像素流的"半速"（与 pixel clock 同步，所以延长 VBLANK 无效）、
TG 侧 "pixel num / pxl mode"（0x1f08 等）或 HTS（行时间）设置。

**追加验证（TG 输入减半 → 预算也减半）**：`ov1_off=0x1f08 ov1_val=0x0d800480`（TG GRAB_PXL 裁成
start=1152, w=2304，即 (w+start)<<16|start，输入像素减半）配 `img_w=2360` → 只写 **1452 行**
（2360×1452 = 3.43 Mpix ≈ 6.87/2）。说明这个"预算"**正比于 TG 输入像素数**：
IMGO 每帧最多输出 ≈ 输入像素的 0.5 倍（= 1 输出像素 / 2 输入像素）。
2360×2992=7.06 Mpix 比 0.5×13.79=6.89 Mpix 多 2.4% → 差这么一点所以 2360 写不满；2303×2992=6.89 Mpix 刚好在预算内 → 整帧。
要突破就是提高这个 0.5 的比例（嫌疑：seninf/cam-mux 的 pixel mode（1P/2P）、TG/ISP 吞吐设置、ISP 时钟），
或按实际所需输出 2303 宽。

**窗口寄存器假设的负结果**：新增 `win_w=<W>` 参数（一键把 0x384/0x2744/0x1688/0x388/0x2748/0x540/0x544 设成 W 一致的值）。
`img_w=2304 win_w=2304` → `tg_err_polls=1`（TG_ERR）、只写 1 行；`img_w=2360 win_w=2360` → 与默认一致（2912 行）。
即"把 DIP 窗口改到 2304 就能突破"不成立（至少这组寄存器不是那个开关）。

**当前可用结论**：
- 后摄：`img_w=2300 img_h=2992`（`xsize=0xb3a, stride=2880, ysize=0xbaf`）→ **整帧 2992 行**，raw `ispcap-rw2300.raw`。
  （`work/ispcap-20261215/rear_try.sh rw2300 img_w=2300` 即可复现。）
- 前摄：默认（3264×1840）仍是整帧，未受影响。
- 仍未完成：全宽 4608 出图（需知道 0x384/0x1688 等"DIP 窗口"寄存器的语义，最好换一张 Android **全分辨率** 快照来回放）、
  主线 V4L2/seninf/camsv/sensor 驱动、3A/YUV 输出。

### 3.10 M3 关键修正：ISP 输出是整幅视场的水平 2:1 重采样（2026-12-15 17:00–17:30）

上一节把“输出总像素约等于 TG 输入的一半”解释为“IMGO 每帧吞吐预算”；用同场景的 CAMSV 直录全幅 RAW
和 ISP IMGO RAW 做几何对照后，这个解释需要修正。

**几何对照（暗场、同一姿态）：**
- 输入：CAMSV3 直录 `out/pecm30-camcap-20261215/camcap-compare.raw`（4608×2992，stride 5760）。
- 输出：ISP IMGO `out/pecm30-ispcap-20261215/ispcap-geo2_2300.raw`（2300×2992，stride 2880）。
- 复核（用 `decode_strided.unpack_rows`，去掉首尾 20 行）：逐像素 2:1 配对平均 vs 输出 2D NCC = **0.7734**（暗场帧间噪声大），
  16×16 块均值 NCC = **0.9995**、32×32 = **0.9999**；列均值剖面相关 **0.9789**、行均值剖面相关 **0.9990**；
  中心裁切 2300 列块 NCC 仅 **0.7231**、2D NCC ≈ 0（否掉裁切）。建立同一 `pmgeo_compare.py` 类检查时可复现。
- 先按行减去均值，再做 2D 分块 NCC：
  - 全视场水平 2:1 缩放（`input[:, 2c]` 邻域重采样）→ **0.9994**；
  - 仅取中心 2300 列 → 0.8866；右裁 0.703；左裁 -0.295；
  - 列均值剖面相关：全 2:1 = 0.979，中心裁切 = 0.939；
  - 行均值相关 0.9999（固定模式噪声），线性尺度搜索最优 **scale=2.0, offset=0**。

**结论：** ISP 每行实际产生约 **2304 输出像素（=4608/2）**，且是整幅 4608 视场的水平 2:1 重采样，
不是 2300 列的裁切。输出流总字节数 = 2304×2992×10/8 = **8,616,960 B**，恰好是输入 RAW10 字节数的一半。
因此当 `IMGO_XSIZE` 要求超过每行 2304 px 时，DMA 会跨行/耗尽输出预算：`img_w=2360` 只写 2912 行，
`img_w=2303` 及以下可写满 2992 行；`img_w=2304` 恰好等于每行最大输出时却表现为 1 行 + `DMA_ERR`，该边界行为仍待解释。

**注意：** CAMSV 直录 RAW 每个 buffer 开头有 64 B frame header（写在 `0x0..0x3f`，覆盖第 0 行前约 51.2 px），
因每行 5760 B 是 5 字节整数倍，第 1 行及以后无偏移；像素精确相关时要排除第 0 行。
之前的 `ispcap-geo1180.raw` 条纹是 stride(1488) 小于实际行字节数(2880)导致的行错位，不是有效的几何证据。

**已做的单寄存器覆盖（均用 `img_w=2304` 的 1 行 + DMA_ERR 二元探针，确认 DB commit 进 inner）：**

| 覆盖 | 值 | 结果 |
|---|---|---|
| `0x2740` | `0x001f0008`（前摄值） | 仍 1 行 / 704 words |
| `0x540` | `0x09370000` | 无变化 |
| `0x1688` | `0` | 无变化 |
| `0x90` | `0x001f0001` | 无变化 |
| `0x740` | `0x001f0118` | 无变化 |
| `0x7c0` | `0x001f0110` | 无变化 |

即这组窗口/尺寸寄存器不是 2:1 降采样的直接开关。下一步：用二元探针重测前摄整组 `FMT_SEL/CTL_EN2/CTL_EN3/CTL_MISC`，
用 `skip_lo/skip_hi` 对回放表做区间跳过二分，并用 IDA 在 `libcamdrv_isp.so` / `libcam.iopipe.so` 中继续定位 RRZ/DIP 缩放配置。
3A 统计 DMA（AAO/AFO）按快照参数另行补齐。


### 3.11 M3 关键修正：Android 后摄该模式不使用 twin（CAM_B 空闲），输出 2:1 得到解释（2026-12-15 18:00–20:30）

前几节一直假设“后摄 2300/2360 宽输出是 twin（CAM_A+CAM_B 各半行）或 IMGO 吞吐预算”，
本轮用 Android 快照 + logcat + Linux 实机对照把两点都厘清。

**1) Android 该流式模式里 CAM_B 是空闲的，并没有真正跑 slave：**
- `artifacts/pecm30-camera-android-20261215/camreg-stream.txt`（`## CAM 1a030000` / `1a050000`）：
  - CAM_A：`TG_FRMSIZE_ST=0x12000bb1`（4608×2993）、`TG_INTER_ST=0xfefe0203`、`TG_SEN_MODE=0x00016001`、`TG_VF_CON=1`；
  - CAM_B：`TG_FRMSIZE_ST=0`、`TG_INTER_ST=0x00000102`（空闲值）、`TG_SEN_MODE=0x00010000`、`TG_VF_CON=0`。
- `logcat-all2.txt` 里只有 `CAM_A P1_SOF/DON` 与 `CAMSV2 P1_SOF/DON`，没有任何 CAM_B IRQ；
  且每秒打印 `ifunc_cam_twin: [update_afterRunTwin_Dma] WARNING: slave_num 1 but channel.size() 1`。
- Linux twin 探针（`work/ispcap-20261215/probe-twin-diag0.log`，参数 `cam_b=2 twin_status=0x71101 cam_b_sel_ovr=0x02862c90 twin_a_w=2360 twin_b_w=2248`）
  证明 B 的寄存器编程/DB/inner 都正常进入：B inner `DMA_EN=1 BAS=phys OFST=0xb86 XS=0xaf9 YS=0xbaf STR=0x1680 CON=0x80000600 CTL_EN=0x05176bec MISC=0x00360075 SEL=0x02862c90 TG_SEN=0x00010000 TG_VF=0`，`TWIN_STATUS=0x71101`；
  但 B 的 `INTER_ST` 恒 `0x102`、`int_st=0`、`IMGO_ERR=0xffff0000`、始终无帧。A 正常写 2,148,414 词（twin stride 5760，末行 2911）。
  → **B 无帧不是 DB/inner 写入问题，而是 Android 这套工作模式本来就不需要 slave。**

**2) 后摄当前可用路径 = CAM_A 单路 4608×2992 TG 输入 → ISP 内部 2:1 水平输出（每行 2304 px）：**
- §3.10 的几何结论经复核成立（见 §3.10 新增复核行）；Android 的 DIP 配置本来就是 `2360×2992` 窗口 + 2:1 输出。
- 因此“全宽 4608 拍照”不需要打通 twin，而是需要找到 DIP/SEP 缩放（2:1）开关，把它改成 1:1 或按目标分辨率配置。

**3) 结论与后续：**
- 主线相机不依赖 CAM_B twin；`cam_b=2` 保留为诊断用途（配置可写入但不会出帧）。
- 下一步直接做 3A 统计 DMA（AAO/AFO，CTL_DMA_EN bit8/bit10、0x44a0/0x4510 base，错误 0x4048/0x404c），
  再进入主线 V4L2 驱动化。


### 3.12 M3 续：3A 统计 DMA（AAO/AFO）定位 — 前摄 AAO 工作，CTL_EN bit1 是统计门控；后摄开 bit1 触发 TG_ERR（2026-12-15 22:30–23:30）

本节目的是打通 3A 统计 DMA（AE/AWB 用的 AAO、AF 用的 AFO，CTL_DMA_EN bit8/bit10，base 0x44a0/0x4510）。

**1) 排除"端口集合依赖"**：`pecm30-ispcap.c` 的 `extra_ports[]` 增加每端口第二基址（SEC）偏移
（按 Android 快照同址法：RRZO/LCESO/LCESHO/LMVO/RSSO/CRZO=+0x58，FLKO=+0x50，TSFSO/AAHO/PDO/LTMSO=+0x54，FH 一律 +0x2c），
新增 `dbg_dmaport` 参数。实验 `dma_en_extra=0xbf780`（除 RRZO 外全部 Android 统计/输出端口；DMA_EN=0xbf781）+
后摄默认 ctl_en_clr=0x2（bit1 清）→ TG 正常、IMGO 整帧 2148418 字、**AAO/AFO/EXTRA 全 0**（EXTRA 0/1048576）。
→ 不是"缺哪个端口一起开"的问题。

**2) DMA_DEBUG_SEL 协议没读出（已停）**：按 vendor `ISP_DumpDbgPort` 协议 `DBG_SET(0xa0)=0xF0` + 写 `DMA_DEBUG_SEL(0x40b4)=sel` + 读 `DBG_PORT(0xa4)`，
sel 读回正确、DBG_SET 读回 0xF0，但所有 sel（0x114/0x115、0x480B..0x4F0B、0x20214/15、0x1b/0x11b、0x803/804/805、0x404/0x10404 等）**DBG_PORT 全 0**。
（而 vendor 另一路 `DBG_SET=0x007c0101+i*0x100` 的 req/rdy 能读出非零，模块 `dbg_modstat=1` 用的就是这路。）

**3) ★ 决定性发现：CTL_EN bit1 = AA/AF 统计模块门控，前摄 AAO DMA 本来就是工作的**
- 前摄（`cam_slot=1`，`ctl_en_clr=0x40`，CTL_EN=0x071effaf）加 `stats_dma=1`：**AAO stats 非零 83928/131072 字**，
  `dma_done=0x00000101`（bit0 IMGO + bit8 AAO），IMGO 1876800 字完整帧；AFO=0（前摄快照本来没配 AFO：0x4510/0x451c/0x4520 全 0）。
  → 日志 `work/ispcap-20261215/probe-frontstats.log`，`stats-frontstats.aao` 已取回。
- 前摄同一配置再把 bit1 也清掉（`ctl_en_clr=0x42`，CTL_EN=0x071effad）：**AAO 立刻变 0，dma_done=0**，IMGO 仍正常
  （`probe-front-bit1off.log`）。→ **CTL_EN bit1 (0x2) 就是 3A/AA 统计（AAO/AFO）模块的使能位**。
- 因此后摄之前"AAO/AFO 全 0"的根因就是：为躲 TG_ERR 把 bit1 清了（`ctl_en_clr=0x2` 默认）。

**4) 后摄在 bit1 保持（ctl_en_clr=0，CTL_EN=0x0517ffef）时的失败形态（多组单变量，均 NG）**
- `stats_dma=1`：27 ms 时 `int_st=0x00800053`（0x10=TG_ERR_ST + 0x800000=DMA_ERR_ST），`TG_FRMSIZE_ST=0x12000001`（4608×1 行），
  `TG_INTER_ST=0x00000105`，IMGO 只写 736 字，AAO/AFO 0，FRM 不再前进。
- `ovr_list=14:101`（DMA_EN 只留 AAO，no AFO）→ 同样 TG_ERR（first=3 ms）。
- `ovr_list=14:401`（只留 AFO）→ 同样 TG_ERR（first=13 ms）。
- `ovr_list=44d8:1`（前摄快照 0x44d8=1、后摄=0 的差异）→ 无变化（仍 TG_ERR）。
- `ctl_en_late_set=0x2 ctl_en_late_ms=30`（先以 bit1=0 正常起流，30 ms 时再 OR 进 bit1）：**35 ms 出现一次 TG_ERR，但流随后恢复**
  （IMGO 2148418 字），**AAO 仍 0**。→ 说明 bit1 打开会让 TG 产生一次瞬时 TG_ERR（后摄），但更关键的是：**后摄即使打开 bit1，AA 统计模块也不出数据**。
- `dbg_modstat=1` 对比：成功基线 req `00000001 00000000 00020000 0 0 0 0` / rdy `7fffffff 3fffffff 7fffffff 0 003fffff 000001ff 00000032`；
  bit1 失败时 req `00000003 00000001 00000000 0 0 0 0` / rdy `7ffffffc 3ffffffe 7fffffff 0 003fffff 000001ff 00000012`
  → 失败时 **group0 bit0/1 + group1 bit0 有 req 无 rdy**（管线被 AA 相关模块卡住的形态）。
- 关键对比：**前摄同流程（generic 流程不变）开 bit1 完全正常**，所以不是启动流程/DB 时机问题，而是后摄快照内容与 AA 模块要求不一致。

**5) AAO buffer 格式（前摄实测，供后续解码/3A 用）**
- AAO_XS(0x44ac)=0xeff → 每行 3840 B = 120 条记录 × 32 B（8 个 u32/记录）；AAO_YS(0x44b0)=0x59 → 90 行；
  实际写 86400 字（=345600 B），非零 83928 字，与 (XS+1)×(YS+1) **逐字节吻合**。→ **AAO_XS 是"每行字节数-1"**。
  记录字段随记录序号平滑递增（见 `stats-frontstats.aao`，每 120 条换行）。前摄 AA 窗口 ≈1920×1440（16×16 块），
  后摄 AAO_XS=0x77f → 每行 1920 B = 60 条记录（窗口 ≈960×1440？）。
- AFO 前摄未配；后摄 AFO_XS=0x92f/YS=0x40（**有 AF 相关配置**）。
- 注意前/后摄 AAO 配置其余（0x44a8/44b4/44b8/44bc/44c0/44c8=80aa008a/0f00/80000100/00800060/00400020/01000100）**完全相同**。

**6) 仍待解决 / 下一步**
1. 后摄开 CTL_EN bit1 后 AA/AF 模块"req 亮、rdy 不亮"的依赖缺失：怀疑后摄 AA 窗口/AAO_XS(0x77f) 或 DIP 2:1 缩放与 AA 配置不匹配；
   下一步试改后摄 AAO_XS/YS（按前摄比例）或在 1:1/不同 DIP 宽度下复测；也可用 `ovr_list` 试 0x2ac0/0x2bc0/0x2c00 等 MRG 窗口块。
2. **前摄 AAO 已可用** → 可以做前摄 AE 闭环原型（读 AAO 统计→算亮度→调 sensor 增益/曝光）。
3. 主线 V4L2/seninf/camsv/sensor/ISP 驱动仍未开始；全宽 4608（SEP/DIP 缩放开关）仍待解。

**追加（23:35–23:45，两条小实验）**
- `ovr_list=4:071effef`（把前摄的整组 CTL_EN 位套到后摄，含前摄多出的 bit19/bit25）→ 仍 TG_ERR（8 ms），AAO 0。
  → 不是 CTL_EN 位差（前摄的额外位）导致。
- `img_w=4608 img_h=3000 win_w=4608`（把 SEP_CROP(0x384)/0x388/0x1688/0x2744/0x540 全改 4608）→ TG 正常（tg_err=0）但 IMGO **仍只 1 行**（1440 字，stride 5760）+ `dma_err_polls=4`。
  → 2:1 不是 SEP_CROP 这些窗口寄存器决定的（与 §3.10 一致）。注意 `img_w=4608 img_h=2992` 会被模块的"后摄默认值"判据吃掉而变回 2360，测试时要带非默认 img_h。

### 3.13 M3 续：后摄 AA 统计 —— 前摄 DIP 窗口/MRG 覆盖可消除 TG_ERR，但 AAO 仍不出数（2026-12-15 23:45–2026-12-16 00:20）

接着 §3.12 的"后摄开 CTL_EN bit1 即 TG_ERR、AA/AF 模块 req 有 rdy 无"问题，本轮按用户要求
只用 `ovr_list`（不重编）从前摄快照（`work/ispcap-20261215/diff-rear-front-stream.txt`）试改后摄 DIP 窗口/MRG 块、
AAO_XS/YS 等。

**0) 方法/坑（下次先看）**
- 日志末尾是 `dmesg|tail -200`，会带出**上一次运行**的行 → 解析必须只取"本次"（本轮用
  `work/ispcap-20261215/probe_runner.py`，以最后一条 `t=0ms inter=` 起算；并检查 `insmod_rc=`）。
- `ovr_list` 是 `charp`：**超过 1024 字符会 insmod 失败**（dmesg: `ovr_list: string parameter too long`，
  insmod 报 `No space left on device`）。一次最多约 70–80 条 `off:val`。想整份快照覆盖（302 条）需重编模块放宽。
  （本轮曾因此得到一个假"成功"读数，是上一次前摄 sanity 的残留行，已证伪。）
- 前摄 sanity 复测：`cam_slot=1 ctl_en_clr=0x40 STATS=1` → AAO 75600/131072 非零、`dma_done=0x101`，
  说明诊断模块/流程本身没坏。

**1) ★ 结果 1：把后摄 10 个 DIP 窗口/MRG 寄存器改成前摄值 → TG_ERR 消失、整帧正常**
（`ovr_list` = `ovr-win-front2.txt` 的 55 条 → 二分到 10 条，标记 q2b：
`1740:cbf0000,1744:72f0000,1d84:cbf0000,1d88:730,2640:cbf0000,2644:72f0000,2680:cbf0000,2684:72f0000,2740:1f0008,2744:cbf0000`）

| 偏移 | 名称 | 后摄值 | 前摄值（覆盖后） |
|---|---|---|---|
| 0x1740 | CRP_R8A_CRP_X_POS | 0x083f0000 | 0x0cbf0000 (3263=前摄宽-1) |
| 0x1744 | CRP_R8A_CRP_Y_POS | 0x0abf0000 | 0x072f0000 (1839=前摄高-1) |
| 0x1d84 | SEP_R2A_SEP_CROP | 0x086f0000 | 0x0cbf0000 |
| 0x1d88 | SEP_R2A_SEP_VSIZE | 0x00000ac0 | 0x00000730 (1840) |
| 0x2640 | CRP_R6A_CRP_X_POS | 0x08430000 | 0x0cbf0000 |
| 0x2644 | CRP_R6A_CRP_Y_POS | 0x0abf0000 | 0x072f0000 |
| 0x2680 | CRP_R7A_CRP_X_POS | 0x08530000 | 0x0cbf0000 |
| 0x2684 | CRP_R7A_CRP_Y_POS | 0x0abf0000 | 0x072f0000 |
| 0x2740 | MRG_R3A_MRG_CTL | 0x000f0008 | 0x001f0008 |
| 0x2744 | MRG_R3A_MRG_CROP | 0x09370000 | 0x0cbf0000 |

- 合成条件：`cam_slot=0 cold_reset=1 db_commit=1 write_ysize=1 mon_ms=120 ctl_en_clr=0 STATS=1`（CTL_EN bit1 保持）。
- 效果（`probe-m-q2b*.log`）：`tg_err_polls=0`；`TG_FRMSIZE_ST` 从 `0x12000001`（1 行）恢复为 `0x12000bb1`（4608×2993）；
  IMGO 写 **2200630/2214912 字**（整帧，RAW 预览内容正常，`out/.../ispcap-m-q2b-dump2.raw`）；
  `dbg_modstat=1` 时 **req 全 0**、rdy `7fffffff 3fffffff 7fffffff 0 003fffff 000001ff 00000032`
  （= 与 bit1-off 基线一致的"无 req 待决"形态）；仍有一次 `int_st=0x00800043`（DMA_ERR，无 TG_ERR 位）后流继续。
- 二分记录：55 条中 `q2a`(28–31, FRZ WB 4 条)/`q2a`+… 单独无效；q2b(32..41) 生效。q2b 的 5+5、各对（CRP_R8 / SEP_R2 / CRP_R6 / CRP_R7 / MRG_R3）
  单独都**不**生效（pA..pE 均 TG_ERR）→ 需要其中跨组的组合；本轮未继续收敛最小集合（受限见上）。
- 备注：这 10 个值都是"前摄画面尺寸-1"（0xcbf/0x72f/0x730），即把 DIP 的窗口几何换成前摄的 3264×1840。
  TG_ERR 消失更像是"几何自洽"而不是找到了单一错寄存器。

**2) 结果 2：TG_ERR 消失后 AAO/AFO 仍全 0**
- q2b 下 `dma_done` 仍恒 0（连 IMGO 的 bit0 都没有；前摄像机是 0x101），AAO/AFO 0/131072；`AAO_ERR_STAT`=0xffff8280（前摄 0xffff0000，含义未解）。
- 在 q2b 上继续单变量（都**没有**出数）：
  - `AAO_XS=0xeff / AAO_YS=0x59`（按前摄值）、`44b0:59`；
  - 前摄 AE 统计块 27 个不同寄存器（0xae4/0xae8/0xb18..0xb88）+ 上面 AAO_XS/YS 一起；
  - 仅前摄才写的 12 个地址（`13b8,1414,1418,17ec,1848,2c04,2c08,43f8,4468,44d8,485c,4938`）；
  - 前摄 `CTL_EN2/CTL_EN3`（0x8/0xc）、`CTL_MISC`(0x54)、`CTL_SEL`/`CTL_TWIN_STATUS`/`0xc8..0x110` 一组；
  - 全 DMA 端口（`dma_en_extra=0xbf784`）、额外开 AAHO（bit9）、`44d8:1`、`43f8:1`、`4468:1`；
  - q2b + 前摄 TG_GRAB（`1f08/1f0c/1f18`）→ 只把 IMGO 写少（1353326 字），AAO 仍 0。
  - 前摄 CTL_EN 整值 `4:071effef`（bit19/25）在 q2b 下反而破坏 IMGO（77550 字）→ 不能用。
- 由于 `ovr_list` 1024 字符上限，"把前摄所有非指针差异 302 条全抄过来"的整组对照没做成（需重编模块把限制放宽）。

**3) 结论**
- **TG_ERR 已可用纯 `ovr_list` 消除**（上表 10 条），且整帧、模块 req/rdy 正常 —— 这是本轮的主要进展。
- **AAO 仍未出数**，且 `dma_done` 也从不置位（后摄任何配置都没有，即使 IMGO 已写满整帧）；前摄同样流程正常 →
  差异不在本轮试过的 DIP 窗口/AAO_XS/YS/AE 窗口/CTL_EN2,3/端口开关里。
- 下一步建议：
  1. 重编诊断模块把 `ovr_list` 改成固定大缓冲（如 8 KiB）→ 做整份前摄快照(302 条)覆盖对照，先判定"后摄能否在纯寄存器配置下出 AAO"；
  2. 查 vendor `isp_6s` 的 AA/AE 统计门控（isptuning/libcamhal）中除 CTL_EN bit1 外还有没有"AAO 路径/分支选择"寄存器；
  3. 复核为什么后摄 **DMA done（INT2）从不置位**（前摄 0x101），这可能与 AAO 同源。
- 证据文件：`work/ispcap-20261215/probe-m-q2b*.log`、`probe-ctl0-win-frontshot.log`、`probe-bs-*.log`、`probe-p{A..E}.log`、
  `probe-m-q2b-bigshot*.log`（无效，ENOSPC）、`stats-m-q2b*.aao`、`out/pecm30-ispcap-20261215/ispcap-m-q2b-dump2.raw`；
  解析脚本 `work/ispcap-20261215/probe_runner.py`、`bisect_aao.py`。

### 3.14 M3 续：后摄 AA 统计 —— 全量前摄静态差异克隆（470→343 条）仍 AAO=0；FMT_SEL 位实验给出"bit10 让 AA 静默"（2026-12-16 16:30–17:25）

**本轮前提修正（重要）**
- 之前 §3.13 的"在 Q2B 基线上改 FMT_SEL 会让 IMGO 坏"是**误判**：Q2B 单独（只 10 条）在 3264×1840 下本来就只写 992 字
  （`cases-cl-base.log`）。只有把前摄那 343 条"非指针/非控制差异"也克隆过来，IMGO 才整帧
  （`cases-cl-full.log`: buf 1876800/1876992, `dma_done=0x1`）。所以以前若干"位改动破坏 IMGO"的结论都要在
  cl-full 基线上重做。
- `pecm30-ispcap.c` 的日志 `FMT_SEL=0x%08x` 实际读的是 **0x04c（CTL_FMT2_SEL）**，不是 0x048（CTL_FMT_SEL）；
  以前日志里的 `FMT_SEL=0xfc000928` 是 FMT2_SEL。真正的 CTL_FMT_SEL 只能从 `ovr[...]` 回读或快照里看。

**1) 全套前摄静态差异克隆（`clone_lib_20261216.py` / `run_clone_20261216.py`）**
- 用两份 Android 快照（`camreg-stream.txt` 后摄 / `camreg-front-stream2.txt` 前摄，`## CAM 1a030000` 外层 0..0x7fff）
  自动求差：**470 条不同**（inner 视图另 456 条，未克隆）。分成：
  - SAFE 343 条（非 CTL/INT/CQ/TG/基址/指针）；
  - 排除 127 条：ctl 6（0x4/8/c/14/48/54）、int 1（0x110）、cq 20、tg 8、base 13（*_BASE_ADDR/*_FH）、
    addr 35（快照里的指针值）、gap5100 44（0x5100 段"随机值"寄存器）。
- `cl-full` = Q2B + SAFE 343（ovr 3677 字符；`ovr_list` 上限已放宽到 32768）在 3264×1840 下：
  `tg=0 dd=0x1 buf=1876800/1876992 AAO=0 AFO=0`（IMGO 整帧，**AAO 仍 0**）。
- 分段：`cl-low`(0..0xfff,159 条)→整帧；`cl-dip`(0x300..0xa00,78)→整帧；`cl-mid`(0x1000..0x4000,125)→TG_ERR；
  `cl-hi`(0x4000..,59)/`cl-stats`(0xa00..0xc00,52)→992 字（=这些段单独不足）。
- 在 cl-full 上把 127 条排除项**逐组**加回（`run_clone2/3_20261216.py`）：`44:2`(CTL_SEL2)、`54:120075`(CTL_MISC)、
  `8/0xc`(CTL_EN2/3 前摄值)、`110:bf385`(INT2_EN)、`c8/cc/d0/d8`、`90/a8`(TWIN)、TG 8 条、addr 8 条、gap5100 44 条
  → **全部 AAO=0**（多数整帧 dd=0x1）。CTL_EN 单 bit 扫描（cl-full 上 +bit4/21/22/23/25）均整帧、无 AAO；
  +bit19 → 992 字；CTL_EN 前摄整值 → 992 字（不再 TG_ERR，但 IMGO 坏）。
- cl-full 的 `dbg_modstat`：req 全 0、rdy `7ffdffff 3ff9ffff 7fffffff 0 003ffafe 000001ff 00000032`（与前摄正常完全相同）。
  `dbg_dmadbg` idx=5(AAO)：`checksum=0x00800000 lpix=0 data_cnt=0 smi_c1=0x07144380`（前摄正常是
  `0xc080adad lpix=0x1e0 data_cnt=0x6720 smi_c1=0x87144380`）。
  `aao_err=0xffff8280` —— 与前摄 **AFO**（未配置）的 `afo_err=0xffff8280` 同形 → 0x8280 更像是"DMA 已 arm 但从未有数据"的记号。

**2) CTL_FMT_SEL(0x48) 位/字段实验（本轮的硬信息）**
- 位定义：`bits[3:2]`=RRZO_FMT（0/1/2→8/10/12bpp）、`bits[8:4]`=IMGO_FMT（9/16=10bpp…，来自 vendor `MET_Event_GetBPP`）。
  后摄 `0x01481490`（bits 4,7,10,12,19,22,24）/ 前摄 `0x00081093`（bits 0,1,4,7,12,19）。
- **前摄 + bit10 = 复刻后摄的 AAO 失败签名**（`cases-rv3-f-b10.log`，AAO 0、dd=0x1、dmadbg idx5 同 0x00800000/lpix0）。
- 把 `bits[11:9]` 当 3-bit 字段扫：

| 值 | 前摄(0x00081090|f<<9) | 后摄(cl-full + f<<9) |
|---|---|---|
| 0 | AAO 83003（正常） | TG_ERR |
| 1 (bit9) | AAO 84469（正常） | TG_ERR |
| 2 (bit10，前/后摄快照值) | AAO 0，IMGO 整帧 | AAO 0，IMGO 整帧（原始） |
| 3,4,6 | AAO 0，IMGO 整帧 | AAO 0，IMGO 整帧 |

- 前摄清 bits[0:1]（`0x00081090`）仍正常（AAO 84403）→ bits0/1 与 AAO 无关。
- 结论：**bit10 一侧决定"AA 模块静默"**（前摄一加就静默）；但后摄清 bit10（值 0/1）会 TG_ERR —— 这一位是传感器/
  TG 相关的格式位（组），后摄不能单独清。也就是：后摄的唯一"非传感器相关"差异已经全克隆，剩下就是这组
  传感器相关控制位（CTL_EN 16/19/25、FMT_SEL bit10 等）——把任一前摄值单独搬过来都会破坏 TG/IMGO。
- **仍未解决**：后摄 AAO 不出数。下一步方向：
  1. 找 `CTL_FMT_SEL[11:9]`/CTL_EN bit16+19+25 的字段名（vendor 头/IDA 没有；只能靠语义对照：先查
     vendor `ISP_DumpDebugData` 里 AAO 的 `smi_c1 bit31`、`aao_err 0x8280` 的位含义）；
  2. 试"后摄 TG 参数 + 前摄格式位"的各种配对（本轮只单改 FMT/CTL，没同时改 TG 全组 + FMT + CTL 的一致组合；
     `cl2-ctlfmt-tg` 曾 TG_ERR，但那是在加 TG 组+前摄 CTL_EN/整 FMT 三条一起，需细拆）；
  3. 若能拿到 Android 完整后摄"3A 运行中"两次快照（相邻帧），可对动态位做差分排除。
- 新脚本：`work/ispcap-20261215/clone_lib_20261216.py`、`run_clone_20261216.py`、`run_clone2_20261216.py`、
  `run_clone3_20261216.py`、`run_fmt3_20261216.py`；新日志：`cases-cl-*.log`、`cases-cl2-*.log`、`cases-c3-*.log`、
  `cases-cf-*.log`、`cases-f3-*.log`、`cases-ff-*.log`、`cases-cl-full-dbg.log`。

### 3.15 M3 关键突破：后摄 AAO 首次出数（`d` 组 4 位修正）；前摄式 ISP 配置 + 后摄传感器 = AAO 75600+/131072（2026-12-16 17:50–18:15）

**结论：后摄 AA 统计 DMA（AAO）已经在硬件上出数了。** 在 §3.14 的 `cl-full`（Q2B + SAFE 343，3264×1840）基线上，
把 **CTL_EN(0x04) bit6+bit16 清 0、CTL_EN2(0x08) bit17 清 0、CTL_FMT_SEL(0x48) bit10 清 0** 这 4 位改对之后，
`dma_done=0x00000101`（IMGO+AAO），IMGO 整帧 1876800/1876992，**AAO stats 非零 75612/131072**；缺任何一组都回退（见下）。

**1) 起点：整组前摄 CTL/FMT 覆盖（c8-ctlfmt）**
- 在 `cl-full` 上同时设 `4:071effaf`（前摄可用 CTL_EN）+ `8:3a3dfd88`（前摄 CTL_EN2）+
  `c:11ebb05e`（前摄 CTL_EN3）+ `54:120075`（前摄 CTL_MISC）+ `48:00081093`（前摄 FMT_SEL）
  → **AAO 75612、dd=0x101、整帧**（`cases-c8-ctlfmt.log`；再加前摄 TG 8 条同样 AAO 75611）。
  注意 §3.14 的 `cl2-ctlfmt-tg` 之所以 TG_ERR，是因为那组用的是前摄*快照*的 CTL_EN `0x071effef`（bit6=1）；
  前摄可用的值是 bit6 清 0 后的 `0x071effaf`。
- leave-one-out（c10）：去掉 0xc(EN3) 或 0x54(MISC) 仍 AAO 75616/75618 → **EN3/MISC 不需要**；
  去掉 0x4 → TG_ERR；去掉 0x8 → TG_ERR+7520 字；去掉 0x48(FMT) → 992 字、dd=0。
  → **最小集合 = {CTL_EN, CTL_EN2, FMT_SEL} 三条**。

**2) 逐位收敛（以最小集合为底，逐条改回后摄原值）**

| 寄存器 | 前摄/可用值 | 后摄原值 | 结论 |
|---|---|---|---|
| CTL_EN | `0x071effaf`（或 `0x0516ffaf`/`0x051effaf` 都行） | `0x0517ffef` | **必须清 bit6(0x40) 和 bit16(0x10000)，两条都清**；单清 bit6 → TG_ERR（c13-b6clr），单清 bit16 → TG_ERR（c13-b16clr）；**不要求**前摄才有的 bit19/25（`0x0516ffaf` AAO 75630 ✓；`0x051effaf` 75624 ✓）|
| CTL_EN2 | `0x3a3dfd88` | `0x3a3ffd88` | **必须清 bit17(0x20000)**：保留 → TG_ERR（c11-en2-rear）|
| CTL_FMT_SEL | `0x00081093` 或 `0x01481090` | `0x01481490` | **必须清 bit10(0x400)**。带 bit10 的 `0x01481490`/`0x00081493` → AAO=0、dd=0x1（IMGO 仍整帧）；清掉即出数（c13-fmt-rear-b10clr：AAO 75603、dd=0x101）。后摄自己的 bits22/24 **可保留**，前摄的 bits0/1 也不需要（c11-fmt-nob01 → AAO 75603）|

- 小结（相对后摄取景的改法）：`4:0516ffaf` + `8:3a3dfd88` + `48:01481090`（其余仍是后摄快照）= 可用最小修改；
  即 **CTL_EN bit6/16、CTL_EN2 bit17、FMT_SEL bit10 这 4 位"传感器/TG 格式组"位必须取反**。
- 位语义线索：`libcam.isptuning.so` 里 `ISP_MGR_AE_STAT_CONFIG::apply` 明确做 `CTL_EN |= 0x20000`（bit17）——印证
  CTL_EN bit17 = AE/AWB 统计模块使能（§3.13 的 bit1/bit17 门控）。AWB_STAT/AF_STAT/PDO/FLK 的 apply 不碰 CTL_EN。
- 注意：在 `cl-full` 上把 FMT 换回后摄原值 `0x01481490`（bit10=1）时就是 `dd=0x1`、AAO=0 的"静默"签名——与前摄 +bit10 完全同形。

**3) 还不能直接把后摄原生配置打通**
- `Q2B`（后摄快照+10 条窗口修补，默认 2360×2992）上单独加这 4 位（`c16-all4`/`c16-fmt10`/…）→ 仍 2200630 字整帧但
  **`dma_done=0x00000000`、AAO=0**（该基线本来就带 DMA_ERR）。
- **不加 Q2B**（后摄自己的窗口）+ 4 位修正 → **TG_ERR**（`c17-combo`），和 §3.12 的"开 bit1 即 TG_ERR"一致
  → 4 位修正**不能替代** Q2B 的窗口修补。
- `cl-full+combo` 的代数=前摄的整份 ISP 配置（DIP 窗口/RRZ/统计块/窗口尺寸都是 3264×1840 前摄值）+ 后摄 TG/sensor。
  对 SAFE 343 做 leave-one-group-out（c15，组界 0x300/0xa00/0xc00/0x1000/0x4000）：
  - 去掉 p1(0..0x300)、p4(0xc00..0x1000) 仍 **AAO 75603**（不需要）；
  - 去掉 p2(0x300..0xa00 DIP 窗口) → 992 字、AAO=0（需要）；
  - 去掉 p5(0x1000..0x4000) → TG_ERR（需要）；
  - 去掉 p3(0xa00..0xc00 AE/AWB 统计块) → AAO 25201、dd=0x1（部分需要）；
  - 去掉 p6(0x4000+) → AAO 37801、dd=0x101（部分需要）。
  - 单组加（c14：low/mid/hi/stats/dip/lowdip/lowdipstats）都不出数 → 需要的是"整套几何一致"。
- **解读**：AAO 出数需要 ISP 的"几何（DIP 窗口/尺寸）+ AE/AWB 统计块 + 4 个格式控制位"彼此自洽；
  后摄快照那套（2360×2992 / 2:1）与开 AA 不兼容（TG_ERR），前摄那套 3264×1840 自洽且能出数。
  下一步方向：a) 把后摄的原生几何（或全宽 4608 / 2:1 2304）重新算一套一致的 DIP 窗口/RRZ/统计块（不是逐位抄前摄），
  或在 3264×1840 下确认图像几何正确性（cl-full 的 IMGO 画面是否被裁/缩放需验）；b) 搞清 CTL_EN bit6/16、EN2 bit17、FMT bit10
  对应的字段名（暂记为"传感器/TG 格式组"）；c) 把 AAO 送进 3A（AE/AWB 闭环原型）。
- 证据/脚本：`work/ispcap-20261215/run_c8_20261216.py` … `run_c17_20261216.py`，日志 `cases-c8-*` `cases-c9-*`
  `cases-c10-*` `cases-c11-*` `cases-c12-*` `cases-c13-*` `cases-c14-*` `cases-c15-*` `cases-c16-*` `cases-c17-*`。

**4) 补充（2026-12-16 18:20）**
- 复现并抓了 AAO buffer：`stats-rear-c18.aao`（`stats_dump=` 参数），非零 75603/131072、最大行 89、
  960 字/行 × 90 行 (= 前摄 AA 窗口 120 记录×8 字)，与前摄 `stats-frontstats.aao` 结构完全同形
  （前摄非零 83920）。→ AAO 记录结构真实有效，可供 3A 解析。
- 输出几何由 SAFE 里的 DIP 窗口决定，`img_w` 只改变缓冲区分配：`SAFE+combo` 配 `img_w=2360/4608/2300` 都仍写
  1876800 字（3264×1840）、AAO 75603、`dd=0x100`（IMGO done 位不置、dma_err=2，因为请求 xsize 大于窗口输出）→ 见 `cases-c19-*`。

### 3.16 M3 续：AAO 出图配置收敛到 10 条寄存器（相对 Q2B+combo）；IMGO/AAO 数据确认有效（2026-12-16 18:20–19:05）

**1) 图像/统计本身有效**
- `cl-full+combo` 用 `dump_path=` 抓了 IMGO：`out/pecm30-ispcap-20261215/imgo_c20.raw`（3264×1840，stride 4080），
  解出来是连续、带暗角梯度的真实画面（mean 71.4 / std 2.75，p1..p99 66..77），不是噪声/错位（`imgo_c20.png`）。
- AAO buffer `stats-rear-c18.aao` 结构见 §3.15 补充。
- `dbg_modstat`：`SAFE+combo` 的 rdy 位有被消费的痕迹（`7ffdffff 3ff9ffff … 003ffafe`），Q2B+combo / Q2B 则为 `7fffffff 3fffffff … 003fffff`
  且 req 全 0（Q2B 基线 req group0=1）。见 `cases-c21-*`。

**2) 6 组 SAFE 的 63 个子集穷举（底 = Q2B+combo，3264×1840）**
- 组：p1=0x0..0x300、p2=0x300..0xa00、p3=0xa00..0xc00、p4=0xc00..0x1000、p5=0x1000..0x4000、p6=0x4000..0x8000。
- 结果（`run_c22_20261216.py`，63 次）：**最小可用组集 = p2+p3+p5+p6（p1、p4 不需要）→ AAO 75603、dd=0x101**；
  部分组合只出部分统计：p2+p5→25201(dd=0x1)；p2+p3+p5→37800(dd=0x101)；p2+p4+p5→25201；p2+p3+p5+p6→75603。
  单组全部失败（p2/p1p2/p2p3/p2p4/p2p6 → TG_ERR 10592 字；其余 992 字）。

**3) ddmin：把 4 组（314 条）压到 10 条（相对 Q2B+combo 底）**
`run_c23_20261216.py`（357 次运行，结果 `c23-minimal-set.json`）：
```
384:cbf0000, 540:cbf0000, 740:1f0118, 7c0:1f0110, a08:14001a, a0c:14001b,
a10:5a0078, 27c0:1f0110, 2bc4:84f0000, 44ac:eff
```
- 10 条即可 **AAO 75573 非零、1876800 字整帧**（`cases-c23-t357.log`）。
- 注意：这个最小集下 `dma_done=0x00000001`（只 IMGO done，缺 AAO done 位 0x100）、`aao_err=0xffff80a0`；
  带完整 p2p3p5p6 时是 `dd=0x101`、`aao_err=0xffff0000`。→ ddmin 为了"AAO≥75000"把某条只影响收尾/错误位的寄存器也砍掉了，
  后续要补跑"dd=0x101 版本"的最小集（把判据改成 dd==0x101）。
- 这 10 条的含义（初判）：`384/540`=DIP 画面宽（前摄 0xcbf=3263）；`740/7c0/27c0`=MRG 控制位（0x1f…）；
  `a08/a0c/a10`=AE/AWB 统计块网格（`a10=(90,120)` 前摄 120×90）；`2bc4`=某 CRP（前摄 0x84f）；
  `44ac`=AAO_XSIZE（前摄 0xeff→960 字/行）。→ 要后摄原生几何跑通，就是把这 10 条里的几何类换成"后摄尺寸自洽"的值。
- 证据：`run_c22_20261216.py`、`run_c23_20261216.py`、`c23-minimal-set.json`、`cases-c22-*`、`cases-c23-t*.log`、
  `out/pecm30-ispcap-20261215/imgo_c20.raw|png`。

### 3.17 M3 续：dd=0x101 严格 ddmin → 11 条最小集（新增 0xb88）；当前配置几何实测 = 左上角 1:1 裁切（2026-12-16 19:00–19:40）

**1) 严格判据重跑 ddmin（判据 = AAO≥75000 且 dma_done==0x101）**
- `run_c24_20261216.py`（从 SAFE 组 p2+p3+p5+p6 的 314 条起，467 次运行，`c24-ddmin.log`）→ **11 条**
  （`c24-minset-dd101.json`）：`384:cbf0000,540:cbf0000,740:1f0118,7c0:1f0110,a08:14001a,a0c:14001b,a10:5a0078,b88:39702ca,27c0:1f0110,2bc4:84f0000,44ac:eff`
  = §3.16 的 10 条 + **0xb88**（前摄值 0x039702ca / 后摄快照 0x055f0210）。
- 0xb88 的作用（c24 多次复现）：缺它时 AAO 只写 **37800**（半格，`aao_err=0xffff80a0`），带它 → **AAO 75600**
  （90 行 × 840 非零字/行满格，`aao_err=0xffff0000`）。它位于 AE/AWB 统计块末尾
  （`ISP_MGR_AE_STAT_CONFIG::configReg` 是 memcpy **0x188 字节** → 块 = 0xa04..0xb88；邻居 0xb60..0xb7c 也是 (x,y) 窗口值）。
- 复核（`run_c25_20261216.py`，`c25-min11`）：11 条 + COMBO（`4:0516ffaf,8:3a3dfd88,48:01481090`）+ base=Q2B
  → **AAO 75600、dd=0x101、IMGO 1876800 字整帧**；抓 `stats-rear-c25.aao`（90 行×840 字/行，与前摄同形）与
  `out/pecm30-ispcap-20261215/imgo_c25.raw`。
- 注：dd 的 AAO done 位在附近取值上有时会抖（同一 10 条集在 c23 为 dd=0x1、c24 run467 为 0x101），
  但 "AAO 75600 满格" 只在带 0xb88 时出现，判据以 AAO 计数为主。

**2) 当前工作配置的几何实测：左上角 1:1 裁切（不是缩放、不是居中）**
- 开闪光灯（`/sys/class/leds/white:flash/brightness=8`）同一场景先后抓 CAMSV 全幅 4608×2992
  （`out/pecm30-camcap-20261215/camcap_geo3.raw`）和当前 11 条配置的 IMGO 3264×1840
  （`out/pecm30-ispcap-20261215/imgo_geo3.raw`）。
- 32×32 块均值相关搜索（1:1 窗口）：**IMGO ≈ CAMSV 从 (0,0) 起的 3264×1840 窗口**（1.000；错位 64px 已 0.999）。
  → 当前"前摄 3264×1840 几何 + 后摄 sensor"配置的取景 = 传感器全幅**左上角裁切**（暗场下无法分辨，开灯后才量出来）。
- 试把后摄快照非零、前摄为 0 的三个候选窗口寄存器加进配置：`1698:46c0000`、`168c:ac00870`、`1690:8b60`
  → IMGO 内容/裁切不变（`c29-*`），不是它们。（几何类待查候选还有 `1688:0bb00938`(h,w)=(2992,2360)、`5d8:8700000`、
  `1390/1394`、`2c04/2c08` 等。）

**3) 下一步**
- 打开/居中取景：找 DIP/CRP 的窗口起点（或全宽 4608 的一致配置）；仅改 x/y 起点即可居中（3264×1840 在 4608×2992 上 x0=672,y0=576）。
- 3A：AAO 已有 120×90 网格（结构同前摄），可送 AE/AWB。
- 主线化：V4L2 media graph + 驱动（当前仍是诊断模块 + 寄存器回放）。
- 证据：`run_c24_20261216.py`、`c24-ddmin.log`、`c24-minset-dd101.json`、`run_c25_20261216.py`、`cases-c25-min11.log`、
  `stats-rear-c25.aao`、`run_c26/c27/c28/c29`（对齐/几何）与 `out/.../camcap_geo3.raw`、`imgo_geo3.raw`、`c29-*.raw`。

### 3.18 M3 续：取景窗口定位 —— SEP x 起点 + TG 行起点，居中 3264×1840 成功（2026-12-16 19:00–19:45）

**0) 先把"当前配置到底输出了什么"量清楚**
- 当前配置（base=后摄快照 + Q2B 10 条 + COMBO 4 位 + MIN 11 条，`img_w=3264 img_h=1840`）的 IMGO
  = 传感器全幅 **左上角 (0,0)** 起 3264×1840（1:1）。开闪光灯 + CAMSV 全幅对照（`camcap_geo3.raw` / `imgo_geo3.raw`）测得。
- 追加：`img_h=2992`（write_ysize）→ **整帧 3264×2992 全写出**（`c32-fullh`，3051840/3052544 字）。
  → 平时只出 1840 行不是 ISP 裁切，而是 IMGO ysize 截断；ISP 输出其实是 3264×2992。
- 后摄快照下 3000 行级别的"像素预算"在这些实验里没有复现（3264×2992 全量写出）。

**1) 有效寄存器（`run_framing_20261216.py`，c30–c36）**

| 寄存器 | 名字（twin dump 命名） | 改法 | 结果 |
|---|---|---|---|
| `0x384` | SEP_R1A_SEP_CROP | `0xf5f02a0` = (x_end 3935<<16) \| x_start 672 | **x 起点=672，宽仍 3264**；干净（dd=0x101、imgo_err=0xffff0000、AAO 77190）|
| `0x1f0c` | TG_GRAB_LIN | `0x09700240` = ((576+1840)<<16) \| 576 | **y 起点=576**（行 576..2415）；但 **dd=0**、imgo_err=0xffff80a0、aao_err=0xffff82a0（数据完整 1876800 字、AAO 72330）|
| 两者 | — | 384:f5f02a0 + 1f0c:9700240 | **IMGO == CAMSV[576:2416, 672:3936]**（corr 0.9995，`c33-txy.raw`）|

- 无效/破坏（都测过，见 c31）：`540/544`(CRP_R5A)、`1740/1744`(CRP_R8A)、`2640/2644`(CRP_R6A)、`2680/2684`(CRP_R7A)、`2744`(MRG_R3A_MRG_CROP)、`2bc4`(MRG_R13A)
  → 位置不变（R5A/R6A 还会把 AAO 弄没；MRG_R3A 直接把 IMGO 打回 992 字）；`0x1d88 SEP_R2A_VSIZE` 等没试出 y 位移。
- 全宽 4608：`384:11ff0000` + `img_w=4608 img_h=2992` → **TG_ERR**（dd=0x100，只写 2208096 字）→ 1:1 全宽不可直接要，
  需要缩放（RRZ）或先修 TG 约束。

**2) 语义小结**
- `SEP_R1A_SEP_CROP` = `(x_end << 16) | x_start`（高=end，低=start；前摄快照是 end=3263/start=0）。
- `TG_GRAB_PXL`(0x1f08) / `TG_GRAB_LIN`(0x1f0c) = `((start+size)<<16) | start`；前者改宽/横向、后者改行/纵向。
  两者都是 TG 输入级裁剪；改 `TG_GRAB_LIN` 会带 0x80a0 类错误位并使 `dma_done` 掉到 0（IMGO/AAO done 位都不置），
  但图像和 AAO 数据是完整的。
- 偏好的居中配置（暂代）：`11 条 + COMBO + 384:f5f02a0 + 1f0c:9700240`（x 干净、y 有 error 位）。
  等价的纯 x 居中：只加 `384:f5f02a0`（无 error 位）。

**3) 剩余**
- 让 y 方向也能"干净"（不引入 error 位）——疑为下游 SEP/RRZ 的 size 仍按 2992 记（试过 388:730 无效）；
  或改用 RRZ 做全幅缩放（4608→3264x1840 的居中裁剪/缩放）。
- 3A（AE/AWB）闭环、主线 V4L2。
- 证据：`run_framing_20261216.py`、`cases-c30..c36-*.log`、`out/pecm30-ispcap-20261215/{c30-center-all,c31-*,c32-fullh,c33-ty,c33-txy,c34-*,c35-*,c36-fullw}.raw`、
  `out/pecm30-camcap-20261215/camcap_geo3.raw`、`imgo_geo3.raw`。

### 3.19 M3 续：y 方向也做干净 —— TG 多给几行 + MRG vsize 跟随（居中 3264×1840，dd=0x101）（2026-12-16 19:50–20:05）

接 §3.18：`384:f5f02a0`（SEP x 居中）干净；`1f0c:9700240`（TG_GRAB_LIN y 居中）会留 `imgo_err=0xffff80a0`、`dd=0`。

**1) 先查是谁在报错**：把还没跟上的"高度"类寄存器改成新输入高度（1840）——
`0x388 SEP_R1A_SEP_VSIZE`、`0x2748 MRG_R3A_VSIZE`、`0x2ac8 MRG_R12A_VSIZE`（这些在快照里是 2992=0xbb0）。
- `c37-vs-mrg`（只 2748/2ac8=0x730）与 `c37-vs-all` 同结果：**`imgo_err` 回到 0xffff0000，dd=0x1**（有 IMGO done、缺 AAO done）。
- 但 AAO 最后一格行被截：`stats-rear-c38.aao` 第 89 行只写了 **116/120** 条（nz 75572，末行 812/840 字）→ 缺 `aao_err=0xffff82a0` 未清、AAO done 位不置。
- 原因：TG 输入只有 1840 行时，AA 统计（90 块×20 行=1800 行 + 流水线延迟）最后一行来不及算完。

**2) 解法：TG 高度放宽到 H_tg=1860，同时 MRG vsize 跟着 1860**
（`c39-h1860`：`1f0c:9840240`（576..2435）+ `2748:744,2ac8:744`）
→ **dd=0x101、AAO 75601（满 90×120，末行 840）、imgo_err/aao_err=0xffff0000**。
- `1880` 也行（`c39-h1880`）。h=1844 已能过（`c40-h1844`）；就取 1860。
- 只要 TG 高度改了，`0x2748/0x2ac8` 必须同步（1860）；`0x388` 不用改（`c40-mrgonly` 同结果）。
- 若 vsize 仍 1840 而 TG=1860（`c39-h1860-vs730`）→ 又回到 dd=0x1、AAO 75572（末行被截）。

**3) 最终"居中且干净"的配置**（相对 base = 后摄快照 + Q2B 10 条 + COMBO 4 位 + c24 的 11 条最小集）
```
384:f5f02a0, 1f0c:9840240, 2748:744, 2ac8:744
```
`img_w=3264 img_h=1840` → IMGO == CAMSV[576:2416, 672:3936]（corr **0.9995**，`c40-final.raw`），
`dd=0x101`、`aao_err=0xffff0000`、`imgo_err=0xffff0000`、AAO 满格。

**4) 语义补充**
- `TG_GRAB_LIN` 决定喂给 ISP 的行窗口；ISP 内若干模块的 VSIZE（MRG_R3A/R12A 等）要跟着同一个高度（含"多给几行"的余量），
  否则结束时丢最后一块统计。
- 不再需要 TG 拼宽（x 用 SEP 足够）；见 §3.18 表格。
- 证据：`run_framing2_20261216.py`、`cases-c37..c40-*.log`、`stats-rear-c38.aao`/`stats-rear-c39.aao`、`out/pecm30-ispcap-20261215/c40-final.raw`。

### 3.20 M3 续：AAO 记录格式初探（AE 闭环前置）（2026-12-16 20:20）

用 §3.19 的居中配置（`stats-rear-c39.aao`，90×120 记录 × 32 B）与 `c40-final.raw`
（IMGOW 3264×1840）对照，先量出记录布局（`aao_decode_probe.py`）：

**1) 记录 / 网格**
- 一块记录 = 32 B = **16 个 u16**（= 8 个 u32），不是 4 个 u32。
- 块网格 = **120 列 × 90 行**，覆盖的就是 IMGO 这一帧（3264×1840）；块尺寸 ≈ 27.2 × 20.44 px。
- **块序相对图像扫描是 180° 翻转**（行、列都要反）：
  `r(字段8, 块均值)`：as-is -0.58 / flipx 0.71 / flipy -0.32 / **flipxy 0.977**。

**2) 逐字段与 IMGO 块均值（flipxy 之后）**

| u16 序号 | 均值 | r | 读法 |
|---|---|---|---|
| 0/2/4 | 7.8 / 28.6 / 15.7 | **0.973–0.977** | 逐块亮度（另一种刻度，≈ 6/8/10 的 1/250） |
| 1/3/5 | 7853 / 8320 / 8273 | 0.75 / 0.03 / 0.54 | **打包高位字节**（0x2080 家族），不是独立统计 |
| 6/8/10 | 1980 / 7302 / 3991 | **0.977 / 0.977 / 0.973** | 逐块亮度/通道和，≈ sum/64 量级，单调线性 |
| 11 | 31192 | **-0.889** | 亮度反向：疑为"指数/饱和"域（越暗越大） |
| 12 | 24.5 | 0.977 | 同亮度刻度（≈ 6/8/10 的 1/80） |
| 13 | 1.6 | 0.843 | 小计数 |
| 7/9/14/15 | 0 | — | 未用 |

→ **不改任何寄存器**，Linux 侧就能从 AAO 拿到 120×90 逐块亮度（相对量）；
AE 闭环可以先用 u16[8]（或 6/10 组合）当亮度反馈。

**3) 厂商解包代码（IDA，`libcam.hal3a.v3.platform.so`）**
- `aaoSeparation12` (0x86eb4) / `aaoSeparation14` (0x87be0)：把原始 AAO 缓冲拆成 `AAO_BUF_T`；
  AE 的 `AE_STAT_MAIN_OUT` 里是 **4 个 120×90 的 u16 数组**（r / g / b / +1，各 21600 B，偏移 0/21608/43208/64808）。
- 原始记录是**压缩**格式：`值 = (8 位高位字节 << 8) | (nibble << 4)`（12 bit 版；高位字节 bit3 置位时 +0xff0 饱和修正），
  nibble 单独存在一个字里（每字 8 个 nibble）。14 bit 版类似。
- AE 库侧：`NS3Av3::AeMgr::getAAOSize`、`StatBitTrueVerify`、`setAEStatPtr`。

**4) 证据**
`work/ispcap-20261215/aao_decode_probe.py`、`stats-rear-c39.aao`、`out/pecm30-ispcap-20261215/c40-final.raw`、
`work/ispcap-20261215/aaoSeparation12.c`（反编译文本）。

**5) 下一步**
- AE 闭环原型：AAO 亮度（u16[8] 或 sum6+8+10）→ 调 sensor 曝光/增益 → 重抓一帧看亮度收敛。
- 若要 AWB 通道语义，照 `aaoSeparation12` 实现解包。

### 3.21 M3 续：AE 原型打通 —— 开环曝光/增益标定、闭环两步收敛、闪光灯阶跃重收敛（2026-12-16 20:30）

**0) 一项模块修正（必需）**：`s_shutter` 原来把 VTS 写成 `shutter+16`；一旦 shutter < 贴图高度 2992 行
  `vts` 小于帧高 → 抓不到帧（dd=0、buf 0）。改成 `vts = max(shutter+16, 3920)`（表默认 VTS 0x0f50）后
  任意 shutter 都可用。改 `out/pecm30-ispcap-20261215/pecm30-ispcap.c`（备份 `.bak-20261216-aevt`），
  用 `linux/out/second` 重编（`make -C linux O=$PWD/linux/out/second M=$PWD/out/pecm30-ispcap-20261215 ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- modules`）。

**1) 标定量**：AAO 90×120 块 `u16[8]`（flipxy 后）的中位数，记 med8。
  配置 = 居中那套（c24 11 条 + COMBO + `384/1f0c/2748/2ac8`），`img_w=3264 img_h=1840`。
  默认 gain=0x100（=1x；ov16a10 的 `gain2reg`: 1x=0x100, 15x=0xf00）。

**2) 开环（`run_ae_sweep_20261216.py`）**
  - 快门扫描（gain 1x）：`shutter: 64 128 256 512 1024 2048 3912 6000 8000 12000`
    → `med8: 341 633 1293 2740 5626 10984 ~20k 26611 31110 35951`。
    **64..2048 严格线性**（每翻倍≈2.05x）；>4000 起压缩（10-bit 像素/统计饱和）。
  - 增益扫描（shutter 256 固定）：`1x 1257 → 2x 2704 → 4x 5372 → 8x 10952 → 15x 19468`
    （每 ×2 步进≈2.0x，15x 略压缩）。**注意 <0x100 的 gain 无效**（写 0x40/0x80 是未定义值，别用）。

**3) 闭环（`run_ae_loop_20261216.py`，目标 med8=6000）**
  - 从 (shutter 2048, 1x) 起：med8=10763 → 线性模型 `E *= 6000/med8` 得 shutter=1142 →
    med8=6023（ratio 1.004）→ **2 次迭代收敛**。
  - 步长公式：`E=shutter*(gain/0x100)`；`E<=3912` 用 shutter，否则 shutter=3912 + 提 gain。
  - 目前是"每次 insmod 一帧（~3 s/步）+ 用户态算"的**慢环**；正式驱动里应做成模块内连续帧快环。

**4) 亮度阶跃（用白色闪光灯 `white:flash`，brightness=8，很靠近镜头）**
  - 灯开：1142/1x → med8 6759（+12.7%）→ 1 步降到 1014 → 5942 收敛。
  - 灯关：从 1142/2x（11870）→ 1 步回到 1154/1x → 6094 收敛。
  - （灯开只 +10~13%，说明夹持距离下灯贡献有限；但它足够检验环形响应。）

**5) 结论**：AAO 逐块亮度 → 曝光/增益 的闭环在硬件上已经跑通（开环线性、闭环收敛、阶跃重收敛）。
  下一步：做成正式驱动内的连续帧 AE（或行/帧数跟着 VTS），以及 AWB（需按 §3.20 的 `aaoSeparation12` 解通道）。

**6) 证据**：`work/ispcap-20261215/run_ae_sweep_20261216.py`、`run_ae_loop_20261216.py`、`ae_sweep_table.py`、
  `stats-ae-*.aao`、`cases-ae*.log`。

### 3.22 M3 续：AE 连续帧闭环（模块内实现）—— DMA-done 帧同步 + 收敛（2026-12-16 20:45）

**1) 模块改动**（`out/pecm30-ispcap-20261215/pecm30-ispcap.c`，备份 `.bak-20261216-aecont` / `.bak-20261216-aesync-before`）
- 新参数：`ae_frames=N`（0=关）、`ae_target=6000`、`ae_waits=3`、`ae_tol_pct=2`；
  起始曝光仍用 `s_shutter`/`s_gain`（缺省 3912 / 0x100）。
- monitor 结束（流仍在跑）后，模块内循环：
  1. k>0 时先等 `ae_waits` 个 DMA-done 事件：`ISP_CTL_RAW_INT2_STATUS`(0x114) 是**读清**的，
     `(v & 0x101)==0x101` 即一帧 IMGO+AAO 写完（1 ms 轮询，超时 200 ms）。
  2. 读 AAO 90×120，取每记录 u16[8]（记录 word4 低 16 位）的中位数 → `lum`（内核里 `sort()`）。
  3. 偏差 > `ae_tol_pct`% 就线性更新：`E = shutter*gain; ne = E*target/lum`；
     `ne<=3912*0x100` → 用快门，否则 shutter=3912 + 提 gain（gain∈[0x100,0xf00]，shutter∈[64,12000]）。
  4. 写 0x380e/f（`vts=max(sh+16,3920)`）、0x3500..02、0x3508/09。
  5. 每帧 `pr_info("pecm30-ispcap: AE it=…")`；收敛打 "AE converged at it=N"。

**2) 关键：帧同步**
- 只按时间去读 AAO 会读到**半帧**（DMA 写到一半，块里新旧混着）→ 会出现“改了曝光但读数不变/怪值”。
- 用 RAW_INT2 的 DMA-done 做帧边界后，读数才是整帧。实测改曝光 → 新曝光帧落地要 ~2–3 个 frame-done
  （相位不定，实测 33–90 ms），默认 `ae_waits=3`；2 个偶尔还会读到旧帧。

**3) 收敛实测**（`ae_target=6000`，gain 1x）
| 起始 shutter | it0 lum | 后续 | 收敛 |
|---|---|---|---|
| 2048 | 10855 | →1132→6013 | 1 步 |
| 64 | 334 | →1148→6044 | 1 步 |
| 12000 | 35890 | →2006→10487→1146→6052 | 2 步 |
| 闪光灯开（从 1148） | 6670 | →1032→6024 | 1 步 |
| 闪光灯关（从 1000） | 5274 | →1136→5985 | 1 步 |

- 注：从 12000（VTS 12016）切回 3920 的第一帧是"过渡帧"（lum 10487 ≠ 6000），再一步到位。

**4) 证据**：`cases-aew3-*.log`、`cases-aecont-*.log`、`cases-aewait*.log`。

**5) 仍缺**：这是诊断模块里的环（insmod 一次跑 N 次迭代，~30–100 ms/步），还不是正式驱动；
  没有 AE 收敛/防抖/防闪烁（flicker）、没有 AWB。

### 3.23 M3 续：AWB 调研 + 模块内 AWB 原型 —— AAO 通道语义、WB 对 IMGO/AAO 不可见、RRZO 是 post-WB（2026-12-16 21:00）

**1) AAO 通道语义（用同一次 run 的 IMGO 逐块回归；后摄 BGGR）**
- 用 `awbmap`（`awb_channel_map_20261216.py`，IMGO `awbmap.raw` + `stats-awbmap.aao`，s_shutter=1024 s_gain=0x100）：
  网格 120 列×90 行，**as-is 方向**（不翻转）即高相关（R/B/G 0.97+）；**§3.20 的“flipxy”是跨帧对比的误判，作废**。
- 每块 32 B = 16 u16 的有效字段：
  | u16 序号 | 含义 | 与 IMGO 相位（−64）相关 | 斜率 |
  |---|---|---|---|
  | 0 | **R** | 0.974（p11） | 3.16 |
  | 4 | **B** | 0.986（p00） | 3.47 |
  | 2 / 12 | **两个 G 相** | 0.986+（p01/p10） | 3.3–3.4 |
  - 线性编码 `field ≈ 3.4 × (raw − 64)`（AAO 已减黑电平，不含 OBC）；u16[1]/[3]/[5] 是 0x2080 家族常量，其余字段语义未定。
  - **AWB 取 R=u16[0]，G=(u16[2]+u16[12])/2，B=u16[4]**（逐块求和再算比例）。

**2) WB 寄存器（isptuning）与“WB 对谁可见”的负结果**
- `ISP_MGR_WB::apply_P1`（0xbb8bc）：`CTL_EN(0x04)` bit7 = WB 使能；`0x600 = (G<<16)|B`、`0x604 = (R<<16)|G`，
  均为 Q9（0x200 = 1x）。快照校验：0x600=0x02000376（G=1.0，B=1.73），0x604=0x04330200（R=2.10，G=1.0）。
  FRZ 有同值副本（0x16b4/0x16b8），是否也要同步写未验。
- **负结果（`run_wb_path_probe_20261216.py`，标准 c24+COMBO+FRAMING）**：`wbpath-base` / `wboff`（CTL_EN bit7=0）/
  `obcoff`（bit3=0）/ `r2`（`604:06330200`）四组 **IMGO mean 114.40/114.42/114.43/114.47，四相均值一致，
  AAO 86246/86224/86400/86240** → **IMGO(pure raw) 和 AAO 都在 WB 之前取样**（AWB 统计本来就要 pre-WB，正常）。
  即：要验证硬件 WB 只有找 post-WB 的输出口。

**3) RRZO 打通 + 它是 post-WB（正结果）**
- 标准 c24 配置下开 RRZO：`dma_en_extra=4` 单独开不出数（EXTRA=0）；把 RRZ 几何改前摄值（3264×1840→2128×1200）时
  **只改 0x1104(IN_IMG) 或 0x1108(OUT_IMG) 就 TG_ERR**（0x1100/110c/1110/1134/1138/490x 单改无害）→ c24 下暂时没有 RRZO。
- **SAFE 配置**（前摄整份 ISP 几何）+ COMBO 下 RRZ 自洽：`dma_en_extra=4` → `dma_done=0x105`(IMGO|AAO|RRZO)、
  `rrzo_err=0xffff0000`，写 4,800,000 B = **stride 4000 × 1200 行**。
- FBC：RRZO 的 FBC_EN（0x0e08 bit15=1）会把输出变成高熵压缩流；**`e08:0` 关掉后可解码**（`e08:8000` 只清 FBC_EN 反而 DMA 不出数）。
- RRZO 像素格式：**10-bit packed，4 像素/5 字节**；每行只有前 2660 B（2128×5/4）是数据，其余是 stride 填充
  （0x490c=0xf97、0x4910=0x4af、0x4914=0xfa0）。解码 1200×2128 后相邻行/列相关 0.76/0.78。
- **RRZO 是 post-WB**：改 WB 寄存器会改变 RRZO 相位（四相均值 [y0x0,y0x1,y1x0,y1x1]，行0=BG 组、行1=GR 组）：
  - `rrzo-wb-base`（前摄默认 WB）[325.8, 325.9, 312.2, 312.4]
  - `rrzo-wb-off`（CTL_EN bit7=0）[298.8, 298.6, 265.8, 265.8]
  - `rrzo-wb-r2`（0x604 R 0x47a→0x833）行1 +9%（312→341）
  - `rrzo-wb-b2`（0x600 B 0x2ed→0x600）行0 +12%（326→365）
  - 注：RRZ 是 1.53× 非整数缩放，相位会被插值混合，数字只看方向。

**4) 模块内 AWB 原型（灰度世界，开环）**
- 新参数：`awb_frames=N`（0=关）、`awb_waits=3`、`awb_dark_min=8`、`awb_sat_max=3000`、`awb_min_g=60`。
- 每轮（`aao_rgb_sums` + 循环，位于 AE 循环之后）：AAO 10800 块取 R/G/B；跳过 G<dark_min、任一通道>sat_max、R/B=0 的块；
  `gR = G/R*512`、`gB = G/B*512`（clamp [0x100,0x800]），写 `0x600=(0x200<<16)|gB`、`0x604=(gR<<16)|0x200`（outer+inner）；
  然后等 `awb_waits` 个 DMA-done 帧。**AAO 是 pre-WB，所以 AWB 是开环**：同一份统计直接得增益，不用迭代收敛。
- 实测（SAFE + RRZO，s_shutter=1024 s_gain=0x800）：R=182 G=444 B=379 → **gR=0x4de gB=0x258**；
  写后 RRZO 四相 [307.8, 308.0, 318.7, 318.4]（差 3.5%）；WB=1x 时 [296.4, 296.6, 263.8, 263.5]（12%）；
  前摄默认 WB [325.8, 325.9, 312.2, 312.4]（4%）→ 平衡。`awb_frames=2` 第二轮同值（幂等）。
- 太暗保护：AE 收敛到 med8=6000 时 AAO mean G≈31（<min 60）→ 跳过更新（否则 R≈2.4 raw count 量化太大，gR 会偏到 0x709）。
- AE+AWB 同跑（`ae_frames=3 awb_frames=1`）已实测可运行（标准 c24 配置）。

**5) 模块改动（`out/pecm30-ispcap-20261215/pecm30-ispcap.c`，备份 `.bak-20261216-1958` / `.bak-20261216-awb1`）**
- `extra_buf` 4 MiB→8 MiB；`stats_dump` 时把 extra 写 `<stats_dump>.extra`（原来只打印前 8 字）。
- 新增 `aao_rgb_sums()` 与 AWB 循环。

**6) 未完成 / 下一步**
- AWB 原型只是诊断模块里的开环灰度世界（无白点/色温估计、无 CCM/偏好）；正式驱动待做。
- c24 标准配置下 RRZO 不可用（RRZ 几何与当前裁剪不匹配）——以后做 RRZO/正式驱动时再理顺。
- FRZ_WB 副本（0x16b4/0x16b8）是否需同步写未验；多色温/闪光灯下 AWB 响应未验。

**7) 证据**
`work/ispcap-20261215/run_rrz_probe_20261216.py`、`run_wb_path_probe_20261216.py`、`awb_channel_map_20261216.py`、`rrz_decode_20261216.py`（RRZO 10-bit packed 解码）、
`cases-rrzo-*.log`、`cases-awb-*.log`、`cases-rrz1-*.log`、`rrz-dmaonly.extra`、`rrzo-*.extra`、`awb-*.extra`。

### 3.24 M3 收尾：AE 收敛帧 + AAO 增益 → 用户态软 ISP 出 PNG 样张（2026-12-16 21:10）

- 一帧完整链路验证：标准 c24 配置 `ae_frames=4 ae_target=6000`（2048/1x→1150/1x 收敛），
  `dump_path` 存 IMGO（3264×1840）、`stats_dump` 存 AAO（`photo1.raw` / `stats-photo1.aao`）。
- `work/ispcap-20261215/sw_isp_photo_20261216.py`：unpack10 → 减黑电平(64) → AAO 通道均值算白平衡增益 →
  2×2 半分辨率分通道（B=raw[0::2,0::2], G=avg(raw[0::2,1::2],raw[1::2,0::2]), R=raw[1::2,1::2]）→ gamma(1/2.2) → PNG。
  出图 `photo1.png`（1632×920）：能清楚看到笔记本键盘/屏幕等，画面正常（`photo1_truewb.png` 是用 IMGO 相位真值增益的对照）。
- 白平衡数值：AAO 算出 gR=2.709、gB=1.391（阈值 G>60，n=858 块）；同一帧 IMGO 相位真值 G/R=2.416、G/B=1.208。
  → 暗帧下 AAO 估的 R 偏高 ~12%（R 的 raw−64 只有 ~3.5，量化误差大）——正式 AWB 需要“够亮才算/多帧平滑”，
  这也印证了 §3.23 的 `awb_min_g` 保护。B 的比例比较准（1.39 vs 1.21，约 +15%）。
- 证据：`photo1.raw`、`stats-photo1.aao`、`photo1.png`、`photo1_truewb.png`、`sw_isp_photo_20261216.py`、`cases-photo1.log`。

### 3.25 M3 续：RRZO 最小覆盖集（SAFE 343 → 16 条 + `0xb88` = 17，另需 COMBO；不再需要 `e08:0`）(2026-12-16 21:30)

**1) 两级最小化**（判据：`insmod rc=0`、`tg_err=0`、`dma_done & 0x4`(RRZO)、`EXTRA` nonzero > 500000、AAO > 70000；
每步 `base=True`(Q2B) + `COMBO`(=`4:0516ffaf,8:3a3dfd88,48:01481090`) + `e08:0` + `dma_en_extra=4`，`img_w=3264 img_h=1840 s_shutter=1024 s_gain=0x800`）
- 起点：`SAFE`(343) 整套前摄派生覆盖（§3.15）→ RRZO 出数 `dd=0x105`。
- Stage1（按地址带 16 组贪心，`run_rrzo_ddmin_20261216.py`）：343 → **223**（`rrzo-ddmin-stage1b.json`；砍掉 band 0,4,6,7,8,11,12,14）。
- Stage2（经典 ddmin，342 次 run ≈2.5 s/次，`run_rrzo_ddmin2_20261216.py`）：223 → **16**（`rrzo-min-set-20261216.json`）：

| off | 名称 | 后摄原值 → 覆盖值 |
|---|---|---|
| 0x0384 | SEP_R1A_SEP_CROP | 0x09370000 → **0x0cbf0000** |
| 0x0540 | CRP_R5A_CRP_X_POS | 0x049b0000 → **0x0cbf0000** |
| 0x06ac | ?（与 0x1104 同值，疑 RRZ 的另一映像） | 0x0ac00870 → **0x07300cc0** |
| 0x0740 | MRG_R7A_MRG_CTL | 0x000f0118 → **0x001f0118** |
| 0x0744 | MRG_R7A_MRG_CROP | 0x039f0000 → **0x084f0000** |
| 0x07c0 | MRG_R5A_MRG_CTL | 0x000f0110 → **0x001f0110** |
| 0x0a08 | ?（AE/AWB 统计几何） | 0x001e0022 → **0x0014001a** |
| 0x0a0c | ? | 0x001e0023 → **0x0014001b** |
| 0x0a10 | ? | 0x005a003c → **0x005a0078** |
| 0x1104 | RRZ_IN_IMG | 0x0ac00870 → **0x07300cc0** |
| 0x1108 | RRZ_OUT_IMG | 0x04b003a0 → **0x04b00850** |
| 0x110c | RRZ_HORI_STEP | 0x000123f3 → **0x0000c45c** |
| 0x1110 | RRZ_VERT_STEP | 0x000125af → **0x0000c452** |
| 0x27c4 | MRG_R4A_MRG_CROP | 0x04230000 → **0x0cbf0000** |
| 0x2bc0 | MRG_R13A_MRG_CTL | 0x000f0010 → **0x001f0010** |
| 0x44ac | AAO_XSIZE | 0x0000077f → **0x00000eff** |

**2) 验证**（`verify_rrzo_min_20261216.py`，后摄 `cam_slot=0`）
- `rrm-a` / `rrm-a2`（16 + COMBO + e08:0，两次）：`tg=0 dd=0x5 AAO=84782/84763 EXTRA=1.044M rrzo_err=0xffff0000` → 可重复。
- `rrm-b`（**不写 e08**）：同样 `dd=0x5 nz=1.044M`；解码 mean 340.3（vs rrm-a 341.5）、四相 341/340/340/340
  → **e08 不用管**（复位默认即 FBC 关；§3.23 的 "要 e08:0" 是因当时 SAFE 快照把 e08 写成 0x8800）。  
  注：本配置下只出 `dma_done=0x5`（**缺 bit 0x100**，§3.16/3.17 称的 "AAO done" 位）。
- `rrm-c`（去掉 COMBO）：`dd=0x1 AAO=0 nz=0` → **COMBO 仍必需**。
- **补 1 条 `0xb88:39702ca`**（=§3.17 的 b88，前摄值）→ `rrd-b88`：`dd=0x105`、AAO 84800 → 回满 AAO done 位。
  推荐后摄最小集 = **16 + 0xb88 = 17 条 + COMBO(3)**。
- `rrm-dump`（16 + COMBO，不开 `dma_en_extra`）：IMGO 1876800/1876992 整帧 + AAO 84759 → 一套覆盖 IMGO/AAO/RRZO。
- `rrm-ae2`（16 + COMBO + b88 + `ae_frames=3 ae_target=6000 awb_frames=1`，起始 1024/0x800）：AE it1 2020/1x lum 6901 → it2 1756/1x lum 6024 收敛；
  AWB 因 mean G=46<60 跳过（暗，符合设计）。

**3) 一个模块修正：`aao_wait_frame()` 累计读清位**（`pecm30-ispcap.c`，备份 `.bak-20261216-accwait`）
- `ISP_CTL_RAW_INT2_STATUS` 读清，且 bit0(IMGO) 与 bit0x100 在本配置下不在同一次 1 ms 轮询里到 → 原来 `(v&0x101)==0x101` 一直超时（AE 每步 250 ms）。
- 改成在循环里 `acc |= readl(...)`，`(acc&0x101)==0x101` 即返回：`rrm-ae3` 的 `AE wait n=3 tot=79/48 ms`，it2 收敛；
  c24 标准配置复测（`c24-aecheck2`）仍 `dd=0x101 AAO=75249`，AE 2048→1142 一步收敛，未回归。

**4) 与 c24 最小集（§3.16/3.17，11 条）的关系**
- 共同核心 8 条：`0x384 0x540 0x740 0x7c0 0xa08 0xa0c 0xa10 0x44ac`。
- c24 用 `27c0(MRG_R4A_CTL)+2bc4(MRG_R13A_CROP)+b88`；RRZO 最小用 `27c4+2bc0+744+6ac+1104/08/0c/10`（+b88 后）。
  → 两组是 ddmin 的不同极小解（不保证合流），都在满足同一类"窗口/统计尺寸"约束；RRZO 额外要 RRZ 几何 4 条 + 0x744/0x6ac。
- 所以 §3.23 说的"c24 标准配置下 RRZO 不可用"的症结 = 缺 RRZ 几何组 + 配套 MRG/SEP 窗口（不是 RRZ 本身不工作）。

**2b) 与居中取景（FRAMING）合用：`rrf-a` 成功**
- `rrf-a` = 16 + COMBO + `b88:39702ca` + `FRAMING`(`384:f5f02a0,1f0c:9840240,2748:744,2ac8:744`) → `tg=0 dd=0x105 AAO=85877`、IMGO 1876800 字整帧；
  RRZO 解码 2128×1200 是正常图像（笔记本+支架画面，与 §3.24 `photo1.png` 同取景/居中）。
- 本配置 RRZO 行参数用后摄快照值（非前摄 SAFE 那套）：`0x490c=0xd97`、`0x4914=0xda0(3488)`，`0x4910=0x4af(1200)`；
  解码要用 **stride 3488**（不是 4000）、每行前 2660 B=2128 px 10-bit packed。0x2660B 之后到 3480B 也非零（padding 内容，不用）。
- RRZO 四相 [388.0,388.1,349.3,349.2]（未做 WB；两行组差 ~10%）。
- 仅加 `384:f5f02a0`（`rrf-b`）也行（dd=0x105、AAO 85182、RRZO nz 1.044M）。

**5) 未完成**
- 0x6ac / 0xa08 / 0xa0c / 0xa10 语义未定（0x6ac 与 RRZ_IN_IMG 同值）；仍不是后摄原生几何（Q2B+前摄派生）；
- 全宽 4608 未做；FRAMING（居中）与这套 RRZO 几何如何统一未整理；正式驱动（V4L2）未开始。

**6) 证据**：`run_rrzo_ddmin_20261216.py`、`run_rrzo_ddmin2_20261216.py`、`verify_rrzo_min_20261216.py`、
`rrzo-ddmin-stage1b.json`、`rrzo-min-set-20261216.json`、`cases-rrs2-*.log`、`cases-rrm-*.log`、`cases-rrd-*.log`、
`rrm-a.extra`、`rrm-b.extra`、`rrm-dump.raw`、`stats-rrm-dump.aao`。

### 3.26 M3 续：前摄（imx355）经 ISP 出图 + AWB — 前端镜像无需覆盖；Bayer 相位=RGGB（2026-12-16 20:50）

**1) 前摄走 ISP（`cam_slot=1 ctl_en_clr=0x40 base=False 无 ovr`，`img_w=3264 img_h=1840 stats_dump/dump_path`）**
- `fsp-1`：`tg=0 dd=0x101`、IMGO 1876800/1876992 整帧、AAO 81370 → 前摄快照**本身自洽**（不需要任何 ovr 覆盖）。
- `sw_isp_photo_20261216.py fsp-1.raw stats-fsp-1.aao fsp-1.png` 出图：房间/桌子/人 正常画面（AAO gR=2.302 gB=1.388，n=6638）。
- **Bayer 相位 = RGGB**（vendor `SENSOR_OUTPUT_FORMAT_RAW_R`）：`R=raw[0::2,0::2]`、`B=raw[1::2,1::2]`；
  用 RGGB 渲染（`fsp-1_rggb.png`）白墙/白桌颜色自然，BGGR 渲染（`fsp-1_bggr.png`）偏红。**后摄是 BGGR**（§3.23/3.24），两者相反。
  相位均值（raw−64）：p00 15.4 / p01 99.6? → 用未减黑：p00 79.4、p01 99.6、p10 99.4、p11 89.6（两 G 相位相等）。
- AAO 通道语义与后摄相同（as-is）：u16[0]=R→p00（G/R=2.302 与 IMGO 相位吻合）、u16[4]=B→p11、G=u16[2]/[12]。

**2) 前摄 RRZO 本来就通**
- `fsp-rr0`（cam_slot=1 无 ovr，`dma_en_extra=4`）→ `dd=0x105`、EXTRA nz 1.19M → 2128×1200 10-bit packed（前摄 stride 4000），解码四相 [180.8,180.8,187.6,187.4]。
- `e08:0` 不需要（`fsp-rr1` 同样出数）。

**3) 前摄 AWB（模块内同一套灰度世界算法直接可用）**
- `fsp-awb`（`awb_frames=1`）：AAO n=10789、R=124 G=285 B=205 → gR=0x49b gB=0x2c6 写 0x600/0x604；
  RRZO 四相 [180.8,180.8,187.6,187.4] → **[179.2,179.3,181.6,181.5]**（行组差 3.7% → 1.3%）。

**4) 前摄 AE 已加：按 `cam_slot` 区分 sensor（模块改动，备份 `.bak-20261216-frontae`）**
- 原来 `s_shutter/s_gain` 与 AE 循环都写死 **ov16a10**（i2c `0x36`、VTS `0x380e/f`、`0x3500..02`、`0x3508/09`）→ 前摄无效。
- imx355 寄存器（vendor `imx355lafite_Sensor.c`）：shutter `0x0202/0x0203`、frame_length `0x0340/0x0341`、line_length `0x0342/0x0343`
  （custom4 默认 frame 0x09f4=2548、line 0x0e58=3672、shutter 0x09ea=2538、gain 0x0204/05=0）；写时用 `0x0104` 组保持（1→写→0）。
  gain `reg = 1024 − 1024*64/gain`（64=1x … 1024=16x），`margin=10`。
- 代码改成 per-slot：`ae_shmax` 2538/3912、`ae_shmin` 1/64、`ae_gnmin` 64/0x100、`ae_gnmax` 1024/0xf00；
  front 写 `0x1a`：`0104=1` → `0340/41` vts=max(sh+10,2548) → `0202/03` shutter → `0204/05` gain → `0104=0`。
- 实测：`fae-1`（s_shutter=1024 s_gain=64, ae_frames=4）13273→13182→2266→5801（有滞后/跳）；
  `fae-4`（ae_waits=4 ae_tol_pct=4 ae_frames=8）**1024→758→1158 收敛**（lum 8085→3925→5942）。
  前摄 AAO 亮度帧间抖动比后摄大（场景/50Hz 灯），窄容差下会来回摆：做前摄 AE 时建议更多步或宽容差。
  同轮 AWB 也跑（`fae-1` AWB it=0：gR=0x489 gB=0x2d3）。

**5) 证据**：`fsp-1.raw/png`、`stats-fsp-1.aao`、`fsp-1_rggb.png`、`fsp-1_bggr.png`、`fsp-awb.extra`、`fsp-rr0.extra`、`cases-fsp-*.log`。

### 3.27 M3 续：主摄 AF 马达 DW9718TAF 打通 —— VMCH 供电 + i2c 0x0c + DAC 扫描（2026-12-16 21:30–22:30）

**1) 器件与协议**
- Android logcat：`MAINAF [AF_SetMotorName] Motor Name : DW9718TAF`（另列了 DW9718AF/DW9800WAF 候选）。前摄没有 AF 马达（只有 MAINAF）。
- vendor 源 `reference/oppo-kernel-mt6853:drivers/misc/mediatek/lens/main/common/dw9718taf/DW9718TAF.c`：
  - **7-bit i2c 0x0c**（vendor: `AF_I2C_SLAVE_ADDR 0x18 >> 1`）；8-bit 寄存器；DAC 写 `i2c [0x02, hi, lo]`（10-bit，0..1023）。
  - 位置范围：`g_u4AF_INF = 0`、`g_u4AF_MACRO = 1023`（0=∞ 端，1023=微距端）。
  - init 序列：`0x00=0x01` → `0x00=0x00`（软上电）→ read `0x00`（应 0）→ `0x02=0x00` → `0x03=0xFF` → `0x01=0x39` → `0x05=0x79`。
  - 供电：**VMCH**（mt6360 ldo5，3.5 V）；主线里 `regulator-name="VMCH"`（dts 中 mmc1/SD 的 vmmc-supply 也是它；本机无 SD 槽）。
- 注意 Android runtime dts 的 `camera_main_af@72`（8-bit 0x72）**不是**本器的地址；实际探测 0x0c ACK（0x18/0x39 无 ACK）。

**2) 模块改动**（`out/pecm30-ispcap-20261215/pecm30-ispcap.c`，备份 `.bak-20261216-af` / `-af2`? 最新 `.bak-20261216-af`）
- 新参数 `af_pos`（-1=关）。`cam_slot==0` 在 chip-id 之后：`af_setup()`（`regulator_get("VMCH")`→3.5V→enable→探 0x0c/0x18/0x39 读 reg0x00→init 序列）→ `af_move(af_pos)`（写 0x02）。
- 清理时 `regulator_disable`+`put` VMCH（`af_vmch_on`）。
- 坑：之前多轮测试没有 disable，VMCH 的 enable_count 漏到 **20**（`num_users=20`）——后续代码已修，不再增长；重启可清。

**3) 实测**
- `af-0`（c24 标准配置 + `af_pos=0`）：`af VMCH enable=0`、`af probe 7-bit 0x0c ret=0 val=0x00`、`af init read 0x00=0x00`、
  `af DW9718TAF init done on 0x0c`、`af move pos=0 ret=0`；相机流程照常 `dd=0x101`、AAO 74886。
- DAC 扫描（`afsweep/`，s_shutter=1024 s_gain=0x100 无 AE，键盘区梯度能量 grad2）：
  0→44.9、128→44.7、256→41.6、384→34.3、512→28.9、640→24.8、768→23.6、896→23.6、1023→23.4
  → **DAC 确实改变锐度（0 是 1023 的 ~1.9×）**；本场景（桌面+键盘，纹理很少、偏白）最锐在 0（∞ 端）。
- 带 AE 的细扫 0..512（归一化梯度）：115.0/115.2/114.9/115.9/116.2/115.6/114.6/115.7/113.8/108.0 —— 场景太素，抖动 ~1%，不能靠它定焦。
- 结论：**VCM 通路（供电+init+move）可用**；要做 AF 还需要有纹理的靶面 + 对比度 AF 搜索。

**4) 未完成**
- 对比度 AF 搜索算法（在模块或用户态）；**AFO 统计仍未出数**（AFO 部分已由 §3.28 解决：AFO 已出数并做了对比度 AF 爬山验证）；
- AF 与 AE 联动；前摄是定焦（无马达）。

**5) 证据**：`cases-af-0.log`、`cases-af-chk.log`、`cases-afa*.log`、`cases-afs*.log`、`afsweep/`、`afsweep2/`。


### 3.28 M3 续：AF 统计（AFO）打通 —— `ISP_MGR_AF_STAT_CONFIG` 构造器的 0x1380 寄存器表 + `CTL_EN2` bit17；对比度 AF 爬山收敛（2026-12-16 22:00–22:20）

**1) 寄存器表：IDA 反编译 `ISP_MGR_AF_STAT_CONFIG`（libcam.isptuning.so）**
- `configReg(a1,a2)`（0xd3130）= 从 `AFRESULT_ISPREG_t` 拷 71 个字段（每项 8 B，只拷第 0 个 dword）。
- **构造器 `ISP_MGR_AF_STAT_CONFIG::ISP_MGR_AF_STAT_CONFIG`（0xd380c）把 71 个字段的寄存器偏移写死**（71 项，步 2 dword，值在奇 dword、偏移在偶 dword；日志打印的顺序见 `configUpdate`）：
  - `0x1380 AF_CON、0x1384 AF_CON2、0x1390 AF_SIZE、0x1394 AF_VLD、0x1398 AF_BLK_PROT、0x139c AF_BLK_0、0x13a0 AF_BLK_1`
  - `0x13b0..0x13b8 AF_HFLT0_1..3、0x13c0..0x13c8 AF_HFLT1_1..3、0x13d0..0x13d8 AF_HFLT2_1..3、0x13e0..0x13e8 AF_VFLT_1..3`
  - `0x1400..0x1408 AF_PL_HFLT_1..3、0x1410..0x1418 AF_PL_VFLT_1..3、0x1430..0x1440 AF_TH_0..4`
  - `0x1450..0x1460 AF_LUT_H0_0..4、0x1470..0x1480 AF_LUT_H1_0..4、0x1490..0x14a0 AF_LUT_H2_0..4、0x14b0..0x14c0 AF_LUT_V_0..4`
  - `0x14d0..0x14e4 AF_SGG1_0..5、0x14f0..0x1504 AF_SGG5_0..5`
  - `0x451c AFO_XSIZE、0x4520 AFO_YSIZE`（这两条大家在快照里见过）
- 这些值 Android 后摄流快照里都有（`clone_lib_20261216.R`，0x1380..0x1504 共 **50 条非零**）。ovr_list（直接可用）：
  `1380:301731,1384:1f80,1390:856,1394:356053a,1398:100010,139c:100010,13a0:410031,13b0:242b240f,13b4:20a16,13c0:22251d0a,13c4:f4fb0817,13c8:fefaf6f3,13d0:18150d04,13d4:16171b1b,13d8:4080910,13e0:d5dceaf6,13e4:240ff1dc,13e8:a16242b,1400:22251d0a,1404:f4fb0817,1408:fefaf6f3,1410:101ffff,1430:80009,1434:5000b,143c:f000f0,1440:f0,1450:200,1454:80604020,1458:ffe0c0a0,1470:200,1474:80604020,1478:ffe0c0a0,1490:200,1494:80604020,1498:ffe0c0a0,14b0:200,14b4:80604020,14b8:ffe0c0a0,14d0:70010,14d4:19000e,14d8:46002b,14dc:ab006f,14e0:20000ff,14e4:7ff0400,14f0:20010,14f4:80004,14f8:200010,14fc:800040,1500:2000100,1504:7ff0400`
- **统计使能**：`TuningMgrImp::enableEngine/updateEngine` 的 `case 7`（`DRV_DRV_AF`）→ `CTL_EN2(0x08) bit17 (0x20000)`（另置 CTL_EN4 域的 bit0x400，MT6853 没这个寄存器）。即 **CTL_EN2 bit17 = AF 统计使能**；Android 快照 `CTL_EN2=0x3a3ffd88` 正是该位为 1，而 c24 的 COMBO 值 `0x3a3dfd88` 把它清了。**在 c24+COMBO+FRAMING 几何下恢复 bit17 不会 TG_ERR（tg=0）**。
- 单变量：只给 AF block 不给 bit17 → AFO=0；给 bit17 但把 block 清零 → **TG_ERR**（AF 统计 block 无效会卡 req）。

**2) 配置与结果（后摄，标准 c24 几何）**
- 配置 = `ovr(W)` + COMBO + FRAMING + `8:3a3ffd88` + 50 条 AF block（`run_afstat_20261216.py`：`AF_OFFS` / `af_ovr`）；`s_shutter=1024 s_gain=0x800`。
- `afo-base`/`afo-r`（无 bit17）→ AFO=0；**`afo-en2`（有 bit17）→ AFO nonzero 24779/131072**，tg=0 dd=0x101 AAO=85881。
- 3A 不回归：`afo3a`（AE+AFO/AWB）AE 31532→8033→6041 收敛（AWB 当时太暗跳过），dd=0x101；AAO 仍 85k 正常。
- **AFO 缓冲布局**（后摄 3264×1840 配置）：每 block = 12 dword（48 B）；行 pitch 0x1260 B（4704 B）= 98 block；每行有效 **49 block**（AFO_XSIZE=0x92f ⇒ 2352 px = 49×48），AFO_YSIZE=0x40 ⇒ **64 行**（共 64×4704 B）。
  填了 AF block 后，列 7/8/11 恒 0；列 0/1/2/3、4/5/6 是场景/对焦相关的输出；列 9/10 是大 32-bit 字段（含高 16 位标志，如 0x00420007）。
- **对焦响应**（`af_sweep_afo_20261216.py`，metric = block 列1 全块求和，固定曝光）：
  - 粗扫（af_pos→m1）：0→825012、128→824623、256→2100161、384→512206、512→138795、640→99588、768→93669、896→93706、1023→93543（0 复测 719092）。
  - 细扫（128..544 步 32）：767060 / 836535 / 905049 / 1306567 / 1755252 / **2817649(288)** / 2541304(320) / 1160672 / 596131 / 365921 / 221221 / 178604 / 146878 / 130901 → **单峰，峰在 288–304**（场景：桌面键盘）。
- **对比度 AF 爬山**（`af_search_afo_20261216.py`，步长 128→16，起点 512）：512→384→256→320→288→304，`RESULT pos=304 m1=3228265`。→ VCM + AFO 对比度 AF 闭环链路可用。
- 坑：VCM 写完位置立刻抓帧会"没稳"（同一 `af_pos` 复测 m1 差 10–15%，顺序不同结果偏）；需要 settle 延时/多帧取稳。因此之前的 block 缩减（把 50 条缩成 3 条）被判据骗了（那 3 条只出"垃圾数"：cols 7/8 非零、其它全 0）；**AF block 最小集尚未可靠 ddmin**。
- 修正旧结论：§3.15 说"CTL_EN2 bit17 必须清 0"只在当时那套（前摄混合几何）配置下成立；c24 标准配置下 bit17 置 1 正常。

**3) 模块内闭环（`af_search=1`，2026-12-16 22:40）**
- 模块新增参数：`af_search`（>0 开启，`af_pos` 作起点）、`af_settle`（每次 VCM 移动后等几帧，默认 2）。
  新增 `af_afo_metric()`（AFO 列1 全块求和：64 行 × 49 block，行 stride 4704 B）；`af_setup()` 在 `af_pos>=0 || af_search` 时都会跑。
- 爬山：步长 128→16，每步试 `pos±step`（各等 `af_settle` 帧后取 AFO metric），改进步长不变、否则减半。
- 实测 `afsrch1`（c24+COMBO+FRAMING+`8:3a3ffd88`+50 条 AF block，`af_pos=512 af_search=1`）：
  512→256→320→288→304（每步有 `afsearch step=… cand=… m=…` 日志），**done pos=304 m=3322536**，全程 ~1.3 s；tg=0 dd=0x101 AFO=24768。
  与用户态结果（304）一致。
- 加 `af_search` 后 `af_setup` 的 VMCH 仍按 `af_vmch_on` 在清理时关闭。

**4) 未完成**
- AFO 每列语义（1..10）未逐项确认（消费方在 `libcam.afhal.so` 的 `AfCPU::doAF/AfCCU`）；
- AF 与 AE 联动、AF 区域（选 AFO block 子窗）未做；前摄定焦（无马达）；
- AF 搜索还是"诊断模块内"的实现（每次 insmod 走一遍完整上电→配置），不是 V4L2 驱动里的持续 AF。

**5) 证据**：`cases-afo-*.log`、`cases-afsrch1.log`、`stats-afo-*.afo`、`stats-afm*.afo`、`stats-afd*.afo`、`stats-afs*.afo`、`run_afstat_20261216.py`、`af_sweep_afo_20261216.py`、`af_search_afo_20261216.py`、`ddmin_afstat_20261216.py`（负结果）；模块改动备份 `pecm30-ispcap.c.bak-20261216-afsearch`。

### 3.29 M3 续：AFO 列语义（algolib）+ AF 窗口（AF 区域）+ AF×AE 联动（2026-12-16 22:40–23:00）

**1) 从 `lib3a.af.core.so`（`vendor.img:/lib64`，用 `debugfs dump` 取出）看 algolib 读哪些字段**
- `af_Process`（0x32eb0）是 algolib 总入口；afhal 的 `AfCPU::doAF` 调 `case 9 = AF_SETUP_AFO`（`DoAFInput/DoAFOutput`，0xDE0/0x780 字节）和 `case 24 = AF_DO_FULL_AFO`（`af_Statistics*`），中间 `case 8 = AF_HANDLE`。
- case 24 → `sub_56DB0`（每 bank 逐块）：
  - `afoVer=state+22220`、`afoBlkSzByte=state+22224`（0→48）、`bank_block_num=bankSz/afoBlkSzByte`（上限 128）、`state+22242` 是右移位；
  - **afoVer 0/1/2 → 每块 48 B（12 dword）**（与实测一致），afoVer 3 → 每块 32 B；
  - 每块主累加量 = **dword0..3** 四项（`sub_569C0` 里 4 个 running sum）；afoVer 0 还会读 **dword8 高 16 位** 当 4 组截断/溢出标志（bits0、1..4、5..8、9..12）；
  - 另一组每块读 **dword4、5（u64 的两 u32）、dword6、dword8 低 16 位**，`dword4 >> shift` 写入每块结果数组（`state+20808`），再做 `sub_583C0(dev, state+12552, state+20808)` 送状态机。
- 对照实测（固定曝光、细扫）：**列 0/1/3 是强对焦量**（峰/谷比 18.1 / 21.5 / 29.2，峰都在 288）；列 2 弱（2.6）；列 4/5/6 对焦不敏感（1.2–1.3，更像增益/亮度累加量）；列 9/10 是 32 位大数（高 16 位带标志）；列 7/8/11 恒 0。
  → 4 个主量应对应 AF_HFLT0/1/2 + AF_VFLT（配 AF_LUT_H0/H1/H2/V）4 路滤波能量，其中 3 路可做对焦判据；我们仍用列 1（最强）。
- afhal 侧 AF 窗口：`NS3Av3::AfMgr::TransStatProfileToAlgo`（0x2d50c）对 (x,y) 取 `v3=(x-6)>>1, v4=(y-6)>>1` 的 **6 行×6 列 block 窗**，把窗内每块 **dword1** 相加 = vendor 的 AF 统计量。→ AF 区域 = 「block 窗口 + 列1」。

**2) 模块加 AF 窗口/列选择（`af_win_x0/y0/w/h` 默认 0/0/49/64，`af_col` 默认 1）**
- `af_afo_metric()` 改为对窗口内 `af_col` 求和（越界钳到 49×64），`afsearch start` 日志带 `win=...,col=`。备份 `pecm30-ispcap.c.bak-20261216-afwin`。
- 实测（`af_window_20261216.py`，c24+COMBO+FRAMING+bit17+AF block，起点 512，af_settle=2）：

| 窗口 (x0,y0,w,h) | 离线细扫峰 | 模块内爬山 |
|---|---|---|
| full (0,0,49,64) | 288 | **304** m=3.16M |
| left (0,15,8,30) | 288 | **272** m=1.44M |
| topright (30,0,19,8) | 320 | **304** m=0.51M |
| center (14,18,21,28) | 320 | 304 m=28k（曲线很平） |

- → 不同窗口对焦峰不同（场景有景深/倾斜）：**AF 区域生效**。左侧键盘边对比度最强；中心 21×28 基本没纹理。
- 噪声提醒：窗口越小越噪（同位置复测差 10–15%），爬山步长下限 16 会停在相邻格（左窗 272 vs 离线 288）。

**3) AF×AE 联动（一次 insmod 内顺序 AE → AF → AWB）**
- `aeaf1`：`s_shutter=2048 s_gain=0x100 ae_frames=5 ae_target=6000 ae_tol_pct=5 af_pos=512 af_search=1` → AE it0 lum=9802 → it1 shutter=1252 lum=6021 收敛；随后 AF 512→**304** m=109870。
- `aeaf2` 从 af_pos=128 起 → 同样 **304**（m=91520）。→ AE 收敛曝光下 AF 判据仍单峰、结果一致。
- 注意：AE 收敛后 AFO 绝对值变小（~0.11M vs 固定曝光 1024/0x800 的 3.2M），AF 只做相对比较。

**4) 未完成（更新）**：列 0/3 与列1 的物理命名仍属推断（HFLT/VFLT）；无连续/跟踪 AF；前摄定焦（无马达）；AF 仍只在诊断模块内（每次 insmod 一次）；V4L2 驱动未开始。
**5) 证据**：`af_window_20261216.py`、`af_ae_20261216.py`、`cases-afw-*.log`、`cases-aeaf1.log`、`cases-aeaf2.log`、`stats-afsf*.afo`（离线窗口曲线）。

### 3.30 M3 端到端：一次 insmod 走完 AE→AF→AWB→IMGO，得到可用样张（2026-12-16 23:10）

**1) 单次 insmod 全流程（模块内顺序本来就是 AE → AF，然后 AWB，最后 dump IMGO/AAO/AFO）**
- `e2e_photo_20261216.py`：`s_shutter=2048 s_gain=0x100 ae_frames=5 ae_target=6000 ae_tol_pct=5 af_pos=512 af_search=1 af_settle=2 awb_frames=1 dump_path=/home/alarm/e2e.raw stats_dump=/home/alarm/stats-e2e`。
- `e2e1` 结果：AE it0 lum=9952 → it1 shutter=1234 lum=6048 收敛；AF 512→**304**（m=116084）；AWB 因 mean G=33 < awb_min_g=60 跳过；IMGO 整帧 1876800/1876992、AAO 75408、AFO 9562、tg=0 dd=0x101。
- `e2e2`（`awb_min_g=20`）AWB 跑起来：gR=0x6ce gB=0x2b7；`e2e3`（`ae_target=12000`）AE 9806→12057，AWB gR=0x5c5 gB=0x27d，AF 304 m=443830。
- 用户态 `sw_isp_photo_20261216.py`（unpack10 → −64 → AAO 增益 → 2×2 → gamma）出 `e2e.png/e2e2.png/e2e3.png`：
  清晰可辨笔记本电脑/键盘/支架/线缆（1632×920）。**诊断链路的端到端照片成立。**

**2) AWB 暗块门限坑（要点）**
- 模块 `awb_dark_min` 默认 8：AE 收敛到 target 6000 后 mean G≈33，大量暗块/噪声块被纳入 → 模块 AWB 给出 gR=0x6ce(≈3.4x)；
- 改成 `awb_dark_min=60`（`e2e4`）→ n=1150、R=27 G=75 B=54 → **gR=0x570(2.72x) gB=0x2c2(1.38x)**，与用户态只取 G>60 的 AAO 估计（2.719 / 1.383）一致。
- 结论：AWB 必须亮块门限（正式 AWB 也一样；至少 `awb_dark_min` 应随 AE 目标亮度走，而不是默认 8）。

**3) 证据**：`e2e_photo_20261216.py`、`e2e1/e2e2/e2e3/e2e4.raw`、`stats-e2e*.aao/.afo`、`e2e*.png`、`cases-e2e1..4.log`。

### 3.31 M4-1：主线 V4L2 起步——IMX355 前摄用主线 `imx355.c` probe 成功（2026-12-16 22:50）

**1) 目标**：M4（主线相机栈）第一步 = 把前摄 IMX355 作为主线 V4L2 subdev 探起来（不借用诊断模块）。

**2) 内核/DT 改动（源码树，`linux/`）**
- `.config`（`linux/out/second/.config`）：`CONFIG_VIDEO_IMX355=m`（其余依赖 `V4L2_CCI_I2C`/`v4l2-fwnode`/`v4l2-async`/`videodev`/`mc` 已为 m）。**坑**：只 `scripts/config -m` + `olddefconfig` 后 `make M=.../i2c modules` 不会编出 `imx355.ko`，因为 `include/config/auto.conf` 没刷新（旧时间戳）；需先显式跑 `make O=... syncconfig` 再 `make M=... modules`。
- `mt6853-pecm30.dts`（备份 `mt6853-pecm30.dts.bak-20261216-m4`）：
  - 新增 `cam1_pins`（`&pio` 下）：GPIO52 pinmux 1 = CMMCLK3（前摄 MCLK）；GPIO60 pinmux 0 = GPIO（RESET_B）。
  - `&mt6360` 的 `ldo2` 加 label `mt6360_ldo2`（= VTP，2.8 V）。
  - `&i2c4` 下加 `imx355@1a`：`compatible="sony,imx355"`、`clocks=<&topckgen CLK_TOP_CAMTG4>`、`assigned-clocks=<&topckgen CLK_TOP_CAMTG4_SEL>`、`assigned-clock-parents=<&topckgen CLK_TOP_UNIVPLL_192M_D8>`（24 MHz）、`avdd-supply=<&mt6360_ldo2>`、`dvdd-supply=<&mt6359_vcn13_ldo_reg>`、`dovdd-supply=<&mt6359_vcamio_ldo_reg>`、`reset-gpios=<&pio 60 GPIO_ACTIVE_LOW>`、`pinctrl-0=<&cam1_pins>`、endpoint `bus-type=<MEDIA_BUS_TYPE_CSI2_DPHY>`、`data-lanes=<1 2 3 4>`、`link-frequencies=<360000000>`。
  - 加 `#include <dt-bindings/media/video-interfaces.h>`。
  - 说明：VTP/VCAMIO 原先在 DT 里没有 phandle（无人引用）；本改动用 label 引用后 dtc 自动分配。`imx355.c` 的 bulk 供电名就是 `avdd/dvdd/dovdd`，VTP/VCN13/VCAMIO 的电压范围本来就在正确值（2.8/1.2/1.8 V），驱动只 enable 即可。
- 新的 DTB 用 **`out/pecm30-ims-early-20261213/kbuild`**（= 运行中 #306 的 O= 目录）编：`make -C linux O=... ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- mediatek/mt6853-pecm30.dtb` → dtb sha `4f7047e1…`。**注意 `linux/out/second` 的 dtb 是旧版（缺 M1.5 的 CAM 域/camsys_main）**，不能拿它当基线。
- 镜像：`scripts/build-pecm30-dtb-boot.py --kernel out/pecm30-ims-early-20261213/kbuild/.../Image (e9bba6e0…) --dtb … --output out/pecm30-m4-20261216/boot1` → `out/pecm30-m4-20261216/boot1/normal.img`（ramdisk/内核不变，仅换 DTB）；`scripts/pecm30-boot-ephemeral.sh <img>`（TOPRGU→Android adb→fastboot boot）临时启动，没刷分区。
- `imx355.ko` 来自 `linux/out/second` 的 `M=linux/drivers/media/i2c modules` 编译（vermagic 与 #306 相同），scp 到 `/home/alarm` 并装进 `/lib/modules/<ver>/kernel/drivers/media/i2c/` + `depmod`（有 alias 可自动加载）。**坑**：scp 完立刻复位（不 `sync`）会让文件变成全 0 → insmod 报 “Invalid ELF header magic”。先 `sync` + sha 校对再重启。

**3) 结果（#306 + 新 DTB，ephemeral 启动）**
- `/sys/bus/i2c/devices/4-001a` 出现；`modprobe imx355` 绑定成功（`driver -> imx355`，`lsmod` 见到 `imx355/v4l2_cci/v4l2_fwnode/v4l2_async/videodev/mc`），驱动走完 `power_on`（clk + 3 路 regulator + reset 释放）→ `imx355_identify_module()` 读 ID 通过（否则 probe 会打 “failed to find sensor” 并解绑）→ `v4l2_async_register_subdev_sensor()` 成功 → `runtime_status=suspended`（`pm_runtime_idle` + autosuspend 1 s）。
- 已做 unbind → bind 回落一次，仍然成功。
- 无 `dev_v4l_subdev` 节点是预期的：mainline 的 subdev devnode 由 bridge/media device 统一注册，目前还没有 seninf/camsv 主线驱动当 bridge。
- 时钟现状：`camtg4_sel=24 MHz`、`camtg4_sel` 父为 `univpll_192m_d8`（由 DT assigned-clocks 保证；也看到 clk_summary 里 5 个 camtg 都 24M）；`cam_m_camtg` 门控当前靠 bootargs `clk_ignore_unused` 保持 enabled —— **正式主线还需要把 camsys `cam_m_camtg` 门控链到 sensor 时钟链路里**（现在 sensor 只引用 topckgen 的 `CLK_TOP_CAMTG4`）。
- 已验证的硬件轨道顺序 = 与 M1/M1.5 一致：`vcamio 1.8 V / vcn13 1.2 V / VTP 2.8 V`，`reset-gpios GPIO60 active-low`，`MCLK GPIO52 CMMCLK3`，`i2c4 @0x1a`，4-lane `link-freq 360 MHz`。

**4) 未完成（M4 后续）**
- 没有 seninf（CSI-2 RX）/CAMSV3/ISP5.0 的主线 V4L2 驱动（下一步 M4-2）；没有 `/dev/video*`/media device；无格式枚举/流。
- `cam_m_camtg` 门控与 `cam_ck` 父名还是临时状态（`cam_m_camtg` 的父在 clk 驱动里写成 `cam_ck`，不是 camtg）；`clk_ignore_unused` 去掉后需要正式修。
- 其它三颗（ov16a10 / gc02m1b / gc02k0）还没有 DT 节点。

**5) 证据**：`artifacts/pecm30-camera-20261216/m4-1-imx355-probe.txt`；`out/pecm30-m4-20261216/boot1/normal.json`（dtb `4f7047e1…`、`real_dtb_sha256 523801af…`）；`work/dt-new-20261216.dts`（新 DTB 反编译）。

### 3.32 M4-2a：CAMSV3 V4L2 驱动骨架（probe + /dev/video0 + vb2 队列），2026-12-16 23:05

**1) 新文件（`linux/` 工作区，未提交）**
- `drivers/media/platform/mediatek/camsv/{Kconfig,Makefile,mtk-camsv.c}`：`CONFIG_VIDEO_MTK_CAMSV`（tristate，depends VIDEO_DEV/OF/ARCH_MEDIATEK，select MEDIA_CONTROLLER/VIDEOBUF2_DMA_CONTIG/V4L2_ASYNC）；已挂进 `drivers/media/platform/mediatek/{Kconfig,Makefile}`。
- `mt6853.dtsi` 新增 `camsv3: camsv@1a092000`（`compatible="mediatek,mt6853-camsv"`、`reg 0x1a092000+0x1000`、`interrupts=<GIC_SPI 327 LEVEL_HIGH>`、`clocks=<&camsys_main CLK_CAM_M_CAMSV1>, <...CAM>, <...SENINF>`（名 `camsv/cam/seninf`）、`power-domains=<&spm MT6853_POWER_DOMAIN_CAM>`，dtsi 里 `status="disabled"`）；板级 dts `&camsv3 { status = "okay"; }`。

**2) 驱动现在做什么**
- probe：ioremap、`devm_clk_bulk_get`（3 路）、`platform_get_irq`+`devm_request_irq`、pm_runtime、`v4l2_device_register`、`video_device` + `vb2_queue`（dma-contig、`V4L2_PIX_FMT_SBGGR10`、默认 3264×1840、`bytesperline=w*2`、`sizeimage=w*h*2`）、`video_register_device`。格式：`BG10`（占位；CAMSV PAK 真输出是 MTK packed RAW10，见 §3.3，之后要换成合适 fourcc/格式）。
- `start_streaming`：打印后把所有已入队 buffer 以 `VB2_BUF_STATE_QUEUED` 还给 vb2，再返回 `-ENOTSUPP`（用户态 VIDIOC_STREAMON 得到 524）。`stop_streaming`：把 `camsv->buffers` 里的 buffer 全部 done(ERROR)。
- 还没实现：SENINF/CSI-2（lanes/link-freq/VC/DT/mux/PHY）、CAMSV IMGO 编程（base/XSIZE/YSIZE/STRIDE）、中断收发与 vb2 回传。

**3) 两个实测踩到的坑（已修）**
- 忘了 `q->drv_priv = camsv` → `vb2_get_drv_priv(q)` 返回 NULL，VIDIOC_REQBUFS 里 `mtk_camsv_queue_setup` 空指针 Oops（任务 D 状态，rmmod 提示 in use，只能重启）。
- `start_streaming` 失败返回前必须对每个已入队 buffer 调 `vb2_buffer_done(vb, VB2_BUF_STATE_QUEUED)`，否则 `vb2_start_streaming` 里 `WARN_ON(atomic_read(&q->owned_by_drv_count))` 触发 Oops。

**4) 实机验证（#306 + boot2 DTB，`out/pecm30-m4-20261216/boot2/normal.img`，fastboot boot）**
- 模块经 modalias 开机自动加载：dmesg `mtk-camsv 1a092000.camsv: MT6853 CAMSV capture device registered (/dev/video0)`；`/dev/video0` `crw-rw----+ root video`。
- `v4l2-ctl --list-formats` → `[0] BG10`；`--info` → Video Capture/Streaming；`--stream-mmap --stream-count=1` → `VIDIOC_STREAMON returned -1 (Unknown error 524)`，无 Oops；rmmod/insmod 正常。
- `lsmod` 同时看到 `mtk_camsv`、`videobuf2_dma_contig`、`videobuf2_v4l2`、`videobuf2_memops`、`videobuf2_common`、`imx355` 都健康；imx355 仍绑在 `4-001a`。

**5) 下一步（M4-2b）**
1. DT：bench 里 camsv 需要 `power-domains` 生效确认；补 SENINF/CSI-2 PHY 节点（先考虑把 seninf 配置放在 camsv 驱动或以单独 subdev 驱动）。
2. 用 M2 的寄存器经验（§3.3/§3.5 的 seninf_front_replay + CAMSV3 IMGO 配置）实现 `start_streaming`：写 seninf/phy、CAMSV IMGO base=vb2 plane dma addr、XSIZE/YSIZE/STRIDE、`MODULE_EN` bit30 DB load 序列；IRQ 里完成 buffer；把真正像素格式 fourcc 定下来。
3. 之后接 subdev 图（imx355 → seninf → camsv），再考虑把 ISP5.0（M3 的 CAM_A 回放）搬成第二个 V4L2 驱动。

**6) 证据**：`artifacts/pecm30-camera-20261216/m4-2a-camsv-probe.txt`；`out/pecm30-m4-20261216/boot2/normal.json`（DTB `ef4a02b1…`）。

### 3.33 M4-2b：CAMSV3 主线 V4L2 驱动收帧成功（无门控 hack）+ 多帧 base 轮转未解决（2026-12-16 23:20–23:59，进行中）

**1) 代码状态（`linux/` 工作区，未提交）**
- 新文件 `drivers/media/platform/mediatek/camsv/mt6853-camsv-tables.h`：5 张来自 M2/M3 快照的回放表（`mt6853_seninf_front_replay` 223 条、`mt6853_phy_front_replay` 297 条、`mt6853_camsv_replay` 52 条、`mt6853_smi_subcom_replay` 49 条、`mt6853_larb13_ostdl` 12 个 u32），来源 `out/pecm30-ispcap-20261215/camcap_tables_front.h` / `camcap_tables.h`（`work/vendor-cam-20261215/android/gen_camcap_tables*.py` 生成）。是带机快照，不是从 media bus 计算出来的。
- `mtk-camsv.c` 重写（约 900 行，备份 `mtk-camsv.c.bak-20261216-2320`）：DT 4 段 reg（`camsv`/`seninf`/`csi-phy`/`larb13`）、6 路时钟、`v4l2_async_notifier` 绑 imx355、vb2 dma-contig（`V4L2_PIX_FMT_SRGGB10`、`bytesperline=ALIGN(w*10/8,16)`、默认 3264×2448）、IRQ（`IRQF_NO_AUTOEN`；`PASS1_DON(bit11)` → buffer done + 下一帧 base 写入）、无 buffer 时用 coherent `drop_buf` 收 DMA。
- **关键修正：CAMSV3 @0x1a092000 的时钟门是 `camsys_main` 的 bit 10（`CLK_CAM_M_CAMSV1`，vendor 名 `CAMSYS_CAMSV0_CGPDN`），不是 `CLK_CAM_M_CAMSV3`（bit12）。** 之前寄存器读全 0 / 无中断就是这个；改成 bit10 后**不需要任何门控 hack**（`gate_mask` 已删）。逐 bit 扫描结论：bit1/2/3/4/5/9 无效，bit10 生效（当时在驱动里直接写 camsys 0x8 做的对照）。
- DT（备份 `.bak-20261216-m4b`）：`mt6853.dtsi` camsv3 编成 4 段 reg + `reg-names` + 6 时钟（`camsv`=`CLK_CAM_M_CAMSV1`、`cam`、`camtg`、`seninf`、`larb`、`gals`）；`mt6853-pecm30.dts` 补 `imx355_out` ↔ `camsv3_in` endpoint。`clk-mt6853-cam.c` 只加了注释（bit10 对应 vendor `CAMSYS_CAMSV0_CGPDN`）。
- 镜像 `out/pecm30-m4-20261216/boot4/normal.img`：kernel `e9bba6e0…`（不变）、DTB `159e7aae…`；`mtk-camsv.ko` sha `b52e54ca…`（无 hack 版）。模块已装入设备 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-camsv.ko`（+ `depmod` + `sync` + sha 核对），开机 modalias 自动加载。

**2) 实机结果（boot4，无 hack）**
- dmesg：`MT6853 CAMSV capture device registered (/dev/video0)` → `bound sensor imx355 4-001a` → `sensor format 3264x2448 code 0x300f`；`start:` dump 寄存器全部非零、`FRMSIZE` 由 0 递增到 `0x0cc00991`（帧在跑），`SENINF3 pkt` 从 `0x012a050e` 涨到 `0x099206ef`（CSI-2 包计数在涨）。
- `v4l2-ctl -d /dev/video0 --stream-mmap --stream-count=1 --stream-to=/home/alarm/m4c-1.raw` → rc=0，9987840 B（stride 4080×2448）；解码 `mean 71.28 std 10.14 min 0 max 874` → `out/pecm30-m4-20261216/m4c-1.png`（真实场景，画面偏暗）。
- 无 buffer 时 `drop_buf` 生效（dump 里 BASE 变 `0xf8100000`）；3 次连续 streamon/streamoff（各 2 帧）`seq 0/1`、`bytesused 9987840`、时间戳正常（`delta 33–65 ms`）。
- **未解决：多帧只有第 1 帧有数据。** `m4c-5.raw` 仅 frame0 非零；`t2.raw` = [68.2, 0.0]；`t4.raw` = [67.4, 0, 0, 0]。`frame_done` 里写 `0x420`/`0x804` 新 base + `TOP_FBC_CNT_SET=1`，寄存器读回正确但硬件仍写旧地址 → 基本确定**这些 base 寄存器受 DB_EN（double-buffer）影子控制**：start 后 DB_EN=1，之后写的是 shadow，不会被硬件取用。

**3) 多帧 base 轮转试验（`frame_mode` 模块参数，rmmod/insmod 切换，不用重启）**
- `frame_mode=1`（`frame_done` 里写 base 后再做一次 `dma_db_toggle` 提交）：2 帧两帧都有数据（[67.1, 68.3]），但出现 `IMGO_ERR(bit16)` 中断风暴（dmesg `callbacks suppressed` 42 万次），之后 5 帧反而只有 frame1 有数据 → 在帧中 DB load 会踩到 DMA。
- `frame_mode=2`（把提交推迟到下一个 SOF 中断）：**设备被中断风暴锁死**——ping 通、TCP 22 端口通，但 SSH 停在 publickey 阶段、`/dev/ttyACM0` open 也阻塞；无法远程复位（TOPRGU 需 SSH），只能人工重启。**教训：这类试验必须先把 INT_EN 的 bit16/17 屏蔽**（已加 `mask_err=1` 默认开：start 后写 `INT_EN &= ~(IMGO_ERR|IMGO_OVERRUN)`）。
- 还没试：`frame_mode=3`（start 完成后清 DB_EN=0，让后续 base 写"直达"不再走 shadow）。这是最可能的下一个方向。

**4) 未完成 / 下一步**
- 多帧 base 轮转（见上）；`mtk_camsv_hw_start` 与 `start_streaming` 里 `mtk_camsv_seninf_start` 调了两次（无碍但不干净）；`V4L2_PIX_FMT_SRGGB10` 与实际 MTK packed RAW10 的 fourcc 差异要在文档/用户态约定里写清（解码用 `decode_mtk_raw10.py --layout le10`）。
- 之后：把 M3 的 ISP5.0 CAM_A 搬到主线 V4L2（第二个驱动）、AE/AWB/AF 用户态化。

**5) 证据**：`artifacts/pecm30-camera-20261216/m4-2b-camsv-capture.txt`（dmesg）；`out/pecm30-m4-20261216/boot4/normal.json`、`m4c-1.raw`/`m4c-1.png`、`t2.raw`/`t4.raw`/`m4c-5.raw`/`t5b.raw`/`t2b.raw`。

### 3.34 M4-2c：CAMSV 多帧 DMA base 轮转打通（每帧写 IMGO_FBC 0x2c=0x11，2026-12-17 00:00–00:20）

**问题**：§3.33 遗留——`--stream-count>1` 时只有第 1 帧有数据（每帧在 `frame_done` 里写 `0x420`/`0x804` 新 base，读回正确但硬件仍写旧地址）。

**本轮对照（都是用 v18+ 的模块参数在实机 rmmod/insmod 切换，`mask_err=1` 保护）**
- `dcif_mask`（DCIF_SET 0x58 bit7 = MASK_DB_LOAD；isp7.1 `mtk_cam_sv_top_config` 会清它）：mt6853 的 0x58 不在回放表里、实读=0，本来就是清的和没影响。
- `db_src`（MODULE_EN bits 29:28 = DB_LOAD_SRC，0=P1_DONE / 1=SOF / 2=SUB_SOF）单独改：
  `db_src=1` → `[0,79.8,81.6,0,0,79.8,81.6,0,...]`；`db_src=0` → `[80.6,0,75.7,0,...]`；`db_src=2` → 只有 1 个 buf。
  只有 2/4 个 buffer 拿到数据、且哪两个随运行而变（相位敏感）→ **不是 DB 影子机制**。
- `db_force`（MODULE_EN bit26 DB_LOAD_FORCE）、`int_db_err`（INT_EN bit10 = DB_LOAD_ERR）：bit10 全程没触发过。
- 结论：前几轮“第一次 base 变更能生效、之后不再生效”的猜测不对；DB 路线先放弃。

**根因/解法（来自 isp6s 主线 camsv 驱动）**
- 参考 `work/ref-isp6s-camsv/`（Marathon-Shell 的 `linux-mt6858/modules/camera/camsv/`，license 头写 MediaTek 2025）：`mtk_camsv_update_buffers_add()` 在写 `IMGO_BASE_ADDR` 之后**还要写 `CAMSV_IMGO_FBC = 0x11`**（FBC enqueue），硬件才会在下一帧取用新 base。
- 同一份头文件还澄清了 mt6853 的偏移含义：`CAMSV_IMGO_FBC = 0x002c`；`0x0800 = DMA_FH_EN`、`0x0804 = IMGO_FH_BASE_ADDR`（帧头缓冲），**并不是 base 的镜像**（前几轮把 0x804 当 base 镜像写）。
- isp6s 驱动配置 `DB_LOAD_SRC=SOF(1)`、清 `DCIF_SET.MASK_DB_LOAD`、`DB_EN=1`，每帧在 PASS1_DON 中断里写 base+FBC。我们在 mt6853 上用快照原值（MODULE_EN `0x40000015`：DB_LOAD_SRC=0、DB_EN=1；DCIF=0）**只加 0x2c=0x11 就成功**，不用改 DB_LOAD_SRC。

**验证（clean 模块 `a99bdb98…`，v23-clean）**
- 加 `write_fbc=1`（每帧写 0x2c=0x11）：8 帧 `[82.0,82.9,83.3,83.5,83.6,83.5,83.2,83.1]` 全有效（之前 `[82,0,0,…]`）；16 帧、60 帧连续全有效（均值 81–84，随光线缓变）；3 次 streamon/off 各 4 帧全有效。
- 单变量：`do_fbc_cnt=0`（不写 TOP_FBC_CNT_SET）仍全有效；`write_804=0`（不写 0x804）仍全有效；`dcif_mask=0` 无影响 → **最小集 = 写 0x420 + 写 0x2c=0x11**（0x804 仍保留写同值，作帧头基址）。
- 首帧也有效（初始 base 由 `hw_start` 的 db toggle 生效）。

**代码收敛（`linux/drivers/media/platform/mediatek/camsv/mtk-camsv.c`，备份 `.bak-20261217-0010`/`.bak-20261217-0030`）**
- 删除全部实验参数（frame_mode / do_fbc_cnt / write_804 / db_src / dcif_mask / db_force / int_db_err / write_seq / write_fbc / mask_err / pending_*），只留 `debug`；
- `frame_done()`：`writel(addr, CAMSV_IMGO_BASE_ADDR); writel(addr, CAMSV_IMGO_FH_BASE_ADDR); writel(0x11, CAMSV_IMGO_FBC);`
- `start_streaming()`：固定 `INT_EN &= ~(IMGO_ERR|IMGO_OVERRUN)`。打开这两 bit 会持续触发 bit16（v25 试验：4 帧 22.9 万次中断，数据仍正确），`IMGO_ERR_STAT`(0x760)=0xffff82b0 语义未知；**isp6s 主线的 `INT_ST_MASK_CAMSV` 本来就不含 IMGO_ERR/OVERRUN**，所以保持屏蔽与主线一致，根因留待后续。
- 顺带清掉 `hw_start` 里重复的 `mtk_camsv_seninf_start()`（现在只在 `start_streaming` 里、sensor `s_stream(1)` 之前配一次）；改后 `start` dump 的 INT_ST 由 0x10000 变 0（但上面那场风暴仍在，与之无关）。
- 模块已装入 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-camsv.ko`（开机 modalias 自动加载版；`rmmod; modprobe mtk_camsv` 后可正常 4 帧采集；设备上留 `/home/alarm/mtk-camsv-v23-clean.ko`、`mtk-camsv-v26-final.ko`），最终 sha256 `48123563…`（v23-clean `a99bdb98…` 是加 dedup 前）。内核/DTB 仍是 boot4 的 `e9bba6e0…` / `159e7aae…`。

**下一步**：IMGO_ERR 根因；`mtk_camsv_seninf_start` 在 `hw_start` 与 `start_streaming` 里重复调用（清掉）；`V4L2_PIX_FMT_SRGGB10` 与 MTK packed RAW10 的 fourcc 约定；然后 ISP5.0 CAM_A 主线 V4L2（第二个驱动）+ AE/AWB/AF 用户态。

**证据**：`artifacts/pecm30-camera-20261216/m4-2c-camsv-multiframe.dmesg`；`out/pecm30-m4-20261216/v23-{clean-16,cyc1,cyc2,cyc3,60,ev}.raw`、`v22-fbc*.raw`、`v22-f7.png`；参考 `work/ref-isp6s-camsv/`。

### 3.35 M4-2d：sensor subdev 节点（/dev/v4l-subdev0）+ 曝光/增益控制（2026-12-17 00:45）

- `mtk_camsv_notifier_bound()` 里对 `FL_HAS_DEVNODE` 的 sensor 调 `v4l2_device_register_subdev_nodes()` → 出现 `/dev/v4l-subdev0`（imx355 主线驱动本来就注册了这些 ctrl）。
- `v4l2-ctl -d /dev/v4l-subdev0 --list-ctrls`：`exposure` 1..2605（默认/当前 642）、`analogue_gain` 0..960、`digital_gain` 256..4095、`vertical_blanking` 167、`horizontal_flip`/`vertical_flip`、`test_pattern`；mbus code `0x300f SRGGB10_1X10`。
- 实测（都是 `--stream-count=2`）：
  - 曝光 `exposure` 100→mean 67.9 / 400→76.6 / 800→76.8 / 1600→76.3 / 2605→72.3（高档受室内灯/照度影响不单调，100 档明显回落）；
  - 模拟增益（exposure=400 固定）`analogue_gain` 0→80.7 / 240→83.3 / 480→88.3 / 960→88.7（p99 触顶 252）。
  → 传感器曝光/增益控制链路从用户态可用（后续 AE 走用户态/子系统都可以）。
- 模块 sha `ab0826a4…`（`mtk-camsv-v27-subdev.ko`），已装入 `/lib/modules/…/mtk-camsv.ko`。
- 证据：`out/pecm30-m4-20261216/v27-ex*.raw`、`swe*.raw`、`g*.raw`。

### 3.36 M4-2e：用户态连续帧 AE 原型 + 帧完成时序修正（2026-12-17 00:30–01:20）

**用户态 AE 程序 `work/m4-ae.c`**（设备上 `/home/alarm/m4-ae`，`gcc -O2 -o m4-ae m4-ae.c -lm`）：
- 打开 `/dev/video0`，`VIDIOC_REQBUFS` 4 个 mmap buffer，连续 `DQBUF/QBUF`；同时打开 `/dev/v4l-subdev0`，**流不停**的情况下用 `VIDIOC_S_CTRL` 改 `exposure` / `analogue_gain`。
- 统计（MTK packed RAW10 le10：5 字节→4 像素，位 10n..10n+9；CPU 慢，每 64 个 5 字节组采样 1 组）：mean / 中位 / p99 / 4 个纵向 band；前 64 KB FNV 哈希标 `STALE`（静态场景会误报，仅参考）。
- AE 算法：`lum = mean - black`（默认 64）；`--target`（默认 100）、`--tol`（5%）；`ratio = (target/lum)^0.7` 限幅 [0.25, 4]；先调 exposure（<=2605），不够再调 analogue_gain（<=960，线性因数 1024/(1024-ag)）；每次改控制后 `--settle`（默认 3）帧不评估；`--warmup`（默认 4）跳过开流头几帧；`--no-ae` 固定曝光；`--step-frame N --step-exp/--step-gain/--step-target` 在指定帧步进/换目标；`--raw`/`--raw-all` 存帧；`--trace` 逐毫秒探针（含 age）。

**实测（暗室，black≈64）**
- 手动标定（`--no-ae`）：exp 100→64.6 / 400→64.8 / 800→65.6 / 1600→67.2 / 2605→69.2；analogue_gain 0/240/480/720/960（exp 400）→64.8/65.1/65.5/67.1/84.0（960 时 p99 触顶 1023）。
- AE 收敛（v32，target 20 从 400/0 起）：f04 lum=1.0 → exp 1600 → f08 评 → exp 2605 ag 584 → ag 722 → ag 748 → **收敛 lum=19.4 E=9665**（约 0.6 s）；从 2605/960 往下也能逐帧收敛。
- 中途换目标 20→100：升到极限 exp 2605 ag 960 后打印 `AE at limit: lum=52.1 target=100`（环境太暗，非 bug）。

**发现 1：控制生效延迟**
- v32 前：改 exposure/gain 后约 5 帧才在新帧稳定（f04 写 exp=1600，f05–f08 仍旧值，f09 才 66.9）；连续快写会看似丢失/回退。
- v32 后：约 2 帧（f04 写 → f05 旧，f06 新）→ settle 默认 5 改 3。

**发现 2 + 根因：开流头 2–4 帧 0/半帧 = 完成事件比 DMA 落地早一个帧周期**
- 现象：快消费（统计 ~8 ms 后立刻 QBUF）时头几帧为 0 或半帧（band 自上而下）；`v4l2-ctl --stream-mmap`（每帧写文件 ~160 ms，慢）和 `--trace`（慢）看不到；100 帧只在启动出现。
- 根因测量（`--trace`，DQBUF 后立即用 8192 组步长快采样并带 age）：部分帧的 qmean 随时间**线性上升 ~2.1/ms**（例：age 26 ms → 50.0，age 34 ms → 65.9 满；另一轮 age 0.1 ms → 8.6，随后 +2/ms 上升）——**写满一整帧正好要一个帧周期 33 ms，写满点落在下一次 PASS1_DON/SW_PASS1_DON**。即：在事件 N 交给用户的 buffer，数据要到事件 N+1 才写完（base 在 PASS1_DON 写入后 IMGO 输出在下一个帧周期里落地）。稳态看着正常是因为该 buffer 上一轮（4 帧前）已有完整数据。
- 修复（v32，`mtk-camsv.c`）：完成事件后移一个 PASS1 周期——新增字段 `done_pending`；`frame_done()`（SW_PASS1_DON）完成 `done_pending`、把 `active` 挪到 `done_pending`；`enqueue_next()`（PASS1_DON）照旧；`return_buffers()` 一并回收 `done_pending`。
- 结果：**100 帧 `m4-ae --no-ae` 坏帧 0**（开流前 4 帧也有效）；**5 次 streamon/off × 20 帧也都是 0 坏帧**；AE 收敛更快；`m4-2e-ae-converge-v32.txt`。
- 另试：mt6853 CAMSV 的 INT_STATUS **没有 IMGO_DONE 位**（按 isp7.1/isp6s 的 bit20 试 `try_imgo_done=1`：从没出现 bit20、无风暴；mt6853 vendor `mt6853_inc_cam_regs.h` 的 SV_* 位也只到 17）→ 只能推后完成时机。
- v30 已按 isp6s 主线 `work/ref-isp6s-camsv` 拆开 SW_PASS1_DON(bit12, 完成) / PASS1_DON(bit11, 入队)；实测 mt6853 两位同一次中断 `status=0x1800`（周期 33 ms，SOF 前约 2 ms）。

**驱动版本链**：v30 sha `6b8c2252…`（SW/PASS1 拆分）→ v31 sha `2b906acb…`（IMGO_DONE 探针，默认关，已废弃）→ **v32 sha `cb10b97f…`（完成后移一帧，最终版，已装 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-camsv.ko`）**；设备留 `/home/alarm/mtk-camsv-v{28,30-swpass1,31-imgo-done-probe,32-complete-delay}.ko`。

**下一步**：把 AE 落地为常驻服务/测试脚本（或接未来相机应用）；AWB/AF 同样走 subdev + 用户态（AF 马达 DW9718TAF 还未接成 V4L2 ctrl）；开灯后复测 target 100；IMGO_ERR 根因；ISP5.0 CAM_A 主线 V4L2。

**证据**：`artifacts/pecm30-camera-20261216/m4-2e-ae-converge-v32.txt`、`m4-2e-ae-converge.txt`、`m4-2e-swpass1.dmesg`；`out/pecm30-m4e-20261217/{mtk-camsv-v30-swpass1.ko,mtk-camsv-v31-imgo-done-probe.ko,mtk-camsv-v32-complete-delay.ko,ctl4.raw,v30f0*.raw}`、`out/pecm30-m4-20261216/ctl8.raw`；程序 `work/m4-ae.c`。

### 3.37 M4-2f：设备端拍照闭环（`m4-photo`：AE → 取帧 → AWB → 去马赛克 → PNG）（2026-12-17 05:20–05:40 设备时钟 / 13:15–13:35 主机）

**1) 目标**：把前摄主线 V4L2 链路做成"一条命令拍照"。设备没有 numpy/PIL，所以用 C 在设备端完成（libpng 可用）。

**2) 程序 `work/m4-photo.c`**（设备 `/home/alarm/m4-photo`，`gcc -O2 -o m4-photo m4-photo.c -lm -lpng`）
- 复用 `m4-ae` 的 4 mmap buffer + `/dev/v4l-subdev0` 流中写 exposure/analogue_gain 的 AE 循环；**连续两帧在 ±tol 内（stable>=2）立刻抓该帧进内存** → STREAMOFF。
- 处理管线：MTK packed RAW10 解包 → 减黑电平（默认 64，先减再乘增益）→ **亮块灰世界 AWB**（2×2 block 均亮度直方图取 top 20%，跳过 ≥990 饱和块）→ Bayer 平面原地乘增益（**不裁 1023**，uint16 容得下 1023×4）→ 双线性去马赛克（RGGB：`(0,0)=R (0,1)=Gr (1,0)=Gb (1,1)=B`）→ 绿像素 p99.5 归一 → gamma 1/2.2 LUT → libpng 8-bit RGB PNG（压缩级别 3）。
- 参数：`--out FILE`、`--rawfile FILE`、`--target/--tol/--black/--frames/--settle/--warmup`、`--awb gray|off`、`--gain-r/--gain-b`、`--no-ae/--exp/--gain`、`--render FILE`（不碰相机，把已有 RAW 离线重渲染）。

**3) 实测（设备在线，WLAN SSH，boot4 内核/DTB，v32 `mtk-camsv.ko`）**
- `m4-photo --out /home/alarm/shot3.png --rawfile /home/alarm/shot3.raw --frames 60`：
  `start exp=2605 ag=211` → f04 `lum=105.7 ratio=0.962 -> ag=179` → f08 `AE converged lum=102.7` → f09 抓帧；
  `AWB bright blocks(n=400499) R=199.4 Gr=366.7 Gb=365.5 B=288.3 thr=122 -> R x1.836 B x1.270`；`G p99.5=959`；
  `wrote /home/alarm/shot3.png (3264x2448)`；全程 ~0.7 s（9 帧 AE + 渲染约 0.2 s）。
- 另两轮：shot1（ag=512，AWB R x2.095 B x1.253）、shot2（ag=211，R x1.800 B x1.265）也都出图；样张 `out/pecm30-m4e-20261217/shot{2,3}.png` 画面自然，无棋盘/偏色。
- 与主机 Python 原型 `work/m4-photo.py` 对照（同一 RAW、手动同增益）：通道均值 R/G/B = 77.8/85.2/83.3（C）vs 80.7/85.2/84.7（py）。

**4) 踩的坑（都在 C 版初次实现里）**
- 黑电平必须先减再乘增益（否则增益把 +64 也乘了）。
- 增益后**不能裁到 1023**（uint16 可以放到 4092）：裁了高光提前饱和 → 整图偏亮偏色（实测 R 均值 118.8 vs 80.7）。
- tone LUT 索引方向：`index = v*4095/hi`、`t = index/4095`，弄反会整图全白。
- **AWB 选样必须按 2×2 block（空间）**，不能逐采样设阈值：CFA 四通道灵敏度不同，逐采样阈值会让 R 只采到最亮核心、G 采到更大范围 → 算出 R 增益 0.45（反了），画面发绿/发青。

**5) 下一步**：AF（后摄 DW9718TAF → V4L2 `V4L2_CID_FOCUS_ABSOLUTE`；主线 `drivers/media/i2c/dw9719.c` 已支持 `dongwoon,dw9718s`，需 DT 在 i2c2(@0x11d21000) 加 0x0c 节点 + VMCH 供电）；AWB 进阶（按亮度/色温加权、参考 OTP）；分辨率/12-bit；硬件 ISP5.0 CAM_A 主线驱动；IMGO_ERR 根因。

**6) 证据**：`artifacts/pecm30-camera-20261216/m4-2f-photo-device.txt`；`out/pecm30-m4e-20261217/{shot1.raw,shot1-py.png,shot1-c.png,shot2.png,shot3.png}`；程序 `work/m4-photo.c`（原型 `work/m4-photo.py`）。

### 3.38 M4-3：后摄 OV16A10 主线化 + 多缓冲回归修复（DB_EN=0）（2026-12-17 14:30–15:45）

**1) 新驱动 `linux/drivers/media/i2c/ov16a10.c`（~35 KB）**
- compatible `ovti,ov16a10`，I2C 地址 0x36（`i2c2` @0x11d21000）；vendor 初始化表（641 项）+ slim 流表（87 项）由 `work/ov16a10-tables.inc` 生成。
- 单模式 **4608×2992**（slim，VBLANK def 928 / VTS 3920）；4 个 ctrl：`exposure` 8..3912（默认 3912）、`vertical_blanking` 8..29774（默认 928）、`analogue_gain` 256..3840（默认 256）、`link_frequency`（627200000）；`pixel_rate` 100000000。mbus code 声明 `MEDIA_BUS_FMT_SBGGR10_1X10`（接受 SRGGB10/SBGGR10）。
- supplies：avdd=`cam0_vcama`（新，GPIO53 高有效 2.8V，pinctrl `cam0_ldo_pins`）、dvdd=`vcn13`、dovdd=`vcamio`；reset GPIO54（active-low，pinctrl `cam0_pins`，与 GPIO49 mclk 同组）；clk `CLK_TOP_CAMTG`（父 UNIVPLL_192M_D8 → 24 MHz）。Kconfig `VIDEO_OV16A10`（`out/second/.config` 已 `=m`）。
- probe 读 chip id：`OV16A10 chip id 0x561641 detected`；`/dev/v4l-subdev0`=ov16a10、`/dev/v4l-subdev1`=imx355（顺序随绑定顺序变，用名字确认）。

**2) DTS 增补（`mt6853-pecm30.dts`）**
- `cam0_vcama` regulator-fixed、`cam0_pins`、`&i2c2` 下 `ov16a10@36`（4-lane、link-freq 627.2 MHz、`assigned-clocks` CAMTG→UNIVPLL_192M_D8）；
- `&camsv3` 两个 endpoint：`endpoint@0`=imx355、`endpoint@1`=ov16a10，且 `memory-region=<&cam0_cma>`；
- `reserved-memory` 新增 `cam0_cma: cam0-cma@64000000`：**256 MiB**（0x64000000–0x74000000，shared-dma-pool, no-map）。踩坑：128 MiB 不够 4×17.2 MB 的 vb2 缓冲（dma 分配失败）；写 `0x100000000` 会因 reg 截断/"reserved memory is beyond device's set DMA address range" 失败。

**3) `mtk-camsv.c`（M4-3 改动）**
- 多 sensor：`sensors[4]/nsensors/cur_rear`；模块参数 `sensor_name`（默认 `imx355`，可写 `/sys/module/mtk_camsv/parameters/sensor_name`）；`start_streaming` 按名字选 sensor，`ov16a10` 走 `cur_rear=1`：seninf5（偏移 0x4000）/PHY 用新加的 `mt6853_seninf_rear_replay[]`/`mt6853_phy_rear_replay[]`，pktcnt 读 seninf5；probe 遍历所有 endpoint 绑定；`devm_of_reserved_mem_device_init()`。
- **坑**：sysfs 写 `sensor_name` 不要带换行（`echo` 会写入 "imx355\n" 导致匹配失败并回退到 `sensors[0]`）；用 `printf ov16a10 | sudo tee …`，或 `insmod … sensor_name=ov16a10`。

**4) 多缓冲回归及根因修复（本节重点）**
- 症状：后摄接入后回到 boot4 复测，`v4l2-ctl --stream-mmap=4` 与 `m4-ae` 都只有 **buffer 0** 有数据（f00/f04/f08… 有效，其余 0）；旧 `mtk-camsv-v30/v32` + 旧 boot4 DTB/内核/imx355 同样复现 → 与 ov16a10 改动无关，是环境/时序问题（v32 在 00:40 曾 100 帧 0 坏帧、13:15 `m4-photo` 也正常）。
- 单变量定位（临时 `exp_mode` 参数，m4-ae 6 帧，1=TOP_FBC_CNT_SET(0x14)=1、2=在 SOF 中断入队、4=开流后清 DB_EN、8=DB_LOAD_SRC=SOF、32=FBC 写 0x01、64=不写 0x804）：
  - 0（基线）、1、2、8、32 全部仍只有 idx0 有数据（8 部分有效）；
  - **4（清 `MODULE_EN` bit30 DB_EN）= f00..f05 全部 81.5～81.6 → 唯一有效解**。
- 结论：`DB_EN=1`（shadow bank 使能）时写 `IMGO_BASE_ADDR(0x420)` 只落 shadow，要等 DB_LOAD 事件（`DB_LOAD_SRC=0` → P1_DONE）才提交，和"每帧 PASS1_DON 换 base"对不齐（所以就一直是首帧 base）；之前 0x2c=0x11 曾恰好对上，但不稳定（本次复测失败）。清 `DB_EN=0` 后 0x420 直写立即生效：**前摄 3×20 帧（f01..f19）全有效**、后摄 8 帧 f01..f07 全有效（另一次 rear7 4 帧 f00..f03 全部 79.6–79.9）。开流首帧 f00 偶发为 0（sensor 刚起流），与 DB_EN 无关，用户态用 warmup 跳过即可。
- 代码：`start_streaming()` 在 `hw_start` 的 db_toggle 提交完配置之后、`enable_irq` 之前清 `MODULE_EN.DB_EN`（带注释）。`PASS1_DON` 里仍写 0x420 + 0x804 + 0x2c=0x11（保留 FBC 入队，无副作用）。
- 修复后模块 sha256 **`10053beb…`**（设备 `/home/alarm/mtk-camsv-v33-dben0.ko`，已装 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-camsv.ko`；旧版备份 `mtk-camsv.ko.bak-20261217-1630`）。

**5) 后摄实测（boot-rear4：新 DTB + 新两个 ko）**
- 两 sensor 都绑定：`mtk-camsv … bound sensor imx355` / `ov16a10 2-0036: OV16A10 chip id 0x561641 detected` / `bound sensor ov16a10`；`assigned reserved memory node cam0-cma@64000000`。
- `printf ov16a10 > sensor_name` → `using sensor ov16a10 2-0036 (rear=1)`、`sensor format 4608x2992 code 0x300f`、`seninf5 csi2 pktcnt=0x000008d9`；`v4l2-ctl -d /dev/video0 --set-fmt-video=width=4608,height=2992,pixelformat=RG10 --stream-mmap=4 --stream-count=4..8 --stream-to=…` 成功；4/8 帧中除偶尔首帧外**全部非零**（mean≈79.7；stride 5760，每帧 17,233,920 字节）；`frame_done idx=0..3 nz≈1014` 逐帧非零（`artifacts/pecm30-camera-20261217/rear7-dben0.dmesg`）；解码 `rear5-f1.png`（mean 85.94 std 14.91），画面正常（笔记本/桌面）。
- Bayer 相位：诊断模块时期已确认 **后摄 BGGR**（前摄 RGGB，见 §3.27）；主线 `ov16a10.c` 也报 `SBGGR10`。当前 camsv 仍以 `SRGGB10` 调 sensor `set_fmt`（sensor 两个都接受），彩色去马赛克前需按 BGGR 处理（待彩图验证）。
- 踩坑：选错 sensor（sensor_name 带换行 → 回退 imx355）时 4608×2992 被 imx355 clamp 成 3280×2464，camsv 仍按 4608×2992 等帧 → 永不完成，v4l2-ctl 挂住（需 timeout/进程 kill）。

**6) 未完成 / 下一步**
- `m4-ae`/`m4-photo` 目前硬编码 3264×2448 + `/dev/v4l-subdev0`：需要加 `--width/--height/--subdev/--bayer`，对后摄做 AE 收敛（验证 ov16a10 exposure/analogue_gain 生效）→ AWB → 去马赛克（BGGR）出彩照；
- 后摄 AF（DW9718TAF → i2c2 0x0c，`drivers/media/i2c/dw9719.c` 已有 `dongwoon,dw9718s`）、ISP5.0 CAM_A 主线化、把 camsv 的 mbus/fourcc 改成 BGGR 语义；
- `cam0_cma` 256 MiB 偏大（可缩到 ~80 MiB：4×17.2 MB + 余量）；IMGO_ERR(bit16) 根因仍未查（已 masked）。

**7) 证据**
- `artifacts/pecm30-camera-20261217/{rear7-dben0.dmesg,dben0-exp-results.txt}`；`out/pecm30-camera-rear-20261217/{boot-rear1..4.img/,rear4-f0.png,rear5.raw,rear5-f1.png,rear6.raw,front6.raw,rear7.raw}`；`out/pecm30-m4e-20261217/`（前摄旧样张）。

### 3.39 M4-4：后摄 OV16A10 彩色拍照闭环（AE + AWB + BGGR 去马赛克 → PNG）（2026-12-17 16:00）

**1) `work/m4-photo.c` 更新（备份 `.bak-20261217-1610`，设备 `/home/alarm/m4-photo3.c` + `m4-photo3`）**
- 新参数：`--width/--height/--subdev/--bayer rggb|bggr`（默认 3264×2448 / `/dev/v4l-subdev0` / rggb）。
- 曝光/增益范围改为 `VIDIOC_QUERYCTRL` 读取；增益映射按 `analogue_gain.minimum>=256` 自动切换 ov16a10 线性模式（`factor=val/256`，256..3840）或 imx355 模式（`1024/(1024-val)`，0..960）。AE 上限用 `exp_max_arg`（ov16a10 3912 / imx355 2605），与 `m4-ae.c` 一致。
- BGGR 支持：`eff_site(y,x)` 在 BGGR 时把 CFA 相位整体取反（=RGGB 的 y、x 两个奇偶同时翻转，等价于 `site^3`），AWB 亮块统计交换 R/B、通道增益与去马赛克都走这个映射；`--render` 离线重渲染同样支持 `--width/--height/--bayer`。
- 设备端编译：`gcc -O2 -Wall -o m4-photo3 m4-photo3.c -lm -lpng`。

**2) subdev 编号已变（坑）**
- 两个 sensor 都绑 subdev 后：**`/dev/v4l-subdev0`=ov16a10（exp 8..3912，gain 256..3840），`/dev/v4l-subdev1`=imx355（exp 1..2605，gain 0..960）**（`v4l2-ctl -d /dev/v4l-subdevN -L` 确认）。
- 第一次给前摄仍用 `/dev/v4l-subdev0`：QUERYCTRL 读到 ov16a10 范围、3264×2448 被 clamp、AE 到极限（lum 7.3）→ 画面很暗。改 `/dev/v4l-subdev1` 立即正常。

**3) 后摄彩照实测（boot-rear4，`printf ov16a10 | tee sensor_name`）**
- 命令：`m4-photo3 --width 4608 --height 2992 --subdev /dev/v4l-subdev0 --bayer bggr --target 100 --black 64 --frames 30 --out rear_shot.png --rawfile rear_shot.raw`
- 输出：`ctrls: exp 8..3912 gain 256..3840 (linear /256) bayer=BGGR`；`video 4608x2992 fourcc RG10 bpl 5760 size 17233920`；AE：`exp=3912 ag=352`（lum 29.9）→ ag 819 → 1072 → 1179，**~0.5 s 收敛 lum=98.2**（第二次复测 ag=1413，lum=104.3，AWB R x2.374 B x1.273 / G p99.5=365）；AWB：`R=98.5 Gr=233.3 Gb=233.0 B=179.6 → R x2.368 B x1.298`，`G p99.5=319`；输出 `rear_shot.png` 4608×2992（24 MB）。
- 样张观感：笔记本屏（蓝色）、银色机身、墙面、塑料袋、纸巾颜色自然，无棋盘/错相位。
- **BGGR 验证**：同一 raw 用 `--bayer rggb --render` 重渲染得到橙色笔记本 + 蓝紫色塑料袋（R/B 互换），用 bggr 才自然 → 确认后摄 BGGR（前摄 RGGB），与 §3.27/§3.23 诊断阶段结论一致。
- dmesg 仍有 `error status 0x00010000 (frmsize 0)`（IMGO_ERR，已 mask），不影响帧数据。

**4) 前摄回归（`printf imx355 | tee sensor_name`，`/dev/v4l-subdev1 --bayer rggb`）**
- `ctrls: exp 1..2605 gain 0..960 (imx355 1024/(1024-v)) bayer=RGGB`；AE 收敛 `exp=2605 ag=529 (E=5389) lum=97.1`；AWB `R x2.099 B x1.273`、`G p99.5=959`；`front_shot.png` 3264×2448 正常（桌面/显示器/窗帘画面，略偏绿，灰世界 AWB 局限）。说明 m4-photo.c 改动对前摄无回归。

**5) 结论**：前后摄主线 V4L2 驱动 + 用户态拍照工具均能出彩色 PNG；后摄 OV16A10 的 exposure/analogue_gain/AWB/去马赛克全链路闭环。

**6) 下一步**
- 后摄 AF（DW9718TAF → i2c2 0x0c，`drivers/media/i2c/dw9719.c` 已有 `dongwoon,dw9718s`；需 VMCH 供电）；
- camsv 改 mbus/fourcc 为 BGGR 语义（当前仍 `SRGGB10` 调 set_fmt，靠用户态 `--bayer` 纠正相位）；AWB 进阶（色温/参考 OTP）、12-bit；
- `cam0_cma` 256 MiB 可缩至 ~80 MiB；IMGO_ERR(bit16) 根因；ISP5.0 CAM_A 主线驱动。

**7) 证据**
- `artifacts/pecm30-camera-20261217/m4-photo3-rear.log`；
- `out/pecm30-camera-rear-20261217/{rear_shot.raw,rear_shot.png,rear_shot_rggb.png,front_shot.raw,front_shot.png}` 及缩略图 `*_small.png`。

### 3.40 M4-5：后摄 AF VCM（DW9718TAF）主线化 —— DT + 主线 dw9719 + camsv lens 绑定 + `V4L2_CID_FOCUS_ABSOLUTE` 实测（2026-12-17 17:00）

**1) DT（`mt6853-pecm30.dts`，备份 `.bak-20261217-1700`）**
- `&i2c2` 新增 `camera_main_af: dw9718s@c`：`compatible = "dongwoon,dw9718s"`、`reg = <0x0c>`、`vdd-supply = <&mt6360_ldo5>`（VMCH，3.5 V，与无卡槽的 mmc1 共用）。
- `&camsv3` 新增 `lens = <&camera_main_af>;`（本地约定属性）。
- DTB 新 sha `ca2ae111…`；boot 镜像 `out/pecm30-camera-rear-20261217/boot-rear5.img/normal.img`（output sha `39fd395b…`，real_dtb sha `5651ed62…`，kernel 同 `e9bba6e0…` #306）。

**2) 主线驱动 `dw9719.c`（未改动）＋ 配置**
- `linux/out/second/.config` 置 `CONFIG_VIDEO_DW9719=m`；**注意改完必须 `make O=out/second syncconfig`**（`olddefconfig` 不一定刷新 `include/config/auto.conf`，否则 `M=drivers/media/i2c modules` 不编任何东西）。
- 模块：`dw9719.ko` sha `91058c25…`；`mtk-camsv.ko` sha `366d7f53…`（均已装 `/lib/modules/<ver>/kernel/drivers/media/{i2c,platform/mediatek}/`，udev 按 of alias 自动加载）。

**3) `mtk-camsv.c` 改动（备份 `.bak-20261217-1700`）**
- probe：`of_parse_phandle(dev->of_node, "lens", 0)` → `v4l2_async_nf_add_fwnode()` 把 lens 的 i2c 设备 fwnode 加入同一个 notifier。
- `notifier_bound()`：若 `sd->entity.function == MEDIA_ENT_F_LENS` → 记 `bound lens %s` 并只调用 `v4l2_device_register_subdev_nodes()`，**不**进 `sensors[]`（否则会被当成 sensor 参与选择/回放）。
- 这样 lens subdev 进入 camsv 的 `v4l2_device` 并得到 devnode：`/dev/v4l-subdev2`（0=ov16a10、1=imx355、2=dw9719）。

**4) 启动日志（boot-rear5）**
- `dw9719 2-000c: Error writing reg 0x0000: -6`（power_up 的 "jiggle" 首写，驱动注释即预期失败，随后重试成功；每次 resume 都会出现一次，无害）
- `mtk-camsv … bound lens dw9719 2-000c`；`v4l2-ctl -d /dev/v4l-subdev2 -L` → `focus_absolute 0x009a090a (int) min=0 max=1023 step=1 default=0`；VMCH regulator `3500000 enabled`。
- `mtk-camsv … not a sub-device notifier, not creating an ancillary link for 2-000c!` 是 v4l2-async 的无害告警（我们的 notifier 挂在 v4l2_device 上）。

**5) 实测（后摄 4608×2992，关灯暗室 raw mean≈65，固定 exp=3912 ag=1430）**
- 工具 `work/m4-af-sweep.py`（设备 `/home/alarm/m4-af-sweep.py`）：**整个扫描期间持有 `/dev/v4l-subdev2` fd**（`fcntl.ioctl(fd, VIDIOC_S_CTRL=0xc008561c, {0x009a090a, pos})`）——否则 `v4l2-ctl --set-ctrl` 关闭 fd 后 1 s 自动挂起，`dw9719_suspend()` 会把 DAC 从当前值一路降到 0（这是 V4L2 ctrl 结果"没生效"的坑）。
- af3（0→128→…→1023→0，每次等 0.8 s 后抓 3 帧取末帧；全幅去 100 px 边）：
  grad 28.36 / 28.33 / 27.80 / 27.51 / 27.17 / 26.76 / 26.56 / 26.54 / 26.54 → 回 0 为 28.40；
  var(diff) 2031 / 2029 / 1974 / 1942 / 1901 / 1856 / 1835 / 1833 / 1833 → 回 0 为 2036。
  单调下降，回到 0 完全恢复（~10% 方差差）。
- af2 复测同方向（28.75@0 → 26.73@1023）；开机后首次（冷 VCM）首帧 26.72 为 outlier。
- 与 §3.27 诊断模块 DAC 扫描方向一致（0 最锐 = 该场景在远端/∞ 端；768 以后饱和）。暗室 SNR 低，只比亮场景（§3.27 当时 ~1.9×）的响应弱。
- 结论：**主线 VCM 通路打通**（VMCH 供电 → dw9719 probe/init → focus_absolute 控制 → VCM 位移 → 锐度单调响应 → 回位恢复）。

**6) 未完成 / 下一步**
- 对比度 AF 搜索（用户态爬山；需要亮场景 + 近景靶面才有内部峰）；
- AFO 硬件统计在主线 CAMSV 路径未接（诊断模块有 §3.28 的 AFO 依据）；
- 前摄定焦（无马达）；camsv mbus/fourcc 改 BGGR 语义；CMA 缩容；ISP5.0 CAM_A 主线化。

**7) 证据**
- `artifacts/pecm30-camera-20261217/{boot-rear5-lens.txt,af-sweep-rear5.txt}`；
- `out/pecm30-camera-rear-20261217/{boot-rear5.img/,af/af1/af2/af3-*.raw}`；`work/m4-af-sweep.py`。

### 3.41 M4-6：camsv 支持 RG10/BG10 双 fourcc —— RGB/BGGR 语义与 sensor mbus code 对齐（2026-12-17 17:35）

**1) 改动**
- `mtk-camsv.c`（备份 `.bak-20261217-1715`）：
  - 新增 `mtk_camsv_pixfmts[] = { V4L2_PIX_FMT_SRGGB10, V4L2_PIX_FMT_SBGGR10 }`；`enum_fmt` 索引 0/1 分别出 RG10/BG10；
  - `mtk_camsv_fill_fmt()`：只接受 RG10/BG10，其它回落 SRGGB10；
  - `start_streaming()`：按 `camsv->pix.pixelformat` 决定给 sensor 的 mbus code → BG10 用 `MEDIA_BUS_FMT_SBGGR10_1X10` (0x3007)，RG10 用 `MEDIA_BUS_FMT_SRGGB10_1X10` (0x300f)。
  - imx355 的 `set_pad_format` 固定回自身 code（0x300f）；ov16a10 两者都接受并回显请求 code。
- `work/m4-photo.c`（备份 `.bak-20261217-1720`）：`--bayer bggr` 时 `S_FMT` 直接请求 `V4L2_PIX_FMT_SBGGR10`（此前一律请求 RG10，只能靠用户态 `--bayer` 纠相位）。设备端重编 `/home/alarm/m4-photo3`。
- 模块 sha `74b5fd79…`；DTB/boot 镜像不变（仍 `rear5`）。

**2) 实测（boot-rear5 重启后，模块 74b5fd79…）**
- `v4l2-ctl -d /dev/video0 --list-formats` → `[0] 'RG10'`、`[1] 'BG10'`。
- 后摄 `m4-photo3 --width 4608 --height 2992 --subdev /dev/v4l-subdev2 --bayer bggr ...` → `video 4608x2992 fourcc BG10`，dmesg `sensor format 4608x2992 code 0x3007`；AE 收敛 lum=62.8（exp 3912 ag 790），AWB R x2.381 B x1.282，PNG 颜色自然（蓝笔记本/白墙，暗室 AE 后可用）→ `out/pecm30-camera-rear-20261217/rear_shot_bg10.png`。
- 前摄 `--width 3264 --height 2448 --subdev /dev/v4l-subdev1 --bayer rggb` → `fourcc RG10`，dmesg `code 0x300f`，AE 收敛 lum=57.1，正常。

**3) 坑：subdev 编号不稳定（重要）**
- 重启后编号会变：上一次是 0=ov16a10 / 1=imx355 / 2=dw9719；本次重启后是 **0=dw9719 / 1=imx355 / 2=ov16a10**。
- 症状：把 imx355 当 ov16a10 用 → `ctrls: exp 1..2605 gain 0..960` + `AE set exposure: Invalid argument`（请求超出 imx355 范围）。
- 可靠识别：按 ctrl 范围/名字确认 —— ov16a10: exp 8..3912 / gain 256..3840；imx355: exp 1..2605 / gain 0..960；dw9719: `focus_absolute 0..1023`。可用 `for d in /dev/v4l-subdev*; do v4l2-ctl -d $d -L; done | grep -E "exposure|analogue_gain|focus_absolute"`。

**4) 证据**：`artifacts/pecm30-camera-20261217/format-bggr-rear5.txt`；`out/pecm30-camera-rear-20261217/rear_shot_bg10.png`。

### 3.42 M4-7：libcamera（simple + software ISP）与 Plasma Camera 接入（2026-12-17 17:50）

**1) 目标**：给主线 V4L2 相机路径补上 libcamera 支持，并让 Plasma Mobile 的 `plasma-camera` 能用。

**2) libcamera 0.7.2 本地补丁**（主机 `work/libcamera-src/libcamera-0.7.2`，与设备 `~/libcamera-src/libcamera-0.7.2` 同源；完整 diff 见 `artifacts/pecm30-camera-20261217/libcamera/libcamera-0.7.2-pecm30.patch`）

| 文件 | 改动 |
|---|---|
| `src/libcamera/pipeline/simple/simple.cpp` | `supportedDevices[]` 加 `{ "mtk-camsv", {}, true }`（simple pipeline + software ISP，置于 `mtk-seninf` 前）；`generateConfiguration()` 对 swIsp 的 processed 流默认尺寸做 1280×720 上限（按 sensor 纵横比缩放 + `adjustSize` 对齐 step） |
| `src/libcamera/ipa/libipa/camera_sensor_helper.cpp` | 新增 `CameraSensorHelperImx355`（`AnalogueGainLinear{0,1024,-1,1024}`，gain=1024/(1024-val)）和 `CameraSensorHelperOv16a10`（`{1,0,0,256}`，gain=val/256），`REGISTER_CAMERA_SENSOR_HELPER` |
| `src/libcamera/sensor/camera_sensor_properties.cpp` | 新增 `imx355`（unitCellSize 1120×1120）与 `ov16a10` 静态属性（空 testPatternModes/sensorDelays） |
| `src/libcamera/dma_buf_allocator.cpp` | `allocFromHeap()`：`CmaHeap` 分配失败时改试 `/dev/dma_heap/system`（CPU 访问的软件 ISP 输出缓冲可用），成功打 Info 日志 |
| `src/libcamera/software_isp/swstats_cpu.cpp` | `SWSTATS_ACCUMULATE_LINE_STATS(div)` 里把 r/g/b 钳位到 `256*div-1`（10-bit=1023、12-bit=4095）。原因：sensor 偶发输出越界像素（如 820×616 抽到 2998），`yHistogram[yVal*64/(256*256*div)]` 下标越界，Arch 的 `_GLIBCXX_ASSERTIONS` 触发 `std::array<unsigned int,64>` 断言 → 进程 SIGABRT |

**3) 内核模块修正（延续 §3.41 的 `74b5fd79…`）**
- `linux/drivers/media/i2c/ov16a10.c`（备份 `.bak-20261217-1631`）：libcamera 必需的 `V4L2_CID_HBLANK` 在 vendor 该模式（linelength=850 < 4608）无法表达，故新增只读、固定 0 的 HBLANK ctrl。模块 sha `b7d123fe…`（`/home/alarm/ov16a10-hblank.ko` → `/lib/modules/…/ov16a10.ko`）。
- `linux/drivers/media/platform/mediatek/camsv/mtk-camsv.c`（备份 `.bak-20261217-1645`）：`CAMSV_IMGO_XSIZE` 由 `stride - 1` 改为有效字节数 `w * 2 - 1`（stride 按 16 字节对齐；`w*2` 非 8 倍数时旧值会让 DMA 不完成整行 → 0 字节）。修复后 820×616 / 1300×736 / 3264×2448 手动抓 RAW 全部恢复。模块 sha `c796ab99…`（=`~v37-xsize`，已装 `/lib/modules/…/mtk-camsv.ko`）。

**4) 设备端安装 / 依赖**
- 包：安装 `libcamera-ipa`、`libcamera-tools`、`python-jinja/yaml/ply`、`libpisp`（pacman 拉入）等，然后自编译安装：
  ```
  meson setup build --prefix=/usr --sysconfdir=/etc --libdir=lib \
    -Dpipelines=simple -Dipas=simple -Dcam=enabled -Dqcam=disabled \
    -Dgstreamer=disabled -Dlc-compliance=disabled -Dpycamera=disabled \
    -Ddocumentation=disabled -Dtest=false -Dwerror=false -Dbuildtype=release
  ninja -C build -j8 && DESTDIR=$HOME/libcamera-stage ninja -C build install
  sudo cp -a ~/libcamera-stage/. / && sudo ldconfig
  ```
  **注意**：pacman 数据库仍把 `/usr/lib/libcamera*`、`/usr/bin/cam` 记为 stock `libcamera` 包的文件；不要 `pacman -S libcamera` 覆盖（如被覆盖需重装上述暂存）。
- dma-buf heaps：内核 `CONFIG_DMABUF_HEAPS_SYSTEM=m` / `CMA=m` 不自动加载 → 新增 `/etc/modules-load.d/70-dmabuf-heaps.conf`（`system_heap`、`cma_heap`）与 `/etc/udev/rules.d/99-dma-heap.rules`（`SUBSYSTEM=="dma_heap", MODE="0666"`）。已 `udevadm control --reload-rules && udevadm trigger --subsystem-match=dma_heap` 验证权限。
- `plasma-camera 26.12.0`：`pacman -S plasma-camera`（依赖均已满足；不重装 libcamera）。桌面入口 `org.kde.plasma.camera.desktop`。
  - 设备上另留有本地源码构建 `~/plasma-camera-26.12.0`（装过 `cmake`/`extra-cmake-modules`），用于调试；**QML 打进二进制资源，不能直接改 `/usr/share`**。

**5) 实测结果**
- `cam -l`：`1: 'imx355' (/base/soc/i2c@11d22000/imx355@1a)`、`2: 'ov16a10' (/base/soc/i2c@11d21000/ov16a10@36)`。
- `cam -c 1 --capture=3 --file=… --stream role=viewfinder` → 默认 **956×720**-ABGR8888/sRGB，Software ISP Input 1280×720-RGGB-10，出图正常（`out/plasma-camera-20261217/cam-front-default-956x720.png`）。
- `cam -c 2 --capture=2 …` → 默认 **1106×720**-ABGR8888/sRGB，Input 4608×2992-BGGR-10，出图正常。
- 前摄 1920×1080：选 1924×1080 模式，输出正常（6.2 MB ppm）。
- `plasma-camera`（Arch 包 `/usr/bin/plasma-camera`，用 `XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus` 启动）：窗口出现、实时预览前摄正常（`out/plasma-camera-20261217/shot8.png`）；把 `~/.config/plasmacamerarc` 的 `[General] cameraDeviceId=/base/soc/i2c@11d21000/ov16a10@36` 写入后重启，后摄预览正常（`shot11.png`）。测试后已删该配置（默认回前摄）。
- 排查插件/截图工具（留在设备 `/home/alarm/shot.py`）：用 KWin `org.kde.KWin.ScreenShot2.CaptureWorkspace` 单线程写 pipe 会死锁（方法内同步写 >64 KB），需边读 pipe 边等调用返回；截图前要 `qdbus6 org.kde.Solid.PowerManagement … wakeup`（否则 DPMS 关屏截图全黑）。

**6) 两个踩过的坑（已被上面补丁覆盖）**
- CMA 128 MB 被 3276×2464 ABGR8888（32 MB/帧 ×3）撑爆 → `DmaBufAllocator: dma-heap allocation failure for frame-2` + `Unable to create buffer`，随后 `Stream is not part of … active configuration`。→ 默认尺寸上限 + system heap 回退。
- `SwStatsCpu::statsBGGR10Line0` 偶发 `std::array<unsigned int,64>::operator[]` 断言 → SIGABRT（`cam` 与 `plasma-camera` 都可能中招）。→ 像素钳位。

**7) 未完成 / 下一步**
- plasma-camera 的**拍照/录像/UI 内切镜头**未点按验收（需要触摸输入或用户手测）；闪光灯按约定不动。
- 后摄只有 4608×2992 单模式（软件 ISP 输入 27.6 MB/帧，~6 fps，CameraManager 线程近 100% CPU）——后续可考虑给 ov16a10 加 binning 小模式、查 supervisor 线程 CPU 高的原因。
- 前摄 820×616 等小模式帧率异常（~12 fps，DQBUF 阻塞 ~84 ms）未定位。
- 3A：`uncalibrated.yaml`（`imx355.yaml`/`ov16a10.yaml` 缺失），颜色偏绿偏暗；AWB/AE 需标定。
- `ov16a10` 缺 `get_selection/enum_framesizes` → libcamera 报 rectangle ioctl 警告；`imx355` 无 `V4L2_CID_CAMERA_ORIENTATION`/rotation 控制；`No sensor delays` 警告。
- 音频录制：`No audio devices found for recording`（未配置录音源）。

**8) 证据**
- `artifacts/pecm30-camera-20261217/libcamera/libcamera-0.7.2-pecm30.patch`（5 文件完整 diff）；
- `out/plasma-camera-20261217/{cam-front-default-956x720.png,shot7.png,shot8.png,shot11.png}`；
- 设备源码：`~/libcamera-src/libcamera-0.7.2`、`~/plasma-camera-26.12.0`；截图工具 `~/shot.py`。


### 3.43 M4-7b：plasma-camera UI 验收 —— 触摸注入 + 拍照 / 录像 / 切镜头（2026-12-17 17:55）

**1) 目标**：把 §3.42 里“未点按验收”的 plasma-camera UI 补齐（快门、录像、UI 内切镜头）。

**2) 触摸注入工具**（`work/uinput_tap.py` → 设备 `/home/alarm/uinput_tap.py`；证据副本 `artifacts/pecm30-camera-20261217/uinput_tap.py`）
- 纯 ctypes 调 `/dev/uinput`（无 python-evdev）：`EV_ABS`（ABS_X/Y、ABS_MT_SLOT/POSITION_X/POSITION_Y/TRACKING_ID）+ `EV_KEY`（BTN_TOUCH、BTN_TOOL_FINGER）+ **`UI_SET_PROPBIT` `INPUT_PROP_DIRECT`**。
- 踩坑：① 不设 `INPUT_PROP_DIRECT` → udev 给 `ID_INPUT_TOUCHPAD=1`，KWin 当触控板（点击无反应）；② 内核 `struct uinput_setup` 是 `struct input_id id` 在前、`char name[80]` 在后，写反设备名会变 "ap"；③ `UI_DEV_CREATE = _IO('U',1)`（0x5501），误用 `_IOW(...,0)` 会 EINVAL；④ `UI_DEV_SETUP = 0x405c5503`（92 字节）。
- 设备建好后等 2.5 s（udev + KWin 拾取），逐点 tap：`EV_ABS ABS_MT_SLOT 0` → `TRACKING_ID` → `POSITION_X/Y` → `BTN_TOUCH 1` → SYN，80 ms 后 `TRACKING_ID -1` + `BTN_TOUCH 0`。
- 验证方法：`udevadm info -q property` 应为 `ID_INPUT_TOUCHSCREEN=1`；`/proc/<kwin_wayland>/fd` 应出现对应 `/dev/input/eventN`。

**3) 坐标映射**（KWin 6 `src/backends/libinput/connection.cpp::devicePointToGlobalPosition`，摘录 `work/kwin-libinput-connection-20261217.cpp`）
- `TouchEvent::absolutePos(output->modeSize())` 把归一化坐标乘到**原生模式分辨率**（本机 1080×2400），再按输出 transform 旋转、除 scale、加输出原点。本机默认 rotation=8（KScreen right → `OutputTransform::Rotate270`）：`pos=(devicePos.y, modeSize().width()−devicePos.x())`，再 /2。
- 结论：rotation=8 时，注入归一化 (nx,ny) 落在**截图**（2400×1080）的 `(X,Y)=(ny·2400, (1−nx)·1080)`；反之要点截图的 (X,Y)，注入 `(2400·(1−Y/1080), 1080·X/2400)`。
- 临时 `kscreen-doctor output.DSI-1.rotation.none`（竖屏 1080×2400，逻辑 540×1200）时 1:1；测完用 `output.DSI-1.rotation.right` 恢复 8（已恢复）。
- 截图提速：`work/shotraw.py` 用 KWin `ScreenShot2.CaptureWorkspace` 直接落原始 XRGB（1.4 s），主机 `work/convert_shot.py` 转 PNG；原 `shot.py` 逐像素转换要 14 s。

**4) 实测结果**（`/usr/bin/plasma-camera` 26.12.0；启动见 §3.42）
| 项 | 操作 | 结果 |
|---|---|---|
| 拍照（后摄） | Photo 模式点快门（截图 1200,758） | `Took a photo` → 约 7–11 s 后 `saving image to /home/alarm/Pictures/image_0001.jpg`，**1106×720** 59 KB JPEG q50，画面正常（`out/plasma-camera-20261217/ui/shutter-photo-0001.jpg`） |
| 拍照（前摄） | UI 切前摄后再点快门 | `image_0002.jpg` **956×720** 120 KB（`out/.../ui/shutter-photo-0002-front.jpg`）；刚切镜头后立即拍有一次 `Could not save to file … No such file or directory`，重试即成功 |
| 录像 | Video 模式点紫钮开始/停止（截图 1200,758） | `/home/alarm/Videos/video_0001.mp4`：300 KB、13.92 s、1106×720 H.264 High 4:4:4 Predictive yuv444p、13.65 fps、**无音轨**。录制中 UI 有计时（00:00:06）并弹 `The video encoder is struggling to keep up…`（framesDropped 提示），日志反复 `Failed to write packet to file: Invalid argument`；ffmpeg 解出 `missing reference picture / non-monotonic dts`；停录后 `"No HW decoder found"`（预览缩略图解码）；5 s 抽帧正常（`out/.../ui/video-frame-5s.png`） |
| UI 切镜头 | 点快门右侧切换按钮（白块占位图标，中心约截图 (1247,739)；点 (1327,758) 也命中） | journal `Using camera: ".../ov16a10@36"` / `Setting camera to ".../imx355@1a"`；前后摄来回各一次，预览均正常（`ui-12-front-after-switch.png`） |
| 模式切换 | RadioSelector 点 “Video” / “Photo”（截图 (1299,947) / (1107,923)） | 正常切换，录制按钮变紫；回到 Photo 正常 |

**5) 结论 / 下一步**
- 拍照（含 UI 切镜头）达到可用；录像能出文件但时间戳/丢包有问题（未达可用）；拍照有 7–11 s 延迟。
- 需要跟：
  1. 录像：`Failed to write packet to file: Invalid argument` + non-monotonic DTS（怀疑 QVideoFrame 时间戳/帧率与编码器不匹配，或 libcamera 帧时间戳单调性问题）；停录后 `No HW decoder found`。
  2. 拍照延迟 7–11 s（`image.save` 之前的时间花在哪，疑似等待/队列或 EXIF）。
  3. 录音无音轨（`No audio devices found for recording`）。
  4. 图标主题缺 `circular-arrow-shape`/`clock`/`settings-configure` → 按钮渲染为白块（可点）。
- 证据：`artifacts/pecm30-camera-20261217/plasma-camera-ui-test-20261217.log`、`out/plasma-camera-20261217/ui/`、`artifacts/pecm30-camera-20261217/uinput_tap.py`。

### 3.44 M4-8：前摄 30 fps + 软件 ISP AGC 提速 + camsv 非一致缓存/64-bit SWAR + cam0_cma reusable（2026-12-17 21:40）

**1) 目标**：解决 §3.43 遗留的“拍照 7–11 s 延迟”“前摄曝光偏暗”“帧率不足/卡顿”。根因是三处叠加：imx355 720p 模式默认 120 fps（FLL 1306，最大曝光 8.3 ms，室内只能顶满增益 → 噪声大）、simple IPA 的 AGC 收敛太慢（kExpProportionalGain 0.04 / kExpMaxStep 0.15）、camsv 缓冲区是 non-cacheable 且用 32-bit 循环做 `>>4` 处理。

**2) 改动（均已实测）**
- **`imx355.c`**：1284×720 / 1280×720 两个模式 `.fll_def` 1306 → 5224（120 fps → 30 fps），最大曝光 8.3 ms → 33 ms。模块 sha `907fc938c9b4d64b16f53373020689dec00393a6ef7b18e7024ffbd8b8ae6fa5`。
- **libcamera simple IPA `agc.cpp`**：`kExpProportionalGain` 0.04 → 0.20；`kExpMaxStep` 0.15 → 0.40。冷启动 3–4 帧即可收敛（之前 1–2 s 才追到目标）。设备 `/usr/lib/libcamera/ipa/ipa_soft_simple.so` sha `b3874338fc6748f1b601f7f7492c04c90db79b1c0e10058f8193ecd21891f94d`。
- **`mtk-camsv.c`**：`mtk_camsv_buf_finish()` 的 `>>4` 改成 64-bit SWAR 一次处理 4 个 u16：`(w >> 4) & 0x03ff03ff03ff03ffULL`，并跳过非 streaming / 非 DONE / payload 不足的 buffer；MMAP 队列 `allow_cache_hints = 1`，libcamera 用 `V4L2_MEMORY_FLAG_NON_COHERENT`（cached 缓冲）。模块 sha `369e4bfd1e5d27771bd365b25ed28260f59fde0dac0df07820181c7de86bfb0f`。
- **DTS `mt6853-pecm30.dts`**：`cam0_cma` 去掉 `no-map` 加 `reusable`，256 MB 成为设备专用 CMA 池（全局 CMA 变 384 MB），让 non-coherent MMAP 缓冲可从该池分配；libcamera `dma_buf_allocator.cpp` 增加 CMA heap 失败回退 system heap（防止碎片化时整机掉相机）。

**3) 实测**
- 前摄 `cam -c 1 --capture=60`：**30.03 fps** 稳定，Debayer 9.86 ms/frame（`front60.log`）。
- 后摄 `cam -c 2 --capture=120`：多数 30 fps，仍有周期性单帧掉到 10/15 fps（~每 4–5 帧一次），无 DMA/CMA 错误、无 dmesg 异常（`rear120.log`）。
- UI 拍照延迟（注入 tap 时间戳 → 文件 mtime）：前摄 0.17–0.20 s，后摄约 0.39 s（之前 7–11 s）。
- 样张亮度：前摄 mean ≈ [143,150,152]（此前 mean 118 偏暗），后摄 mean ≈ [150,153,159]。
- 镜像：`out/pecm30-camera-front-20261217/boot-cma1/normal.img`（sha `99c931a5…`，real DTB sha `f542cdaa…`）。设备当前由 fastboot `boot` 临时启动。

**4) 证据**：`artifacts/pecm30-camera-20261217/m4-9/{mtk-camsv.diff,imx355.diff,mt6853-pecm30.dts.diff,libcamera-agc.diff,front60.log,rear120.log,boot-cma1-normal.json,photo-*.jpg}`。

### 3.45 M4-9：plasma-camera UI 复测 —— 会话环境修复图标白块；切镜头/拍照复测；前摄噪声与后摄掉帧待解（2026-12-17 21:55）

**1) 图标白块根因（已解）**：通过 SSH 直接起 plasma-camera 时环境里没有 `XDG_CURRENT_DESKTOP=KDE` / `QT_QPA_PLATFORMTHEME=KDE` / `QT_QUICK_CONTROLS_STYLE=org.kde.breeze`。没有 KDE platform theme 时 Breeze 的 symbolic SVG（`fill:currentColor` + `<style>` class 颜色）被渲染成整块白方块（`circular-arrow-shape`、`clock`、`settings-configure`、`photo` 等全是白块）。加上与 plasmashell 相同的会话环境后图标全部正常显示（见 `artifacts/pecm30-camera-20261217/m4-9/ui-after-esc.png`）。已更新 `/home/alarm/launch-pc.sh` 增加这些变量；**从 SSH 启动 plasma-camera 必须带上这些环境**（从 Plasma 启动器启动则自带）。这说明此前的“图标主题缺图标”结论是错的，不需要改 QML 或补图标。

**2) 屏幕“冻结/重影”踩坑**：KWin 的 `qdbus6 org.kde.KWin /KWin org.kde.KWin.queryWindowInfo` 是交互式窗口拾取（会抓输入并等待点击），在无人值守时调用后屏幕停在旧帧（时钟停在旧时间、旧窗口残影叠加在画面里、新窗口的启动瞬时“Camera not available”不刷新）。注入一次 ESC 退出后画面恢复。**不要在无人值守脚本里调用 `queryWindowInfo`**。

**3) UI 复测（带正确会话环境）
- 切镜头按钮（viewfinder 下方右侧第二个图标，物理坐标约 (1343,740) → 注入 (755,604)）可用：点后 journal `Setting camera to "…/ov16a10@36"`，预览由 956×720 变 1106×720，再点切回。第一次 tap 只唤醒屏幕（Plasma 的空闲黑屏会先吃掉一次输入），第二次才生效。
- 拍照与切镜头均正常；`Photo`/`Video` 模式按钮图标正常。
- 屏幕空闲会很快黑屏（约 1 分钟），无人值守时要先注入一次 tap/ESC 唤醒。

**4) 剩余问题（未解）**
- **前摄噪声大**：AGC 实测（`LIBCAMERA_LOG_LEVELS=IPASoftExposure:DEBUG`）在室内稳定在 `exposure≈5000 行(33 ms) + analogue_gain≈8.46×`（gain 903/960 接近上限），属于暗光 + 1.12 µm 小像素；libcamera 没有 sensor 标定 yaml（回退 `uncalibrated.yaml`），也没有空间/时域降噪。plasma-camera 的 5 帧 still capture 只用了 `frames.head()`（第一帧），没有做多帧平均。**下一步优先做 5 帧平均 + JPEG 质量 50→85**。
- **后摄周期性掉帧**（30 fps 中间夹 10/15 fps 单帧），待查 V4L2 缓冲饥饿 / software ISP 负载。
- **录像**依旧不可用（`Failed to write packet to file: Invalid argument`、无音轨）。
- 拍照延迟可进一步从 5 帧降到 1–2 帧（但会失去做多帧平均的机会）。

### 3.46 M4-10：plasma-camera 静帧多帧平均降噪 + JPEG 质量 50→85（2026-12-17 22:10）

**1) 目标**：前摄暗光噪声大（§3.45）。libcamera simple IPA 没有空间/时域降噪，而 plasma-camera 拍照本来就连采 5 帧（`Worker::m_stillCaptureFrames`，为等 AE 稳定），但 `PlasmaCameraManager::processCaptureImage()` 只用了 `frames.head()`（第一帧），其余 4 帧浪费；同时 JPEG 固定质量 50，压缩痕迹明显。

**2) 改动**（`work/plasma-camera-26.12.0/src/plasmacameramanager.cpp`，diff 见 `artifacts/pecm30-camera-20261217/m4-9/plasma-camera-still-avg-q85.diff`）
- `processCaptureImage()`：把 5 帧统一转 `Format_RGBX8888` 做逐像素平均（16-bit 累加），得到 `image`；仅 1 帧时保持原逻辑。加一行 `qDebug() << "still capture frames:" << frames.size()` 便于确认。
- JPEG 质量 `50 → 85`。
- 设备把自编译二进制安装到 `/usr/bin/plasma-camera`（原包备份 `/home/alarm/m4-8/backup-plasma-camera-20261217.bin`），新二进制 md5 `6f973f19ade9c8e7a2ad85d5895aa22b`；`launch-pc.sh` 已带 KDE 会话环境。

**3) 实测**（前摄 956×720，同场景，均 q85 对照：`test-0010.jpg` = 5 帧平均，`test-0011.jpg` = 临时 `if (true)` 关平均）
- 平坦区（桌面白区）5×5 高通残差 std：3.66 → **2.94**（约 -20%）；整图 Laplacian std 35.5 → 32.5；目视噪声略减。
- 拍照延迟未见明显增加（5 帧 @30 fps ≈ 0.17 s，原延迟即由这 5 帧决定；实测总 ~0.2 s）。JPEG 文件 ~65–75 KB → ~150–160 KB。
- `image_0012.jpg` 为安装后的系统二进制所拍（日志出现 `still capture frames: 5`）。
- 证据：`artifacts/pecm30-camera-20261217/m4-9/{test-0010.jpg,test-0011.jpg,photo-front-0012-avg-q85-installed.jpg,ui-final-installed.png,plasma-camera-still-avg-q85.diff}`。

**4) 备注 / 后续**：平均降噪受 JPEG 噪声与帧间微小移动限制；如需更强可加帧数（8–10 帧，延迟 ~0.3 s）或加软件 ISP 空间降噪/标定（CCM、denoise 参数）；前摄在 30 fps 下已是 33 ms 最大曝光 + 8.46× 模拟增益的物理上限，再提升需更长曝光（降帧率）或传感器标定。

### 3.47 M4-11：EGL RG88→GR88 零拷贝导入 + camsv 非一致缓存 flush —— 后摄掉帧与前摄彩条根因修复；UI 拍照/切镜头回归（2026-12-17 23:10 – 2026-12-18 00:05）

**1) 目标**：收尾 §3.44 遗留的“后摄周期性掉帧（30 fps 中夹 10/15 fps 单帧）”与“前摄在 UI 里彩条/花屏”，并把 §3.45/§3.46 之后的 plasma-camera UI 拍照、切镜头、延迟完整回归。

**2) 后摄掉帧根因（libcamera EGL 导入）**
- Panfrost **拒绝 `DRM_FORMAT_RG88`**（`EGL_BAD_ALLOC`）→ libcamera `EGLImage` 导入失败 → 回退 CPU mmap + `glTexImage2D`（~14 ms/帧）+ `glFinish` → 周期性掉帧。
- 实测 Panfrost **接受 `DRM_FORMAT_GR88`**，且通道语义相同（byte0→`.r`、byte1→`.g`；探针 `work/egl-gr88-probe.c`，设备实测 `0x11 0x22` → `.r=0x11 .g=0x22`）。
- 改 `work/libcamera-src/libcamera-0.7.2/src/libcamera/egl.cpp`：`GL_RG` 分支 `DRM_FORMAT_RG88` → `DRM_FORMAT_GR88`（diff `artifacts/pecm30-camera-20261217/m4-11/libcamera-egl-gr88.diff`；备份 `egl.cpp.bak-20261217-2340`）。→ 输入零拷贝导入成功（`IN-CACHE miss(import)` ~0.3 ms，无 `SLOWPATH`）。

**3) 前摄彩条根因（camsv 非一致缓存）**
- 队列用 `V4L2_MEMORY_FLAG_NON_COHERENT`（cached MMAP）；`mtk_camsv_buf_finish()` 的 CPU `>>4 & 0x3ff` 写入后没有清理 cache，GPU 通过 dma-buf 导入读到旧数据；前摄 1.8 MB 帧尤其明显（后摄因大缓冲被挤出而不明显）。
- 对照：去掉 NON_COHERENT（`out/mtk-camsv-coherent-experiment-20261217.ko`）→ 前摄正常，但后摄 120 帧 **~1.8 fps**，所以不能改 coherent。
- 最终：保留非一致缓存，`buf_finish` 末尾补 `dma_sync_single_for_device(camsv->dev, vb2_dma_contig_plane_dma_addr(vb,0), camsv->pix.sizeimage, DMA_FROM_DEVICE)`（diff `camsv-cacheflush.diff`；模块 md5 `231b749f61bcfbfa38551a6e60dc3a5c`，设备已安装/重载 `/home/alarm/mtk-camsv-cacheflush-20261217.ko`；备份 `.bak-20261217-2350`）。
- 当前 `mtk-camsv.c` = unpacked 基线（`.bak-20261217-2320`）+ 该 cache flush；`mtk_camsv debug=0`。

**4) 失败实验（已回滚）**：把 camsv 改成打包 RAW10（CSI2P：`SRGGB10P/SBGGR10P`）帧率/Latency 好，但输出字节不是有效 CSI2P/LE10，图像是竖向彩条；解码/对齐/PAK 配置均未解决 → 回滚到 unpacked（产物留档 `qc-*-packed.raw/png`，勿再用）。

**5) 回归（`cam`，设备已重载模块 + 新镜像 `out/pecm30-camera-front-20261217/boot-cma1/normal.img`）**
| 项 | 命令 | 结果 |
|---|---|---|
| 后摄 | `cam -c 1 --capture=120` | 119 帧 **30.01 fps**，无掉帧（`rear120-clean.log`），~15 ms/帧 |
| 前摄 | `cam -c 2 --capture=60` | 60 帧 **30.03 fps**（`front60-clean.log`） |
| 前摄图 | `qc-front-cacheflush.raw/png` | 无彩条，mean≈[129,127,128]，lap≈22 |
| 后摄图 | `qc-rear-gr88.raw/png` | mean≈[158,153,151]，lap≈24 |

**6) plasma-camera UI 回归（重启后、屏幕已唤醒）**
- **踩坑：DPMS 黑屏期的 KWin 截图是旧帧**（时钟停在 14:32、画面停在上一状态 “Camera not available”）——`sudo python3 /home/alarm/uinput_wake.py` 唤醒后（`bl_power` 4→0，brightness 497）截图即恢复实时。黑屏约 1 分钟发生，无人值守测试前先唤醒。**不是状态机/相机问题**。
- 预览正常（`ui-now.png`，后摄）；点切镜头按钮 → dmesg `mtk-camsv … using sensor imx355 4-001a (rear=0)`，前摄预览正常（`ui-front2.png`）；再点一次切回 `ov16a10` 正常。
- **坐标变更**：当前布局切镜头图标在截图约 **(1354,761)** → 注入 **(709,609)**；旧的 (1247,739) 现在落在快门圆右缘，会误触发拍照（`image_0015.jpg` 即由此产生）。
- 拍照延迟（`uinput_tap_time.py` 的 tap epoch 对文件 mtime）：前摄 **0.28 s**（`image_0016.jpg`，956×720，291 KB，q85/5 帧平均）；后摄 **0.47 s**（`image_0017.jpg`，1106×720）。照片内容正常。
- `pc-dbg.log` 里只有 libcamera 日志：qDebug 写 stderr 被 libc 全缓冲，进程不退出就看不到；不是没执行。

**7) 仍未完成（相机）**：前摄暗光噪声（无 ov16a10/imx355 标定 yaml、无降噪）；录像 mp4 有 H.264 丢包/时间戳告警、无音轨；AF/闪光灯；ov16a10 缺小尺寸（binning）模式（WIP diff：`ov16a10-binned-mode-WIP.diff`）；3A 颜色偏（uncalibrated.yaml）。

**8) 顺带修掉的 plasma-camera 状态机潜在缺陷**：`PlasmaCamera::setActive(true)` 在 `m_state == Ready` 时调用的是 `startCamera()`——而 `startCamera()` 就是 `setActive(true)`，因为 `m_active` 已为 true 会立刻 return，所以 **stop→start 永远起不来相机**（当前 QML 只在 `Component.onCompleted` 调一次 `startCamera()`，所以只表现为潜在缺陷：重进应用或以后加前后台切换就会命中）。改为直接调 `startCameraInternal()`（diff `artifacts/pecm30-camera-20261217/m4-11/plasma-camera-setactive-fix.diff`）。重新编译安装到 `/usr/bin/plasma-camera`（md5 `bd3ad78c5f5f77aba8679f6dda67837a`，原 M4-10 二进制备份 `/home/alarm/m4-11/backup-plasma-camera-20261217-m4-10.bin`）；重启后预览正常（`ui-restart2.raw`），一次快门 `image_0018.jpg` 1106×720 延迟 0.37 s。

**9) 证据**：`artifacts/pecm30-camera-20261217/m4-11/`（`camsv-cacheflush.diff`、`libcamera-egl-gr88.diff`、`rear120-clean.log`、`front60-clean.log`、`pc-ui3-20261217.log`、`qc-front-cacheflush.png`、`ui-now.png`、`ui-front-switch.png`、`ui-front2.png`、`plasma-camera-setactive-fix.diff`、`ui-shutter-photo-rear-0014/0017.jpg`、`ui-shutter-photo-front-0016.jpg`、`ui-image-0015.jpg`）；设备源码 `linux/drivers/media/platform/mediatek/camsv/mtk-camsv.c`、`work/libcamera-src/libcamera-0.7.2/src/libcamera/egl.cpp`。

### 3.48 M4-12a：ISP5.0 主线化准备 —— PM 域/时钟/DT 补齐 + `mtk-isp5` 平台驱动骨架 probe（2026-12-18 10:05–10:35）

**1) 目标**：把诊断模块（`out/pecm30-ispcap-20261215/pecm30-ispcap.c`）验证过的 ISP5.0 通路搬到主线。第一步先让 ISP5.0 的电源域、时钟、寄存器视图（outer/inner）在主线的 genpd/CCF/DT 下可用，并让新驱动能 probe、读写寄存器。

**2) 改动**（均在 `linux/`，备份 `*.bak-20261218-isp5prep`）
- `drivers/pmdomain/mediatek/mt6853-pm-domains.h` + `include/dt-bindings/power/mediatek,mt6853-power.h`：
  - 新增 `MT6853_POWER_DOMAIN_ISP`（sta BIT(12)、ctl 0x330、sram pdn bit8/ack bit12、bus prot = MM_2 bit8→bit9（set 先 bit8 后 bit9，释放反向 `mt6853_isp_bp_clr`））与 `MT6853_POWER_DOMAIN_ISP2`（BIT(13)、0x334、无 bus prot）。枚举 6..13 一并补齐（CONN/AUDIO/MD/CAM/CAM_RAWA/CAM_RAWB/ISP/ISP2）。
- `include/dt-bindings/clock/mt6853-clk.h` + `drivers/clk/mediatek/clk-mt6853-cam.c`：新增 CAMSYS_RAWA/RAWB 门控（LARBX/CAM/CAMTG，寄存器 set 0x4 / clr 0x8 / sta 0x0，父 `cam_ck`；`CLK_CAM_RA_*` / `CLK_CAM_RB_*`），兼容 `mediatek,mt6853-camsys_rawa` / `mediatek,mt6853-camsys_rawb`（复用同一驱动，desc 分开）。
- `arch/arm64/boot/dts/mediatek/mt6853.dtsi`：
  - spm 下新增 `power-domain@MT6853_POWER_DOMAIN_ISP` / `..._ISP2`；
  - 新增 `camsys_rawa@1a04f000` / `camsys_rawb@1a06f000`（`#clock-cells=<1>`、syscon、`power-domains` 指向 CAM_RAWA/B）；
  - 新增 `cam1: isp@1a030000` / `cam2: isp@1a050000`（`compatible="mediatek,mt6853-isp5"`，`reg` 0x10000 = outer 0x8000 + inner 0x8000（驱动内 `base+0x8000`），`interrupts` GIC_SPI 320 / 321，`clocks` = camsys_main{LARB13,CAM,CAMTG,SENINF,CAM2MM_GALS} + camsys_raw{a,b}{LARBX,CAM,CAMTG}，`power-domains` = CAM + CAM_RAW{A,B} + ISP + ISP2）。
- `arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：`&cam1` / `&cam2` 置 okay。
- 新驱动 `drivers/media/platform/mediatek/isp/mtk-isp5.c`（`Kconfig` 新增 `VIDEO_MTK_ISP5`、`Makefile`）：platform driver，映射 outer/inner 寄存器、8 个 `clk_bulk`（larb13/cam/camtg/seninf/gals/raw_larbx/raw_cam/raw_camtg）、irq（`IRQF_NO_AUTOEN`）、runtime PM；probe 里 `pm_runtime_resume_and_get` + 开钟读 `CTL_EN/CTL_EN2/CTL_DMA_EN/CTL_MISC/TG_VF_CON/CTL_RAW_INT_STATUS`（outer 与 inner）后挂起。**尚无 V4L2 节点/vb2 收帧**（下一步）。
- 已知小项：`camsys_rawa/b` 时钟节点带 `power-domains`，但其消费设备（syscon）没有 runtime PM → genpd 里显示 unsupported、`cam_rawa/cam_rawb` 常开。后续给 clk 驱动加 `need_runtime_pm`（或去掉该属性）再收敛；不影响本轮。

**3) 构建 / 启动**
- 内核/DTB 仍用运行基线 O= `out/pecm30-ims-early-20261213/kbuild`（`CONFIG_COMMON_CLK_MT6853_CAMSYS=y`，新增符号默认 `# CONFIG_VIDEO_MTK_ISP5 is not set`）；Image sha `556a75d4…`（未变）、DTB sha `cbb133c9…`。
- `scripts/build-pecm30-dtb-boot.py --kernel …/Image --dtb …/mt6853-pecm30.dtb --output out/pecm30-isp5-20261218/boot2` → `out/pecm30-isp5-20261218/boot2/normal.img`（sha `bcb0c9b1…`）；`scripts/pecm30-boot-ephemeral.sh` fastboot boot 临时启动（内核 `#307`，未刷分区）。
- 驱动模块在 `linux/out/second` 编：先 `.config` 加 `CONFIG_VIDEO_MTK_ISP5=m` → `make olddefconfig` → **`make syncconfig`**（auto.conf 才会更新，否则 `M=… modules` 不编）→ `make M=drivers/media/platform/mediatek/isp modules` → `mtk-isp5.ko` md5 `b48440b9…`，scp 到 `/home/alarm/mtk-isp5.ko`（`sync` 后 insmod）。

**4) 实测（#307 内核 + 新 DTB + mtk-isp5.ko）**
- insmod 成功后 dmesg：
  - `mtk-isp5 1a030000.isp: probe: outer EN=0x0 EN2=0x0 DMA_EN=0x0 MISC=0x80000070 TG_VF=0x0 INT=0x0`（inner 同值）→ 与诊断模块 `pre-replay outer/inner` 读数一致（0x80000070），寄存器映射、clocks、genpd 全部生效；
  - `MT6853 ISP5.0 core registered (irq 225)` / `1a050000.isp … (irq 226)`。
- `pm_genpd_summary`：出现 `isp` / `isp2` 域；probe 里 `pm_runtime_put` 后它们回到 `off-0`（说明 runtime PM 确实能关）；`cam_rawa/cam_rawb/cam` 常开（原因见上）。`clk_summary`：`cam_ra_*` / `cam_rb_*` 6 个门控存在，消费者为 `1a030000.isp` / `1a050000.isp`。
- `rmmod mtk_isp5` 干净；无 error。probe 期 `sync_state() pending due to 1a030000.isp / 1a050000.isp` 属正常（新 consumer 尚未 probe 完时 pmdomain 的 sync_state 等待）。
- 注意：`mt6853-pecm30.dtb` 在 kbuild 树下重新 make 时触发 oldconfig 提示，`.config` 被补上 `# CONFIG_VIDEO_MTK_ISP5 is not set`（其余不变，Image 未变）。

**5) 未完成 / 下一步**
- V4L2 video node + vb2-dma-contig 收帧：把诊断模块的 front（或 rear）配置搬进驱动（`isp_*_replay` + `seninf_*_replay` + `phy_*_replay`，共 ~2700 条寄存器表；先 front 3264×1840）→ 收 RAW 帧（IMGO）→ 再谈 3A（AE/AWB/AF 原型搬到用户态或驱动）、YUV/RRZO、libcamera 接入。
- 主线化前还需要：imx355 增加 3264×1840 模式（或按已有 3264×2448 调几何）、SENINF/PHY 正式驱动（目前仍需快照回放）、`mtk-smi` LARB16/17 支持（诊断里是手写常量）。
- 收尾清理：camsys_rawa/b 时钟节点 power-domain 的 runtime PM 化。

**6) 证据**：`artifacts/pecm30-isp5-20261218/`（`mtk-isp5.c`、`Kconfig`、`Makefile`、`clk-mt6853-cam.c`、`ml-prep.patch`、`boot2-normal.json`、`probe-dmesg.txt`、`probe-sysfs.txt`）。

### 3.49 M4-12b：ISP5.0 主线 V4L2 收帧打通 —— `/dev/video1` 前摄 3264×1840 packed RAW10 单帧/多帧（2026-12-18 10:40–11:10）

**1) 驱动（`mtk-isp5.c`，V4L2 video node + vb2-dma-contig）**
- 节点 `/dev/video1`（`/dev/video0` 仍是 mtk-camsv）：fourcc `V4L2_PIX_FMT_SRGGB10P`（**占位**：实际字节是 MTK le10 打包，不是 V4L2 SRGGB10P 的 MIPI 打包，见 §3.50），3264×1840，`bytesperline=4080`，`sizeimage=7,507,200`；`--stream-mmap=4`。
- `start_streaming`：sensor `set_fmt`(SRGGB10_1X10) → pm_runtime + clk_bulk 开 8 钟 → `camsys_halt` → `mtk_isp5_hw_start()`（SMI/larb13+larb16/sub-common → SENINF + CSI-2 PHY 回放 → CAM_A 回放 2269 条（CTL_EN bit6 清）→ 清 CQ/DMA2/FH，清 CTL_MISC DB_EN → TG stop → `imgo_set`（CTL_DMA_EN=IMGO only，base/offset/XSIZE/YSIZE/STRIDE）→ `db_toggle` → TG start）→ 清 6 个 raw INT bank → `enable_irq` → sensor `s_stream(1)`。
- IRQ：6 个 bank 读清（读即清）；RAW_INT2 bit0 = IMGO_DONE → 当前 `active` buffer `vb2_buffer_done`（timestamp/sequence/bytesused=sizeimage），把队列里下一个 buffer 的 DMA 地址写 `IMGO_BASE_ADDR`；队列空写 `drop_dma` 丢帧。
- `stop_streaming`：`s_stream(0)` → `tg_stop`(锁 DB) → DMA_EN/DMA2/FH 清零 → 等 larb16 不忙 → clk/pm off。
- 调试开关 `debug=1` 打 start/stop 快照（CTL_EN/DMA_EN/MISC/INT/FBC/TG/IMGO）和前 64 次 IRQ 状态。

**2) 多帧卡在第一帧的根因：FBC queue 模式（已修）**
- 现象：`--stream-count=3` 只出 1 帧（文件 7,503,872 B），之后 `RAW_INT2 bit0` 不再出现；`IMGO_BASE_ADDR` 已被 IRQ 换成下一个 buffer，但硬件不写。
- 定位：`FBC_IMGO_CTL1 (0x0e00) = 0x8800` → `FBC_EN`(bit15)=1 + `FBC_MODE`(bit11)=1（队列模式）；`FBC_IMGO_CTL2 (0x0e04)` 回放值 `0x04013233` → `RCNT=0x33, WCNT=0x32, FBC_CNT=1, DROP_CNT=2`。跟踪：每个 SOF 后 WCNT 递增 1，到 `WCNT==RCNT=0x33` 后再无 IMGO_DONE；`FBC_CNT` 1→0，`DROP_CNT` 每帧 +2。即硬件只让 `WCNT<=RCNT` 的帧写入，FBC_CNT 用尽后全部丢帧。
- 原厂补充计数的方式：`libcamdrv_isp.so` `ISP_DRV_CAM::updateFBCModule(ISP_HW_MODULE, E_ISP_CAM_CQ_STT_FBC_CNT)`（VA 0x29280）在 CQ 模块 `mid=0x1b9`（`mIspCQModuleInfo_STT_FBCInfo`，7 项）里对寄存器 **0x30064 → CAM_A+0x64** 置位，7 个 FBC 输出对应 bit `[8,10,9,12,11,7,15]`（索引 0..6）。我们走 direct mode（无 CQ），没有这条每帧补给路径。
- 修复：`hw_start()` 在回放表之后、DB 提交之前写 `FBC_IMGO_CTL1 = 0`（FBC_EN=0）。direct mode 每帧由 IRQ 重写 `IMGO_BASE_ADDR`，不需要 FBC 队列计数。
- 验证：先用单变量模块参数 `fbc1=0` → 3 帧立即全出（22,521,600 B）；驱动内置后 5 帧 37,536,000 B / 10 帧 75,072,000 B / 连续两轮 10 帧各 75,072,000 B，无 hang；逐帧非零（10-bit 平均 321–330）。

**3) 首帧全 0 与 TG_GBERR（顺带修）**
- 关 FBC 后首帧定期全 0。该轮第一拍 `RAW_INT_STATUS=0x61` = `VS_INT_ST(bit0) | TG_GBERR_ST(bit5) | SOF_INT_ST(bit6)`（正常首拍 0x41）。
- 原因：原 `start_streaming` 先 `s_stream(1)+msleep(20)` 再 `hw_start()`（开 TG），TG 在 sensor 帧中间使能 → 抓半帧 → TG_GBERR，该帧 IMGO_DONE 仍会来但 DMA 未写，buffer 全 0。
- 修复：改为先 `hw_start()`（TG 已 armed）→ 清中断/`enable_irq` → 再 `s_stream(1)`，TG 锁到 sensor 的第一个 vsync。验证：首拍回到 0x41，5 帧首帧也有数据；正常帧间隔约 24 ms。新增 `err_stream` 回退路径（disable_irq → hw_stop → 清状态 → clk/pm → return_buffers）。
- 复测：GBERR 并非只出现在改顺序后的首次，同一模块 load 内 stop→start 后再开流，第一拍有时又是 `0x61`（时有时无）。驱动加兜底：IRQ 见 `TG_GBERR` 置 `skip_frame`，随后那次 `IMGO_DONE` 不交 vb2，保持同一 `active` buffer 并把它的 DMA 地址重写 `IMGO_BASE_ADDR`，下一帧再交（`ISP5_INT_TG_GBERR` 也进入 ERR mask 打印）。实测同模块 load 内连续 3 次 streamon/streamoff（每次 `--stream-count=3`，各 22,521,600 B）逐帧非零；新模块 5 帧 5/5 非零。

**4) 构建 / 运行**
- 内核 `#307` + boot3（`out/pecm30-isp5-20261218/boot3/normal.img` sha `029b6d56…`，Image `556a75d4…`，real DTB `6e5dbd4c…`；`pecm30-boot-ephemeral.sh` fastboot boot，不刷分区）。
- 模块：`make -C linux O=$PWD/linux/out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- M=drivers/media/platform/mediatek/isp modules`；`mtk-isp5.ko` md5 `e7b5a87f57c1623beebea65560f65989`（device `/home/alarm/mtk-isp5.ko`）。
- 加载栈与抓帧：`scripts/pecm30-isp5-capture.sh [frames] [out.raw] [extra insmod args]`（rmmod mtk_isp5/mtk_camsv/dw9719/ov16a10/imx355 → insmod imx355/ov16a10/dw9719/mtk-camsv/mtk-isp5 → `v4l2-ctl -d /dev/video1 --set-fmt-video=…,pixelformat=pRAA --stream-mmap=4 --stream-count=N --stream-to=…`）。

**5) 证据**：`artifacts/pecm30-isp5-20261218/`（`mtk-isp5.c`、`mtk-isp5.ko`、`boot3-normal.json`、`isp5-multiframe-dmesg.txt`、`isp5-multiframe-f0.png`、`isp5-multiframe-f1.png`、`pecm30-isp5-capture.sh`、`isp5-first.*`、`isp5-b.*`）；raw 在 `out/pecm30-isp5-20261218/isp5-exp{1,4,6}.raw`。

**6) 未完成 / 下一步**
- 只有前摄 3264×1840 packed RAW10 的 IMGO 一路；无 3A（AE/AWB 仍是用户态原型）、无 RRZO/YUV、无 libcamera ISP5 接入、后摄（ov16a10→CAM_A）未接。
- SENINF/PHY/CAM_A 仍是 Android 快照回放 + direct mode（无 CQ/DB 正式编程）；`mtk-smi` LARB 仍是手写常量。
- v4l2-ctl `--stream-to` 每帧 7.5 MB 写盘，慢时掉帧由 `drop_buf` 吸收（无半帧/错位）。

### 3.50 M4-12c：ISP5 主线路径用户态 3A 拍照闭环（`isp5-photo`）+ 更正 IMGO 打包格式（MTK le10，不是 MIPI SRGGB10P）（2026-12-18 11:15–11:25）

**1) 工具 `work/isp5-photo.c`**（由 `work/m4-photo.c` 改：默认 video `/dev/video1`、subdev `/dev/v4l-subdev2`、3264×1840 RGGB；流程同 camsv 版：连续帧 AE（经 subdev 调 imx355 exposure/analogue_gain）→ 亮块灰世界 AWB → 双线性去马赛克 → p99.5+gamma → PNG）。设备端 `gcc -O2 -o /home/alarm/isp5-photo isp5-photo.c -lm -lpng`。

**2) 实测**（`isp5-photo --width 3264 --height 1840 --subdev /dev/v4l-subdev2 --bayer rggb --frames 30 --target 100 --black 54 --out … --rawfile …`）：
- AE 收敛：lum 70.0 → 86.5 → 94.5 → 97.8 / 99.5（两次复跑一致），**exp=1906 ag=630（E=4954）**；
- AWB 亮块统计 R=166.4 Gr=370.8 Gb=364.5 B=275.0（thr=185）→ **R x2.209 B x1.337**；
- 输出 PNG 3264×1840 画面正常（桌面/塑料袋/椅子/人/风扇/显示器），颜色自然；两次运行结果一致；全程 ~6–15 s（CPU 无 cpufreq 时波动）。
- 注意：subdev 编号变了（mt6853 lard 绑定顺序）：imx355 = `/dev/v4l-subdev2`，ov16a10 = `/dev/v4l-subdev1`，dw9719 = `/dev/v4l-subdev0`（`media-ctl -p` 可查）。

**3) 格式更正（重要）：ISP5 IMGO 输出是 MTK le10 打包，不是 V4L2 `SRGGB10P` 的 MIPI 打包**
- 同一帧（`isp5-exp6.raw`）：按 **le10**（4 像素 10-bit 小端位流：b0…b4 拼 40-bit，像素 k = 位 10k..10k+9）解 → 水平梯度 5.81、mean 72.5、画面干净；按 **MIPI/V4L2 SRGGB10P**（前 4 字节为高位、第 5 字节为 4 个 2-bit 低位）解 → 水平梯度 301.55、mean 321、满是噪声。
- 因此 §3.49 当时贴的 png（MIPI 解码）是错解；本轮已用 le10 重生成 `artifacts/pecm30-isp5-20261218/isp5-multiframe-f{0,1}.png`。驱动 `fill_fmt` 仍固定 fourcc=`V4L2_PIX_FMT_SRGGB10P`（S_FMT 会被覆盖）——这是**名实不符的占位**，和 camsv 是同一历史问题（camsv 那边用 `decode_mtk_raw10.py --layout le10` 约定）。
- 待定/下一步：给 ISP5 节点一个名实相符的 fourcc（mainline 无 MTK le10 的 fourcc），或者把 IMGO 改成 unpacked 16-bit（camsv 现在就是 unpacked 喂 libcamera software ISP），或者在 libcamera 侧加该 packing；三者在接 libcamera 之前必须定一个。

**4) 证据**：`artifacts/pecm30-isp5-ae-20261218/{isp5-photo.c,isp5-photo.log,isp5_shot.png}`；`out/pecm30-isp5-ae-20261218/{isp5_shot.png,isp5_shot2.png,isp5_shot.raw,isp5_shot2.raw}`；`artifacts/pecm30-isp5-20261218/isp5-multiframe-f{0,1}.png`（le10 重解码）。设备端二进制 `/home/alarm/isp5-photo`。

**5) 下一步**：RRZO 2128×1200 输出（降分辨率流）→ YUV/出图路径；把 AE/AWB 变成驱动内或 libcamera IPA（现在还是用户态原型）；libcamera 接 ISP5；后摄 ov16a10→CAM_A。

### 3.51 M4-12d：ISP5 主线双输出 —— 新增 RRZO 2128×1200 第二 V4L2 节点 `/dev/video2`（2026-12-18 11:25–11:45）

**1) 驱动重构（`mtk-isp5.c`）：单 queue → 每端口一个 `struct mtk_isp5_port`**
- 一个 pipeline（sensor → SENINF → TG）喂两个 V4L2 节点：`MTK_ISP5_PORT_IMGO`（`/dev/video1`，3264×1840，`IMGO_BASE_ADDR=0x4820`，`FBC_IMGO_CTL1=0x0e00`）与 `MTK_ISP5_PORT_RRZO`（`/dev/video2` "mtk-isp5-rrzo"，2128×1200 stride 4000，`RRZO_BASE_ADDR=0x4900`，`FBC_RRZO_CTL1=0x0e08`）。
- 每个端口自己一套：`video_device`/`media_pad`/`vb2_queue`/`v4l2_pix_format`（`bytesperline`=stride、`sizeimage`=stride*height：IMGO 7,507,200；RRZO 4,800,000）、`buffers/active/drop_buf/drop_dma/size/sequence/streaming/skip_frame`。`q->drv_priv = port`；ioctl 用 `video_drvdata(file)` = port。
- 硬件启停按引用计数式：**第一个节点 `start_streaming` 启整套**（pm/clk/sensor set_fmt/hw_start/enable_irq/s_stream(1)），第二个节点只拿自己的第一个 buffer 写 base；**仍有一个端口在 streaming 时 `stop_streaming` 只把该端口 base 指到 drop 再交回 buffer**，最后一个端口停才走完整 hw_stop（TG→DMA→larb16 drain→clk off）。
- `hw_start()` 现在一次 arm 两个端口：`CTL_DMA_EN = BIT(0)|BIT(2) = 0x5`；`mtk_isp5_port_set_base()` 同时写 base、FH base（+0x2c）、sec base（+0x58）——后两处快照里还是 Android 物理地址，base 每帧轮转时必须一起改；没排队 buffer 的端口写 drop buffer（所以任意一个节点单独 stream 都不会把数据写飞）。
- **RRZO 的 FBC 同样要清 0**：快照 `0x0e08=0x8800`（FBC_EN+MODE=1 队列模式），不清就是不可解的压缩流（§3.25 结论）；`hw_start` 里按端口 `fbc_reg` 统一 `writel(0)`（0x0e00 与 0x0e08）。
- IRQ：`RAW_INT2 bit0 = IMGO_DONE`、`RAW_INT2 bit2 = RRZO_DONE`（与前摄诊断 `dd=0x105` 的 DMA 端口位一致），两个都进 `mtk_isp5_port_done(port)`；`TG_GBERR` 同时置两个端口的 `skip_frame`。RRZO 的几何（XSIZE 0xf97 / YSIZE 0x4af / STRIDE 0xfa0）直接用前摄快照值，驱动不重写（只有 base 动）。

**2) 实测（设备临时内核 #307，模块 md5 见下；`debug=1`）**
- 单开 RRZO：`v4l2-ctl -d /dev/video2 --set-fmt-video=width=2128,height=1200,pixelformat=pRAA --stream-mmap=4 --stream-count=3` → rc=0、14,400,000 B；IRQ 见 `st[1]=0x4`（RRZO_DONE）。le10 解码（stride 4000，每行前 2660 B）三帧正常画面：mean 140.6/144.7/144.0，四相 [135.7,135.8,145.3,145.5]，逐帧非零 0.86–0.89。
- 双路同时（RRZO 先起 10 帧，1 s 后 IMGO 起 3 帧）：IMGO 22,521,600 B（3 帧）+ RRZO 48,000,000 B（10 帧）都 rc=0 —— 也验证了「IMGO 先停、RRZO 继续」的部分停止路径。
- 反向（IMGO 先起 8 帧，1 s 后 RRZO 起 3 帧）：IMGO 60,057,600 B（8 帧全部拿到）+ RRZO 14,400,000 B；逐帧统计 IMGO 8/8、RRZO 3/3 非零（mean ≈69–72）。
- 回归：同模块 3 轮 IMGO 2 帧 + RRZO 2 帧交替 streamon/streamoff 全成功（各有 15,014,400 / 9,600,000 B）。
- 加载日志：`/dev/video1` 3264×1840 stride 4080、`/dev/video2` 2128×1200 stride 4000 都注册成功；probe dump 见 `RRZO base=… xs=0xf97 ys=0x4af str=0xfa0 FBC_RRZO=0x00008800`。

**3) 仍未定 / 下一步**
- **fourcc 名实不符仍在**（§3.50）：两个节点仍是 `V4L2_PIX_FMT_SRGGB10P` 占位、实际 MTK le10；接 libcamera 前必须定（换 fourcc / 改 unpacked 16-bit / libcamera 加 packing）——RRZO 与 IMGO 的字节打包相同。
- RRZO 尺寸/裁剪目前只用快照几何（2128×1200、居中裁剪与 §3.25 FRAMING 未整理），未做可配置的 RRZO 尺寸。
- 无 3A（AE/AWB 仍是 `isp5-photo` 用户态原型）、无 YUV 出图、libcamera 尚未接 ISP5、后摄 ov16a10→CAM_A 未做。

**4) 证据**：`artifacts/pecm30-isp5-rrzo-20261218/{mtk-isp5.c,mtk-isp5.ko,rrzo-dmesg.txt,rrzo-f0.png,rrzo-f1.png,rrzo-f2.png,decode_rrzo.py}`；`out/pecm30-isp5-rrzo-20261218/{rrzo-3f.raw,rrzo-f*.png,rrzo-both2.raw,imgo-both2.raw}`；脚本 `scripts/pecm30-isp5-rrzo-capture.sh`（新）与 `scripts/pecm30-isp5-capture.sh`（IMGO）。模块 md5 `3476422cce05eb923aeddc4c00efe6fe`。

### 3.52 M4-12e：IMGO 输出格式定案 —— CTL_FMT_SEL IMGO_FMT 字段实测（13 = 10-bit unpacked）+ 默认 `V4L2_PIX_FMT_SRGGB10`（2026-12-18 11:50–12:10）

**1) 背景**：§3.50/§3.51 遗留的"fourcc 名实不符"问题 —— 快照 `CTL_FMT_SEL (0x48) = 0x00081093` 的 IMGO_FMT 字段 bits[8:4] = 9 输出 MTK "le10" 打包（4px/5B），主线没有对应 fourcc。尝试把该字段改成别的值找"unpacked 16-bit"模式。

**2) 字段实测（同一驱动、改 `unpacked`/字段值后各抓 1 帧 RM10/RG10，逐值看输出大小与数值）**

| IMGO_FMT (bits[8:4]) | 结果 |
|---|---|
| 9（快照值） | 10-bit packed le10，7,507,200 B/帧（=4080×1840），旧路径 |
| 0 | **无 IMGO_DONE**（v4l2-ctl 超时、文件 0 B） |
| 12 | 16-bit 容器但数值 = le10 >> 2（有效 8-bit，mean 18.98 vs le10 75.35，p99.5 比 0.254，corr 0.989）→ 不可用 |
| **13** | **16-bit 容器、10-bit 数值（unpacked）**：mean 74.26 vs le10 75.35（同时刻），四相 [69.0,77.7,76.5,74.0] vs [69.5,79.1,77.8,75.0] → 即 `V4L2_PIX_FMT_SRGGB10` |
| 14 | 16-bit 容器、12-bit 数值（mean 301 ≈ 4×） |
| 15 | 16-bit 容器、14-bit 数值（mean 1197 ≈ 16×） |

（与 vendor `MET_Event_Get_BPP()` 的 switch 一致：0/12/13/14/15 都是 "16bpp"，9/16 是 10bpp；只是 12/13/14/15 的数值位深分别不同。）

**3) 驱动改动（`mtk-isp5.c`）**
- 新模块参数 `unpacked`（默认 **1**）：`hw_start` 回放后把 `CTL_FMT_SEL` bits[8:4] 改成 13（基线表仍是快照值，只改这一个字段）；`unpacked=0` 保持快照（旧行为）。
- 端口格式：IMGO `V4L2_PIX_FMT_SRGGB10`、`bytesperline = width*2 = 6528`、`sizeimage = 12,011,520`（16-bit unpacked）；`fill_fmt()` 改用 `port->pix.pixelformat`（之前硬编码 SRGGB10P，会协商成 pRAA + 6528 自相矛盾）；`enum_fmt`/`enum_framesizes` 都按 `port->pix.pixelformat`。
- 结果节点协商：`/dev/video1` = 'RG10' (10-bit Bayer RGRG/GBGB) bpl 6528 size 12011520；`/dev/video2` = 'pRAA' bpl 4000 size 4800000（RRZO 不变，RRZO_FMT bits[3:2] 只有 8/10/12-bit packed，没有 unpacked 模式）。
- `work/isp5-photo.c`：按 S_FMT 协商结果自动识别 `fmt_unpacked`（RG10/SRGGB10 等 → 只取 u16 低 10 位；pRAA → 原 le10 解码）。

**4) 实测**
- 10 帧 IMGO RG10：120,115,200 B，`--stream-mmap=4 --stream-count=10` 全程 347 ms（含启动；约 29–30 fps 以上），十帧 mean 75.0、四相 [69.3,78.7,77.4,74.7] 一致、逐帧非零。
- `isp5-photo`（更新后）AE/AWB 闭环：AE 收敛 lum=97.7（exp=1906 ag=674，E=5576），AWB R x2.221 B x1.346，3264×1840 PNG 正常 —— 与 §3.50 le10 时的数值（lum 97.8/99.5、2.209/1.337）一致，证明 unpacked 数据与 le10 同尺度。
- 双路同时（RRZO pRAA 20 帧 + 插播 IMGO RG10 5 帧）：imgo 60,057,600 B（5×12,011,520）、rrzo 96,000,000 B（20×4,800,000），都 rc=0。
- `unpacked=0` 回归：仍为 pRAA 7,507,200 B/帧 le10（旧路径不变）。

**5) 影响 / 未完成**
- IMGO 带宽/内存翻倍（12 MB/帧 vs 7.5 MB），实测 30 fps 无压力。
- **RRZO 仍是 le10 打包**（`pRAA` 占位，四相/解码同 §3.51）：libcamera 要接 RRZO，要么在 libcamera 里加 MTK le10 packing（V4L2PixelFormat 扩展），要么再找 RRZO 的 unpacked 方式（FMT_SEL bits[3:2] 目前只看到 8/10/12 三档）。
- 无 3A（仍是用户态 `isp5-photo`）、无 YUV、libcamera 未接 ISP5、后摄 ov16a10→CAM_A 未做。

**6) 证据**：`artifacts/pecm30-isp5-rrzo-20261218/`（`mtk-isp5.c`、`mtk-isp5.ko`、`u16-photo.png`、`decode_rrzo.py`、`rrzo-dmesg.txt`）；`out/pecm30-isp5-rrzo-20261218/{cmp-le10.raw,cmp-16.raw,fv-13.raw,fv-14.raw,fv-15.raw,u16b.raw,raw16b.raw,...}`；`work/isp5-photo.c` 已改。

### 3.53 M4-12f：YUVO（P1 direct YUV）排查无果（暂关节点）+ 发现 CAM_A 卡死态并加 `CTL_SW_CTL` 软复位修复（2026-12-18 12:10–13:15）

**1) 背景 / 更正**：上一轮把 `st[1]=4` 误当成 YUVO_DONE。IRQ 日志 `irq st: st[0] st[1] …` 是十六进制，`st[1]` = `RAW_INT2_STATUS(0x114)`：bit0=IMGO_DONE、bit2=RRZO_DONE(0x4)、**bit4=YUVO_DONE(0x10)**。实际日志里 `st[1]` 只有 `0x1` / `0x4`，**从来没出现 0x10** —— 与 `/dev/video3` 超时 0 字节一致：YUVO 从未产生 DONE。即使只开 `/dev/video3`，`hw_start` 也会把 3 个端口的 DMA_EN 都置位（drop buffer），所以能同时看到 IMGO/RRZO 的 done 位。

**2) YUVO 实验（全部否定，驱动里临时加了 `ctl_en_or / ctl_en2_or / ctl_en3_or` 参数，测完已删）**
- 只把 `INT2_EN` 的 bit4 置位（快照 `INT2_EN=0x000bf385` 只使能了 bit0/bit2 → 提交前 OR 成 `0x000bf395`）：仍无 0x10。
- **CTL_EN 所有 0 位单比特扫**（bit 4,16,21,22,23,27,28,29,30,31）、**CTL_EN2 0 位**（0,1,2,4,5,6,9,17,22,23,24,26,30,31）、**CTL_EN3 0 位**（0,5,7,8,9,10,11,14,18,20,25,26,27,29,30,31）：全无 YUVO_DONE、无 TG_ERR。
- 三个寄存器组合全置（`CTL_EN=0x0f9fffbf / EN2=0x3a3dfd88|… / EN3=…`）：仍无。
- 几何寄存器写入可回读（`0x49ec/0x49f0/0x49f4` → 0x4ff/0x1df/0x500）；YUVO 的 CON/CON2/CON3/DRS 就是 vendor `ISP_ConfigDMAControl` 的 "YUVO 640" 默认（0x80000280/0x014000f0/0x00a00050/0x81aa015a）。
- 结论：**不是 CTL_EN/EN2/EN3 模块门控、不是 INT2_EN 使能、不是几何不可写**。根源应是 P1 direct YUV 还缺一整套 vendor HAL 的 YUV 域模块 CQ 配置（demosaic/CCM/GGM/…），而 **Android 前摄预览快照根本没开 YUVO**（`49e0` 行全 0、`CTL_DMA_EN=0xbf385` 无 bit4），没有可回放的 P1-YUV 快照；DIP(P2) 是 `0x1502xxxx` 的另一套硬件，不是这里。
- 处置：新增模块参数 **`yuvo`（默认 0）** —— 不注册 `/dev/video3`（不再向 libcamera/cam 暴露坏节点）；`yuvo=1` 可恢复实验。`struct mtk_isp5_port` 加 `registered` 标志，`hw_start` 的 geometry/base/DMA_EN/FBC/INT2_EN 循环都跳过未注册端口。

**3) 意外收获：CAM_A 卡死态 + 软复位修复（重要）**
- 现象：YUVO 实验做完后 `rmmod/insmod`，连 **M4-12e 已知可用的 2 端口模块**也抓不到帧：`TG_VF_CON.VF_EN=1`、`CTL_EN=0x071effaf`、`DMA_EN=0x5`，但 **一个中断都没有**（`/proc/interrupts` 225 号不涨，`RAW_INT/RAW_INT2` 读完都是 0），`TG_FRMSIZE_ST=0`；`TG_INTER_ST=0x105`（正常抓帧时是 `0x103/0x203`）。传感器本身没问题（同一时刻 camsv+imx355 能正常出 3264×2448 帧，`seninf3 csi2 pktcnt` 有数；寄存器/供电 runtime PM 也正常）。
- 根因：CTL_EN 等扫描过程把 **CAM_A 流水线状态机弄卡**；`hw_start` 的 2269 条快照回放只恢复配置寄存器，不能把卡住的状态机复位。vendor `ISP_Reset()`（`camera_isp.c:2874`）是对 `CAM_REG_CTL_SW_CTL (0x7c)` 写 `0 → 1 → 轮询 bit1==2 → 4 → 0`。
- 修复：驱动加 `mtk_isp5_sw_reset()`，`hw_start()` 在 SENINF/PHY 回放之后、CAM_A 回放之前调用（`CTL_SW_CTL` 同 vendor 序列，100 次×100 µs 轮询，超时打 warning）。
- 实测（模块 md5 `d5e168f2922f19ae1d9bf15f3d61cb19`）：修复后 `/dev/video1` 连续 3 次 1 帧（每次 12,011,520 B）、再 `rmmod/insmod` 后第 4 次也成功；`/dev/video2` 2 帧 9,600,000 B 正常；`INTER=0x103`，`irq st` 回到 `41/2/0->1/34000->4` 的已知正常序列；无 soft reset timeout。默认 `/dev/video1,2`（无 video3）；`yuvo=1` 时出现 `/dev/video3`。
- 附带清理：删掉 `ctl_en_or/ctl_en2_or/ctl_en3_or` 三个诊断参数（`work/mtk-isp5.c.bak-20261218-yuvo2` 是本会话开始的 3 端口版备份）。

**4) 仍未完成 / 下一步**
- YUVO 未通（需要 Android 侧 P1-YUV/FD 模式的 ISP 快照，现在无 USB/adb 切不了 Android）。
- libcamera 未接 ISP5（`simple` pipeline 只认 `mtk-camsv`）；3A 仍是用户态 `work/isp5-photo.c`；后摄 ov16a10→CAM_A 未做。
- **建议下一步**：libcamera simple pipeline 加 `mtk-isp5`（IMGO 已是 `V4L2_PIX_FMT_SRGGB10` unpacked，直接喂 software ISP），或把 AE/AWB 搬进 IPA；再做 SENINF/PHY/CAM_A 快照回放的主线化。

**5) 证据**：`artifacts/pecm30-isp5-yuvo-20261218/`（`README.md`、`yuvo-dmesg.txt`、`swreset-fix-dmesg.txt`、`mtk-isp5.c.diag`、`mtk-isp5.ko.diag`、`mtk-isp5.c`、`mtk-isp5.ko`）。

### 3.54 M4-12g：sensor 实体并入 ISP5 media graph（2026-12-18 13:20–13:45）

**1) 问题**：一个 media entity 只能属于一个 media device。imx355 subdev 是 camsv 的 async notifier 先注册的（`sd->v4l2_dev` = camsv 的 v4l2_device，实体在 `/dev/media0`），ISP5 的 notifier 走的是 "shared subdev" 分支，只拿指针；所以 `/dev/media1` 里只有 `mtk-isp5`/`mtk-isp5-rrzo` 两个 video 实体、没有 sensor。libcamera simple pipeline 必须**在同一个 media device 里**从 `MEDIA_ENT_F_CAM_SENSOR` 实体沿 link 走到 `MEDIA_ENT_F_IO_V4L`（`SimpleCameraData` BFS），因此要把它并进 ISP5 的 graph。

**2) 改动（`mtk-isp5.c`、`mtk-camsv.c`）**
- `mtk_isp5_notifier_bound()`：sensor（`MEDIA_ENT_F_CAM_SENSOR`）实体若 `graph_obj.mdev != &isp->mdev`：先 `media_device_unregister_entity(sen)`（跨 mdev 时移除），再 `media_device_register_entity(&isp->mdev, sen)`；随后 `media_create_pad_link(sen, 0, &ports[IMGO].vdev.entity, 0, MEDIA_LNK_FL_ENABLED)`。**先建 IMGO 的 link**（BFS 顺序先撞到 video1）；RRZO 节点暂不 link。非 sensor 的 subdev（lens）只记指针。
- `mtk_camsv_notifier_bound()`（防护）：只有 `sd->entity.graph_obj.mdev == &camsv->mdev` 才 `media_create_pad_link`，否则打日志跳过（防止 camsv 后绑定时建跨 mdev 的 link）。

**3) 实测**
- insmod 后 dmesg：`moving sensor entity imx355 4-001a from MT6853 CAMSV to the ISP5 media graph`。
- `/dev/media1`：`mtk-isp5`(pad0 SINK) ← `imx355 4-001a` pad0 [ENABLED]；`mtk-isp5-rrzo` 无 link；sensor 实体在 media1。
- `/dev/media0`：`mtk-camsv` ← `ov16a10 2-0036` [ENABLED]（imx355 已移走）。
- 抓帧回归：`/dev/video1` 1 帧 12,011,520 B rc=0；`/dev/video0`(camsv, ov16a10 rear) 1 帧 15,980,544 B rc=0。
- 重载回归：`rmmod mtk_isp5 → rmmod mtk_camsv → insmod mtk-camsv → insmod mtk-isp5` 后仍是 media1 含 sensor（camsv 重新 bound 后 isp5 再移一次）；模块 md5 `mtk-isp5.ko c99e2eb7908fabf71cd401fdb4c309b2`、`mtk-camsv.ko e0ee1fe4920e2c35c14f164c2b972ee2`。

**4) 后果 / 下一步**
- 前摄 imx355 从 camsv 的 media0 消失 → 现有 libcamera `mtk-camsv` simple 路径只剩后摄 ov16a10（前摄 camsv 路径结束）；ISP5 已是前摄的唯一 graph。
- 下一步：libcamera `simple.cpp` `supportedDevices[]` 加 `{ "mtk-isp5", {}, true }`，重建并部署；`locateSensors`/BFS 会得到 sensor→video1（IMGO RG10 unpacked）→ software ISP 管线。之后再谈 RRZO 第二流（需加 link/选流）与 AE/AWB IPA。

**5) 证据**：`artifacts/pecm30-isp5-media-graph-20261218/`（`README.md`、`media1-topology.txt`、`media0-topology.txt`、`mtk-isp5.c/.ko`、`mtk-camsv.c/.ko`）。

### 3.55 M4-12h：ISP5 接入 libcamera simple pipeline（2026-12-18 13:45–14:15）

**1) 问题 A — 只搬 entity 不够，subdev 的 interface 还在 media0**
- 现象：`cam -l` 报 `CameraSensor camera_sensor_raw.cpp:180 imx355 4-001a: unsupported entity type (1) or function (0x00020001)` + `Failed to open V4L2 device ''`。
- 根因：libcamera 的 `MediaEntity` 取自 media v2 topology 的 `media_v2_interface` 列表。`/dev/v4l-subdevN` 的 devnode/interface（intf_devnode + `media_create_intf_link(entity, intf)`）是 `v4l2_device_register_subdev_nodes()` 在所属 `v4l2_device->mdev`（camsv 的 `/dev/media0`）上建的；`media_device_unregister_entity() + media_device_register_entity()` 只搬 entity/pads，不搬 devnode/interface → media1 里的 imx355 实体变成了 `Type::MediaEntity` 而不是 V4L2 subdev。
- 修复（`mtk-isp5.c` `mtk_isp5_notifier_bound()`）：sensor 若 `sd->v4l2_dev != &isp->v4l2_dev`：
  1. `v4l2_device_unregister_subdev(sd)` —— 从旧 mdev 移除 entity/links，并注销旧 devnode（其 interface 由 `v4l2_device_release` → `media_devnode_remove(intf_devnode)` 清掉）；
  2. `__v4l2_device_register_subdev(&isp->v4l2_dev, sd, sd->owner)` —— 把 entity 注册进 media1（`v4l2_device_register_subdev()` 宏不行，见问题 B）；
  3. 之后**无条件** `v4l2_device_register_subdev_nodes(&isp->v4l2_dev)` —— 在 media1 上建 `/dev/v4l-subdevN` + interface link（已存在则 no-op，覆盖 isp5 先 bind 的情况）。
- camsv 后 bind 时 `sd->entity.graph_obj.mdev != &camsv->mdev`，其 `notifier_bound` 只把 sd 记进 sensors[]，不建 link、也不在 media0 建 node。
- 实测：`media-ctl -p -d /dev/media1` 中 imx355 实体有 `device node name /dev/v4l-subdev0`（重启后编号会变）；`cam -l` → `1: 'ov16a10'`、`2: 'imx355'`。

**2) 问题 B — sd->owner 悬挂（本次踩到并已修）**
- 改用宏 `v4l2_device_register_subdev(&isp->v4l2_dev, sd)` 时，它把 `THIS_MODULE` 传进 `__v4l2_device_register_subdev()`，写入 `sd->owner = &__this_module(mtk_isp5)` 且 `sd->owner_v4l2_dev=true`。
  之后 `rmmod mtk_isp5` 不会清 `sd->owner`；重载时 v4l2_async 用 `__v4l2_device_register_subdev(v4l2_dev, sd, sd->owner)` → `try_module_get(sd->owner)` 访问已卸载模块内存 → **oops**。
- 修法：传 `sd->owner`（即原来的 NULL，i2c subdev 没设 owner）而不是 THIS_MODULE。Async 核与手工迁移路径就一致了。

**3) 问题 C — imx355 暴露 15 个模式，simple pipeline 选到 ISP5 不支持的**
- 现象：`cam -c 2 --stream role=viewfinder` → `Unable to configure capture in 1280x720-RG10 (got 3264x1840-RG10/RAW)`。
- 根因：simple pipeline 的 `tryPipeline()` 里 `config.captureSize = format.size`，而 `setupFormats()` 对 `MEDIA_ENT_F_IO_V4L` sink **不调 setFormat**，所以 captureSize 取的是 sensor mode 尺寸；ISP5 的 `try_fmt/s_fmt` 忽略请求尺寸、固定 3264x1840。
- 修复（`imx355.c`）：新增模块参数 **`mode_index`**（int，默认 -1=全部）：`enum_frame_size`、`set_pad_format`、`start_streaming`、`init_controls`、`entity_init_state` 都只看 `supported_modes[mode_index]`。
  当前加载 `mode_index=3`（=3264x1840 前摄模式）。已写 `/etc/modprobe.d/imx355-mode.conf` 并把模块装进 `/lib/modules/.../drivers/media/i2c/`（+depmod）。

**4) 问题 D — CMA 不够：`Not enough buffers provided by V4L2VideoDevice. Wanted 4, got 3`**
- 根因：4×12 MiB MMAP 缓冲从全局 CMA 分配失败（dmesg `cma: __cma_alloc_frozen: reserved: alloc failed, req-size: 2933 pages`；128 MiB 全局 CMA 已碎片化），而 256 MiB 的 `cam0_cma`（shared-dma-pool）只挂给了 camsv。
- 修复：`mtk-isp5` probe 加 `of_reserved_mem_device_init(dev)`（有 memory-region 时用它）；无 memory-region 时 fallback `of_reserved_mem_device_init_by_idx(dev, of_find_compatible_node("mediatek,mt6853-camsv"), 0)` 借同一个 `cam0_cma`。
  实测 dmesg `mtk-isp5 ... assigned reserved memory node cam0-cma@64000000`。DT 也给 `&cam1` 加了 `memory-region = <&cam0_cma>;`（下次新 DTB 生效，当前走 fallback）。

**5) libcamera 侧**
- `simple.cpp` `supportedDevices[]` 加 `{ "mtk-isp5", {}, true }`（与已有的 `mtk-camsv` 并列）；已 `ninja -C build && DESTDIR=~/libcamera-stage ninja -C build install && sudo cp -a ~/libcamera-stage/. / && sudo ldconfig`。
- 说明：绝大多数软件不直接读 `/dev/media0`——libcamera 按 udev 枚举 `/dev/media*` 再按 driver 名/拓扑匹配；`/dev/media0` 只是 camsv 的 graph，`/dev/media1` 是 ISP5 的 graph；谁被选中由 driver 名决定，不是固定节点号。

**6) 实测（#307，模块 md5 见下）**
- `cam -c 2 --stream role=viewfinder --capture=3 --file=…`：`Input 3264x1840-RGGB-10 stride 6528` → 输出 `1274x720-ABGR8888/sRGB`，`seq 0/1/2`，~40.9 fps，3,686,400 B/帧；样张见 `viewfinder-1274x720.png`（未标定 AWB 偏绿，IPA fallback `uncalibrated.yaml`）。
- `cam -c 2 --stream role=raw --capture=2`：3264x1840 SRGGB10/RAW，40.9 fps，12,011,520 B/帧。
- 后摄回归：`v4l2-ctl -d /dev/video0` 仍 15,980,544 B/帧正常。
- 重载回归：camsv/isp5 各种 rmmod/insmod 次序均正常（含单独重载 camsv）。
- 已知问题 1：前摄 ISP5 + 后摄 camsv **同时** streaming 会卡住 —— 前摄跑 ~6 帧停、后摄无帧；各自单独正常，停掉再起立即恢复。疑似共享 SENINF/CSI-PHY/时钟冲突（非本轮目标，记待查）。
- 已知问题 2：软件 ISP 无 imx355.yaml → AWB 偏绿、无降噪。

**7) 事故与设备当前状态（重要，需人工恢复）**
- 验证 “isp5 先 bind” 次序时触发问题 B 的 `sd->owner` 悬挂 bug：`insmod mtk-isp5` 在 `v4l2_async` 的 `try_module_get(sd->owner)` oops → 模块停在 `MODULE_STATE_COMING`（`/proc/modules` 标 `Loading`、refcnt 1、`rmmod` in use；`CONFIG_MODULE_FORCE_UNLOAD=n`）→ 无法卸载，只能重启。
- 重启前已把**修复后的模块装进 `/lib/modules`**（imx355.ko `2dbe04100a62e1f2944a5cae13cd9b12`、mtk-camsv.ko `e0ee1fe4920e2c35c14f164c2b972ee2`、mtk-isp5.ko `14260de805d1c89c40247aca96c39bde`，`depmod -a`）+ `/etc/modprobe.d/imx355-mode.conf`，`systemctl reboot`。
- boot 分区一直是原厂 Android（从未刷入 Linux），所以手机现在**在 Android**：`192.0.2.159` 仍能 ping（Wi-Fi 有连）但 22 关闭；目标机 USB 未接主机。
- **恢复（已完成）**：目标机 USB 接入后 `adb -s PECM30TEST000001 reboot bootloader` → `fastboot boot out/pecm30-isp5-20261218/boot3/normal.img`（#307 临时启动，未刷分区）。
  启动后 udev 按 OF alias 自动加载 imx355(mode_index=3)/mtk-camsv/mtk-isp5（dmesg：camsv 先 bound ov16a10/imx355，isp5 再 `moving sensor imx355 ...` 迁移），`cam -l` 列出 ov16a10 + imx355，viewfinder 40.7–40.9 fps。
  另在实机验证：`rmmod mtk_isp5 mtk_camsv` 后 **先 insmod mtk-isp5 再 insmod mtk-camsv**（isp5-first：isp5 直接 `bound sensor imx355`，media0 上建 imx355 devnode）正常、之后 `rmmod mtk_isp5; insmod mtk_isp5` 重载也不再 oops（sd->owner 修复生效）；节点编号随装载次序变化（media0/media1、video0/1/2、subdev0/1/2）但 libcamera 按 driver 名发现，不受影响。
  证据：`artifacts/pecm30-isp5-libcamera-20261218/recovery-after-reboot.txt`。

**8) 证据**：`artifacts/pecm30-isp5-libcamera-20261218/`（`README.md`、`mtk-isp5.c/.ko`、`imx355.c/.ko`、`simple.cpp.diff`、`m1.txt`、`camlist.txt`、`camvf.txt`、`camraw.txt`、`dm.txt`、`viewfinder-1274x720.png`、`front-raw-3264x1840-preview.png`、`vf-frame2.raw`、`front-raw-3264x1840.raw`）。

### 3.56 M4-12i：plasma-camera 前摄预览"黑屏"排查收尾（实为 DPMS 关屏）+ 调试代码清理（2026-12-18 14:30–15:40）

**1) 现象与排查**
- §3.55 之后 plasma-camera 启动后前摄预览全黑（或 "Camera not available"），而 `cam -c 2 --stream role=viewfinder` 正常 40.9 fps。
- 给 `worker.cpp`/`plasmacameramanager.cpp`/`softwareviewfinder.cpp`/`Viewfinder.qml` 加 `[DBG]` 日志后确认：
  - 帧流正常：`requestNextFrame`/`processRequestDataAndEmit`/`processViewfinderFrame` 周期触发；
  - `QVideoSink::setVideoFrame()` 后 `videoFrame().isValid()==true`（1274×720）、`rhi != nullptr`；
  - `GraphicsInfo.api == 3`（OpenGL）→ `Viewfinder.qml` 走 `VideoOutput`（不是 `SoftwareViewfinder`，所以 `SoftwareViewfinder::setImage` 从来没被调用）。
- **真正原因是屏幕 DPMS 被关**：`/sys/class/drm/card0-DSI-1/dpms = Off`、`/sys/class/backlight/14013000.dsi.0/bl_power = 4` → 截图全黑（`shot.py` 自然也是黑图），导致"VideoOutput 不刷新"的误判。dpms=On 后预览/拍照都正常。

**2) 恢复与踩坑**
- 试过 `kscreen-doctor output.DSI-1.enable`、写 dpms sysfs、uinput tap、`SimulateUserActivity` 均未能唤醒。
- 误操作 `systemctl --user restart plasma-kwin_wayland.service`：sddm greeter 介入，KWin 以 `--wayland-fd` 嵌套模式重启（`No backend specified, automatically choosing Wayland`），plasmashell 崩溃/超时。
- 有效恢复：`systemctl --user stop plasma-workspace-wayland.target plasma-kwin_wayland.service plasma-plasmashell.service plasma-kded6.service plasma-powerdevil.service; systemctl --user unset-environment WAYLAND_DISPLAY; systemctl --user reset-failed; sudo -n systemctl stop sddm; sudo -n systemctl start sddm` → sddm autologin → startplasmamobile → kwin_wayland --drm（dpms 回到 On）→ plasmashell 正常。
- 教训：不要 `systemctl --user restart plasma-kwin_wayland.service`；不要往 `systemctl --user` 环境塞 `WAYLAND_DISPLAY`（会让 kwin 选嵌套 Wayland 而不是 DRM）；重启会话用 `sudo systemctl restart sddm`。另：`/tmp/.X11-unix` 缺失会挡 XWayland，`sudo mkdir -p /tmp/.X11-unix && chmod 1777`。

**3) 恢复后验证**
- dpms=On 下启动 plasma-camera（`~/.config/plasmacamerarc` cameraDeviceId=/base/soc/i2c@11d22000/imx355@1a，前摄 ISP5）：预览正常、拍照正常；截图 `out/pc-clean1.png`（2400×1080：预览画面 + 快门/Photo/Video 控件）。
- 结论：VideoOutput/GLES 路径正常，之前"VideoOutput 不刷新"是黑屏误判。

**4) 调试代码清理 + 主机/设备源码同步**
- 设备 `/home/alarm/plasma-camera-26.12.0` 残留本轮 `[DBG]` 修改（worker.cpp、plasmacameramanager.cpp、softwareviewfinder.cpp、Viewfinder.qml），已备份 `plasma-camera-26.12.0.bak-dbg`。
- 用主机 `work/plasma-camera-26.12.0`（干净版，含 M4-10 的 5 帧平均 + JPEG q85）覆盖设备源码。**注意**：设备源码 tar 过去的 mtime 比 build 产物旧 → ninja 不重编，必须 `find src -type f -exec touch {} +` 再 `ninja -C build`。
- 安装 `/usr/bin/plasma-camera` md5 `aeedb401dbfcf9253fb1a40ab2198a40`（二进制无 `[DBG]` 字符串、有 `still capture frames`）；重启后预览正常（`out/pc-clean1.png`）。

**5) 未决问题**
- 屏幕会自己进 DPMS Off（`powermanagementprofilesrc` 已 idleTime=0、`kscreenlockerrc` Autolock=false 仍出现）→ 与相机无关，记待查（powerdevil/DPMS）。
- 前摄 ISP5 + 后摄 camsv 同时 streaming 卡住（§3.55 已知问题 1）。
- 无 imx355 标定：软件 ISP 灰世界 AWB 正常收敛（R 2.27 / B 1.24，CCT ~7800K），但无 CCM → 偏绿/偏淡、无降噪。
- 前摄性能：`cam` software ISP debayer 11.8 ms/帧（3264×1840，41 fps 下约占半个核）；RRZO 2128×1200 是 le10 打包，接 libcamera 需 packing 或在 ISP5 找 unpacked（FMT_SEL bits[3:2] 只有 8/10/12 packed）。

**6) 证据**：`out/pc-clean1.png`（清理后最终验证）、`out/pc-cam8.png`（恢复桌面后首个可用预览）、`out/pc-cam9.png`（误触应用抽屉）、`out/pc-front-isp5-photo.png`、`out/pc-desktop-now8.png`。

### 3.57 M4-12j：前摄 ISP5 + 后摄 CAMSV 同时 streaming 冲突修复（SENINF 共享寄存器/回放表按路径隔离）(2026-12-18 16:00–16:30)

**1) 现象**
- §3.55 已知问题 1：前摄 `/dev/video1`（mtk-isp5，IMX355→seninf3→cam mux0→CAM_A）与后摄 `/dev/video0`（mtk-camsv，OV16A10→seninf5→cam mux5→CAMSV3）**同时** streaming：
  先起前摄（40.9 fps）再起后摄，前摄掉到 ~32.5 fps，dmesg `mtk-isp5 ... isp error status 0x00800061 (TG_FRM ...)`；反向（先后后前）类似卡住。
  各自单独 streaming 正常（前 40.94 fps / 后 30.01 fps）。

**2) 根因 A — 整张快照回放互相覆盖（已验证并修）**
- camsv 起流时把 `mt6853_seninf_rear_replay` / `mt6853_phy_rear_replay`（Android 单后摄取的后摄快照）整张写回，其中带**前摄路径的空闲值**；isp5 起流时同理回放前摄快照，覆盖后摄的 SENINF/PHY（两张表有 42 个 seninf、53 个 phy 寄存器不同：前摄 seninf3=0x2000 块/CSI2 0xd00 块/PHY 0x4000..0x7fff，后摄 seninf5=0x4000/CSI2 0x1d00/PHY 0x8000..0xbfff）。
- 另外 camsv `mtk_camsv_seninf_start()` 原来 `v &= ~1u` 清 `CAM_MUX_EN` bit0（那是 ISP5 前摄的 cam mux0 使能）；改成只置 bit5。
- 修法：两个驱动各加“按路径过滤写表”：
  - `mtk-camsv.c`: `mtk_camsv_seninf_skip(off,rear)` / `mtk_camsv_phy_skip(off,rear)` / `mtk_camsv_write_table_skip()`
  - `mtk-isp5.c`: `mtk_isp5_seninf_skip(off)` / `mtk_isp5_phy_skip(off)` / `mtk_isp5_write_table_skip()`
  共享寄存器 `0x0404`(CAM_MUX_SRC_SEL)/`0x0410`(CAM_MUX_EN)/`0x0010`(SENINF_TOP_MUX_CTRL_0) 不再整字回放，改为按字段读改写。
- 做过滤后 `isp error 0x00800061 (TG_FRM)` 消失，但前摄仍从 40.9 掉到 ~32.5 fps → 还有一个共享寄存器冲突。

**3) 根因 B — `0x0010` SENINF_TOP_MUX_CTRL_0：两条路径抢同一个 SENINF mux（实测定位 + 最终修法）**
- 寄存器格式（`work/vendor-cam-20261215/pseudo2/2fcc0_setSeninfTopMuxCtrl.c`；与 isp7_1 主线 seninf 驱动对照）：每个 byte 的低 4 位 = 一个 **SENINF mux** 的源 SENINF 块号（0x10 的 byte0..3 = mux0..3，0x14 的 byte0..3 = mux4..7）。
  前摄快照 `0x03020102`：mux0←块2(seninf3)、mux1←1、mux2←2、mux3←3；后摄快照 `0x03020404`：mux0←4、mux1←4、mux2←2、mux3←3。
- 冲突点：**两条路径原来都用 SENINF mux 0**（`0x0404` 的 cam mux0=0 / cam mux5=0）→ `0x0010` 一个 nibble 只能有一个值，谁后起流谁覆盖，前摄就掉帧。
- 实测验证：
  - 双流时把 `0x0010` `poke.py` 回前摄值 `0x03020102`：前摄立刻恢复 40.93 fps（后摄 30.01 不变）→ 确证。
  - 用“合并值” `0x03020402`（mux0←2 前摄，mux1←4 后摄）+ `0x0404` cam mux5 源改 1（→SENINF mux1）：双流 40.93/30.01。
- 最终驱动修法（继续沿用 vendor 后摄快照的 mux1 规划）：
  - camsv（后摄）：`0x0404` cam mux5 源 = **SENINF mux 1**（`v |= 0x0100`）；`0x0010` 只改 nibble1=`0x4` 且保留 nibble0（`(v & 0x0f) | 0x03020400`），nibble2/3=2/3。
  - isp5（前摄）：`0x0010` 只改 nibble0=`0x2` 且保留 nibble1（`(v & 0xf00) | 0x03020002`）。
  - 两者都把 `0x0010` 加入按路径过滤表，不再整字回放。
- **踩坑（重要）**：只改 `0x0010`/`0x0404` 后后摄单流变 0 帧 —— 后摄快照里 SENINF mux1 的 `SENINF_MUX1_CTRL_1`(0x1d04) 源选择是 `9`（VIRTUAL_CHANNEL_1，双 sensor 虚拟通道组），单 CSI 口没用；改成 `8`（MIPI_SENSOR group0，与 mux0 同值）后后摄立刻恢复 30.01 fps（实测 `poke 1a005d04=001f0208`）。驱动在 camsv 里补写 `SENINF_MUX1_CTRL_1` 低 4 位 = 8。
- 附带认知（供以后参考）：`0xd00+0x1000*i` 是 **SENINF mux i 的寄存器块**（CTRL_0=+0, CTRL_1=+4, OPT=+8, IRQ_EN=+0x10, IMG_SIZE=+0x20, CROP=+0x28, SIZE=+0x30, PIX_CNT=+0xa4…，对照 isp7_1 `mtk_cam-seninf-seninf1-mux.h`）；此前文档里的 “front CSI-2 port 0 / rear port 1” 说法不准（`0xa00+0x1000*i` 才是 CSI2 块）。`0x0404+` 的 nibble 是 cam mux 的源 SENINF mux（16 个），`0x0410` bitN = cam mux N 使能。

**4) 实测（#307，`/lib/modules` 已替换 + depmod；modprobe 重载后复测）**
- 单路：前 40.94 fps、后 30.01 fps（不变）。
- 双流（前先→2 s 后后）：前全程 40.94 fps（10/10 行），后 30.01 fps；`dmesg` 无 `isp error`（只剩后摄首帧一次 `mtk-camsv error status 0x00010000 (frmsize 0x0)`，无害）。
- 双流（后先→2 s 后前）：后 30.01、前 40.94（8/8 行），无 isp error。
- 三轮 循环 双流（每轮 1s 间隔启动）：前 40.94/40.94/38.75、后均 30.01；第 3 轮前摄起步只 33.9 fps（见已知问题）。
- 帧内容有效：双流下前摄 IMGO 帧 mean 450.98 / std 368.73（单流 455.64/366.75，10-bit 0..1023），PNG 目检正常（`out/isp5-dual-20261218/front_dual.png`）。
- libcamera 并发：两个 `cam` 进程同时开（`cam -c 1 ... --capture=90` 后摄 + 0.7 s 后 `cam -c 2 ... --capture=90` 前摄）→ 前 40.93–40.94 fps、后 30.01 fps，两边都是 90/90 帧。
- 模块 md5：`mtk-camsv.ko b08aa02e296b3e0d85c057584269e2de`、`mtk-isp5.ko 3e73e95812b075d9fe361421cff1e799`（已 `cp` 到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/`，`depmod -a`，`rmmod + modprobe` 重载后单/双流复测同样正常）。
- 源码备份：`mtk-camsv.c.bak-20261218-1616`、`mtk-isp5.c.bak-20261218-1616`（本轮改动 diff 见 artifacts）。
- 证据：`artifacts/pecm30-camera-dual-20261218/`（源码、ko、diff、前后对比 PNG）、`out/isp5-dual-20261218/`（raw/PNG 统计）。

**5) 仍未决/新注意**
- 偶发“前摄重启降速”：连续单独启停前摄 5 次，1 次首轮只有 ~19 fps（其余 40.94）；双流第 3 轮也会遇到（起步 33.9）。无 dmesg 报错，停掉再起即恢复。此前“重载后首轮 fps 异常（~1.97/20）”同类，怀疑残留电源/复位状态，待查（可先 SPM 冷复位兜底）。
- `mtk-isp5` 多 power-domain 已改 `devm_pm_domain_attach_list`（4 域：CAM/CAM_RAWA/ISP/ISP2；`devm_pm_runtime_enable`，删掉 `pm_runtime_set_active`），dmesg `attached 4 power domains`（本轮之前 build 已含）。
- 仍未完成：imx355 标定（偏绿/无降噪）、RRZO le10 packing、YUVO、ov16a10→CAM_A、录像 H.264、DPMS 自关。

### 3.58 M4-12k：前摄“偶发降速/卡死”定位 —— 现场签名、诊断手段与 vendor 起流复位对齐（2026-12-18 16:35–17:15）

**1) 现象（承接 §3.57 未决项）**
- 20 次连续 `/home/alarm/isp5-fps /dev/video1 40`：多数 40.94 fps，约 25–40% 异常：21–27 fps（est_drops 20–30）、0.3–0.4 fps，甚至 `frames=1`。
- 停流统计 `stop stats: vs=41 done=40 delivered=40 skip=0 starve=0` —— 驱动侧一帧没丢，是**硬件帧间隔异常/帧不结束**。

**2) 诊断设施（mtk-isp5.c，本轮加；`mon` 后来改为默认关）**
- `stop stats: vs/done/delivered/skip/starve`。
- `mon` 延时工作（250 ms 一行，参数 `mon=1` 开）：`pkt`(=CSI2_PACKET_CNT 0xadc)、`csi2irq`(0xac8)、`tg_sz`(TG_FRMSIZE_ST)、`tg_inter`(TG_INTER_ST，高位帧计数)、csi2en/csi2ctl/mux0/top/cam。
- `diag` 参数（root 写 `/sys/module/mtk_isp5/parameters/diag`，仅 streaming 时）：1=sensor `s_stream(0)`→20ms→`(1)`；2=TG stop/start；3=SENINF+PHY+top/cam mux 重放；4=CAM_A 软复位；5=完整 hw_start 重放。
- `hw_start` 末尾清 0xac8 并记 pkt 起点；`hw_stop` 打 `csi2: irq=… pkt=… delta=…`。

**3) 失败现场签名（很一致 → 问题在 CSI-2 接收端）**
- 正常：`csi2irq=0x00000324`（bit2 ECC_NO_ERR、bit5 CRC_CORRECT、bit8 FS_RECEIVE、bit9 FE_RECEIVE），`tg_sz=0x0cc00731`，`tg_inter` 帧计数正常递增，`pkt` 每 250ms 涨 ~0x4b80。
- 失败：`csi2irq=0x0d001b3c` 一类 —— **bit9 FE_RECEIVE 恒 0**，bit0 ERR_FRAME_SYNC / bits16–23 帧同步错（0xff）/ bits24–29 RESYNC_FIFO_OVERFLOW 逐步置起；`tg_sz=0x0cc03fff`（TG 等不到帧尾），`tg_inter` 帧计数冻结；但 `pkt` 仍全速在涨（CSI-2 仍在收包）→ 接收端丢帧边界，TG 永远等不到 FE，直到 sensor 重开流。
- 位定义对照 xaga isp7_1 `mtk_cam-seninf-seninf1-csi2.h`（seninf3 内 CSI2 块基址 0xa00，0xac8=CSI2_IRQ_STATUS）。

**4) diag 复位实验（能“复位后恢复”，防不了发生）**
- diag1（sensor 关/开 20ms）：多数能立刻回到 40.94 fps，也有不恢复/很慢；diag2（TG stop/start）部分有限；diag3（SENINF/PHY 重放）更乱；diag4（CAM_A 软复位）/diag5（完整 hw_start）：无效。

**5) 对齐 vendor 起流复位（已进驱动，保留）**
- 对照 vendor 反编译 `work/vendor-cam-20261215/pseudo2/33158_reset.c`：`SeninfDrvImp::reset()` 每次起流前做 CSI-2 软复位（per-seninf `CSI2_CTRL` bit4，1µs）+ 对本 seninf 的 SENINF mux `MUX_CTRL_0` bit2 SW_RST。
- `hw_start` 开头（回放前）：`CSI2_EN=0` → `mtk_isp5_seninf_sw_reset()`（`seninf3+0x210` bit4；`SENINF mux0`=`seninf+0xd00` bit2）。
- **顺带修错**：`hw_stop` 原来写 `seninf3+0xd00`（=seninf+0x2d00，是 **mux2** 的 CTRL_0；SENINF mux 块是 `0xd00+0x1000*i`：前摄 mux0=0xd00、后摄 mux1=0x1d00）→ 改写到 `seninf+0xd00`；mon 的 mux0 读数同改（现在 `mux0=00000001/001f0208`）。
- 结果：仍 8/20 异常 → 单靠起流复位不够（保留，与 vendor 一致）。

**6) 下一步假设**：sensor 4-lane 链路速率与 Android 快照不一致 → 见 §3.59 单变量验证。

### 3.59 M4-12l：根因实锤 —— sensor 4-lane 720 Mbit/s 与 Android 快照 528 Mbit/s 不匹配；改回 vendor custom4 速率后 30/30 稳定（2026-12-18 17:15–17:45）

**1) 假设**
- 前摄 SENINF/CSI2/PHY 是 Android 快照回放，快照来自 Android 前摄预览（vendor `custom4`：3264×1840@30fps，`pclk=mipi_pixel_rate=211.2 Mpix/s` → 4 lane 每 lane **528 Mbit/s**）。
- 主线 imx355 4-lane PLL 默认 288 Mpix/s（每 lane **720 Mbit/s**，实测 40.94 fps）。D-PHY settle / CSI2 resync 与数据率相关（xaga 的 `RESYNC_DMY_CYCLE` 就按 data_rate 算）→ 720 Mbit/s 下快照值偏小；失败现场正好带 ECC + resync overflow 位。

**2) 单变量验证（临时 imx355 `pll_mpy_override` 参数）**
- 720 Mbit/s（默认）：15 次 4 次异常；把 fll 提到 2615（30 fps，仍 720 Mbit/s）→ 15 次 10 次异常 → **与帧率无关，是速率**。
- 528 Mbit/s（mpy 44，实测 30.02 fps）：20/20 全好、est_drops=0；双流（+后摄）前 29.95–29.97 / 后 29.95 fps。

**3) 正式修改**
- `drivers/media/i2c/imx355.c`
  - `imx355_clk_params` 4-lane：24MHz `pll_op_mpy` 60→**44**（24×44/2=528 Mbit/s）；19.2MHz 75→55（同为 528）；2-lane 不动。
  - 其余模式 `fll_def` 按 211.2/288 同比例缩放保持原 fps（2615→1918、1306→958、5224→3831、652→478）；**3264×1840 保持 1916** → 30.0 fps（与 vendor custom4 帧长一致，原 40.94 fps）。删掉临时 override 参数。
- `arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`：imx355 两个 endpoint `link-frequencies` 360000000→**264000000**（=528/2；驱动 `link_freq=ext_clk*mpy/(prediv*2)`，不改会 `no matching link frequencies`）。
- 重编 DTB（kbuild）+ boot4 镜像；v4l2 `link_frequency`/`pixel_rate` 控件变 264 MHz / 211.2 M。
- 保留 §3.58 的 vendor SW 复位；`mon` 改由参数 `mon=1` 控制（默认关，不刷 dmesg）。

**4) 结果（#307 + boot4：Image `556a75d4…`、DTB `476b4776…`、`out/pecm30-isp5-20261218/boot4/normal.img` sha `ee5a6d76…`）**
- 连续 30 次 `/home/alarm/isp5-fps /dev/video1 40`：**30/30 全部 30.02–30.05 fps、est_drops=0**（min/max 抖动 ≤0.2ms）；重载 mtk-isp5（mon 关）后 8/8 同样，`csi2: irq` 10/10 全是 `00000324`。
- 双流（`/home/alarm/dualA.sh`）：前 29.95–29.97 fps 全程平直、后 29.95 fps；dmesg 无 error。
- libcamera：`cam -c 2 --stream role=viewfinder --capture=75` → 30.01 fps 稳定（原来 ~41 fps，现与 Android 一致）。
- 抓帧有效：`out/pecm30-isp5-20261218/isp5-new-30fps.raw`（2 帧 24,023,040 B，16-bit 容器），关灯 mean 69.75/max 333（对比开灯 solo 297），PNG 目检正常。
- 之前 `mon` 开的 30 次里有 3 次停流读到瞬态 ECC/帧同步位（0x08000334 ×2、0x00ff2325 ×1），但 fps/交付无影响；`mon` 关后 10/10 干净（怀疑与 mon 每 250ms 读 0xac8 有关，待观察）。

**5) 产物**：`artifacts/pecm30-isp5-rate-20261218/`（imx355.c/ko、mtk-isp5.c/ko、diff、boot4-normal.json、dts diff、rate-dmesg.txt）；备份 `imx355.c.bak-20261218-1750`、`mtk-isp5.c.bak-20261218-1718`。

**6) 未决/后续**
- 其他模式的 fll 缩放未实测（只按比例保证原 fps）。
- 要回到 40.9 fps 需按 720 Mbit/s 重算 CSI2 resync / D-PHY settle（参考 xaga `csirx_seninf_csi2_setting` 的 cycles 公式），而不是简单加快 sensor。
- SENINF/PHY 仍快照回放；libcamera viewfinder 帧率会从 ~41 变 ~30（与 Android 一致）。

### 3.60 M4-12m：ISP5 主线新增 AAO 3A 统计节点 `/dev/video3`（AE/AWB 块统计）—— FBC_AAO 队列模式是只出 4 帧的坑（2026-12-18 17:45–18:10）

**1) 目标**：给 `mtk-isp5` 加第三个捕获节点，输出 AAO（AE/AWB 3A 块统计，32 B/块 × 120×90 = 345600 B），
为后续 libcamera IPA / AE/AWB 闭环打基础。依据 §3.12/§3.23：前摄 AAO 本来就是通的
（`CTL_EN` bit1 门控、`CTL_DMA_EN` bit8、`RAW_INT2`(0x114) bit8 = AAO_DONE；几何 `XSIZE=0xeff`/`YSIZE=0x59`
在快照里已给，`AAO_XS` 是"每行字节数-1"）。

**2) 驱动改动**（`linux/drivers/media/platform/mediatek/isp/mtk-isp5.c`，备份 `mtk-isp5.c.bak-20261218-1745`）
- `enum mtk_isp5_port_id` 加 `MTK_ISP5_PORT_AAO`；`struct mtk_isp5_port` 加 `sec_reg / fh_reg / fh_zero`
  （AAO 的 "sec" base 在 +0x54（0x44f4），FH base 在 +0x44cc 必须写 0；图像端口仍是 +0x2c/+0x58）。
- 新端口：`mtk-isp5-aao`，base `0x44a0`，`AAO1`=`v4l2_fourcc('A','A','O','1')`，120×90 bpl 3840 sizeimage 345600，
  `keep_geometry=true`（沿用快照几何），`dma_en_bit=done_bit=BIT(8)`；模块参数 `aao`（int，默认 1）。
- `hw_start`：`CTL_DMA_EN |= BIT(8)`、`RAW_INT2_EN |= BIT(8)`；`port_set_base` 对 `fh_zero` 端口把 FH 写 0；
  IRQ 里 `st[1] & 0x100` 进 `mtk_isp5_port_done()`（和 IMGO/RRZO 同一套 vb2 轮转/drop buffer 逻辑）。
- **坑（本轮主因）：FBC_AAO_CTL1(0x0e38)=0xc800 → FBC_EN=1、FBC_SUB_EN=1、FBC_MODE=1（队列模式），
  FBC_AAO_CTL2(0x0e3c)=0x00043438 → FBC_CNT=4**：硬件只发 **4 次 AAO_DONE** 就停（与排队 vb2 buffer 数无关，
  `--stream-mmap=8` 也只有 4 帧、文件恒 1380352 B）。按 IMGO/RRZO 的做法在 `hw_start` 把 `0x0e38` 写 0 后
  30.02 fps 连续出数。→ 所以给 AAO 端口登记了 `fbc_reg=ISP5_FBC_AAO_CTL1`（=0x0e38）。
- 顺带：`stop stats` 改为每端口一行（`mtk-isp5 vs=.. done=.. delivered=.. / -rrzo / -aao`）；
  `querycap` card 名加 `" AAO"`；`enum_fmt` 给 AAO1 填 description（否则 `v4l_enum_fmt` 对未知 fourcc WARN）；
  修掉两处 `schedule_delayed_work(&isp->mon…)` 被无条件调度（`mon` 关时也会 250ms 轮询）。

**3) 实机验证（#307 + boot4，`/dev/video3` = mtk-isp5-aao）**
- `/home/alarm/isp5-fps /dev/video3 40` → 30.02 fps、est_drops=0（修 FBC 前：4 帧后停、30 s 超时）。
- 并发（两种顺序都测）：IMGO 先流 + AAO 后流 → IMGO 30.02 / AAO 30.02，stop stats `aao done=300 delivered=60`；
  AAO 先流 + IMGO 后流 → 同样 30.02 / 30.02（300 帧 AAO + 100 帧 IMGO）。
- 内容：3 帧共 1,036,800 B；`nz_u32≈79k/86400`；R/G1/G2/B 字段（u16[0]/[1]/[6]/[2]）随曝光单调
  （exposure 64→256→1024→1906，gain 1x：R med 8→14→49→94，G med 15→32→125→232，B med 17→29→95→172）。
  `u16[8]`（旧文档说"亮度"）在 gain=1x 时也单调（1994→4209→9849→11666）；但 **gain=16x
  （`analogue_gain`=960）时 u16[8] 非单调（疑似 16-bit 回绕：21853/22195/21920/14339）** → 做 AE 时用 1x 或
  直接用 R/G/B 字段算亮度更稳。
- 回归：`isp5-fps /dev/video1 40` 10/10 = 30.02 fps；`dualA.sh` 前 30.02 / 后 30.01 fps；`cam -c 2 --stream role=viewfinder`
  30.01–30.02 fps；rmmod/modprobe 重载正常。
- 坑：`/dev/v4l-subdev0` 才是 imx355（`/dev/v4l-subdev2` 是后摄 ov16a10！），本轮曾一度把曝光控到后摄上。
- 另：`RAW_INT4_STATUS`(0x134) bit8 每帧也置（`st[3]=0x100`，含义未解，疑似 drop status），不影响出数。

**4) 产物**：`artifacts/pecm30-isp5-aao-20261218/`（mtk-isp5.c/ko、`mtk-isp5-aao.diff`、
`aao-sample-512-3f.bin`、`concurrent-run.log`）。

**5) 未决/后续**：AAO 字段全集语义（只确定 u16[0]=R、u16[2]/[12]=G1/G2、u16[4]=B、u16[8] 亮度）；AFO（AF 统计）
未做主线的节点；behind IPA 的 AE/AWB 闭环未写；AAO 目前对所有 registered 端口都 arm（IMGO 流时 AAO 写 drop buffer），
是否要按需 arm 待定。

### 3.61 M4-12m 续：主线 V4L2 栈上的 AE 闭环原型（AAO → imx355 曝光）已跑通（2026-12-18 18:10）

**1) 工具**：`/home/alarm/isp5-ae`（源码 `artifacts/pecm30-isp5-aao-20261218/isp5-ae.c`，设备上 gcc 直编）
- 打开 `/dev/video3`（AAO）4 缓冲 mmap 流；打开 `/dev/v4l-subdev0`（imx355）用 `VIDIOC_S_CTRL` 写
  `V4L2_CID_EXPOSURE`；进流前把 `analogue_gain` 置 0（1x，u16[8] 线性）。
- 每帧：`lum = median(块 u16[8])`；每隔 3 帧（曝光落地要 2–3 帧）按
  `new = clamp(exposure * target / lum, 1, 1906)` 更新。

**2) 实测（`artifacts/pecm30-isp5-aao-20261218/ae-*.log`）**
- 起点 exposure=512 / lum 6206（target 6000）→ 495 → 461 → ~6000 收敛（±1% 抖动，之后 ±1 步来回）。
- 起点 exposure=1906 / lum 13746 → 831 → 295 → 6084 → 288 收敛。
- 换目标 target=10000（起点 441）→ 832 → 764 → 9994 收敛。
→ **主线驱动（无诊断模块）里 AAO 统计 → sensor 曝光 的 AE 闭环可用**，是后续 libcamera IPA/独立 AE 的基础。

**3) 注意**：室内 50Hz 灯光 + 场景变化会让 u16[8] 抖动 ~±2%，容差不要设太紧；
16x gain 时 u16[8] 疑似 16-bit 回绕（见 §3.60），AE 建议基于 1x gain 调曝光或直接用 R/G/B 字段合成亮度。

### 3.62 M4-12n 续：ISP5 主线驱动加 P1 WB 增益控件（V4L2 red/blue_balance）+ 用户态 AE+AWB 闭环（AAO 灰世界 → WB，RRZO post-WB 验证）（2026-12-18 18:30）

**1) 驱动（`linux/drivers/media/platform/mediatek/isp/mtk-isp5.c`，备份 `.bak-20261218-pre-wb`，diff 见产物）**
- 新增 `include <media/v4l2-ctrls.h>`；`struct mtk_isp5` 加 `ctrl_handler` 与 `wb_r/wb_b`（`v4l2_ctrl *`）。
- 新增 `mtk_isp5_ctrls_init()`：`V4L2_CID_RED_BALANCE` / `V4L2_CID_BLUE_BALANCE`，范围 0x100..0x800、step 1、
  默认 = 快照值 R=0x47a(1146)、B=0x2ed(749)，挂在 `isp->v4l2_dev.ctrl_handler`（v4l2-ctl 从 `/dev/video1/2/3`
  都能访问；`/dev/video1 --list-ctrls` 也包含 sensor 的 exposure/gain，别混）。
- `mtk_isp5_wb_apply()`：`0x600 = (0x200<<16)|B`、`0x604 = (R<<16)|0x200`（Q9，0x200=1x），外/内视图都写；
  `hw_start()` 在快照回放之后、DB commit 之前调用（覆盖快照里的 WB 增益）；
  `mtk_isp5_wb_s_ctrl()` 在 streaming 且 pm runtime active 时实时 apply（不 streaming 时只存值，下次 hw_start 生效）。
- 供应商依据（IDA，`libcam.isptuning.so`）：`Paramctrl::decision_PerFrame_P1_WB`(0x8209c) 决定
  `WB_R1_enable = F_WB_EN(每场景 feature bit6) && !ADB`；`ISP_MGR_WB::apply_P1`(0xbb8bc) 用该位写
  `CTL_EN` bit7（WB 使能），开启时写 `this+52=(G<<16)|B`（=0x600）、`this+60=(R<<16)|G`（=0x604）。
  → 与快照 CTL_EN=0x071effef（bit7=1）一致，WB 在快照里是使能的。

**2) WB 生效验证（RRZO `/dev/video2`，10-bit packed，`artifacts/pecm30-isp5-awb-20261218/`）**
- 新工具 `/home/alarm/isp5-wbprobe`（`isp5-wbprobe.c`）：`/dev/video2` mmap 流中直接 `VIDIOC_S_CTRL` 改
  red/blue_balance，逐帧解码统计 4 相均值 `[y0x0,y0x1,y1x0,y1x1]`（imx355 RGGB：行0=R+G 混合，行1=G+B 混合）。
- **写 `red_balance` 只改行0、写 `blue_balance` 只改行1，约 1–3 帧后到达** → 控件真的写进硬件、WB 在 RRZO 上游；
  （`wbprobe-alt.log`：r 512→2048 行0 295→328，行1 不动；b 512→2048 行1 336→369，行0 不动；双向可逆。）
- **相位是混合的**：1.53× 横向缩放把同行的两相位抹平（y0x0≈y0x1 到 0.1%），所以 RRZO 只能看“行组”，
  不能当 R/G/B 真值。**亮场景（exp1906/gain16x，raw 接近饱和）响应被压缩**（R 4× 只 +11%），
  之前 §3.23 的“幅度”判读受此影响（方向结论仍对）。
- **暗场景线性（exp400/gain1x，max 340）**：`y0 = 29.7 + 4.2·gR`、`y1 = 28.55 + 10.9·gB`（g=ctrl/512）
  ⇒ 权重 wR≈0.21、wG≈0.55（行0）、wG'≈0.53、wB≈0.24（行1）≈对称 ⇒ **平衡时 y0≈y1**，
  可用 `y0/y1` 作 post-WB 平衡判据（1x WB：0.865）。
- 反解 AAO 语义：AAO `R=u16[0]`、`G1=u16[2]`、`G2=u16[12]`、`B=u16[4]`（§3.23/§3.60 同一套）；
  与 IMGO（pre-WB 真值，exp400：R=3.1 G=8.5 B=6.7）比值一致（G/R 2.68 vs 2.74，G/B 1.19 vs 1.27）。
- 灰世界增益实测：AAO 求和给出 r=1348/b=629（exp400），照此设置后 RRZO 四相 `40.1/40.4`（0.993）；
  RRZO 反解的最佳点 r≈1372/b≈609 → AAO 版相差 ~2.5%（与 §3.24 说的 AAO R 偏高一致，可接受）。

**3) 用户态 AE+AWB 闭环 `/home/alarm/isp5-aeawb`（`isp5-aeawb.c`）**
- 单进程：`/dev/video3`(AAO) mmap 流；`/dev/v4l-subdev0`(imx355) 曝光；`/dev/video1` VIDIOC_S_CTRL 写 WB。
- AE 同 §3.61（median u16[8] → exposure，gain 置 0）；AWB 每 3 帧：
  对 10800 块取 R/G1/G2/B，跳过 `R=0|B=0|G<2|>950` 的块（`n≈8500`），
  `gR = (G1+G2)/2/R*512`、`gB = .../B*512`，clamp [0x100,0x800]；变了才写。
- 实测（起点 exp=400, WB=512/512, target 6000，`aeawb-run2.log`）：
  frame0 AAO R=26.7 G=71.7 B=57.2 → r 512→1375、b 512→641；之后收敛 `r≈1318 b≈636`（±1 步抖动），
  曝光收敛 414 附近；循环后 RRZO 四相 `41.9/43.0`（0.974，`rrzo-wb-loop.bin`）。
  非 streaming 时先设 r=1372/b=609 再开流（hw_start 路径）→ 四相 `30.7/30.9`（0.994，`rrzo-wb-idle-set.bin`）。
- 回归（最终模块 md5 `2d09d362…`）：`/dev/video1/2/3` 各 30.02 fps；`dualA.sh` 前 30.02 / 后 30.01 fps；
  rmmod/modprobe 后 aeawb 再跑正常；双流/AAO 并发无回归。

**4) 产物**：`artifacts/pecm30-isp5-awb-20261218/`（mtk-isp5.c/.ko、`mtk-isp5-wb.diff`、
`isp5-wbprobe.c`/`isp5-aeawb.c`、`rrzo_stats.py`、`wbprobe-*.log`、`aeawb-run*.log`、`rrzo-wb-*.bin`、`aao-*.bin`、`imgo-*.bin`）。

**5) 未决/后续**：AWB 只有灰世界（无 CCM/色温/偏好/多光源）、无时间平滑与色偏检测、无闪光灯；AAO→WB 的 2.5% 系统偏差未标定；
AE/AWB 仍在用户态，离 libcamera IPA 还差封装；`V4L2_CID_RED_BLUE_BALANCE` 的 Q9 语义不符合 V4L2 惯例的 1.0 映射（仅内部用）。

### 3.63 M4-12o：Android 侧 P1 direct YUV（YUVO）触发试验 —— 无 app 入口；顺带拿到 HAL 日志开关与当前 vendor 库（2026-12-18 18:30–18:55）

**1) 为什么查**：§3.53 起 YUVO 一直不通（`CTL_DMA_EN` bit4 从未置位、`RAW_INT2` bit4 无 done），
driver 侧已确认不是 CTL_EN/EN2/EN3 门控、不是几何不可写。缺的是 vendor HAL 在 “P1 direct YUV” 场景下
的一整套 YUV 域配置快照，需要 Android 上抓一份 `DMA_EN` 含 bit4 的寄存器 dump 做回放依据。

**2) 已有 dump（全部 YUVO=0）**
- Aperture 前摄 照片 / 视频预览 / 录像中 / 扫描 4 场景：`CAM 1a030000 CTL_EN=0x71effef DMA_EN=0xbf385 YUVO=0`，
  `0x49e0/49ec/49f0/49f4` 几何全 0（与 12-15 的 `camreg-front-stream2.txt` 一致）。
- **重要发现**：Aperture 前摄本来就有一条 640×480 `YUV_420_888` 的 ImageReader 分析流
  （`dumpsys media.camera` Stream[2]，format 0x23，同流还有 1600×1200 的 SurfaceView 预览），
  但 YUVO 依旧 0 ⇒ 普通 YUV_420_888 输出由 P2(DIP) 出，**不走 P1 direct YUV**。
- 后摄：`CAM_A 1a030000 CTL_EN=0x517ffef DMA_EN=0xbf785`（bit10=AFO on）+ `CAM_B 1a050000 0x5176bee/0x81781`，同样 YUVO=0。
- CamScanner 到不了相机页（启动广告 + “路径检查失败! 请检查SD卡”），无有效 dump。

**3) 自写 camera2 探针（`work/android-face-test/`，产物在 artifacts/…-face-test/）**
- 没有 Android SDK，用「javac + 极简 android.* stub 编译、只 dex `fac.*` 类」+ Android Studio 自带
  `r8.jar`（D8）出 `camprobe.dex`；设备上 `su -c 'CLASSPATH=/data/local/tmp/camprobe.dex app_process /system/bin fac.CamProbe 1 fd 40'` 跑。
  Context 用 `ActivityThread.systemMain()/getSystemContext()` 反射拿；uid 0 下 CameraService 给权限，
  `dumpsys media.camera` 显示 **Client package: android**。
- 结果：打开 device 1、`640×480 YUV_420_888` **单流**、TEMPLATE_PREVIEW 请求里
  `android.statistics.faceDetectMode = FULL(2)` → `onOpened/onConfigured/STREAMING seq=0` 正常出流；
  同时 `camreg` dump：`CAM 1a030000 CTL_EN=0x71effef DMA_EN=0xbf385 YUVO=0`、几何全 0。
  ⇒ 「app 只要 YUV 流」或「app 开 FD metadata」都**不**触发 P1 direct YUV。
- 坑：`CaptureRequest.STATISTICS_FACE_DETECT_MODE` 运行时是 `Key<Integer>`（不是 Byte），拿 Byte 去 set 会
  `ClassCastException: java.lang.Byte cannot be cast to java.lang.Integer`（第一次跑踩到）。

**4) 触发条件（静态，两版 libs 都成立）**
- `HalIspImp::setConfigParams(P1Param_T&, RAWIspCamInfo&)` → `IspTuningMgr::setP1DirectYUV_Port(sensorIdx, a2[3], a2[4])`
  → `Paramctrl::setP1DirectYUV_Port()` 把 `a2[3]` 原样存进 feature word（`this+0xC0`），
  `prepareHw_PerFrame_P1` 里 `(word & 0x111)!=0` 才 “Is direct YUV”（bit0=FD_Path、bit4=Depth_Path、bit8=Preview_YUV）。
  另存 `ISP_MGR_DM+56 = a2[4]`（direct YUV port info）。
- 这些位由 **P1 管线/P1Node 通过 P1Param_T 传入**，不是 app metadata 直接可设 → 找不到 app 可控入口
  （FD / 深度 / preview-YUV 三条都试不出）。新版 `setConfigParams` 还多调 `setP1AOV_Mode(a2[176])`（AOV 模式，与本问题无关）。

**5) 顺带：HAL 日志开关（以后一定用得上）**
- `mtkcam_testLog(name, 'D'=68)` 的开关 = `persist.vendor.mtk.camera.log_level`，值 >2 才开 D 级
  （`libmtkcam_stdutils.so` 的 `GLOBAL__sub_I_Misc.cpp` 里 `property_get_int32(...,-1)`，-1→2）。
- 实测 `setprop persist.vendor.mtk.camera.log_level 7` + 重启 `camerahalserver` 后，进程内变量
  （`libmtkcam_stdutils.so` 文件偏移 `0x1e6bc`，`adrp 0x1e000 + #1724`）经 `/proc/<pid>/mem` 读出 = 7；
  logcat 立刻出现完整 D 级 HAL 日志（`paramctrl_per_frame`/`paramctrl_validate`/`lsc_mgr`/`ltm_mgr`/`Hal3ARaw`/`HalIspTemplate`…，
  量很大、每秒几十行）。**收尾已 setprop 回 -1**。
- 即使 7 也看不到 `[DirectYUV]` 行：那些走 scenario recorder（不写 logcat）；`prepareHw_PerFrame_P1` 的
  `version for tuning` 日志还被 `this+0x2aaec` 这个 debug 开关额外门控（=0 就不打）。
  也始终没看到 `HalIspImp::setConfigParams` 的 `HalIspImp` 日志（未能确认该函数是否在 Aperture 路径被调到；P2 侧日志正常）。
- 注意属性 SELinux 隐藏：普通 shell `getprop` 读不到，`su -c getprop` 可见（`u:object_r:vendor_default_prop:s0`）。

**6) 设备 vendor 库 ≠ 旧副本（重要）**
- `/vendor/lib64/{libcam.isptuning,libcam.halisp,libcam.halisp.common,libmtkcam_hwnode,libcam.hal3a.v3,libmtkcam_pipelinemodel_isp,libmtkcam_stdutils}.so`
  的 md5 与 `work/vendor-cam-20261215/` 旧副本**全不一致**（旧 IDA 偏移不能直接对当前库用）。
  已把当前版拉到 `work/vendor-cam-20261218/`（md5 列表 → artifacts/…-face-test/device-vendor-md5.txt）。
  新 `libcam.halisp.so`：`HalIspImp::setConfigParams @0x13a08`（同上调用链 + `setP1AOV_Mode`）。

**7) 结论 / 下一步**
- 这条路（找 app 触发 direct YUV）**走不通**：没有 app 可及的开关；要拿 YUVO 快照只能靠 P1Node/HAL 侧位
  （无法在无源码情况下改）或放弃。
- 建议：YUVO 暂维持关闭（`yuvo=0` 默认），主线 ISP5 继续走“硬件 RAW 域（快照回放）+ libcamera software ISP”；
  要上硬件 YUV 域（DM/CCM/GGM/G2C/HLR/LTM/FUS/SLK/LDNR/LCES）就得重放 tuning 库的决策/NVRAM 表（工程量很大，另立项目）。
- 更值得的下一步：把 AE/AWB 从用户态工具迁进 libcamera IPA（+ AAO 已有）、AFO 统计节点主线化、libcamera 接 RRZO 第二流、后摄 ov16a10→ISP5。

**8) 产物**：`artifacts/pecm30-camera-android-20261218-face-test/`（README.txt、CamProbe.java、camprobe.dex、
probe-fd-run.log、camreg-facefd.txt、device-vendor-md5.txt）；`work/android-face-test/`（源码/stub/dex）；
`work/vendor-cam-20261218/`（当前设备 vendor 库）。旧 dump：`artifacts/pecm30-camera-android-20261218-camreg-*.txt`。
收尾已回 Linux（`fastboot boot out/pecm30-isp5-20261218/boot4/normal.img`，kernel 7.3.0-00055-g3eb8974ab7f6-dirty），
`isp5-fps /dev/video{1,2,3} 40` = 29.81 / 29.87 / 29.91 fps、est_drops=0、模块正常。

### 3.64 M4-12p：后摄 OV16A10 → ISP5.0 CAM_A 主线化收尾 —— CTL_MISC bit21 是多帧只写 buffer0 的根因（2026-12-18 19:00–19:50）

**1) 本轮开始时的已就绪部分（上一轮）**
- `mtk-isp5.c` 按 IMGO fourcc 选 profile：`RG10/SRGGB10`=前摄 imx355（seninf3），`BG10/SBGGR10`=后摄 ov16a10（seninf5）；WB 控件按 profile 自动切默认值（前 0x47a/0x2ed，后 0x433/0x376）。
- `mtk-isp5-rear-tables.h`（`work/isp5-rear-20261218/gen_rear_tables.py` 生成）：COMBO → C24 → FRAMING 顺序修正（`0x384=0x0f5f02a0`、`0x1f0c=0x09840240`、`0x2748/0x2ac8=0x744` → 3264×1840 居中）；补 RRZO 最小集（`0x6ac/0x744/0x1104..0x1110/0x27c4/0x2bc0`）。
- libcamera `simple.cpp` 的 `tryPipeline` 接受 IMGO 的离散发尺寸（sensor 4608×2992 → capture 3264×1840），`cam -l` 能看到两台相机。
- 遗留问题：后摄 **libcamera viewfinder 只有第 0 帧有图、其余全黑**；`v4l2-ctl` 直抓也只有 buffer0 有数据。

**2) 根因：CTL_MISC(0x54) bit21 = 0x200000**
- 量化工具 `bufprobe`（`work/isp5-rear-20261218/bufprobe.c`）：mmap 8 个 buffer 全填 0xAA → QBUF → STREAMON，逐帧 DQBUF 统计“有没有被 DMA 写过”。
  结果 `/dev/video0` BG10 16 帧：**idx0 每次都新数据（99% changed），idx1..7 完全没写（0% changed，仍是 0xAA）**；转一圈回到 idx0 又有新数据 ⇒ DMA 永远写流水第一个 buffer 的地址。
- 排除 sensor/CSI：`mon=1` 时 CSI2 `PKT_CNT` 每帧 ~0x1188(4488) 循环增长、`TG_INTER_ST` 帧计数递增；stop stats `vs=90 done=90 delivered=90 skip=0 starve=0`；驱动确实每帧在 IMGO_DONE 里改 `IMGO_BASE_ADDR`（debug 读 outer/inner 都跟着变）但硬件不认。
- 单变量定位（临时模块参数 `misc_ovr` 覆盖 `CTL_MISC`，测完已移除）：
  - 后摄用前摄快照值 `0x120075` → **10/10 buffer 都有数据**；
  - 前摄用后摄值 `0x360075` → 只剩 idx0（复现）；
  - 位分解：后摄 `0x320075`（留 bit21）坏、`0x160075`（清 bit21、留 bit18）好 ⇒ 元凶是 **bit21 (0x200000)**：后摄快照有、前摄快照无。
- 无效尝试（已回退）：在 `db_toggle` 后清 `CTL_MISC.DB_EN`(bit4) 仍只写 idx0；把 base 同时写 inner view 也无效。
- 修复：生成器里一行 `ovr[0x54] = rear_d[0x54] & ~(1 << 21)` → `0x00160075`；重新生成表并重编 `mtk-isp5.ko` **md5 `4eac8a982011fcb35a25d2c9c98953f0`**（已装 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-isp5.ko`）。前摄表未动。

**3) 修后回归（同一内核 #307 / `out/pecm30-isp5-20261218/boot5/normal.img`，未重启）**
- `bufprobe /dev/video0`：后摄 16/16 buffer 非零；前摄 RG10 8/8 非零。
- `cam -c 2 --stream role=viewfinder --capture=5`：均值 17.5/24.3/27.7/31.4/31.4（修前 5 帧只 0/4 有图）；`--capture=60` 30.02 fps、60/60 帧有图（均值 17→136 随 AE 爬升）。
- `cam -c 2 --stream role=raw --capture=3`：3/3 帧 12,011,520 B、非零（mean 73.1）；`isp5-fps /dev/video0 30` 30.02 fps est_drops=0；dmesg 无 isp error。
- 后摄 AAO/AE：**profile 由 IMGO 节点当前 fourcc 决定（S_FMT 持久）**——只开 AAO 时若 IMGO fourcc 还是 RG10 会走前摄 profile（sensor 变 imx355，改 subdev2 曝光无反应，本轮踩过一次）。先把 `/dev/video0` S_FMT 设 BG10：AAO u16[8] 中位数随曝光线性 22337/5776/548/93（曝光 3912/1000/100/8）；`/home/alarm/isp5-aeawb-rear 60 6000 1` lum 收敛 6000、曝光 1130→1034–1041。AWB 仍会把 red_balance 顶到 2048（后摄场景暗、AAO R≈6 极低，老问题未修）；测完把 red/blue 复位 1075/886。
- 备注：后摄 `csi2: irq=0x325` 的 bit0（ERR_FRAME_SYNC）长期置位（前摄 0x324），但数据/帧率正常，先按良性记录。

**4) 未决 / 下一步**
- 后摄 AWB 暗场景归一（AAO R 极低→增益顶满）、RRZO 后摄 stride 3488 与 V4L2 报 4000 不一致。
- 3A 仍在用户态；后摄无标定（software ISP viewfinder 偏暗/偏青）；Plasma Camera 后摄切换实测、RRZO 第二流进 libcamera、AF（DW9718TAF）等。

**5) 产物**：`artifacts/pecm30-isp5-rear-20261218/`（`gen_rear_tables.py` 更新 + 备份、`mtk-isp5-rear-tables.h`、`mtk-isp5.c/.ko`、`bufprobe.c`、`simple.cpp`/diff、`cam-rear-vf-fixed-*.{png,ppm}`）；`out/pecm30-isp5-20261218/rear/camfix1/`（5 帧 PPM/PNG）。

### 3.65 M4-12q：后摄三摄补齐 —— GC02K0 复测出帧，GC02M1B 仍无 MIPI 包（2026-12-18 20:00–22:30）

**1) 后摄组成（3 颗）**
- cam0 **OV16A10**（主摄，ISP5 CAM_A）：§3.64 已完成主线化、出图。
- cam2 **GC02M1B**（2 MP 单色，i2c8 0x37，CMMCLK1=GPIO50，RST=GPIO56，seninf1，CAMSV3）。
- cam3 **GC02K0**（2 MP RAW，i2c4 0x37，CMMCLK2=GPIO51，RST=GPIO58，seninf2，CAMSV3）。
  即此前只做了主摄，本次补后两颗辅助 sensor。

**2) 主线化进度**
- 驱动：`gc02m1b.c` / `gc02k0.c`（由 vendor `gc02m1bmipimono1_Sensor.c` / `gc02k0mipi_Sensor.c` 生成的表）、DT 节点 + camsv3 端点（`camsv3_in_gc02m1b` / `camsv3_in_gc02k0`）、camsv 回放表（`mt6853-camsv-gc02-tables.h`）。
- 临时 boot8 DTB 把 cam2 MCLK（GPIO50）drive-strength 加到 4 mA（pinconf 已验证）。
- **GC02K0 已复测出帧**：1600×1200 BG10，4 帧连续（每帧 nz≈960、sum≈120k，约 60 ms/帧）；
  产物 `artifacts/pecm30-gc02-20261218/gc02k0-1600x1200-BG10-4f-20261218-2204.bin`。
- 曾在一次实验后出现 SENINF/CAM 窗口寄存器全读 `0x00000001`（1a004000–1a00a000），重启后恢复，
  是本轮实验留下的临时硬件状态，非驱动问题。

**3) GC02M1B（仍无包）——已排除项**
- i2c ID `0x02e1` 正常、上电/复位正常（pinmux/pinconf：pin50 func1、pin56 func0）。
- 起流后从用户态回读 sensor 寄存器，与 vendor init+preview+mirror_flip 完全一致（0x3e=0x90、0x17=0x80、0x41=04/0x42=f4/0x05=04/0x06=48/0x07=00/0x08=18/0x9d=18、page1 0x8c=10 等）。
- MCLK 24 MHz（camtg2_sel/fcamtg2_ck 已开）；SENINF block0（CSI2_EN=1、0xa10=0x106）与 PHY 寄存器与 Android id2（m1b）快照一致；
- 与 Android 快照（id2 vs id3）差异只在 active block / top-mux nibble0：m1b→0、k0→1，与驱动一致。
- 无效尝试：force_path=gc02k0 换 seninf block1 仍无包；`pktcnt=0`、`CSI2_IRQ_STATUS=0`（无任何中断）。
- 当前设备端模块：`/home/alarm/mtk-camsv-gc02-20261218c.ko`（debug=1）、`gc02m1b-0x17-20261218.ko`、`gc02k0.ko`。

**4) 新怀疑 / 已准备**
- 对照 mtk-isp5：vendor `SeninfDrvImp::reset()` 每次起流前做 CSI2 软复位（`CSI2_CTRL` bit4）+ SENINF mux0 软复位（`+0xd00` bit2）。CAMSV 驱动没有做 → k0 是启动后第一条流所以能通，m1b 在 k0 之后可能状态残留。
- 已在 `mtk-camsv.c` 增加 `mtk_camsv_seninf_sw_reset()`（仅 gc02 路径，起流前执行），编好新模块
  `linux/drivers/media/platform/mediatek/camsv/mtk-camsv.ko` md5 `96b2c6dc3fc583d63a63d78b3d80b131`；待设备回 fastboot 后临时启动验证。

**5) 现场注意**
- Linux 是用 `fastboot boot` 临时启动的（boot 分区未动，仍是 Android 原厂 boot）；在 Linux 里执行 `reboot` 会回到 Android（SSH 不监听、无 ACM）。切回 Linux 需要 fastboot `boot` 之前准备好的镜像。

### 3.66 M4-12r：GC02M1B/GC02K0 接入 libcamera 0.7.2（mono/BGGR + CPU 首帧修复），四摄 GPU/CPU/raw 回归与 Plasma Camera 实测（2026-12-19 03:00–03:50）

**1) libcamera 0.7.2 改动**
- `camera_sensor_properties.cpp` / `camera_sensor_helper.cpp`：注册 `gc02m1b`、`gc02k0` 静态属性、像素尺寸、black level 与增益映射 helper。
- `software_isp/swstats_cpu.{h,cpp}`：增加 mono 8/10/12-bit 逐行统计，供 software ISP AGC 使用。
- `software_isp/debayer_egl.cpp` + `shaders/bayer_unpacked.frag`：支持 `R8/R10/R12` GPU 解包；新增 `MONO` shader 分支，使 viewfinder 输出 R=G=B 的纯灰度图。
- `software_isp/debayer_cpu.{h,cpp}`：增加 mono CPU debayer，并禁用 mono 路径的 CCM。
- `pipeline/simple/simple.cpp`：`isRaw()` 接受 `BayerFormat::MONO`，raw 流颜色空间设为 `ColorSpace::Raw`。
- 目的：GC02M1B 为单色 sensor，按 MONO raw 暴露；GC02K0 为 BGGR Bayer sensor，走普通彩色 software ISP。

**2) CPU 路径首帧全黑根因与修复**
- 现象：mono 接入后 GPU viewfinder 正常，CPU viewfinder 首帧全黑，后续帧恢复或极端暗场时输出异常。
- 根因：`DebayerCpu::configure()` 原注释称用“越界 gamma”强制重建 LUT，但实现实际为 `params_.gamma = 1.0`，与默认值相同；`updateLookupTables()` 未在首个真实帧前执行，导致 CPU LUT 未初始化。GPU 路径不依赖该 CPU LUT，因此不受影响。
- 修复：改为 `params_ = DebayerParams{}; params_.gamma = -1.0; updateLookupTables(DebayerParams{});`，确保 configure 阶段即构造有效 LUT。
- 修复结果：
  - GC02M1B 960×720：frame0 mean `68.8`（修复前全黑），后续帧约 `98.1`，不再全黑。
  - GC02K0 956×720：frame0 mean `15.27`，暗场后续帧约 `4.5–6.9`，保持非黑正常出图。
  - GC02M1B 输出满足 `R=G=B` 纯灰度；GC02K0 保持 BGGR 彩色去马赛克输出。

**3) 四摄最终回归（同一 #307 内核，未重启）**

| 相机 | sensor | GPU/CPU viewfinder | raw |
|---|---|---|---|
| CAM1 | GC02M1B | 960×720 ABGR8888，GPU/CPU 各 3 帧，全部非黑 | 1600×1200 `R10`，2 帧，3,840,000 B/帧，mean 216.2 |
| CAM2 | GC02K0 | 956×720 ABGR8888，GPU/CPU 各 3 帧，全部非黑 | 1600×1200 `SBGGR10`，2 帧，3,840,000 B/帧，mean 199.9 |
| CAM3 | OV16A10 | 1274×720 ABGR8888，GPU/CPU 各 3 帧，全部非黑 | 3264×1840 `SBGGR10`，2 帧，12,011,520 B/帧，mean 103.5 |
| CAM4 | IMX355 | 1274×720 ABGR8888，GPU/CPU 各 3 帧，全部非黑 | 3264×1840 `SRGGB10`，2 帧，12,011,520 B/帧，mean 70.9 |

- `cam -l` 已枚举四台相机：GC02M1B、GC02K0、OV16A10、IMX355。
- 回归全部 exit 0；停流后 `/dev/media0` 只保留当前 `gc02k0` link，`/dev/media1` 只保留 `imx355` link。
- 停流后电源域 `cam/cam_rawa/cam_rawb/isp/isp2` 全为 `off-0`；dmesg 无相机 error/fail/panic/oops/genpd rejected。
- 说明：GC02M1B/GC02K0 仍走 CAMSV + software ISP；IMX355/OV16A10 走 ISP5.0 主线 RAW + software ISP，本轮未新增 GC02 的 ISP5 路径。

**4) 曝光/增益控件与连续帧**
- GC02M1B `/dev/v4l-subdev2`：`exposure` 6–16383、`analogue_gain` 64–1024（最大 16x）。raw streaming 下 8x 增益使 raw 均值约 `72.5 → 129.2`；默认 vblank 会限制实际可用最大曝光，调 exposure 需同时注意 vblank。
- GC02K0 `/dev/v4l-subdev3`：`exposure` 6–16383、`analogue_gain` 64–512（最大 8x）。raw streaming 下增益调整生效，均值约 `66 → 75`。
- 全程无 CCI/I2C 写入错误。
- GC02M1B CPU viewfinder 连续 60 帧实测：约 30.22 fps，60/60 帧正常；暗场 AE 将曝光推到上限 16383 后仍持续出帧。

**5) Plasma Camera 实测**
- libcamera 0.7.2 + EGL/Panfrost 路径可正常加载四摄并起流。
- 30 帧 EGL benchmark：IMX355 1274×720 约 `11092 µs/帧`、OV16A10 1274×720 约 `11.7 ms/帧`、GC02M1B 960×720 约 `7.88 ms/帧`。
- GC02K0 可配置 956×720 BGGR-10 并开始 streaming；暗场下 AE 顶到 exposure 16383 时帧率降至约 2.3 fps，这是 30 fps 模式物理长曝光上限导致，进程保持运行、无崩溃。

**6) 未验证 / 未完成**
- GC02M1B/GC02K0 尚无标定 yaml，当前回退 `uncalibrated.yaml`；`cam -l` 提示无 sensor delays，使用未验证默认值。实际色彩/噪声/亮场景 AE 质量仍待标定与验收。
- Plasma Camera 的 UI 拍照按钮、UI 内切换四摄按钮及实际照片质量尚未验收。
- 长时间反复启停、四摄并发/交替压力测试未完成；本轮未测试闪光灯、USB host、蜂窝数据，也未重启设备。

**7) 产物与部署**
- 主机源码：`work/libcamera-src/libcamera-0.7.2`；目标机源码：`/home/alarm/libcamera-src/libcamera-0.7.2`，均已完成 `ninja` 构建并部署到目标机 `/usr`（`ninja install && ldconfig`）。
- 完整补丁：`work/pecm30-gc02-libcamera-20261219/libcamera-gc02-mono-firstframe.diff`。
- 归档证据：`artifacts/pecm30-gc02-libcamera-20261219/`（`README.md`、`SHA256SUMS`、四摄回归日志、CPU 首帧修复日志/样张、控件日志、Plasma Camera 日志、目标机只读检查）。
- 可重生成的大体积 raw/ABGR 临时文件已从 `work/pecm30-gc02-libcamera-20261219/` 清理，日志、PNG、diff 与源码备份保留。

### 3.67 M4-12s：GC02M1B/GC02K0 rotation 90→0 修复（Plasma Camera 窄竖幅根因），四摄 UI 切镜/快门验收与模块持久化（2026-12-19 12:50–13:20）

**1) 窄竖幅根因**
- `gc02m1b.c` / `gc02k0.c` 原先硬编码 `GC02M1B_ROTATION` / `GC02K0_ROTATION` = 90，并在 probe 中注册只读 `V4L2_CID_CAMERA_SENSOR_ROTATION = 90`。
- libcamera 0.7.2 simple pipeline 将其暴露为 `properties::Rotation = 90`；Plasma Camera 转成 `softwareRotationDegrees = 270`，把 1600×1200 帧旋转为 1200×1600 竖条，在横屏 UI 中表现为中间窄竖幅。
- IMX355 / OV16A10 未注册 rotation 控件，libcamera 默认 0，因此原本方向正常。此前已确认 sensor raw、格式与 software ISP 出帧都正常，问题只在方向元数据。

**2) 修复与构建**
- 两处宏改为 0（仅两行改动）：
  - `linux/drivers/media/i2c/gc02m1b.c`：`#define GC02M1B_ROTATION 0`
  - `linux/drivers/media/i2c/gc02k0.c`：`#define GC02K0_ROTATION 0`
- 原文件备份 `gc02m1b.c.bak-rot90` / `gc02k0.c.bak-rot90`；diff 见 `artifacts/pecm30-gc02-rotation-20261219/gc02-rotation-90-to-0.diff`。
- 构建：`make -C linux O=$PWD/linux/out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- M=$PWD/linux/drivers/media/i2c modules`（`build.log`）。
  产物：`gc02m1b.ko` md5 `47e4d7575ec90c97ca9054f83d2ad783`、`gc02k0.ko` md5 `d38d28785b7783240f32ab80d8a312e0`。
- 热重载：停 Plasma Camera → `rmmod mtk_camsv`、`rmmod gc02k0`、`rmmod gc02m1b` → 加载新模块并恢复 `mtk_camsv`；`cam -l` 枚举四摄，`/dev/v4l-subdev2`（GC02M1B）与 `/dev/v4l-subdev3`（GC02K0）均读出 `camera_sensor_rotation = 0`（`reload-rot0.log`）。

**3) Plasma Camera 四摄 UI 验收**
- 用 debug 日志启动 `/home/alarm/launch-pc.sh`，DPMS 保持 on；触摸用 `uinput_tap.py 2400 1080` 注入（rotation=8 时按 2400×1080 逻辑坐标映射：切镜按钮 `718 603`、快门 `716 540`；注意 `uinput_tap.py` 的 w/h 参数是旋转后的输出坐标范围，不是面板 1080×2400）。
- 切换顺序（与 `configuring streams` / `Input ...` 日志逐条对应）：
  IMX355（前摄，3264×1840-RGGB，1274×720）→ GC02M1B（1600×1200-MONO，960×720）→ GC02K0（1600×1200-BGGR，956×720）→ OV16A10（后摄主摄，3264×1840-BGGR，1274×720）→ IMX355 → GC02M1B。
- 预览结果：四摄均显示完整 4:3 居中画面，不再窄竖幅、无全黑；后摄三颗（GC02M1B/GC02K0/OV16A10）在同一桌面场景下方向一致（支架/笔记本、右侧显示器、下方纸巾位置相同），无上下颠倒或左右反转。
- UI 快门四摄均成功保存 JPEG（`image_0021..0024`）：

| 照片 | sensor | 分辨率 | 结果 |
|---|---|---|---|
| `image_0021.jpg` | IMX355 前摄 | 1274×720 | 彩色，mean 193.84 |
| `image_0022.jpg` | GC02K0 | 956×720 | 彩色，通道均值 (171.2,173.2,166.1) |
| `image_0023.jpg` | OV16A10 | 1274×720 | 彩色，通道均值 (185.5,183.8,177.1) |
| `image_0024.jpg` | GC02M1B | 960×720 | 纯灰度 R=G=B（通道均值全 157.7），符合单色 sensor |

**4) 持久化部署**
- 旧 rotation=90 模块备份到设备 `/home/alarm/module-backup-20261219/`（`gc02m1b.ko.rot90`、`gc02k0.ko.rot90`）。
- 新模块安装到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/i2c/` 并 `sudo depmod -a`；安装文件 md5 与上机测试模块一致。
- 以 `rmmod` + `modprobe gc02k0` / `modprobe gc02m1b` / `modprobe mtk_camsv` 重载后：controls 仍为 0、`cam -l` 枚举四摄、dmesg 正常（`device-modprobe-reload.log`）。
- 停掉 debug 实例后用 `/home/alarm/launch-pc.sh` 普通重启（无 debug 日志），四摄加载、默认 IMX355 预览与最终截屏正常（`pc-final-20261219.log`、`preview-05-normal-plasma-camera.png`）。
- 本轮未重启设备、未刷写分区、未切换 USB 角色、未启用蜂窝数据、未使用闪光灯。

**5) 仍缺 / 未验证**
- GC02M1B / GC02K0 仍无标定 yaml（回退 `uncalibrated.yaml`，`cam -l` 提示无 sensor delays）；真实亮/暗场景色彩、噪声、AE/AWB 收敛质量待标定与验收。
- 长时间反复启停、四摄交替切换压力测试未完成；重启后自然加载（非 modprobe 重载）待下次重启回归。
- AF/闪光灯联动、高像素拍照、录像、ISP5 硬件 YUV/DIP 等其余相机高级能力不在本轮范围。

**6) 产物与证据**
- 归档：`artifacts/pecm30-gc02-rotation-20261219/`（`README.md`、`SHA256SUMS`、源码 diff/备份、两个 `.ko`、构建/重载/普通启动日志、四摄预览 PNG、四张 UI 快门照片）。
- 主机工作目录：`work/pecm30-gc02-rotation-20261219/`。

### 3.68 M4-12t：ISP5 新增 AFO 自动对焦统计节点 `/dev/video4` 并完成 10 点 VCM 扫描（2026-12-19 14:30–15:00）

**1) 驱动改动（`mtk-isp5.c`，备份 `work/pecm30-isp5-afo-20261219/mtk-isp5.c.bak-before-afo`）**
- 新增 AFO 端口 `mtk-isp5-afo`（`/dev/video4`）：`AFO1` fourcc，49×64 blocks，stride 4704 B，sizeimage 301056 B；只在后摄 OV16A10 profile 有效（front 上返回空/无数据而非报错）。
- 寄存器：`AFO` base `0x4510`、XSIZE `0x451c`、YSIZE `0x4520`、STRIDE `0x4524`、FH `0x453c`（写 0）、SEC `0x4564`；`ISP5_DMA_AFO_EN=BIT(10)`、`ISP5_INT2_AFO_DONE=BIT(10)`、`CTL_EN2 bit17`（AF 统计模块门控）、`FBC_AFO_CTL1=0x0e30` 清零（沿用 AAO 的队列模式坑）。
- AFO 没有独立 done IRQ，改为与 `IMGO_DONE` 同步交付；`stop` 时逐端口统计显示 delivered 正常。模块参数 `afo=1` 默认注册。

**2) 10 点 VCM 扫描（`isp5-afo-sweep`，曝光 1024 / 增益 2048）**
- 节点：IMGO `/dev/video1`（BG10）、AFO `/dev/video4`、OV16A10 `/dev/v4l-subdev0`、DW9719 lens `/dev/v4l-subdev4`。
- 结果：DAC 0..1023 扫描在 **256** 出现明显单峰（`m1≈1,030,982`、`m3≈2,512,494`、`max1/frame=33334`），两侧（0/128/384/512/640/768/896/1023）快速回落；重复 0 点与开头一致（`afo-sweep-final.log`）。
- 与用户态 AFL 原型一致，说明硬件 AFO 统计输出真实、可用于对比度 AF 搜索。

**3) 持久化与产物**
- 当前模块 sha256 `a16d588aded77bb44aac511582ef94ea2bbe7e8f7f5eb71488fa796d231b06b3`，已安装到目标机 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-isp5.ko` 并 `depmod -a`；旧模块备份为 `mtk-isp5.ko.bak-20261219-before-afo`。
- 归档：`artifacts/pecm30-isp5-afo-20261219/`（`README.md`、`SHA256SUMS`、diff、源码、模块、扫描日志与 dmesg）；主机工作目录 `work/pecm30-isp5-afo-20261219/`。

**4) 仍未完成 / 下一步**
- `dw9719` 偶发 `Error writing reg 0x0000: -6`，待核对 AF 供电/时序；自动对焦闭环（AFO 对比度指标 → VCM 爬山 + 窗口/AE 联动）尚未接到 libcamera/IPA。
- 下一步继续硬件 ISP 主线：RRZO（2128×1200）MTK le10 packing 接入 libcamera、AAO/AFO 统计接入 IPA/3A；画质标定留到硬件路径稳定后。

### 3.69 M4-12u：RRZO（MTK le10）几何修正 + `rrzo_primary`；AFO 多缓冲定位（DMA 只认 start 时的地址）+ 动态 attach 补 shadow commit + `afo_relay`（2026-12-19 15:10–18:50）

> 注：本节关于 RRZO 打包为 MTK le10（4 px/5 B）及几何 3192×1200 / 2784×1200 的结论已被 §3.71（2026-12-21）更正为 **FG_BAYER10 15bpp**、前 2128×1200 stride 4000 / 后 1600×1200 stride 3008。以下保留历史记录。

**1) RRZO：实际几何（前 3192×1200 / 后 2784×1200）+ 私有 fourcc `pRMT`/`pBMT`**
- 旧文档的 RRZO “2128×1200 / stride 4000” 不是快照回放的真实几何。按回放寄存器实测：前摄 RRZO = **3192×1200 stride 4000**（XSIZE 0xf97、YSIZE 0x4af），后摄 RRZO = **2784×1200 stride 3488**（XSIZE 0xd97）。XSIZE 是 packed 行字节数 - 1，YSIZE 是行数 - 1（`0x4af`=1199）。
- 驱动：`MTK_ISP5_RRZO_{FRONT,REAR}_{WIDTH,HEIGHT,STRIDE}` + `mtk_isp5_rrzo_geometry()`（按 fourcc 选几何）；新增驱动私有 fourcc **`pRMT`=SRGGB10_MTKLE10 / `pBMT`=SBGGR10_MTKLE10** 表示 ISP5 的 MTK le10 packed RAW10（4 像素 5 字节，与 MIPI CSI-2 packed 不同，不能用标准 V4L2 fourcc 描述）；模块参数 `rrzo_primary=1`（只读，需重载）把 sensor link 到 RRZO 而不是 IMGO；`mtk_isp5_primary_port()/mtk_isp5_profile_is_rear()` 让 profile 判定支持以 RRZO 节点为主节点。
- 实测（`rrzo_primary=1`）：前摄 RRZO 3192×1200、后摄 2784×1200 连续出 3 帧 raw，`work/pecm30-isp5-rrzo-20261219/decode_mtk_le10.py` 解码出 PNG（`front-0.png`、`rear-0.png` 正常；后摄后续帧黑，未追）; `bufprobe` 8 buffer **全 99% changed**（后 `2784x1200 pBMT sizeimage 4185600`、前 `3192x1200 pRMT sizeimage 4800000`）⇒ **RRZO 多缓冲正常**；IMGO/RRZO/AAO 回归（`regression-afo1-164406.log`）均正常。诊断参数 `misc_ovr`、`base_both` 保留。
- 未完成：`pBMT/pRMT` 还需要 libcamera 侧识别（本轮只做了内核侧）；目前 `rrzo_primary=0` 仍是默认（IMGO 主路径）。

**2) AFO 加 streaming 门控 + dynamic attach 路径**
- §3.68 的 AFO 同 AAO 一样在 pipeline start 无条件 arm，导致每个后摄流即使没人打开 `/dev/video4` 也持续使能 AF 统计 DMA（CTL_EN2 bit17 + DMA_EN bit10）。改为**只有 AFO 节点 streaming 才 arm**（`mtk_isp5_port_arm_at_start()`），并新增 `mtk_isp5_port_dynamic_enable()/dynamic_disable()`：AFO 在已运行的 pipeline 上 attach 时写 FBC_AFO_CTL1=0、CTL_EN2|bit17、CTL_DMA_EN|bit10、RAW_INT2_EN|bit10。
- 回归（`regression-afo1-164406.log`）：IMGO/RRZO/AAO 8 buffer 全 99% changed 不变；AFO 只在打开 `/dev/video4` 时才被 arm。
- 但暴露两个独立问题（`control-aao-afo-after.log`、`baseline.log`、`afo_rotate_test`）：
  - **`afo-after-imgo`（IMGO 先流、AFO 后 attach）12/12 缓冲 `changed=0%`（一个字没写）**，`AFO_ERR_STAT=0xffff0000`；同流程 `aao-after-imgo` 12/12 99% changed 正常。→ 动态 attach 少一次 **shadow-bank commit**：attach 时写的 CTL_EN2 bit17 / CTL_DMA_EN bit10 只进了 outer view（CTL_MISC.DB_EN=1），不 db_toggle 就不装 inner。**本轮修复**：`mtk_isp5_port_dynamic_enable()` 末尾 `mtk_isp5_db_toggle()`（`afo_mode` bit11=`AFO_MODE_NO_DYN_DB` 可关掉做 A/B）；attach 调试打印加 inner EN2/DMA_EN。
  - **`afo-first`（AFO 在 start 前就流）只有 idx0 有数据**（8 buffer 里 idx1..7 全未被写；seq8 回到 idx0 又有新数据）→ AFO 多缓冲问题，见下。

**3) AFO 多缓冲矩阵：AFO DMA 只写 hw_start 时的那个地址**
- `afo_mode` bitmask 单变量矩阵（`matrix/afo-first-matrix.log`，每组 12 帧 8 buffer）：值 1 DB_COMMIT、2 DB_OFF、3、4 INNER、5 DMA_TOGGLE、6 EN2_TOGGLE、7、32、64、96、128 ROTATE_VS0、256 KEEP_FBC、1024 ROTATE_VS1、1152 —— **全部一样：只有 idx0 有数据**（`changed=47% nz=64% max=255`，其余仍是 0xAA）。另测 16 SKIP_SEC（`sec-skip-16.log`）同样只有 idx0。
- 关键旁证：`afo_dbg` 打印显示 **inner view 总比 outer 慢一帧**（outer=A1/inner=A0 → 下一帧 outer=A2/inner=A1）⇒ outer→inner 的 DB 装载对 AFO base 寄存器生效，但硬件仍写旧地址。**AFO 的 DMA 基址在 start/使能时被锁存，之后不跟随寄存器，只有 AFO_DONE 才重载，而 AFO_DONE 从未置位**。
- **AFO_DONE（RAW_INT2 bit10=0x400）从未出现**：`irq st` 的 st[1] 只见 `0x1/0x4/0x100`（IMGO/RRZO/AAO）；`afo_dbg` 的 bit10 观测 0 次（§3.28 的 `dd=0x101` 也没有 bit10）；`int2=0x000bf785` 的 bit10 使能位本来就是开的。
- 危险项：**`afo_mode=8`（`AFO_MODE_SKIP_BASE`，不写主 base 0x4510）测试后设备失联**（AFO 仍用 snapshot 的 base=0 → DMA/Bus 异常；`matrix/afo-modes-8-512-520-24.log` 只有 MODE 8 标题、无后续）。此后设备 USB 无枚举、SSH 不通。**不再重试该路径**；`afo_mode=256`（KEEP_FBC）本身正常（仍只有 idx0）。
- 结论：AFO base 重载暂时没有硬件解。**用 `afo_relay=1`（默认）规避**：AFO DMA 始终指向 `port->drop_dma`（coherent drop buffer，`port_set_base` 里改写地址），`mtk_isp5_port_done()` 里 `memcpy` 到 vb2 缓冲（301056 B/帧，约 9 MB/s@30fps），节点变成正常多缓冲队列；`afo_relay=0` 保留原硬件路径做 A/B。

**4) 当前模块与设备状态**
- 新模块 sha256 `700b4efd37afaf22b114136a2ced069adeb75b34ef3c80ef182005aa490a5112`（源码 `033ae974…6f99`），备份：`work/pecm30-isp5-afo-fix-20261219/mtk-isp5.{c,ko}.bak-before-dynfix` 与 `.dynfix`；构建日志 `build-dynfix.log`。**尚未部署到设备**。
- 收尾时设备离线（`afo_mode=8` 试验所致；adb/fastboot/USB 都没有）。恢复后第一件事：确认 `afo_mode=0`、`/dev/video{1..4}`、WLAN/SSH。
- 之后验证顺序：
  1. `afo_relay=0 afo_mode=0`：`afo-after-imgo` 应 12/12 有数据（验证 dynamic attach 的 db_toggle 修复）；`afo-first` 仍应只有 idx0。
  2. `afo_relay=1`（默认）：AFO `bufprobe` 8/8 都被写（copy 路径）、`isp5-afo-sweep` 仍单峰、动态 attach 同样可用。
  3. 若以后找到 AFO base 重载的硬件触发（例如 CQ12 / 每帧 FBC STT），可去掉 relay。

**5) 证据**：`work/pecm30-isp5-rrzo-probe-20261219/`、`work/pecm30-isp5-rrzo-20261219/`、`work/pecm30-isp5-afo-fix-20261219/`（`baseline.log`、`matrix/afo-first-matrix.log`、`sec-skip-16.log`、`control-aao-afo-after.log`、`afo_rotate_test.c`、`mtk-isp5.c.bak-*`、`mtk-isp5.ko.dynfix`）。

### 3.70 M4-12v：RRZO MTK le10 → libcamera 接入（2026-12-19 19:00–20:00）

> 注：本节 MTKLE10 4 px/5 B 实现与 3192/2784 stride 测试已被 §3.71（2026-12-21）更正并替换；旧代码/测试仅作历史记录。

**1) 范围与改动（libcamera 0.7.2，`work/libcamera-src/libcamera-0.7.2/`）**
- 内核侧 §3.69 已提供 `pRMT`（前摄 RGGB）/`pBMT`（后摄 BGGR）MTK le10 fourcc；本轮补齐 libcamera 全链路：
  - `include/linux/drm_fourcc.h`：`DRM_FORMAT_MTK_LE10_RGGB/BGGR`。
  - `formats.yaml` / `formats.cpp` / `v4l2_pixelformat.cpp`：`SRGGB10_MTKLE10` / `SBGGR10_MTKLE10`（RAW10 packed，4 px / 5 B，pixelsPerGroup=4、bytesPerGroup=5）。
  - `bayer_format.{h,cpp}`：`BayerFormat::Packing::MTKLE10` 及 pRMT/pBMT ↔ BayerFormat 双向映射。
  - `software_isp/debayer_cpu.{h,cpp}`：`mtkLe10DecodeRow()` 解码 40-bit 小端位流（`p0>>2 | (p1&3)<<6` 等），复用既有 10-bit debayer；补齐 `x % 4 == 3` 尾部。
  - `shaders/bayer_mtk_le10.frag` + `shaders/meson.build` + `debayer_egl.cpp`：GPU debayer 与 10 bpp pattern 配置，`fetch_px()` 加中心坐标 clamp 防止边界邻居越界。
  - `swstats_cpu.{h,cpp}`：BGGR/GBRG 两种 le10 统计函数，`swapLines_` 分支正确；此前怀疑的 bug 实为验证脚本写错，已用对照单测证明与 CSI2P stats 一致。

**2) 验证（全部本地通过）**
- `work/pecm30-isp5-rrzo-20261219/test_le10_formats.py`：打包/解码往返、GPU `fetch_px` 逐像素公式、四种 Bayer 顺序 sums/histogram 对照 CSI2P 全部通过。
- `test_libcamera_le10.cpp`：链接 `build-le10-final` 的真实 `libcamera.so`，验证前 RGGB-10-MTKLE10 → pRMT/SRGGB10_MTKLE10、stride(3192)=3990；后 BGGR-10-MTKLE10 → pBMT/SBGGR10_MTKLE10、stride(2784)=3480；`PixelFormatInfo` 与 planeSize 正确。
- 真实构建：`build-le10-final`（`PYTHONPATH=<venv>/lib/python3.14/site-packages` 提供 `ply`）177/177 目标完成，产出 `libcamera.so.0.7.2`、`ipa_soft_simple.so`、`cam`、`ipa_verify`。配置 `-Dwerror=false` 仅因系统 gcc 16 对未改动的 `sensor/camera_sensor_properties.cpp` 报 missing-field-initializers。`glslangValidator -S frag` 检查 `bayer_mtk_le10.frag` 0 错误。
- 生成文件 `shaders/glsl_shaders.h` 由 meson 重新生成，未纳入 patch。

**3) 未完成 / 待上机**
- 尚未部署到目标机，未在设备上验证 RRZO le10 → `cam` / Plasma Camera 的实际出图、帧率与多缓冲；`rrzo_primary=0` 仍为默认（IMGO 主路径）。
- 设备恢复后的建议验证顺序：先确认 `afo_mode=0` 并完成 §3.69 的 AFO dynfix 验证；再部署本 libcamera 构建，设 `rrzo_primary=1` 测试前/后摄 RRZO 主路径 + IMGO/RRZO 双路并发 + AFO 统计。

**4) 证据**：`artifacts/pecm30-isp5-rrzo-libcamera-le10-20261219/`（`README.md`、`libcamera-le10.patch`、`bayer_mtk_le10.frag`、`test_le10_formats.{py,out}`、`test_libcamera_le10.{cpp,out}`、`build-le10-final-*.log`、`SHA256SUMS`）。

### 3.71 M4-12w：RRZO FG_BAYER10（15bpp）格式/几何更正 + libcamera 全链路实机验证（2026-12-21）

**1) 更正结论（取代 §3.69/§3.70 的 MTK le10 4px/5B 与 3192/2784）**
- ISP5 RRZO 实际为 **FG_BAYER10（15 bpp）**，不是 MTK le10（4 px / 5 B）：每 2 像素组存 3 个 10-bit 样本（30 bit），每 8 像素 = 15 字节。
- 几何：前摄 RRZO **2128×1200**，有效行 3990 B、驱动 stride 4000；后摄 RRZO **1600×1200**，有效行 3000 B、驱动 stride 3008。
- 2×2 Bayer 块映射：偶行 `S0=px2j`、`S1=额外 G`、`S2=px2j+1`；奇行 `S0=px2j`、`S1=px2j+1`、`S2=额外 G`。重建标准 mosaic 时偶行保留 S0/S2，奇行保留 S0/S1。前摄 RGGB、后摄 BGGR；私有 fourcc `pRMT`/`pBMT` 不变。
- 内核 `mtk-isp5.c` 已改为 `V4L2_PIX_FMT_SRGGB10_FGBAYER10` / `V4L2_PIX_FMT_SBGGR10_FGBAYER10` 与上述几何；当前模块 sha256 `c40cc607b210e1c6e4d29c690e9d76c96eae73f8f2d49c54ead28b44b4f02711`（源码见 `work/pecm30-isp5-fg-20261221/`）。
- 原始数据与解码验证：`work/pecm30-isp5-fg-20261221/`（前后 RRZO/IMGO 序列帧、`analyze_fgbayer10.py`、布局预览）。

**2) libcamera 0.7.2 改动（`work/libcamera-src/libcamera-0.7.2/`）**
- `include/linux/drm_fourcc.h`：`DRM_FORMAT_FGBAYER10_RGGB/BGGR`（fourcc 值仍为 `pRMT`/`pBMT`）。
- `formats.yaml` / `formats.cpp` / `v4l2_pixelformat.cpp`：`SRGGB10_FGBAYER10` / `SBGGR10_FGBAYER10`，`bitsPerPixel=15`、`pixelsPerGroup=8`、`bytesPerGroup=15`。
- `bayer_format.{h,cpp}`：`BayerFormat::Packing::FGBayer10`，字符串 `-FGBAYER10`。
- `software_isp/debayer_cpu.{h,cpp}`：新增 `fgBayer10ReadGroup()` / `fgBayer10DecodeRow()`，`FGBAYER10_DECODE_LINES(oddRow)` 按行奇偶解码；四个 debayer 模板增加 `oddRow`；`getInputConfig()` 使用 15 bpp、8×2 pattern。
- `software_isp/swstats_cpu.{h,cpp}`：`statsBGGR10FGLine0` / `statsGBRG10FGLine0`，FG 位流读取、8×2 pattern、`swapLines_` 同步交换行奇偶。
- `software_isp/debayer_egl.cpp` + `shaders/bayer_fgbayer10.frag` + `shaders/meson.build`：GPU 按 2 像素组/30-bit 偏移与奇偶行解码，输出归一化 `/1020`；删除旧 `bayer_mtk_le10.frag`。
- 补丁：`artifacts/pecm30-isp5-fgbayer10-libcamera-20261221/libcamera-fgbayer10.patch`。

**3) 构建与部署**
- 主机：`build-fgbayer10` 配置成功，`ninja` 143/143；`glslangValidator -S frag` 检查 `bayer_fgbayer10.frag` 通过。
- 目标机：aarch64 `ninja -C build` 36/36，`sudo ninja -C build install` 安装到 `/usr`；旧安装与源码分别备份到 `~/backup/pecm30-libcamera-20261221-fgbayer10/installed-usr.tgz` 与 `source-before.tgz`。
- 内核模块：旧 `/lib/modules/.../mtk-isp5.ko` 备份为 `~/backup/pecm30-libcamera-20261221-fgbayer10/mtk-isp5.ko.before-fgbayer10`；安装 `c40cc607...` 模块并 `depmod -a 7.3.0-00055-g3eb8974ab7f6-dirty`。

**4) 主机与目标机验证**
- 主机 Python：`test_fgbayer10_formats.py` 四种 Bayer 顺序打包/解码往返、GPU `fetch_px` 公式、SwStats 与 CSI2P 对照、前/后真实 RRZO raw 前 32 行解码全部通过。
- 主机与目标机 C++：`test_libcamera_fgbayer10.cpp` 链接真实 `libcamera.so`，确认 `pRMT/pBMT ↔ BayerFormat`、`FGBayer10`、15 bpp/8 px/15 B、前 stride 3990（16 对齐 4000）、后 stride 3000（16 对齐 3008）与 planeSize 正确。
- 目标机 `cam --list` 枚举四摄（GC02M1B、GC02K0、OV16A10、IMX355）。
- 默认 `rrzo_primary=0`（IMGO）回归：IMX355 viewfinder 3 帧 1274×720 ABGR8888（mean 20.4→33.8，非黑）、raw 2 帧 3264×1840 SRGGB10（12,011,520 B/帧），dmesg 无相机错误。
- `rrzo_primary=1`（RRZO）实测：
  - IMX355：viewfinder `1264x720`，输入 `2128x1200-RGGB-10-FGBAYER10 stride 4000`，raw `2128x1200-SRGGB10_FGBAYER10` 4,800,000 B/帧；GPU/CPU 各 60 帧稳定 30.02 fps；raw 10 帧 30 fps。
  - OV16A10：viewfinder `944x720`，输入 `1600x1200-BGGR-10-FGBAYER10 stride 3008`，raw `1600x1200-SBGGR10_FGBAYER10` 3,609,600 B/帧；GPU/CPU 各 60 帧稳定 30.01 fps；raw 10 帧正常。
  - 取回 raw 解码预览与 libcamera viewfinder 场景一致（前摄 `rrzo-imx355-*-decode.png`、后摄 `rrzo-ov16a10-*-decode.png`），dmesg 无 isp error / genpd rejected。
- Plasma Camera：在 RRZO 主路径下正常起流并存活 15 s；EGL 使用 `Mali-G57 MC3 (Panfrost)`，30 帧 benchmark `19524 us/frame`，CPU stats `3736 us/frame`，无崩溃与 dmesg 相机错误。
- 验证结束后已恢复默认 `rrzo_primary=0`（media graph 回到 IMGO 链路）。

**5) 未完成 / 注意事项**
- `rrzo_primary` 仍为只读模块参数、默认 0；需要 RRZO 主路径时重载 `mtk_isp5` 并传 `rrzo_primary=1`。
- 未做标定/画质：OV16A10/IMX355/GC02 仍回退 `uncalibrated.yaml`；RRZO 低分辨率输入的 AE/AWB/色彩/噪声需后续调优。
- 本轮未测试闪光灯、录像、ISP5 硬件 YUV/DIP、AAO/AFO→IPA。
- 旧 `work/pecm30-isp5-rrzo-20261219/test_le10_formats.py` 与 `test_libcamera_le10.cpp` 属于历史 4 px/5 B 误判，不作为当前验证结果。

**6) 证据**：`artifacts/pecm30-isp5-fgbayer10-libcamera-20261221/`（`README.md`、`libcamera-fgbayer10.patch`、测试源码/输出、构建与实机日志、viewfinder/raw 解码 PNG、`mtk-isp5.ko`、`SHA256SUMS`）；工作目录 `work/pecm30-isp5-fgbayer10-libcamera-20261221/`、`work/pecm30-isp5-fg-20261221/`。

### 3.72 M4-12x：ISP5 AFO 动态接入导致 AAO 漏写修复（always-armed + AF_STAT 时序）+ libcamera/Plasma Camera 回归（2026-12-21）

**1) 问题与复现**
- 后摄先启动 AAO，再动态 attach AFO 时，AAO 漏写一个 buffer：`aao: unwritten buffer 1 seq=1 changed=0.0%`。
- 修复前基线：`rear aao,afo all` FAIL；`afo_mode=1` 与 `afo_mode=32` 单变量试验仍 PASS，但不能消除 AAO/AFO 动态并发漏写，排除了单纯 AFO base/commit 路径（`work/pecm30-isp5-hwisp-20261221/repro-*.dmesg`、`standard-regression.log`）。

**2) 根因与修复**
- 根因：AFO 动态 attach 时在活跃流水线上翻转 `CTL_DMA_EN`，与之前 CRZO 动态接入导致漏写的问题同源；另外 AFO DMA 已开启但 `CTL_EN2.AF_STAT` 未开启时，`AFO_ERR_STAT=0xffff8280` 会干扰 AAO。
- `linux/drivers/media/platform/mediatek/isp/mtk-isp5.c`：
  - `mtk_isp5_port_always_armed()` 对 `MTK_ISP5_PORT_AFO` 返回 `mtk_isp5_afo_relay`；`afo_relay=1` 时 AFO 从流水线启动开始常驻 coherent drop buffer，动态 attach/detach 不再切换 `CTL_DMA_EN`。
  - `mtk_isp5_hw_start()` 在 rear 且 AFO 已 armed 时直接开启 `ISP5_CTL_EN2_AF_STAT`，避免 AFO DMA 运行但 AF_STAT 关闭产生错误。
  - `mtk_isp5_port_dynamic_commit()` / `dynamic_disable()` 对 always-armed 端口只更新用户态状态，不写硬件。
  - `afo_relay=0` 保留旧动态路径，本轮未重新验证。
- 当前模块：`mtk-isp5.ko` sha256 `333ba2e7a3a9207bc1d9aa99a741a6d1c2f1a8f3eb3c352fa8ce92709b09a256`，已安装到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-isp5.ko`；目标机备份 `~/backup/pecm30-isp5-ggm-20261221/mtk-isp5.ko.afo-always-armed`，修复前基线 `mtk-isp5.ko.before-afo-base-skip`（sha256 `dbb52c0ec25d06751cb6ac33e36df58c90e65935ec6c174b03bd003f6041b7cd`）。

**3) 驱动回归（`/home/alarm/isp5-allports-new`，`overall fail=0`）**
- `rear aao,afo all`：PASS，`aao=99.7% afo=99.9%`；`rear aao,afo,crzo dynamic 200`：PASS，`aao=99.7% afo=99.9% crzo=99.3%`；`ISP5_DETACH_PORT=afo ... detach`：PASS。
- rear 全端口 8 帧：`imgo=99.9% rrzo=99.2% aao=99.7% afo=99.9% crzo=99.2%`；front 全端口 8 帧：`imgo=99.9% rrzo=99.3% aao=98.9% crzo=99.6%`；rear 3 cycles 全端口 3/3 PASS。
- 其余 `aao,afo all`、`crzo,aao,afo dynamic 100`、`imgo,afo dynamic 50`、5/3 端口 detach、`ISP5_NO_ATTACH_DRAIN=1 dynamic` 均 PASS；dmesg 无 `error`、`timeout`、`unwritten`、`dma err`、`tg_err`、`gberr`、`panic`、`oops`。
- 早期一次停流统计出现 `aao starve=12`、`afo starve=6`（drop/park 计数），对应测试 PASS；本轮新回归未复现。

**4) libcamera / Plasma Camera 实机回归（#307，序列号 `PECM30TEST000001`）**
- 默认 `rrzo_primary=0`：OV16A10/IMX355 viewfinder 30 帧 30.01/30.02 fps，raw 5 帧 30.01/30.02 fps（12,011,520 B/帧）；Plasma Camera 15 s 存活，GPU `11091 us/frame`、CPU stats `1032 us/frame`，无内核相机错误。
- `rrzo_primary=1`：OV16A10/IMX355 viewfinder 30 帧 30.01/30.02 fps；raw 5 帧 30.01/30.02 fps（后摄 1600×1200 FG_BAYER10 3,609,600 B/帧、前摄 2128×1200 FG_BAYER10 4,800,000 B/帧）；Plasma Camera 12 s 存活，GPU `19510 us/frame`、CPU stats `3757 us/frame`；Mesa `WSI pitch not properly aligned` 为用户态告警，无内核 ISP/DMA 错误。
- 验证后已恢复标准参数 `rrzo_primary=0`、`afo_relay=1`。

**5) 未决**
- `afo_relay=0` 旧路径未复测；`rrzo_primary` 仍为只读模块参数、默认 0。
- AFO 统计尚未接入 libcamera IPA/自动对焦闭环；ISP5 硬件 DIP/YUV、标定与画质仍待做。
- 本轮未重启、未刷分区、未切换 USB 角色、未使用闪光灯、未启用蜂窝数据、未做睡眠测试。

**6) 证据**：`artifacts/pecm30-isp5-afo-dynamic-20261221/`（`README.md`、`mtk-isp5-afo-always-armed.diff`、`mtk-isp5.ko`、修复前/后 dmesg 与回归日志、libcamera/Plasma Camera IMGO/RRZO 日志、测试工具源码、`SHA256SUMS`）；工作目录 `work/pecm30-isp5-hwisp-20261221/`。
