# PECM30 短信实测：LTE 双向通过，NR 接收对照未通过

## 最新结论

2026-12-10，用户另行要求短信测试，并确认允许向此前指定号码单次发送
`PECM30 SMS test`。本轮不再适用上一无人值守任务的“不做短信测试”范围，
但仍未授权呼叫或蜂窝 IP/PDP/APN 测试，也没有扩大到这些操作。

**LTE 短信发送、对端实际收件、目标手机接收均已实测通过。NR 驻留窗口接收未通过：
同一条 `nr1210` 在 NR 窗口没有到达，切回 LTE 后收到。不能把 LTE 成功写成 NR 短信已修复。**

本轮没有部署新插件、重启 MM/MUX/基带/手机、抢读原始 TTY、刷分区、修改 NV、
切 USB 角色或调整 IMS/5GS NAS 短信配置。所有控制操作经 MM 的标准 D-Bus/CLI 接口完成。

## 身份和前置条件

- 只使用目标 `PECM30TEST000001` 的 WLAN SSH；同时核对 `/proc/cmdline` 中的
  `androidboot.serialno` 和 USB gadget serial，不使用其他 ADB 设备。
- 同 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、#303、bundle `33c8a4cd…`、
  实际插件 `8a28a6d9…`；完整软件身份见[正式软件冷启动验收](pecm30-budget-coldboot-20261210.md)。
- MM2924/start4133、MUX2877/start4050，均未重启；Messaging 已导出，支持 sm/me/mt，
  默认 sm。本轮开始时 MM 短信列表为空；磁盘上原有 3 个私有 PDU 档案不当作新来信。
- 每次 LTE 对照均先安排绑定目标 serial/boot 的限时恢复 timer，再用标准 MM 设置
  LTE-only。发送前独立核对真实 `lte/home/attached/registered`，不以模式设置成功代替驻网。

后续已在用户授权下继续 NAS/IMS 排查：NAS 请求与重新注册未改善，IMS 试验在
`EIMS=0` 被拒绝时停止，未实际启用 IMS；另有未部署的 IMS 接收候选及完整离线测试。
最新状态与 MM 诊断重启后的身份见[NR短信/IMS续作](pecm30-nr-sms-ims-20261210.md)。
以下 PID、计数和收发记录保留为本次 LTE 业务验收时的历史快照。

## 实际收发结果

| 测试 | 结果 | 证明边界 |
| --- | --- | --- |
| 单条外发 | 13:40:31 UTC 发起，13:40:56 返回成功，原厂 SMS 口5收到有效 `+CMGS: 83`；SMS0 为 sent | 仅发送一条 15 字符 GSM7 短信，目的号码与用户本轮确认一致；不公开完整收件号码 |
| 对端交付 | 用户明确确认收到 `PECM30 SMS test` | 不仅是基带提交成功；未请求或伪造运营商状态报告 |
| 新测试短信接收 | LTE 下 SMS5 为 received/deliver，正文精确为 `sms1210` | 用户本轮发送的普通短信，不是合成草稿或回灌 PDU |
| 积压测试短信 | 同时收到 `hello`、`hello3`、`hello4` | 不声称所有历史测试短信都已投递 |
| 中文 multipart | 一条真实三段短信经 MM 拼装后为 received，正文 163 字符 | 内容私有，不公开；不是中文或 multipart 外发验收 |
| NR 接收对照 | 恢复自动全 RAT、MM 报告 NR；13:45:40–13:47:42 UTC 的约两分钟窗口未出现用户已发送的 `nr1210` | 本轮接收对照未通过，不当作“跳过”或“NR 可用” |
| 同条短信 LTE 补投 | 13:48:13 UTC 再设置 LTE-only，13:49:28 的独立采样确认 LTE 且 SMS6 received，正文 `nr1210` | 没有要求用户重发这一条，也没有再从目标手机外发 |

本轮日志合计 **1 次 CMGS、9 次 CMT 通知、9 次成功 CNMA 确认，CMS 错误和确认失败均为 0**。
其中有 multipart 分段重投，最终没有重复创建整条消息。最终 SMS0 sent、SMS1–6 received；
不能把 9 个通知当作 9 条独立短信。私有 PDU 档案先落盘、MM 接受后再确认的原实现已实际运行。

发送前创建 `/var/lib/pecm30-sms-20261210/send-v1.json` 排他账本，提交前持久记录
`send_requested=true`；没有重试或第二条外发。NR 外发未在本轮测试，也没有复现 NR 下的 CMS331。

## 对故障范围的判断

先前 LTE 驻网失败的前置阻塞已经解除；现有同一插件的 PDU 编码、原厂口5发送、
通用通知口接收、CNMA、单段/多段解析和 MM 对象链路已取得真实 LTE 业务证明。
**无需为这次成功额外改写短信格式、另建短信服务或绕过 MM 所有权。**

本轮对照将剩余问题收窄到 NR 驻留条件下的短信可达性；不能仅凭超时与 LTE 补投，
断定具体是 5GS NAS、IMS、原厂初始化差异还是网络侧配置，也不能由 generic 的 `5gnr`
反推实际短信承载或完整 SA/NSA 状态。旧 `C5GUSMS/CIREG` 样本不能冒充本轮的新读回。

下一步应优先在 MM 所有权内核对原厂短信业务初始化及 NAS/IMS 真实状态，与同卡 Android
成功基线比较；不盲开 IMS PDN、不猜 setter、不通过循环外发探测。需要可靠短信时，
目前有实证的运行条件是 LTE；**本轮没有擅自将默认制式持久锁为 LTE**。

## 配置恢复与安全验收

- 两轮临时 LTE 对照结束均恢复 `allowed: 2g, 3g, 4g, 5g; preferred: none`；最终再次确认
  NR/registered/home/attached。临时 DEBUG 日志已恢复 INFO，两只恢复 timer 均 inactive/dead。
- MM/MUX PID、starttime 和 NRestarts0/0 不变，正式 radio-ready active；没有遗留测试控制动作。
  专用只读 D-Bus 监听已按精确进程参数停止，两个限时接收观察均已退出。
- 最终源请求 10854/10854、users0/pendingN/error0/awakeN、fault0；原生 EREG 租约、
  模块/软件身份及新冷启动 receipt 复核通过。PM 仍为 driver0/noirq0、kernel0/0，没有睡眠。
- 全程 bearer 空、默认路由仅 WLAN，没有启用蜂窝数据或产生测试 IP 流量；短信不消耗
  本次蜂窝 IP 流量预算，但已授权的一条外发可能按套餐计费。
- 不删除收到的短信、SIM 内容或旧档案。MM 的未存储短信对象仍按原生命周期管理，
  私有 PDU 档案不等于已经实现跨 MM 重启自动恢复全部短信对象。

## 持久证据

原始日志和号码/正文只保存在 `artifacts/pecm30-sms-20261210/`（目录700、文件600）
及设备 `/var/lib/pecm30-sms-20261210/`、`/var/lib/ModemManager/pecm30-received-pdus/`，不放 `/tmp`。
主机证据的 SHA256 见该目录私有 `SHA256SUMS`。

- `baseline-v1.txt`：空短信列表、存储能力和旧 PDU 档案基线。
- `send-v1-result.json`：唯一发送账本、原始 Send 结果、sent 状态和 MR83；实际对端收件由本轮用户确认。
- `rx-objects-v2.json`：SMS0–5 的完整真实对象，含 `sms1210`、旧测试短信及已拼装三段消息。
- `nr-receive-v1.jsonl` / `lte-redelivery-v1.jsonl`：NR 未收与同条 `nr1210` 在 LTE 收到的连续观察。
- `mm-sms-complete-v1.log`：原始 CMGS/CMT/CNMA 及最终清理日志；`restore-v2.log`、
  `final-health-v2.json`：自动制式/INFO/timer 清理与原实例只读健康复核。

初次辅助快照误用了无效的 `--list-bearers` 选项，原失败输出保留；后续均核验真实
`generic.bearers=[]`，不将采集命令错误当作短信失败。主动结束专用监听时 SSH 会话返回255，
也保留原记录，不将其冒称 MM/USB 故障。短信成功与 NR 未通过分别记账，不覆盖旧 CMS331 证据。

本轮没有修改驱动或插件源码，未重复之前的全量软件回归；验收检查直接核对实机日志、
消息正文、MR83、单次外发上限、确认计数和配置恢复，不以离线测试代替业务结果。
