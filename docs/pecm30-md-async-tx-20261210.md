# PECM30：原子安全异步 TTY、真实 CCIF IRQ 与 LTE 回归

## 当前结论

本轮不止构建：已对精确序列号 `PECM30TEST000001` 完成一次有序交接及 fastboot
临时启动。当前 boot 为 `3c8a063c-4e88-4127-b4d5-886813917efe`，内核仍为 #303，
新模块经 systemd 自动启动 HS2/AT/MUX/MM，随后 LTE-only → 全 RAT/NR 往返通过。

旧 PM 候选的原子发送缺口已修复；旧 f789 候选本身仍不可用，不靠修改 ready 标志放行。
在线 MD 整机睡眠、物理 CCIF 唤醒及电池待机功耗仍未验收，四个 sleep target 保持 masked。
本轮没有短信、通话或蜂窝 IP 测试，历史限量 IPv4 成功不作为当前数据面回归。

后续已实际尝试 RTC 保护的 devices 调试，但被 prepare 安全拒绝；q6 未消费的两条
IMS 消息是已取证的确定阻塞。未进入真实睡眠，当前模块不变；q6 修正只在本地通过
构建/回归。详见[后续 PM 拒绝取证](pecm30-radio-pm-test-20261210.md)。

## 原子发送修复

`n_gsm` 持 `tx_lock` 调用底层 TTY `.write`，因此事件模式生产端改为只在短共享
spinlock 内向预分配的 64 KiB record kfifo 复制完整帧，并通知 worker/保活；不进行
mutex、动态分配、MMIO 或等待。单帧上限 4096 字节，空间不足时整帧拒绝。

真正的 CCIF ring 发送仍由唯一服务 worker 在进程上下文完成，每批最多八条；仅完整
发送成功才出队。EAGAIN/ENOMEM 保留队列并有五秒重试上限，close/stop 与发送串行，
取消字节显式计数。重开 TTY 后用 generation 区分旧超时，队列也纳入 PM idle 门禁。
legacy 路径不因此获得 PM 支持。

## 构建与实际 C 回归

- ARM64 `W=1` 模块构建通过，vermagic 与 #303 一致，最新日志 `build-v2.log`。
- 72 个实际提取 C 的 IRQ/worker/PM/原子发送场景通过，使用 ASan/UBSan；包括持消费端
  mutex 时的原子生产、完整帧拒绝、record/cursor wrap、重试保留、并发排队、close/reopen、
  PM 中止/恢复和停止。原子模拟上下文拒绝睡眠或 MMIO，未用 GFP_ATOMIC 掩盖旧锁。
- 最终 118 项 Python 回归（20 suites）通过，另有 4 项有序交接测试；原子部署/回滚测试
  使用真实文件交换，并覆盖交换后故障，不仅检查源码字符串。

维护源码在 `out/pecm30-md-loader/module/pecm30-md-loader.c`，现已继续推进到未部署的
q6 修正。该目录旧 `.ko` 为历史 f323，不得与源码混淆；本轮已部署的 async-TTY 源码
及模块仍完整保留在 `out/pecm30-md-async-tx-20261210/module/`。

## 部署与一次性交接

新包仅更换模块、wrapper、pins 和明确的候选元数据；固件、MM 插件及已安装服务不变。
预检核实当前 stock 协商、无数据 owner/NV 写入，再进行原子交换和回退准备。

交接只绑定旧 dff7b216 boot：停 MM/MUX、排空 SCP sensor/logger IRQ receiver、卸载 MD
服务，再用已验证旧模块执行 power-off/isolation，最后 SCP reset、RTC marker 和一次
已验证的 WDT fastboot reset。没有裸 MD reset 或复用旧的 probe-required 控制器。
fastboot 只对精确序列号临时启动，未刷分区。交接和临时启动脚本均已消费，不可重放。

当前 live bundle：`/var/lib/pecm30-radio-startup/`。

| 项目 | SHA256 |
| --- | --- |
| 模块 | `66ae8352947e684673dc7f645d344b35506326578551f2cfc306332d8b7ee5ab` |
| wrapper | `bf0c3f62938e2faca168f762312c5ef1ad028966639c86251af00a4d0d9e6958` |
| bundle manifest | `71be2f0a7c08efcc0c886ffc9111135b555eea8f411050da4dc88bb9812d62ee` |
| pins | `11d60206f6431f5ac6dde7090ae73e084dbcd22ce3bd220badba0a02e1ce0b1d` |
| MM 插件 | `cb975b042ac7969737e208dafde54b34f142eaddf8e198e39b0e1a3cafe45949` |

原完整 stock 回退包位于设备
`/var/lib/pecm30-md-async-tx-20261210/staging/async-tx-dff7b216-cf4a-457a-b680-654296703fef/previous-bundle/`。
部署已接受，旧 rollback timer 已停止；不要再次运行只接受旧 stock 基线的 updater。

## 实机证据

- `pecm30-radio-start/ready` 均 active/exited、退出成功；MM PID2989、MUX PID2947，
  `NRestarts=0`。自动启动和 BROM 原始记录保持不变，不是 SSH 手工补启动。
- Linux IRQ223/224 对应 sysirq194/195；正常 IRQ 真实递增数千次，exception IRQ0。
  `service_irq=Y`、`svc_irq_active=Y`、IRQ/TTY fault0、MD exception0、source hold0，
  原生异步 TTY 发送已超过 11 KiB，待发队列与取消字节均0。
- 5.005 秒独立空闲窗口中 `svc_loops=6303→6303`，IRQ事件及发送字节不变，约0循环/秒。
  消除了旧约125循环/秒轮询，但不是电池耗电测量，也不代表深睡已通过。
- 标准 MM API 的 LTE-only/home/attached/有效信号验收成功，恢复完整原 all-RAT 集合后
  再次 NR/home/attached；测试服务耗时57.704秒，恢复 timer 已停。未抢占 `gsmtty3/59`。
- 往返后实际 AP runtime 为848字节；feature14 NOT_SUPPORT/data_len0。6468字节新有效
  SCP logger 中没有 `length(0)`/`ret(-258)`。没有向未协商的可选 SCP↔MD 后端发 IPC，
  也没有假填环元数据；这不等于该可选后端已实现或旧强制路径的物理根因已确定。

资料在 `artifacts/pecm30-md-async-tx-20261210/`，包括构建/回归、原子准备、交接、临时
启动、空闲窗口、LTE 和只读 runtime 日志。`device-evidence-before-pm.tar.gz` 保存设备
交接/模式/内存原始证据及当前 boot 的 startup/BROM/runtime 原记录；设备 journal、
dmesg、IRQ/wakeup/PM 参数另存。含 SIM/设备标识的私有原始证据不得公开分发。

## 剩余目标与下一项

1. devices 已被 q6 pending 门禁安全拒绝；先按后续文档部署并验证 q6 白名单修正，
   不重放旧失败测试。继续采用 RTC 保护，并读回实际测试级别，不能误入真实睡眠。
2. 逐级验证 PM 回调、freezer、IRQ wake 清理和 MM/WLAN/ACM 恢复，再考虑真实睡眠。
   GIC/sysirq 的 IRQCHIP_SKIP_SET_WAKE 意味着 wake API 成功不证明 SPM 物理路由。
3. 自然失网/跨小区、异常恢复与数据 owner 协调、在线 MD 待机耗电、SA/NSA 仍未验收。
   不用 COPS=2 冒充自然失网；MD WDT SPI78 的专门异常路径也未闭环。
4. 保持 `freeze_filesystems=0`，不擅自启用未验证的 MD FS 冻结协调，不解除自动睡眠
   mask，不写 NV/USB role/固件指令，不改变 AP IMU 所有权。
