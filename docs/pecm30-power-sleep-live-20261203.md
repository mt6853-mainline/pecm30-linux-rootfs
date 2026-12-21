# PECM30 供电与睡眠：实机续测（2026-12-03）

后续已定位并补齐原厂 core-off 供电握手，#300 的四级 pm_test、s2idle
及连续三轮 RTC deep 唤醒均通过。最新结果见
[CPU 关核供电与睡眠续测](pecm30-power-cpuhp-20261203.md)；
本篇保留 #299 阶段的真实状态，不将当时未通过的测试改写成成功。

目标序列号 `PECM30TEST000001`。用户授权测试后，从 Android ADB 核对身份，
进入 bootloader fastboot；本轮所有 Linux 镜像均仅用 `fastboot boot`。
没有刷写分区、重装 rootfs、改变 USB 角色或开启 OTG 升压。
Android userdata 64 GiB 与受保护分区保持不变。

## 1. 定位 VRF12 清理导致失联

| 对照 | 实测结果 |
| --- | --- |
| #297，保留全局 regulator 参数 | 120 秒后 running，零失败服务，ACM configured，WLAN SSH 可用 |
| #297，仅去掉 regulator 参数 | 6.54 秒时 ACM 正常，随后无响应，SSH 不可达；用户观察到黑屏 |
| #297，相同失败镜像实时抓日志 | 6.40 秒开始采集，日志最后到 26.99 秒，未采到 panic 或具体清理项 |
| #297，仅额外保留 VPU | 同样失联，不能把问题归因为 VPU |
| #298，逐项清理诊断 | VPU、VAUD18 关闭后仍继续运行；最后一条为 36.146734 秒的 `vrf12: disabling`，随后无响应 |
| #299，仅显式保留 VRF12 | 33.77 秒关闭 VPU、VAUD18、VSRAM_MD 后仍运行；120.43 秒供电预检通过，164.52 秒 WLAN SSH 核验通过 |

#298 只为诊断，在 regulator 清理项入口加 100 ms、关闭前加 200 ms，
让主机来得及收走日志。该临时修改已经撤回，`drivers/regulator/core.c`
无最终差异；补丁、构建日志和诊断 Image 单独存档，#299 不包含这些延时。

最终板级修正是在 `&mt6359_vrf12_ldo_reg` 声明 `regulator-always-on`。
实测 VRF12 为 enabled、use=1、1.2 V。不再用全局
`regulator_ignore_unused` 遮蔽所有无引用电源；VPU/VAUD18/VSRAM_MD
确实由清理路径关闭。打包器同时拒绝缺少 VRF12 保持声明的旧 DTB，
新增删除该属性的反向回归。

这是板级必需电源的明确保持，不是宣称 VRF12 的完整下游电气归属已经查明，
也不是全板 LK 依赖已消除。`clk_ignore_unused` 和其他既有关键轨保持声明
仍在，CONNSYS 睡眠时的域保持也尚未重新验收。

## 2. 当前启动基线

- 内核：`7.3.0-00055-g3eb8974ab7f6-dirty #299`。
- 镜像：`artifacts/boot-rootfs-power-vrf12-20261203.img`。
- 镜像 SHA256：`37b28b2f3fd99e1f5a9230dd57567143e316bfb1517ce516405b100da2ed49a8`。
- kernel SHA256：`28c15b10310261c89cdc3ecc9eeeb5b1f91009bda4fcc62d3201a1d11518f410`。
- 源 DTB SHA256：`d0ef743c9f809ac4f5d61f9051bd81bbab550f44c92032453eadc9fe1bc13520`。
- 首轮供电/RTC/devices boot ID：`802d515e-d9ab-4693-80b6-7b5d717de890`。
- processors 失联后手动回 fastboot，再临时恢复同一 #299；当前 boot ID：
  `b18051b1-e7ac-4e16-9914-a33efe4cd92e`，该轮 platform 测试已通过。
- ACM 按固定 USB serial 选择；UDC configured，未强写角色。
- WLAN `02:00:00:00:00:01` / `192.0.2.159`；SSH 同时核对既有主机密钥、
  boot ID、cmdline serial 和 MAC，不单凭旧 IP 连接。
- 文本 multi-user 模式，尚未重验 Plasma；没有自动睡眠配置。

收尾在同一恢复 boot ID 下复查到 312 秒：systemd running、零失败服务，
CPU 0..7 在线，`pm_test=[none]`、pm_debug_messages=0、RTC 闹钟为空；
WLAN SSH 与按 serial 选择的 ACM 均实际完成命令往返。IMU Z 原始读数
为 -16197，电池温度 26.2°C；这仅是存活采样，不代替姿态或功耗验收。
机器保持该已验证文本基线，不再自动重跑失败阶段。

供电 preflight 的 POWER PASS 仅覆盖 IMU 两路供电归属 VIO18、VCN33 的
设压/约束及没有全局 regulator 保留参数。`DEEP PASS` 在这个阶段仅表示
`mem` 与 `[deep]` 接口可用，**不是 deep suspend/resume 已通过**。

## 3. 分级测试

- RTC 不睡眠自检：**通过**。8 秒闹钟自动清除，`mt6397-rtc` 子 IRQ
  从 0 增至 1，清理后 `RESULT: RUN EXIT 0`。
- pm_test devices：**通过**。测试等待点到达并返回，耗时 6 秒，ACM
  重新枚举、WLAN 网关可达，清理退出码为 0。
- pm_test processors：**未通过/失联**。日志保留到 arming mem，没有最终
  通过或清理标记；ACM、WLAN 失联，需要用户按键回 fastboot。没有继续 core。
- 为区分设备 late/noirq 与 CPU 热拔插，脚本和主机分级序列新增 platform。
  恢复 #299 后实测 platform **通过**：late/noirq suspend/resume 均完成，
  到达 5 秒等待点，总耗时 7 秒，网络恢复，清理退出码为 0。
- core、freeze 与真实 mem：**未执行**。不跳过失败门槛，也不把日志中的
  `PM: suspend entry (deep)` 当成已经进入 firmware deep；pm_test 也会打印它。

内核 `suspend_enter()` 在 TEST_PLATFORM 处返回，然后才执行
`pm_sleep_disable_secondary_cpus()`；TEST_CPUS 返回后又需恢复 CPU。
因此当前差异将问题缩小到 **CPU 下线/重新上线路径**，尚不能仅凭失联
区分具体是哪次 PSCI 调用或哪个 CPU。与历史 reboot/kexec 的 CPU_OFF
问题方向一致，但没有据此新增未经验证的固件调用。

本地对照了 OPPO `0322de2fc` 的 `arch/arm64/kernel/psci.c` 和
`drivers/misc/mediatek/base/power/cpuhotplug/`：旧树另有平台 hotplug
回调与私有关核/关簇 SMC。其调用时机及固件 ABI 尚未核实，不能直接照搬。
下一步应独立跟踪 CPU hotplug 的入口、等待与返回，再决定固件接管方案；
暂不执行真实 deep，也不关闭未知唤醒源来强求通过。

设备测试脚本保存在 `/var/lib/pecm30-tests/power-sleep-device.sh`，
结果在 `/var/log/pecm30-power-*-20261203.log`，不把长期证据放 `/tmp`。

## 4. 本地验证与证据

- ARM64 Image、板级 DTB 构建通过；临时清理跟踪不在最终内核。
- Python 回归：睡眠 37、USB 32、rootfs 6，合计 **75 项通过**。
- ACM 启动预检的默认镜像更新为已实际通过供电预检的 #299；这不会自动
  触发睡眠。默认 sleep runner 仍跳过 freeze，按 devices/platform/
  processors/core 顺序逐项检查，任一失败即停止。
- 先前 #297 本地故障注入与源码分析仍见
  [本地阶段记录](pecm30-power-sleep-local-20261203.md)，不能与实机采样混淆。
- 本轮证据目录：`artifacts/pecm30-power-sleep-live-20261203/`。
  `live-state.json` 单独记录实测，不改写上一轮本地-only 状态文件。
  `cleanup-trace-stream.log` 保存逐项清理的主机实时原始日志；
  `vrf12-trace-stream.log`、`vrf12-preflight.log`、`vrf12-pmic-state.log`
  保存修正后的启动与电源状态，`rtcalarm.log`、`pmtest-devices.log`、
  `pmtest-platform.log` 保存实际通过结果；`pmtest-processors-interrupted.log`
  和 `pmtest-processors-recovered-journal.log` 保存失联阶段，不能标为通过。

`mtk_consys/pmic` 的旧 debugfs 仍显示 OP_EN_SET alias；其零读值不能用于
判断 RC 投票关闭。投票状态应以 RW 读取日志为依据，未将 alias 零值当故障。
