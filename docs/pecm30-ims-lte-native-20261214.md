# PECM30：LTE(VoLTE) IMS 实机注册与本轮三处阻塞修复（2026-12-14）

接 [停用故障](pecm30-ims-stop-fault-20261214.md)。上一轮 `Stop` 后基带异常、设备失联；本轮先恢复设备，
再定位两个新阻塞（死启动遗留语音意向、厂商 Android 改写原始 NV 导致固定哈希门禁失效），
最后用原生 D-Bus 路径在 **LTE** 上完成 IMS 注册。全程未刷分区、未切 USB 角色、未写原始 NV、
未启普通蜂窝数据、未发短信或拨号。

## 1. 现场恢复

- `systemctl reboot` 在故障态落到 Android recovery；改用 TOPRGU 软复位（`0x10007014 <- 0x1209`）
  进入 Android，再 `adb reboot bootloader` + 按序列号 `fastboot boot out/pecm30-ims-early-20261213/boot/normal.img`
  （`12ffc76b…`，未刷入）回到 Linux。
- 恢复后核对：内核 `7.3.0-00055-g3eb8974ab7f6-dirty`、`/sys/kernel/notes` `7134d375…c33c`、
  `md_exceptions=0`、`svc_irq_fault=0`、四项服务 active、NRestarts 全 0、插件 `9bc93bb4…`、
  WLAN 默认路由、无普通承载。原始 NV 五块只读，`nvram` 与既有基线逐字节一致。

## 2. 死启动遗留的语音意向（新故障根因）

故障启动崩溃时 MM 未能退役语音通道，`/var/lib/pecm30-speech-owner/intent` 残留旧绑定的意向。
冷语音平台明确拒绝任何已存在的意向（`Cold speech refuses an existing or interrupted owner intent;
no automatic adoption`），因此新启动的 `ims_speech_state` 停在 `unconfirmed`，所有 IMS 前置门禁
（`claimed-idle`）都无法通过——表现为“设备正常但 IMS 一律拒绝”。

- 新增 `scripts/pecm30-speech-intent-reconcile.py`：只接受**异启动**意向；校验 journal `root:0700`、
  `intent root:0600` 单链接、`owner.lock` 空且 `flock` 可取、记录为 `channel-idle`/无通话（**2026-12-14 更新**：真实通话结束后为 `call-idle` + 尾部 `route-before-write`，现已支持，见 `docs/pecm30-calls-app-20261214.md` §5.7）、
  旧 PID 的 starttime 已不是活进程、无进程持有 intent/lock/`/dev/ccci_aud`；随后写 `receipt.json`
  并把 intent 原子移动到 `/var/lib/pecm30-speech-intent-reconcile/<boot>/`。每启动只能执行一次。
- `scripts/test-pecm30-speech-intent-reconcile.py` 12 项通过（异启动成功、同启动拒绝、活锁拒绝、
  多余条目、权限、未知格式、通话中、串号不符、活持有者、重复执行、`--check` 不写盘）。
- 实机：拒绝原因即上述平台报错；回收后 MM 重启一次即 `ims_speech_state=claimed-idle`、
  `speech_client=Y`、新意向绑定本次启动，`cold-platform.state=claimed-idle`。
- 结论：同一 Linux 启动内 MM 再次重启会让内核语音通道进入 `retired`，该启动内不可再 claim；
  要自动可靠，回收必须排在 `ModemManager.service` 之前（见待办）。

## 3. 厂商 Android 启动会改写“原始 NV”

三次采样（同一台机器、固定串号）：

| 采样 | 场景 | nvram | nvdata / nvcfg / protect1 / protect2 |
| --- | --- | --- | --- |
| A（既有归档） | 12-11 起的基线 | `d04952e0…` | `0bbc1216…` / `b1557216…` / `76d7fd51…` / `26869cff…` |
| B | 故障启动（全 Linux） | 同上 | 与 A 完全一致 |
| C | TOPRGU→Android→Linux 之后 | 同上 | `8eb68a50…` / `d0ec4e32…` / `03012ce1…` / `31426806…` |
| D | 再次 Android→Linux 之后 | 同上 | `d8984995…` / `acc2eb44…` / `05bbaefe…` / `fc1654f2…` |

`nvram` 三次完全一致；其余四块每次 Android 启动后都变。Linux 侧四块 `ro` 位为 1、
以 `ro,norecovery` 挂载、`fs_write_inplace=0`，本轮也未写任何原始块。因此
“跨启动固定哈希”不能作为 Linux 不写 NV 的判据；能成立的判据是：
`nvram` 恒等 + 四块在本 Linux 启动内稳定 + 块只读 + 只读挂载 + 无 in-place 写。

- 新增 `scripts/pecm30-ims-nv-baseline.py`：每次启动记录当前五块哈希（`root:0600`），
  旧记录轮转为 `.previous`，并记录 `reason`、`boot`、变化项。
- 后果：已发布 Python 门禁把 12-11 归档哈希写死在 `nv-manifest.json`，并被
  `park-isolated.py:BACKUP → speech-check.py:INSTALLER → admission.py:READER → registered-check.py:CLIENT_SHA`
  等常量逐级钉住，**无法就地重钉**；因此本轮注册改走原生路径（下节），门禁链的重钉留作待办。

## 4. 原生路径注册（本轮的实机手段）

`scripts/pecm30-ims-native-register.py`：自行前置检查 + 复用同一私有无网卡助手 + 调用同一 D-Bus API。

1. 前置：固定串号与本启动；助手/`pecm30-dpmaif.ko` 哈希；五块 NV 只读、与本启动基线一致；
   `/run/pecm30-{ims-control,ims-notification,apn}` 无租约；`/run/netns` 为空；`ccmni*` 不存在；
   `md_exceptions/svc_irq_fault/svc_pm_fault/at_tty_tx_fault/fs_write_inplace/ims_stop_stage/ims_stop_error/
   rpc_lhif_requests` 全 0、`ccism_hs2_seen=Y`、`svc_irq_active=Y`、`speech_port=Y`、`ims_speech_state=claimed-idle`；
   MM 已启用、已注册 home、PS attached、无承载无通话；控制面 `mode=passive`。
2. 起同一助手：`systemd-run --unit=pecm30-ims-admission-<boot>.service … /usr/bin/python3 -IB <helper>
   --serve-speech-handoff-prefix-once <boot> <mm_pid> <mm_start> <plugin_sha>`，等 `listening` 收据。
3. `Start("volte-sms")`（`Start(s)`，返回 `a{sv}`）。无助手时 `Start` 明确拒绝
   `Private IMS prefix endpoint required; no fallback`，状态不变，可安全重试。

## 5. 实机结果

- **NR 复现（启动 `7732c9cb…`）**：`registered=true`、`active-services=5`、`EIREG` RAT 5→`nr`、
  `ESIPREGINFO` 0/200、`private-interface-confirmed=100`（代次 1）、DMA `run=Y`、`ims_hold=0`、
  `last_error=0`。注册过程原始 AT 已留档（脱敏）：`+EIMSREGURI`、`+ESIPREGINFO`、`+EIREG: 1,0,5,0,0,5,0,2`、
  `+CIREGU: 1,5`、`+ESIPREGINFO:0,"incoming","response","SUBSCRIBE",200,"OK"`。
- **LTE/VoLTE（启动 `ec67829d…`，`SetCurrentModes` 8,0 后本网驻留 LTE）**：
  `registered=true`、`active-services=5`、`voice=true`、`sms=true`、`engine=0`、
  `EIREG` 状态 1、类型 0、RAT **0 → `lte`**、字段数 8、`ESIPREGINFO` **0/200**、revision 9；
  保持 210 秒后各项不变（服务 5、revision 9、`ESIPREGINFO` 200）；
  无承载、无通话、DMA `faulted=N/last_error=0/tx=0`、`md_exceptions=0`。
- 两次注册都在 WLAN 默认路由下进行，未建立普通蜂窝承载。

## 6. 当前在线状态与恢复方式

本轮结束时设备停留在：Linux（`ec67829d…`）、LTE 本网驻留、`CurrentModes=[8,0]`（仅 LTE）、
IMS 已注册（服务 5、`EIREG` `lte`、`ESIPREGINFO` 200）、DMA 隔离在助手命名空间内、
WLAN 为唯一默认路由、无普通承载。`ModemManager` 以 `--debug` 前台参数运行（`/etc` 无残留 drop-in）。

- **恢复自动制式**：[30,0] 不能在 `pecm30_dpmaif` 存在时改；需先结束本次 IMS 会话（或重启）。
- **重启后的清理**：直接重启会留下本次启动的语音意向，下次 Linux 启动须先跑
  `pecm30-speech-intent-reconcile.py` 再启动/重启一次 MM，否则语音通道停在 `unconfirmed`。
- 本轮未调用 `Stop`，故未复现上一轮的拒绝与 MCU fatal。

## 7. 未完成与风险

- **`Stop` 未再尝试**：上一轮 `Stop` 的拒绝→隔离→MCU fatal 路径尚未修复，本轮注册后保持在线，
  未调用 `Stop`。停用可靠性仍是最大缺口。
- 业务面（真实 IMS 短信、VoLTE 通话与媒体、开机自动注册/断线重注册）均未验收。
- 门禁链重钉（`nv-manifest.json` 及四级常量）与“回收服务排在 ModemManager 之前”的开机自愈待办。

## 8. 证据与工具

- `artifacts/pecm30-ims-recover-20261214/`：故障态末次快照、恢复过程、意向回收日志。
- `artifacts/pecm30-nv-rebaseline-20261214/`：原 `nv-manifest.json` 副本、三次采样哈希、重基线候选。
- `artifacts/pecm30-ims-lte-current-20261214/`：NR 注册现场（`live.json`、`stable-nr.json`、
  脱敏 AT 日志 `mm-debug.redacted.log`）。
- `artifacts/pecm30-ims-lte-native-20261214/`：LTE 注册收据（`before.json`、`helper.json`、
  `started.json`、`live-lte.json`、`live-lte-hold.json`）。
- 新增工具：`scripts/pecm30-speech-intent-reconcile.py`（+12 项测试）、`scripts/pecm30-ims-nv-baseline.py`、
  `scripts/pecm30-ims-native-register.py`、`scripts/build-pecm30-ims-nv-rebaseline.py`（门禁重钉候选）。
