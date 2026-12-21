# PECM30 通话取消收尾与 IMS 冷传输实测（2026-12-11）

> 后续已部署v23原厂被动报告/权限修正及原机MDOTA，注册仍超时；手机不再是本文v22现场。
> 见[最新两阶段实测](pecm30-ims-mdota-maintenance-20261211.md)。下文为当轮历史记录。

## 当前状态

**5/58 冷传输和58口订阅已实机通过，IMS 注册仍失败。通话只补齐未发布 ON 的取消收尾，不宣称完整通话可用。**

用户明确允许同一维护窗口的两阶段启动；已完成两次系统复位、两次固定 serial 的 fastboot 临时启动。
没有刷分区、改 NV/固件、切 USB 角色、发短信、拨号、播放声音或启用普通移动数据。
IMS 短信能力注册不是发送短信；未声称 IMS 流量为零或有严格字节限额。

| 项目 | 最新值 |
| --- | --- |
| serial / WLAN SSH | `PECM30TEST000001` / `192.0.2.159` |
| boot / kernel | `a2832972-51ed-4611-a5be-5026f82273eb` / 原 #303 |
| 实际部署 | v22；插件 `b381a58f8ea0fb7dca38972202103f0213de3ccb8d87ad203dba38b521752524` |
| bundle | `c6b65b40ef0854ac94e70971459b93ea88f52eb056a1df264e95c19cd5d5521b` |
| MM / MUX | MM4371 / MUX2684；MUX 从本 boot 冷 attach 起持有八口 |
| IMS | 未注册；注册及清理 deadline 后 faulted，双持久意图保留，通知 busy=0 |
| 系统健康 | MD exception/source/IRQ/PM fault 均0；无呼叫、无 `ccmni0`，默认路由仅 WLAN |

两次启动许可已使用完；没有第三次复位或自动重复 Start 待执行。完整 IMS 目标仍未完成。

## 通话取消候选

原内核能撤掉未发布 ON，但 IDLE 仍保留参数及 USIP cursor；原 MM 生命周期又只接受 AF21，不能正常接受这种取消。

- 新增 `ON_CANCELLED` 标志及 `CANCEL_RESET_REQUIRED` 阶段；仅适用于尚在 AP 队列的 ON，或尚未入队但已复制参数的 IDLE。
- CANCEL 不发送 OFF、不伪造 AF21；保留 PM busy，直到同一 call/transaction 的 RESET 真正清完六个 CCCI 索引及 AP cursor。
- 已发布 ON 的取消仍等待真实 AF20，再走 OFF/AF21。没有扩大该分支。
- 生命周期只在已请求 stop、内核取消证明、RESET 后 flags19/cursor0，以及 PCM/路由全部停止时接受干净取消，不先虚构 ACTIVE。
- 再次 ON 清取消标志，编号不复用。写过硬件后的裸 close 仍故障，未开放正常 fd/resource owner 释放绕过。

实际内核 fops/ioctl 31组、GIO 生命周期15组及新增证明正反矩阵通过 ASan/UBSan；transport、prepare、telephony、MM bridge/停止 barrier 回归通过。
ARM64 模块及完整 MM Werror 构建通过；候选在 `out/pecm30-call-cancel-ims-live-20261211/{kernel-candidate-v1,mm-candidate-v2}/`，**未部署**。
VoiceCall 路由、真实 backend 组合、运行时校准、正常 owner 释放及端到端通话仍未完成；媒体 HiFi UCM 未改，本轮已返回 IMS 主线。

## 两阶段物理交接

旧 MM106065 正常退出，但因未知 IMS 意图而拒绝 disable，EREG0 未恢复。
未强杀 MM、补发 AT、删除/重标 faulted/busy，也未把进程退出当 IMS quiet。
新维护入口绑定确切退出记录、旧 PID/starttime、三份原租约及 provider，复用已审核的物理关停实现：
排空 MUX/SCP 接收者、detach MD、MD off/保护/隔离、双 SCP reset、归还 generation1。
实际 clocks/rails/refcnt 全0，source **81899/81899**、fault0，才执行 RTC/WDT 单次复位；旧未知意图完整归档。

隔离 boot 为 `c8590579-9d1c-4206-b345-3f1e857574e0`，四服务 masked/inactive，无 providers/runtime。
六文件冷安装事务 `a533e8ae-5ee9-4d6c-95f7-a0dbfecda0f4` 成功，保留原文件和 bundle 回退副本。
隔离镜像的 LK stage **已给 MD 上电**，mask 不代表硬件 off；第二次交接用原模块 `power_off_only=1` 收掉它。
辅助 owner 仅取得 providers，generation/clock/rail/refcnt 仍0；没有 BROM、固件加载或业务启动。
物理 off 后才设 RTC/WDT，启动原 radio-auto；新 boot 自动 BROM/HS2/AT/MUX/MM/NR 驻网通过。

被保护拦截的失败记录全部保留：

1. v1 发现先 mask 再 daemon-reload 会丢失运行单元的 stop/drop-in 策略，在停止 MM 前拒绝。
   修正为先加载禁 SIGKILL 策略、mask 不 reload、正常退出后再 reload。
2. v2 要求 EREG0，但实机明确保留未知事务；v3 只从已证实的正常退出处继续物理下电，没有重放 stop 或删租约。
3. 第二阶段只读 preflight 发现 LK 的 MD 未 off，未复位；补齐原 power-off-only 路径后才完成第二次启动。

## /proc 权限与传输实证

首次 `InspectTransport` 在 AT 前报告缺 anchor，但真实 MUX2684 fd3–11 恰好持有物理口及八个逻辑口。
MM 只有 NET_ADMIN/SYS_ADMIN，MUX permitted capability 更宽；Linux ptrace-read 检查拒绝 MM 读取 `/proc/2684/fd/*`。
原 verifier 忽略 readlink 错误，把权限拒绝误报为缺 fd。已在源码修正：仅 ENOENT 作为目录遍历竞态，权限错误明确返回 `G_IO_ERROR_PERMISSION_DENIED`。
新增实际 C 正反测试，原丢失/重复/旧 PID/坏元数据门禁保留；**此源码修正未部署，手机仍 v22**。

实机独立对照：root 能读，MM 等效 capabilities+NNP 得 EACCES，仅增加 SYS_PTRACE 后成功。
本次仅在 `/run/systemd/system/ModemManager.service.d/99-ims-anchor-inspection.conf` 临时增加该权限并禁自动 SIGKILL。
MM2716 正常停止，真实 EREG0 恢复后重启为4371；MUX/anchor 未重启或关闭，基带未复位。
**当前 CapEff/CapBnd=`0x281000`、NNP=1；临时权限仍有效，随下次 boot 消失，未改持久 rootfs 服务策略。**
生产方案应收敛 MUX permitted capabilities，避免长期给予 MM 广泛 ptrace 权限；诊断授权不算最终权限方案。

随后授权 `InspectTransport` 成功：5/58 均返回 IMS feature version3，且未创建 IMS 意图。
这与后续58订阅成功共同证明应用层已通，不再仅是节点或本地 fixture 验收。

## IMS 新阻塞

单次 `InspectProvisioning` 真实得到 `sms_over_ip=1`，随后仅调用一次 `Start("sms")`：

1. 5口前置查询、58口版本复验及 `EIMSPDN="onoff",1` 均成功；2口收到真实 `EIMSPDN: "init"`。
2. 5口 `CIREG=2`、`EIMSRCS=0,0`、`EIMSCFG=0,0,0,0,1,1` 均接受；注册读回仍 `CIREG: 2,0,0`。
3. 未观察到 EIMS/EIMCFLAG 完成、PDN notify/reject 或 P-CSCF 请求；不能据此宣称运营商拒绝或 SIP 注册成功。
4. 注册期限到达后仅发送一次全零 EIMSCFG，命令接受但缺引擎 off 完成；清理 deadline 后保留 faulted 双意图。

客户端115秒先于90秒注册加后续清理的完整窗口超时；另外等待并读到了最终 faulted，没有因客户端断开重发 Start。
MM 日志已恢复 INFO。阻塞已从“58口无应答”前进到“配置接受但无引擎/注册完成”，未追加冷恢复或猜 APN/P-CSCF。

IDA 只读分析本机原厂 RIL，保存 `requestSetImsCfg(0x3cabb0)`、`requestSetImsEnabled(0x3cb7c8)`、
`triggerImsCfgCommand(0x2d979c)`、request constructor、SIP UA 初始化和 enabled URC handler 原文。
原厂 constructor 还做 SIP 注册信息/VOPS 报告初始化，配置路径调用 SIP UA 处理；下一步核对这些差异、真实 MD 版本与运营商策略。
存在独立 `EIMS=%d` 分支不证明应立即追加该命令；本轮未盲发 EIMS 或覆盖 NV。

证据：`artifacts/pecm30-call-cancel-ims-live-20261211/`，目录700/文件600，含真实交接/安装 tar、首末现场、失败/成功日志、IDA 原文、测试和哈希。
