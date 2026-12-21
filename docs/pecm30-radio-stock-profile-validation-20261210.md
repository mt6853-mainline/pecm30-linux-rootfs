# PECM30：原厂 SCP-CCISM 协商路径的冷启动与 LTE 实机验收

## 本轮结论

目标 serial `PECM30TEST000001`，新 boot
`dff7b216-cf4a-457a-b680-654296703fef`，仍是 #303。
原厂协商修正已真实部署并通过一次自动冷启动和 LTE-only → 原全 RAT/NR 往返。
这里冷启动特指受控MD关电、SCP复位后重新初始化，不是整机断电/拔电池验证。
AP runtime feature14 现在明确 NOT_SUPPORT、零 payload，未发送 SCP SHM_INIT/
MD_STATE；两次只读采样的新 SCP 日志均为6468字节，没有原来的 length(0)/ret(-258)。

这不是“把 SCP↔MD 共享环实现好了”：本机原厂未协商该功能，正确行为是不误启。
旧强制路径中的实际写入不可见原因和可选后端本身仍未获实现/验收；不能把其
软件 MPU 表当独立硬件权限证明，也没有通过猜写 header/尺寸来消除报警。

全程没有短信、通话或蜂窝 IP 测试，未刷分区/NV，未写 USB 角色、固件指令或
ring 元数据，AP IMU 所有权保持原策略。历史数据面成功不能替代本轮数据回归。

## 原厂语义与实际旧查询重放

[前阶段原厂二进制订正](pecm30-radio-auto-recovery-stock-ccism-20261210.md)证明本机
ACK handler 是空实现，且旧运行表的唯一“非支持却带 payload”项是14。
本轮把旧 boot 的64项真实 MD query 和2048字节 AP runtime 样本输入实际候选 C
协商/序列化函数，逐字节对比：**856 → 848字节，只有不支持的 CCISM payload 被移除**。
其他条目、顺序和已有有效 payload 均未借机改变。

新模块只对协商支持项填数据，初次必选不支持能力会在映射/清写 runtime 前拒绝；
未协商的 SCP-CCISM 不发送初始化消息。配套 wrapper 明确记录未初始化 ring，
最终成功文字也不再谎称观察到了 SCP handshake。

## 原子部署和单次交接

新包只允许三个资产及其 manifest 变化：MD模块、runtime wrapper、pins.json；
CB插件、固件、IRQ接收者、MM/MUX服务和硬件策略都不变。
部署先保留包括旧运行记录的完整目录，再 renameat2 原子交换，有独立回退 timer、
提交/回退互斥、精确旧新 hash 校验；没有重启在线 MM/MUX 或替换已加载 MD。

之后才执行原有有序交接：两个 SCP IRQ 接收者 drain，停止 MM/MUX，卸载当前
传输并通过原 power-off-only 路径关 MD，核验 primary ACK/reset/isolation；
再核验 SCP reset、RTC/WDT 标记，最后仅复位一次。
主机只有一个等待器，重新读取真实 fastboot serial 后临时 boot 一次，不刷分区。

临时镜像仍是 `out/pecm30-radio-startup-20261210/boot-rootfs-radio-auto.img`，SHA256：
`fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`。

## 新 boot 的实际结果

| 项目 | 证据 |
|---|---|
| 自动硬件启动 | start服务 boot11.145秒开始、33.106秒结束；HS2、AT/ATI/CGMR通过 |
| 自动注册 | ready服务 boot34.233秒开始、52.701秒结束；NR/home/attached、有效信号 |
| 协商状态 | ccism_scp_supported=N、ccism_done=0、control_ack_seen=0、runtime_bytes=848 |
| 真实 AP runtime | feature14 mask1/version0/data_len0；64项无非支持 payload |
| SCP事务 | 没有加载SCP probe，wrapper记录 SHM_INIT_sent=false、MD_STATE_sent=false、ring_initialized=false |
| SCP日志 | 首次与模式往返后有效ring均6468字节，无length(0)/ret(-258)，没有推进消费者游标 |
| LTE回归 | 真实LTE-only、home/attached及有效信号通过，再恢复原全RAT/NR；无数据bearer |
| 基本回归 | WLAN SSH、USB ACM configured、IIO枚举和iio-sensor-proxy active，AP IMU策略与logger/sensor IRQ正常 |

启动、注册、BROM原记录在只读验收前后 SHA 不变；同一 boot 内模式测试没有
重新初始化 MD/SCP。新日志仍有原固件对其他传感器的探测失败，未把“无此环错误”
扩大为“SCP所有功能无错误”。IIO枚举也不是本轮人工姿态/物理传感器全验收。

四个NV挂载均 ro/norecovery；当前普通MM、MUX、ready active，异常0、bearer空，
默认路由WLAN。模式回退timer已停止，没有留下debug模式或临时自动睡眠。

## 固化维护基线

以下描述stock验收时的固化状态。后续[CCIF事件候选](pecm30-md-ccif-irq-20261210.md)
已修改维护源码，但未替换维护目录原f323二进制、冻结stock包或线上版本；新候选在
独立out目录构建。不要把修改后的源码与旧`.ko`误认成同一构建，也不要覆盖本轮证据。

维护源码 `out/pecm30-md-loader/module/pecm30-md-loader.c` 和
`scripts/pecm30-md-runtime-test` 已同步实测版本；维护路径的 `.ko` 是已实测二进制
的原样拷贝，不混用未来重编产生的新 hash。

`scripts/build-pecm30-radio-startup.py` 默认使用本轮冻结的stock资产和CB插件，
不再把旧模块与新wrapper混搭，也不默认倒退到905插件。stock路径明确拒绝
`--capture-ccism`，旧试验可复现资料保持原样封存。
默认产物为 `out/pecm30-radio-stock-profile-20261210/release/`；再次构建应指定
新的 `--output`，不能覆盖已验收产物。release与实际部署包的bundle manifest SHA相同。

关键SHA256：

- MD模块：`f323133ad5ad2598e1194fc5f44e29e22226e209dcc1af95f9bae299fa264d73`。
- runtime wrapper：`c28d984092340b7e32b4ffc66e545aafc53c84894e37951853b2c11c7904e8ef`。
- MM插件：`cb975b042ac7969737e208dafde54b34f142eaddf8e198e39b0e1a3cafe45949`。
- 完整manifest：`7514af5ac24d5aa73bed8551a5ca11a3fa084b7c7b2e121f399f329476825c37`。

## 在线基带 PM 的新基线，尚非睡眠通过

只读5秒采样：service_poll_ms=2，service循环增加625次，约124.93次/秒，
而CCIF接收事件仅增加2次，MD source-clock hold为0。**这是轮询开销，不是待机功耗测量。**
不能因MD未持有source-clock就直接尝试整机deep。

本机原厂DT的AP CCIF0为0x10209000，normal IRQ为SPI194，第二个IRQ为SPI195；
GIC hwirq分别为226/227，均level-high。SPI195不等于另一个硬件AP_CCIF1的SPI196。
原厂驱动在注册CCIF IRQ0后配置wake；当前主线仍无对应IRQ/wake服务与freezer/PM
生命周期，sleep等四个target继续masked。本轮未运行任何suspend/pm_test。

第一份PM只读采样在is-enabled返回“masked/exit1”时被误拒，未动硬件；已修复该
观察器并新增3项离线测试，原错误文件/日志保留。有效结果以pm-baseline-v2为准。

下一步优先把CCIF轮询改为有正确ACK/排空/丢唤醒保护的事件驱动，再补freezer和
在线MD PM验收。自然失网恢复、带数据owner协调、SA/NSA与跨覆盖仍未完成。
完整目标保持active，不拿旧无在线MD深睡或本轮stock启动替代这些目标。

## 证据与验证

`artifacts/pecm30-radio-stock-profile-20261210/` 保存严格部署包、旧包备份、单次交接/
临时启动、新boot启动与注册、模式往返、两份原始runtime/logger快照及PM基线。
104项聚焦Python回归通过，包含7组实际C/GLib场景、64项wire/256变体及真实查询
重放，以及29项实际C关电场景和CCIF/FS协议检查。已验收模块仍为前阶段ARM64 W=1
构建的原二进制，没有用未来重编产物替换。
所有持久资料均在工作区及设备/var/lib，不依赖/tmp。
