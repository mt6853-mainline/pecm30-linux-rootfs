# PECM30 IMS 短信实测（2026-12-14）：LTE 下 SMSoIP 收发均通

本轮在**部署态**（未改任何代码、未刷分区、未动 NV）直接实测 IMS 短信，结论是**双向都通，且入方向由 IP-SM-GW 投递，即真正走 IMS（SMSoIP）而不是 NAS 信令**。

## 1. 环境

| 项 | 值 |
| --- | --- |
| boot | `31bdca86-56f9-431e-b440-60c692eee2b5` |
| 插件 | `ec1bd3094816c3ebac86148cf9950f6b80b9054f591b33ae6fed674e4c03bb81` |
| 驻网 | LTE，`46000` China Mobile，`home`，packet `attached` |
| IMS | `mode=registered`，`capabilities=5`，`requested/active-services=5`，`sms-available=true`，`sms-submit-quiet=true` |
| IMS 私网 | `private-interface-withdrawn=false`，`bearer-control.epoch=2`，`acknowledged=3`，`modem-bearers=1` |
| 短信端口 | `gsmtty5` 用于 MO/CNMA，`gsmtty2` 收到 MT URC |

## 2. 出方向（MO）

```
mmcli -m 0 --messaging-create-sms='text="PECM30 IMS SMS test",number=+8613800000000'
mmcli -s 0 --send
```

AT 轨迹：

```
[modem0/gsmtty5/at] --> 'AT+CMGS=31,"0001000D91685135933656F3000013D0E2B039838192CD2968DA9C82E8E5391D"<CR>'
[modem0/gsmtty5/at] <-- '<CR><LF>+CMGS: 84<CR><LF>'
[modem0/sms0] sent SMS message
```

结果：`state=sent`，`message reference: 84`。对端此前已确认收到。

## 3. 入方向（MT）——本轮的判据

用户从另一部手机向本卡发送普通短信 `ims1214`（RCS/5G 消息关闭），`gsmtty2` 同一行内先出现 **`+EPSI`**，紧接着是 `+CMT:`：

```
[modem0/gsmtty2/at] <-- '<CR><LF>+EPSI: sip:APP-HBHHhbqIPSMGW2AZX-03AZX011.ipsmgw.hbq.chinamobile.com<CR><LF><CR><LF>+CMT: ,27<CR><LF>0891683108301145F7240D91685135933656F300006221418131342307E9F63C268BD100<CR><LF>'
[modem0] SMSC address parsed: '+8613800000001'
[modem0] number parsed: +8613800000000
[modem0] timestamp: 2026-12-14T18:13:43+08
[modem0] converted SMS part text from GSM-7 to UTF-8: ims1214
[modem0/sms-list] SMS part (not stored) is from a singlepart SMS
[modem0/sms1] creating new singlepart SMS object
[modem0/gsmtty5/at] --> 'AT+CNMA=1,2,"0000"<CR>'  →  OK
[modem0] (pecm30) Incoming SMS acknowledged after native parsing, private archiving and MM acceptance
```

判据说明：`+EPSI: sip:…ipsmgw.hbq.chinamobile.com` 是 MTK 上报的 **IP-SM-GW（IMS 短信网关）标识**，
出现它代表这条短信是**经 IMS 承载（SIP MESSAGE / SMSoIP）投递**，随后固件才把它转成 `+CMT` 交给 AT 端口。
如果走的是 NAS 信令投递，同一位置不会出现 `+EPSI`。因此本轮不是"能收短信"，而是"能收 IMS 短信"。

MM 侧对象（`mmcli -s 1`）：`pdu type=deliver`、`state=received`、`text=ims1214`、`smsc=+8613800000001`、
`timestamp=2026-12-14T18:13:43+08`。

接收器的匹配式（`scripts/pecm30-ims-sms-receive.c:373`）已同时覆盖 `+CMT:`、`EIMSCMT:`、`EIMSCDS/CDS`，
本轮命中的是 `+CMT:`（MTK 在 SMSoIP 场景沿用标准前缀，另发 `+EPSI` 标注 IMS 通道）。

## 4. 无副作用复核

本轮回合前后 `GetStatus` 与 loader 参数完全一致，未产生任何降级或例外：

| 观测 | 前后 |
| --- | --- |
| `mode` / `registered` | `registered` / `true` → 同 |
| `active-services` | 5 → 5 |
| `private-interface-withdrawn` | false → false |
| `ims_speech_state` | `claimed-idle` → `claimed-idle` |
| `speech_online` / `speech_fault` | `Y` / `0` → 同 |
| `md_exceptions` / `ims_stop_stage` / `ims_stop_error` | `0` / `0` / `0` → 同 |
| `rpc_lhif_requests` | 1 → 1 |

## 5. 证据

`artifacts/pecm30-ims-sms-20261214/`（目录 0700、文件 0600，含 `SHA256SUMS`）：

| 文件 | 内容 |
| --- | --- |
| `getstatus-before.txt` / `getstatus-after.txt` | 收发前后 IMS `GetStatus` 原始 busctl 输出 |
| `mm-sms-session.log` | 2026-12-14T10:12:50Z 起 ModemManager DEBUG 日志（含完整 AT 交互，`+EPSI` 在 96 行） |
| `sms1-detail.txt` | 收到的 IMS 短信对象 |
| `state-after.txt` | 收发后 loader 参数快照 |

测试后 ModemManager 日志级别已从 DEBUG 恢复。

## 6. 结论与后续

- **IMS 短信（SMSoIP）双向可用已在部署态实测成立**：MO 走 `AT+CMGS`（返回 `+CMGS`），
  MT 由 IP-SM-GW 经 IMS 投递并正常 ACK（`AT+CNMA`）。
- 已补做：**NR（5G）下的同一验证**见 `docs/pecm30-ims-nr-20261214.md`（修复 dpmaif RA 槽后注册成功，收发均通）。原记录：此前 NR 下收短信失败的那次是"I​MS 未注册、NAS 未获允许"，
  与本轮条件不同；现在 IMS 已注册，可重做。
- 可观测性缺口（非缺陷）：`+EPSI` 目前只被当作噪声放过，`GetStatus` 不体现投递通道。
  若要长期可判，建议加只读字段 `sms-delivery-transport=ip-sm-gw|nas`（需改插件并同步四处静态摘要门禁）。
