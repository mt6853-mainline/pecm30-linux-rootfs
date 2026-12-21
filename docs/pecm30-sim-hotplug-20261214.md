# PECM30：SIM 同卡热插拔后 IMS 自动恢复（已部署并实机验收，2026-12-14）

> 追加（同日 15:45 UTC）：**双卡（双槽）同时拔插**对照见 §6–§7 —— 槽1 热插拔/IMS 自动恢复依旧成立，
> 但基带始终只枚举槽1，第二槽（slot2）未识别（未完成）。收尾状态与继续入口也在 §6–§7。

## 1. 结论

SIM 卡在 Linux 运行期拔出再插回（同一张卡）后，不再触发基带 `MD_BOOT_HS` 故障 / 隔离，也无需复位：
IMS 控制面在同一次启动内完成 **撤接口 → 等 SIM 回来 → 接受新 transport（300） → 重新确认全局前缀**，
最终回到 `mode=registered`。本启动 `8c06ed31-e4fe-4452-908a-dce22647ac7b` 完整闭环均已实测。

| 项 | 拔卡后 | 插回 ~30 s 后 |
| --- | --- | --- |
| IMS 控制面 `mode` | （保持 registered/停止路径，不 fault） | `registered` |
| helper 事件 | `rejected` → `withdrawn-unconfirmed` | `applying gen=2 transport=300` → `configured` → `sending` → `confirmed` → `prefix-derived` → `confirmed` |
| `private-interface` | 记录 withdrawn，不隔离 | `confirmed=300`、`generation=2`、`withdrawn=false`、`rejected=false` |
| `private-global-confirmed` | — | `true`、`active-services=5` |
| `md_exceptions` / `ims_stop_stage` / `speech_fault` | `0` / `0` / `0` | `0` / `0` / `0` |
| MM / mmcli | `home -> idle`，`attached -> detached`，`registered -> enabled` | `enabled -> registered`，`registration: home`，`access tech: lte, 5gnr`，SIM `active` |

**边界（未验证）**：本轮只验证了**同卡**拔插（ICCID/IMSI 一致，MM 走 `check_for_sim_swap` 判定未变）。
**换卡**（ICCID/IMSI 变化）会走 MM 完整 SIM 重探测 → IMS `Stop` → 依 [同启动内重注册](pecm30-ims-readmit-20261214.md)
的 PIT 一次性初始化结论，**同启动内无法再 `Start`，需要复位**——该路径未实测。
拔卡期间正在通话/收发短信、快速反复拔插、带数据连接拔插均未测。

证据目录：`artifacts/pecm30-sim-hotplug-20261214/device/`（含抓包、helper events、GetStatus 与 mmcli 快照）。

## 2. 现象与根因（三层）

初始故障（已在前几轮定位）：SIM 拔出时基带发送 `+EIF: 100, ifdown` 与 `+ESMLSTATUS`，插件发 `AT+EIF=100,"ifst","down",0`
被基带以 `+CME ERROR: 5636` 拒绝，旧代码将其判为 fault → 隔离 DMA → MCU fatal（`MD_BOOT_HS` 失败），且后续
`+EUSIM` 处理会 `process_sim_event` 触发完整重探测并停 IMS。

本轮之前依次叠加的三个缺陷（每一轮都有独立启动实测）：

1. **热插拔语义与 transport 重编号**
   - `+EUSIM` 从 `gsmtty2`（notification 口）上来，旧 handler 只挂在 primary 口 → 改为 primary + notification 口都挂。
   - `+EUSIM` 由 `mm_iface_modem_process_sim_event()`（完整重探测、会停 IMS）改为
     `mm_iface_modem_check_for_sim_swap()`：同卡时 ICCID/IMSI 一致 → 不做任何事，IMS 保持。
   - 基带在 SIM 重新初始化后把 IMS 私有接口 transport id 从 `100` **重编号为 `300`**（映射表 100→300），
     中间还出现过一次 `201`。旧代码只认 `100|900`（`%100==0` 或写死 `100`）→ 改为按“低两位 = 接口序号 0”
     接受任意 `N00`（`owned_transport(v) = v>0 and v%100==0`），非 `N00` 一律忽略（`201` 被忽略）。
   - 自发撤回（非 `Stop` 路径）的 `5636` 降级：记 withdrawn、不隔离，清 rejected/CME，`services=0`，回
     `WAIT_REGISTRATION` 并重挂 socket watch（与 [Stop 撤接口降级](pecm30-ims-stop-withdrawfix-20261214.md) 同源）。
   - 撤回后允许**没有新 `+EDRETRY: "ims"`** 的替换 `ifup`：清 withdrawn/rejected/CME 后重走 claim；重复 `ifdown` 忽略。
   - 插件 `mm-ims-control-pecm30.c` / `mm-ims-pecm30.c` 的 `+EIF` / `update_event` 正则由 `(100|900)` 改为 `([0-9]{1,5})`。
2. **helper 在撤回后丢失**
   - `REJECTED → WITHDRAWN` 分支回复后未清掉 8 s socket `settimeout`，下一次等待抛 `TimeoutError` 退出 →
     修：`peer.settimeout(None)`。
3. **LHIF mapping 计数不再精确等于 `baseline + generation`**
   - 热插拔后基带会先发一次**被驱动拒绝的** LHIF mapping 请求（`netif=1 queue=3 result=-95 reply=-3`，
     对应 `201` 阶段），随后才是成功映射（`netif=0 queue=3 result=0`），于是 `rpc_lhif_requests` 变成
     `baseline + 2` 而 `generation` 只 +1；旧断言 `== baseline + generation` 失败，helper 在 `confirmed` 前中断。
   - 修：`LhifAuthority.matches(mapping, ready, queue, generation)` —— 前五项（namespace/ifindex/ready/queue/generation）
     仍严格相等，请求计数只要求 `>= baseline + generation`；`__call__`、`idle` 及 helper `wait_request` 的
     up 期复核统一改用它。

## 3. 实机时序（boot `8c06ed31`，UTC）

| 时间 | 事件 |
| --- | --- |
| 14:59:08 | `+ESMLSTATUS: 3, 1, 0, 5, 3`；`+EIF: 100, ifdown, 0`（拔卡） |
| 14:59:09 | 插件收到 `+CME ERROR: 5636` → `<wrn> recording the withdrawal without quarantine`；helper：`applying gen=1 transport=100 up=false` → `rejected` → `withdrawn-unconfirmed`，存活不隔离 |
| 14:59:19 | `3GPP registration home -> idle`、`attached -> detached`、MM `registered -> enabled` |
| 14:59:24 | `+EUSIM: 1, 2, 2`（插回，gsmtty2）→ MM `checking for SIM swap`：`+CRSM` 读 ICCID（`89860000000000000000`）、`+ECPIN: 1`、`+ESMLSTATUS: 3,1,0,1,1`；IMSI 读遇 `SIM busy`（重试后成功，IMSI 未变） |
| 14:59:26 | `+EDRETRY: ""`；`+EIF: 201, ifup, 2, fe80::1` → 插件忽略；驱动回 `LHIF mapping netif=1 queue=3 result=-95 reply=-3`（`rpc #47`） |
| 14:59:38 | `+EIF: 201, ifdown, 0` → 忽略 |
| 14:59:40 | `+EIF: 300, ifup, 2, fe80::1` → 接受（gen=2、transport=300）；`LHIF mapping netif=0 queue=3 result=0`（`rpc #48`）；helper `applying` → `configured` → `sending` → `confirmed` |
| 14:59:41 | helper `prefix-derived` → `sending` → `confirmed`（全局前缀重新确认） |
| 14:59:44 | `pecm30-dpmaif: IMS RX ... generation=2`（新代数据面） |
| 14:59:49 | `3GPP registration idle -> registering -> home`、`attached`、MM `enabled -> registered` |

验收快照（`status-after-hotplug.txt` / `mmcli-after-hotplug.txt`）：
`mode=registered`、`active-services=5`、`private-interface-confirmed=300`、`private-interface-generation=2`、
`private-interface-withdrawn=false`、`private-interface-rejected=false`、`private-global-confirmed=true`、
`voice-available=true`、`sms-available=true`、`modem-bearers=[('ims',1,true,300)]`；
`mmcli -m 0`：`state: registered`、`access tech: lte, 5gnr`、`registration: home`、`packet service state: attached`；
`mmcli -i 0`：`active: yes`、`imsi: 460000000000000`、`iccid: 89860000000000000000`（与拔插前一致）。
`md_exceptions=0`、`ims_stop_stage=0`、`speech_fault=0`、`speech_online=Y`。抓包停止后已恢复 `at_rx_dump=0`。

## 4. 本轮实际部署的资产（与设备 sha256 已核对）

| 资产 | SHA256 |
| --- | --- |
| `/usr/lib/ModemManager/libmm-plugin-pecm30.so` | `a7438d01f92b631b0b2ad643ccce49ab58ea46ce41fc5299a580bb50e60730e5` |
| `.../delta-v1/isolated/pecm30-ims-private.py` | `d30ec7a4f4ce7b78162bcf2c4b35a7e5aae956853ffad49504b95ba8b8d1d34d` |
| `.../delta-v1/isolated/pecm30-ims-netagent.py` | `3f35a449c5b1e5e906d7a21d1fb06b3b8114f18e8993549ee5172d00b9156f5c` |
| `/var/lib/pecm30-ims-boot-tools/pecm30-ims-native-register.py` | `293f81303a896b485042255779946961d5b54a5d0826ad8f084fc990a6786b5b` |
| `/var/lib/pecm30-ims-boot-tools/manifest.json` | `a9e506675481fea60573fb83e0647308e3ded308175dce0267b7e301da8be69a` |
| `/etc/systemd/system/ModemManager.service.d/40-pecm30-ims-stop.conf` | `09a536ecdf52f6e5cd8fb0749b931e4fba08db53724e379a31cd25d34064d3f8` |
| `/var/lib/pecm30-radio-startup/bundle.json` | `4b9e98d1752dabc1ebf7e60a94a3404f4f8ae7dee8559f1bd02191dd10aa2e54` |

主机副本：`out/pecm30-sim-hotplug-20261214/`（`v2/` 为最终版构建树，`pecm30-ims-netagent.v2.py` 为源，
部署脚本 `v2/deploy2.py`～`deploy4.py` 分别对应第 1～3 轮增量；`mm-v1/` 为插件源码与对象）。
**改动目前只在 `out/pecm30-sim-hotplug-20261214/` 树内**，尚未回写到 `scripts/` 旧树（两树基线不同，
`scripts/test-pecm30-ims-netagent.py` 的精确计数断言若合回需同步）。

回退：设备 `/var/lib/pecm30-sim-hotplug-20261214/before{,-v2,-v3,-v4}/` 存有每轮部署前文件。

## 5. 仍然留下的问题

- 换卡（不同 ICCID/IMSI）：MM 重探测 → IMS Stop → 需复位（未实测）。
- 拔卡期间的通话/短信进行中状态、连续多次拔插的稳定性未验收。
- 同卡热插拔后**没有**再次实际拨号/收发短信（只确认了 IMS `registered`、`services=5`、
  `voice/sms-available=true`、generation=2 数据面有 `IMS RX`）；拨号与短信本身在热插拔前已验收。
- `201` 中间 transport 的失败 LHIF mapping 属基带行为；当前只保证“请求计数下界”，若以后基带重试次数继续增长，
  该约束仍成立，但不再能检测“多映射成功”的异常（成功映射仍按 generation 与 ready/queue 校验）。

---

## 6. 双卡（双槽）同时热插拔对照（2026-12-14 15:17–15:45 UTC，同启动 `8c06ed31`）

背景：用户放入第二张卡（槽2）后，先“两张卡同时拔出、再同时插回”。该轮在同一个启动内完成，未复位。

**结果分两部分：**

1. **热插拔逻辑对槽1 有效**，与上一轮单卡结论一致：15:18:49 MM `home -> searching`、`attached -> detached`；
   15:18:51 `+EUSIM: 1, 2, 2`（gsmtty2）→ MM `check_for_sim_swap`（ICCID/IMSI 未变）；
   15:19:19 `searching -> registering -> home`、`registered`，access tech 回到 `lte, 5gnr`；
   同一启动内 IMS 控制面自动恢复：收尾 GetStatus `mode=registered`、`active-services=5`、
   `private-interface-confirmed=700`、`private-interface-generation=4`（见 `final-after-cleanup.txt`）。
2. **基带始终只枚举出 1 张 SIM（槽1）**，第二张卡从未被基带识别：
   - `AT+ESLOTSINFO?`（15:30:59 抓包）→
     `+ESLOTSINFO: 2, "+CPIN: READY", "1", "0", "3B9795801F4780…", "", "89860000000000000000", "ERROR", "1", "1", "", "", ""`
     —— 槽2 sim-state=0（absent）。
   - `AT+ESIMS?`（15:31:01）→ `+ESIMS: 255`；全程无 `+EUSIM: 2,…`、无槽2 `+ESIMIND`。
   - ModemManager 始终只有 `SIM/0`（`SimSlots` 仅 1）。
   - IDA 反编译原厂 RIL `RmcSimBaseHandler::decodeEslotsinfo`（0x1f8bec）：每槽 6 字段，末位 sim state；
     槽1=1 present、槽2=0 absent，与基带响应一致（不是插件解析问题）。
   - Android 侧同一台机器 `ro.boot.opt_sim_count=2`、`persist.radio.multisim.config=dsds` → 硬件确为 DSDS 双槽。

**已排除（本轮实测）：**

- **pinmux 不是瓶颈**：MT6853 正确公式 `0x10005000 + 0x300 + 0x10*(p*4/32)`，位 `(p*4)%32` 起 4 bit
  （**不是** `p//8`），读 `/dev/mem`：GPIO 77（SIM1 hotplug）、119–124（两槽 SCLK/SRST/SIO）全部 `mode=1`，
  与 Android `gpio_init_default` 一致（119=SIM2_SCLK、120=SIM2_SRST、121=SIM2_SIO、122=SIM1_SIO、
  123=SIM1_SRST、124=SIM1_SCLK）。此前读出 mode=0 是偏移算错的误读。
- **运行期补上 vsim2 不会触发基带重新发现槽2**：临时模块 `out/pecm30-vsim2-20261214/pecm30-vsim2.c`
  （ko 在设备 `/var/lib/pecm30-vsim2-20261214/`）把 vsim2 设 1.8 V 并 enable（15:38:51：
  `set_voltage(1800000) -> 0`、`enable -> 0 state=1`），30 s 内无任何新 URC、MM 不变。
  推断：槽2 只在基带上电早期（boot 后约 30–90 s）探测过一次，当时 vsim2 是关的
  （vsim1 是 lk 留下的 enabled 1.8 V、0 users），失败记 ERROR 后基带不再重试——DT 里也只有 SIM1 的 hotplug EINT。
  另：手工从 7/8 号 AT DLCI 补发 `AT+ESIMS=1` / `AT+ESLOTSINFO=1` 未见变化（当时已判 absent 且 vsim2 才刚开）。
- **AT 直通通道限制**：`/dev/gsmttyN`（n_gsm DLCI）可临时发 AT，但**每个 DLCI 一次性**（关闭重开无响应）；
  本轮耗尽 DLCI 6–10（11/12/13/20 不通），设备上当前没有空闲 AT DLCI；MM 在用的
  gsmtty1/2/3/5/44/45/58/59 不要动。Android mux 表显示 sim_count=2 时 DLCI 6 为第二 AT 命令通道，
  Android RIL init 会发 `AT+ESIMS=1`、`AT+ESLOTSINFO=1`。
- 参考线索（未定论）：Android 运行时 `md_attr_node` 只有 `mediatek,md_product_name_model_id=0x4e49`
  （loader 已同样回答）、`mediatek,md_drdi_rf_set_idx=0x28`；Android 主动查询的 property 只有
  `ro.build.version.svn.c/svn/ota`、`ro.oppo.operator`；参考内核 `port_cfg.c` 无 PMIC 端口；
  基带 ROM 字符串含 `turn on vsim%d`、`vsim%d:3.0V/1.8V`、`DRV_ICC_PMU_setVolt`、
  `SLOT2 but not AU operator!!` 等。mainline `mt6853-pecm30.dts` 完全不引用 vsim 调节器。

**遗留 / 下次继续（按优先级）：**

1. 让 **vsim2 在基带启动前**处于 enabled 1.8 V，然后复位验证槽2 是否出现（看 `+EUSIM: 2` / `+ESLOTSINFO?` / MM 是否出现 `SIM/1`）。
   障碍：还没找到 `pecm30_md_loader` 是谁/何时加载的（journal 14:57:43，boot 后约 10 s；无 modules-load.d、
   无对应 systemd 单元）。先找加载点（`grep -rn pecm30_md_loader /etc /usr/lib/systemd /usr/local`、
   `journalctl -b | grep -i modprobe`、initramfs），再用早期 systemd 单元先 insmod vsim2，
   或在 DTS 把 vsim2 设 always-on 重建内核/启动镜像。
2. 若提前上电后槽2 仍不出现：在 MM 插件 init（或原生 helper）按 Android RIL 顺序补 `AT+ESIMS=1` / `AT+ESLOTSINFO=1`；
   或补 CCCI 的 SIM 相关 ioctl（`CCCI_IOC_UPDATE_SIM_SLOT_CFG`、`CCCI_IOC_ENABLE_GET_SIM_TYPE`、
   `CCCI_IOC_SIM_SWITCH`，见参考 `eccci/fsm/ccci_fsm_ioctl.c`）。注意重启 MM 会影响当前 IMS 会话，需评估。
3. 若要支持**槽2 热插拔**本身：DT 目前只有 SIM1 的 hotplug EINT 属性（fragment@41），
   `port_rpc.c` 查不到 EINT 属性会返回 -12；需要补槽2 EINT 定义。
4. 用户已在 2026-12-14 收尾后**取走第二张卡**，短期无法再复测槽2；槽1 单卡（同卡热插拔 / IMS 恢复）不受影响。

## 7. 本轮收尾状态（2026-12-14 15:45 UTC）

- 设备仍在同一次启动 `8c06ed31`，**未复位**：`mmcli -m 0` = `registered` / `5gnr` / `attached`，
  `SIM/0` active；IMS `GetStatus` = `mode=registered`、`active-services=5`、`private-interface-confirmed=700`、
  `private-interface-generation=4`；`md_exceptions=0`、`ims_stop_stage=0`、`speech_fault=0`。
- 诊断设施已关：`at_rx_dump=0`；`pecm30-simhotplug-capture.service` 已 stop（transient unit 已消失）；
  `pecm30_vsim2` 已 rmmod（vsim2 回到 `disabled/off`；vsim1 仍是 lk 留下的 `enabled 1.8 V, users=0`）。
- 证据（主机）：`artifacts/pecm30-sim-hotplug-20261214/device/`
  - `dualsim-8c06ed31.log`（双卡热插拔全程抓包，1.7 MB）
  - `dualsim-evidence.txt`（关键行摘录）
  - `final-before-cleanup.txt`、`final-after-cleanup.txt`（含 mmcli/IMS/regulator/params 快照）
- 设备端保留（长期参考，勿放 /tmp）：`/var/lib/pecm30-sim-hotplug-20261214/`（dualsim 日志、snap.sh、final-*.txt）、
  `/var/lib/pecm30-vsim2-20261214/pecm30-vsim2.ko`。`/tmp` 仅有临时抓取脚本（atprobe.py、atsession.py、dumpmux*.py、readmux.py），重启即失。
