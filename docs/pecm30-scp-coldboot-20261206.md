# PECM30：从 Linux 冷启动 SCP，并打通 CCCI/MD（2026-12-06 晚）

> 2026-12-09：历史配方只证明早期 CCCI 握手，不能作为完整 SCP 服务配方。
> GPR1/GPR2 是共享 DRAM 8f000000/300000，不是 region-info 中的固件堆。
> logger 需提前接收 INIT，legacy sensor 初始化通知也须正常接收才能解除
> ipi_bsy。最新验证及睡眠时 SRAM 读取边界见
> [SCP 共享内存与服务](pecm30-scp-services-20261209.md)。

本文记录 SCP 冷启动的真正根因、可复现配方，以及由此恢复的
`SHM_INIT → RBREADY → MD_STATE` 与 `md-loader HS1/HS2` 实测。
前情见 [SCP 固件启动与 CCCI 握手](pecm30-scp-bringup-20261205.md)。

## 结论

**SCP 现在可以完全不依赖 Android/LK 的既有运行态，直接从 Linux 冷启动。**

- 关键不是 `core0+0x44/0x48`，而是 **SCP DRAM 窗口的内容**：
  - `0x97b00000` 必须放**完整的原厂 payload**（loader `0x4000` + firmware
    `0xb6600`，共 `0xba600`）；
  - `0x97d00000` 必须放 **A_dram 镜像**（`0x13cd`，来自 `tinysys-scp-RV55_A_dram`）；
  - `core0+0x44/0x48` 保持 **DRAM 堆 `0x97d00000 / 0x13cd`**。
- 之前的失败全部来自现场污染：`0x97b00000` 被写成
  `dram-after-loader-20261205.bin`（loader 跑完后 DRAM 被清零的快照），
  loader 从 `ap_firmware_start` 取到全 0，core0 随即跳到异常向量
  （`pc=00001000` / `lr=00049914`），或退回 `0x484a0` 的 WFI 空闲环。
- 把镜像写回 `core0+0x44`（曾假设是“镜像基址”）**是错的**：这样
  `core0` 反而更快进入异常。原厂 `reset_scp()` 写的是同一块 DRAM 堆的
  基址/长度，语义与 LK 一致。

## 修复后的实测（2026-12-06 20:3x，内核 `7.3.0-00055`，#303）

```
scp-pwr: stage5-release core state=00000000 gated=0 halt=0 pc=00013c36 lr=0000f4ca
scp-pwr: stage5-release mbox1_set=00000000 clr=00008000    <-- ready pin
scp-pwr: SCP ready pin after 0ms mbox1_clr=00008000 pc=00011b92 tbptr=00003434
pecm30-scp-probe: send result waited=10ms clr=00000200 set=00000000
pecm30-scp-probe: reply slot=18 md=0 op=0 value=00000002 raw=00000000/00000002
pecm30-scp-probe: MD_STATE sent payload=0000/0001/00000000
pecm30-md-loader: copied 0x212e100 -> 0xe0000000 / 0x32b660 -> 0xe212de1c / 0x5a9938 -> 0xfc9e0000
pecm30-md-loader: power_ok=1 pwr_con=0000000d status=f83d0b43
pecm30-md-loader: hs2 real rch=000f00b3 ack=000f00b3
pecm30-md-loader: boot ret=0 status0=5443000c status1=53320000
pecm30-md-loader: at rx ch=10 seq=32768 len=43    <-- +EIMSGEO URC
```

`RBREADY` 只用了 **10 ms**（历史上热启动需要 74 s，原因是 `ap_dram_start`
指向了错误的共享窗口，且 SCP 处于重载状态）。冷启动 SCP 上的 HS2 与
Android/LK 热路径完全一致；`/dev/ccci_at` 可读，URC 正常。

> 注意：MD 运行态还需要挂载 `nvdata`、`protect1`、`protect2`、`nvcfg`
> 四个分区。只挂 `nvdata` 时 MD 会在 `R:\cacerts\tls` 之后
> `ccci_fs.c:1302` 断言（`CMPT_Read` 10 s 超时）；补齐 `protect1/2` 后
> 该断言路径不再触发。`scripts/pecm30-md-early.sh` 已同步修改。

## 可复现配方

### 1. 组 DRAM 镜像（主机侧）

`artifacts/pecm30-scp-probe-20261206/scp-dram-full-20261206.bin`
（`0x2013cd` 字节，SHA256 `e7d284fd7bb6a385452ec120f4911e35ec9eb26366cfab28db2713726e54bbed`）：

| 偏移 | 内容 |
|---|---|
| `0x000000` | `scp1` 分区 payload（`0xba600`，loader+firmware；`0x4000` 内 loader 头换成 LK 填好的 region info） |
| `0x200000` | A_dram 镜像 `0x13cd`（写入 `0x97d00000`） |

### 2. 设备侧

```bash
sudo insmod /home/alarm/scp-pwr2.ko stage=5 fw_load=1 reset_mode=1 \
  awake_enable=0 clear_mbox=1 ready_poll_ms=8000 \
  fw=/lib/firmware/scp-tcm-good.bin \
  stage_restore=1 stage_addr=0x97b00000 stage_size=0x2013cd \
  stage_file=/home/alarm/scp-dram-full.bin dram_restore=0 image_set=0

sudo insmod /home/alarm/pecm30-scp-probe-r.ko probe=0 send=1 clear_ccism=1 \
  poll_ms=30000 recv_timeout_ms=200000 ack_reply=1 send_md_state=0
```

`image_set=0` 表示 `core0+0x44/0x48 = dram_addr/dram_size`（默认
`0x97d00000/0x13cd`）。`dram_restore=1`（从 `+0x1400` 备份搬回）已证明有害，
不要用。

### 3. 启动镜像（已构建，待下次 fastboot 验证）

`artifacts/boot-rootfs-scpearly-cold-20261206.img`
（`53934080` 字节，SHA256 `3ed863089389d022839a75db3c9bd6603846b75447f2338ea1f4fdd7788848cb`）
把上述配方内置到 initramfs：`/lib/firmware/scp-dram-full.bin` 与
`work/scp-early-matrix.sh`（`COMMON` 已改为冷启动配方，回退项为
`mpu0 / awake1 / reset2`）。构建脚本 `work/build-scpearly-matrix-20261206.sh`。

## 本次对 `out/scp-pwr/scp-pwr.c` 的修改

1. 新增 `image_set`（默认 1）/`image_addr`/`image_size` 参数：允许
   `core0+0x44/0x48` 与 DRAM 堆分离，便于对照实验。
2. 修 `dram` 的 `ioremap` 长度：按 `2 × ROUNDUP(dram_size, 1024)`（下限
   `0x4000`）映射，并在 `dram_restore_image()` 里做边界检查。此前
   `dram_addr=0x97b00000 + dram_size=0xba600` 会越界 `readl`，导致
   `insmod` 段错误（`readl+0x4 [scp_pwr]`，x23=`0xba800`）。
3. 旧 `scp_pwr` 实例因 init 崩溃留下 `refcnt=1`，无法 `rmmod`；新版本以
   `out/scp-pwr2/scp-pwr2.ko`（模块名 `scp_pwr2`）加载，互不干扰。

## LK 参考实现（Thumb-2 反汇编，`PECM30domestic_11_C.05.../lk.img`）

LK 是 Thumb-2，IDA 里 `work/lk.img.i64` 未做函数分析；用 capstone 反汇编后
（`va = file_off + 0x4c800000`）得到 SCP 启动路径：

- `0x4c821140` — `load_scp_image()`：
  1. `memset(0x10500000, 0, 0xc0000)` 清 TCM；
  2. 读 `tinysys-scp-RV55_A` → 缓冲区 `img`；读
     `tinysys-scp-RV55_A_dram` → `img + 0x200000`，并 `memmove` 到
     `img + 0x200000 + ROUNDUP(size,0x400)`；
  3. `memcpy(0x10500000, img, 0x4000)`（只把 loader 放进 TCM；
     firmware 由 loader 自己从 DRAM 拷贝）；
  4. 在 `0x10500004` 写 region info：
     `+0x00 ap_loader_start=img`、`+0x04 =0x4000`、
     `+0x08 ap_firmware_start=img+0x4000`、`+0x0c ap_firmware_size`、
     `+0x10 ap_dram_start=img+0x200000`、`+0x14 ap_dram_size`、
     `+0x18 ap_dram_backup_start`、`+0x20`/`+0x28`（`scp_log_thru_ap_uart`、`scpctl`）。
- `0x4c82158c` — SCP 时钟/awake 初始化：
  `0x10730004=1`、`0x10721000=1`、`0x10721004=0`，
  `0x107210c0/c4/c8/0x10721080=0xffffffff`，`0x10721094=3`
  （随后由 `sram_pdn_on()` 逐位移位把 gate 掩码清零）。
- LK **完全不写** `core0+0x44/0x48`：这两个寄存器只属于 Linux
  热重载路径（`scp_sys_full_reset()`）。

## 仍待处理

- 真实开机验证：新镜像需要一次 `fastboot boot` 才能确认 initramfs 路径
  （当前设备在跑 Linux，不在 fastboot）。
- SCP DVFS（26 MHz → 250/330/400 MHz）仍未接，冷启动已足够快，
  但不是最终形态。
- `md-loader` 的 `regulator_put()` 在 `enable_count != 0` 时会触发
  `drivers/regulator/core.c:2675` 的 WARN：已改成保留 `vrfdig_reg`
  句柄（VRF12 需常开），重新编译部署后告警消失。
