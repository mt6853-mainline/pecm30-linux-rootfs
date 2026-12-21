# PECM30 基带：不刷 LK 的 RAM 阶段 release 验证

日期：2026-12-04。承接 [remap/MPU 与阶段限制](pecm30-modem-memory-20261204.md)。

## 结论

已完成一个**只在 RAM 中生效**的临时启动镜像和主机侧仿真，用来补上现有
fastboot 直跳 helper 漏掉的 LK 首次 MD release。没有刷写 LK、boot、
recovery、GPT 或任何固件分区；没有切换 USB role，没有访问 NV/SIM，
没有发送蜂窝业务。实机临时启动已执行，阶段完整运行，BROM 首次 PASS。

镜像与证据位于 `out/pecm30-modem-lk-stage-20261204/` 和
`artifacts/pecm30-modem-lk-stage-20261204/`。输入固定为已验证的
`artifacts/boot-rootfs-modem-lk-export-20261204.img`：

```text
input SHA256: c42084033b38994c3ecb11958296d5a44d43a8238becf1657a5f4cc8022014b3
output SHA256: 0a5ad97c0c2189d7bb6e570a2b8128ebf22bc1f069a6f1ee971544fb2b2d4e9f
stage SHA256: b1cde83ad913a72e4a27cd4198983e644231fb5e4d9270c91adf13e27aa0246a
```

## 机制

现有 LK helper 位于 `0x4c4abc10`，长度 256 字节，已经覆盖 MPU permission
table rows 0/1；不能继续扩大。helper 在拷贝前关闭 GIC、cache 和 MMU，
然后按 boot header 字段复制 kernel、ramdisk、DTB，最后跳到自己的尾部。

本方案只利用 boot header 的 DTB 目标字段，把 12 字节 Thumb 引导写到
helper 已经不再执行的尾部 `0x4c4abcbc`：

```text
ldr r3, [pc, #4]     ; 0x4b01
bx  r3               ; 0x4718
nop                  ; 0xbf00
nop                  ; 0xbf00
.word stage_addr|1
```

helper 的 kernel/ramdisk 复制保持原样，真实 DTB 仍放在标准 DTB 文件偏移；
header 的 `dtb_size` 改为 12，`tags_addr` 改为 `0x4c4abcbc`。helper 在
关闭 cache/MMU 后把 12 字节写到自己的尾部，随后执行该引导并跳到
`0x5121d800` 的阶段代码。阶段代码只做：

1. 把真实 DTB 从下载缓冲复制到 `0x4bc80000`；
2. 读取 `0x4c4d6ec0` 的 `load_md_image` 标志；
3. 标志为 0 时把 `0x10001f0c` 低八位设为 `0x21`；
4. 调用原厂 LK 的 `0x4c41c158(1)` 做 MD MTCMOS 上电；
5. 调用原厂 SMC wrapper，发送 `0x8200040b / request 6 / command 1`；
6. 调用原厂 CPU handoff wrapper `0x4c43e0fc`，参数为 kernel
   `0x40000000`、DTB `0x4bc80000`、`r2=0`、`r3=1`。

阶段状态写到 LK 保留页 `0x4c5d3800`，magic 为 `0x4d445354`，字段包括
entered、DTB copied、SRCCLKENA written、power-on called、SMC called、
SMC 返回值和 `load_md_image`。

## 关键修正

- helper 的第一段复制目标来自 boot header，不是硬编码；因此可以用
  `tags_addr` 覆盖自身尾部，而不需要改 kernel 目标地址或扩大 code cave。
- `0x4c41c964` 是同步函数，不依赖 LK iothread/event；它设置
  `MD_SRCCLKENA=0x21`、调用 `0x4c41c158(1)`、发送 LK release SMC 后返回。
- `0x4c41c158(1)` 是叶子函数，只做 AP MMIO；其中会等待
  `0x1000616c` 的 bit0 置位。MD 已 ON 时应已满足；若不满足，helper
  之前踢过的 watchdog 是唯一兜底，设备可能复位。
- SMC wrapper 的第四参数在 `r3`，调用时必须用 `r12` 装载 wrapper 地址；
  用 `blx r3` 会把 `r3` 覆盖成函数地址，主机仿真已捕获并修正。

## 主机验证

`scripts/test-pecm30-modem-lk-release-stage.py` 使用 Unicorn 执行真实 LK
helper 字节、真实 memmove 调用点和真实阶段二进制，mock 只限于 cache/MMU
关闭、USB/显示和 SMC 返回。4 项测试通过：

- 完整成功：kernel/ramdisk/trampoline/真实 DTB 四次复制地址和长度正确，
  SRCCLKENA 写为 `0x01000021`，SMC 参数为
  `(0x8200040b, 6, 1, 0)` 且四个栈参数为零，handoff 参数正确，状态
  flags 为 `0x1f`。
- `load_md_image=1`：跳过 SRCCLKENA、上电和 SMC，仍正常 handoff。
- SMC 返回 `0xfffffff2`：状态记录返回值，仍正常 handoff。
- 镜像布局、header 字段、trampoline 字节和 stage 起始字节校验。

## 参考分支

`reference/mt6895-mainline-linux-72` 的 qqcandy 分支有实验性 ECCCI，
`md_start_platform()` 会轮询 `MD_POWER_CONFIG/MD_CHECK_DONE`，失败时仍调用
`power_off`；xaga 分支没有完成的 modem/LK 方案。它们都没有可直接复用的
首次 BROM release 修复，因此本方案只复用本机 LK 的同步 release 函数。

## 实机结果

通过 TOPRGU 软复位回 Android，再 `adb reboot bootloader`，最后用
`fastboot boot` 临时启动该镜像。Linux 正常启动，新 boot ID：

```text
c1655484-4aac-49b9-b117-953212e2b91b
```

阶段状态页 `0x4c5d3800` 读回：

```text
magic=0x4d445354  version=1  flags=0x1f
entered=1  dtb_copied=1  srcclkena_written=1  power_on_called=1  smc_called=1
smc_result=0x0  load_md_image=0
```

随后执行一次既有的一次性 BROM 只读查询：

```text
flag_words=[1,1,1,1]
done_words=[0,1,1,1]
brom_ready=true
snapshot_valid=true
```

这证明 stock LK 的 MD 上电和 `0x8200040b / request 6 / command 1` release
已在本次启动中真正执行，MD BROM 已完成。它不证明 CCIF、HS1/HS2、
SIM/NV 或蜂窝业务可用。证据在
`artifacts/pecm30-modem-lk-stage-20261204/`，包含阶段状态、BROM 结果、
镜像/阶段散列和一次性 marker 说明。

## 后续

1. 以本次 BROM PASS 为基线，先做只读 CCIF/DPMAIF 状态探测，确认 MD
   固件是否进入可通信状态；不发送 SIM/NV 或蜂窝业务。
2. 再按 qqcandy/本机 OPPO 源码核对 HS1/HS2 的最小 AP 侧握手和共享内存
   布局，接入 CCIF 时钟/中断；在此之前不把 BROM PASS 当作 modem 可用。
3. 每次重启后阶段状态和 BROM marker 都是新 boot ID 的一次性证据，不自动
   重放 release 或 BROM 查询。
