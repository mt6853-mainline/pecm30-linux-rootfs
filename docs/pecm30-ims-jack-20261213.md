# PECM30 IMS：建立媒体时按有线插孔选择语音配置（2026-12-13）

接 [前缀启动检查](pecm30-ims-prefixgate-20261213.md) 与 [原机非蓝牙 PCM 时钟](pecm30-speech-rate-20261212.md)。原候选只按冷配置的固定输出选择语音参数、描述和路由，即使两次建立媒体间耳机状态变化也不重新选择。这里新增显式策略，不改变被动默认值，不改原固定策略或桌面媒体服务。

## 选路

- #304 的声卡 `mt6853mt6359` 实际导出 `iface=CARD` 的 `Headphone Jack` 和 `Headset Mic Jack`。只给 `amixer cget` 传名称未找到，显式指定 CARD 后读到两项只读单值 BOOLEAN，均为 off。`MIXER` 层的 `Headphone Jack Switch` 与 `Headset Mic Switch` 是路由开关，不能代替插孔状态。`scripts/pecm30-speech-pcm.c` 通过已发现声卡的独立硬件控制句柄按名称查找，核对卡号、接口、类型、只读属性和返回标识，不固定 numid。按耳机、麦克风、麦克风、耳机顺序复读；拒绝不一致、只有麦克风、缺项或错误读数。复读不代表硬件去抖或原子快照。
- `scripts/pecm30-speech-platform.c` 增加 `handset-wired-cold-idle`，只接受 48000 Hz、基础设备 1 和参数档 0，逐项检查池中 1/4/8 三套配置。档位 0 不是静音保证。条件不满足不自动回落；冷认领时不打开音频。已配置的基准设备仍是 1，非网络编码协商信息。
- `scripts/pecm30-speech-backend.c` 要求已有空闲通道，在每次参数复制前重新选择：无插头为听筒和机身麦（1），仅耳机为三极和机身麦（8），两项都有为四极和耳机麦（4）。同一选择驱动参数、128 字节描述、路由及检查点，不选扬声器。取得媒体所有权后、发 ON 前、解除静音前以及活动健康检查时复核；发现变化走既有故障收声与保留意图流程，不在途强切、不重播。活动阶段仅周期检查，不保证瞬时检测；完整的不中断热切路及扬声器手动选择仍待实现。

## 证据和限制

`artifacts/pecm30-ims-jack-20261213/` 中 `jack-card.log` 与 `probe.log` 是真实手机只读结果。`out/pecm30-ims-jack-20261213/probe.c` 使用候选 PCM 源，手机沙箱仅映射 `controlC0`，未映射 PCM 或基带设备；读得卡 0、Hostless 21、输出 1。没有验证实物三极/四极或音频。`counts.json` 为本地 13 套 103 项最外层结果；PCM 模拟器覆盖只读和异常输入，后端模拟复用同一通道按 4→8→1 逐次建立及五个变化/故障边界；平台使用实际参数池。`platform-order-before.log` 中先跑的缺失退役回执反例保留了意图，使后续正例被拒，改为最后运行反例，未放宽门禁。五项 `phone-*.log` 为手机独立 MM、总线与虚拟端口装载，均 `registered=false`，非业务验证。

`out/pecm30-ims-jack-20261213/stage-v1` 为 29 项私有候选，98 项源仅变化 PCM、后端各 `.c/.h` 与平台 `.c`。插件 `9fc972445c990e24a10b38cef889a4817b8737839ed31f4c9ec28a5c63f54dd6`，delta `1f018a3b8183dbd5324ff2f405a26eff12d37d3d9003ee6b069eaf036ce63990`，bundle `f39b0165dc135af51f210009a580b5877ee313eb889f7c3617046c06addfcfd8`。仅包含策略实现，未启用 speech 端口、未安装启用配置。本次核对原机密钥、序列号、启动代次、74 项文件、意图和原始 NV 只读与全量哈希；12 月 11 日现状备份八项通过，不代表实验前备份。#304 未注册、旧 DMA 仍运行，无有序停机入口；没有刷写、重启、热换、合并 COW 或进行真实注册、通话、短信和蜂窝联网。仍须独立冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 复核。

```sh
python3 -IB scripts/test-pecm30-speech-pcm.py -v
python3 -IB scripts/test-pecm30-speech-backend.py -v
python3 -IB scripts/test-pecm30-speech-platform.py -v
python3 -IB scripts/build-pecm30-ims-incoming.py --jack --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --jack
```
