# PECM30 原生 BOE 面板实测（2026-11-03）

后续配置更新：默认 DTS 已启用原生 DRM，并加入最高标称 90 Hz 模式和首轮
GPU 支持，见[后续实测记录](pecm30-gpu-bringup-20261103.md)。下文保留此前
native-15 阶段的测试条件与边界。

本记录针对 Linux 的 `boe,nt36672c`、MediaTek DSC/DSI 接管。
此前 simplefb 的可见控制台及 MFG 测试不计为原生面板适配成功。
设备只使用 `PECM30TEST000001`，通过 `fastboot boot` 启动 RAM 镜像，未刷分区。
测试文件位于 `out/device-tests/20261103-native-boe/`。

## 最终硬件验证

最终测试为 `native-15`，内核 `#49`；另一次完整回归为 `native-14`。
已完成内核首次接管、原生扫描、DCS 及 KMS 周期验证。

| 检查 | 结果 | `native-15/` 中的证据 |
| --- | --- | --- |
| 首次初始化 | 无手动寄存器修补，DCS `0x0a` 返回 `0x9c` | `dmesg-after-probe.log` |
| 实际刷新 | 180 个 vblank / 3.033256 s = **59.342 Hz** | `vblank-first.log` |
| KMS 休眠/唤醒 | 3 轮均重新初始化并读回 `0x9c` | `final-panel-cycles.log` |
| 周期后的刷新 | 180 个 vblank / 3.033257 s = **59.342 Hz** | 同上 |
| 背光 | 发送 64、1024、512，未报告传输错误 | 同上 |
| 内核日志 | 无 DSI 超时、DRM 错误或 RCU stall | `android-pstore-console.log` |
| 返回 Android | PECM30、正确序列号、`boot_completed=1`、动画停止 | `android-final-state.log` |
| boot/lk/lk2 | 与测试前哈希一致 | `android-partition-hashes.log` |

`native-14` 和 `native-15` 合计 6 次原生 KMS 休眠/唤醒均通过；较早的
`native-04` 也完成过 3 次，但当时仍有初次接管错误，不计入最终回归。
刷新率通过 MediaTek DRM 的 `DRM_IOCTL_WAIT_VBLANK` 实测。
静止画面时 DRM 会自动关闭 vblank IRQ，瞬时 IRQ 计数不增长不能作为停帧结论。

当前未配置 CMDQ 邮箱，日志有 `can't parse "mboxes" property`；使用 CPU
配置路径完成本轮验证。旧的 boot protocol、RTC 等启动警告不计为本轮已修复项。

无人值守期间没有肉眼确认图像、色彩或亮度变化；这些项目仍未验证。
上述周期也不包含偏压真正下电。

## 接管问题与修正

1. `native-01`：PHY 节点未启用，DSI 获取 `hs` 时钟失败；诊断 DTS 已更正。
2. MT8183 PHY 的模拟电源位和复位流程不适用于直接复用，现使用独立 MT6853
   PHY 实现，保留 LK 的阻抗校准值；尚未映射 MT6853 校准 efuse。
3. 原 DSI IRQ 对所有命令/帧中断无限等待 BUSY 清除。MT6853 视频模式不满足
   该假设，现仅对接收就绪执行 RACK，沿用其他 SoC 的旧处理。
4. 注册 DSI host 会同步触发面板绑定、DRM 绑定及初始化；IRQ 必须在它之前
   就绪。现提前注册 IRQ，并在请求 IRQ 前停止 LK 状态、屏蔽并清除旧中断。
5. MT6853 使用 DSI shadow bypass，并在面板准备时保持 LP-11，初始化完成后
   才开启高速时钟。DSC 使用自己的 shadow 和版本寄存器配置。
6. 首次接管的关键修正：停止 LK 视频后，必须等待其当前帧完成，再关闭 DSI
   时钟、重建管线。`native-12/13` 的日志确认视频状态从活动阶段回到 idle，
   首条 BOE 命令不再卡住。单独脉冲软件复位无法代替这个等待。
7. OVL0 继承了 LK 的外部背景输入选择，而 Linux 从 OVL0 开始。显式关闭
   首级的外部背景输入后，OVL 得以生成首帧并提交 Linux plane；这也是
   `native-14` 消除剩余 DRM 超时的关键修正。
8. 加入 MT6853 实际存在的 CCORR1，以 relay 模式通过，避免重复颜色变换。
   新增独立 MT6853 时钟表，包含 CCORR1/SPR0/CM0，移除 MT8186 时钟别名。
   mutex 清理 LK 的 `0x167f7` 后，为当前路径建立 `0x67f5` 及 DSI SOF/EOF。

完整路径为 OVL0 → RDMA0 → COLOR0 → CCORR0 → CCORR1 → AAL0 → GAMMA0 →
POSTMASK0 → DITHER0 → DSC0 → DSI0。DSC 参数生成器的 29 个输出寄存器与
本机 LK 快照一致。新增 MM/DSI/PHY 资料交叉核对的厂商源码版本为
`Osilvfe/android_kernel_oppo_mt6853@0322de2fcec98f0938b9475e1014eb8cb9ac64a3`。

## 电源边界

本轮诊断 DTS 关闭 chosen simple-framebuffer，并启用原生显示组件及
`boe,nt36672c`。默认产品 DTS 仍保持原生管线关闭。

首次原生测试刻意保持 LK 偏压：GPIO137/138 为 always-on fixed regulator，
I/O 轨继承 LK，复位为 GPIO86 active-low。GPIO41 在 Android 实测为输入低，
没有将其作为猜测的电源使能引脚。

因此上述 KMS 周期覆盖复位、初始化、休眠与 DCS，不包含偏压真正下电。
LK 选择 OCP2130，Android 客户端在物理 `11f00000.i2c` 的 `0x3e`；
OCP2130 regulator 与 I/O 供电映射仍需接续适配。

## 本地验证

- `scripts/test-pecm30-boe-panel.py`：实际 C 面板函数、原始 LK 80 项事件、
  77 个写入失败点、3 个供电失败点、DCS 状态读取失败及 4 种无效状态、背光。
- `scripts/test-pecm30-dsc.py`：实际编码器参数生成器对照 29 项 LK 寄存器，
  无效几何/参数拒绝，UBSan/bounds。
- `scripts/test-pecm30-mipi-phy.py`：实际 PHY 回调，9 个速率边界、1107 Mbps
  PCW `0x55276276`、断电状态及保留校准值，UBSan/bounds。
- `scripts/test-pecm30-dsi-irq.py`：实际 IRQ 函数在永久 BUSY 情况下仍返回，
  命令/帧/读中断唤醒及其他 SoC 旧行为；实际接管函数等 LK 帧结束后才关闭
  时钟，超时正确撤销时钟引用。
- ARM64 `W=1 Image mediatek/mt6853-pecm30.dtb` 构建通过；每个实验目录保留
  Image、DTB、config、tracked diff、untracked 源文件快照及 SHA-256 manifest。
- 最终本地测试日志为 `out/pecm30-native-20261103-validation.log`；
  最终构建为 `out/pecm30-native-final-build.log`。新 C 驱动的 checkpatch
  为 0 errors / 0 warnings，见 `out/pecm30-native-checkpatch.log`。
- 新增/更新 binding 通过 `dt-doc-validate`；未声称整个 MT6853 设备树通过
  全量 schema 校验。头文件按用户要求使用 `// SPDX`，保留该显式格式。

## 产物与接续点

已验证的 RAM 镜像为 `native-15/boot.img`，SHA-256：
`a816edfa114e8f11c0497f9691581ba425108ad4388c557d307d764e80779b1b`。
该镜像在 240 秒停止喂狗，由硬件看门狗复位回 Android；仅用于短时测试。
软件关机可能在 DRM 错误时耗时过长，因此使用看门狗的新版镜像不再同时发起
软件 reboot，避免设备 shutdown 提前关闭硬件兜底。

最终 boot SHA-256 为
`583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550`；
lk/lk2 均为 `cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15`。
临时 NetworkManager 配置 `pecm30-native-test` 已删除。修改未提交，保留工作树。

后续应完成 OCP2130 偏压与 I/O 供电映射，再做真正断电/上电及肉眼图像检查。
默认产品 DTS 继续保留 simplefb，原生面板测试使用独立诊断 DTS，不能将测试中
继承 LK 电源的方式当作完整供电适配。
