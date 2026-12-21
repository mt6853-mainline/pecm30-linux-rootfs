# PECM30：CCIF 事件服务本地候选与 LTE 剩余边界

后续[PM生命周期与原子发送审计](pecm30-md-ccif-pm-20261210.md)已经补实际PM代码，
但发现激活前必须先修复的TTY原子上下文问题；下面的33场景/106项为本阶段冻结记录，
不能当作最新候选已部署、已可睡眠或已具备激活条件。

## 当前结论

**LTE 基本驻网不是未完成项。** 已在目标 `PECM30TEST000001` 上通过真正的
LTE-only/home/attached、有效信号，再恢复全 RAT/NR；最新 stock boot 的证据见
[原厂协商与 LTE 验收](pecm30-radio-stock-profile-validation-20261210.md)。
尚未验收的是自然失网恢复、跨覆盖/小区移动性、SA/NSA、在线 MD 整机睡眠与功耗。
短信、通话、蜂窝 IP 测试仍不在本目标允许范围内。

本轮新增的是 **loader 内部持有 IRQ 的事件服务候选**，不是辅助模块按线程名
唤醒旧轮询，也不是调大 `service_poll_ms`。已完成本地实际 C 模型与 ARM64 构建，
**尚未部署，不宣称实机中断、低功耗或睡眠通过**。

## 候选实现

维护源码为 `out/pecm30-md-loader/module/pecm30-md-loader.c`，新增显式
`service_irq=1`；默认关闭，已验收的默认打包仍使用冻结 stock 二进制。
新源码与维护路径下原 f323 `.ko` 不再是同一版本，不能把后者当作此次源码的构建结果。
独立构建保存在 `out/pecm30-md-ccif-irq-20261210/module/`。

- 按原机 DT/原厂驱动，持有 AP_CCIF0 的 normal SPI194 与 exception SPI195，
  校验 sysirq 与父 GIC 的 hwirq194/226、195/227。拒绝已有映射，不借用 SPI196。
- 在任何 MD 关电/加载动作前申请两条 `NO_AUTOEN` IRQ；两条均成功才允许继续。
  handler 只检查对应通道、加锁屏蔽该 IRQ、记录事件并唤醒 worker，不在硬中断中
  处理 FS/TTY 或提前 ACK SRAM。
- worker 先快照 HS1，再 ACK 当前收到的位，随后处理 q0/q1/q4/q5；排空以实际读游标
  进展判断，不用“占用字节数没变”跳过剩余帧。超过单次处理预算仍会继续处理。
- 重新开放 IRQ 前检查 RCHNUM；若新通知已经到达但 IRQ 仍被屏蔽，直接记录待办，
  避免“检查完即睡眠”的丢唤醒。没有待办时无限期等待，不设置固定空闲轮询。
- IRQ 早于数据可见时，仅对该次活动进行最长 1 秒的重查。空通知超时计入
  `svc_irq_empty_events` 后回到等待，避免重复/空 IRQ 导致永久轮询或误报模块致命失败。
  非空 RX 队列无进展超时则记录 fault 并同步屏蔽 IRQ，不做隐式 MD reset。
- 延迟 TX doorbell 改用原子位操作和显式服务通知，清位在 kick 之前，防止并发补设
  pending 位被事后清除。TX 无进展预算为 5 秒，不将历史约 1.2 秒消费节奏误判为
  1 秒超时；以上时序预算仍需目标实机验证。
- 卸载顺序是停止 IRQ owner、同步 handler、停 worker、释放 IRQ/映射和 wakeup
  source，最后拆 TTY 和两侧 CCIF 映射；修补旧路径遗漏 MD 侧 iounmap。

同时修正两个旧 HS1 重发路径：runtime 准备失败不再发送 query，先快照后 ACK，
不再使用相同旧掩码二次 ACK，避免误清新通知。初次 runtime 准备错误也向上传播。
这不是完整基带异常状态重建或异常恢复验收。

`pecm30-md-ccif` wakeup source 只用于当前待办生命周期，**尚未配置系统睡眠
IRQ wake，也没有 freezer/平台 PM 回调**。不能因有 wakeup source 就解除睡眠屏蔽。
候选只支持当前未协商 SCP-CCISM 的 stock 控制面；不启用可选后端，不接管数据 DMA。
旧定时诊断配置与事件模式不兼容，加载前会拒绝相应开关，不能复用旧实验参数。

## 本地验证

`scripts/test-pecm30-md-ccif-irq.py` 提取候选的实际 C owner、worker、重试和停止函数，
在 ASan/UBSan 与严格编译告警下执行 33 个场景，包括：

- 节点/域缺失、两个 SPI 的已有映射、映射失败、错误子/父 hwirq、空 parent、申请失败；
  失败时仅释放本模块拥有的资源，保留外部已有映射。
- normal/exception 区分、重复屏蔽不增加 disable depth、重新开放边界新通知、停止后
  不重新开放，以及 free_irq/同步/worker/iounmap 的真实调用顺序。
- 真正运行事件 worker：空闲无定时器、先通知后发布数据、单次预算之外的包、环回绕、
  重复空通知收敛、非空队列卡死、TX deferred、5 秒预算与 jiffies 回绕。
- 无新 IRQ 时仍按期限发送 exception clearq ACK；HS1 的 snapshot→ACK→query 顺序，
  准备错误不发送 query，未支持的协商路径明确拒绝。

完整相关回归 **106 项 Python 测试通过**，包含这 33 个 C 场景、原有 7 组 C/GLib
恢复回调、真实旧 MD query 的 856→848 字节重放、29 项实际 C 关电场景等。
这些都是离线证明，不等同于真实硬件中断路由、睡眠唤醒或弱覆盖测试。

独立 ARM64 `W=1 modules` 构建成功，vermagic 与 #303 一致。

- 候选源码 SHA256：`546eb2688a01994e2478506cc2c67df5757ba406de26606f69f8c6a80a851bd0`。
- 候选模块 SHA256：`063678bde916a7341fa590ccb76f91ba9c6078646b5502c48bf3bca8b7c83c8c`。

## 线上只读复核

目标仍是 boot `dff7b216-cf4a-457a-b680-654296703fef` / #303，MM registered、
home/attached、当前 5gnr，异常 0，MD source-clock hold 0，四个睡眠 target masked。
磁盘模块仍 f323、包 manifest 仍 7514；当前模块没有 `service_irq` 参数，证明本地
候选未替换线上版本。5.0037 秒中旧服务增加 619 次循环、RCH 事件未增加，约 123.71Hz。
**这是旧版本空闲轮询的复核，不是候选已经省电的实测。**

本轮未重启设备或服务，未发起 MD/SCP reset、suspend/pm_test、短信/通话/蜂窝 IP，
未刷分区/NV、改 USB 角色或传感器所有权。只读脚本与 JSON 均持久保存在
`artifacts/pecm30-md-ccif-irq-20261210/`，不依赖 `/tmp`。

## 下一步与未完成项

1. 为事件服务补真正的 PM prepare/freezer/IRQ wake/恢复生命周期与竞态测试。
   仅增加睡眠 veto 或 freezable 标记，不算在线 MD 电源管理完成。
2. 为当前无 SCP probe 的 stock 状态准备严格部署和有序关停入口；旧固定 boot、
   强制要求 ccism_done=1 的 controller 不能重放。保留 f323 包，单次精确 serial 的
   fastboot 临时启动验收事件服务，再复核 LTE/NR，不带业务流量。
3. 先证明 IRQ 正确路由、空闲确实不轮询、FS/AT/MM 与安全回退正常，再推进有 RTC
   回退的分级 PM；不得拿旧“无在线 MD”的 deep 结果替代。

自然覆盖丢失恢复、MD 异常恢复/业务 owner 协调、SA/NSA 和跨小区仍未验收。
不得用 COPS=2 冒充自然失网，也不因基础 LTE 已通过而宣称 LTE 全场景完成。
