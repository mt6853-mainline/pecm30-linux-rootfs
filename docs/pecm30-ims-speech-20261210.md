# PECM30 IMS 通话音频内核准备（2026-12-10～11）

## 状态

> 2026-12-11续作：已还原inline speech/CCCI编解码与MD Alive握手，原厂二进制对照通过，
> 仍未接入实际音频端口或部署。启动58字节q0/ch4包已确认为MD Alive，应答是`0x2FA0`，不是echo。
> 详见[speech协议与握手续作](pecm30-ims-speech-protocol-20261211.md)。以下保留内核准备阶段记录。

已本地补齐 Hostless Speech 前端、PECM30 的 PCM2 后端和非 memif 指针保护，完成离线
测试及 ARM64 对象/AFE 组合对象构建。**未部署或加载，没有拨号、播放声音或通话音频验收。**
媒体扬声器/听筒/麦克风可用的旧实测结论不扩展为 VoLTE/VoNR 通话音频可用。

## 原厂依据与实现

参考只取自用户仓库 `Osilvfe/android_kernel_oppo_mt6853` 的既有 commit
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`，五个原始文件保存在
`reference/mt6853-ims-audio/`，来源和哈希见其 README。原厂 MD1 对应 PCM2，主线现有
mt8192 PCM 驱动已有匹配寄存器、MD1 widget 和底层路由，无需另写一套 PCM 驱动。

- `mt8192-afe-common.h` 在 TDM 后追加 speech DAI，不改变旧 DAI 编号；
  `mt8192-afe-pcm.c` 注册新增子 DAI。
- `mt8192-dai-pcm.c` 仅在 `mediatek,mt6853-audio` 注册 Hostless Speech DAI，
  引入原厂16条 MD1/ADDA/PCM2 路由；启动只设置 hostless runtime 和整数 period 约束，
  正确传递错误，没有 AP 音频 DMA/周期 IRQ 或自动开流。
- `mt8192-mt6359-rt1015-rt5682.c` 只在 PECM30 声卡追加动态 `Hostless_Speech` FE
  和无 PCM 设备的 `PCM 2` BE，保留旧媒体设备顺序及其它 mt8192 声卡定义。
- `common/mtk-afe-platform-driver.c` 的 PCM pointer 在索引 memif 之前检查 DAI 范围，
  防止新 hostless/non-memif ID 越界；有效媒体 memif 的指针算法不变。

## MD speech 控制仍待实现

本机原厂 vendor EROFS 中的 `audio.primary.mt6853.so` 已静态分析，SHA256 为
`f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`；未执行二进制。
IDA 的真实 vtable 定界确认：

- `SpeechOnByApplication`（`0x16c620`）构造128字节 speech info，经 `sendPayload`
  （`0x1668bc`）发送编号12064；`SpeechOffByApplication`（`0x16cac8`）经
  `sendMailbox`（`0x16686c`）发送12065，且检查 on/off application 配对。
- 这些是本机音频 HAL 中实际传给 speech 消息封装的参数，**不是 AT 命令或已经可直接
  写入 CCCI 的完整 wire 格式**。底层队列/传输、应答及语音参数同步尚未还原完整。
- 只加 ALSA 路由不足以实现 MD speech。还需要真实呼叫事件驱动的开关/应答、增益/静音、
  参数、codec/VoiceCall UCM 和异常清理；目前没有新 VoiceCall UCM 或通话音频控制器。

## 验证与证据

`scripts/test-pecm30-speech.py` 的3项 Python 检查通过，提取实际 C callback 的4组测试在
ASan/UBSan 下通过：原厂路由一致性/控件存在性、旧 DAI/媒体序号不变、平台门控/分配失败、
startup错误传播、hostless/负数/极大ID不访问memif、旧媒体指针64帧和寄存器读错误处理。

隔离输出 `out/pecm30-ims-speech-20261210/kernel-out/` 从匹配 #303 的
`out/second/.config` 准备，release为 `7.3.0-00055-g3eb8974ab7f6-dirty`。
四个修改对象及完整 `snd-soc-mt8192-afe.o` 在 ARM64 `W=1` 下构建通过，无告警。
没有完整 kernel image、最终 `.ko`/modpost 或整包部署验证；不使用不匹配的 `out/first`。

五个文件修改前的精确脏工作区状态、相对该状态的补丁、源码归档、原机 HAL、IDA 原文、
测试/构建日志、对象身份和 SHA256SUMS 均保存在
`artifacts/pecm30-ims-speech-20261210/`，目录700/文件600。没有提交、覆盖旧改动或使用 `/tmp`。
