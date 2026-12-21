# PECM30：`Stop` 撤接口降级修复（已部署并实机验收，2026-12-14）

现场与语义见 [停用现场](pecm30-ims-stop-trace-20261214.md)、[修复方案](pecm30-ims-stop-fix-plan-20261214.md)。
本文记录**已实现、已部署、实机通过**的版本与验收数据；不含计划项。

## 1. 结论

`Stop` 从"确定性失败 → 隔离 DMA → `mode=faulted`"改为**干净停用**：

| 项 | 修复前 | 修复后（实机 4 次） |
| --- | --- | --- |
| `Stop` 返回 | `Modem rejected IMS interface down; retain intent` | 成功返回 |
| `mode` | `faulted` | `stopped` |
| `engine-off-proved` | 假（缺 `+EIMCFLAG: 0`） | **真**（等阶证明） |
| `private-interface-withdrawn` | 无此字段 | **真**（粘性证据） |
| DMA | `ims_hold=1 / lhif_mapping=N` 隔离 | `pecm30_dpmaif` 卸载、`/run/netns` 空 |
| 基带 | 保持 LTE，但控制面故障 | 保持 LTE `home/attached`，`md_exceptions=0`、`ims_stop_stage=0` |

停用后重注册走**复位**：本启动内不可重启 IMS（见 §6），复位后开机自愈 4/4 自动
`{"registered":true,"services":5}`。

## 2. 实现（三层，均已落地）

1. **助手** `pecm30-ims-private.py` / `pecm30-ims-netagent.py`
   - 新增 `NetAgent.reject_withdrawn(channel, pending)`：仅当 phase=`sent` 且方向为 down 时，
     先复核本地已无地址、接口已 down，再记 `rejected`(up=false) + `withdrawn-unconfirmed`，
     `phase='idle'`、`owner=None`，不进入 `hold()` 隔离。
   - 新增 `PrivateDma.withdraw(channel, pending)`：要求 `agent.phase=='sent'`、未尝试 hold，
     复核 `check_status(True)`、`nv_read_only()`、`link.verify(receipt, False)`、
     `ims_hold=='0'`；`lhif_mapping` 只作只读参数，不做等值断言。
   - `serve()` 的 `REJECTED` 分支按方向分流：down 且未 hold → `WITHDRAWN <token>`；否则保持原 `HELD`。
2. **插件** `mm-ims-control-pecm30.c`
   - `#define PECM30_IMS_IFST_WITHDRAWN 5636`；`PRIVATE_REJECTED` 的期望回复按方向为
     `WITHDRAWN`/`HELD`。
   - 撤接口降级：`withdrawal && stop_requested && mode==STOPPING && cme_known && cme==5636` 时，
     记 `private-interface-withdrawn` 证据、清零 `up/active/mtu`、结束承载接口，然后
     `ims_control_stop_advance()` 显式推进停用链（重发 `+EIMSCFG=0` → `+CIREG?` →
     `restore_reporting → unsubscribe → RELEASE`），**不**升级为 `fault`。
   - 停止证明放宽为等阶证明：`off_accepted && (off_seen || off_equivalent)`，
     `off_equivalent = off_accepted && stop_requested && net_withdrawn`。
   - 证据字段控制级粘性：新增 `ImsControl.net_withdrawn`（在 `Start` 时清零），
     `private-interface-withdrawn` 由 `control->net_withdrawn || net->withdrawn` 上报，
     避免 `RELEASE` 释放 `control->net` 后证据丢失。
   - `GetStatus` 同时暴露 `private-interface-rejected` / `private-interface-cme`（既有）。
3. **测试** `scripts/test-pecm30-ims-private.py`、`scripts/tests/pecm30-ims-private-runtime.c`
   - 新增 `stop-down-rejected`（down 拒 → WITHDRAWN → `+CIREG? 0,0,0` → `+CIREG=2` →
     `+CIREG? 0,0,0` → RELEASE → 干净 `STOPPED`，`confirmed=[True,False,True]`）与负对照
     `stop-down-rejected-other`（CME 100 仍 fault、意向保留）；`up-rejected` 语义保持隔离。
   - 结果：助手 121 项、netagent 25 项全部通过。

## 3. 构建与部署（本轮实际安装的版本）

| 资产 | SHA256 |
| --- | --- |
| `/usr/lib/ModemManager/libmm-plugin-pecm30.so` | `ec1bd3094816c3ebac86148cf9950f6b80b9054f591b33ae6fed674e4c03bb81` |
| `.../delta-v1/isolated/pecm30-ims-private.py` | `2d3752e2268dd1fdca16751b170ae1b16a7807f48bf2069946c51c9f88a201ce` |
| `.../delta-v1/isolated/pecm30-ims-netagent.py` | `b125097e37f9c7f0a4e17c21c37e8d737903cc01413fd1eefb55ff2282db7ea3` |
| `/var/lib/pecm30-ims-boot-tools/pecm30-ims-native-register.py` | `8ade927382159b54cad23602b2190a24675569fca494fad45e638c19a25ed0fa` |
| `/etc/systemd/system/ModemManager.service.d/40-pecm30-ims-stop.conf` | `fe1b207b33c8d740cd11624f6882c3d868c8c8a6ffafb61d161101b689cf7420` |

构建：`python3 -IB scripts/build-pecm30-mm-speech.py --output out/pecm30-ims-stopfix2-20261214/mm-v3 --compile --require-ims-prefix`
（中间版本 `out/pecm30-ims-stopfix-20261214/mm-v2` = `9984dbb7…` 也已实机通过 `Stop`，但缺粘性证据字段）。

**更换插件必须同步重钉四处静态门禁**，否则整条射频链拒绝启动（本轮踩到）：

1. `ModemManager.service.d/40-pecm30-ims-stop.conf` 的 `ExecStartPre` 摘要表（插件）；
2. `/var/lib/pecm30-radio-startup/bundle.json` 的 `installed_files`（插件 + 上述 drop-in）——
   这是**部署清单**，不含 NV 内容，重钉后跨 Android 启动稳定；
3. `/var/lib/pecm30-ims-boot-tools/` 经 `install-pecm30-ims-boot-services.py --stage` 重装
   （其 `manifest.json` 钉 native-register 摘要）；
4. 助手内嵌的插件摘要白名单 + `pecm30-ims-native-register.py` 的 `HELPER_SHA`。

回退：`/var/lib/pecm30-ims-stopfix2-20261214/`（`root 0700`，`.before` 全套 + `SHA256SUMS.before`）。

## 4. 实机验收（boot `f005d2fa` / `d73715e0`）

`Stop` 全过程（`events-f005d2fa.jsonl`）：

```
sending   up=false → rejected (CME 5636) → withdrawn-unconfirmed
        → stopping → stopped → unloading → released
```

MM 侧：`IMS interface down confirmation rejected with CME 5636; recording the withdrawal without quarantine`。
返回状态：`mode=stopped`、`registered=false`、`active-services=0`、
`engine-off-proved=true`、`transport-verified=true`、`private-interface-withdrawn=true`。

现场快照：`pecm30_dpmaif` 不在、`/run/netns` 空、`md_exceptions=0`、`ims_stop_stage=0`、
`svc_irq_fault=0`、`fs_write_inplace=0`、基带仍 `home/attached`。无 panic、无 MCU fatal。

停用后复位，`d73715e0` 起连续 4 个启动（`7cab6846 / d73715e0 / 48e9e43a / e29581c4 / 9370d6fb`）
均在无人干预下自动注册成功：`registered=true`、`services=5`、`EIREG` `state=1`、`rat=0`（LTE）、
`modem.3gpp=home/attached`。

## 5. 运维教训：SPM 硬复位前必须 `sync`

本轮一次硬复位（`0x10007000+0x14 = 0x1209`）在写入未落盘时发生：ext4 delalloc 让
`libmm-plugin-pecm30.so` 与助手都变成 **0 字节**，`/var/tmp` 暂存副本内容也漂移（大小不变、摘要不同），
下一步射频启动随即报 `radio asset SHA256 mismatch`。规则：

- 每次复位前 `sync`（含 `sudo -n sync`），安装后用摘要复核；
- 恢复手段是从主机重传暂存目录并重装，再复核摘要（本轮已按此恢复，`stopfix3` 目录即该次暂存）。

## 6. 已知限制：本启动内不能再注册（需复位）

`Stop` 之后同一 Linux 启动内 `Start` 不可行，已实测定位（`readmit-attempt*.log`）：

1. 助手每个启动只允许一次私有会话（证据目录 `mkdir` 与 `Journal('x')` 独占）；
2. **更根本**：内核侧 `pecm30_md_loader/rpc_lhif_requests` 在首次 `Start` 后变为 `1`
   且本启动内不回落，助手"干净窗口"前置条件（要求 `0`）因此恒不满足；
3. 失败的 `Start` 会把控制面置 `faulted`，`Recover` 明确拒绝：
   `IMS orphan recovery requires an idle fresh owner and original ports 5/58`。

进一步用寄存器取证后，真正的根因是**基带侧下行 PIT 初始化每 MD 启动只做一次**：
第二会话 insmod 后 `md_pit_init & BIT(7)`（`NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT`）仍为 0，
`Stop` 后是基带在拆除 IMS PDN 时清掉的，只有 MD 重启才会再置位。用户态门禁只是它的反映。
详见 [同启动内重注册实测](pecm30-ims-readmit-20261214.md)。

因此当前语义是"停用 → 复位 → 开机自动注册"（已验证 4/4）。若要做到界面上关/开 IMS 无复位，
需要 loader/RPC 一层支持每启动多次授权窗口，属内核侧改造，未在本轮范围。

## 7. 证据

`artifacts/pecm30-ims-stop-withdrawfix-20261214/`（`0700` / 文件 `0600` + `SHA256SUMS`）：
`status-before-stop.json`、`status-v3-before-stop.json`、`stop-v3.log`、`journal-stop.log`、
`events-f005d2fa.jsonl`、`events-d73715e0-tail.jsonl`、`status-v3-healthy-9370d6fb.txt`、
`readmit-attempt{,2,3}.log`。
