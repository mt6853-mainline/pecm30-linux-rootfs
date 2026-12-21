# PECM30：IMS 语音通话实机验收（2026-12-14）

接 [通话实测手册](pecm30-ims-calltest-runbook-20261214.md)。本文只记录**已实测**的结果：
首通来电接听 → 语音通道启动 → 听筒可闻 → 挂断 → 释放状态复核，以及本轮为通过而做的唯一修复。

## 1. 结论

- 来电（`+ECPI: 1,0,…`）、接听（`ATA` → `+ECPI: 1,132/6`、`+ESPEECH: 1,4,0`）工作；
- `speech-audio.phase` 走完 `idle → starting → active`，`audio-ready=true`，`call-id=1`、`transaction-id=1`；
- 用户确认**听筒能听到声音**（下行已证实；上行"对方是否听到"未单独记录）；
- 挂断后释放路径干净：`phase=idle`、`audio-ready=false`、`call-quiet-known=true`、无 cleanup 警告、`md_exceptions=0`。

## 2. 首通失败与修复：`ProtectHome` 遮蔽 `/run/user`

12:00 UTC 首通（boot `321b55dc…`，MM 4537）能建立通话，但语音通道启动失败：

```
<wrn> [modem0] couldn't setup in-call audio channel: Open trusted runtime parent: Permission denied
GetStatus speech-audio: phase=faulted  audio-ready=false  operation-generation=1  call-id=0
  failure="Open trusted runtime parent: Permission denied"
```

根因（`scripts/pecm30-speech-session.c:225`）：

- `/usr/lib/systemd/system/ModemManager.service` 带 `ProtectHome=true`；systemd 262 用
  `/systemd/inaccessible/dir`（`d---------`）覆盖服务 mount namespace 里的 `/run/user`；
- MM 以 root 运行但 `CapPrm/CapEff/CapBnd=0x2210c0`（SETUID/SETGID/NET_ADMIN/SYS_RAWIO/SYS_ADMIN，
  **无 CAP_DAC_OVERRIDE**），`open("/run/user", O_RDONLY|O_DIRECTORY)` 得 EACCES；
- logind 侧一切正常：session 1 为 `seat0`、`Type=wayland`、`Class=user`、`Active=yes`，
  `/run/user` 为 `drwxr-xr-x root:root`，`/run/user/1000` 为 `drwx------ alarm:alarm`；
- 对照（`systemd-run` 瞬时只读）：仅 `ProtectHome=yes` 即可复现 `d---------`；`ProtectHome=read-only`
  下两目录原样可见；`BindReadOnlyPaths=/run/user` **不能**覆盖 ProtectHome 的遮蔽；
  `ProtectSystem`/`PrivateTmp`/`NoNewPrivileges` 单独均无此效果。

修复只改一行 systemd 配置并重钉清单：

| 资产 | 修复前 | 修复后 |
| --- | --- | --- |
| `.../ModemManager.service.d/40-pecm30-ims-stop.conf` | `56e9f5fe…` | `7a51b1046825a72b370f6ee5410ca273cb9d94617ee0336acc5a1411804297d3`（新增 `ProtectHome=read-only`） |
| `/var/lib/pecm30-radio-startup/bundle.json` | `0081a623…` | `d282f65317fb05fffc942e82ec90f2b99695d18b25fa5a5e6d3ff68a6db47e77` |

- 部署脚本（设备）`/var/lib/pecm30-ims-audio-ns-20261214/deploy.py`，`sha256=8e62be2dfb9b87470331234fad19352e5147ee47f9c81073272575824a03e4b4`；
  备份在该目录 `before/`（`SHA256SUMS.before`，root 0700 / 0600）。
- 未改插件、`ProtectSystem=yes`、`NoNewPrivileges=yes`、`PrivateTmp=yes`、能力上限（仍 `cap_setgid cap_setuid cap_net_admin cap_sys_rawio cap_sys_admin`）；
  `/home`、`/root` 仍是只读。未动分区、NV、USB 角色。
- `systemctl daemon-reload` 后 `ProtectHome=read-only` 生效（`systemctl show` 已核对）。

复位后验证（本次流程照旧）：
`/dev/mem 0x10007014=0x1209` → adb → `fastboot boot out/pecm30-ims-early-20261213/boot/normal.img`；
新 boot `338b8870-389b-413a-9a80-3ef05c7583bb`，自动注册 `registered=true services=5 voice-available=true`，
`phase=idle`、`cold-platform=claimed-idle`。
在 **MM 的 mount namespace + 相同能力集**（`nsenter -t <MM> -m -- setpriv --bounding-set=…`）下运行只读诊断：

```
CapEff/CapBnd 00000000002210c0
{'state': <'ready'>, 'session-id': <'1'>, 'uid': <uint32 1000>, 'leader': <uint32 397>,
 'runtime-validated': <true>, 'socket-validated': <false>, 'transport-authenticated': <false>, 'audio-ready': <false>}
```

## 3. 通话实录（boot `338b8870…`，MM 4589，插件 `f941e4d1…`）

| 时刻 (UTC) | 事件 |
| --- | --- |
| 12:09:25 | `+ECPI: 1,0,…` → `Call/0` ringing-in；自动接听发 `ATA` → 基带 `+CME ERROR: 100` → `Call/0` terminated(error) |
| 12:09:26 | `+CRING: VOICE` + 第二个 `+ECPI: 1,0,…` → `Call/1`；`ATA` → `OK`；`+ECPI: 1,132` / `+ESPEECH: 1,4,0` / `+ECPI: 1,6` → **call accepted，ringing-in → active** |
| 12:09:29 | `speech-audio.phase=starting`（观察器 `call-1208.jsonl`） |
| 12:09:30 | `modem is now in-call state`（无 `couldn't setup in-call audio channel`） |
| 12:09:32 | `phase=active`、`audio-ready=true`、`call-id=1`、`transaction-id=1`；loader `speech_tx_packets=2`、`speech_rx_packets=5`、`speech_online=Y`、`speech_fault=0`、`md_exceptions=0` |
| 12:09:33 | 呼叫建立轮询停止（`no calls being established`） |

用户确认能听到声音。观察器另有 `calls[0].State=4(active)`、`registered=true`、`services=5`、`voice-available=true`。

**小插曲**：第一次 `ATA` 被基带 `+CME ERROR: 100` 拒绝（在第一个 `+ECPI 0` 后约 0.3 s 发出），随后 `+CRING`
再到来，第二次 `ATA` 成功。本轮未改插件；自动接听脚本对两次 Call 对象各发了一次 `ATA` 只是放大该现象，
真实来电界面同样可能遇到"首 ATA 被拒后需重试"。

## 4. 挂断与释放（12:14:02 UTC）

`busctl … Call/1 Hangup`：

```
12:14:02 <inf> [modem0/call1] processing user request to hangup voice call...
12:14:02 <msg> [modem0/call1] call state changed: active -> terminated (terminated)
          gsmtty2: +ESIPCPI: 1,0,0,7,"User ends call"      gsmtty2: +ESPEECH: 0,4,0
12:14:02 <dbg> [modem0] cleaning up in-call state...
12:14:03 <dbg> [modem0] reported 0 ongoing calls
12:14:06 <dbg> [modem0] cleaning up in-call ports context
12:14:06 <dbg> [modem0] removing voice in-call unsolicited events handlers in gsmtty1/gsmtty45
12:14:06 <dbg> [modem0] modem is no longer in-call state
```

（上一轮 failed-start 时的 `<wrn> couldn't cleanup in-call audio channel: Speech lifecycle is disposed, faulted…`
**未再出现**。）

释放后状态：

| 观测 | 值 |
| --- | --- |
| `speech-audio.phase` / `audio-ready` | `idle` / `false` |
| `call-quiet-known` | `true` |
| `transaction-id` / `operation-generation` | 2 / 2（stop 事务） |
| `backend-attached` / `normal-channel-release-supported` | `true` / `true` |
| 语音意图日志 `/var/lib/pecm30-speech-owner/intent` | `phase='call-idle'`、`sequence=15`、`expected-call-id=1`、`expected-transaction-id=2`、`kernel-phase=0`、`kernel-flags=3`、`last-ack-id=44833`（12:14:06.5） |
| loader | `speech_fault=0`、`md_exceptions=0`、`ims_stop_stage=0`、`speech_online=Y`、`speech_tx=3`、`speech_rx=6`、`speech_released=N` |
| `ims_speech_state` | `unconfirmed`（**预期**：真实通话后既不是首次 `claimed-idle`，也还没做 owner RELEASE→`retired`；见 20261213 文档） |
| `ims_speech_owner` | `held-v1 1 1 1 2 0 3 0 44833`（通道仍由原 owner 持有，正常空闲待下一通） |
| 注册 | `registered=true`、`services=5`、`voice-available=true`、`sms-available=true` |

挂断后两个已终止的 Call 对象按 MM 默认语义仍留在 `Modem.Voice.Calls`（State=7）；随后用
`Modem.Voice.DeleteCall` 逐个删除，`Calls` 与 `ListCalls` 均回到 `ao 0`（空闲态）。

## 5. 边界

- 未复测第二通（可重复性）、未测 VoNR 通话，未开普通移动数据。
- `speech_released=N` / `channel-retired=false`：owner RELEASE 只在整段停机退役时发生（`backend_retire`），不属于单次通话释放。
- 观察器窗口 240 s（12:08–12:12）没覆盖 12:14 的挂断，挂断数据来自 `journalctl` + `GetStatus` + `intent` 读取。
- 本轮结束已把 MM 日志级恢复 `INFO`（中间调试期为 `DEBUG`）。
- 证据：`artifacts/pecm30-ims-calltest-20261214/`（`01…05` + `call-1208.jsonl`，0600/SHA256SUMS）。
