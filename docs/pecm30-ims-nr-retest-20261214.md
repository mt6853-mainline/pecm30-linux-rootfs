# PECM30 NR 下 Stop/复位/自动注册闭环复测（2026-12-14）

修好 dpmaif RA 槽与助手 ESTALE 处理之后，在 **5G NR** 上把 `Stop` → 硬复位 → 开机自动注册整条闭环重跑一遍。

## 1. `Stop`（NR，boot `ef5532a5…`）

`Ims.Stop` 返回：

| 字段 | 值 |
| --- | --- |
| `mode` | `stopped` |
| `registered` | `false` |
| `active-services` | `0` |
| `engine-off-proved` | `true` |
| `transport-verified` | `true` |
| `private-interface-withdrawn` | `true` |

现场：`lsmod` 无 `pecm30_dpmaif`（0）、`/run/netns` 空（0）、`ims_speech_state=claimed-idle`、
`speech_online=Y`、`speech_fault=0`、`md_exceptions=0`、`ims_stop_stage=0`、`ims_stop_error=0`，
基带仍 `access tech: 5gnr` / `home` / `attached`（停用不拆驻网）。

## 2. 硬复位 + 自动注册（boot `2fdb8054-ab8c-4959-957c-03b0d8bdb8cb`）

`sync` → SPM 复位（`0x10007000+0x14 = 0x1209`）→ adb → `reboot bootloader` → `fastboot boot normal.img`（不刷分区）。
开机后 `pecm30-ims-boot-register.service` 一次成功：

```
receipt: ready.access=16384 (LTE)  registered=true  services=5  access_technologies=16384
随后（同一 boot）: access tech: 5gnr   registration: home   packet service: attached
IMS: mode=registered  active-services=5  private-interface-mtu=1500
loader: ims_speech_state=claimed-idle  speech_online=Y  speech_fault=0  md_exceptions=0
        rpc_lhif_requests=1  ims_stop_stage=0
```

**附带证据**：这次 `Start` 时在 LTE（`ready.access=16384`），注册过程中网络切到 NR，**注册没有再被 RAT 切换打断**
（`mode=registered` 一直保持），说明本轮 RA 槽/重试修复对启动窗口内的 RAT 变化同样有效。

## 3. 语音链路就绪复核（同一 boot）

| 项 | 值 |
| --- | --- |
| `voice-available` / `sms-available` | `true` / `true` |
| `speech-audio.backend-attached` | `true` |
| `cold-platform.state` | `claimed-idle` |
| `phase` / `audio-ready` | `idle` / `false` |
| `/etc/pecm30-speech.ini` | `enabled=true`、`handset-wired-cold-idle`、48000 Hz、`output-device=1`、`volume=0`、`catalog-sha256=9132e134…` |
| `/usr/lib/pecm30-speech/parameters` | 29 项，`catalog.ini` = `9132e134…`（与 ini 一致） |
| WirePlumber 门 / 媒体目录 | 模块在位；`/var/lib/pecm30-speech-media` = `root:audio 2750` |
| `Modem.Voice` | `emergency only: no`，`ListCalls` = `ao 0`（空闲） |
| 观察器 | `/var/lib/pecm30-ims-callwatch/pecm30-ims-callwatch.py`（root 0700） |

即：**语音前置条件与 `docs/pecm30-ims-calltest-runbook-20261214.md` 一致，随时可拨。**

## 4. 证据

`artifacts/pecm30-ims-nr-stop-20261214/`（0700/0600 + `SHA256SUMS`）：
`stop-result.txt`、`state-after-stop.txt`、`after-reboot-nr.txt`、`voice-readiness.txt`。
