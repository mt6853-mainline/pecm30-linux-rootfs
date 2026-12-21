# PECM30 IMS 通话实测准备（2026-12-14）：部署态语音链路就绪 + 只读观察器

本文只描述**当前部署态**与待执行的一次通话实测方法；不含未部署改造。目标：验证 VoLTE 呼叫能否建立并出声。

## 1. 部署态的语音链路现状（实测证据）

`GetStatus` + loader 参数（boot `31bdca86-56f9-431e-b440-60c692eee2b5`，插件 `ec1bd309…`）：

| 观测 | 值 | 说明 |
| --- | --- | --- |
| `mode` / `services` | `registered` / 5 | IMS 已注册，语音+短信服务位 |
| `voice-available` | `true` | MM 语音能力已开放 |
| `speech-audio.backend-attached` | `true` | 语音后端已绑定（不是 passive） |
| `speech-audio.cold-platform.state` | `claimed-idle` | 冷平台已认领空闲语音端口 |
| `speech-audio.phase` / `audio-ready` | `idle` / `false` | 空闲，等呼叫驱动 |
| `speech-audio.call-id` / `transaction-id` | `0` / `0` | 尚无通话事务 |
| loader `ims_speech_state` | `claimed-idle` | 与平台一致 |
| loader `speech_online` / `speech_fault` | `Y` / `0` | 语音端口在线、无故障 |
| `/etc/pecm30-speech.ini` | `enabled=true`、`policy=handset-wired-cold-idle`、`sample-rate=48000`、`output-device=1`、`volume=0`、`catalog-sha256` 与参数集一致 | 冷策略随耳机插拔跟随 |
| WirePlumber 门 | `libwireplumber-module-pecm30-speech-media-gate.so` 已装；`/var/lib/pecm30-speech-media` = `root:audio 2750` + `owner.lock 0640` | 媒体门禁与所有权锁就位 |
| 媒体目录 | `/usr/lib/pecm30-speech/parameters` 29 项（`catalog.ini` `9132e134…`） | 参数集齐全 |

即：**注册、语音服务位、MM 语音接口、语音后端绑定、空闲认领、参数集、媒体门禁都在位**，
唯一没做的是"真的打一通电话"。manifest 里的 `voice_audio_implemented=false` 描述的是构建候选的元数据，
不代表部署态的 `claimed-idle` 绑定；以本表实测为准。

模块 PCM 是 **hostless 直连**（`arecord -D hw:0,11` 打不开，报 `Invalid argument`），
所以通话音频只能靠**耳朵听**判断，没有可读的用户态回环。

## 2. 只读观察器

`scripts/pecm30-ims-callwatch.py`（设备上 `/var/lib/pecm30-ims-callwatch/pecm30-ims-callwatch.py`，`root 0700`）：

- 只读：`GetStatus`、`Modem.Voice.Calls`（只记状态/方向，**不记号码**）、loader 参数、`dpmaif`/netns 存在性；
- 不拨号、不应答、不写 AT、不碰 NV/DMA；
- 输出 JSONL（`0600`），每 1 s 一条，`--seconds` 控制时长。

用法（通话期间在主机侧跑）：

```
ssh alarm@192.0.2.159 'sudo -n env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB \
  /var/lib/pecm30-ims-callwatch/pecm30-ims-callwatch.py --seconds 90 --out /var/lib/pecm30-ims-callwatch/call.jsonl'
```

## 3. 实测协议（一次通话，约 20 秒）

1. 我先起观察器（90 s 窗口），告诉你"可以拨了"。
2. 你从**另一部手机拨入**这张卡（或指示从目标机拨出到指定号码）；不用开免提，正常听筒即可。
3. 接听保持约 15–20 秒，期间我会看：`calls[].State` 是否 `active`、`speech-audio.phase`
   是否 `starting → active`、`audio-ready` 是否 `true`、`call-id/transaction-id` 是否非 0、
   `ims_speech_state` 是否离开 `claimed-idle`。
4. 挂断后观察 `phase` 是否回到 `idle`、`audio-ready=false`、loader `speech_released` 语义正确、`md_exceptions=0`。
5. 说明：VoLTE 走专用承载，不消耗普通数据；不录音、不外发短信、不开移动数据。

**判成功**：能听到声音（双向至少一方可辨）且观察器出现 `phase=active`、`audio-ready=true`、`calls=active`。

**立即中止并复位**：`md_exceptions` 或 `speech_fault` 非 0、`ims_stop_stage` 非 0、观察器里 `mode` 变 `faulted`、
基带掉注册；复位后开机自愈会自动重新注册（已连续 5 次成立）。

## 4. 可能的失败点与后续

1. `phase` 停在 `idle`、`calls=active` 但 `audio-ready=false` → 生命周期 start 没有从呼叫状态触发（插件语音桥未拿到 call audio setup 回调）；
2. `phase=starting` 超时 → speech ON 事务未完成（ACK 门禁）；
3. 有 `phase=active` 但听不到声 → 路由/输出设备或音量档（`output-device=1`、`volume=0`）需要实测标定；
4. 基带侧异常 → 停用/复位，收集 `dmesg` 与 `ims_stop_*`、`md_exceptions`。

任一项失败都会按上表给出**具体位置**，再据此改代码或参数，而不是笼统"通话不可用"。
