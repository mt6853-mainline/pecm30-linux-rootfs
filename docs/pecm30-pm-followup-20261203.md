# PECM30 电源续测、USB 分层与 CPU DVFS 安全审计

## 基线与边界

继续运行 #302，boot ID `86258d15-46d3-4701-8f4a-4520dc3f0fe8`，
serial `PECM30TEST000001`，WLAN `192.0.2.159`。未重启、刷分区、
改 USB role、开 OTG 升压、写 CPU PLL/PMIC 或改 MCUPM 固件。
镜像仍是 `artifacts/boot-rootfs-pm-gpu-sram2-20261203.img`，SHA256 未变。
长期证据放在 `artifacts/pecm30-pm-closure-20261203/`。
此前[桌面验收](pecm30-pm-desktop-20261203.md)与失败记录保留。
物理按键、拔线、关机/重启及可能需要人工救回的启动对照继续跳过。

## 十分钟 deep 与显示恢复

Plasma/logind 运行，临时解除两个 sleep target 的 mask，通过已验证的
`systemd:mem` 路径请求 600 秒，USB wake 保持 enabled：

- 实际 **602 秒**，timekeeping suspended 599.470 秒，RTC 子 IRQ **7→8**。
- 本轮 entry/exit、网络检查、`RESULT: RUN EXIT 0` 与外层 cleanup 均通过。
- 同一 boot ID；累计 suspend_stats **success=11 / fail=0**。
- alarm 清空、pm_test=none、pm_debug_messages=0，两个 target 恢复 mask，
  USB/RTC wakeup 均 enabled。

原始日志：`systemd600.log`、`systemd600-cleanup.log`、`long-sleep-before.log`。
systemd 对 transient unit 的单调时间统计不包括整段 deep，不能拿该 unit
约 20 秒的运行统计否定 RTC/realtime 验证的 602 秒。

恢复后独立 GLSL 12 帧通过。另在保持锁屏的情况下做四轮 DPMS on/off，
每次核验 DRM active、12 帧硬件像素和 180 个 vblank；共 **48 帧、196608
像素**匹配，扫描约 88.85 Hz。退出恢复原 DPMS off、LockedHint=yes。
证据为 `usb-followup/dpms-test.sh` 与 `dpms-test.log`。

最初 KScreen 查询误用不存在的 Wayland socket，Qt 因无法连接 display
而 abort；当时 DPMS off 下 vblank 返回 EINVAL。失败保留在
`post600-graphics-health.log`。读取实际用户会话的 `WAYLAND_DISPLAY`
并核验 socket（本次是 `wayland-1`）后，查询与四轮测试成功；未把命令
环境错误归为桌面/内核回归。

## USB 故障范围进一步收窄

普通用户可以通过 `journalctl -b -k` 读取主机内核日志，无需获取 sudo
密码或放宽 dmesg 权限。历史日志有整台复合设备断开、地址/描述符阶段的
**EPROTO (-71)** 和 **ETIMEDOUT (-110)**，随后 ACM/ECM 一起重新注册。
所以不能将全部故障解释成串口提示符或 debug-shell HUP。

并行抓取 180 秒 host kernel、udev、按 serial 定位的 sysfs devnum 与
设备 dmesg，五次开关 ACM/读取 boot ID 均成功，devnum 保持 68。
600 秒睡眠按既有系统睡眠路径软断开/恢复，devnum 变为 69，是该轮
主动睡眠对应的预期重枚举。四轮 DPMS 和最后 ACM 往返未再改变 devnum；
DPMS 对照的主机内核日志为空，设备未见本轮 reset/pullup 变化。

主机/设备控制器均 on/active。没有自动重放不确定是否执行过的命令，
没有强切角色、解绑 UDC 或盲调 PHY。尚不能在 PHY、电缆、连接器、
主机控制器与电源完整性之间定根因，**偶发重枚举仍未解决**。
证据在 `usb-followup/`，特别是 `host-kernel-before.log`、
`host-sysfs-live.log`、`acm-probe.log` 与 `post-tests-acm.log`。
TCPM debugfs log 读取会消费缓冲区，不把后续空输出当作 Type-C 从未变化的证明。

## CPU DVFS：确认共享供电与安全门禁

核对用户本地 OPPO reference 的 `mtk_cpufreq_platform.c` 与本机
`out/android-runtime.dts`，原厂逻辑 supply 不能按 PMIC 名字猜用途：

| 消费者 | 原厂 supply | 实际 core 轨 | SRAM 轨 |
| --- | --- | --- | --- |
| CPU0..5 / A55 | proc2 / sram_proc2 | VPROC2 | VSRAM_PROC2 |
| CPU6..7 / A76 | proc1 / sram_proc1 | **VGPU11** | VSRAM_PROC1 |
| CCI | 与小核相同 | **VPROC2，共享** | **VSRAM_PROC2，共享** |

因此不能按 VGPU11 名字将它当成 GPU 电源，也不能在 CCI 仍高频时只因
小核降频就降低共享供电。GPU 的 VPROC1/VSRAM_MD 是另一对，不作交换。
原厂参数：正常 SRAM 目标 core+100 mV，最大差 250 mV，SRAM 750..1000 mV、
core 600..1000 mV；须处理边界钳位，不是全范围强制固定 100 mV 差。
ARMPLL 稳定等待 20 µs；OPP 有 CPU bin 分支，不能照抄旧 2.4 GHz 表。

新增 `scripts/pecm30-cpu-power-read.py`，先核对板型、serial、可选 boot ID，
仅以 O_RDONLY / ACCESS_READ 读取六个由原厂确认的 CON1/CKDIV1 寄存器。
无任意地址或写入选项，不接触 PLL power/bias；未知分频或未核实的共享
PLL 父时钟报告 unknown，不默认 /1。五次精确电压采样一致：

| 消费者 | 约 MHz | Core µV | SRAM µV |
| --- | --- | --- | --- |
| A55 | 1048 | 706250 | 806250 |
| A76 | 725 | 600000 | 750000 |
| CCI | 675 | 与 A55 共享 | 与 A55 共享 |

三路 mux 均选自身 PLL，CKDIV1 selector=8，即 /1；CPU0..7 online，
cpufreq policies 仍为空、cpuidle driver=none。短采样不能证明 MCUPM 已
放弃所有权，也不代表 Linux DVFS 或深 idle 验收。
原始数据为 `cpu-dvfs-audit/live-cpu-power-exact.jsonl`，原厂源码、commit
与 SHA256 同在该目录，未从他人 fork 取参数。

`cpufreq-dt-platdev.c` 增加 MT6853 blocklist，防止以后恢复旧 OPP 时被
通用 driver 接管：它只查 cpu/cpu0-supply，不识别旧 proc/sram-supply，
存在只改 PLL、不调双轨的风险。目标 object 交叉编译成功，checkpatch
0 errors / 0 warnings。新增 17 项回归加既有 87 项，共 **104 项 Python
回归**；既有 CPUHP、GPU coupler 和 USB PHY C 模型亦通过。
**该内核门禁仅在本地构建，未重打镜像或部署到 #302。**
只读诊断脚本已实际运行，不依赖新内核代码。

下一步 DVFS 要同时处理 CPU/CCI 共享最低压约束、双轨时序、MCU mux/
分频、PLL 切源与固件协作，再做受控单档验证。当前不为制造 policies
而添加未经这些约束验证的 compatible match。

后续已完成只读 MCUPM ABI 对照、默认关闭的共享双轨候选与降压失败
回退修正，113 项本地 Python 回归通过；代码尚未部署，所有权仍未证明。
详见 [CPU/CCI 本地实现](pecm30-cpu-dvfs-local-20261203.md)。

## 收尾状态

`followup-runtime.log` 确认 systemd running、系统/用户零失败服务，
KWin/Plasma/PowerDevil/PipeWire/WirePlumber active，CPU0..7、ACM/WLAN
均正常，role=device，tainted=0。重新将三个 sink 全部静音；未播放
测试音、未保存环境录音。桌面仍锁屏、DPMS off，自动睡眠保持屏蔽。
`clk_ignore_unused` 仍保留，十分钟不等于多小时或拔线功耗，整机电源
管理继续标记未完成。
