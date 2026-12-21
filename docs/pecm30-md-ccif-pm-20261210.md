# PECM30：在线 MD 的 PM 生命周期候选与原子发送缺口

> 历史候选记录：本文的 f789 模块仍不可激活，但其原子发送缺口已在后续新模块中修复。
> 新的 66ae8352 模块已经临时启动，真实 CCIF IRQ、原生 MM、LTE/NR 往返和空闲无轮询
> 均通过。当前状态见[后续实机验收](pecm30-md-async-tx-20261210.md)；不能把本文的
> dff7b216/f323 运行快照或“未部署”当成最新状态。在线 MD 整机 PM 尚未验收。

## 结论与边界

LTE 基础驻网、信号、LTE→全 RAT/NR 已实测通过，原厂未协商 SCP-CCISM 的误启路径
也已有冷启动验收。本轮继续完整目标，不重复短信、通话或蜂窝 IP 测试。

在前一版 CCIF 事件服务上，已补实际设备 PM 回调、freezer、IRQ wake 事务和失败回退，
**目前仅离线验证，未在设备加载，更未测试在线 MD 整机睡眠或宣称省电**。

审计又发现一个必须优先修复的缺口：`n_gsm` 在自旋锁内调用底层 TTY `.write`，
旧 loader 的 `.write` 则会进入 mutex/GFP_KERNEL/等待环空间。PM 新增并发后不能继续
依赖旧路径“通常不发生阻塞”。**必须先改成原子上下文安全的异步 TTY TX，再激活候选**；
当前包明确记录 `tty_atomic_tx_ready=false`、预检返回 `activation_allowed=false`。
这不是外部阻塞，也不是将目标降为“编译通过”；完整目标保持 active，下一项仍可本地推进。

## 本轮实现

- `pecm30-modem` 平台设备接入 prepare/complete、suspend/resume、noirq 回调，并注册/
  注销设备 wakeup；未支持的 legacy 轮询模式及 hibernate 明确拒绝，不冒称可以休眠。
- 事件 worker 设置 freezable，使用 freezer-aware 等待与 stop helper。prepare 在用户态与
  内核线程冻结之后检查真实 `TASK_FROZEN` 状态，及 worker idle、HS2、异常、时钟 hold、
  待办、两个 IRQ owner 和已处理队列 RX/TX 游标。未知队列有待收数据同样拒绝进入。
- 用户态发送与 PM prepare 共享 TX mutex，开始 PM 后阻止新发送；暂停时 TTY 写空间
  变为零，临时背压返回 `-ENOSPC` 并请求 write-wakeup，complete 解除状态后通知 ldisc。
  同时覆盖 complete 先发生、writer 后设置唤醒标志的竞态。**这些背压修正没有解决
  `.write` 自身可能睡眠的原子上下文问题，不可据此越过激活门禁。**
- normal/exception 两条 IRQ 的 wake 设置为成对事务；第二条失败或设置过程中有新
  事件时回滚，保留 disable 失败记录并在 complete 重试，不把残留 wake 引用当成功。
- noirq 仅检查软件状态及通用 irqchip pending API，不读可能已经停钟的 CCIF/共享
  内存。PM 期间 hard IRQ 也只屏蔽、记录事件和保活，不访问 CCIF MMIO。
- complete 在 worker 解冻前记入待办，确保 RTC 唤醒或 PM 中止后也会重新检查硬件；
  两侧 IRQ 保持由原 owner 管理，不手工改 USB、复位 MD 或重写共享环。
- 卸载先与 PM mutex 串行停止 IRQ owner，释放 mutex 后等待 worker，再串行释放 wake/
  IRQ 资源，最后拆 TTY 和映射。避免持 TX mutex 等待 worker，也防止 PM 在释放中重开 IRQ。

新增只读 PM 状态和计数，但这些计数表示回调执行，**不等于真实进入 deep**。

## 新发现：原子上下文发送必须重构

实际本地内核调用链是：

`linux/drivers/tty/n_gsm.c` 的 `gsmld_write_task()` 在约3554行持有
`gsm->tx_lock`；经 `gsm_data_kick()`、`gsm_send_packet()` 到 `gsmld_output()`
约3521行，直接调用 `tty->ops->write()`，没有先释放该锁。

维护 loader 的 `at_tty_write()` 仍调用 `at_send()`，后者获取 `at_tx_lock`，
`at_send_packet()` 使用 `kzalloc(GFP_KERNEL)`，环满时还会 `usleep_range()`。
这不是仅靠 `write_room=0` 或把返回值改为 `-ENOSPC` 就能消除的根因。

下一项应让事件模式的 TTY write 仅在短 spinlock 内复制到有界预分配 FIFO，记入事件
并返回；真正的 ring/MMIO 发送由现有服务 worker 在进程上下文完成。需要完整的
队列空间/整帧背压、并发排队、worker 出队失败重试、freezer/停止排空和 write-wakeup
协议，并将待发送队列纳入 PM idle 门禁。不能用 GFP_ATOMIC 掩盖仍存在的 mutex/睡眠。

当前64个 C 场景覆盖 PM 状态机与背压，却未证明上述调用上下文安全；审计结果明确
否定当前候选具备激活条件。后续测试必须模拟原子 producer 并拒绝其中任何可睡眠调用。

## 验证、构建与失败记录

- 相关 **112 项 Python 回归通过**，包括64个实际提取 C 的 IRQ/worker/PM 场景。
  覆盖部分 wake 设置回滚、pending 中止、冻结期 IRQ 无 MMIO、恢复重查、卸载交错、
  TTY 背压/唤醒先后竞态；另用真实 encoder 检查 PM 拒绝时 ring 字节、指针及 doorbell
  不变。包测试执行了 wrapper 中的真实 Python 状态验证器，拒绝无 IRQ、重复映射、
  PM 活动及 wakeup disabled 等状态。离线测试不等同于实际中断/睡眠验收。
- ARM64 `W=1 modules` 成功，vermagic 与 #303 一致；最终构建是 `build-v4.log`。
- 首版调用内核未导出的 `frozen()` 导致 modpost 失败；改为读取本内核同一实现使用的
  `TASK_FROZEN` 状态后成功，没有加入符号地址猜测或修改内核导出表。
- 原 encoder 测试缺少新 PM 状态依赖曾失败；已补模型和真实 wire 拒绝检查。失败日志
  保留，没有把失败轮算作通过，最终结果以 `final-regression.log` 为准。

最终本地模块/资料版本（不可激活）：

- 源码：`b8c9c77d3b1624e24617cbee94fdded1ed3425571e6c9904166464dfbaba4fbf`。
- 模块：`f7892b11816af24707891908d456c2bffe0aefde49524d0191ffb3baab33d428`。
- wrapper：`ca51edc76fc5f67099a178a6f61e4312465d535974be970e986e3d08ea33f2b0`。
- staging-v3 manifest：`e3ac7b4cafeda591de9a7ae69b518216552ef9529f7a966463250a20dca157e4`。

## 设备准备没有更换线上版本

主机与设备的 `.../pecm30-md-ccif-pm-20261210/staging-v3/` 保存候选完整资料；
候选仅改变 MD 模块、wrapper、pins 三项资产及显式试验元数据，固件、CB插件和所有
已安装服务不变。早期 staging/staging-v2 只作历史证据，不能用于启动。

`device-preflight-v3.json` 证明精确目标和 boot、完整包 hash/vermagic、stock 协商状态、
四个 NV 只读/norecovery、无 bearer/数据 owner、睡眠屏蔽和 `freeze_filesystems=0`。
但它明确返回 **未激活、禁止激活、未请求睡眠**，不是部署或运行成功。

运行中仍是 `dff7b216-cf4a-457a-b680-654296703fef` / #303 / f323，包manifest7514，
MM/MUX PID2704/2667，registered/home/attached/5gnr，异常0、MD source-clock hold0。
新只读5秒采样仍约125.11循环/秒；这是旧轮询版本，不是新候选的功耗改善。
USB serial仍是 `PECM30TEST000001`，ACM在，WLAN SSH可用。

本轮只上传资料与只读检查，未交换运行包、insmod/rmmod、重启服务、MD/SCP reset、
suspend/pm_test、刷分区/NV、切 USB 角色或做短信/通话/蜂窝 IP 测试。

## 后续顺序与完整剩余目标

1. **先完成异步 TTY TX 和原子上下文测试**；不可先加载当前候选或仅改 ready 标志。
2. 再按新 hash 构建独立包，完成严格原子回退及当前 stock 状态的有序关停 controller。
   旧 controller 强制要求已不存在的 SCP probe/done1，不能直接重放。
3. 排空 SCP IRQ receiver、停 MM/MUX、MD 有序关电/isolation、SCP reset 后，仅对精确
   serial 做一次 fastboot 临时启动，先验真正 IRQ/AT/MM/空闲无轮询，再回归 LTE/NR。
4. 最后才做有 RTC 回退的分级 PM。GIC/sysirq 的 `IRQCHIP_SKIP_SET_WAKE` 意味着 wake
   API 成功不证明 SPM 物理唤醒路由，仍需实机验证；MD WDT SPI78 的异常路径也未闭环。

在线 MD 整机睡眠/唤醒/待机耗电、自然失网恢复、异常恢复与数据 owner 协调、跨小区及
SA/NSA 仍未验收；`freeze_filesystems=1` 的 MD FS 协调也未验证，不擅自启用。
