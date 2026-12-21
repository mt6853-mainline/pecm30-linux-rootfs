# PECM30 SCP 共享内存、日志与初始化通知接收

**后续射频进展**：同一 boot 已真实 LTE 驻网，MM LTE→自动 NR 往返与 NR 信号
显示通过；AP CCISM 区仍全零，不能混同两个验收。见
[无人值守 LTE 与 MM 控制](pecm30-lte-and-radio-unattended-20261209.md)。

## 验收范围

2026-12-09，boot `8f117d0c-85cf-4afc-b01b-869d196cb501` 已完整单次启动通过：
修正共享 GPR、提前挂接 logger IRQ，真实 RBREADY 为 21 ms，HS2、CCISM_DONE、
MD READY、AT/ATI/CGMR 均通过；随后 MM/MUX、SIM、中国移动 NR 驻网恢复，
MD 异常 0、bearer 空。日志读取了固件发布的 8110 字节，AP rpos 从 0 前进到 8110。

同一 boot 随后完成独立 sensor INIT_DONE 接收，五个邮箱 TX/RX 均空，SCP
自行睡眠；标准 A1/A2 对照确认状态保留、释放后再次睡眠。AP 加速度/陀螺仪
三组三轴读取正常，iio-sensor-proxy 已恢复 active，MM 驻网未受影响。

这是 **SCP 子系统**空闲睡眠/唤醒，不是整机 suspend、LTE、短信或通话验收。
未刷分区、改 NV/固件指令、切 USB 角色、交接 IMU 引脚，也未启用蜂窝数据、
APN/IMS、短信或拨号。下面另列新 15 文件入口的整合验收，不混同独立模块结果。

### 15 文件整合入口：已单独实机通过

随后 boot `94a5724d-d8ee-4d35-9205-006e998676f0`，同一序列号经真实 fastboot
临时启动同一镜像一次。新冻结包的完整入口 unit 退出 0，logger 和 sensor-event
均为真实 IRQ 事件 1 次、last_error/unexpected=0；无需人工接续。真实
SHM_INIT→RBREADY 为 **17 ms**，HS2、CCISM_DONE、MD READY、AT/ATI/CGMR 通过。
logger 提供 8110 字节新生产日志，五邮箱 TX/RX 全空。

完整入口之后单独执行一次 A1/A2：前后 sleep_debug 均为 4、两次 ACK 均为 a0；
awake 窗口内 MPU8=`9f000000..9f300000`、MPU10=`9e0bd000..9e0cd000`、
configured=1、共享 GPR=`8f000000/300000`，并保存完整 TCM 与 CCISM 快照。
没有 MD IPC 或 reset；取样后恢复原生 n_gsm/MUX/MM，结果为
registered-no-data、46000 home/attached、实际 5gnr、bearer 空、MD 异常 0。
AP IMU 再读三组全部三轴正常，iio-sensor-proxy 恢复 active。

整合包主机路径为 `artifacts/pecm30-scp-services-20261209/verified-start-services-pack/`，
设备路径为 `/var/lib/pecm30-scp-services-20261209/verified-start-services/`。
明确选择 `--ap-owned-imu --scp-logger --scp-sensor-events` 才启用，不改变旧包默认。
两个接收者都必须在 SCP reset 前先卸载；不自动重放 BROM 或 SHM_INIT。
主机 `live-integrated/` 保存该 boot 的入口、睡眠唤醒和原生驻网结果；
`all-regression-integrated.log` 为整合后 67 项 Python 测试及其中实际 C 用例，全部通过。

## 共享 GPR 的根因修正

原厂 MT6853 `scp_reg.h` 将 core0 `+0x44/+0x48` 定义为共享 DRAM 地址/大小；
`scp_helper.c` 在释放 reset 前写 `scp_mem_base_phys/scp_mem_size`，用于建立 MPU。
此前将其误解为固件堆，导致 logger 初始化被固件拒绝。

| 用途 | 正确值 | 位置 |
|---|---|---|
| 共享保留区 | `0x8f000000/0x300000` | GPR1/GPR2 |
| 固件堆 | `0x97d00000/0x13cd` | region-info 的 ap_dram，保持不变 |
| logger 池 | `0x8f100000/0x180000` | 共享保留区内，1 MiB 有效环 |

第一轮真实 IRQ 已接收 INIT、TX 也被消费，但固件报 `Skip logger init ipi`，
configured=0；实际 MPU8 为 `0xa7d00000..0xa7d013cd`。修正后实际边界为
`0x9f000000..0x9f300000`，才接纳转换后的 logger 地址 `0x9f100000`。
ACK/TX consumed 不能代替固件 INIT 验证。新 shared_region 显式 opt-in，
reset 内写两项 GPR 并读回，仍保留完整 no-map、身份和 AP IMU 所有权门禁。

## logger 必须提前挂接

mailbox3：RX word24/pin12，TX word6/pin3，消息 6 words；物理 SPI439，父 GIC
hwirq471。晚接入虽可 INIT，却错过固件 1 秒门限后的日志定时器创建；单独补发
原厂 ENABLE `0x103` 读回 flags=3 仍无产出，已保留为失败对照。

修正顺序：reset 内装载固件与私有配置 → defer_release/prepared → logger
`start=1 arm=1` → root-only release_core 单次释放 → 真实 IRQ 核验 metadata、
实际 MPU、指针/header 读回 → INIT 回复 → configured=1 和 ENABLE flags=3
读回 → 放行 MD。release 开始即消耗 prepared，失败不自动重试。

另修正 release 状态语义：`SW_RSTN_CLR=0xff01` 是已解除 reset，不是必须
自清零的请求；现在等待 bit0=1，真实 C 同时验证 ff01 成功、ff00 失败。

`/dev/pecm30-scp-log` 为 0600，限长读取，仅用户复制成功后推进 AP rpos。
未知 IRQ 位/消息保留并停收，不清整邮箱；所有 RX 为空才清全局 SPM 通知。

## legacy SENSOR INIT_DONE 阻塞睡眠

logger 修复后，mailbox2 RX pin17=`0x20000` 仍 pending。原厂非拆分 legacy
pool 为 TX34/RX30 words，因此接收 offset=word34、pin17。实包为
`id=3,len=48,payload[0]=0x000006ff`，余下 11 words 全零。

用户原厂仓库证明 id3=IPI_SENSOR；action6=SENSOR_HUB_NOTIFY、event0=SCP_INIT_DONE，
sensorType=ff。`SCP_nanoHub.c` 对它记录 ready/通知 power monitor，而非采样数据。
新 sensor-event 模块只接收该精确原包：真实 SPI438 IRQ，双读比较，先保存原包、
再 ACK 自己的 pin17并读回；未知包/位保留，不重试。它不发 IPI、不发布 FIFO、
不做 SET_CONFIG、不启用 SCP 传感器，也不改变 AP IMU 所有权，不是完整 sensorhub。

实测 irq_events=1、received=Y、last_error/unexpected=0，五邮箱随后全空。

## 睡眠时 SRAM 不能当成有效快照

原厂枚举 `IN_SLEEP=4`；helper 专门缓存 region-info，因为睡眠时 SRAM 可能
不可访问。通知接收后，sleep debug 变为 4、CLK_SW_SEL 从 100 变为 200，
AP 读 TCM 为 0，不能误判为固件丢失。一次正常 awake A1/A2 对照：

| 阶段 | sleep debug | AP 读 MPU8 | firmware configured |
|---|---|---|---|
| 请求前 | 4，sleep | 0/0，SRAM 不可读 | 0 |
| A1 消费后 | 1，debug-idle/可执行 | `9f000000/9f300000` | 1 |
| A2 释放后 | 4，再次 sleep | 0/0，SRAM 不可读 | 0 |

两个请求实际 ACK 均为 a0，未发 MD IPC/reset，驻网、bearer 空和异常 0 保持。
后续 TCM/ring 分析必须注明 awake 状态。DRAM logging bit1 会随空闲阶段回落，
不把初始日志产出称为全天连续日志验证，也不靠反复 ENABLE 保持 SCP 常醒。

## 包与失败历史

持久证据：`artifacts/pecm30-scp-services-20261209/`，设备在同名 `/var/lib/`。
原 13 文件包、第一轮失败二进制、各轮 14 文件包、失败结果均独立保留，没有
改 pins 或把失败改成成功。源码副本位于该目录，不依赖 `/tmp`。

模块 SHA256：

- scp-pwr2：`622aba622b029ffe5925c5ea90cc5617e3c69f61bcbe5b8590a22783e286ade0`
- logger：`1b42ae883aac8ed24d2875c6c35ef422fa4579f03ea875dce184d666d2bb1ce2`
- sensor-event：`475ba6f16597e67d1baa6e6223413abbfba64c2577e2533f30e6b157238ba182`

中间 a5ed9491 boot 曾在 release_core 缺 modinfo 类型、已挂载 NV 根目录权限
预检处被拦，两次都未启动生产者。已补参数类型；对已挂载分区校验来源、ro/noload
和路径父目录，不再错误要求 Android 文件系统根目录符合工具包目录权限。
接续仅复用本 boot 的真实只读 BROM 证据，没有重发一次性查询，失败记录均保留。
之后 release 状态误判使入口退出时，SCP 实已运行，MD 尚未启动；没有重发 release，
而是确认 MD 已隔离后受控交接。最终 8f117d0c boot 已完整入口一次通过，无接续。

临时启动镜像 SHA256 仍为 `01551cb379444084b8987acf5dcb109314b0cc2522d812e373380b88a1e83e02`。
W=1、真实 C 协议/游标/通知接收及 Python 回归通过，明细见证据目录日志。

## 剩余边界

- 新日志仍有 ring buffer write(7 0 18) 的零长度错误，32 KiB CCISM 的 AP 快照
  为零；不能猜尺寸写现场，也不能把共享 GPR 修复等同 ring 修复。
- 原厂 AP 本就清 CCISM 再 SHM_INIT，不因表面全零直接删除 clear_ccism。
- 下一步在正确 awake 窗口核对 ring 初始化与消费者，再继续 LTE 初始化对照。
- 新整合 boot 的 awake 快照已排除“TCM 全零就是固件丢失”的误读：
  `TCM 0xb7068=0x9e0bd000`、`0xb706c=0x9e0bd008`，表明运行 context 已记录
  共享区和 ring 控制块地址；但 AP 的 32 KiB CCISM 快照仍全零，实际日志继续
  报 length(0)。固件 `0x179e2..0x17a62` 的 create 路径本会写 header、双向长度
  和 footer；仅有 RBREADY/指针不证明这些写入对 MD 可见。
  接下来区分初始化写入受阻、地址映射/保护与后续清零，不能凭此断言具体根因，
  也不能直接把日志中的 7 命名为 queue7。
- 整机睡眠和普通开机自动基带仍须独立验证。reset SCP 前先卸载 sensor-event、
  logger 两个 IRQ 接收模块，再做 MD 关停/隔离及受控交接。
