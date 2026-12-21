# PECM30 桌面电源管理与无人值守验收（2026-12-03）

## 范围与当前基线

固定 serial `PECM30TEST000001`，WLAN `192.0.2.159`，出厂 MAC
`02:00:00:00:00:01`。最新实际运行内核为 **#302**，镜像：

`artifacts/boot-rootfs-pm-gpu-sram2-20261203.img`

- 镜像 SHA256：`9f89efe269b8ddf9aea00a7d7f56b4fff22a596e5f518727c81cb35cb751eaeb`。
- Kernel SHA256：`7f608694713c0e8c15b73266177e7a25469f08d864c896d1e839078c35bf8ad2`。
- 配置 SHA256：`e6a8d854df78f467ec78a44d0d41f5a9901e0586875306c380919060c45feef4`。
- 源 DTB SHA256：`eeba8dd3b568d870322bfb4e2da5642c0de18a291d587394d6f578b0423b4e6e`。
- 本轮验收 boot ID：`86258d15-46d3-4701-8f4a-4520dc3f0fe8`。

镜像只用 `fastboot boot` 临时启动，未刷 boot/recovery、GPT、TEE、MCUPM
或重装 rootfs；Android userdata 64 GiB 不变。没有写 USB role、强切
host/device 或开启 OTG VBUS。系统不含 `regulator_ignore_unused`，仍保留
`clk_ignore_unused`。#302 继承 #300 已验证的 VRF12 声明及 core-off 握手。

证据统一保存在 `artifacts/pecm30-pm-closure-20261203/`。本文是
[关核供电与文本模式睡眠验收](pecm30-power-cpuhp-20261203.md)的后续，
不是宣称全部待机功耗、CPU 调频、时钟依赖和物理唤醒均已完成。

## 1. 桌面暴露的 GPU SRAM 供电遗漏

#300 文本模式睡眠通过后，启动桌面出现 shader/L2 power transition timeout、
`GPU_SHAREABILITY_FAULT` 和 `AS_ACTIVE bit stuck`。重新临时启动相同
内核的 graphical 镜像、不先做睡眠，也在启动约 30 秒的 regulator 清理
时间复现。因此不能把它直接归为 suspend 恢复失败或 Mesa 升级问题。

核对本机原厂运行 DT `out/android-runtime.dts`：

- `/gpufreq/_vgpu-supply = <0x83>` 指向 MT6359 `VPROC1`。
- `/gpufreq/_vsram_gpu-supply = <0x84>` 指向 **VSRAM_MD**，不是根据
  regulator 名字猜测其用途。
- 原厂 OPPO `mtk_gpufreq_internal_plat.h` 定义 SRAM 基准 750 mV，较高
  GPU 电压时随之上升；允许差值范围为 -100..300 mV。

此前只有 GPU core 的 `mali-supply`，VSRAM_MD 无消费者，在 late cleanup
被关闭。CPU/ACM/WLAN 仍能运行，不代表 GPU 也可用。#301 首个候选虽
增加 `domain-supply`，但遗漏 SCPSYS 的 `MTK_SCPD_DOMAIN_SUPPLY` 能力位，
运行摘要仍无 domain 消费者，未视为修好。

#302 完整修正：

- MFG0 绑定 VPROC1，MFG1 绑定 VSRAM_MD，并启用两者的 domain-supply
  能力位；由 genpd 正式启停 SRAM，不用另加常开轨掩盖缺失消费者。
- 两轨建立双向 6250 µV coupling；SRAM 范围为 750000..831250 µV。
- 复用现有 MediaTek regulator coupler，增加 MT6853 平台门禁及该平台
  `vproc1` 名称匹配，不改变其他平台的名字判定。
- 打包器检查两路 domain-supply、双向 coupling、SRAM 范围和内置 coupler；
  实机 preflight 还要求两路 domain 消费者均出现在 regulator_summary，
  防止只有新 DTB、没有相应内核能力位。

### GPU 实机验证

修正后桌面跨过清理时间，无上述 GPU 故障。DPMS 关屏时面板三路
regulator use=0，开屏恢复 use=1，DCS power mode 回读 `0x9c`，扫描
输出约 88.8 Hz。所有睡眠阶段后均重新执行硬件 GLSL 像素校验。

对 8 个 GPU OPP 加一次低频回程逐项验证，每档 12 帧、49152 个像素
全部匹配，共 108 帧、442368 个像素。活动状态供电读数：

| MHz | Core µV | SRAM µV |
| --- | --- | --- |
| 218.4 | 650000 | 750000 |
| 390 | 675000 | 750000 |
| 520 | 700000 | 750000 |
| 650 | 725000 | 750000 |
| 730 | 750000 | 756250 |
| 850 | 775000 | 781250 |
| 932 | 800000 | 806250 |
| 950 | 825000 | 831250 |

首轮脚本在 GPU 已 runtime-off 后读取 SRAM 设置，误以为活动电压差
不满足新门槛而退出；没有据此修改电压。改为仅在测试期间经标准 runtime
PM 接口保持 GPU active，再取上述读数。退出后恢复 `power/control=auto`
及原 min/max 218400000/950000000，未永久强制 GPU 保电或锁最高频。

## 2. 干净 rootfs 的音频配置修复

桌面刚启动只有 Dummy Output，与睡眠无关。本轮修复了三个打包遗漏：

1. `/usr/local/bin/pecm30-audio-jack` 原权限为 0644，服务 EXEC 被拒绝。
   builder 现在同时修正 local/bin 与 local/sbin 中的 PECM30 helper 权限。
2. 缺少脚本依赖的 alsa-utils。仅从 Arch Linux ARM 官方源取得
   `alsa-utils 1.2.16-1`；设备 `pacman-key --verify` 确认官方签名，再由
   pacman 校验并安装，未整体升级系统。包及签名进入长期缓存。
3. ALSA 实际按 `CardDriver=mt8192_mt6359`、长卡名 `mt6853_mt6359`
   查找 UCM，旧 overlay 仅有 card ID 路径。增加实际查找路径的 include，
   指向现有 MediaTek 主配置。

UCM 能找到后，ACP 仍因 capture PCM open 返回 EINVAL 而丢弃整个 HiFi
profile。WirePlumber debug 日志定位到探测期间 ADC_R 路由未启用；手动
启用 Mic 后立即可打开。现把默认采集路由放入 HiFi verb EnableSequence，
在 PCM probing 前建立，避免依赖旧系统残留 mixer 状态。

恢复 3 个独立输出与机身 Mic source。测试仅播放**全零 PCM 且所有 sink
静音**，采集流直接丢到 `/dev/null`，没有保存环境录音，也没有播放测试音。
这是 PCM/PipeWire 与睡眠恢复验证，不替代既有声学验收或新的主观听感确认。
原始旧 source/profile 设计未另起服务重做。
收尾输出仍保持静音，作为无人值守安全状态；回来后可在桌面解除静音，
不要把该 mute 状态误判为音频驱动再次无声。

builder 额外检查请求的软件包均已安装，旧的精确离线快照若缺 alsa-utils
会明确拒绝，不再静默打出缺依赖镜像。本轮没有重建或重刷完整 rootfs。

## 3. 桌面与 systemd 睡眠实测

以下全部在同一 #302 boot ID、Plasma Mobile 桌面运行中完成：

| 项目 | 结果 |
| --- | --- |
| preflight、RTC alarm 自检 | 通过；RTC 子 IRQ 0→1 |
| pm_test devices/platform/processors/core | 全部通过，每阶段后硬件 GLSL 校验通过 |
| 直接 freeze 20 秒 | 实际 21 秒，RTC IRQ 1→2 |
| 直接 mem/deep 30 秒 | 实际 31 秒，RTC IRQ 2→3 |
| systemctl/logind deep 25 秒，临时隔离 USB wake | 实际 27 秒，RTC IRQ 3→4 |
| systemctl/logind deep 25 秒，默认 USB wake enabled | 实际 28 秒，RTC IRQ 4→5，网络恢复 |
| systemctl/logind deep 300 秒，默认唤醒策略 | 实际 302 秒，RTC IRQ 5→6，网络恢复 |
| 软件锁屏＋静音播放/丢弃采集＋systemd deep 60 秒 | 实际 61 秒，RTC IRQ 6→7；锁屏提示 yes，返回后两个 PCM 均 RUNNING，最终软件解锁提示 no |
| 后续无人值守 systemd deep 600 秒，默认唤醒策略 | 实际 602 秒，RTC IRQ 7→8；同一 boot ID，网络及退出清理通过 |

systemd 路径保留 NetworkManager、UPower 与 KWin 的 delay inhibitor，
日志确认 user.slice freeze/thaw 和 systemd-suspend.service 完整返回。
不同于直接写 `/sys/power/state`，这也实际覆盖用户态 PrepareForSleep 通知。
没有临时解绑 UDC、禁用 WLAN 或写 USB 角色。后三轮没有改变 USB wake，
证明并非只能在调试隔离策略下睡眠。

每轮都要求本次 entry/exit、足够的 wall time、RTC 子 IRQ 增加、alarm
清除及退出清理成功，不能只凭 SSH 回来标记通过。systemd 的首轮网络
重关联晚于原先单次 ping；现在有上限 45 秒的重试，超时会使整个测试失败。
原始首轮 `network DEAD` 日志保留；后续默认策略、300 秒及锁屏轮均通过
网络检查。一次锁屏测试的命令引号错误发生在睡眠前，已保留日志；改为
单独持久脚本、修正后重新完整测试，不将失败尝试计为通过。

后续十分钟轮完成后计数 success=11、fail=0，CPU0..7、ACM/WLAN、KWin、Plasma、
PowerDevil、PipeWire/WirePlumber 仍运行。物理触摸、按键与声学效果不在
上述无人值守自动验收范围。
锁屏测试退出时曾确认 LockedHint=no；后续空闲时原有桌面策略再次自动
锁屏，最终 LockedHint=yes，未为保持测试画面而关闭锁屏安全策略。

收尾曾有一次 ACM 在等待提示符、尚未发送命令时因端口断开而报
SerialException；记录保留在 `final-acm-roundtrip.log`。重新按固定 serial
连接成功，同一打开会话连续 10 次 boot ID 往返及随后 3 次关闭/重开均
返回 0，见 `acm-held-session.log`、`acm-reopen-*.log`。运行时 USB 控制器
和主机对应设备均为 on/active，设备 runtime_suspended_time=0，不能
归因于已证实的 runtime autosuspend。没有强切角色、解绑 UDC、盲改 PHY
或自动重放不确定是否执行过的命令。主机 devnum 有变化，偶发重枚举原因
尚未定位，**不把这次功能恢复扩大为长期 USB 链路稳定性验收**。

首轮本地 45 项 sleep、32 项 USB、10 项 rootfs，共 **87 项 Python 回归**通过，
另有提取实际 C 函数的 CPUHP 与 GPU coupler 模型。后者覆盖所有 OPP
转换、平台/名称门禁、SRAM 写入限制及各错误返回。内核/DTB 构建通过，
coupler checkpatch 为 0 errors / 0 warnings。

## 4. 保留的安全策略与未闭环项目

用户进入无人值守后，所有需要人按键、拔插、观察屏幕或重新开机的项目
均跳过，没有再向用户索取动作：

- **电源键真实唤醒、触摸交互和拔 USB 待机功耗**未测；软件解锁成功不能
  写成物理按键唤醒通过。没有把充电线连接时的电池电流当作整机功耗。
- **正常 reboot/poweroff**未复测。已知 MMIO 硬复位可返回 Android，不等于
  正常重启；现有 WDT 在 reboot 通知时会停止，不能假装它能可靠救回任意
  PSCI reset 挂死。无人值守期间不冒险进行可能需要按键恢复的关机测试。
- 每次 systemd 测试仅临时解除 sleep.target/suspend.target mask，退出时
  恢复；IdleAction=ignore、其他 sleep masks 和自动睡眠策略保持不变。
  尚未验证按键唤醒，所以不擅自交付自动睡眠策略。
- **clk_ignore_unused 尚未移除**，未宣称全部 LK 时钟依赖消除。后续应逐个
  建模消费者，而不是在无人值守时直接去掉全局参数并反复赌启动。
- **当前 CPU cpufreq policies 为空、cpuidle/current_driver=none**。这不代表
  内核空闲时不执行 WFI，但不能沿用 11-21 的调频验收作为 #302 的现状。
  已保存旧 DVFS 镜像 DT 对照：其中有 CPU clocks/OPP/proc-supply/sram-supply，
  当前 CPU 节点缺这些关联，当前 MediaTek cpufreq 驱动亦无 MT6853 match。
  不能只拷贝旧 OPP 交给通用 cpufreq-dt：它不识别 proc-supply，可能只改
  ARMPLL 而不调电压。下一阶段需恢复有正确双轨与切钟时序的 CPU DVFS，
  不能为制造 policies 而绕过安全约束。
- 十分钟不是多小时/隔夜待机；充电温控、完整充放电、所有电源消费者及
  更深 CPU idle 仍未宣称验收。保持 boot 分区未刷，重启仍需重新临时启动。
- USB 偶发重枚举仍需进一步抓取主机/设备事件对照；WLAN SSH 保持可用，
  本轮没有通过反复重启或要求用户拔插来掩盖该问题。

后续已完成两端 USB 事件采样、四轮 DPMS/GPU 恢复对照，以及 CPU/CCI
供电映射审计与只读寄存器采样；新增通用 cpufreq-dt 安全门禁尚未部署。
最新共 104 项 Python 回归通过，详见[电源续测与 CPU DVFS 审计](pecm30-pm-followup-20261203.md)。
