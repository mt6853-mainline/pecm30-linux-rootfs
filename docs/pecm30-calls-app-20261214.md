# PECM30：安装 gnome-calls 通话 App（2026-12-14）

> **2026-12-14 21:56 本地更新**：§5.3 去电状态停留 `dialing`、§5.4.1 来电号码 `unknown` 已修复并实机验证；
> 另修复开机语音意向回收的 `call-idle` + `route-before-write` 缺口。新增 §5.5–§5.7。
> 当前启动 `cf8616a4…`，MM 插件 `9abfcb98…`，reconcile `dc7e5a09…`。

接 [IMS 语音通话实机验收](pecm30-ims-calltest-20261214.md)。目标：给 Plasma Mobile rootfs 装一个可用的
通话 App，接到已修好的 ModemManager/Call/IMS 语音链路上。

## 1. 现状（本文件写作时）

- `gnome-calls 51.1-2` 已从 Arch Linux ARM 仓库安装（连带 `callaudiod 0.1.99-3`、`gsound`、`libgmobile`、
  `feedbackd`、`libgee`、`folks`、`gom`、`libpeas-2`、`sofia-sip`）；`/usr/share/applications/org.gnome.Calls.desktop`
  已出现，可像普通应用一样从启动器打开。
- 原包装的 ModemManager 插件 `libmm.so` 一启动就 **SIGSEGV**；根因已定位并修复（见 §2、§3），
  修好后 Calls 开始正常加载：provider `ModemManager` 加载 `mm` 插件 → 识别 `Modem.Voice` →
  `Adding new voice-capable modem /org/freedesktop/ModemManager1/Modem/0` → `Adding origin MTK2`。
- **UI 实测**：13:06 UTC（21:06 本地）用户从 Calls 向 13800000000 发起**去电**，MM 收到 `CreateCall`/`Start`，
  但 AT+CLCC 返回 `Unknown error`，约 17 s 后 `dialing → terminated (unknown)`；**去电失败**，见 §5.1。
  来电 UI 路径仍未在界面里实测（音频/接听已被 20:15 的脚本实测覆盖）。

## 2. 崩溃根因：未知 MM 接口没有 GDBusInterfaceInfo

启动日志在打印两个接口名后崩在 `libmm.so` 的 `interface_added_cb()` 上（`g_debug("... `%s' ...", info->name, ...)`）：

```
ModemManager interface `org.freedesktop.ModemManager1.Modem.Simple' found ...
ModemManager interface `org.freedesktop.ModemManager1.Modem.CellBroadcast' found ...
SIGSEGV
```

- gnome-calls 通过 `libmm-glib` 的 `MMManager`（`GDBusObjectManagerClient` 子类）拿对象/接口。
- `libmm-glib` 的 `get_proxy_type()`（`mm-manager.c`）只认识固定的标准接口表，其它接口回退
  `G_TYPE_DBUS_PROXY`（普通 `GDBusProxy`，无 introspection info）。
- `GDBusObjectManagerClient` 建 proxy 时又带 `DO_NOT_LOAD_PROPERTIES|DO_NOT_CONNECT_SIGNALS`，不会自己 introspect；
  `g_dbus_interface_get_info(interface)` 因此返回 `NULL`，gnome-calls 的 `interface_added_cb()/interface_removed_cb()`
  直接解引用 `info->name` → SIGSEGV。
- 触发接口是本机插件自建的 **`org.freedesktop.ModemManager1.Modem.Pecm30.Ims`**（不在 libmm-glib 表里）。
  `gdbus introspect`/`busctl introspect` 证实其 XML 正常（10 个 method、无属性），不是插件导出错误；
  `GetManagedObjects` 的接口集合也与 introspect XML 一致（15 个 interface）。
- 这是 gnome-calls 上游的健壮性缺陷（main 分支同样未判空）；别的 modemb 客户端遇到第三方 MM 接口也会崩。

## 3. 修复：gnome-calls 插件判空回退

`plugins/provider/mm/calls-mm-provider.c` 增加辅助函数并在两个回调里用它：

```c
static const gchar *
interface_name (GDBusInterface *interface)
{
  GDBusInterfaceInfo *info = g_dbus_interface_get_info (interface);
  if (info != NULL)
    return info->name;
  if (G_IS_DBUS_PROXY (interface))
    return g_dbus_proxy_get_interface_name (G_DBUS_PROXY (interface));
  return NULL;
}
```

`interface_added_cb()` 与 `interface_removed_cb()` 的 `info->name` 改为 `interface_name()`（日志对 NULL 打
`(unknown)`），其余逻辑不变。补丁：`artifacts/pecm30-calls-app-20261214/calls-mm-provider-null-info.patch`。

### 设备上构建与安装

设备上装了构建工具（pacman，TUNA 镜像，一次性）：
`gcc`、`vala`、`meson`、`ninja`、`pkgconf`、`glib2-devel`（提供 `glib-mkenums`；Arch 的 `glib2` 不带它）。

```
源码   /home/alarm/build-calls/calls-51.1   （gnome-calls 51.1 release tarball，含 subprojects/libcall-ui）
构建   meson setup build --buildtype=release -Dtests=false -Dgtk_doc=false -Dmanpages=false
       ninja -C build plugins/provider/mm/libmm.so          # 78 个目标，约 1 分钟
产物   build/plugins/provider/mm/libmm.so  sha256 8bc2869719ce9bf8ce12eb84e799d13f8318c7bc41115050cb48b65e17fcfc16
备份   原插件 /var/lib/pecm30-calls-app-20261214/libmm.so.orig  sha256 bfc1d798f80b386223fe8e15ee23d9dc6c1448708eb1047e9f59e1f71b7c540f
安装   install -m 0755 .../build/plugins/provider/mm/libmm.so /usr/lib/calls/plugins/provider/mm/libmm.so
```

回退：`sudo install -m 0755 /var/lib/pecm30-calls-app-20261214/libmm.so.orig /usr/lib/calls/plugins/provider/mm/libmm.so`。
（只替换了 gnome-calls 自带的 MM provider 插件；未改 gnome-calls 主程序、未改 ModemManager 插件/内核/分区/NV/USB 角色。）

## 4. 修后的启动验证（SSH 内以用户 alarm 跑，12 s）

```
ModemManager interface `...Modem.Simple' found ...            （已知类型，info 正常）
ModemManager interface `...Modem.CellBroadcast' found ...
ModemManager interface `...Pecm30.Ims' found ...              （新增：判空回退，不再崩）
... Modem.Voice found ...
Adding new voice-capable modem `/org/freedesktop/ModemManager1/Modem/0'
Adding origin MTK2
```

- **Polkit**：`org.freedesktop.ModemManager1.Voice` 的 policy 是 `allow_active=yes`。从 SSH（无 seat 的 session）
  启动会被 MM 拒绝（`PolicyKit authorization failed`）；放进用户**当前活动的登录会话**（`session-1.scope`，
  seat0/wayland/active）就通过——从 Plasma 桌面启动器打开自然就在该会话里。
- 已知非阻塞告警：`CallsMMOrigin: Failed to get 3gpp location service: Invalid Cell ID: longer than the maximum
  expected (8): '221019002'`；`Could not query call waiting status: ...NoNetwork`（MM 内置 CW 查询未实现/无服务）；
  `callaudiod: no available output found!`（callaudiod 想找带 voicecall profile 的 PulseAudio 声卡）；
  BlueZ/key-file folks 的 `/root/.local/share/...` 权限提示（用 `setpriv` 手工启动且 HOME 传错时出现，正常桌面启动无此问题）。
- 通话音频仍由 MM 插件自己的 speech 后端完成（`/etc/pecm30-speech.ini`，`output-device=1`），不走 PulseAudio；
  callaudiod 找不到 voicecall 声卡只记日志，不切换任何 Profile。

## 5. 去电实测（成功）与剩余缺陷

### 5.1 21:06 首次去电（Calls 界面，实际接通）

13:06:37 UTC 从 Calls 拨 13800000000：`create voice call` → `dialing (outgoing-started)` → 13:06:41 内核
`mtk_dai_pcm_hw_params id 42 rate 48000`（语音 PCM 起）→ 13:06:55 `dialing → terminated (unknown)`。
intent 的 `call-id=2`、`transaction-id=4` 说明 speech 事务确实起过。**所以这一通是接通了的**（用户确认"去电确实拨通"），
13:06:55 的 `terminated (unknown)` 是对方/本端结束，并不是失败；此前本文误记为失败，现更正。

### 5.2 21:23 去电实测（观察器 1 s 采样，成功）

21:23:25 起 `pecm30-ims-callwatch.py`（150 s）；21:23:28 以 active-session（`session-1.scope`）身份
`Voice.CreateCall(number=13800000000)` 得 `/Call/3`（随后 MM 已经开始 Start，故手动 `Call.Start` 返回
`not in unknown state`；同一时刻 Calls 也识别为 `New outgoing call`）：

| UTC | 观察 |
| --- | --- |
| 13:23:24 | 基线：`speech-phase=idle`、call-id 2、transaction 4、`Calls=[]` |
| 13:23:28 | `Call/3` 出现：`unknown → dialing (outgoing-started)`、Direction=outgoing |
| 13:23:32 | `speech-phase=starting`、call-id 2→3 |
| 13:23:36 | **`speech-phase=active`、`audio-ready=true`、`call-id=3`、`transaction-id=5`**；用户确认「正是拨通状态」「通话声音也正常」 |
| （通话期间） | loader `speech_online=Y`、`speech_fault=0`、`md_exceptions=0`、`speech_tx/rx_packets=6/13` |
| 13:24:52 | `Call.Hangup` → `[modem0/call3] call state changed: dialing -> terminated (terminated)` |
| 13:24:56 | `speech-phase=stopping`、`audio-ready=false`、`Calls=[]` |
| 13:24:57 | `speech-phase=idle`、`transaction-id=6` |
| 之后 | intent `phase='call-idle'`、`call-id=3`、`transaction-id=6`、`sequence=41`；loader `speech_online=Y`、`speech_fault=0`、`md_exceptions=0`、`speech_released=N`（预期，退役属停机流程）；`GetStatus` 无 fault |

**结论：去电拨通、双向语音（用户听感）与挂断释放均通过。** 证据：
`artifacts/pecm30-calls-app-20261214/{05…10}`。

### 5.3 缺陷：MM 的 Call 状态整通停在 `dialing`（已修复，见 §5.5）

- 整通（13:23:28–13:24:52）观察器里 `Calls[0].State=1 (dialing)`、`StateReason=1 (outgoing-started)`，
  **从未出现 `active(4)`**；journal 也只有 `unknown -> dialing` 与 `dialing -> terminated`。
- 伴随每 3 s 的 `couldn't load call list: Unknown error`（13:23:28 起直到挂断）：这是 `AT+CLCC` 在 IMS 通话期间
  返回裸 `ERROR`（`MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN`，来自 `mm-broadband-modem.c:modem_voice_load_call_list`）。
- 插件 `scripts/mm-ims-voice-pecm30.inc:pecm30_voice_poll_finish()` 已有容错（CLCC 报 `MM_MOBILE_EQUIPMENT_ERROR`
  且 `epoch && pecm30_voice_live(&self->ims_calls)` 时吞掉错误），**但去电没有满足该条件**：`ims_calls` 的槽位主要靠
  `+ECPI` 去电消息 130/… 维护，观察到的现象说明去电建立后 live 判据不成立或 epoch/分支没走到。
- 影响：Calls 界面全程显示 "Calling…"（不会切到 in-call 计时界面）；历史记录状态为 Calling…→Call ended；
  MM 层无法反映真实 active 状态（但不能影响已实测的语音和释放）。
- 待修（下次通话会话）：查 `pecm30_voice_event_hint()` 的 `+ECPI` 去电分支（message 130 → dialing 之后
  131/132/… 的状态与 slot 方向/epoch），并让 `pecm30_voice_poll_finish()` 的去电窗口同样能容忍 CLCC 的
  `MM_MOBILE_EQUIPMENT_ERROR`（或维持 outgoing live 槽位），使 `mm_iface_modem_voice` 能拿到 `active` 状态。

**根因（13:34 UTC 外呼 + MM DEBUG 抓包，`debug-1334-mm-journal.log`）**：去电 dialing 的 `+ECPI` 是
`+ECPI: 1,130,0,0,0,0,"13800000000",129,""`，第 6 字段 mode 为 **0**（不是 20）。旧
`pecm30_voice_event_hint()` 开头要求 mode 20，130 被当作非法/释放处理并因槽位 UNKNOWN 返回 FALSE，随后
2/6 也因槽位不存在被拒，`pecm30_voice_live()` 为假，CLCC 的 `ERROR` 不能被容错，Call 一直停在 dialing。
**修复**：`scripts/pecm30-ims-voice.h` 识别 `dialing = !incoming && message == 130 && mode == 0 && count >= 7`，
其余仍要求 mode 20；130/2/6 用槽位保存的号码填 hint 并允许绑定已有出局对象。
**实测（21:53，启动 `cf8616a4…`、插件 `9abfcb98…`）**：`dialing → ringing-out → active`，随后正常挂断；
journal 不再出现 `couldn't load call list`。证据见 §5.5。

### 5.4 其他待办

1. **来电 UI 实测（已完成，见 §5.6）**：13:55 UTC 另一部手机拨入，Calls UI 显示 `13800000000`（不再 unknown），
   接听后 `ringing-in → active`，挂断后释放干净。
2. 首通 `Call.Accept` 的 `+CME ERROR: 100`（仅在 12:09 自动接听脚本于首个 `+ECPI 0` 后约 0.3 s 立即 `ATA` 时复现）：
   13:28:40 与 13:55:26 两次 UI/人工接听均一次 `ATA` 成功，属亚秒级自动接听竞态；未改 MM 核心 `mm-base-call.c`。
   若以后写自动接听脚本，应等 `+CRING`/第二个 `+ECPI 0` 后再发 `ATA`。
3. 屏幕尺寸/图标：gnome-calls 在 Plasma Mobile（手机屏）下的 UI 适配未看（未修）。
4. `calls-daemon` 自启（已确认可用）：`/etc/xdg/autostart/org.gnome.Calls-daemon.desktop` 由
   systemd-xdg-autostart-generator 生成 `app-org.gnome.Calls\x2ddaemon@autostart.service`；本次启动 13:49:52 起
   `gnome-calls --gapplication-service` (PID 2753) 自动运行，来电 UI 能出现。
5. `callaudiod`/`libcallaudio` 告警（保留，无害）：每通电话有 `card has no voice profile and no usable sink/source`
   及 `SelectMode unsuccessful` / `assertion 'error && error->message' failed` CRITICAL；通话音频由 MM 插件的
   speech 后端直接驱动，实测双向语音正常，故不禁用（禁用 DBus 服务也会让 libcallaudio 报错）。
6. 设备上 `gnome-calls` 由 autostart 运行（PID 2753），日志 `/home/alarm/calls-run.log`；构建工具与构建树
   `/home/alarm/build-calls/` 留在设备上（长期资产在主机 `scripts/`、`out/`）。
7. 开机语音意向回收（已修复，见 §5.7）：旧 reconcile 只接受 `channel-idle`，真实通话结束遗留的
   `phase='call-idle'` + 尾部 `route-before-write` 会抛 `ValueError` 并阻塞自动注册。

### 5.5 21:53 去电实测（修复后）

启动 `cf8616a4…`，MM 插件 `9abfcb98…`，MM 日志 INFO。`pecm30-ims-callwatch.py --interval 0.5`：

| UTC | 观察 |
| --- | --- |
| 13:53:37 | `Call/0` 创建：`unknown → dialing`，Direction=outgoing(2) |
| 13:53:41 | `dialing → ringing-out`，`speech-phase=starting`，PCM id 42 起 |
| 13:53:44 | `speech-phase=active`、`audio-ready=true`、`call-id=1`、`transaction-id=1` |
| 13:53:45 | `ringing-out → active`（`+ECPI 6`） |
| 13:53:53 | 脚本 `Hangup` → `active → terminated (terminated)` |
| 之后 | `Calls=[]`、`speech-phase=idle`、`audio-ready=false`、intent `phase=call-idle`、`call-id=1`；loader `speech_online=Y`、`speech_fault=0`、`md_exceptions=0` |

全程无 `couldn't load call list` 报错。13:34 的上一轮调试外呼在 ringing-out 后 11 s 被脚本挂断（未接通），
用户确认没有接到；13:53 这通在 ringing-out 后 4 s 进入 active。

### 5.6 21:55 来电号码、接听与释放实测（修复后）

- 修复前（13:36 UTC `Call/7`）：gnome-calls 日志 `New incoming call (...) from (null)`，UI 显示 unknown。
- 根因：`Pecm30VoiceSlot` 不保存号码；`pecm30_voice_merge()` 生成的 `MMCallInfo.number` 恒为 NULL。
- 修复：`scripts/pecm30-ims-voice.h` 槽位增加 `gchar number[34]`；`pecm30_voice_number()` 解析可选引号/前导 `+`
  的纯数字；`+EAIC` 的 `fields[1]` 与 `+ECPI` 的 `fields[6]` 写入槽位，`pecm30_voice_merge()` 填 `report->number`。
- 实测（13:55 UTC）：`+ECPI: 1,0,0,1,1,20,"13800000000",129,"<tel:13800000000>"` → `Call/1` `State=3 ringing-in`、
  `Number="13800000000"`；gnome-calls `New incoming call (...) from 13800000000`。
- 13:55:26 用户从 UI 接听：`ATA` 一次成功 → `+ECPI 132/6` → `ringing-in → active (accepted)`，`Number` 保持
  `13800000000`，`speech-phase=active`、`audio-ready=true`、`call-id=2`。
- 13:55:40 挂断：`+ECPI 133`、`+ESPEECH: 0,4,0`、`active → terminated`；`Calls=[]`、`speech-phase=idle`、
  `audio-ready=false`、intent `phase=call-idle`、`transaction-id=4`、`call-quiet-known=true`；loader
  `speech_online=Y`、`speech_fault=0`、`md_exceptions=0`。

### 5.7 开机语音意向回收：支持 `call-idle` 与 `route-before-write`（已修复）

- 现象：换插件后的启动 `7b269b17…` 中 `pecm30-ims-boot-register.service` 卡在 `ims_speech_state=unconfirmed`，
  reconcile 服务抛 `ValueError: unknown speech owner intent format`。
- 根因：真实通话结束遗留的 `/var/lib/pecm30-speech-owner/intent`（3854 B）为 `phase='call-idle'`、
  `call-id=5`、`transaction-id=10`，且尾部带 `route-before-write: <{...}>`；旧脚本只接受以 `}` 结尾的
  `channel-idle` 且要求 call/transaction 均为 0。
- 修复 `scripts/pecm30-speech-intent-reconcile.py`（sha `dc7e5a09…`）：RECORD 尾部允许 `route-before-write`
  （上限 6000 字符）；`phase` 接受 `channel-idle`（call/transaction=0）或 `call-idle`（允许非零），两者都要求
  `kernel-phase == 0`。测试新增 4 项（共 17 项通过），已部署到 `/var/lib/pecm30-ims-boot-tools/` 并更新 manifest。
- 实机：本启动 `cf8616a4…` 回收上一启动遗留的 call-idle intent，收据六项检查全 true
  （`foreign_boot/journal_trusted/lock_free/no_holder_fd/owner_dead/phase_idle`），随后自动注册
  `registered=true, services=5, voice=true`。

## 6. 证据

- 本轮修复与验证：`artifacts/pecm30-calls-fix-20261214/`（0700/0600，`SHA256SUMS`）：
  `callwatch-outgoing-v2.jsonl`、`outgoing-mm-journal.txt`、`callwatch-incoming-v2.jsonl`、
  `incoming-mm-journal.txt`、`incoming-calls-journal.txt`、`post-call-intent.txt`、`post-call-loader.txt`、
  `boot-register-receipt.json`、`reconcile-receipt.json`、`debug-1334-mm-journal.log`、`dead-boot-intent.txt`、
  `ims-voice-number-dialing.patch`、`speech-intent-reconcile-callidle.patch`、`test-ims-voice.txt`、
  `test-speech-intent-reconcile.txt`、`deploy.py`。
- 上一轮 App 安装：`artifacts/pecm30-calls-app-20261214/`（0600，`SHA256SUMS`）：
  `01-libmm-orig.so`、`02-libmm-patched.so`、`03-calls-run.log`、`calls-mm-provider-null-info.patch`、
  `modem0-introspect.xml`。
- 源码/构建树在设备 `/home/alarm/build-calls/`；原始插件备份在 `/var/lib/pecm30-calls-app-20261214/`；
  本轮部署前备份在 `/var/lib/pecm30-calls-number-20261214/before/`。
