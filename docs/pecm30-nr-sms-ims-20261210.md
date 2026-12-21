# PECM30 NR 短信与 IMS 排查（2026-12-10）

> **勘误（2026-12-13）：** 下文按普通/IMS 区分 ACK 的推断有误。对照四条完整原机分支和 ARM64 汇编，`CMT` 与 `EIMSCMT` 均为 `CNMA`，`CDS` 与 `EIMSCDS` 均为 `ECDSCNMA`。见[短信确认和状态报告](pecm30-ims-route-20261213.md)。旧候选仅供历史对照。

> 最新具体授权和实机进展见[12月11日注册前置诊断](pecm30-ims-registration-20261211.md)：
> IMS功能版本3已读回、原厂全零停用配置OK，但未见引擎停用完成，未继续启用；NR短信仍未修复。
> 下述边界及EIMS0失败保留为历史，不代表没有其它原厂停用配置路径。

> 后续目标已扩展为完整IMS，同时暂不做短信/通话/联网测试；前轮允许IMS诊断流量的许可
> 不继续沿用。本地DLCI58/IMS状态候选及剩余完整链路见[IMS实现续作](pecm30-ims-implementation-20261210.md)。

## 当前结论

**NR 普通短信接收仍未修复；LTE 双向业务的成功证据不变。** 用户确认同卡同机
Android 5G 下能接收普通短信，并授权继续 IMS 注册诊断，但不启用普通移动数据、
不追加外发短信或拨号。Android 的用户确认不单独证明具体 SA/NSA 或短信承载。

本轮已取得新的 NAS/IMS 状态、做过一次 NAS 使用请求及 LTE→自动 NR 重新注册。
结果未改善。随后 IMS 试验在禁用基线 `AT+EIMS=0` 被拒绝时即停止，**没有发送
`EIMSCFG` 配置或 `EIMS=1`，没有真正启用 IMS 连接**。不能将准备好的试验脚本
或其离线模拟成功当成实机注册成功。

另已按本机原厂 RIL 补齐 IMS 短信接收候选并完成离线测试/ARM64 编译，尚未部署。
它解决的是已证实的接收通知/确认缺口，不能代替尚未完成的 IMS 注册。

## 新的实机对照

目标始终按序列号 `PECM30TEST000001` 校验，WLAN SSH 为主要连接；没有使用其他
ADB 设备。boot 为 `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、内核 #303，未重启整机或基带。

| 项目 | 原始结果 | 解释与边界 |
| --- | --- | --- |
| 5GS NAS 短信 | `AT+C5GUSMS?` → `+C5GUSMS: 0, 1` | 按 TS 27.007，available0 是未知，不是已证明不可用；allowed1 表示 UE 不获准使用 5GS NAS 短信。不能据此给出网络拒绝的具体原因 |
| IMS 注册 | `AT+CIREG?` → `+CIREG: 0,0,0` | 当前未注册；不反推完整 IMS 能力或具体失败阶段 |
| 短信服务/直送设置 | `CSMS: 1,1,1,1`、`CNMI: 1,2,2,1,1` | 原接收设置正确，不能把未产生短信通知归因于 MM PDU 解析 |
| 附着/错误扩展 | `CGATT: 1`、`CEER: 0,NONE` | 分组附着不等于 NAS/IMS 短信承载已经就绪 |
| IMS 配置查询 | `EIMS?`、`EIMSCFG?` 均 `ERROR`；对应 `=?` 只有裸 `OK` | 裸测试 `OK` 没有能力列表，不当作支持能力的充分证明 |
| PDP 上下文 | `CGACT?` 的 CID0–8 均为0；`CGDCONT?` 只见 CID0/cmnet | 这是试验前的读回，没有创建或激活 IMS/普通 PDP |
| IMS 禁用基线 | `AT+EIMS=0` → `ERROR` | 同步收到了该命令的回显及终结符；因此未继续配置或启用。不能仅凭此认定固件完全不支持 IMS，或断定是哪项初始化缺失 |

只发送过一次 `AT+C5GUSMS=0,0`，不改变现有通知设置并请求 NAS 短信使用，返回 `OK`。
之后通过标准 MM 完成真实 LTE 驻网→恢复全 RAT 自动 NR；14:09:47 UTC 再次确认
`5gnr/home/registered`。重新独占查询仍是 `C5GUSMS: 0,1`、`CIREG: 0,0,0`。
没有把设置命令成功冒充可达性改善，也没有请求用户再发短信。

此前的 requested 状态无法查询；本轮有意保留这一次 NAS 使用请求，**不声称精确恢复了
不可读的旧 requested 状态**。实际 available/allowed 状态未改善，默认制式没有锁为 LTE。

## 所有权、回退和消息保存

诊断使用 `scripts/pecm30-nr-sms-probe.sh`，默认只打印计划；每个实际阶段绑定当前 boot，
使用独立的只创建一次目录，拒绝回放。每次先导出 MM 短信对象并备份原始 PDU，再：

1. 记录新的 journal cursor、原 MM PID，建立独立180秒恢复 timer。
2. runtime-mask MM，正常停止，确认 PID0、原生 EREG 租约消失。
3. 仅接受 cursor 之后该原 PID 的真实 `EREG original mode 0 restored` 记录。
4. 独占原厂 SMS/IMS DLCI5 做有界查询/已审核操作，不抢占存活 TTY。
5. 按本次 mask 的 inode 身份解锁、恢复 MM 和 INFO 日志，成功后停止恢复 timer。

若已开始 IMS 配置但没有可靠的禁用证明，脚本拒绝伪造恢复成功；本次在建立配置意图前
即被 `EIMS=0` 拒绝，`ims-configuration-intent` 不存在，所以正常恢复 MM。没有绕过
MM 的 AT 授权，也没有修改 MUX 或扩大旧冷启动 observer 的身份匹配范围。

MM 的 RAM 短信对象因正常诊断重启而消失，已先导出并保存 PDU；没有删除 SIM 内容或
磁盘上的接收档案。磁盘归档不等于已实现跨 MM 重启自动恢复短信对象。

## 原厂 RIL 证据和本地修正

只分析此前从本机 Android 提取的 `vendor-ril/live/libmtk-ril.so`，SHA256 为
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`；使用本地 IDA。
没有下载第三方固件或直接运行 Android 的 IMS/RCS 二进制。

- `RmcImsControlRequestHandler` 的注册映射是逻辑通道3→`pttycmd3`→DLCI5，
  本轮没有误用数据口或网络口。原厂注册报告为 `CIREG=2`，它只是报告开关，不是注册命令。
- 原厂控制命令为 `EIMS=<enable>` 和 `EIMSCFG=<volte>,<vilte>,<vowifi>,<viwifi>,<sms>,<eims>`；
  配置还受 IMS 支持、主 SIM/协议栈和运营商策略约束。已保存这些调用链，而不是猜参数。
- `handleNewImsSms` 将类型设为 IMS，随后进入与普通短信相同的 `onNewSms` PDU 检查；
  `EIMSCMT` 头按两个整数解析，第二个是长度。
- `handleSmsAcknowledge` / `handleSmsAcknowledgeWithPdu` 根据本条消息承载选择确认：
  普通短信使用 `CNMA`，IMS 使用 **`ECDSCNMA`**，不是猜测的 `EIMSCNMA`。
- 旧插件只处理 `CMT`，没有 `EIMSCMT` 接收器。因此即使以后注册成功，这个缺口也需要补齐；
  但当前没有 IMS 注册及真实 `EIMSCMT` 来信，不能称它已解释或修复了这次全部 NR 故障。

本地候选实现为 `scripts/pecm30-ims-sms-receive.c`。保留原五个监听口、PDU 长度/DELIVER
验证、私有持久归档及 MM 接受后才确认；增加严格的 `EIMSCMT` 头匹配和承载专属 ACK。
每条待确认记录自带承载，串行发送 ACK，最多保留32条，避免异步回调覆盖下一条的类型。
消息按规范化 PDU 去重，确认按“承载＋PDU”去重；同一 PDU 跨承载不重复创建对象，但不会
把普通短信的确认误用于 IMS。确认超时后不盲重试或继续清空队列；禁用接收后不发送排队 ACK。

生成器 `scripts/build-pecm30-ims-sms-receive.py` 严格校验实际部署的 recovery-budget 源码/
插件，仅替换 receiver 文件，不丢弃进程级恢复预算或持久 EREG 租约。

```sh
mkdir -p out/pecm30-ims-sms-20261210
python scripts/build-pecm30-ims-sms-receive.py --output out/pecm30-ims-sms-20261210/candidate-v1
OUTPUT="$PWD/out/pecm30-ims-sms-20261210/candidate-v1" \
MM_SOURCE="$PWD/reference/ModemManager-1.24.2" \
MM_HEADERS="$PWD/out/pecm30-modemmanager/sysroot" \
sh out/pecm30-ims-sms-20261210/candidate-v1/build-pecm30-modemmanager-plugin.sh
```

该已构建目录拒绝再次覆盖，重做时使用新的候选目录。候选插件 SHA256 为
`d0d4d3241ef45a12819871833d0f17b2091354edd01af18fa13f14fc10f1c26a`；**未部署到手机**。

## 验证和最终状态

- IMS receiver：2项 Python 检查通过，实际 C 回调在 ASan/UBSan 下14项通过，包含原普通
  接收回归、五口 IMS、头/PDU 拒绝、交叉承载去重、32条队列边界、超时和禁用恢复。
- 原 telephony 套件9项通过，含原直接接收及23个 SMS/voice/URC 生命周期场景。
  IMS 试验6项、NR 查询/回退5项、Android 只读采集9项均通过，shell语法和 Python 编译通过。
  这些是离线验证，不是实际 IMS 注册/短信业务验收。
- 最终14:42:01 UTC独立健康快照通过：MM26852/start461550、MUX2877/start4050，
  NRestarts0/0、radio-ready active；原生 EREG 租约与当前 MM 的 PID/starttime匹配。
  当前映射的仍是原部署插件 `8a28a6d9…`，boot/bundle未变，候选没有覆盖稳定 LTE 版本。
- 全 RAT 自动 NR/registered/home/attached，bearer/呼叫为空、没有 DPMAIF/ccmni0，
  默认路由只有 WLAN。源17489/17489、users0/pendingN/error0/awakeN、fault0；
  driver PM0/noirq0。五只诊断恢复 timer 均 inactive，没有新增睡眠、复位或角色切换。

原始设备目录已完整打包为57个 tar 条目，和本机日志一起保存于
`artifacts/pecm30-nr-sms-20261210/`；目录700、文件600，SHA256见其中 `SHA256SUMS`。
设备原件保留在 `/var/lib/pecm30-nr-sms-20261210/`，没有使用 `/tmp`。

关键记录：`nr-sms-queries-v1.jsonl`、`nas-request-v1.txt`、`nas-registration-cycle-v1.jsonl`、
`post-registration-query-v1.txt`、`ims-read-diagnostic-v1.txt`、`ims-register-result-v1.txt`、
`ida-own-ril-ims-receive-ack-v1.json`、`ida-own-ril-ims-prerequisites-v1.json`、
`ida-own-ril-ims-config-flow-v1.json`、`final-health-v1.json` 和 `device-evidence-v1.tar.gz`。
早期只读采集遇到不存在模块/只写参数而退出的输出也保留，不把采集错误说成设备故障。

## 剩余工作

应取得 Android 真正成功收短信条件下的 IMS 启动配置/注册日志，先确定 `EIMS=0` 拒绝的
语义、是否确有缺失的前置条件，再决定有界启用流程；不能因为禁用基线失败就跳过保护盲发 `EIMS=1`。
已有 Android 日志主要覆盖普通短信初始化和未注册样本，还不足以还原成功注册序列。
`scripts/collect-pecm30-android-radio.sh` 已补充 IMS/NAS/短信/PDP 的日志筛选，仍只读取
现有 logcat，不执行 AT、不启动 RCS、不修改数据开关、不自行切系统。

注册解决后，才能在严格 MM 所有权/回退保护下部署 receiver 候选，并以真实 IMS 来信确认
`EIMSCMT`→MM对象→`ECDSCNMA`。当前不要求重复发短信、不追加计费测试，不把 LTE
补投或离线模拟当成 NR 成功。之前 LTE 双向验收见
[LTE 短信实测](pecm30-sms-lte-validation-20261210.md)。
