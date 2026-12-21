# PECM30 IMS 注册读回与竞态修正（2026-12-12）

> 后续被动版 [release-v5](pecm30-ims-indications-20261212.md) 保留本次读回、补入原机 VoPS 通知和启用前保护。本文的 `release-v4` 为历史对照。

本轮只改进显式注册过程的观察与完成条件，未证明原机 IMS 故障根因，也没有把注册等同于业务成功。未连接手机、重启、操作 faulted 会话、发送实体 AT 或测试短信、通话、音频、联网。未访问目标原始 NV 和活动 COW。五分区只读、禁止合并 COW、仅允许固定序列号的限制不变。

## 证据与修正

旧 `artifacts/pecm30-ims-v24-live-20261211/registration-journal.log` 中，启动后 435.571377 秒发送启用配置，435.610845 秒即查询，435.733848 秒返回 `+CIREG: 2,0,0`，526.004504 秒开始全零清理。中间 90.270656 秒未见 `CIREG?` 或 `CIREGU`。这只能说明日志中有观察空窗，不能断定曾经注册或把漏报当作故障根因。

在模拟端口让 `+CIREGU: 1,5` 先于在途查询的终态到达，旧控制器提前给 Start 返回成功；随后若查询超时，调用者已收到错误的成功结果。新增回归在修复前真实失败，见 `core-before.log`。修复后通知仍按 revision 更新观察值，但必须等待命令终态、物理身份复核和租约 busy 清除后，才能完成 Start。新通知优先于旧的查询结果；错误、取消、超时不会被通知覆盖。

`scripts/mm-ims-control-pecm30.c` 仅在原显式 Start 仍待完成、配置已接受、拥有控制和订阅且无其他命令在途时追加只读 `+CIREG?`。第一次距首查完成约 12 秒，第二次距上一次完成约 38 秒，最多两次。沿用原 90 秒总时限和原控制口 5，不延长时限，定时器计划及触发时均需有超过 8 秒的余量。不重新配置 APN、不重放启用、不做常驻轮询。注册完成、停用、故障、销毁均撤销待发查询。被动 EIREG 仍只作诊断。`configuration-control` 新增 `registration-rechecks` 和 `registration-recheck-scheduled`。

## 候选与离线验证

候选 `out/pecm30-ims-registration-window-20261212/mm-v1` ARM64 插件 SHA256 `a065da9395914c1e08cfa61331ff7a7a196a8ed35f170333775eab0fb5e441fd`。96 个候选源哈希均通过，较上一版仅 `mm-ims-control-pecm30.c` 改变，未解析 PECM30 动态符号为零。语音构建器会插入启动保护和关停协调，按生成后的源码核验。

冷包在 `out/pecm30-speech-cold-20261212/`，沿用 #304 `boot-v4` 双镜像及[两阶段约束](pecm30-speech-terminal-mm-20261212.md)。

| 文件 | SHA256 |
| --- | --- |
| `payload-v6/speech-payload.json` 被动 150 项 | `a769680b22d4d5aa54783eb1a4bc73ab02a7b0da370f359b8ee72f49c97e7224` |
| `payload-v7/speech-payload.json` 空闲握手开发版 151 项 | `1adea07f6a623f49d864d20715d43245e4d13bf11322e5526550f8967e026f01` |
| `release-v4/release.json` 只接受被动 v6 | `479c73468eae0facb1509f9cc9e1c5aede0167013fb82a066c887da809bc0c89` |

`artifacts/pecm30-ims-registration-window-20261212/verification.json` 记录 13 套、113 项 Python 用例。原生控制器、私有 D-Bus、GLib 定时器和租约回调使用模拟端口；人为提前触发定时器，不宣称实网或实时时长验收。覆盖迟注册、能力不全、乱序通知、锁持有、停用和销毁。新包重跑 12 项普通文件回归、11 项维护及 19 项资格包测试；未将上一版 111 个逐点进程中断恢复结果计入本轮。

`approved=false`，新授权未收到。不热替换旧会话，未进行实机维护预检或部署。下次获准后需先核对源 boot 与故障现场，初始化和注册分开记录，区分首查、补查、URC、服务能力和实际注册结果。
