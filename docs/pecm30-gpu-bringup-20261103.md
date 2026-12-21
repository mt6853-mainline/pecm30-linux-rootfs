# PECM30 原生 DRM / 90 Hz 与 GPU 首轮实测（2026-11-03）

本轮按用户要求，将后续默认显示切换为原生 MediaTek DRM，并开始 GPU 适配。
仅操作 PECM30 `PECM30TEST000001`，使用 `fastboot boot`，未刷分区。
原始日志及镜像在 `out/device-tests/20261103-gpu/ram-01/`。

## 默认显示配置

- 产品 DTS 已移除 chosen simple-framebuffer，启用 BOE、PHY、DSC 和完整原生管线。
- 构建配置关闭 `CONFIG_DRM_SIMPLEDRM`，打包脚本移除 `--preserve-lk-display`。
- 更新 `artifacts/boot-mainline.img` 和 `artifacts/pecm30-v7.3.config`；旧文件备份在
  `backups/pecm30-before-native-default-20261103T174257/`。
- 面板只公开厂商的 60/90 Hz 两档，最高标称 90 Hz；默认仍选择已验证的 60 Hz。
- 偏压仍保持 LK 电源，GPIO137/138 为 always-on，I/O 供电映射尚未完成；
  原生 DRM 成功不等于完整电源控制完成。GPIO86 为 active-low 复位。

90 Hz 来自项目 20041 BOE 厂商驱动的 `performance_mode`：326420 kHz，
水平 1080/1436/1458/1480，垂直 2400/2448/2458/2468，VFP 48。
DSC 与 1107 Mbps 链路配置不变，不套用 JDI 或 120 Hz 参数。

`scripts/pecm30-panel-modes.c` 通过原生 KMS 设置模式、提交色条，并以
`DRM_IOCTL_WAIT_VBLANK` 测速，结束后恢复原 scanout。结果：

| 检查 | 结果 | 日志 |
| --- | --- | --- |
| 首次原生初始化 | DCS `0x9c` | `initial-dmesg.log` |
| 标称 90 Hz 档 | 180 帧 / 2.026004 s = **88.845 Hz** | `panel-90.log` |
| 恢复 60 Hz | 180 帧 / 3.033259 s = **59.342 Hz** | 同上 |
| GPU 作业与 90 Hz 切换同时运行 | KMS/GPU 均返回 0，刷新率不变 | `gpu-and-panel-90.log` |
| GPU 卸载后的显示 | **59.342 Hz** | `gpu-unload.log` |

厂商时序对应的 DRM 计算值为 89 Hz，面板驱动原厂标注为 90 Hz。
本轮保留真实时序与测量值，没有把 88.845 Hz 写成精确 90 Hz。
准确刷新率校准和肉眼图像、色彩、亮度确认仍待进行。

## GPU 硬件和实现

Android 的 `/sys/class/misc/mali0/device/gpuinfo` 报告 Mali-G57 三核心、
`0x9093`；Panfrost 也读回该 ID，revision 0，shader mask `0x10005`。
供电沿用此前本机测量并经本轮 regulator_summary 核实的
MT6359 `vproc1` / `vsram_md`。Android OPP 表另存于
`out/device-tests/20261103-gpu/android-opp-and-hashes.log`。

新增真实 GPU 时钟链：

`clk26m → MFGPLL → top_mfg → mfg_bg3d → GPU`

- APMIXEDSYS 为 `0x1000c000`；MFGPLL CON0/CON1/PWR 为 `0x268/0x26c/0x274`。
- PLL 为 22-bit PCW、14-bit 小数、post-divider 位 26:24。
- TOPCKGEN 的 GPU 参考 mux 为 `0x50[17:16]`，更新位 `0x4[18]`；
  PLL 选择为 `0x50[18]`，SET/CLR 为 `0x54/0x58`。
- GPU PLL 改频前，通用 MediaTek notifier 将输出暂时切到参考时钟，之后恢复。
- MFGCFG 为 `0x13fbf000`，状态/SET/CLR 为 `0/4/8`，bit 0，接入 MFG0。
- MAINPLL/UNIVPLL 只读取实际频率，暂不改变仍有未适配消费者的系统 PLL。
- GPU 连接 MFG2/3/5 三个叶子域，依赖 MFG1/MFG0。

本轮使用固定 **390 MHz**、**637500/750000 µV**，没有套用通用 DVFS 表。
核心电压采用此前本机已观察到的值，对比本机 390 MHz OPP 的 575000 µV
保留了余量。原厂 OPP 会按本机校准调整，公开源码的整张表不能直接照搬。

默认产品 DTS 的 GPU 和 GPU 时钟节点继续禁用；首轮固定电压只位于独立
`out/device-tests/20261103-gpu/gpu-input.dts`。不要直接启用 GPU 而遗漏 SRAM
电源或真实时钟。测试配置将 Panfrost 和 GPU mux/gate 构建为模块，在用户态
看门狗运行后手动加载，以免首次 probe 问题影响无人值守回退。

## GPU 实际作业结果

`scripts/pecm30-gpu-smoke.c` 使用 Panfrost 公共 UAPI，创建并映射 GEM BO，
提交 Mali v7 NULL 和 Write Value job，等待 BO 完成并检查硬件 exception status
为 1 及 GPU 写回的 64 位数值。Job 布局对照 Mesa 24.3.0 `v7.xml`。
这些作业验证 GPU 的 MMU、DMA、作业管理器及完成中断，不执行 shader。

- 三轮各 1 个 NULL + 10 个 Write Value 作业，共 **33 个作业全部通过**。
- 30 次 64 位 GPU 写入与 CPU 回读逐字相同，作业中断随提交增长。
- 空闲后 Panfrost 为 suspended，MFG1/2/3/5 关闭；随后作业成功恢复。
- CCF prepare 引用使 MFG0 在驱动加载期间保持开启，本轮未声称完全空闲关断。
- 卸载 Panfrost 与时钟模块后五个 MFG 域全部关闭；SPM 两组状态的
  MFG 掩码 `0xbc` 均为 0，显示仍正常刷新。
- 最终日志没有 GPU job/MMU fault、DSI/DRM 超时或 RCU stall。
  既有 boot protocol、RTC、socinfo 和 CMDQ 等警告不属于本轮已修复项。

证据：`panfrost-probe.log`、`gpu-smoke.log`、`gpu-runtime-before.log`、
`gpu-runtime-auto.log`、`gpu-and-panel-90.log`、`final-hardware.log`、`gpu-unload.log`。

## 本地验证和产物

- ARM64 `W=1 Image mediatek/mt6853-pecm30.dtb` 通过，内核 #50；
  `out/pecm30-gpu-final-build.log`。
- GPU 时钟、Panfrost、scheduler、shmem 模块同次构建通过；
  `out/pecm30-gpu-modules-build.log`。上游 shmem 文档注释有一条既有警告。
- 面板、DSC、PHY、DSI IRQ 四组专项测试通过；
  `out/pecm30-gpu-final-validation.log`。
- 新时钟与面板 binding 通过 `dt-doc-validate`，未声称全树 schema 校验通过。
- 新时钟 C 驱动 checkpatch 为 0 errors / 0 warnings，严格模式有 2 个 style checks；
  `out/pecm30-gpu-checkpatch.log`。`git diff --check` 通过。

已实测诊断 boot.img SHA-256：
`66a6282adac5e5277ff0cbb5b911bd353ef31952dea6c092ff6959e4427538ee`。
该镜像在 240 秒停止喂狗，随后由硬件复位返回 Android，仅用于短时测试。
默认 `artifacts/boot-mainline.img` 不含这项返回计时；GPU 默认仍禁用。
两者不能互换用途。

源码参考版本及 SHA-256 见
[来源记录](hardware/pecm30-gpu-source-provenance.json)。修改未提交。

## 返回状态

看门狗已使设备返回 Android，序列号与型号一致，`sys.boot_completed=1`、
启动动画 stopped。boot/lk/lk2 的 SHA-256 均与启动前一致。
`android-pstore-console.log` 中仍保存着本轮 #50 内核的初始化和作业期间日志。
临时 NetworkManager 配置已删除，未留下测试进程。

默认镜像 SHA-256：
`f1b293acae2df7807f10830f5623472ee7d79cc069350614e25c6dddd6a57c2d`。
机器可读结果为 `ram-01/validation-summary.json`。

## 接续工作

后续 shader 与完整 idle-off 已完成一轮真机验证，结果及 AFBC 限制见
[GPU shader 与运行时电源接续](pecm30-gpu-render-status-20261103.md)。
下列列表保留本轮结束时的待办背景。

1. 准备 Mesa/Panfrost 用户态，执行实际 shader 与 EGL/OpenGL ES 渲染。
2. 在固定频率稳定后适配两轨电压协调、校准/分档 OPP 和 DVFS。
3. 处理 GPU 时钟 prepare 引用对 MFG0 的保持，再测试完全空闲关断及系统休眠。
4. 校准 90 Hz 实际刷新，完成 OCP2130、I/O 供电映射和真正面板断电/上电。
