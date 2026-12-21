# PECM30 IMS 承载应答和所有权（2026-12-10）

> 后续已有原生前置查询v5及真实版本3/全零配置对照，见
> [12月11日注册诊断](pecm30-ims-registration-20261211.md)；本页“仅本地”和v4属于此前阶段。
> [Hostless Speech/PCM2内核准备](pecm30-ims-speech-20261210.md)已完成本地构建，仍未部署/通话验收。

## 当前结果与边界

继续完整 IMS 目标，本轮把前轮的被动解析推进为**可由内部控制器显式启用的原生承载应答
模块**：DLCI58 订阅/退订、PDN 通知确认、P-CSCF 请求的原厂默认回复和持久所有权保护。
已合并短信接收候选，完成本地测试与 ARM64 构建；未部署。

用户当前不做短信、通话、联网测试。本轮没有在手机上调用新增启用/退订 API，没有发送
短信/拨号/音频、IMS注册或PDP命令，没有启用普通数据、切 RAT、重启、改NV/分区/USB角色。
没有新服务、额外 AT 进程或直接打开 TTY；控制操作均通过原生 MM 所有者接口。

**完整 IMS 尚未完成。** 订阅已开启、事务确认成功、候选编译通过都不证明 IMS 注册、
P-CSCF服务器已分配、短信承载或VoLTE/VoNR通话可用。当前代码也不自动执行 `EIMS=1`。

## 对齐本机原厂行为

本机 `libmtk-ril.so` 的新旧 IDA 原文共同确认：

| 原厂路径 | 实现 |
| --- | --- |
| `handleRegisterUrcDone`（`0x350848`） | 按 IMS support 发送 `EIMSPDN="onoff",1/0`，该控制 handler 走逻辑9/pttycmd10/DLCI58 |
| `handleImsBearerNotify`（`0x350a04`） | 解析 `init`、`notify,aid,action,type[,interface]` 和 `reject,cause,type`；激活通知含接口，去激活有自己的AID |
| `notifyImsBearerRequest`（`0x34f744`） | 原厂默认无外部应用承载确认消费者时，回复 `EIMSPDN="confirm",aid,0`；这不是AP端成功执行CGACT、配置路由或公网收发的证明 |
| `handlePcscfAddressDiscovery`（`0x351ce4`） | 解析 `EIMSPDIS: transaction,emergency,method,interface`，构造 `EIMSPDIS=transaction,method,0`，该分支不在AP侧做DNS/DHCP或填入服务器地址 |
| `RmcDcUrcHandler::onHandleUrc`（`0x321e74`） | EIMSPDN和EIMSPDIS各自分发，不能只监听前者或把它们当注册结果 |

P-CSCF回复的末尾0按原厂完整命令保留，不将其解释成“发现成功”；未凭空引入服务器、
APN、DNS/DHCP探测或带外联网。实际P-CSCF/PCO和运营商初始化仍需后续补齐与证据。

## 承载模块

新增 `scripts/mm-ims-bearer-pecm30.c` / `.h`，与 `mm-ims-pecm30.c` 在同一 MM 插件内工作。

- setup默认被动，不订阅、不应答、不启动定时器，也不创建租约目录；观察到通知不意味着
  获准启用。仅内部显式 `pecm30_ims_bearer_enable()` 才执行订阅和后续应答。
- 只使用原厂58口，没有口5/普通数据口fallback。口5的CIREG查询与58口应答独立，
  不抢占存活 TTY、不重复提交同一串口事务。
- 订阅OK前的有效通知排队等待；启用本身不会将注册状态设为true。
  每条记录携带事务种类、AID/transaction、完整身份和IMS epoch，最多32条。
- 同一在途事务的相同通知合并；同一编号但内容冲突立即进入fault，不能误确认。
  事务完成后若MD重新送达相同通知，可按原厂再次确认，不自动激活另一条IP连接。
- PDN init清除旧排队事务并递增epoch；已经送出的旧命令仍等自己的终结符，回调不得
  确认新epoch事务。旧观察对象被dispose/重建后，回调不能复活新对象的状态。
- 显式退订先排空已经接收的应答，再发送onoff0；停止期间的新请求不再入队。
  这只是通知订阅收尾，不声称PDN、IMS注册或通话已退出，完整注册控制器仍需协作。
- 超时、错误、冲突、队列溢出、租约/物理世代变化均停止后续写入，不盲重试或伪造清理。
  初始“被动观察”只表示本软件未管理订阅，不证明硬件全局off；此时disable返回未初始化，
  而不是制造一次成功的退订证明。

`scripts/pecm30-ims-protocol.h` 增加严格的P-CSCF请求解析及PDN/P-CSCF格式化；只把已验证的
整数放进命令，检查溢出、引号、行/字段注入，不把接口字符串拼入命令。观察模块新增
EIMSPDIS分派，快照中独立导出 `bearer-control` 状态，不以其替代注册状态。

## 持久租约与崩溃保护

生成器从实际部署版、已校验哈希的EREG租约实现派生独立IMS通知租约，保留原子的文件发布、
fsync、flock以及UID/模式/链接/位置/进程身份验证。原EREG源码与租约路径不变。

- 新路径为 `/run/pecm30-ims-notification/lease`，目录root700、记录root600，
  类型标记 `PECM30-IMS-NOTIFY1`，不与 `/run/pecm30-ereg/` 共用锁或记录。
- 绑定boot、固定serial、resource-owner/module inode及MD generation，记录PID/starttime。
  尾部保留字段0和目标意图1；**0不是对原订阅模式的读回，也不声称原模式是off**。
- 发onoff1前先可靠保存意图；每次命令前及终结符后重验身份与原记录。没有有效持久所有权
  不能发应答。只有退订命令得到完整成功终结符后才允许同步删除意图。
- 超时、进程崩溃或未证实退订时保留记录。即使原PID已死，新对象/进程也不能据此推断
  MD订阅已经清理，发现旧意图就拒绝接管/重放。跨对象重建不再抹掉旧风险。
- **孤儿订阅的有证据恢复/清理尚未实现**，现在安全拒绝而不是冒充自动恢复。完整IMS启停
  和整包交接还需接入该保护；不能单独部署候选片段并复用旧整包身份验收。

## 构建与测试

最新构建目录为 `out/pecm30-ims-core-20261210/candidate-v4/`，插件SHA256：
`ad9417582e73a307b0c7055e3c7f5bd91c51e99a60a564f651ae08ef51e2ccc9`。
这次构建包含新的承载模块和独立IMS通知租约；进程级radio恢复预算、原生EREG、普通bearer
和已通过LTE业务的SMS sender源码保持不变。

- `scripts/test-pecm30-ims-core.py`：4项Python检查通过，实际C状态/承载回调21项、六口SMS
  receiver 14项、实际文件系统租约5项均在ASan/UBSan下通过。
- 覆盖默认不操作、订阅前通知、PDN与P-CSCF应答、在途去重/冲突、epoch、超时、排空退订、
  端口独立、丢失58口、对象重建、意图残留、世代/记录变化及退订超时。
- 实际文件系统测试在独立root user namespace内执行，覆盖flock竞争/活的旧owner、崩溃后
  意图保留、代际不匹配、记录篡改、symlink/hardlink以及与原EREG目录互不干扰；不访问手机。
- 合并candidate-v4原telephony回归9项通过，包含普通接收和23个SMS/voice/URC生命周期场景；
  ARM64 `-Wall -Wextra -Werror`及Python编译通过。全部是本地合成/文件系统测试，不是业务实测。

最后被动读取确认手机仍同boot、MM26852/MUX2877、active/success、NRestarts0，radio-ready正常；
运行旧8a28插件和七口MUX，仍NR、无bearer/呼叫、无DPMAIF、MD exception0。
手机甚至没有新IMS通知租约目录，说明本轮没有在它上面调用订阅路径。

## 语音路径新依据

从用户自己的 `Osilvfe/android_kernel_oppo_mt6853` 既有仓库提取了五个原始文件，
commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3`，未改稀疏检出或参考仓库源码。
保存于 `reference/mt6853-ims-audio/`，完整来源/哈希见该目录README。

原厂明确 `MD1_TO_AFE ↔ PCM2`，有 `Hostless Speech DL/UL` 连接ADDA/PCM。
PCM2配置位及关键寄存器与现有主线mt8192 PCM DAI一致，MD1/PCM2的底层widget/routes也已存在。
因此下一步应补Hostless Speech前端、PECM30声卡的PCM2后端、VoiceCall/UCM及MD speech生命周期，
不是重写整个PCM驱动或仅把现有HiFi输出当成通话链路。本轮没有改内核或音频路由，也没有发声。

## 剩余完整目标

原厂初始化/运营商策略、IMS feature version真实依据、配置/注册启停控制器、孤儿恢复、
真实PCO/P-CSCF、IMS SMS承载选择、VoLTE/VoNR呼叫与MD speech音频、整包部署/交接仍需完成。
先前EIMS0拒绝没有因新增应答队列就得到原因证明；不能据此绕过保护盲发EIMS1。
继续本地开发，当前仍不做短信/通话/联网测试，不把已完成的承载子模块当成完整目标成功。

原文、测试/编译结果、被动快照及归档保存在 `artifacts/pecm30-ims-bearer-20261210/`，
目录700、文件600，完整性见SHA256SUMS。没有把长期材料放入 `/tmp`。
