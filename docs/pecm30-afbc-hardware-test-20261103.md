# PECM30 AFBC 修复真机复测（2026-11-03）

`ram-03-afbc-key-fix/boot.img` 已通过 PECM30 `PECM30TEST000001` 的硬件
FBO 回归。全程 `fastboot boot`，没有刷写分区。此次明确使用
`PAN_MESA_DEBUG=` 或 `trace` 开启 AFBC，未使用 noafbc 绕过。

## 结果

| 项目 | 结果 |
| --- | --- |
| 连续独立进程测试 | 16 轮、192 帧、786432 个 RGBA 像素全部匹配 |
| 本轮全部 GPU 测试 | 19 轮、228 帧、933888 个像素全部匹配 |
| 真机 renderer | Mali-G57 (Panfrost)，EGL 1.5，OpenGL ES 3.1 Mesa 24.3.0 |
| AFBC trace | 13 个批次 dump，包含 12 个 AFBC 渲染目标和 AFBC 读回源 |
| 错误 alpha 缩放 | 所有 dump 均未出现错误的 POPCOUNT/覆盖率缩放指令 |
| GPU 空闲关断 | 驱动保持加载，MFG0/1/2/3/5 全部关闭 |
| 连续测试中的挂起时间 | 增加 18370 ms，后续每次渲染均可恢复 |
| 原生标称 90 Hz 并行测试 | KMS 和 GPU 均返回 0，实测 88.855 Hz |
| 恢复原始显示模式 | 实测 59.349 Hz，DCS 读回 0x9c |

全部 19 轮包括首轮、连续 16 轮、trace 一轮和并行 KMS 一轮。
trace 按 GPU 批次输出，一个批次可以有多个作业，不能按每帧固定两个文件
推算总数。`afbc-trace-validation.json` 保存逐文件检查结果。

GPU 空闲时 SPM 两组状态均为 `0xf81d0b41`，与 MFG 掩码 `0xbc` 相与均为 0；
mfgpll/top_mfg/mfg_bg3d 的 prepare/enable 引用均归零。未观察到 GPU job/MMU
fault、GPU 超时、DSI 超时或内核崩溃。MMU 中断的正常按需映射不计为故障。

用户曾报告“花屏”，进一步回忆为竖向纯色色条，与该原生 KMS 测试输出的
红、绿、蓝、白、灰、黑六条竖向色条一致。保留该反馈，不将 KMS ioctl 或
vblank 成功扩大为完整图像质量已验证。

## 独立记录的 USB 问题

尝试上传旧 Gallium 库以做同次启动对照时，TCP 大文件上传超时，RAM 文件
只收到 1786832 字节。内核出现 3 次 `mtu3 RX 2 Length error`。不完整文件
已删除，**没有加载旧库，本次没有完成旧库对照**。随后控制 shell、全部
AFBC 回归和日志下载正常完成。该 USB 接收问题尚未修复。

## 产物与返回状态

原始证据：`out/device-tests/20261103-gpu/ram-03-afbc-key-fix/`，其中：

- `afbc-first.log`、`afbc-fixed-repeat.log`、`afbc-trace.log`、
  `afbc-and-panel90.log` 为像素及并行结果。
- `afbc-fixed-trace.tar.gz` 和 `afbc-fixed-traces/` 为完整真机命令流。
- `initial-state.log` 核验实际 Gallium 库哈希，`final-hardware.log` 和
  `kernel-stream.log` 保存时钟、电源、中断和内核日志。
- `android-before.log`、`android-after.log` 的 boot/lk/lk2 哈希逐项一致。
  看门狗已返回 Android，boot_completed=1，启动动画 stopped。
- `validation-state.json` 为机器可读结果。临时网络配置和主机日志进程已清理。

诊断环境 builder 已恢复 AFBC 默认开启，仍可显式设置 `noafbc` 作对照。
新打包镜像为 `ram-04-afbc-default/boot.img`，SHA-256：
`ccc3eb84a8ea7e859fca72a0d9421c95cedf7b137e2544b7500c686433361e74`。
它仅改变 wrapper 的默认环境与对应 manifest，尚未再次启动；内核、GPU 模块
及已实测的 Gallium 库相同，仍有 360 秒停止喂狗的测试返回计时。

常规 `artifacts/boot-mainline.img` 保持原哈希及 GPU 禁用状态。本轮只验证
390 MHz 下的 64×64 FBO shader/AFBC 回归；GPU 直接扫描输出、桌面合成、
持续负载、DVFS 和系统休眠仍需继续适配与验证。
