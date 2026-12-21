# PECM30：开机语音意向自愈与自动 IMS 注册（2026-12-14）

接 [LTE 原生注册](pecm30-ims-lte-native-20261214.md)。上一轮把 IMS 注册做完，但每次崩溃/硬复位后
首个 Linux 启动都要人工介入两件事：先回收死启动遗留的语音意向，再手工触发注册。本轮把这两件事
做成开机自动路径，并在真机上完成端到端验收。全程未刷分区、未切 USB 角色、未写原始 NV、
未启普通蜂窝数据、未发短信或拨号，未调用 `Stop`。

## 1. 新增组件

| 文件 | 作用 | sha256（安装值） |
| --- | --- | --- |
| `scripts/pecm30-ims-boot-register.py` | 开机单次自动注册入口：门禁等待 → 记录本启动 NV 基线 → 交棒原生注册 | `3ac30092…ec8e` |
| `scripts/pecm30-ims-native-register.py` | 上一轮的原生注册入口（本轮放宽到 LTE/NR 均可） | `f443ad06…a01` |
| `scripts/pecm30-speech-intent-reconcile.py` | 死启动语音意向回收（新增 `--boot current`） | `d3812f1c…5832` |
| `scripts/pecm30-ims-boot-register.service` | `WantedBy=multi-user.target`，`After=pecm30-radio-ready.service` | `712e3579…8677` |
| `scripts/pecm30-ims-speech-intent-reconcile.service` | `Before=ModemManager.service`，`ConditionPathExists=…/intent` | `9539aac4…2c1a` |
| `scripts/install-pecm30-ims-boot-services.py` | 装置侧安装/回退，校验 staging 清单后原子替换 | `918d029d…6219` |

- 工具安装到 `/var/lib/pecm30-ims-boot-tools/`（`root:root 0700`，脚本 `0700`），清单写入该目录
  `manifest.json`（`0600`），unit 安装到 `/etc/systemd/system/` 并 `enable`；`--rollback` 可整体撤销。
- 安装布局：`/var/lib/pecm30-ims-boot-stage-<清单 sha 前 12 位>/` → 校验 → 安装 → 删除 staging。
- 隔离执行：两个 unit 都用 `/usr/bin/env -i PATH=/usr/bin:/usr/sbin LC_ALL=C`，脚本自检
  `euid==0`、`-I -B`、环境字典恰为两项，与既有工具风格一致。

## 2. 门禁与一次性语义

`pecm30-ims-boot-register.py` 在交棒前要求全部成立，否则按 5 s 间隔重试到 420 s：

- 固定串号 `PECM30TEST000001` + `pecm30.radio=1` 唯一；
- loader：`md_exceptions/svc_irq_fault/svc_pm_fault/at_tty_tx_fault/fs_write_inplace/ims_stop_stage/ims_stop_error/rpc_lhif_requests` 全 0，
  `ccism_hs2_seen=Y`、`svc_irq_active=Y`、`speech_port=Y`、`ims_speech_state=claimed-idle`；
- 无 `ccmni*`、`/run/netns` 空、三组 `lease/lease.next` 不存在；
- 控制面 `mode=passive`、冷语音平台 `state=claimed-idle`；
- `State=8`、`RegistrationState=1`、`PacketServiceState=2`、无承载无通话；
- 接入制式 `AccessTechnologies ∈ {16384 LTE, 32768 NR, 49152 LTE+NR}`。

一次性：`/var/lib/pecm30-ims-boot-register/<boot>/` 存在即拒绝（同启动内二次触发会立刻
`already attempted in this boot`），原生入口自身仍保留每启动一次性证据目录。
NV 基线每启动写一次（`/var/lib/pecm30-ims-native-baseline.json`，`0600`，旧记录轮转为 `.previous`），
同启动内哈希漂移直接失败，不回退到“最近一次快照”。

## 3. 真机验收（硬复位后的第一次 Linux 启动）

过程：会话在线时直接用 TOPRGU（`0x10007014 <- 0x1209`）硬复位 → Android → `adb reboot bootloader`
→ `fastboot boot out/pecm30-ims-early-20261213/boot/normal.img`（`12ffc76b…`，未刷入）→ 新启动
`dc746207-cf55-401d-a107-cd8ca123efe4`。**没有任何人工步骤**，结果：

- `pecm30-ims-speech-intent-reconcile.service` 在 `ModemManager.service` 之前运行成功，
  收据 `checks` 六项全真（`foreign_boot/journal_trusted/lock_free/no_holder_fd/owner_dead/phase_idle`）；
- `pecm30-radio-start → gsm-mux → ModemManager → radio-ready` 正常，冷语音平台 `claimed-idle`；
- `pecm30-ims-boot-register.service` 08:25:02 起、08:25:09 完成（7.9 s），日志
  `{"boot":"dc746207…","registered":true,"services":5}`；
- 状态：`registered=true`、`active-services=5`（voice+sms）、`voice-available=true`、
  `sms-available=true`、`EIREG` 状态 1 / `reported-access-hint=lte`、`mode=registered`；
- NV 基线：`nvram d04952e0…`（与既有不变量一致），`nvdata/nvcfg/protect1/protect2` 因中间经过
  Android 启动而变更（`changed` 四项），四块 `block_ro=1`；
- 网络：默认路由仅 `wlan0`（`192.0.2.159`），无 `ccmni*`、无承载；`md_exceptions=0`。

证据：`artifacts/pecm30-ims-selfheal-20261214/`（`live-before-reset.json`、`live-after-boot.json`、
`device/receipts.txt` 含注册收据/基线/原生证据清单/回收收据）。

## 4. 反向对照（同启动内）

- 会话在线时执行 `pecm30-ims-boot-register.py --check --wait 5` → `ValueError: loader not ready: rpc_lhif_requests`，
  正确拒绝，未触碰会话。
- 同启动内 `systemctl start pecm30-ims-speech-intent-reconcile.service` → `intent belongs to the running boot;
  use the normal release path`，意向原样保留。
- 同启动内二次 `systemctl start pecm30-ims-boot-register.service` → `already attempted in this boot`。
- 离线单测：`scripts/test-pecm30-ims-boot-register.py` 21 项（门禁逐项、NV 基线写入/复用/漂移/轮转/只读、
  等待超时）；`scripts/test-pecm30-speech-intent-reconcile.py` 13 项（新增 `--boot current` 解析）。

## 5. 仍未覆盖

- **`Stop` 仍未修**：上一轮的“拒绝 → 隔离 → MCU fatal”路径未改，本轮全部用硬复位换启动，
  没有调用 `Stop`。停用可靠性仍是最大缺口。
- **断线重注册**未验证：当前实现是每启动一次，失配（模组自行注销、周期性重注册）后需要重启或手工跑脚本。
- 业务面（真实短信收发、VoLTE/VoNR 通话与媒体）按用户要求未实测。
- 门禁链重钉（`nv-manifest.json` 四级常量）仍未做；本轮的自动基线是“本启动只读快照 + 同启动漂移检测”，
  不等价于跨启动固定哈希。

## 6. 复现与崩溃后自动恢复

同一套装置连续三次硬复位（每次中间经过 Android，NV 四块随之改写），流程完全一致：

| 启动 | 回收收据 | 自动注册 | 结果 |
| --- | --- | --- | --- |
| `dc746207…` | 六项全真 | 7.9 s | `registered=true`、服务 5、`lte` |
| `b4e83e52…` | 六项全真 | 通过 | `registered=true`、服务 5、`lte`；基线轮转 `.previous=dc746207…` |
| `7c57cdc6…` | 六项全真 | 通过 | `registered=true`、服务 5、`lte`（本次复位由 `Stop` 故障触发） |

第三次是“停用故障后自愈”的端到端验收：`Stop` 使控制面进入 `faulted`、DMA 隔离、IMS 不可再用，
硬复位后无需人工干预即恢复注册。

## 7. `Stop` 复测（本轮新数据）

在 `b4e83e52…` 上（注册保持中）调用 `Stop`：

- 返回 `Unhandled GIO error (0): Modem rejected IMS interface down; retain intent`；
- `configuration-control`：`mode=faulted`、`durable-intent=true`、`private-interface-rejected=true`、
  `speech-start-inhibited=true`、`registered=false`；
- DMA：`ims_hold=1`、`lhif_mapping=N`、`run=Y`、`faulted=N`、`tx_packets=0`、`last_error=0`；
- 助手 unit 退出（`Result=exit-code`），语音平台仍 `claimed-idle`，本启动内无法再注册（一次性收据 + 保留意向）。

**与上一轮不同**：本次 50 秒观察窗内基带保持健康——`md_exceptions=0`、`ims_stop_stage=0`、
`ims_stop_error=0`、MM 仍 `registered`/`home`/`attached`/`lte`，未出现 MCU fatal（上一轮为 +32 s 出现）。
即“拒绝 → 隔离 → 停用失败”这一确定性环节可复现，但随后的 MCU fatal 并非每次必现。

结论与后续：`Stop` 目前必须按“失败 → 复位”处理；开机自愈与自动注册把这条代价降到一次复位。
真正修复方向仍是：停止期间接口下线确认被拒时按厂商 RIL 语义（`confirmInterfaceState` 在接口 id 已失效时
`ignore to send Ifst confirm`）降级为“记录并忽略”，不升级为致命故障、不隔离 DMA。证据：
`artifacts/pecm30-ims-stop-probe-20261214/`。
