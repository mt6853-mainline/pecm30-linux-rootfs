# PECM30 GPU shader 与运行时电源接续（2026-11-03）

用户已确认最新常规镜像在手机上显示 Linux 控制台。该反馈确认原生 DRM
可见输出；颜色、亮度、完整面板断电仍未据此宣称通过。
常规镜像仍为 `artifacts/boot-mainline.img`，SHA-256：
`f1b293acae2df7807f10830f5623472ee7d79cc069350614e25c6dddd6a57c2d`。

## 当前验证边界

此前 390 MHz 下的 33 个基础 GPU 作业已经通过，见
[首轮 GPU 实测](pecm30-gpu-bringup-20261103.md)。
用户随后明确要求继续，本轮已通过 `fastboot boot` 在 PECM30
`PECM30TEST000001` 上启动独立 GPU 镜像，未刷写分区。
原始记录在 `out/device-tests/20261103-gpu/ram-02-mesa-pm/`。

**运行时完整关域、shader 渲染及 AFBC 修复已通过真机 FBO 回归。**
最新结果见 [AFBC 真机复测记录](pecm30-afbc-hardware-test-20261103.md)，
根因见 [AFBC 本地修复记录](pecm30-afbc-local-fix-20261103.md)。
下文保留 ram-02 阶段的历史实验结果。
常规镜像保持原生 DRM，GPU 仍未默认启用。

## GPU 运行时电源修正

首轮记录显示，GPU idle 后 MFG1/2/3/5 可关闭，但 MFG0 仍由时钟 provider
的 prepare 引用保持开启；只有卸载驱动后五个域才全部关闭。

新增 Panfrost 可选 `GPU_PM_CLK_UNPREPARE`，与 `GPU_PM_RT` 一起仅在
MT6853 上启用。运行时挂起先停止 GPU、屏蔽 IRQ，再按反序 disable/unprepare
时钟；恢复使用 prepare/enable，并在任一路时钟失败时回滚已经开启的时钟。
旧平台继续使用原有 enable/disable 路径。

- `scripts/test-pecm30-gpu-pm.py` 编译实际的四个 C 函数，验证有/无 runtime
  clock 管理、有/无 unprepare、可选时钟为空、busy 拒绝、reset 失败、每一路
  clock 失败及回滚后的引用数量。验证 GPU 停止后才允许关闭时钟。
- UBSan/bounds 通过：`out/pecm30-gpu-pm-validation.log`。
- GPU 修改的严格 checkpatch：0 errors / 0 warnings / 0 checks，
  `out/pecm30-gpu-pm-checkpatch.log`。
- 内核/DTB 及四个依赖模块构建通过：`out/pecm30-gpu-pm-build.log`、
  `out/pecm30-gpu-pm-modules-build.log`。

真机加载四个模块后，五个 MFG 域均可 idle-off，时钟 prepare/enable 引用均
归零，下一次基础作业和 shader 作业可以恢复。SPM 两组状态均读回
`0xf81d0b41`，与 MFG 掩码 `0xbc` 相与为 0。此时 Panfrost 和 clock 模块
仍保持加载，解决了首轮 MFG0 必须卸载驱动才可关闭的问题。未启用 DVFS。

`gpu-smoke.log` 中 1 个 NULL 和 10 个 Write Value 作业全部通过。
连续无 AFBC 渲染期间 runtime suspended time 从 155583 增至 169551 ms，
说明测试过程中实际发生了运行时挂起，而非仅在程序结束后关域。

## 专用 Mesa 环境

`scripts/build-pecm30-mesa.py` 可重建 AArch64 用户态，不访问设备、不需要 root。
源码包按 URL 和 SHA-256 固定：Mesa 24.3.0、libdrm 2.4.123、Expat 2.6.4、
zlib 1.3.1。独立构建目录 `out/mesa-panfrost/`，运行时前缀为
`/opt/pecm30-gpu`，不会替换 Android 用户态。

构建只选 Panfrost Gallium、EGL、GBM、GLES2/3，关闭软件 Gallium 驱动、LLVM、
桌面 GL、GLX、Vulkan 和窗口系统。测试不会退到 llvmpipe。

Mesa 24.3.0 自带 C11 兼容层与当前 glibc 2.43 的 `call_once` 声明冲突。
独立补丁 `scripts/patches/mesa-24.3.0-glibc-c11.patch` 选择 libc 的 C11 实现，
并为旧版 Mesa 的 pthread 互操作位置添加显式转换及 size/alignment 编译检查。
此补丁仅用于该固定版本的 glibc 构建，不修改 GPU 架构参数或跳过编译错误。

```sh
python3 scripts/build-pecm30-mesa.py
```

- 可复现构建成功：`out/mesa-panfrost/reproducible-build.log`。
- 输出约 22 MiB；独立 loader、库依赖闭包、源码/兼容补丁和许可材料一并保存。
- 通过 QEMU 执行 AArch64 verifier 的 `--help`，确认 loader 与共享库可加载：
  `out/mesa-panfrost/runtime-loader-check.log`。这不是 GPU 渲染验证。
- 源码和运行时文件哈希：`out/mesa-panfrost/runtime-manifest.json`。

## 实际 shader 测试程序

`scripts/pecm30-gpu-render.c` 打开 Panfrost render node，创建 GBM/EGL GLES
上下文，编译 vertex/fragment GLSL，通过三角形渲染 64×64 棋盘格到 FBO。
12 帧改变蓝色通道，每帧对全部 4096 个像素执行 `glReadPixels` 校验，合计
49152 个像素。帧间留 150 ms，让 50 ms autosuspend 有机会发生。

程序必须读到 Mali-G57/Panfrost renderer，否则失败；只有全部像素和 GL
错误检查通过才输出 PASS。可选参数为导出的 PPM 路径。

```sh
/opt/pecm30-gpu/bin/pecm30-gpu-render-run /tmp/pecm30-gpu-checkerboard.ppm
```

首个硬件执行已识别 `Mali-G57 (Panfrost)`、OpenGL ES 3.1 和 EGL 1.5。
默认 AFBC 路径间歇性将首帧所有像素的 alpha 写为 16，预期值为 255；
RGB 棋盘格仍正确。完整原始 RGBA 保存在 `shader-failed.rgba`，
诊断程序及源码为 `shader-diag` / `shader-diag.c`。

强制 GPU 上电 (`power/control=on`) 也可复现，因此目前不能归因于本轮
运行时 PM 修改。8 轮强制上电测试为 3 次通过、5 次失败，8 轮 auto 为
5 次通过、3 次失败。`nofp16`、`sync`、`dirty` 也不能消除异常。

`PAN_MESA_DEBUG=noafbc` 首轮 4 次全部通过，随后独立连续 12 次全部通过：
后一个批次为 **144 帧、589824 个 RGBA 像素全部匹配**。强制 linear 的
4 次测试也通过。并行原生 90 Hz KMS 切换和最后一次复测又各通过 12 帧。
这里只验证了该小型 FBO 测试，尚未验证桌面合成、GPU 缓冲直接扫描输出、
完整 GLES 一致性或持续负载稳定性。

Mesa builder 生成的 wrapper 现默认设置 `PAN_MESA_DEBUG=noafbc`，仅用于
当前 PECM30 诊断环境；没有修改内核的 AFBC 能力声明或全局 Mesa 安装。
显式传入空值 `PAN_MESA_DEBUG= .../pecm30-gpu-render-run` 可重现原压缩路径。
该默认值是绕过尚未修复的压缩异常，不能写成 AFBC 已通过。

失败命令流在 `shader-afbc-commandstream.log`；trace 中确实使用 AFBC
R8G8B8A8、YUV transform 和 RGBA swizzle。GPU AFBC_FEATURES 为 0，
COHERENCY_FEATURES 为 1。三次初始 trace 因继承 configfs 工作目录、无法
创建 dump 文件而发生用户态 SIGSEGV；改为 `cd /tmp` 后成功采集，返回
真实像素失败码 1。未观察到对应 GPU job/MMU fault 或内核崩溃。

## 本轮实测镜像

`out/device-tests/20261103-gpu/ram-02-mesa-pm/boot.img` 包含：

- 与前轮相同的原生 BOE DRM 和固定 390 MHz、637500/750000 µV GPU DTS。
- 新 GPU PM 模块、clock 模块、scheduler/shmem 依赖和基础 GPU 验证程序。
- `/opt/pecm30-gpu` 的 Mesa 用户态及 shader verifier。
- 用户态启动后 360 秒停止喂狗，随后由硬件复位返回 Android。

`scripts/package-pecm30-test.py` 新增 `--extra-root`，将运行时树合入独立测试
initramfs，同时保留符号链接和该参数的 manifest。没有改变常规镜像。

测试时必须先确认硬件看门狗已运行，再依次加载：

```sh
insmod /bin/clk-mt6853-gpu.ko
insmod /bin/drm_shmem_helper.ko
insmod /bin/gpu-sched.ko
insmod /bin/panfrost.ko
```

本轮镜像内的 wrapper 仍为原始 AFBC 默认配置；上面的 noafbc 结果通过
显式环境变量取得。新的 builder 默认值没有追写入这个已实测的镜像。
保留该镜像、完整 initramfs、模块、源码和原 Mesa manifest 作为复现证据。

并行 shader/KMS 测试记录 `shader-with-panel90.log`：标称 90 Hz 档实测
**88.855 Hz**，恢复原模式后 **59.349 Hz**，两程序均返回 0。没有开放
高于标称 90 Hz 的模式。测试结束的 GPU 为 suspended，五个 MFG 域全关。

`final-hardware.log`、`final-render.log` 和连续的 `kernel-stream.log`
保存电源、时钟、供电、中断及 dmesg；显示初始化 DCS 均为 `0x9c`。
MMU 中断随 Mesa 页映射而增加，不把正常按需映射中断计为 GPU 故障。

## 其他驱动线索

当前 RTC 报警 IRQ 不能注册。代码中 PMIC 缺少父 IRQ，MFD 没有 irq_domain，
导致 RTC 的硬件中断编号 64 被当作全局 IRQ 使用。通用原厂 DT 给出的 PMIC
父线索为 EINT118，而本地 pinctrl 仍缺完整 EINT 支持。这是后续 RTC、PMIC
按键等驱动的基础依赖，需要先核实本机连线并补齐 EINT，不能单改 RTC IRQ 数字。

实测镜像 SHA-256：`0799a068ec662a3d1dd76c07c635165ed8ed0b48e0ca38d0560e9857e3bb7d81`。

## 返回与产物

硬件看门狗已使设备返回 Android，型号/序列号仍为 PECM30 /
`PECM30TEST000001`，`sys.boot_completed=1`、bootanim stopped。
`android-before.log` 与 `android-after.log` 的 boot/lk/lk2 哈希逐项一致；
`android-pstore-console.log` 保存本轮内核记录。临时 NetworkManager 配置
`pecm30-gpu-ram02` 已删除。

新的 noafbc wrapper 已通过完整 builder 重建，见
`out/mesa-panfrost/noafbc-build.log`；运行时 manifest 文件哈希逐项验证通过，
shell 语法检查与 QEMU loader 检查通过。回调测试和 `git diff --check`
仍通过。这里没有因 wrapper 变化重新编译或替换已实测的内核与 boot.img。

机器可读结果为 `ram-02-mesa-pm/validation-state.json`。常规镜像保持原哈希，
当前 GPU 继续使用独立固定频率诊断 DTS。后续先定位 AFBC 压缩/解压链路，
然后再考虑 GPU 直接扫描输出、持续负载与 DVFS，不将本轮结果扩大为全 GPU
适配完成。

后续本地排查已经定位到 GCC 下 union 的 shader key 初始化不完整，补丁与
`ram-03-afbc-key-fix` 候选镜像已准备好；本节以上仍为 ram-02 真机历史结果。
