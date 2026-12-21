# PECM30 基带：ATF 只读查询与 BROM 前置条件

日期：2026-12-04。承接[电源/时钟平台层](pecm30-modem-platform-20261204.md)。

后续：[首次 ROM 路径与资源持有层](pecm30-modem-owner-20261204.md)。已修正
LK 函数边界并找到 iothread 调用者，确认直跳漏原厂 signal/wait；冷态资源
helper 已本地测试/编译，尚未接入实机，也没有重放 BROM 查询或执行 release。

## 实测结论

**已在 #303 热加载并卸载只读诊断模块，实测 BROM 尚未完成：**

```text
CHECK_FLAG = [0, 0, 0, 0]
CHECK_DONE = [1, 0, 0, 0]
```

这与“LK 报告 MD1 镜像预加载成功”是不同层级的状态。不能据预加载成功，
就执行继承电源关闭、冷启动或 kernel boot-up。此次没有操作 MD 电源、
写 MD/CCIF 寄存器、设置电压、访问 NV/SIM 或运行蜂窝业务；#304 未部署。

设备仍运行 #303，boot ID 为 `4d4eea5d-b026-405d-ba83-7df0da5a8083`。
证据：`artifacts/pecm30-modem-handover-20261204/`，核心结果为
`live-brom-probe.json`、`live-rails.json` 和 `verification.json`。

## 1. 先核对实际安装的安全固件

只读核验主 TEE 分区与用户备份 `backups/tee1.img` 一致：

```text
tee1: 5242880 bytes
SHA256: f6da588790ea343b2cd9bdfe3f757be1f7e33d67576b44e422ab24d53b2c286d
```

tee2 是 11534336 bytes，不与 tee1 整分区混同。另只读核验它前 225792
字节的 ATF container，与主副本一致：

```text
ATF container SHA256: c5f4a432c71bc9000b691817f1b753490b9a299b3e0a07a0cd2442e06d774718
```

诊断前核验主副本；诊断后补验备用 ATF，并将脚本加强为同时检查两者。
没有为此重放 SMC，也没有把整分区大小相同作为 ATF 相同的依据。

IDA MCP 分析用户备份，不下载其他人的固件。去掉 512 字节外层 header 和
576 字节内层 header，提取 file offset `0x440` 起的 BL31 code，按 AArch64、
image base `0x4ce01000` 导入。字符串引用与 switch table 对齐均交叉核对。
仅去外层 header 或连同 container 从零地址导入会错解 ADRP/jump table，
这两种中间数据库已删除，不能用它们的伪代码指导实机操作。

有效数据库保存在本轮 `bl31-code.bin.i64`；LK 补充分析保存在
`lk-handover.i64`，前阶段 LK 数据库已恢复至分析前版本，散列核验通过。

## 2. 子命令名为 status，不代表没有写操作

下列地址是该固件的虚拟地址，不是 Linux devmem 操作配方。

| 请求 / 处理函数 | 二进制行为 | 本轮策略 |
| --- | --- | --- |
| `0xc2000505`, request 6, command 2；`0x4ce17be8` | 读取 AP `0x1001a824/828/82c/830` 并返回四个字 | 允许只读查询 |
| 同上 command 3；`0x4ce17b54` | 读取同四个字；全部为 1 才返回 a0=0，否则为 1 | 允许只读查询 |
| 同上 command 4；`0x4ce17c48` | 向 `0x1020e700` 写 2/3，再读 `0x1020e300` | 禁止当作只读 status 调用 |
| 同上 command 0；`0x4ce17af0` | 写 `0x20000024=1`，随后读 MD `0x20000070/74/24`，即 kernel boot-up | 未调用；不能假定未完成 BROM 时这些读操作安全 |
| 同上 command 1 | kernel power dispatcher 不支持，返回 `0xfffffff2` | 不把 LK 的枚举直接套进 kernel 接口 |

顶层 CCCI dispatcher 为 `0x4ce16df4`，power dispatcher 为 `0x4ce17ca8`。
`atf_readonly_queries.json` 和 `atf_power_wrappers.json` 保存反编译与关键
反汇编依据。写入返回值的 STR 目标是调用方输出指针，不是硬件寄存器写。

LK 使用不同入口 `0x8200040b`。其 power dispatcher `0x4ce17d40` 支持
LK boot-up 的 command 1；不能拿这个事实证明 Linux kernel command 1
可用，也没有从 Linux 调用 LK 的写接口进行试探。

首次审计在 LK 中找到 `0x4c41c9d0` 发起 request 6 / command 1 的静态路径，
当时尚未解析到调用者；后续已修正真实入口至 `0x4c41c964` 并找到 iothread
调用，见上方后续报告。没有把“未解析到调用者”当作“证明从未调用”。
当前四项标志为零，尚不足以区分未启动、
未完成、失败或状态后来丢失，不能直接归因于某一条 LK 分支。

## 3. 已实现并实测的只读查询工具

- 内部 helper：`linux/drivers/soc/mediatek/mt6853-md-brom.h`。
- 显式诊断模块：`scripts/tests/pecm30-modem-brom-live.c`，不接入
  Kconfig/Makefile，不自动加载，不提供任意 SMC 或 MMIO 参数接口。
- 门禁与一次性执行：`scripts/pecm30-modem-brom-probe.py`。

helper 固定只执行 CHECK_FLAG → CHECK_DONE → CHECK_FLAG 三次查询；
核验前后采样一致、返回字长度、DONE 与 flags 判定一致。变化或异常返回即
拒绝，不轮询、不重试、不调用 BOOT_STATUS 或任何 release/power 命令。
即便将来得到 ready=true，工具也始终输出 `modem_start_authorized=false`。

loader 核验固定 serial、板型、预期 boot ID、已审计 TEE/LK、保留页中的
本轮 preload 记录、模块散列/vermagic，以及模块和全部上级目录的 root
所有权与不可写权限。模块还独立核验 DT 板型和完整 serial token。

调用前以 O_EXCL 创建每 boot ID 的持久 marker。加载失败或 SSH 超时也
不能自动重放。成功加载后仅读取四字结果，finally 卸载模块。测试模块
SHA256 为 `9007f857beaf6f77e2b8ca9419b728a793fe9e6eee0dd335351cf911e592f339`，
vermagic 与实机 #303 完全匹配；构建使用 #303 的独立 reflink 副本，未改
原构建目录，也没有拿 #304 模块装进 #303。

实测三次查询完成、snapshot_valid=true、brom_ready=false。15 项 AP 寄存器
读数与查询前完全相同。诊断模块已卸载，一次性 marker 保留。
由于加载了外部测试模块，内核 tainted 从 0 变为 **4096（OOT_MODULE）**，
卸载不会清除这一位；不能再报告 tainted=0。这不是 panic 或强制加载。

## 4. 供电映射：有原机日志，不再只看 Linux 名称

在用户已有 `artifacts/android-sensors-20261123/dmesg.txt` 找到本机 Android
的启动与上电记录：

```text
record_md_vosel: vrfdig=0x30
mt6315_S3_default_vosel: record vmodem=0x84, vnr=0x84, vsram_md=0x84
mt6315_S3_default_vosel: set vmodem=0x84, vnr=0x84, vsram_md=0x84
vmd1_pmic_setting_on: set vrfdig=0x30
```

结合此前已核对的 MT6853 分支、寄存器定义和实际 sysfs `of_node`：

| MD 相关轨 | 实际 provider | 当前 Linux 名称 | 本轮只读状态 |
| --- | --- | --- | --- |
| VMODEM/VNR | SPMI S3 vbuck1 | vproc_vpu | 825000 µV，enabled/on |
| MD SRAM | SPMI S3 vbuck4 | vproc_gpu | 825000 µV，enabled/on |
| VRFDIG | MT6359P buck_vpu | vpu | 700000 µV，**disabled/off** |

S3 selector `0x84 × 6250 = 825000`；MT6359P VPU 为
`400000 + 0x30 × 6250 = 700000`。这些是该机记录的启动/恢复值，不是
完整 DVFS 表或所有运行场景的固定安全电压。

当前名为 vproc_md 的 S3 vbuck3（775000 µV）不能因此充当 VMODEM；
MT6359 的 vmodem、GPU 所用 ldo_vsram_md 也不是上述两条外部 MD 轨。
本轮没有重命名供电、改变约束、开关 rail 或写电压。

VRFDIG 已 off，MD_SRCCLKENA 低八位为 0，SPM source-clock bit21 也未置位：
这些是后续 owner 必须显式补齐的已观察前提，**尚不能把其中任一项认定为
BROM 未完成的唯一根因**。应通过明确的 MD consumer 持有资源，而不是再加
全局 regulator_ignore_unused、按名字错接轨或把 VRFDIG 无条件 always-on。

## 5. 验证与下一步

新诊断 9 个 Python 用例通过，包含实际 helper 的 15 项返回/协议检查和
模块 serial parser 的 9 项完整 token 检查；另复跑平台 12、bootinfo 44、
LK reader 10 项，均通过。主机模型不代替实际供电或电气验收。

收尾同一 boot ID，systemd running、零失败服务、八核在线，WLAN SSH
正常、UDC configured；不是本轮重新验收了 ACM 往返。未播放/录制音频、
睡眠、重启或刷分区。#303/#304 Image 和既有 boot 镜像散列不变。

下一阶段按顺序完成：

1. 核对 fastboot/正常启动到 BROM 的交接路径，解释何时配置 remap/MPU、
   保留供电、源时钟与首次 ROM release。
2. 以已确定的实际 provider 接入 MD owner，补 VRFDIG 与源时钟，先有失败
   锁止及资源持有/回滚规则，再安排受控首次 BROM 启动。
3. 只有 BROM 门禁通过且所有权明确，才接入冷态 domain、CCIF、kernel
   release 和 HS1/HS2；FS/RPC、AT/SIM 与业务保持后续独立验收。
