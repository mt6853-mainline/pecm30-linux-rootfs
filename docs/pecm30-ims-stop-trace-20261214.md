# PECM30：`Stop` 拒绝的 AT 级现场（2026-12-14）

用部署版 loader 的只读诊断参数抓到停用过程的原始 AT。方法：`at_rx_dump=1`
（`/sys/module/pecm30_md_loader/parameters/at_rx_dump`，`0644`），随后一次 `Stop`，
`dmesg` 过滤 `at payload` 并还原 ASCII。启动 `3b993af8-b443-4848-b046-4d847b30e2ab`，
注册中（服务 5、LTE）。原始数据：`artifacts/pecm30-ims-stop-probe-20261214/stop-at-rx-dump.txt`。

## 1. 基带侧时序（monotonic 秒）

| 时刻 | 方向 | 内容 |
| --- | --- | --- |
| 107.97 | AP→MD | `AT+EIMSCFG=0,0,0,0,0,0`（`Stop` 的第一条） |
| 107.99 | MD→AP | `OK` |
| 107.99 | MD→AP | `+EIDRS: 0` |
| 107.99 | MD→AP | `+EIREG: 0,0,5,0,0,10,0,3`（未注册，RAT 10） |
| 107.99 | MD→AP | `+CIREGU: 0` |
| 108.00 | MD→AP | `+ESIPREGINFO:0,"outgoing","request","DE-REGISTER",0,"",""` |
| 108.71 | MD→AP | `+ESIPREGINFO:0,"incoming","response","DE-REGISTER",200,"OK"`（SIP 注销 200 OK） |
| 108.71 | MD→AP | `+EIREG: 0,0,5,0,0,10,0,1`、`+EWFC: 0` |
| 108.71 | MD→AP | `+EIMSPDN: "notify", 1, 0, "ims"` |
| 108.78 | MD→AP | **`+EIF: 100, ifdown, 0`**（模组自己宣告接口下线） |
| 109.33 | MD→AP | 对我方 `AT+EIF=100,"ifst","down",0` 的回答：**`+CME ERROR: 5636`** |

（同期还可见 MM 的常规轮询：`AT+CEREG?`→`+CEREG: 3,1,"99FC",…`、`AT+CGATT?`→`+CGATT: 1`、
`AT+COPS?` ×2。）

## 2. 三个结论

1. **模组在 `EIMSCFG=0` 之后自行完成 IMS 注销**：SIP `DE-REGISTER` 得到 200、`EIREG` 状态 0。
   也就是“停用”的实质工作在基带侧已经成功。
2. **没有 `+EIMCFLAG: 0` URC**。控制器的 `off_seen` 只在收到该 URC（或已知引擎已关）时置真，
   因此 `CONFIG_DISABLE` 被接受后停用链**不会自动推进**，只能等 30 s 截止或等接口事件。
3. 模组随后主动给出 `+EIF: 100, ifdown, 0`，但**拒绝我方对同一状态的确认**（`+CME ERROR: 5636`）。
   这与厂商 RIL 的语义一致：`NetAgentService::confirmInterfaceState` 在接口 id 已失效时
   `ignore to send Ifst confirm`——已失效的下线通知只记录、不回确认。

## 3. 修复设计（据此定稿）

1. **助手**：下线确认被拒且 `pending` 是 down 时，不再 `hold()` 隔离，而是
   `reject_withdrawn()`：复核本地已无地址、接口 down，写 `rejected`/`withdrawn-unconfirmed` 日志，
   `phase='idle'`、`owner=None`，回 `WITHDRAWN <token>`，然后继续服务，等待 `RELEASE`。
   up 方向被拒仍按原样隔离并终止（未证实的上线不可释放）。
2. **插件**：`PRIVATE_REJECTED` 的期望回复按方向区分（`HELD` / `WITHDRAWN`）。
   down 被拒时置 `withdrawn` 证据、清 `event/queued_*`、把 `up/active/mtu` 归零，
   随后显式**推动停用链**：`configuration_attempted && !off_accepted` → 重发 `+EIMSCFG=0`；
   `!off_proved` → `+CIREG?`（`OFF_REGISTRATION`）；否则 `restore_reporting → unsubscribe → RELEASE`。
3. **停止证明**：允许用“`EIMSCFG=0` 被接受 + `EIREG` 未注册 + SIP `DE-REGISTER` 200”作为
   引擎关闭的等价证明，不再强依赖 `+EIMCFLAG: 0`；`GetStatus` 里同时暴露
   `private-interface-withdrawn`、`private-interface-mm-error`、`private-interface-cme`。
4. 交付与门禁：插件可由 `out/pecm30-ims-settle-20261214/mm-v1` **逐字节复现**（在同一输出目录重建
   得到 `9bc93bb4…`，已实测），因此改动可在同一树上重建、逐个测试后按冷部署流程安装。

## 4. 实现与实机结果（2026-12-14 21:5x 追加）

§3 设计已全部落地并以 plugin `ec1bd309…` / 助手 `2d3752e2…` 部署，实机 4 次验收通过：
`Stop` 返回 `mode=stopped`、`registered=false`、`engine-off-proved=true`、
`private-interface-withdrawn=true`；`events.jsonl` 记录
`sending(up=false) → rejected(5636) → withdrawn-unconfirmed → stopping → stopped → unloading → released`，
DMA 干净卸载（`pecm30_dpmaif` 不在、`/run/netns` 空、无 `ims_hold` 隔离），基带保持 `home/attached`。
停用后复位，开机自愈自动注册 `services=5` 连续成功。同一启动内 `Start` 仍不可行
（`rpc_lhif_requests` 本启动不回落），语义是"停用 → 复位 → 自动注册"。
详见 [撤接口降级修复](pecm30-ims-stop-withdrawfix-20261214.md)。
