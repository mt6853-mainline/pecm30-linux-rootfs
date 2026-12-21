# PECM30 CPU 关核供电握手与睡眠续测（2026-12-03）

后续 #302 已推进到桌面/systemd 睡眠，并发现 VSRAM_MD 实际供给 GPU SRAM，
不能因本文 #300 文本模式仍在线就认定其可清理。现已补齐消费者和耦合，
详见[桌面电源管理与无人值守验收](pecm30-pm-desktop-20261203.md)。
本文件保留 #300 当时的测试范围与历史证据。

本轮继续使用固定 serial `PECM30TEST000001`。所有镜像仅临时启动，
没有刷写 boot/recovery、GPT、TEE、MCUPM 或其他分区，没有改变 USB 角色
或开启 OTG 升压；Android userdata 64 GiB 不变。长期证据保存在
`artifacts/pecm30-power-cpuhp-20261203/`。

## 1. 根因不再笼统归为 CPU_OFF

在 #299 上把调用线程固定在 CPU0，单独下线 CPU7：

```text
1190.582440  PECM30-CPUHP CPU7_OFF_BEGIN
1190.628270  psci: CPU7 killed (polled 0 ms)
             sysfs 返回，online=0-6
1192.638200  PECM30-CPUHP CPU7_ON_BEGIN
1196.730622  ufshcd-mtk: uic cmd 0x2 ... completion timeout
```

PSCI 的逻辑下线和 AFFINITY_INFO 查询均已完成；重新上线后失联，随后
出现 UFS 超时。因此此前“所有 CPU_OFF 都挂死”的历史判断过宽。
UFS 报错是该场景的伴随现象，未因此盲改 UFS 电压或复位配置。

核对用户本地 OPPO 源码 `0322de2fc`：

- `drivers/misc/mediatek/base/power/cpuhotplug/mtk_cpuhp_core.c` 在
  `CPUHP_BP_PREPARE_DYN` 的 teardown 调用平台关核回调。
- `mtk_cpuhp_platform.c` 不只依靠 PSCI：还要调用 `poweroff_cpu(cpu)`。
- `drivers/misc/mediatek/include/mt-plat/mtk_secure_api.h` 定义 ARM64
  `MTK_SIP_POWER_DOWN_CORE = 0xc2000212`，参数是平面 CPU 编号 0..7。
- MT6853 的 `is_multi_cluster()` 明确返回 0，不执行额外的关簇 SMC。

## 2. 与正在使用的安全固件交叉确认

只读计算设备 `/dev/disk/by-partlabel/tee1` 与本地 `backups/tee1.img`
的 SHA256，完全一致：

`f6da588790ea343b2cd9bdfe3f757be1f7e33d67576b44e422ab24d53b2c286d`

IDA Assist 本轮未连接到运行端，改用本地 Capstone 对同一份自有备份只读
反汇编。下列均为该文件的偏移，不是直接写入的 MMIO 地址：

- `0xe520..0xe52c` 比较 `0xc2000212` 并跳转到 `0xea2c`。
- `0xea2c..0xea34` 将第一个参数作为 CPU，第二个参数设为 0，调用
  `0xf8a4`。
- `0xf8a4` 检查 CPU <= 7；模式 0 调用 `0x121f0`，模式 1 走上电函数。
- `0x121f0` 发起 SPMC core-off，并循环检查完成状态后才返回。

这确认了旧版固件要求的“PSCI 逻辑下线 → 厂商物理关核完成”两步流程。
没有通过猜测 SMC 编号试探，也没有修改 TEE/MCUPM 固件。

## 3. 修正与实际对照

新增 `linux/drivers/soc/mediatek/mt6853-cpuhp.c`：

- 限定 `mediatek,mt6853`，不在其他 SoC 注册。
- 使用 `cpuhp_setup_state_nocalls(CPUHP_BP_PREPARE_DYN, ..., NULL, teardown)`；
  初始化不会对在线 CPU 执行关核操作。
- 仅在 CPU 已离线且编号 < 8 时调用已核对的 core-off SMC，检查返回值。
- 不调用关簇 SMC，不直接操作 PMIC/电压/USB，不替换 PSCI CPU_ON。
- module 退出使用 remove_state_nocalls，不额外改变 CPU 状态。

先在 #299 热加载同源模块，不重启、不改其他参数：

- CPU7 再次下线：PSCI killed 后出现 `core-off handshake completed`。
- CPU7 再次上线：正常出现 `Booted secondary processor`，online 回到 0-7。
- 随后两轮完整测试：7→1 全部下线，只剩 CPU0，再 1→7 全部恢复，均通过。
  systemd running、ACM configured，未出现前次 UFS 超时。

之后将该驱动正式接入 MediaTek Kconfig/Makefile，构建为内置 #300。
配置与 #299 仅增加 `CONFIG_MTK_MT6853_CPUHP=y`；DTB、ramdisk、cmdline
保持相同。临时启动 #300 后已在启动早期注册，不依赖上次加载的模块。

## 4. 当前基线与分级实测

- 镜像：`artifacts/boot-rootfs-power-cpuhp-20261203.img`。
- 镜像 SHA256：`f65a1134ff40471cc44cd357f70f287c5e7b9588aceca6e7f7340fac5c1bf011`。
- kernel SHA256：`7f9e996d1edeeb1baa2c4c3ae549d2e3db5d56bbe8885f980f0123fbe2d7eafa`。
- 内核 #300，boot ID：`88e56799-bab2-42d5-bfa2-ec18d8d289f3`。
- WLAN `192.0.2.159` / `02:00:00:00:00:01`，按主机密钥、serial、MAC
  和当前 boot ID 核验；ACM 同样按 serial 选择。
- 不含 `regulator_ignore_unused`，VRF12 保持声明仍在；保留
  `clk_ignore_unused`，没有声称所有 LK 依赖或功耗优化已完成。

| 项目 | #300 实测 |
| --- | --- |
| 启动跨过电源清理 | 121 秒时 running、ACM configured、WLAN SSH 正常 |
| 供电 preflight | 通过，VCN33=3.3/2.8 V、IMU 两路归属 VIO18 |
| RTC 不睡眠闹钟 | 通过，子 IRQ 0→1、闹钟清除 |
| pm_test devices/platform/processors/core | 全部到达测试点并返回，清理退出码均为 0 |
| freeze / s2idle | 通过，20 秒请求实际 21 秒，RTC 子 IRQ 1→2，网络恢复 |
| mem / deep | 连续三轮通过；每轮请求 25 秒、实际 26 秒，RTC 子 IRQ 依次 2→3→4→5，CPU0..7、ACM、WLAN 均恢复 |

三个 deep 周期都在同一 boot ID 下完成，均有本轮匹配的 suspend entry/exit、
RTC 子 IRQ 增加、闹钟清除以及 `RESULT: RUN EXIT 0`，不是重启后网络恢复。
USB 仍连接，测试没有解绑 UDC；deep 测试临时关闭 USB system wake，
清理后恢复原状态，WoWLAN 原本 disabled 且未改写。
证据分别为 `kernel300-mem.log`、`kernel300-mem-repeat1.log`、
`kernel300-mem-repeat2.log`。暂未量测功耗、长时休眠或桌面锁屏唤醒。

最终同一 boot ID 下 uptime 1668 秒，systemd running、零失败服务，
CPU0..7 在线，kernel tainted=0；suspend_stats 为 success=8、fail=0。
`pm_test` 已恢复 none、pm_debug_messages=0、RTC 闹钟为空，USB/RTC wakeup
恢复 enabled，按 serial 选择的 ACM 与已核验 WLAN SSH 均再次完成命令往返。
电池 Full、26.6°C。自动睡眠策略没有改动，仍保持文本诊断基线；
没有因为硬件测试通过就擅自启用桌面自动睡眠。
最终事实另存 `artifacts/pecm30-power-cpuhp-20261203/live-state.json`，
不改写先前 #299 的历史状态文件。

## 5. 测试工具修正

- 主机等待为 pm_test 留出 60 秒恢复窗口；真实睡眠按请求时长再留 60 秒，
  避免正常 WLAN 重关联期间三次 SSH 失败就误报设备死亡。超时和本轮
  entry/exit、RTC IRQ、清理结果的门槛保持不变。
- 修正 WoWLAN 查询：`iw` 接口是 `phy <wiphy> wowlan show`，不能写成
  `dev wlan0 wowlan show`。先从 netdev 的 `phy80211` 链接解析 wiphy，
  缺失即停止；本机 wlan0/wlan1 均对应 phy0，实际查询均为 disabled。
- 首次 deep 预检查因旧 `iw` 语法失败，尚未进入睡眠；不是设备 deep
  失败证据。修正只读查询后才重新发起实际测试，没有暗中禁用 WoWLAN。
- 默认 ACM 启动预检改为已通过全部 pm_test 的 #300，不自动执行真实睡眠。

本地验证：睡眠 40、USB 32、rootfs 6，共 78 项 Python 回归；另有直接提取
真实 C 函数的 core-off 模型，覆盖 SoC 门禁、无调用注册、在线/越界拒绝、
参数 ABI、固件失败与退出。模型不能代替物理关核，实机对照见上。
checkpatch 为 0 errors、1 项缺少 SPDX 头的 warning；本轮未擅自添加许可头。

旧 #299 供电清理问题及当时的失败状态保留在
[上一阶段记录](pecm30-power-sleep-live-20261203.md)，不覆盖历史证据。
