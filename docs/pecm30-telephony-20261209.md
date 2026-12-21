# PECM30 短信与通话接口接入（2026-12-09）

> **2026-12-10 后续有人值守实测：LTE 短信双向通过。** 单次外发 MR83/sent 且用户确认收件，
> 目标手机收到 sms1210、积压测试短信及一条三段中文短信。NR 接收窗口未收到 nr1210，
> 同一条短信切回 LTE 后补投，NR 业务仍未通过；已恢复自动制式，未追加外发或测试呼叫。
> 当前结果见[短信 LTE 实机验收](pecm30-sms-lte-validation-20261210.md)，以下为当时的历史阶段，
> 其中 HS1/无 MM 或“全部短信未通过”的描述不再代表当前全部状态。

当前续作已正常返回Linux #303，但本次MD卡在HS1前，MM保持停止，尚未到LTE/
短信测试阶段。SCP真实RBREADY及探针awake配对已单独验证，不能代替MD就绪。
见[返回Linux与启动隔离](pecm30-linux-radio-return-20261209.md)。以下已完成的接口/
注册为此前成功运行期记录，不伪称本轮已恢复。

后续接收测试仍未通过。用户已确认收件号码；已补原厂通用通知口 DLCI 2、
短信初始化/确认口 DLCI 5，以及 direct-CMT/CNMA 接收处理，但尚未收到真实
测试短信。接口出现、初始化成功和离线测试通过不等于短信接收已修复。
随后经用户授权单次外发，原厂短信口5立即返回 CMS331/No network；未成功
提交或自动重发。数据注册状态不等于短信业务网络已就绪。
后续已独占正确口核对 SMSC、5GS NAS 和 IMS：C5GUSMS仍为0,1，单次 NAS
使用请求未改变该状态。随后用户授权4G对照：ERAT=3,0未改变实际NR驻留，
同运营商COPS/AcT7重注册又返回CME100，未达到真实LTE驻网条件，因此没有
新增短信提交。进一步确认原厂网络控制口是3，NR选项读写正常；临时关闭NR并
组合LTE偏好后仍搜索/CME100，未见真实LTE或具体拒绝原因。已恢复EREG0、
NR选项7、ERAT22/0及手动NR选网，MM仍registered/home/5gnr。另修复AT诊断
helper新开TTY未设raw的缺口。用户确认Android同卡4G可用；一次授权基带冷恢复
及原生七口持有修正后，3/59已恢复。EFUN顺序和自动选网延长对照仍只找到LTE
小区、注册0/2，未达到真实LTE驻网。已全部回退，无新增短信/IP；92项相关检查
通过，不是短信业务修复。随后已取得Android关闭移动数据条件下的LTE切网实录。
见[发送承载排查](pecm30-sms-send-investigation-20261209.md)。

随后获准切到Android采集。直接软件复位导致首启MD_BOOT_HS1_FAIL，IMEI/SIM
暂时不可用；另经用户授权正常重启Android一次后HS1/HS2通过，用户确认恢复，
自动取证也确认LOADED、46000、NR_SA。已保存实际RIL基线，数据开关全部0；
USB恢复后，08:05:56 UTC实际请求LTE，约2.4秒后分组注册成功，快照确认slot0
CS/PS LTE/HOME。原机只写ERAT3/0、E5GOPT保持7，未做EFUN关/开；08:06:17 UTC
已恢复完整原允许集合，随后确认NR_SA/HOME。下一步应先在Linux对齐原机序列，
不再组合修改多个选项；差异尚不是已证实根因。不是短信或安全交接已修复，详见
[Android对照与恢复](pecm30-android-radio-comparison-20261209.md)。

## 范围和当前结论

用户要求先完成接口，无人值守期间不做短信收发和呼叫测试。首轮完成原生
ModemManager Messaging / Voice 接入、安装和初始化检查；没有发送短信、安排
来信、拨号、接听、挂断真实电话或播放测试音。不是短信业务或双向通话验收。

目标仍为 `PECM30TEST000001`、#303、WLAN SSH。没有使用其他 ADB 设备、切换 USB
角色、刷分区或重启整机。原厂资料只读分析使用此前从本机取得的 2024 vendor
`libmtk-ril.so`，以及官方 ModemManager 1.24.2 源码；没有下载第三方固件。

已确认的接口状态：

| 项目 | 初始化/接口检查结果 |
| --- | --- |
| 注册 | `registered/home/attached`，主 AT 为 gsmtty1 |
| Messaging | D-Bus Create/List/Delete/SetDefaultStorage 和消息信号已导出 |
| 短信存储 | 真实支持 sm/me/mt，当前默认 sm，不硬编码能力表 |
| 短信模式 | 首版存储模式 CNMI=2,1,2,1,0；后续在原厂 SMS 口5确认 CMGF=0、CSMS=1、CNMI=1,2,2,1,1 成功，真实接收待验收 |
| 首轮本地草稿 | 创建一条未发送、未存入 SIM 的合成草稿，检查后删除，Messages 回到空 |
| 首次授权外发 | 口5单次 CMGS，基带明确返回 CMS331/No network，无 MR；测试对象仍为 unknown，不是已发送 |
| Voice | D-Bus CreateCall/ListCalls/HangupAll 等方法和呼叫信号已导出 |
| 呼叫状态 | Calls 为空，EmergencyOnly=false，来自真实已注册状态 |
| 通话能力/通知 | 只读 CLCC=? 成功；原厂 ECPI=4294967295 配置成功 |
| 冷恢复 | SCP/MD 显式冷恢复后，两个接口和注册状态重新正常建立 |
| 数据保护 | DMA/probe OFF、TX/RX/budget0、异常0，默认路由仍仅 WLAN |

`EmergencyOnly=false` 不证明 IMS 注册、VoLTE、普通号码可接通或音频链路已通。
AP 侧计数0也不是运营商零计费保证；无线控制信令不包含在该计数内。

## 短信实现

不再用 `check_support=false` 永久隐藏接口。先使用 MM 父类的 CNMI 能力查询，
再等待真实 CPMS 能力就绪，并让父类管理存储、PDU 格式、列表、读取、删除、
新消息通知与 multipart 拼装。

本机冷态时 CPIN READY 不等于短信存储已经可用：曾观察 CPMS=?/CPMS? 返回
完整 ERROR，造成 MM 缓存空存储能力。新增有界只读 readiness：仅对已完成的
UNKNOWN/SIM_BUSY 错误等待1秒，最多30次等待；超时、失步、不支持或格式错误
不重发、不假定成功。返回的 CPMS 表须经 MM 原生 parser 校验且三个集合非空。

另一个实际兼容问题是 CPMS query 的数字/逗号之间含空格，MM 1.24.2 的 query
正则不能解析。只对真实 `+CPMS:` 行、引号外的逗号后空格归一化，再交原 parser；
不改引号内容、不改其他 AT 响应、不猜 SM 或 ME。最终默认 sm 来自实际 mem2。

新增 `MMSmsPecm30`，而不是复用不兼容的交互式 `>` / Ctrl-Z 提交流程：

```text
+CMGS=<TPDU字节数>,"<含SMSC的十六进制PDU>"
+CMGW=<TPDU字节数>,2,"<含SMSC的十六进制PDU>"
```

这是原机 RIL 的格式：

- `RmcGsmSmsRequestHandler::handleSendSms`，`0x3b2860`。
- `handleWriteSmsToSim`，`0x3b32a4`；删除仍用标准 CMGD，沿用 MM 父类实现。
- `RmcGsmSmsBaseHandler::smsPackPdu`，`0x3c1108`。

PDU 生成继续调用 MM 的 `mm_sms_part_3gpp_get_submit_pdu()`，不自行重写字符集、
中文编码或 multipart 编码。长度扣除 SMSC 部分，完整 PDU 最多176字节，命令
小于 native CMUX N1=512；不把正文或号码直接拼入 AT。写存储使用 MM 的 mem2
锁，结束/出错均释放。先校验全部待操作分段，再发第一条命令。

只在收到正常最终结果和有效 CMGS/CMGW reference 后更新对象；拒绝非法 MR、
重复结果、额外内容以及表示 INVALID_INDEX 的存储索引。已证明提交的分段不
重复发送；超时或结果不明确时保留 uncertain，不做自动重发/交互式 fallback。
首版当时尚未测试真实运营商拒绝、发送或 multipart 交付；后续首次单条授权
提交及 CMS331 结果见本页末节，仍无成功发送或 multipart 交付证据。

首版选择存储式通知 `CNMI mt=1`，不是原厂 Android 的 direct-CMT/CNMA 通道，
没有为此猜测 IMS 初始化、SMS bearer 或确认参数。SMS-over-IMS/NAS/CS 的业务
可用性必须在有人值守时实测，不能由接口出现推断。后续已改为原厂直送流程，
见本页末尾接收修正；首版存储模式不能代表当前设备配置。

## 通话实现

Voice 能力检查只使用 `+CLCC=?`。没有照搬上游以 `ATH` 探测能力的做法，避免
初始化时挂断已存在的呼叫。call 对象沿用 MMBaseCall，保留拨号、接听、挂断、
DTMF、call waiting 和多呼叫方法；实际呼叫列表仍由标准 CLCC 读取和解析。
专用 factory 根据真实 CLCC 支持设置状态跟踪标志，避免父类私有能力位未初始化
时回退到错误的呼叫状态超时策略。

通用 `CLIP=1/CRC=1/CCWA=1` 配置在本机曾令主/辅助 AT 长时间等待，晚到结果
混入后续命令；此失败对照已保留，没有仅延长超时或忽略错误冒充正常。
现在使用原机 `RmcCallControlCommonRequestHandler` 初始化函数 `0x30fbe8` 的
`AT+ECPI=4294967295`，实际立即得到 OK，初始化和注册不再阻塞。
禁用接口时只移除本地报告/待执行 reload，不发未经核实的关闭魔数，也不挂断。

ECPI 通知只触发去抖/合并后的真实 CLCC reload，不凭猜测的厂商字段直接伪造
active/terminated。已有 RING/CRING/CLIP/CCWA 和 in-call 结果仍交 MM 的通用
处理器。未发起实际呼叫，未声称电话音频、IMS 或 VoLTE 已实现。

## Native MUX 与所有权

首版使用真实 n_gsm 的主 AT 1、NetAgent AT 45、URC-only 44；不修改已验证的
DPMAIF、loader、普通数据门控或 USB 角色。

MM 原有短信/通话通知仅处理主/辅助端口。首版新增 MM 自身持有的 gsmtty44 读取
lease，明确禁用其 AT init sequence，不在44上发命令。完整的 CMTI/CDSI/CDS、
来电及结束通知经主端口原生 `parse_unsolicited` vfunc 分派给既有处理器；没有
向主端口伪造 AT 响应、创建 PTY 或伪造 D-Bus 状态。CMTI 的存储锁/去重、PDU
解析和消息对象生命周期仍由 MM 管理。ECPI 在1/45/44均安装专用 handler。
后续核对完整原厂通道表，发现44只是 NetAgent URC，通用通知应另外接入2，
SMS 初始化/确认应走5；上述首版通道集合并不完整，现已补齐。

不增加短信/拨号服务，不运行竞争的原始 CCCI 脚本；延续 MM 调度和独占规则。
声音路由、IMS 用户空间及实际注册/呼叫承载不属于“D-Bus Voice 已出现”的证据。

## 部署、校验与回退

主要源码：

- `out/pecm30-modemmanager/mm-plugin-pecm30.c`
- `out/pecm30-modemmanager/mm-sms-pecm30.c`
- `out/pecm30-modemmanager/mm-sms-receive-pecm30.c`
- `out/pecm30-modemmanager/pecm30-telephony-protocol.h`
- `scripts/build-pecm30-modemmanager-plugin.sh`
- `scripts/test-pecm30-telephony.py`

目标插件路径仍为 `/usr/lib/ModemManager/libmm-plugin-pecm30.so`，root:root/0644。
最终本地构建与设备插件 SHA256 一致：
`1fefd67c98a43325a55102e57dfda68f71806666ff99d823d08d64a1e200e451`。
首版接口插件 `5df95dab...` 另存于设备
`/var/lib/pecm30-sms-receive-20261209/pre-direct-receive-plugin.so`。
接入前版本保存在 `/var/lib/pecm30-telephony-20261209/pre-telephony-plugin.so`。
回退应先确认没有真实呼叫、短信操作及 bearer，再停止 MM、恢复备份、重启 MM；
不要在活动业务中替换插件或直接重置基带。

新的完整文件包在 `out/pecm30-telephony-20261209/staging/`，没有覆盖此前归档的
MM/NM 成功版本。安装器仍默认 dry-run，安装文件不等于自动启动业务。

13套183项相关 Python 回归通过；新增测试直接提取实际 SMS/Voice/relay 函数，
由假 AT/存储后端执行22个离线生命周期场景，含 transient readiness、并发操作、
multipart 部分失败、锁失败、明确/不明确结果、无自动重发、原厂通知和被动 relay。
协议边界以 ASan/UBSan 检查；插件交叉编译 Werror、模块 W=1、ShellCheck 和包
SHA256 校验通过。合成结果不是实际收发或通话验证。
另从实际目标 `/usr/bin/ModemManager` 核对了插件使用的51个内部 API 动态符号，
包括 SMS PDU/存储 helper，全部真实导出，避免只编译通过却在首次调用时缺符号。

本地草稿只调用 Messaging.Create 与 Delete，没有调用 SMS.Send/Store；创建后
状态/存储都是 unknown，删除后 Messages=0。没有写 SIM 或发送到号码 `+0`。
原始命令审计和最终状态单独归档，不把查询成功写成业务成功。

私有证据目录保留任务起始日期：`artifacts/pecm30-telephony-20261208/`，包含 IDA
只读证据、失败对照、部署/冷恢复、接口与草稿检查、最终源码/二进制、回归和
manifest。日志包含设备标识，应保持私有，不直接公开。

下一阶段需有人值守：收短信、经确认发送一条短信、用指定普通号码测试呼叫和
双向声音，再决定 Spacebar / Plasma Dialer 的桌面验收。后续接收检查如下；
尚未授权或执行外发短信与呼叫。

## 2026-12-09 首次有人值守接收检查

用户首次发送的是 5G 消息/RCS，不能作为普通 SMS 接收测试。用户随后表示已
调整并再次发送；截至 04:45 UTC，目标设备的 MM 短信列表仍为空，最近没有
收到 CMT/CMTI/CDS 通知。用户随后明确确认收件号码正确，不再将号码作为疑点。

在确认 Calls=0、Bearers=0、DMA/probe=N 后，仅临时重启 ModemManager 到 debug
模式，通过 MM 自身串行查询 AT，没有抢读 native MUX 或重置手机/基带。
重新初始化真实扫描了 SM 和 ME，均无短信；CPMS 查询两处都是使用0、容量50，
不是存储已满，也未发现“短信已在存储但仅 KDE/MM 未显示”的证据。

CNMI 查询为 `2,1,2,1,0`，CSMS 为 `1,1,1,1`，CGSMS 为1，EPSB 为4095，
CREG/CGREG/CEREG 均报告本地注册。CIREG 查询为 `0,0,0`，没有 IMS 已注册的
证据；不能据此认定 IMS 缺失一定是普通短信未收到的原因。

原机 RIL 的 `RmcCommSmsRequestHandler::notifySmsReady`（`0x3c38c0`）使用
CSMS=1 和 direct-CMT 的 CNMI=1,2,2,1,1；radio 构造函数（`0x36f130`）还按
短信支持情况设置 `disable_sms`。这些只是待核对差异，尚不能视为根因。
只读 ECFGGET 查询 disable_sms 得到完整 ERROR，未据此猜测原值、写配置或
在缺少 CMT/CNMA 处理器时切换 direct 模式。

检查结束已删除本轮 runtime debug override，恢复原 ModemManager 启动方式；
注册正常、插件 SHA256 不变、Calls/Bearers 为空、DMA/probe=N。未外发短信、
拨号、删除短信、改短信配置或启用上网。接收仍未验证成功，不应标为可用。
本轮私有证据位于 `artifacts/pecm30-sms-receive-20261209/`。

## 原厂通道漏项与 direct-CMT 接收修正

完整原机 muxd 四套通道表和 RIL 的固定路径数组（`0x1561f0`）共同确认：

| 用途 | 原机路径 / RIL 逻辑通道 | n_gsm DLCI |
| --- | --- | --- |
| 通用短信/来电等通知 | pttynoti / 0 | 2 |
| SMS-ready 初始化 | pttycmd3 / 3 | 5 |
| 数据请求 | pttycmd4 / 4 | 1 |
| NetAgent 命令 / 通知 | pttynwcmd / pttynwurc | 45 / 44 |

`_GLOBAL__sub_I_RmcCommSmsRequestHandler.cpp`（`0x3c3ce8`）将 SMS-ready handler
注册到逻辑通道3；不能把此前验证的数据命令口1当作所有电话业务的原厂通道。
只摘录1/45/44的数据表行漏掉了通用通知口2，这是已确认的实现漏项，但尚不能
把它直接写成“真实短信已收到”的根因闭环。

现已更新原生 MUX helper、udev、MM grab/probe、读取 lease 和事件分派：

- 新 attach 常驻持有1/2/5/45/44，不在 helper 的额外 fd 上读取或写入 AT。
- MM 对2/44只被动读取，禁止其通用 AT 初始化/探测；CMTI/CDS/来电信号转交
  既有处理器，ECPI 仍触发真实 CLCC reload。SMS 口5也跳过不适用的通用探测，
  仅由明确的 SMS 操作使用，不成为数据 bearer 的自动候选 AT。
- 新接收模块显式在5顺序执行 CMGF=0、CSMS=1、CNMI=1,2,2,1,1，均已实机得到
  正常结果。完整 CMT 在1/2/44/45安装有界处理器，主要通用入口为2。
- 校验十六进制、176字节上限、SMSC/TPDU长度和 DELIVER 类型，再使用 MM 原生
  3GPP PDU parser。原始 PDU 私有持久归档和 MM take_part 均成功后，才在5发送
  原厂单行 `+CNMA=1,2,"0000"`；不盲目确认未保存或未被 MM 接纳的数据。
- 对正在确认或刚完成确认的重复通知去重；重新投递可再次确认，但不重复创建
  本轮已接受的对象。确认失败后停止自动确认，不重试超时命令或改用交互式流程。

私有原始 PDU 归档目录为 `/var/lib/ModemManager/pecm30-received-pdus`，目录0700、
文件0600，GLib consistent/durable 写入。它是诊断/恢复副本，不是应用收件箱：
没有实现从该目录自动恢复 MM 对象，MM Delete 也不会删除诊断副本。正式短信
应用的持久化、重启恢复及删除语义仍需后续验收，不能据此声称完整收件箱已就绪。

本轮未重启手机、MD 或现有 MUX attach 进程。旧 attach 仍持有1/45/44；为不
中断当前控制面，临时 transient 单元 `pecm30-gsm-telephony-lease` 只补持有2/5，
不读写 AT，并 BindsTo 原 MUX 单元。未增加开机服务；下一次正常 attach 将由
现有 helper 统一持有全部五个 fd。旧 ready.json 未伪造为由原进程持有新 fd，
数据 worker 同时识别已验证的旧/新集合，不放宽序列号、进程或 DMA 保护。

用户曾在仅改直送、尚未补2/5时发送 hello2，仍未收到。补齐两端口后，MM 已
实际列出2/5、SMS初始化成功，暂未观察到旧消息重投或新 CMT；未要求用户继续
重复发送。在数据口1试发 RIL 的 `EMEMS=1,0` 单次内存可用报告得到正常结果，
也未立即触发接收；同口 `ECFGSET="disable_sms","0"` 返回完整 ERROR，未误记为
已启用或加入初始化。它们是在补齐原厂通道之前的对照，不能据此判断正确业务
通道上的效果，或断言整份固件不支持该使能命令。
CIREG 仍无 IMS 注册证据；ERAT `11,0,22,0,0` 未改，不猜测必须切 RAT/启用 IMS。

6套83项相关 Python 回归、实际接收代码的5组 ASan/UBSan 生命周期检查、原有
22个 SMS/Voice 场景、3,094组 native bearer 检查、插件 Werror、模块 W=1 和
bundle manifest 通过。真实 CMT、运营商 CNMA 接受、外发短信及通话仍未验收。
接收修正阶段 outgoing SMS 类的原生 PDU编码仍保留，尚未执行 CMGS/CMGW；
不能由接收初始化推断外发成功。后续授权发送已改为明确使用5，存储协作仍未
验收，详见末节。

补2/5阶段完整包在 `out/pecm30-sms-receive-20261209/staging/`；未覆盖此前成功归档。
完整原机通道证据、两次直送对照、部署、真实来信未到的记录和回归均在本轮
私有目录。当前结论仍是“接收实现已补，真实收短信未通过”，不归咎于用户号码。

05:20 UTC 已移除临时 debug override，常规 ModemManager 暖重启后仍列出全部
五个 GSM 端口，Messaging/Voice 和注册正常，DMA/probe=N、异常0。05:21 UTC
最终列表仍为空。修改的插件、udev、helper、worker 在设备均为 root:root/0644，
SHA256 与新包一致；本轮审计没有在2/44写 AT，也没有 CMGS/CMGW/CMGD、
呼叫或无入站 PDU 的 CNMA 操作。未把等待中的网络重投算作已完成收信。

## hello3 实测与短信口持续读取修正

05:25:49 UTC 开启 MM DEBUG 日志后，用户发送普通短信 hello3。05:30:34 UTC
检查时短信列表仍为空，日志未捕获到 CMT/CMTI 或入站 PDU，私有归档也为空；
尚未进入 PDU 解析、MM take_part 或 CNMA 路径。不能把它记为收信成功，也没有
证据把问题归到 KDE 界面；此前已确认的目标 SIM 号码不再反复要求用户核对。

本轮发现另一项接收覆盖漏项：MM 当时常驻读取1/2/44/45，却没有持续读取5。
MUX helper 对5的额外 fd 只保持 DLCI 生命周期，不读取数据，不能代替 MM 的
通知监听。原机 `RfxChannel` 构造函数（`0x22514c`）为每个正常 AT 通道创建
`RfxReader`，不是只在执行命令时读取短信口。现已修正：

- 在现有 `setup_native_urc_port` 中补5的 MM lease，禁止通用 AT init，dispose
  对称关闭；不新增业务服务，也不让2/44成为命令口。
- direct-CMT handler 覆盖全部1/2/5/44/45。兼容有界数字前导字段，依据原机
  `onNewSms`（`0x3c5838`）逐项取值行为；尚未在实机观察到这种报文形态。
- 原运行测试的单一 handler mock 会错误地允许未注册端口收信，现按实际端口
  保存 handler/regex，并逐口覆盖；新增头部正反例，保留归档在前、确认在后和
  超时不自动重试等限制。

05:33:43 UTC 只暖重启 MM 部署，未重启手机、MD 或 MUX。实机确认 MM 现在
持有五个 GSM fd；5上的 CMGF/CSMS/CNMI 全部成功，收尾 open count 为1，未再
关闭。05:34:47 UTC 短信仍为0，尚无旧消息重投。因此这个漏项仍是已修正的
实现缺陷，而非已证实的实际丢信根因；已准备日志，询问用户是否方便发送 hello4
验证新改动，不连续堆叠未知配置。若仍无通知，应继续核对原厂初始化或协调同卡
Android 对照，不能仅凭未注册 IMS 就猜测必须激活 IMS PDN 或修改 RAT。

部署插件 SHA256：
`85be5767179cc201cadbe48d134c048bdcf00fa535cc5deff612b719f9c9d31d`。
上一版备份为设备
`/var/lib/pecm30-sms-receive-20261209/pre-sms-command-listener-plugin.so`。
本次35项针对性 Python 回归、实际接收代码7组 ASan/UBSan 检查、既有22个
SMS/Voice 生命周期场景、3,094组 bearer 检查和插件 Werror 构建通过；未把它们
算作真实收信验收。新包在 `out/pecm30-sms-listener-20261209/staging/`，保留前序包。

原机新增只读分析、hello3 结果、部署日志和本次回归仍保存在
`artifacts/pecm30-sms-receive-20261209/`。检查时 Bearers/Calls 均为空，
DPMAIF probe/run/faulted=N、RX/TX字节为0，未见 MD 异常；未发送短信、
呼叫、删除消息、无 PDU 确认、启用数据或改变 USB 角色。临时 DEBUG 日志设定
20分钟回退 INFO 的 timer，不更改 ModemManager 常规 ExecStart。

### hello4 结果：监听补齐后仍无入站通知

用户随后确认已发送 hello4。05:35:56 UTC 首检、05:36:41 UTC 延后复检均为
短信0、无归档，所有监听口未捕获 CMT/CMTI/EIMSCMT，也未发送 CNMA。MM 的
五个 fd 实际存在（1/2/5/44/45），注册 home，Calls/Bearers 为空，probe/run=N、
RX/TX字节0。因此单纯漏读5的修正没有闭环实际接收故障，不能继续把它当作已
找到并修复的业务根因，或要求用户在未变化的条件下持续重发。

下一项有区分度的业务对照是：协调短暂回到 Android，用相同 SIM 接收普通短信，
同时采集原厂 RIL 中的注册、接收初始化和真实通知/确认路径，区分网络投递条件
与 Linux 初始化差异。本轮未擅自重启切换系统、启用 IMS PDN 或变更 RAT。
原机 `handleReportSmsMemStatus`（`0x3b3a20`）也确认内存可用映射到 `EMEMS=1,0`，
但本轮未在5重新执行这项写配置；此前数据口1的成功结果不等于原厂短信通道
已验证。保留它为对照候选，不堆叠配置，也不把 IMS 未注册直接写成根因。

两次实测均保留完整私有日志；最终仍为“实现缺口已补、真实收信未通过”。

## 单条授权外发：CMS331，未成功提交

用户随后明确要求向指定号码（尾号3653）发送短信。本次使用短文本
`PECM30 Linux SMS test`，21个 GSM7 字符、单段、不请求交付报告，不进行
多号码、循环或失败重发，也不启用普通蜂窝数据。

发送前修正原生 SMS 类的通道选择：Send 明确引用原厂 `gsmtty5`，缺口时失败，
不回退数据主口1或辅助口45；保留已有 PDU 生成、全部分段预校验及 uncertain
保护。Store 的旧 mem2 锁/主口实现本次未改，仍须单独核对，不能据此宣称
存储或删除已在原厂短信通道闭环。9项针对性 Python 检查、7组实际接收代码
ASan/UBSan、23个实际 SMS/Voice 生命周期场景和插件 Werror 构建通过，包含
CMGS 必须走5及缺口无提交的检查。

05:39:39 UTC 仅暖重启 MM 部署；05:40:03 UTC 创建一条 MM 本地对象，随后
通过 D-Bus 核对 Number、Text、State 和数据保护。05:40:24 UTC 仅调用一次
Send，实际 AT 记录为5上的一条单行 `CMGS=33`，基带约95毫秒后明确返回：

```text
+CMS ERROR: 331
```

MM 映射为 `org.freedesktop.ModemManager1.Error.Message.NoNetwork`，没有 CMGS
reference，SMS/0 仍为 unknown，未标为 sent。05:40:53 UTC 审计确认只有一条
CMGS，未重试、无交互式 fallback、无 CMGW/CMGD 或呼叫；测试对象保留，未删除。
设备私有目录的 `outbound-authorized-13800000000-20261209/submission-attempted`
作为单次尝试标记，不在连接异常或结果不确定时重复执行。

这是有效的基带拒绝证据，不是接收端已收到或业务成功。它说明 registered/home
不能代替短信服务就绪检查，尚不能单凭331确定 IMS、NAS、SMSC 或某个初始化
参数是根因。下一步仍应核对同卡 Android 的真实短信承载和原厂 RIL，而不是
盲目激活 IMS PDN、改 RAT 或反复产生潜在计费短信。

部署插件 SHA256：
`89a5378a48d9160670c4ccacc2d839bf888649e33c9118038d2b2bb1c75319f1`。
上一版备份在设备
`/var/lib/pecm30-sms-receive-20261209/pre-outgoing-command-port-plugin.so`。
最新完整包 `out/pecm30-sms-submit-20261209/staging/` 保留原有两版包；本轮证据
仍在 `artifacts/pecm30-sms-receive-20261209/`，号码和正文仅保留在私有实测记录。
probe/run/faulted=N、AP侧RX/TX字节为0、Calls/Bearers为空；不把AP计数0写成
运营商零计费保证。未重启整机、MD、MUX，未改 USB 角色或启用数据。

## 原生控制口恢复与LTE附着对照（07:12 UTC）

用户确认Android同卡可驻4G，随后授权一次基带控制面冷恢复。已完成一次
MD/SCP恢复，没有重启手机；新完整包为 `out/pecm30-native-radio-20261209/staging/`，
保留上述短信版本。原生attach自己持有1/2/3/5/59/45/44，worker同步精确检查
新集合，原临时holder撤去；3/59重新正常响应。业务插件SHA256仍为上列89a5378a。
数据请求仍走1，网络控制走3、radio/RAT走59，不能将短信口5当成万能控制口。

EFUN关/开与LTE-only/NR选项对照仍未驻网；再按原厂EOPS=0自动选网，延长42次
采样看到了LTE小区和EREG0/2，但没有LTE/home或roam。没有因此产生新CMGS、
启用IMS PDN或普通蜂窝IP。当前已恢复ERAT22/0、E5GOPT7、EREG0和原手动NR，
实际MM registered/home/5gnr；timer/observer均停、恢复标记全部清除，DMA/probe
OFF、RX/TX0、异常0、Calls/Bearers空。6套92项Python回归及只读最终审计通过。

原厂关闭数据的5G→4G实录现已取得，实际LTE及恢复NR都通过；下一步是Linux
自动选网/E5GOPT7的原机序列对照，不再重复确认Android能否驻4G。目标专用
只读采集器 `scripts/collect-pecm30-android-radio.sh` 有8项测试，默认不访问ADB；
新增Android切网控制器14项回归通过，含完整mask回退和Binder管道捕获。详细
时序、取证边界和包/设备manifest见[发送承载排查](pecm30-sms-send-investigation-20261209.md)。
