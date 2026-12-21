# PECM30：`Stop` 失败路径修复方案（2026-12-14，含阻塞依赖）

> **状态（2026-12-14 21:5x）**：§2 设计已实现并部署（插件 `ec1bd309…`、助手 `2d3752e2…`），
> §4 验收 1–3 已在实机通过（`mode=stopped`、`engine-off-proved=true`、
> `private-interface-withdrawn=true`、DMA 干净卸载、基带仍 `home/attached`）；§4.4 的注入对照由离线
> 运行时测试覆盖。§3 的"每启动基线"门禁 v2 仍未做；本轮更换插件时改为**重钉部署清单**四处静态摘要
> （见 [撤接口降级修复](pecm30-ims-stop-withdrawfix-20261214.md) §3）。


现状见 [停用现场](pecm30-ims-stop-fault-20261214.md) 与
[开机自愈与自动注册](pecm30-ims-boot-selfheal-autoregister-20261214.md)。本文只记录已验证事实、修复设计与
必须先解决的阻塞，不含未部署的改动。

## 1. 已确认的事实

1. `Stop` 的拒绝是确定性的：`AT+EIF=100,"ifst","down",0` 被拒，MM 返回
   `Modem rejected IMS interface down; retain intent`，助手回 `HELD` 后退出，驱动进入
   `ims_hold=1 / lhif_mapping=N` 隔离，控制面 `faulted`、`durable-intent=true`。
2. 拒绝本身**不等于**基带崩溃：最近一次复测 50 s 窗口内 `md_exceptions=0`、`ims_stop_stage=0`、
   仍驻留 LTE `home/attached`；上一轮同一路径在 +32 s 出现一次 MCU fatal（`0x305`）并随后 CCIF `-110`。
   即“拒绝→隔离→停用失败”稳定复现，后续致命错误是条件性的。
3. 厂商语义（IDA，`lib_mtk_netagent`）：`NetAgentService::confirmInterfaceState` 先查
   `getTransIntfId(id)`，为 `-1` 时**只记日志不发送**（`ignore to send Ifst confirm`）；
   发送失败也只 `send Ifst confirm fail` 记录。即“接口 id 已失效”的下线指示被静默丢弃，
   这与我们“把每条 ifdown 都当作必须确认”的处理不同。
4. 同一 Linux 启动内无法恢复：`Recover` 要求空闲全新 owner 与原始 5/58 口，且不接受已保留的
   不确定意向；实测复位后由开机自愈流程恢复。

## 2. 修复设计

目标：停止期间接口下线确认被拒时，按厂商语义降级为“记录并忽略”，不升级为致命故障、不隔离 DMA。

1. 插件 `mm-ims-control-pecm30.c`
   - 保留 `rejected / rejection_code / cme_known / cme`（已写好未部署），新增 `down_ignored` 证据字段并上抛到
     `GetStatus`。
   - 停止路径（`control->stop_requested || mode==STOPPING`）收到 ifdown 且基带已自行注销
     （`EIREG` 未注册或 RAT 非 lte/nr）时，不再发 `+EIF … "ifst","down",0`，直接走“本地撤接口”。
   - `ims_control_deadline` 在 STOPPING 且已降级时不再按致命处理，改为完成 `stop_task` 并保留意向收据。
2. 助手 `pecm30-ims-private.py` / `pecm30-ims-netagent.py`
   - 新增“本地撤接口”终态：`NetAgent.local_withdraw(pending)` —— 校验 ifindex 已无 IPv6 全局地址、
     驱动 `ims_binding` 未映射、无 `lhif_mapping`，随后 `phase='idle'; owner=None`，允许 `close()` 走既有
     `rmmod + netns del` 释放路径；写 `withdrawn` 日志项，不伪造 `OK` 终态。
3. 文档与测试
   - `scripts/tests/pecm30-ims-private-runtime.c` 增加“停止中 ifdown 被拒 → 本地撤接口 → 干净释放”场景与负对照
     （未降级时仍必须 fault）。
   - 需要重新生成助手/插件哈希，并按冷部署流程安装。

## 3. 阻塞依赖：门禁链必须换成“每启动基线”

- 现有 Python 门禁把 12-11 归档的 NV 哈希写死在 `nv-manifest.json`，并被
  `park-isolated.py:BACKUP → speech-check.py:INSTALLER → admission.py:READER → registered-check.py:CLIENT_SHA →
  activate:CHECK/STAGE_LIST` 逐级钉住。
- 厂商 Android 每次启动改写 `nvdata/nvcfg/protect1/protect2`（`nvram` 恒定），因此**任何静态重钉都会在
  下一次 Android 启动后再次失效**，重钉不是正解。
- 正解：新包（v2）把“NV 未写”判据改为本启动基线模型——
  读取 `/var/lib/pecm30-ims-native-baseline.json`（`root:0600`，每启动一次、轮转 `.previous`），
  校验：`nvram` 等于不变量、五块 `ro=1`、本启动内哈希与基线一致、`fs_write_inplace=0`；
  静态 manifest 只保留 `nvram` 不变量与设备节点映射。
- 已具备组件：`scripts/pecm30-ims-boot-register.py:record_baseline()`（含漂移检测与轮转，21 项离线测试）、
  `scripts/pecm30-ims-nv-baseline.py`（手动记录）。v2 包直接复用，不再复制旧 manifest。

## 4. 验收顺序

1. 离线：插件/助手/运行时测试全套（含新增降级场景与负对照）通过。
2. 冷部署：masked 启动安装 v2 包 → 正常启动 → 开机自动注册（应仍 `registered=true / services 5`）。
3. 停用：`Stop` → 期望 `mode=stopped`（或 `faulted` 仅当意向真的不可证）、`registered=false`、
   DMA 卸载干净（`pecm30_dpmaif` 不在、`/run/netns` 为空）、基带仍 `home/attached`，
   随后同启动内用既有工具重新注册一次。
4. 失败对照：人为注入 `down-rejected` 模拟，验证不再隔离 DMA、不再 30 s 致命超时。
