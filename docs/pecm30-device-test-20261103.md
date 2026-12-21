# PECM30 真机电源域测试（2026-11-03）

用户授权自主测试、调试、修复，并明确当前 Android 内核和 DTB 是通用
OPPO MT6853 版本。因此通用 DT 中的节点、兼容字符串、驱动名称只作线索，
以下区分本机采样、实测结果与尚未完成的功能。

## 启动方式与证据位置

设备为 PECM30，项目号 20041。测试前读取 boot、lk、lk2 分区的 SHA-256：

- boot：`583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550`，
  与已有当前 boot 备份相同。
- lk、lk2：均为 `cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15`，
  与既有 RAM-boot 补丁镜像相同。

本轮仅使用 `adb reboot bootloader`、`fastboot boot` 和 Linux 重启。
没有刷写任何设备分区，也没有再次修改 LK。每个测试 initramfs 都有 300 秒
自动重启机制，以便失去 USB 控制时返回现有 Android。

日志、每轮镜像清单和源码差异位于 `out/device-tests/20261103-power/`：

- `native-01/`：原始配置启动，发现不完整的原生显示和重复 ramoops 注册。
- `mfg-02b/`：隔离原生显示，首次真实 MFG 上下电测试。
- `final-03/`：simpledrm + DISP，并复测 MFG。
- `verified-04/`：最终后备显示配置，原生管线整体禁用，并再次复测 MFG。

首次 fastboot 传输遇到 USB 断连；主机日志同时有 USB reset/descriptor 错误。
恢复连接后后续传输正常，不能把传输错误归因于内核。

## 本机硬件核对

### 面板与 LK framebuffer

`/proc/devinfo/lcd` 返回：

```text
Device version:     NT36672C_BOE
Device manufacture: nt_boe_4096
```

LK 命令行同样选择 `nt36672c_fhdp_dsi_vdo_dphy_boe_lcm_drv`。虽然通用 Android
内核中有 JDI 驱动的背光调用，仍不能据此将板级面板写成 JDI。因此移除了
PECM30 板级 JDI 面板节点；相关 JDI 驱动代码保留，供有对应硬件的板使用。

在隔离原生 DRM 的 RAM-boot 中实际读取了显示层寄存器：

| 寄存器 | 实测值 | 含义 |
| --- | --- | --- |
| OVL0 SRC_CON `0x1400502c` | `0x2` | layer 1 开启 |
| OVL0 L1 CON `0x14005050` | `0x21ff` | 32 位 ARGB 图层 |
| OVL0 L1 SIZE `0x14005058` | `0x09600438` | 1080 × 2400 |
| OVL0 L1 PITCH `0x14005064` | `0x10e0` | stride 4320 字节 |
| OVL0 L1 ADDR `0x14005f60` | `0x7ac06000` | 主显示层地址 |
| OVL_2L0 L0 PITCH `0x14006044` | `0x1100` | 另一图层 stride 4352 |
| OVL_2L0 L0 ADDR `0x14006f40` | `0x7b5fc000` | 另一图层地址 |

不能混用两个图层的地址和 stride。主显示层与之前的 simple-framebuffer 地址、
stride 一致；已重新启用它，并将其接入 DISP 电源域。由于 BOE 原生初始化及
DSC 尚未完成，整条原生 DRM 管线在板级关闭，以免一部分组件接管后破坏 LK
正在运行的管线。保留 SoC 各块的真实 DISP 依赖。

### GPU 供电

在 Android 唤醒时采样 `/proc/gpufreq/gpufreq_var_dump` 和 regulator 的
state/microvolts。样本 4–7 中，GPU 报告：

```text
g_power_count = 1, g_cg_on = 1, g_mtcmos_on = 1, g_buck_on = 1
(real) freq: 730028, freq: 730000, vgpu: 63750, vsram_gpu: 75000
vproc1: enabled, 637500 uV
vsram_md: enabled, 750000 uV
```

这些独立接口是连续读取而非原子快照，因此也记录到了正在切换的混合样本，
没有把它们当作稳定电源状态。多次稳定样本与随后 MFG 实测共同支持 vproc1 /
vsram_md 映射。原始记录为 `android-gpu-rail-correlation.log`。

未直接套用通用 OPP 表到主线；当前 GPU 仍禁用，未验证 GPU 实际渲染和 DVFS。

## MFG 实际上下电

临时模块源码为 `scripts/tests/mt6853-genpd-live.c`，仅手动加载到本次 RAM-boot。
它不访问 GPU 核心 MMIO、不启用 Panfrost、不修改 GPU 时钟。

模块首先要求机器 compatible 为 `oppo,pecm30`、所有 MFG 状态位均关闭，
再申请 vproc1 / vsram_md，以本机已观察到的 637500/750000 µV 供电。
随后通过公开的 genpd/runtime PM API 注册测试消费者：

1. MFG2、MFG3、MFG5 各单独开启、关闭三次。
2. 三个叶子域同时开启，再反向关闭。
3. 每次都检查 `0x1000616c` 和 `0x10006170` 的完整 MFG 状态掩码：
   单叶子开启必须同时包含 MFG0、MFG1；关闭后五个域全灭。
4. 成功后拆除消费者，恢复原电压请求。若状态异常，停止测试，并保留资源和
   供电直到重启，避免在域仍开启时切断供电。

`mfg-02b/`、`final-03/`、`verified-04/` 均返回 `result=0, completed=10`，
累计完成 30 轮单叶子/联合上下电测试。
两组 SPM 状态在测试前后均无 MFG 位；所有 MFG 控制寄存器最终为 `0x1112`，
即关闭电源、断言隔离/时钟关闭、SRAM PDN/ACK 置位。
MFG1 的 BCRM 最终为 `0x1001`，首次循环前读到 `0x1801`，额外 bit 0 不参与 ACK。
未发现 MFG bus/SRAM/power ACK 超时。

DISP 在这些测试中保持常开，其控制寄存器为 `0x0d`，状态 bit 20 同时出现在
两个状态寄存器中。本轮没有关闭正在供 LK 扫描输出使用的 DISP，也没有测试
系统 suspend/resume。

当前仍采用 bring-up 的 regulator/clock 保留策略。MFG 关域测试通过不等于
整条 GPU 供电链已经实现低功耗关闭。

## 已修复的问题

- 去掉重复的 `ramoops.mem_address/mem_size/console_size/pmsg_size` 命令行参数，
  由 DT 单独注册。DT 明确 record/ftrace 各 4096 字节，与设备当前 Android 参数
  一致；后续启动不再出现 `ramoops: already initialized` 或第二次 probe 的 -22。
- Android boot 镜像的 kernel offset 改为读取 ARM64 Image 头，而不是固定套用
  原厂旧内核的 `0x80000`。当前 Image text_offset 为 0，按 `0x40000000` 装载；
  第二轮起不再出现 `Kernel image misaligned at boot`。
- 打包脚本改为复制 DTB 后注入 initrd 与 padding，避免修改 kbuild 的原始 DTB。
- 测试打包工具保留 BusyBox symlink、检查装载区间与 fastboot 下载大小，单独输出
  镜像和清单，不覆盖已有 `artifacts/boot-mainline.img`。
- 不再将不完整原生显示管线的部分组件保持启用。simpledrm 是当前后备显示路径。

## 仍需处理

- BOE 原生面板初始化、DSC、完整 MMSYS 时钟/路由、实际屏幕显示质量。
  仅注册 fb0 或读取 framebuffer 不能证明面板实际显示正常。
- GPU 功能时钟、配对调压和实际 Panfrost 运行；当前验证范围为 MFG 电源域。
- DISP 完整断电/上电、系统 suspend/resume。
- 启动日志仍有 LK/ATF 交接时 x1 非零的协议警告，以及原有 EINT、RTC alarm IRQ、
  socinfo、UFS reset/control 和空 SD 卡槽探测等问题；本轮未修改这些无关驱动。
- mainline 内 pstore 已注册，但返回 Android 后没有读到写入的唯一 pmsg 标记。
  因此尚未证明跨该重启路径的保留能力，不能仅凭成功注册宣称持久日志已工作。
  本轮诊断日志均在重启前通过 USB 保存。

## 最终复测

`verified-04/` 的测试镜像 SHA-256：
`c652b22aa5221841cb06e8faf453a267d91c38c29f2a59822761ed49ef68a22c`。
该镜像包含手动加载的测试模块文件和 300 秒自动返回机制，仅用于诊断。

- fastboot boot 完成，USB shell 正常。
- `fb0` 为 simpledrm，1080×2400、32 bpp、stride 4320；DISP 消费者仅为
  `7ac06000.framebuffer`。导出 backing store 的
  `verified-04/framebuffer.png` 中控制台文字行布局正确。这是 framebuffer 内容，
  不是对物理屏幕的拍摄。
- 最终日志不再出现 kernel misaligned、ramoops 重复初始化、原生 DRM
  `adev bind failed` 或 `sync_state() pending`。
- MFG 模块返回 `result=0, completed=10`，卸载成功，卸载后五个域均关闭，
  DISP 仍开启；未遗留测试消费者。
- 最终本地 60 项测试、DTB 检查、`git diff --check`、打包脚本 Bash 语法检查通过。
  临时真机模块 checkpatch 为 0 errors / 3 warnings（日志函数名及短 msleep 提示）。
- 已重启回 Android，`sys.boot_completed=1`，启动原有 4.14 内核，电量 47%。
  boot、lk、lk2 哈希与测试前一致，记录在 `android-final-state.log`。
  主机临时网络连接配置在测试完成后删除。
- 原有 `artifacts/boot-mainline.img`、配置及校验清单保持原样；本轮镜像和清单
  单独存放于测试目录，不应将旧的 artifacts 镜像误认为本轮已验证版本。
