# PECM30：同启动内 IMS 重注册（readmit）实测结果 —— 被基带侧 PIT 初始化阻塞（2026-12-14）

上轮 `Stop` 修复后，`Stop` 之后同一 Linux 启动内能否再 `Start` 一直是未定问题
（见 [撤接口降级修复](pecm30-ims-stop-withdrawfix-20261214.md) §6：当时只看到"助手单会话 + `rpc_lhif_requests` 不回落"）。
本轮用受控实验把它定位到**基带侧一次性 PIT 初始化**，并把三层门禁逐层剥开取证。

## 1. 实验方法

在 `out/pecm30-ims-readmit-20261214/` 放一份助手实验副本（不改部署版），只做三处"允许第二会话"的放宽：

1. 证据目录 `mkdir` → 已存在时复用；日志改名 `events-readmit.jsonl`；
2. `STATE (=/run/pecm30-ims-private)` 已存在时复用；绑定前清理陈旧 `manager` socket（若仍有监听者则拒绝）；
3. LHIF 计数门禁从"必须为 0"改为"以本会话开始时的计数为基线"：
   - 预检：`rpc_lhif_requests >= 0`；
   - `PrivateDma.start()`：把开始时的计数记入 `self.base`（不再要求 0）；
   - DMA 权威校验：`authority.baseline == self.base`（原为 `== 0`）。

流程：正常启动（开机自愈自动注册）→ `Stop` → 起实验助手 → `Start("volte-sms")`。三次尝试各一次启动，设备侧证据在
`artifacts/pecm30-ims-readmit-20261214/`。

## 2. 逐层结果

| # | 结果 | 失败点 | 含义 |
| --- | --- | --- | --- |
| 0 | 停用干净 | — | `Stop` 后 `/run/pecm30-ims-{control,notification}/lease` 已删，仅剩 `lock`；`dpmaif` 卸载、`/run/netns` 空、`rpc_lhif_requests` 停在 1 |
| 1 | 助手未起 | `STATE.mkdir` 已存在 | 单会话假设之一 |
| 2 | 助手 listening，`accepted` 后失败 | `PrivateDma.start()` 的"stale LHIF activity" | 第二层的 `rpc_lhif_requests == 0` 硬断言 |
| 3 | 助手走到 `loading`（netns + insmod 完成） | `check_status(fresh=True)`：**not a fresh initialized MD/AP queue pair** | 第三层：DMA 队列"首次初始化"断言 |

第 3 次现场（`dpmaif-state-after-second-insmod.txt`）显示**只有一项不满足**：

```
status= run=0 touched=0 pinned=0 irq=225 enabled=0 fault=0 error=0 pit_sw=0 pit_hw=00000000
        md_pit_init=00000000 bat_w=8191 bat_rel=0 frag_w=8191 frag_rel=0
        ul_arb=00000000 ul_index=00000000 ul_state=050009f0 ...
```

其余判据（`bat_w==frag_w==8191`、`budget_rx=0`、`pit_hw=0`、`ul_arb=0`、`ul_index=0`、`ul_state` 的
`(>>26)&63==1`）在第二次 insmod 后都成立，唯一失败的是 `md_pit_init & BIT(7)`。

## 3. 根因

`md_pit_init` 是驱动从**基带侧寄存器**读回的 `NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT`
（`pecm30-dpmaif.c` 的 `dpmaif_get_status`），而 AP 侧只在重载 dummy 时才写它
（`pecm30-dpmaif-hw.h:258/291`：先清 0，重编 PIT 后再写 `BIT(7)`）。
即 BIT(7) 表示**基带已初始化下行 PIT**这一侧状态；每次 AP 重编 PIT 都要顺手把它置回。

`Stop` 之后该位为 0，说明是**基带在 IMS PDN 拆除时清掉**，只有基带重新建立 PDN（即 MD 重启）才会再次置位。
而基带重新建立 PDN 的触发是它自己发 LHIF RPC（`rpc_lhif_remap` → `pecm30_dpmaif_remap_queue`），
这又要求 AP 侧先起队列——形成闭环。

因此：**同一 Linux 启动内无法重启 IMS，根因是基带下行 PIT 初始化是一次性的（每次 MD 启动一次）**，
不是用户态门禁过严。现有语义"停用 → 复位 → 开机自动注册"是正确的，本轮把它从"观察到"升级为"有寄存器级证据的结论"。

## 4. 副作用与恢复

- 每次失败的 `Start` 都把控制面置 `faulted`（`Private IMS transaction interrupted... retain intent`），
  `Recover` 仍拒绝（`requires an idle fresh owner and original ports 5/58`），只有复位可恢复。
- 第 3 次失败后残留：`pecm30_dpmaif` 已 insmod、`/run/netns/pecm30-ims-private` 存在；复位即清除。
- 实验助手目录（`/var/lib/pecm30-ims-readmit-20261214`）、临时 unit 已在收尾时删除；部署版助手/插件未改动。

## 5. 结论与后续

1. 不修改内核/驱动，就无法在界面上"关/开 IMS"而不复位；若将来要做，需要 dpmaif 驱动支持**已用队列的再初始化**，
   并且要有基带侧重新置位 PIT 的通路（或者接受一次定向 MD 复位）。
2. 当前用户体验应表述为：IMS 停用后需重启手机，开机会自动重新注册（连续 5 次实测成立）。
3. 本条不再是"未知阻塞"，而是已知且已解释的固件契约边界。
