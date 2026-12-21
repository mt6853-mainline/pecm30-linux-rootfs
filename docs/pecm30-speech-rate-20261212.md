# PECM30 IMS 语音：原机非蓝牙通话时钟（2026-12-12）

> 后续 [release-v7](pecm30-ims-session-20261212.md) 保留本页时钟配置，修正停用冲突。本文 v6 为历史候选。

原机普通听筒、扬声器、四极耳机、三极耳机路径的 modem PCM 目标为 **48000 Hz**，对应 speech info 字节 2 的值 3。旧开发包的 16000 Hz 是早期调试值，不应继续当作这四条路径的原机默认值。这里说的是 AP 与基带之间的音频通道，不是空口编码率，也不证明 IMS 已注册、呼叫已协商或设备已出声。时钟修正不解释 v24 的 IMS 注册失败。

## 原机依据与可复验范围

- `audio.primary.mt6853.so` SHA256 `f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`。本机 `AudioParamOptions.xml` 与 `AudioParamOptions_vext.xml` 均启用 `MTK_PHONE_CALL_FIXED_48K_SAMPLERATE` 和 `MTK_AUDIODSP_SUPPORT`，未定义 `MTK_PHONECALL_HWSRC_ENABLE` 或 `MODEM_PCM_SAMPLE_RATE`。三个来源由构建器分别固定哈希，仅构建显式空闲握手版时读原始输入，不随包分发 HAL 或 XML。
- `AudioALSASpeechPhoneCallController::open`（`0x1a5b9c`）内联选频，普通设备 1/2/4/8 均不进特殊分支。`0x1a6644` 的 `modemPcmOpen` 接收选中值；`0x1a47a8` 内的 HWSRC 改频受 `0x19eb9c` 控制，原机 DSP 选项使其返回 0。`routing` 和 `modemPcmStart` 也有同类分支。网络速率 `0x169718` 不是这里的 PCM 设置接口。
- `python3 -B scripts/test-pecm30-speech-rate.py -v` 使用原 ARM64 ELF 和重定位。执行 `open` 的选频段 `[0x1a6328,0x1a6558)`、驱动设置段 `[0x1a6738,0x1a675c)`，通过 `SpeechDriverNormal` 原虚表 `0x2b8708+16` 的槽 `+448` 进入 `0x170574`，读回 `driver+464`。另执行 `calculateSampleRate`（`0x217ac8`）交叉检查。中间真实硬件打开、Android 服务和时钟没有执行。AppOps 由对应 XML 模拟，DVT 及 `vendor.audiohal.all_dev_ble` 覆盖为 0。
- 两份选项 × 四条物理输出 × 两种 `controller+116` 取值均得 48000 和枚举 3。反例只在仿真内改变选项或输出：关闭固定选项得 32000，特殊设备 16 分支得 8000/16000，关闭 DSP 并开启 HWSRC 可使 MD 端改用 32000，开启 DSP 后此改写不再发生。没有对蓝牙、USB 或调试覆盖情形推广结论。

## Linux 侧修改

`scripts/pecm30-speech-platform.c` 对自动认领改用 `handset-nonbt-cold-idle`，拒绝旧自动策略、非 48000 值及四种输出以外的配置，失败在获取物理绑定之前。显式 `fixed-profile-bringup` 仍可用于四档调试，不自动认领。`cold-platform.configured-profile` 只显示配置来源、PCM Hz、设备和音量档，`negotiated-profile=false`。被动状态不发布已选路径。

`scripts/pecm30-speech-backend.c` 将同一值交给 PCM 和 speech info。`scripts/pecm30-speech-pcm.c` 要求精确设置并核对双向硬件参数，不允许就近选频。`linux/sound/soc/mediatek/mt8192/mt8192-dai-pcm.c` 的 Hostless Speech 与 PCM DAI 均使用含 48000 的速率集合，`mt8192-afe-control.c` 的 PCM 映射为 3。寄存器枚举与 speech info 各由独立证据确认。本轮未修改或重编内核。

离线后端在空闲 CLAIM 后沿四条路径分别载入 volume 0 的对应参数，核对 PCM 构造入参、路由目标、128 字节 `SPEECH_ON` 载荷的速率及外部设备字段，并走停止和退役。设备、传输和路由写入为测试替身，不能等同于实机双工音频。参数档 0 也不是已标定的安全响度或静音保证。

## 产物与结果

`out/pecm30-speech-rate-20261212/mm-v1/` 的 96 项源文件哈希和 ARM64 ELF 已核对，无未解析 PECM30 符号，相对上一版只有平台工厂 `.c/.h` 和 MM 平台桥 `.c` 改变。冷包位于 `out/pecm30-speech-cold-20261212/`，沿用 #304 `boot-v4`。

| 产物 | SHA256 |
| --- | --- |
| ARM64 插件 | `9bbed96a193175c6cb06f0de38ddcd05dc40a9915101c4331e6a5586d6b961b2` |
| `payload-v10` 被动，150 项 | `5c1051f1efb62381c1836c37d733bf68d4793bbbd79db63ad13bbacd473d2a59` |
| `payload-v11` 显式空闲握手开发版，151 项 | `589df5f0ccf6dc94491f2c3310627fff9bf4733bc8c669f22f484aa5884fa36f` |
| `release-v6` 仅接受被动 v10 | `b9314eb07053e885d7d272c61e908d5e5fc5ab2a143b92d0c212e4b37a65e2f9` |

两包都通过自包含验证，均 `deployment_eligible=false`。v10 仍为 `enabled=false`、`speech_port=0`。v11 是固定听筒、48000 Hz、volume 0 的开发配置，绑定只做空闲握手，不启动音频。用封包内入口反试 v11，在创建输出前因清单不匹配被拒。维护模板仍 `approved=false`。

本地证据 `artifacts/pecm30-speech-rate-20261212/verification.json` 汇总 17 套 114 项 Python 测试，含平台 9 组及后端 13 组原生用例，不重复累计嵌套测试。文件事务本轮跑 12 项常规测试、维护 11 项，未复跑先前的两个逐边界进程中断套件。未接入手机、访问原始 NV 或活动 COW、发实体 AT、重启、部署或测试短信、通话、联网。

后续仍需解决运行中输出选择、音量与静音的完成条件，以及故障会话退役。IMS 初始化和注册仍需独立核验，只有新的维护授权后才可按[两阶段维护约束](pecm30-speech-terminal-mm-20261212.md)复核源现场。不得热换旧会话或复用旧授权。
