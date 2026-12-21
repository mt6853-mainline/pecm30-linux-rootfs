# PECM30 基带 CCCI/FS/RPC bring-up：HS1 → HS2

日期：2026-12-05。内核：`7.3.0-00055-g3eb8974ab7f6-dirty #303`。
驱动：`out/pecm30-md-loader/module/pecm30-md-loader.c`（一次性 RAM loader / 协议探针）。

## 当前结论

**2026-12-07 更新：AT 双向通信已打通，空闲约 21 分钟和两轮 SCP/MD 冷复位
均通过。以下早期记录保留为排查历史；旧的 AT/4 字节布局/DHL 推断已经撤回。
最新根因、命令和边界见 [SIM 测试前验证记录](pecm30-modem-pre-sim-20261207.md)。**


基带启动链已经从 BROM 推进到 **HS1、runtime feature map、FS、RPC、真实 HS2、
CCISM_SHM_INIT/ACK/DONE**，并在 HS2 后调用 `CCCI_SECURE_POWER_CONFIG(4)`
得到 `boot ret=0`。这证明 MT6297 的 ROM/DSP/DRDI 镜像、SMEM、CCIF 队列、
RPC 应答、FS 服务和 runtime control/AT 任务已经能启动。2026-12-05 晚首次
实测 q5 AT TX 被 MD 消费（`tx=40/40`），并收到 `+EIMSGEO` /
`+EWIFIRSSITHRCFG` URC。**但这还不等于蜂窝可用**：AP 侧还没有完整的 CCCI
tty/port 枚举，SIM、NV 完整加载、DPMAIF 数据面和业务协议都未接通；且
AT RX 后 MD 因 q1 未消费 `ch=200` direct 包进入一次 exception/clearq，
驱动已改为对结构合法的未知 q1 包始终推进读指针，待下次启动复验。

已实测到达 HS2 的日志：

```text
md-final-verify.log
[22839.806941] hs1 ack=00008001 rch 00008001 -> 00000000
[22839.810563] runtime map=0 bytes=848 first=00000210
[22922.230938] hs2 rch=00000012 ack=00000012
[22922.288835] boot ret=0 status0=5443000c status1=53320000
```

> 注意：旧实现把 `poll_ms` 轮询超时后的 `rch` 也打印成 `hs2 rch=...`，
> 因此历史日志里的 `hs2 rch=00000012` / `000f00b3` 不能当作真实 HS2。
> 真实 HS2 是 q0 控制队列上的 `data1=0`、`reserved=0`、`seq=32769` 包；
> 2026-12-05 晚的实测见下文“AT 端口最小验证”。

这轮 HS2 前没有 `exception init`，也没有 `fs write fd=0`。之后又修掉了
16 KB Write 被 `FS_READ_MAX=8192` 拒绝、以及 AP→MD 多分片回复序号复用的问题。

随后用默认 `fs_read_cap=0` 做了一次完整 CALIBRAT 读取（当时约 23 分钟），
同样到达 HS2：

```text
md-cert-hs2-20261205.log
[26622.352823] hs1 ack=00008001 rch 00008001 -> 00000000
[26622.356449] runtime map=0 bytes=848 first=00000210
[27992.499502] fs findfirst path="R:\cacerts\tls\*.*" -> 1
[27992.586222] exception init, sent H2D_EXCEPTION_ACK
[28090.500888] hs2 rch=000f00b3 ack=000f00b3
[28090.559739] boot ret=0 status0=5443000c status1=53320000
```

这轮说明两件事：完整校准可以走通；`R:` 证书目录补齐后 `FindFirst` 已从
`-2` 变成 `1`。但 MD 仍在证书查询后立刻进入一次 exception/clearq，98 秒后
恢复并发出 HS2。该异常不是致命的，但尚未消除，见下文。

之后把 doorbell 改成原厂 `md_ccif_send()` 的非阻塞语义：分片先写入 ring，
busy 时不等待，整个逻辑回复结束时只做一次 blocking kick。改完后在空
overlay 上连续两次得到 **约 121 秒、无 exception** 的 HS1→HS2：

```text
md-pipeline-hs2-20261205.log
[36665.605392] hs1 ack=00008001
[36786.494580] hs2 rch=00000012
[36786.552811] boot ret=0

md-pipeline-clean-overlay-20261205.log
[36837.377190] hs1 ack=00008001
[36958.052788] hs2 rch=00000012
[36958.111010] boot ret=0
```

这说明之前的 23 分钟和校准末尾 exception 主要来自“每 fragment 等 busy”的
慢路径；批量 doorbell 后 MD 走的是正常的 NVD 快路径，不再触发那段异常。

在批量 doorbell 基础上又加入了常驻服务线程 `service=1`：HS2 后不再退出，
而是持续轮询 q0/q1/q4（并扫描 q0..q8），处理 exception/clearq 握手，避免
MD 在 runtime 阶段继续发 FS/NVRAM 请求时被饿死。kthread 不能直接使用
`filp_open()` 的相对根（它继承 kthreadd 的 initramfs 根），因此 insmod 时用
`kern_path("/")` 捕获真实 rootfs，再通过 `file_open_root()` 访问
`/mnt/nvdata` 和 overlay。当前 1 小时服务窗口已实测稳定：

```text
service=1 service_ms=3600000 service_poll_ms=5
svc_q4 持续增长，q0=q1=0，无 exception
```

HS2 后 MD 的 FS 请求往往要等数分钟才继续（不是立刻出现）。测试时不要用
HS2 后十几秒的安静状态判断服务线程失效。

### AT 端口最小验证

按 qqcandy 的端口表，AT 对应 `CCCI_UART2`：TX ch=12、RX ch=10、CCIF q5。
本驱动新增 `/dev/ccci_at` 字符设备，双向按原厂 `port_dev_write()` 的非
`PORT_F_USER_HEADER` 格式封装：ring 头 `0xAABBAABB`、CCCI 头
`data[0]=0`、`data[1]=16+payload`、`channel=12`、`reserved=0`，payload 从
`pkt+24` 开始；RX 侧从 q5 ring 取包后去掉 16 字节 CCCI 头写入 kfifo。

早期在“HS2 轮询超时”后发送 3 个 `AT\r\n`，package 已写入 q5 TX ring，但
`tx_read` 一直为 0。事后确认那次并没有真正进入 HS2：`hs2 rch=0x12` 只是
q1/q4 的 60 秒轮询超时，真正的 HS2 是 q0 控制包 `data1=0, seq=32769`。

2026-12-05 晚在真实 HS2 + `CCISM_SHM_INIT_ACK` 之后复测，q5 首次被消费：

```text
before HS2:
ccism-dump: q5 rx r/w/len=0/0/20480 tx=0/40/20480
after HS2 / AT:
ccism-dump: q5 rx r/w/len=240/240/20480 tx=40/40/20480
at rx ch=10 seq=32768 len=43
at rx ch=10 seq=32769 len=41
at rx ch=10 seq=32770 len=41
```

AT RX 内容是 `+EIMSGEO: 100,1,"","",...` 和两条 `+EWIFIRSSITHRCFG: 0,4,-85,-88,-75,-78`。
这说明 **q5 AT 端口在 MD runtime 启动后是通的**，早期“modem 不 drain q5”
不是 ring/CCCI 头格式问题，而是 MD 的 runtime/AT 任务在真实 HS2 与
`CCISM_SHM_INIT_ACK` 之前不会启动。qqcandy 的 “not drained by modem” 记录
对应的是同一早期阶段。

### q0 控制队列对照（已修正）

早期 q0 status poll 在真实 HS2 之前发送，`tx_read` 一直为 0。真实 HS2 后
q0 正常工作：MD 在同一轮 drain 中发出 `MD_INIT_START_BOOT/0x0`、
`0x110 TX power req`、`0x3a` MD Alive音频包（初期曾误称C2K）和 `0x11a CCISM_SHM_INIT_ACK`，AP 发出的
`0x119 CCISM_SHM_INIT` 与 `0x11b CCISM_SHM_INIT_DONE` 也被 MD 接收。
此前“q0/q5 runtime 任务未启动”的判断只适用于 HS2 之前。

```text
[25630.377747] HS2 control packet (reserved=00000000)
[25630.377753] control data0=ffffffff data1=00000000 ch=0 seq=32769 reserved=00000000 len=16
[25630.377783] q0 sys msg=00000119 resv=00000000 sent, write=32
[25630.389786] control data0=ffffffff data1=00000110 ch=2 seq=0 reserved=00000000 len=16
[25630.389793] control data0=04035cb4 data1=0000003a ch=4 seq=32768 reserved=afa0002a len=58
[25630.389811] control data0=ffffffff data1=0000011a ch=2 seq=1 reserved=00000000 len=16
[25630.389839] q0 sys msg=0000011b resv=00000000 sent, write=96
```


## 启动方式

模块必须显式打开 `inspect`、`release` 和 HS1 处理，否则 MD 不会被放行：

```bash
scp out/pecm30-md-loader/module/pecm30-md-loader.ko \
    alarm@<phone>:/home/alarm/pecm30-md-loader.ko

sudo rmmod pecm30_md_loader 2>/dev/null || true
sudo insmod /home/alarm/pecm30-md-loader.ko \
    inspect=1 release=1 hs1_action=2 poll_ms=100000
```

成功判据：

```text
hs1 ack=...
runtime map=0 bytes=848 ...
hs2 rch=...
boot ret=0 ...
```

默认 `fs_seq_mode=2`、`fs_stream_chunk=3456`、`FS_READ_MAX=32768`、
`FS_RX_STREAM_MAX=65536`。`fs_rx_trace=1` 只用于协议分析，正常启动不要开。
HS2 轮询使用 `jiffies` 墙钟超时，避免 FS 校准把“循环次数”拖成无限等待；
超时后仍会打印寄存器、SMEM 和 ring 摘要，便于下一次冷启动对照。

## 已定位并修复的协议问题

### 1. FS 中断先到、数据后到

MD 先拉 doorbell，FS 包稍后才写进 q4 ring。原实现每个中断只取一个包，并且在
ACK 后不再检查 ring，导致 `b3` 和 `b4` 这种同一请求的两个分片只处理了前一个，
约 3 秒后 MD 的 `ccismcore_ccci.c` 断言。

修复：

- `handle_fs_queue()` 循环 drain 所有可读 q4 包，而不是一次一个。
- 主循环在中断后调用 `fs_ring_pending()`；若 ring 里已有延迟数据，打印
  `fs late data after irq, draining` 并再次 drain。

证据：`run-fs-race-trace-full.log` 中 `b3` 的 `hdr0=80000000` 与 `b4` 的
`hdr0=0` 是同一个 4 KB Write 的两片。

### 2. AP→MD 回复序号不能照抄请求序号

MD→AP 的 FS stream 会按分片递增请求序号，但 AP 对每个逻辑请求只回一个包。
如果回复照抄请求序号，MD 的 RX 序号检查会看到断档，约 3 秒后断言。

修复：`fs_seq_mode=2`。AP→MD 使用独立计数器，每个逻辑回复（以及每个
AP→MD 分片）从 `0x8000` 起连续递增。

证据：`run-fs-monotonic-seq-full.log` 首次跨过 `LTEH_003` 并继续读到
`NR06_009`，最终收到 HS2。

### 3. 分片 stream 的身份不能包含 seq

MD 的每个分片 seq 都不同，但 `hdr0 bit31` 标记的是同一个逻辑 stream。
旧代码用 `op + seq` 判断续片，后续分片会不断重置 stream，6 KB Write 被解析成
`para=0`，随后触发 `exception init`。

修复：stream 续片只比较 `op`；首片记录 seq/para，后续分片不再改身份。

### 4. AP→MD 多分片回复要逐片递增 seq

5036 字节的 `CMPT_Read` 回复会被 `queue_reply_params()` 按 3456 字节切片。
如果所有切片复用同一个回复 seq，MD 会把它当成重复包，3 秒后断言。

修复：`q == 4 && fs_seq_mode == 2` 时，每个 fragment 单独取下一个连续 seq。

注意：AP→MD 的 stream chunk 不能放大到 16 KB；实测 `fs_stream_chunk=16384`
时 MD 在约 3 秒后 `exception init`。3456 是当前已验证上限。

### 5. 16 KB NVRAM Write 需要更大的读上限

MD 会发 16 KB 的 `FS_CCCI_Write`（5 个 3456 字节分片，重组后约 16408 字节）。
旧 `FS_READ_MAX=8192` 会直接返回 `-EINVAL`：

```text
fs write fd=1 count=16384 data=16384 -> -22
```

修复：`FS_READ_MAX=32768`；`FS_RX_STREAM_MAX=65536` 并增加溢出后丢弃整条
stream 的逻辑，避免后续残片被当成独立请求。

## 性能与 doorbell

q4 的 `CCIF_BUSY` 每个逻辑回复仍要约 1.2 秒才清，这是 MD 侧节奏。当前实现
已经按原厂语义把同一回复的所有 fragment 先排进 ring，最后只做一次 blocking
doorbell；因此多分片回复不再按 fragment 串行等待。实测 HS1→HS2 约 121 秒
（约 101 个 FS 回复），空 overlay 冷启动也是同一量级，且没有 exception。

```text
CCIF channel 4 busy 00000012, waiting
```

剩余时间基本是 101 个逻辑 FS 回复 × 约 1.2 秒。进一步提速需要减少逻辑回复
数量（例如更完整地缓存/预读 NVD），而不是继续改 fragment 的发送方式。
`fs_read_cap=1024` 会显著增加逻辑回复数，只适合临时对照，不应作为默认。

## R: 盘与证书目录

MD 在校准后段会查询 `R:\cacerts\tls\*.*`；本驱动的 `R:` 映射到
`/vendor/etc/md`。PECM30 rootfs 原先没有这个目录，`FindFirst` 返回 `-2`，
随后 MD 进入 exception/clearq。已从工作区内的官方
`PECM30domestic_11_C.05_2021123013430000/vendor.img` 提取 `/etc/md`
（31 个文件，含 `cacerts/tls` 17 个、`cacerts/ikev2` 14 个），部署到
`/vendor/etc/md`。这批文件只来自官方 vendor 镜像，不混用其他机型。

补齐后的干净启动见 `md-cert-hs2-20261205.log`：`FindFirst` 返回 1，但 MD
仍在约 87 ms 后进入 exception/clearq，98 秒后恢复并发出 HS2。因此缺少证书
目录是独立问题，已修复；当前的 exception 另有原因，优先怀疑 `FindFirst`
回复的 entry/name 布局与 Android `ccci_fsd` 不完全一致。

注意：上述 exception 出现在“每 fragment 等 busy”的慢路径。改成批量
doorbell 后，MD 走正常的 NVD 快路径，未再进入 CALIBRAT/FindFirst，也就没有
该异常。因此它更可能是慢路径时序或校准提交路径的问题，而不是每次启动都会
触发的固定错误。

用 IDA 对工作区里的 Android `ccci_fsd` 做了对照。反编译得到的
`FS_CCCI_FindFirst` 回复确实是 **3 个 param**：

```text
param0: 4 字节 status
param1: 52 字节 entry
param2: 2 * strlen(name) + 2 字节 UTF-16 名称
```

entry 的 52 字节布局由 `FS_EntryLinuxToDos()` 填写：

```text
+0x00 .. +0x0a  清零
+0x0b           attributes: bit0=只读, bit4=目录
+0x0d           0
+0x0e .. +0x11  creation time（DOS 编码）
+0x12 .. +0x15  0
+0x16 .. +0x19  access/write time（DOS 编码）
+0x1a .. +0x1b  0
+0x1c .. +0x1f  st_blksize（不是文件大小；通常 4096）
+0x20 .. +0x33  清零
```

当前驱动已经使用 52 字节 entry、`2*n+2` 名称和 `st_blksize=4096`，但
`entry[0x0b]` 只设置了目录位，没有设置只读位，时间字段也保持 0。这是下一轮
最值得逐项对齐的地方；在确认前不把 exception 归因于单一字段。

## 2026-12-05 夜间：doorbell 等待是 NVRAM 慢的根因（40 倍提速）

用户反馈“NVRAM 读取太慢，换实现”。实测把 `ccif_kick_wait_us` 从 1 s 降到
20 ms，同一轮 NVRAM 读取的 q4 请求速率从 **~1 req/s** 提升到 **~39 req/s**
（15 秒内从 16 个请求变成 580 个请求），没有改任何 MD 侧协议：

```text
before: fs_requests 204 -> 220 in 15 s (16 req)
after : fs_requests 222 -> 802 in 15 s (580 req)
```

原因是旧 `send_ccif_channel()` 每发一个 FS 回复都要等 `CCIF_BUSY` 清掉，
最长等 1 秒。等待期间模块自己的轮询循环被阻塞，MD 已经放进 ring 的下一个
请求得不到处理，于是整条 FS 链路被锁在“一个回复一秒”的节奏上。MD 实际
清 busy 只需约 25 ms；原厂 `md_ccif_send()` 也从不做这种 1 秒等待。

所以“完整读取 9.4 MB CALIBRAT/NVD_DATA 需要 20 分钟”不是 MD 的固有速度，
而是 loader 自己造成的。现在默认：

```c
static unsigned int ccif_kick_wait_us = 20000;
```

### 实测（2026-12-05 深夜，设备 PECM30TEST000001）

挂载真实 `nvdata`（9.4 MB / 392 文件）后完整读取：

```text
hs1 ack=00008001
fs_requests = 91 -> 275 -> 454 -> 637 -> 799   （约 18 秒读完）
```

也就是说 HS1 到 NVRAM 校准读完从 **约 20 分钟** 降到 **约 18 秒**（约 65 倍）。
`fs_open_ok=153`，`fs_read_cap=0`，`fs_stream_chunk=3456`。

`fs_skip_nvram` 保留两种实验模式，便于快速迭代，但都**不能**替代真实数据：

| 模式 | 行为 | 结果 |
| --- | --- | --- |
| `=0` | 读真实文件 | 799 次 RPC / 18 s，随后 MD 写回 NVD 记录并 assert |
| `=1` | CALIBRAT/NVD_DATA open 返回 ENOENT | ~110 次 RPC / 2 s，但 MD 重试缺失文件后 assert |
| `=2` | 这些文件映射为 overlay 里的空文件 | 1711 次 RPC / 40 s，MD 仍会写回并 assert |

结论：**速度问题已解决，剩下的 assert 与速度无关**。它出现在 MD 的
NVD 写回（`open→seek→write→close`，会写 `NVD_DATA/*` 和 1884 字节的
`INFO_FILE`）之后约 3 秒，且 q1/q4 ring 都已清空、没有未应答请求。
把 `CALIBRAT`/`NVD_DATA` 用 overlayfs opaque 目录做成“空目录”，MD 仍会去
检查 `NVD_DATA\SP80A999`/`SP84A000` 这类 special-data 记录；缺失即 assert。
下一步应继续对齐写回路径（或让 MD 相信 NVRAM 已初始化），而不是继续优化 FS。

另外新增 `halt` 参数：写 1 到
`/sys/module/pecm30_md_loader/parameters/halt` 可提前结束 HS2 等待，测试
迭代时不用等满 `poll_ms`。

注意：`Z:\NVRAM` 根目录必须存在（即 nvdata 分区要挂到 `/mnt/nvdata`）。
实测根目录 open 失败后 MD 会重试并在约 3 秒后 `exception init`，所以
“完全不挂 nvdata”只适合确认 MD 的失败行为，不适合作为快速启动配置。

## SCP/CCCI state sync（2026-12-05 补充）

独立探针已经把 SCP 固件启动和 CCCI 握手打通：
`SHM_INIT(op2) -> RBREADY(op0,data2) -> MD_STATE(op1)`。默认时钟下
`RBREADY` 约 74 秒到达，之后 3 分钟稳定。关键修正是 SCP 的
`core0 DRAM_ADDR` 必须为 LK 的 `0x97d00000/0x13cd`，不是 `0x8f000000`；
loader 源应使用 `0x97b00000`。这为将来 `ccci_fsm_scp.c` 的 MD state
sync 提供了 AP 侧基础，但本轮没有改变“MD runtime q0/q5 不被消费”的结论，
也没有把 SCP 当作 q5 的前置条件。详见
[SCP 启动与 CCCI 握手](pecm30-scp-bringup-20261205.md)。

## 2026-12-05 晚：真实 HS2、AT q5 与 exception 根因

这一轮先把“HS2”判据修正为 q0 控制包，而不是 `poll_ms` 超时：

```text
[25630.377747] pecm30-md-loader: HS2 control packet (reserved=00000000)
[25630.377753] control data0=ffffffff data1=00000000 ch=0 seq=32769 reserved=00000000 len=16
[25630.377783] q0 sys msg=00000119 resv=00000000 sent, write=32
[25630.389811] control data0=ffffffff data1=0000011a ch=2 seq=1 reserved=00000000 len=16
[25630.389839] q0 sys msg=0000011b resv=00000000 sent, write=96
[25630.389843] ccism done sent (ack=1 force=0)
```

随后 q5 的 AT TX 首次被消费，RX 收到 3 个 URC（`+EIMSGEO`、
`+EWIFIRSSITHRCFG`），说明 AT 端口已经真正启动：

```text
ccism-dump: q5 rx r/w/len=240/240/20480 tx=40/40/20480
at rx ch=10 seq=32768 len=43
at rx ch=10 seq=32769 len=41
at rx ch=10 seq=32770 len=41
```

但约 1.1 秒后 MD 触发 exception/clearq。日志显示 q1 持续出现：

```text
[25630.389857] rpc unhandled ch=200 op=00000001 para=17 len=32
[25631.517756] svc q1 pending=48
[25631.517791] rpc unhandled ch=200 op=00000001 para=17 len=32
```

根因是 `handle_rpc_queue()` 只在“已支持的 op”分支推进 q1 的 `rx_read`；
遇到 `ch=200`（`CCCI_MD_DIRC_RX`）或格式不匹配时直接 `goto out`，同一个包
被反复处理，q1 永久堵住。q4 也因此留下 832 字节（2 个分片）未被 MD 消费：

```text
ccism-dump: q4 rx r/w/len=17912/17912/20480 tx=5880/6712/20480
```

修复（已写入 `out/pecm30-md-loader/module/pecm30-md-loader.c`，已编译）：

- 对结构合法的 q1 包，无论 channel/op 是否支持，都推进 `rx_read`；
- 未知包打印 `data0/data1/op/para/len` 和前 64 字节 raw payload；
- 新增 `rpc dropped unknown packet ...` 日志与错误计数；
- 保留已支持 op 的回复逻辑不变。

下一次启动的验收顺序：

1. 等待真实 q0 HS2（`data1=0, seq=32769`），确认 `CCISM_SHM_INIT/ACK/DONE`；
2. 发 `AT\r\n`，确认 q5 `tx_read` 前进且收到 `OK`（不再只看 doorbell）；
3. 确认 q1 不再出现同一 `ch=200` 包重复、无 `exception init`；
4. 如果 `ch=200` 是需要回复的请求，再根据 raw payload 补对应应答。

证据：`artifacts/pecm30-modem-at-20261205/observed-20261205.txt`。

## 2026-12-06 凌晨：FS 提速定型；真实 HS2 被“校准末尾 assert”阻断

结论先行：**NVRAM 提速已完成且与慢速路径等价**。把 `ccif_kick_wait_us`
降到 20 ms（完整 9.4 MB 读取约 18 s）与保持 1 s（约 13 分钟）最终状态**完全
相同**：

```text
fs_requests=799 → NVD 写回(76 次 open→seek→write→close) → exception init
  → clearq → MD 自恢复 → rch=000f0012 超时 → boot ret=0 status0=5443000c
```

因此日常测试一律用 20 ms 快速路径即可，不必再等慢速。本轮定型实测
（`run-fast-mode0-20261206.log`）：HS1 `6416.418` → 最后一条 FS 回复
`6435.345`（约 **18.9 s**）→ `6438.324` exception。

重要澄清：上面的 `rch=000f0012` + `boot ret=0` **不是真实 HS2**。按本文档
前文判据，真实 HS2 必须是 q0 控制包 `data1=0, reserved=0, seq=32769`，并伴随
`CCISM_SHM_INIT/ACK/DONE`。这条快速/慢速路径全程 `HS2 control packet=0`、
`control data0=0`，只有 q1/q4 轮询超时。

本轮逐一证伪了几个假设：

| 假设 | 实验 | 结果 |
| --- | --- | --- |
| HS2 是 HS1 后约 120 s 的墙钟定时器 | `fs_reply_gap_ms=150` 把 FS 拉到 165 s | FS 仍在进行时无 HS2，FS 结束瞬间仍 exception → **证伪** |
| service 线程与主 HS2 循环抢 q0/ACK | `service=0` 单线程跑 | 同样 24 s 读完 + exception → **非竞争问题** |
| 保留上一轮写回的 overlay 可让 MD 跳过校准 | 不删 overlay 直接再启动 | 仍 799 请求 + 写回 + exception → **证伪** |
| 只清空 `INFO_FILE`（`fs_skip_nvram=3`）可走“未初始化”分支跳过写回 | mode3：仅 INFO_FILE 空、其余真实 | 请求反而增至 **1499** 并仍 exception → **证伪** |
| 慢速全量校准能到真实 HS2 | `ccif_kick_wait_us=1000000`（~13 min） | 同样 FS 末尾 exception，无 q0 包 → **当前 nvdata 上无法复现** |

新增参数 `fs_skip_nvram=3`（仅把 `INFO_FILE` 呈现为空，保留全部 CALIBRAT/
NVD_DATA 真实文件）已保留用于后续对照；实测是负结果。

进一步实验（均为负结果，已排除“绕过校准→真实 HS2”）：

- **故意丢回复让 MD 放弃校准**（新增 `fs_blackout_after`）：前 N 次正常回复后，
  对 q4 只消费不回复。MD 在约 35 s 后 timeout 并 `exception init`，不是 HS2。
- **nvdata 完全不挂载**：MD 以约 50 次/s 的速度无限重试 open（`fs_fail` 持续
  增加，`fs_open_ok=0`），既不 HS2 也不立刻 assert，属于死循环。
- **核对 q0 是否“无 doorbell 写 ring”**：常驻 service 线程本就在 `else` 分支
  直接扫描 q0..q8 ring；实测 `svc_q0=q1=q4=0`、`hs2_rch` 从无 bit0，说明 MD
  **根本没有往 q0 写 HS2**，不是我们漏读。
- **异常概述 smem** 全零、无 overview magic；轻量 exception(BIT16) 不带
  assert 的 file:line，需要走完整 core-dump/exception 数据库路径才能解出。


当前判断：真实 HS2 被**校准末尾那次确定性的 MD 内部 assert** 挡在门外；它与
FS 速率、overlay 持久化、INFO_FILE 空值都无关。历史 `observed-20261205.txt`里那次真实 HS2 + q5 AT 是特定会话状态下的产物，尚未找到可复现的触发条件。
另实测：`rch` 超时 + `boot ret=0` 之后 MD 完全静默（常驻 service 线程 `svc_q0=q1=q4=0`，只是空转），不会稍后再补发真实 HS2，所以“放着等”也走不通。
exception smem `exp[]` 基本全零，无法直接读出 assert 文件:行号。

下一步（按优先级）：

1. 用 IDA 对 `ccci_fsd.i64` 逐字节核对**最后几个逻辑回复**（`0x1004 Write` /
   `0x1005 Close` / `0x1022 CMPT` / `0x1025 Detail`）的参数个数、返回值和
   `written` 语义，确认 MD 写回后是否还期望一次隐式 flush/verify。
2. 反汇编 MD 固件里的 assert 路径（`exception init` 前最后状态），或抓取
   MD 侧 debug smem 中的 assert 码，定位它到底在校验什么。
3. 若确认 assert 是“提交后复位”的固件正常行为，则转而研究复位后如何重新
   触发 q0 HS2（而不是把它当成失败）。

## 尚未完成

- AT/q5 已在真实 HS2 后被 MD 消费并收到 URC；但 q1 的 `ch=200` direct 包
  尚未完成协议解析，当前先消费/丢弃，待下次启动确认是否触发 exception。
  `/dev/ccci_at` 只作为 bring-up 探针，不是生产 tty。
- AP 侧完整 CCCI port/tty 枚举和 runtime 双向业务通道。
- 完整 NV/CALIBRAT 加载与校验；当前已能读大文件，但耗时很长。
- 校准结束后的 exception/clearq 是否为固件正常的“提交后复位”，还是仍有一项
  FS/RPC 回复不满足 MD 预期。下一步应抓取 `0x1012 FindFirst` 请求的 4 个
  param 以及 Android `ccci_fsd` 的实际回复，逐字节对齐 entry 结构和
  `FindNext` 句柄语义，再决定是否修改当前 52 字节 entry。
- SIM 检测、热插拔、通话、短信、移动数据（DPMAIF）。
- 飞行模式/复位/异常恢复的完整闭环。

## 复现与证据

```text
artifacts/pecm30-modem-rpc-20261205/
  pecm30-md-loader.final-20261205.c   # 本轮最终源码
  final-sha256.txt                    # 源码与 ko 的 SHA256
  md-final-verify.log                 # 无异常的 HS1→HS2 证据
  md-pipeline-hs2-20261205.log        # 批量 doorbell，121 秒 HS1→HS2
  md-pipeline-clean-overlay-20261205.log # 空 overlay 复验，121 秒 HS1→HS2
  md-cert-hs2-20261205.log            # 完整校准 + 证书目录 + exception→HS2
  md-calib-hs2-20261205.log           # 中途切换 fs_read_cap 的对照
  run-fs-race-trace-full.log          # FS 中断/数据竞态原始 trace
  run-fs-monotonic-seq-full.log       # 独立递增回复序号首次跨过 LTEH_003
  run-fast-mode0-20261206.log         # 定型快速版：18.9 s 读完 799 请求 → 校准末尾 exception
```

已知良好配置：

```text
inspect=1 release=1 hs1_action=2
fs_seq_mode=2 fs_stream_chunk=3456 fs_read_cap=0
FS_RX_STREAM_MAX=65536 FS_READ_MAX=32768
```

## 安全边界

本轮没有刷 boot/recovery/LK/GPT，没有改分区，没有切 USB role，也没有写
stock NVRAM 分区本身；FB 写只落在 rootfs 的
`/var/lib/pecm30-md-overlay`。

---

## 2026-12-06 续：CCB header 根因修复，HS2 稳定复现（AT 上行仍未通）

日期：2026-12-06。内核：`7.3.0-00055-g3eb8974ab7f6-dirty #303`。
驱动源码：`out/pecm30-md-loader/module/pecm30-md-loader.c`（模块名 `pecm30_md_loader`）。

### 根因与修复：CCB_CTRL buffer header

NVRAM 全量读写之后 MD 进入 `ccci_shm_bm` 初始化会断言：

```text
BriefException: [EX Early Stage][core0,vpe0,tc0(vpe0)] Assert fail:
ccci_shm_bm.c 690 0x0 0x0 0x0
```

根因：**AP 侧从未初始化 CCB_CTRL 页**（SMEM 0x8e0c5000，4 KB，20 个 user × 64 B）。
MD 用这 20 个 header 建立 shm_bm 池，空 header 直接触发 690 断言。修复在
`init_md_smem()` 末尾调用 `init_ccb_headers()`（`ccb_init=1` 时）：

- 每个 user 64B：`+0x14 dl_page`、`+0x18 dl_size`、`+0x1c 0xEEFF0011`；
  `+0x34 ul_page`、`+0x38 ul_size`、`+0x3c 0xEEFF0011`；其余清零。
- `dl/ul` 尺寸取 MT6853 `reference/oppo-kernel-mt6853/.../mt6853/ccci_platform.c`
  的 `ccb_configs[]`（已与 Android 遗留页交叉核对；仅第 17 个 DUMMY 的
  `ul_size` 应 640，当前表写 128，属 dummy 无影响）。
- 另补上 MD 在 HS2 前会发的 FS `0x101A GetDrive` / `0x101B GetClusterSize`
  应答（返回 0，4 字节）。

### 可复现的成功命令（设备 `/home/alarm/pecm30-md-loader-diag.ko`）

```sh
sudo insmod /home/alarm/pecm30-md-loader-diag.ko \
  inspect=1 release=1 hs1_action=2 poll_ms=180000 \
  service=1 service_ms=0 service_poll_ms=2 sys_done_force=0 \
  fs_seq_mode=2 fs_stream_chunk=3456 fs_read_cap=0 fs_skip_nvram=0 \
  ccif_kick_mode=1 ccif_kick_wait_us=0 ccb_init=1 ccb_guard=0
```

实测：FS 全量 NVRAM 读写（~800 请求，约 1s）→ 真实 HS2 约 2.2s（Android 约 1.9s）；
`hs2_rch=0x33`、`control_last_msg=0x11a`、`fs_requests≈1489`、`rpc_requests≈32`；
`/dev/ccci_at` 就绪，q5 收到 `+EIMSGEO` / `+EWIFIRSSITHRCFG` URC。

> 关键教训：`ccif_kick_mode=1 ccif_kick_wait_us=0` 取代旧的每分片 20ms 等 BUSY。
> 旧等待是自伤，FS 从约 19s 降到约 1s。

### AP→MD AT（q5/ch12）仍然不通 —— 明确边界

诊断（新增 `at tx consumed rd=.. wr=..` 日志，跟踪 q5 TX 读指针）：

- 面板/`/dev/ccci_at` 写入 `AT\r\n` 后，`at_tx_pkts` 递增、门铃写入；但
  **MD 从不推进 q5 TX 读指针**（无 `at tx consumed`）。
- 门铃后 APCCIF_BUSY 的 bit5 一直不释放；重发命中 busy；等待 **73s** 仍不消费。
- 在 HS2 后立刻（clearq 之前）发、和 60s 后发，结果相同 → 排除“队列复位后
  指针失配/任务晚起”。
- 对照：q0（控制）门铃有效（收到 `0x11a` ACK），q1（RPC）有 32 次应答，
  q4（FS）由 MD 主动轮询；唯独 q5 的 H2D（AP→MD）不被 MD 服务。
- 发送帧已按 vendor `struct ccci_header` 逐字节对齐（`data[0]=0`,
  `data[1]=len+16`, `ch=12`, assert_bit=1, seq 递增），MD 侧 URC 用的也是
  q5/ch10，说明通道号正确。

判定：**MD 侧 UART2 的 AT-command 收任务未就绪**（只有 MD→AP 的 URC 方向通）。
最可能缺的是 Android userspace `ccci_mdinit`/libccci 在 HS2 后走的 DHL/port-open
初始化，把 UART2 的 AT 服务真正拉起来；纯 kernel 侧“写 ring + 敲门铃”不足以
唤醒它。下一步方向：移植/复刻 mdinit 的 DHL/AT port open 序列，或抓 Android
开机时 q0 控制通道在 HS2 之后的完整系统消息序列来对齐。

### 本轮产物

```text
artifacts/pecm30-modem-ccbinit-20261206/run1.log          # CCB 修复后成功 HS2 启动 dmesg
artifacts/pecm30-modem-at-diag-20261206/
  pecm30-md-loader.at-diag-20261206.c / .ko               # 含 q5 TX 读指针诊断
  clean-run-at-diag.log                                    # 干净重载 + 早期/延迟 AT 探测
  SHA256SUMS
out/vendor-extract/{ccci_mdinit,libccci_util.so,libccci_util64.so,md_monitor}
work/pecm30-md-loader.pre-ccb.c                            # ccb_init 之前备份
```

脚本已更新：`/home/alarm/fast-at.sh`、`/home/alarm/run-exp.sh` 统一使用
`ccif_kick_mode=1 ccif_kick_wait_us=0 ccb_init=1 ccb_guard=0`。

### 安全边界（本轮未变）

未刷 boot/recovery/LK/GPT，未改分区表，未切 USB role；RAM-only 加载，WLAN SSH 独立于基带。

## 2026-12-06（夜）HS2 断点定位：`ccci_fs.c:1302` 已破，AP→MD 数据通路仍停摆

### 1. MD 异常文本完整解出

`mdssdbg` 0x280 起的 ASCII 区（按小端 u32 重组）给出完整 `[AFOUND_*]` 块：

```
Label: MOLY.NR15.R3.TC16.S.PR2.SP.V1.P57
SWVersion: NR15.R3.TC16.S.PR2.SP K6853V1_64_6360_20041S NLWCTG_OPPO_CAT12_DSDA_CUSTOM
BuildTime: 2024/08/14 00:17
BriefException: [EX Early Stage][core2,vpe0,tc0(vpe6)] Assert fail: ccci_fs.c 1302 0xffff1022 0xffff1012 0x0
1_OffendingFile: mcu/service/hif/ncccisrv/ccci_fs/src/ccci_fs.c
```

参数含义：`0xffff1022` = 挂起 op（`CMPT_Read`），`0xffff1012` = 最后完成 op
（`FindFirst`），第三参 0。即 **FS 事务 10s 超时**。

### 2. 挂起请求的来源（新参数 `fs_find_empty`）

HS2 控制包到达后 7ms 内 MD 连发 3 条 FS 请求：

1. `Z:\NVRAM\CALIBRAT\LA05_002` CMPT_Read
2. `R:\cacerts\tls\*.*` FindFirst(cap=256)
3. `Z:\NVRAM\NVD_DATA\EL01_000` CMPT_Read ← **应答永不被读取**

`fs_find_empty=1` 让 FindFirst 直接回官方目录尾码 `-6 FS_NO_MORE_FILES` +
空 entry 后：**第 3 条 EL01 读取不再产生**，`ccci_fs.c:1302` 断言消失，
换成了 `ccci_error_code.c 152 0x201 0xf 0x0`（MD 主动报告 cert 目录为空）。
证明 EL01 读取是 FindFirst 命中后的后续动作，且 FS 应答布局本身正确。

### 3. HS2 后 `ch=4 / data1=0x3a` 控制包与 `ctl4_reply`

HS2 之后 MD 从 q0 发来一条音频包：

```
data0=04035cb4 data1=0000003a ch=4 seq=0x8000 reserved=afa0002a len=58
payload: 34 12 1a 00 20 00 01 00 01 00 55 aa 00 30 00 00 ...
```

当时误判为疑似FS池/loopback描述。2026-12-11经本机原厂HAL转换器及实际handler验证，
它是`0xAFA0` MD Alive、type26/size32/index1/total1、版本`0xAA55/0x3000`；
原厂回复16字节`0x2FA0` mailbox而不是原包echo，见[握手续作](pecm30-ims-speech-protocol-20261211.md)。
以下保留当时的试验及观察，不能据此把`ctl4_reply`当正式speech初始化。

新增 `ctl4_reply=1|2|3`（echo 原包 / 回 `CCISM_SHM_INIT_ACK` / 回 `CCISM_SHM_INIT_DONE`，
均带 ch=4，走 q0_raw 通用编码器 `q0_send_raw()`）。

**实验结果（`ctl4_reply=1`，echo 原包）**：

- `ccci_fs.c:1302` 断言**不再出现**（150s 观察期内无任何 assert）；
- MD 进入运行态：q5 收到 `+EIMSGEO: 100,1,"",...` 与两条
  `+EWIFIRSSITHRCFG: 0,4,-85,-88,-75,-78` URC；
- `/dev/ccci_at` 可读，URC 文本正常。

这是本项目第一次让 MD 越过 boot 断言、进入多任务运行态。

### 4. CCB / shm_bm 确实已初始化

`ccb_post_dump=1` 在 HS2 后 dump `SMEM_USER_RAW_CCB_CTRL`：每个 64B header 的
`+0x00` / `+0x20` guard 已由 MD 改写为 `0xAABBCDDD`，`+0x14/+0x18/+0x34/+0x38`
保留我们写入的 page/buffer 尺寸（如 `0x400/0x8000`、`0x5000/0x1e000`），
`+0x1c/+0x3c = 0xEEFF0011` 未动。说明 MD 侧 `cccisrv_task_init` 已消费 CCB 配置、
shm_bm 池已建立。

### 5. 仍未解决：HS2 之后 MD 完全停止消费 AP→MD 的 CCIF ring

用 q4/q5 TX 读指针（MD 侧 `tx_read`）逐 2s 采样：

| 时间窗 | 现象 |
|---|---|
| HS2 前 | q4 TX `tx_read` 正常推进，~800 条 FS 应答全部消费 |
| HS2 后 | q4 `tx_read` 停在 5360（LA05 应答末尾），后续应答 0 消费 |
| HS2+0.1s ~ +60s | q5 TX `tx_read` 恒为 0（25 次 AT 探测，含 150ms 间隔） |
| HS2 后 | 连 q0 TX 也不再推进（`tx_read` 停在 140，之后写入的 0x11b/0x10000 均不被读） |

已排除的变量：

- **时机**：HS2+0.1s 到 +60s 全窗口均不消费；
- **门铃**：`send_ccif_channel()` 与 vendor `md_ccif_send()` 逐字节一致
  （BUSY|=bit(n) 后写 TCHNUM=n），且 `tchnum` 会被 MD 清零，说明中断已被接受；
- **唤醒通道**：先发 ch7（`AP_MD_CCB_WAKEUP`）门铃、或先发 q0 系统消息
  `MD_WAKEN_UP=0x10000`，均无效；
- **BUSY 残留**：`ccif_kick_mode=3`（清 BUSY 再 kick）后 BUSY 立刻回到 0x31，无效果；
- **包格式**：AT 包头逐字段对齐 vendor（`data[0]=0`、`data[1]=len+16`、
  `ch=12`、`seq` 递增、`assert_bit=1` 与 `0` 都试过）；
- **EXP ring**：`ccif_rx/tx_exp_size[]` 中 q4/q5 尺寸为 0，AT/FS 不在 EXP ring 上。

结论：**MD 侧的 "多任务" 数据接收任务没有运行**（`ccci_fs/rpc/at` 的 AP→MD 方向），
MD 只保留 q5 RX（MD→AP URC）与 q0 的 boot 期读取。这与用户态 `ccci_mdinit`
在 HS2 后继续做的 port/DHL 初始化有关，纯 kernel 侧“写 ring + 敲门铃”不够。

### 6. 复现命令（本轮最新）

```sh
sudo insmod /home/alarm/pecm30-md-loader-diag.ko \
  inspect=1 release=1 hs1_action=2 poll_ms=180000 \
  service=1 service_ms=0 service_poll_ms=2 sys_done_force=0 \
  fs_seq_mode=2 fs_stream_chunk=3456 fs_read_cap=0 fs_skip_nvram=0 \
  ccif_kick_mode=1 ccif_kick_wait_us=0 ccb_init=1 ccb_guard=0 \
  ctl4_reply=1                      # ← 关键：HS2 后回应 ch=4/0x3a 控制包
```

诊断附加参数：`fs_find_empty`、`at_rx_dump`、`at_tx_trace`、`at_boot_send`
（`at_boot_delay_ms`/`at_boot_gap_ms`/`at_boot_n`）、`at_wake_ch`、`at_wake_msg`、
`at_assert_bit`、`ctl4_seen/ctl4_sent`、`rinq qN` 环形队列快照。

### 7. 下一步建议

1. 在 Android 侧抓 HS2 之后 q0 的完整系统消息序列（vendor 内核 `sys_msg_handler`
   的 `system message (%x %x %x %x)` 日志），确认 AP 对 `ch=4/0x3a` 的真实应答；
2. 对照 `ccci_mdinit`/`libccci_util.so` 在 HS2 后做的 DHL/port-open 调用序列；
3. 若确认需 CCB 数据面，则实现 muxd 侧 AT 的 CCB 发送路径，而不是 CCIF ring。

---

## 2026-12-06（追加）：CCIF ring 实测对齐 + CCISM 的 SCP 依赖

### 1. AP→MD 包布局（HS2 之后运行态）

实测（q0 `tx` 缓冲逐字节 dump + `tx_read` 采样）：

- 包头 8 字节 `{0xAABB AABB, len}`，紧跟 `len` 字节数据，
  尾部 `{0xCCDD EEFF, 0xCCDD EEFF}` **紧贴在 `8 + len`**，
  下一包 **按 4 字节对齐**（`ALIGN(16 + len, 4)`）。
- HS2 之前的 boot FS 任务用 8 字节对齐（`8 + ALIGN(len,8) + 8`），
  所以驱动按 `hs2_jiffies` 切换布局（`queue_tx_fragment` / `at_send` /
  `q_send_raw`）。
- 关键证据：三条 16 字节 payload 的系统消息（`0x119 / 0x10e / 0x11b`）
  在 `ctl4_reply=0`（不 echo）时为 **0→32→64→96**，
  即 `tx_read == tx_write`、被完整消费。
- 58 字节 loopback 回复（ch=4 / data1=0x3a）之后的 4 字节偏差仍未完全解释：
  - 旧 8 对齐编码（stride 80，下一包头在 144）→ `tx_read` 停 140；
  - 新 4 对齐编码（stride 76，下一包头在 140）→ `tx_read` 停 136；
  - 两次都停在“下一包头 − 4”。MD 之后也不再读 q0（`q0probe` 追加的
    32 字节包 `tx_read` 不动），说明它此时已离开 q0 读取状态，
    该 4 字节偏差暂时不影响结论，但非 8 倍数长度的包仍需 8 对齐保护。

### 2. 运行时特性表缺 `CCISM_SHARE_MEMORY`（id 14）

NC 区 `RUNTIME_DATA`（AP `0x8e0bb800`）实测特性表：

| id | 含义 | 实测 payload |
|---|---|---|
| 1 | EXCEPTION_SHARE_MEMORY | `0x400ad000 / 0x10000` |
| 2 | CCIF_SHARE_MEMORY | `0x400d6000 / 0xb4280` |
| 13 | MD_IMAGE_START_MEMORY | `0xe0000000 / 0x245947c` |
| **14** | **CCISM_SHARE_MEMORY** | **缺失（support=1, len=0）** |
| 15 | CCB_SHARE_MEMORY | `0x400c5000/0x1000` + cache `0x49400000/0x17c000` |
| 17/18 | DT_NETD / DT_USB | `0x400c6000/0x2000`、`0x400c8000/0x1000` |
| 26 | AUDIO_RAW | `0x400c9000/0xd000` |
| 28 | CCISM_SHARE_MEMORY_EXP | `0x4018a400/0x1e400` |
| 38 | MD_MEM_AP_VIEW_INF | 6 组 `(md_view, ap_view, size)` |

MD 视图与 AP 物理地址换算：`md_view = ap_phys - 0x4e000000`
（`0x8e000000 ↔ 0x40000000`）。已按 vendor
`md1_6297_noncacheable_fat[]` 推出 **CCISM_SCP = AP `0x8e0bd000`
/ MD 视图 `0x400bd000`，32 KiB**（= NC 块中 MDCCCI_DBG 起点 `0xad000` 之后
64 KiB）。本轮已在 `runtime_feature_data()` 补上 id 14。

### 3. 10 秒断言 = 等 SCP（不是 ring 问题）

HS2 之后 MD 的完整控制序列（q0，ch=3/2/4）：

```
MD → AP  HS2   data1=0 reserved=0
AP → MD  0x119 (CCISM_SHM_INIT)
MD → AP  0x110 (MD_SW_MD1_TX_POWER_REQ)
AP → MD  0x10e (TX power, mode=1)
MD → AP  ch4 / 0x3a / len 58  (MD Alive，原记录误称loopback)
AP → MD  echo (ctl4_reply=1，当时的实验，不是原厂MD Alive应答)
MD → AP  0x11a (CCISM_SHM_INIT_ACK)
AP → MD  0x11b (CCISM_SHM_INIT_DONE)
```

- 发 `0x11b` 后 **HS2+10.0 s** 必定断言
  `ccismcore_ccci.c:897`（`[EX Early Stage]`，参数全 0），
  随后走 exception：ch16 → AP ACK → ch18 clearq done → ch17 ACK → ch19。
- **不发 `0x11b`（新增 `ccism_done=0`）时 70 s 内无任何断言**，
  MD 静默等待，q5 URC（`+EIMSGEO` 等）照常上报。
- vendor 侧源码证实 `CCISM_SHM_INIT_DONE` 只在 **SCP 回 RBREADY 之后**
  才发给 MD（`fsm/ccci_fsm_scp.c:180-190`），而 RBREADY 需要 AP 先
  把 CCISM_SCP 物理地址通过 IPI 交给 SCP 并由 SCP 初始化该区。
- 实测该区在断言前后都是全 0（MD 从未写入），即 MD 在等 SCP 侧就绪。

结论：**MCU 的 CCISM（MCU↔SCP 共享内存 IPC）必须等 SCP 起来**，
这是 `pecm30-scp-bringup-20261205.md` 那条线的强依赖。
在此之前驱动默认不发送 `0x11b`（`ccism_done=0`），MD 保持稳定。

### 4. SCP 现状（本轮核对）

- SCP 探针可重新编译（新增 `ccism_base` 参数，便于指向 `0x8e0bd000`）。
- 本轮冷启动到 Linux 后 **TCM（`0x8e500000`）全 0**，
  `core0 pc/lr/sp=0`、`clk_en=0`；探针写入 TCM 不落地，
  SCP 核心未运行（上次 20261205 成功时 TCM 里已有 LK 放入的 loader/firmware）。
- 因此 SCP 需要 **LK 先装载固件**（即先正常启动一次 Android 再回 fastboot），
  或在主线里补 SCP 电源域 + remoteproc；这两条都属于后续工作。
- 已把 live SCP 固件（`0x97b04000/0xb6600`）dump 到
  `artifacts/pecm30-scp-probe-kmod-20261205/scp-fw-live-20261206.bin`
  （sha256 `0482ce81…6eabf61`，内含 `[CCCI%d` 等 CCCI 日志串），
  供后续分析 SCP 侧 CCISM 初始化。

### 5. 本轮新增诊断参数

- `q0probe_len=<a,b,c>`：服务线程启动后依次往 q0 追加指定长度包并采样
  `tx_read`，用于标定 MD 读端步长；
- `ccism_done=0|1`：是否发 `CCISM_SHM_INIT_DONE`（默认建议 0）；
- `out/ncread`：NC 区/任意物理区 peek/poke + `outfile=` 二进制导出模块。

### 5. 2026-12-06 补充：SCP SRAM 冷启动不可写

- Linux 冷启动后 `0x10500000` 读全 0，`ncread` 写入立即读回仍为 0：
  SRAM 未上电/被隔离。`clk_sw=0x100`、`clk_en=0x30007`、四个 SRAM PD
  寄存器全 0、core0 reset 已释放、TOPCKGEN `scp_sel` 改 26 MHz 也无改善。
- `smc_req`（vendor `scp_resource_req`，SMC `0xc2000232`）：
  `req=0 → a1=0x550000`，`req=1 → 0`，`req≥2 → -2`；调用后 TCM 仍不可写。
- 对照 `dmesg-20261205-scp-full-auto.log`：成功那次的 `after-sram` 已经有
  `clk_en=0x30007`、mbox init 值、core0 PC 非 0 —— SCP 是上一次 Android
  启动后仍在运行，**热重启没掉电**，所以 TCM 可写。
- 结论：从 Linux 冷启动无法自行拉起 SCP；需要“先启动 Android 再热重启回
  Linux”，或者补齐主线 SCP 电源域/clock gate 驱动。
- rootfs 已装 `pecm30-autotest.service`（oneshot，由
  `/home/alarm/.autotest-pending` 触发）：下次 Linux 启动自动执行
  SCP 冷启动 + `ccism_done=1` 的 MD 测试，日志写
  `/home/alarm/autotest-*.log`。
- 预备工具 `out/scp-pwr/scp-pwr.ko`（`stage=1..4`）：逐项尝试
  `scp_enable_sram`、强制 `clk_en`、`cfg+0x20` vcore 请求码、释放 core0，
  每步做 SRAM 写读测试，用于下一次设备在线时快速定位缺哪一步。

## 2026-12-06（深夜）：冷启动 SCP + 全分区挂载后复现 HS2

SCP 已能从 Linux 冷启动（见
[冷启动配方](pecm30-scp-coldboot-20261206.md)），在此基础上用同一套
md-loader 参数复现了完整 HS2：

```text
[ 4947.375829] pecm30-md-loader: hs2 early, fs seq reset
[ 4947.469872] pecm30-md-loader: exception init, sent H2D_EXCEPTION_ACK
[ 4957.471742] pecm30-md-loader: exception clearq, sent CLEARQ_ACK
[ 5124.814668] pecm30-md-loader: hs2 real rch=000f00b3 ack=000f00b3
[ 5124.873094] pecm30-md-loader: boot ret=0 status0=5443000c status1=53320000
[ 5129.876234] pecm30-md-loader: at rx ch=10 seq=32768 len=43
```

新增结论：

1. **`protect1`/`protect2`/`nvcfg` 必须挂载**。只挂 `nvdata` 时，MD 在
   `Z:\NVRAM\CALIBRAT\LA05_002`、`R:\cacerts\tls\*.*`、
   `Z:\NVRAM\NVD_DATA\EL01_000` 之后断言在 `ccci_fs.c:1302`
   （`CMPT_Read` 10 s 超时），且不会自愈；补齐 `X:`/`Y:`/`S:` 后
   正常走到 `hs2 real`。
2. 冷启动 SCP 与 LK/Android 热路径在基带侧行为一致：`RBREADY` 10 ms，
   HS2 约 2.5 s（MD 自身 exception→clearq 恢复约 3 分钟属已知路径）。
3. `md-loader` 的 `regulator_put()` WARN（`drivers/regulator/core.c:2675`）
   已修：保留 `vrfdig_reg` 句柄让 VRF12 常开。
4. AP→MD（q5/ch12 AT 上行）仍停在已知边界：MD 不消费 q5 TX，
   需要 `ccci_mdinit` 的 DHL/port-open 初始化，纯 kernel 侧无解。

证据：`artifacts/pecm30-md-cold-20261206/dmesg-coldboot-hs2-20261206.log`。

## 2026-12-07 复核：q4(FS) 会被消费，只有 q5(AT) 不被消费

在不重载 `md-loader` 的前提下，用 `svc_ccif_trace=999999` 让空闲中的
service 线程持续打印 CCIF/队列快照（该块位于 `service_ms` 到期分支之前，
所以空闲态仍可读），得到的关键数据：

```text
ap busy=00020070 start=00020070 tchnum=0 rchnum=0 ack=0
md con=0 busy=0 start=0 tchnum=0 rchnum=00020070 ack=0
q4 rx rd=17768 wr=17768 len=20480 tx rd=5360 wr=5872 len=20480
q5 rx rd=240   wr=240   tx rd=0    wr=68/104/140/176/212
```

结论：

1. **q4（FS/NVRAM）AP→MD 确实被 MD 消费**：`tx.read` 已推进到 5360。
   所以“HS2 后 MD 不读任何 AP→MD 队列”不成立，问题只出在 q5。
2. q5 RX（MD→AP URC）正常 `rd==wr`；q5 TX 只有 AP 在写（`wr` 增长），
   MD 的 `tx.read` 始终 0。
3. `APCCIF_BUSY` 是**只读状态**：向它写 `0xff` 后读回仍是 `00020070`；
   它和 MD 侧 `rchnum=00020070` 一致，反映 MD→AP 待确认位，而不是
   AP→MD 的发送忙。`md_ccif_send` 里的“busy 就跳过门铃”在这种状态下
   会永远跳过。
4. 用 `ccif_kick_mode=2`（只写 TCHNUM，强制门铃）后 q5 `wr` 继续增长、
   `tx.read` 仍为 0；`at_prewake`/`at_wake_ch=0` 也无效。
   → 不是门铃没送到，而是 **MD 的 AT（UART2/MUX）接收任务没有读 q5**。
5. 报文格式已复核：`struct ccci_header` 是 `data[2]; channel:16; seq:15;
   assert:1; reserved;`，`at_send()` 的 `pkt+8/12/16/20` 与之完全一致
   （`ch=12` 在 `pkt+16`），不是头偏移错误；`assert_bit=1`、seq 连续也正确。

因此边界进一步收敛为：**MD 固件侧的 AT 接收任务需要额外初始化/唤醒**
（`ccci_mdinit`/`muxd` 的 port-open 或 AT 通道握手），不是 q5 ring、
门铃或 packet 格式问题。下一步要么抓到 Android 下 q5 的完整首次
“open→AT→OK” 交互，要么从 MD 镜像里定位 UART2 任务的启动条件。

## 2026-12-07 最终复核：FS 事务标识与启动电压修复，AT 已通过

最新状态以 [SIM 测试前验证记录](pecm30-modem-pre-sim-20261207.md) 为准。

- FS 回复必须原样保留 CCCI `reserved` 事务标识，每个分片均带回请求值。
  修正后 MD 继续完成运行期 NVRAM 访问，q5 上 `AT`、`ATI`、`AT+CGMR`
  均返回 `OK`；首次会话约 21 分钟后仍正常。
- 所有 CCIF 队列恢复 vendor 的 8 字节布局；删除 HS2 时 4 字节重排。
  旧的“运行期改成 4 字节”和“纯 kernel 无法发送 AT”推断撤回。
- HS2 以真实 q0 控制包判定，非零 `hs2_rch` 可能只是异常中断；等待循环
  在 HS2 即退出，服务线程每轮继续 CCISM 握手。
- q0/ch4 是 PCM 端口，不需要原包回显；`ctl4_reply=0` 验证通过。
- SCP 复位后 VMODEM 实测降到 575 mV，loader 必须先持有 MD SRAM 825 mV，
  恢复 VMODEM 825 mV，再恢复 VRFDIG 700 mV。补齐后，两轮 Linux 内
  SCP/MD 冷复位启动均通过、`md_exceptions=0`。

当前为 SIM 测试前的 bring-up 状态。`CFUN=0`，未做 SIM 查询/拔插、
网络注册、通话或移动数据；完整 tty/ModemManager/DPMAIF 尚未接入。
复现脚本为 `scripts/pecm30-md-runtime-test`，回归为
`python3 scripts/test-pecm30-md-ring.py`；工件与日志保存在
`artifacts/pecm30-modem-q5-20261207/`。历史启动镜像未重新验证。
