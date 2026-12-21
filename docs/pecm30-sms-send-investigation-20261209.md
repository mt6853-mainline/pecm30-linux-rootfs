# PECM30 CMS331 发送故障排查

> **2026-12-10 最新：LTE 已真实驻网并完成单次短信发送，MR83/sent，对端确认收到。**
> LTE 下接收也已通过；NR 下新接收对照未通过，同条 nr1210 在切回 LTE 后收到。
> 不能据此称 NR 的历史 CMS331 已修复，NR 外发本轮未测。当前证据与恢复状态见
> [LTE 短信实测与 NR 对照](pecm30-sms-lte-validation-20261210.md)。以下 LTE 不可驻网、
> 仅有一次失败 CMGS 等表述保留为 12-09 历史，不再是最新累计状态。

最新续作已返回Linux #303，WLAN正常，但本次MD尚无HS1，不能提供MM/SIM服务，
因此还没执行原厂序列LTE对照。已实际修复并验证SCP探针的awake配对，不代表
MD冷启动或短信修复；详见[返回Linux与启动隔离](pecm30-linux-radio-return-20261209.md)。

截至2026-12-09本轮Android对照结束，发送仍未修复。Linux侧用户授权的4G对照未能完成驻网，
没有增加 CMGS，累计仍只有用户授权的那一次失败提交；没有用循环短信探测
或把 AT 配置成功算作业务成功。
Linux运行基线为 `PECM30TEST000001`、#303、WLAN SSH；后续获用户授权切换
Android取证，没有切USB角色。直接软件复位后Android一度HS1启动失败、无IMEI/SIM，
再经用户另行授权正常重启Android一次，HS1/HS2通过，用户已确认IMEI/SIM恢复。
现已采到Android实际RIL/注册基线及关闭数据的LTE切换实录，已恢复原NR配置。经过、数据
保护及交接缺口见[Android对照与恢复](pecm30-android-radio-comparison-20261209.md)。
用户已确认同卡、同手机在 Android 关闭移动数据和5G后能正常驻留4G；这项是用户
实测报告，本轮自动对照也确认slot0 LTE CS/PS HOME并取得实际RIL日志。一次获准的基带冷恢复已完成，控制口
3/59恢复正常；后续自动选网观察到了LTE小区，但注册状态仍0/2，不是LTE驻网。

## 已取得的实机证据

06:45 UTC以前这批取证在确认 Calls/Bearers 为空、DPMAIF probe/run=N 后，临时 runtime mask MM，停止
它并核对 MainPID=0，再由既有 AT helper 独占读取。退出 trap 解除 mask 并恢复
常规 MM；从未与 MM 抢读同一 tty，也未停止 MD/MUX。2/5的既有临时 fd holder
保持通道寿命。失败草稿在首次停止前已导出；MM RAM 对象随后随暖重启消失，
没有执行 CMGD 或删除 SIM 内容。

05:44 UTC 在正确短信口5完整读取：

| 项目 | 实际结果 | 边界 |
| --- | --- | --- |
| CPIN/CFUN | READY / 1 | 不等于短信网络可用 |
| CREG/CGREG/CEREG | home，AcT=11 | 不能据此证明真实电路域或短信承载存在 |
| CGATT | 1 | 分组注册不等于 SMS over NAS/IMS 就绪 |
| CSCA | 已存在的中国移动国际格式中心地址，TOA=145 | 未发现空 SMSC；没有改写地址 |
| CSMS | `1,1,1,1` | 本地服务支持，不是网络授予 |
| CNMI | `1,2,2,1,1` | 直送配置已在口5生效 |
| CPMS | ME/SM/SM，各0/50 | 没有发现存储已满 |
| CGSMS | 1；test支持0–3 | 不能将它当作 LTE/NR 的短信解锁开关 |
| CIREG | `0,0,0` | 无 IMS 注册证据 |
| C5GUSMS | `0,1` | 按 R15/R18 标准，5GS NAS 短信 availability未知、当前未允许 |
| C5GSMS | 0 | 接入偏好，不是 IMS/NAS 模式 |
| CEER | `0,NONE` | 无可用的额外失败原因 |

原机 RIL 的单行 CMGS 格式、TPDU 长度和通道已再次核对。`handleSendSms`
（`0x3b2860`）和 IMS 请求分派仍最终使用同一 native CMGS 实现；没有找到应当
改用另一种“IMS CMGS”格式的依据。现有 PDU 的目标编码、GSM7单段长度和
默认 SMSC 用法未发现异常；不能把即时 CMS331 误写成单纯 KDE/MM 界面问题。

## 已做的单变量诊断

05:48:07 UTC 在口5仅一次执行标准 `C5GUSMS=2,0`，请求使用 NAS 短信并开启
状态上报，返回完整 OK。随后立即及10/20/30秒后读取，仍为 `0,1`，CIREG仍为
`0,0,0`，注册仍 home/AcT11。没有因此提交另一条短信，也没有强制断网重新
注册、重置 MD 或修改 RAT。这个结果只说明本次观察窗口内未获得允许，不能
断言运营商永久不支持，也不能断言模组确已完成新的 NAS 注册过程。

05:53:29 UTC 用 `C5GUSMS=1` 关闭本轮额外状态上报；未附加第二参数，未请求
停止 NAS 短信。请求使用的状态不伪称已恢复到不可查询的旧值，未写入持久化
初始化；报告关闭后仍读到 `0,1`。没有执行 EIMS=1、激活 IMS PDN 或改 APN。

原厂 radio handler 注册在逻辑通道8，完整 mux 表映射为 pttycmd9/DLCI59。
05:49:24 UTC 首次独占该口，AT/CFUN/C5GUSMS/CIREG均得到完整终结结果，但
原厂已知的 `ECFGSET="disable_sms", "0"` 和 ECFGGET 都返回完整 ERROR。
因此此前数据口1的拒绝不再是唯一对照；本次也不能宣称短信使能已设置成功。
随后重新打开59，ERAT?发生无终结超时；没有继续在这个可能失步的通道发指令，
没有把空响应当作 ERROR 或重发写命令。5仍正常，MD异常0。59的关闭/重开行为
另留诊断，不为本次短信任务强行冷复位。

## 避免照抄参考中的错误

已有参考 `reference/modemmanager-mtk-soc`，提交
`7b55aa04ad250dec7bd0d2fb5b458cd3df9d0763`，在 CGSMS 注释中把3称为分组域
优先、2称为电路域优先。ETSI官方 R15/R18 §10.1.21 明确恰好相反，并明确
CGSMS 不适用于 LTE/NR。参考自己也记录切换1/2/3未解决331。因此本轮没有
复制其 CGSMS=3 重试逻辑，也没有修改参考代码或把改偏好当作成功修复。

官方 PDF、文本、视检图片及 URL/SHA256 在 `refs/3gpp/ts-27.007/`，不放 `/tmp`。

## 授权4G对照：未能驻网，未发送短信

用户明确同意短暂4G对照：只有真实 LTE/home 驻网后才允许向原指定号码试发
一条短信，然后恢复原配置；没有授权循环重发。实测未达到驻网前置条件，
因此没有创建本轮草稿，也没有调用 Send 或执行新的 CMGS。

本地原机 RIL `requestSetPreferredNetworkType`（`0x395fac`）确认 Android LTE-only
映射到 ERAT=3,0。恢复值不能误用查询的前两项：

```text
+ERAT: 11,0,22,0,0
```

原机 `requestGetPreferredNetworkType`（`0x39651c`）实际跳过前两项，第三/四项
才是配置的模式/偏好，即22/0。05:53口5也读得相同结果；ERAT test只列0–14的
旧能力表，未覆盖当前NR模式22，不能盲信表或未验证回退就开展切换。

05:59:57 UTC 已先验证 `ERAT=22,0` 返回 OK 且读回配置22/0。06:04:24 UTC
再验证恢复同运营商手动 NR 选网 `COPS=1,2,"46000",11`、格式恢复 `COPS=3,0`
均成功，最终 `COPS: 1,0,"China Mobile",11`。`COPS=3,0` 只恢复输出格式，
没有用 `COPS=0` 将原手动选网擅自改成自动。

| 时间（UTC） | 操作 | 实际结果 |
| --- | --- | --- |
| 06:02:14–06:03:10 | 单独 `ERAT=3,0`，随后限时读取注册 | 配置变为3/0，但九次采样仍 home/AcT11；未把配置写成功当成 LTE 驻网，恢复22/0 |
| 06:07:00 | 再次设置 LTE-only 偏好，向同一46000请求 `COPS=1,2,"46000",7` | 约44秒后完整返回 `+CME ERROR: 100`；没有真实 LTE/AcT7 证据，未发短信 |
| 06:07:44 起 | 立即执行有保护的恢复脚本 | ERAT配置22/0、原手动46000/AcT11、输出格式0均读回确认；MM恢复正常 |
| 06:08:41 | 恢复后只读复查 | ERAT `11,0,22,0,0`、COPS原值、CEREG home/AcT11；CEER仍 `0,NONE`，CIREG `0,0,0`、C5GUSMS `0,1` |

`CME100` 是泛化的 unknown，不能据此断言运营商拒绝、无4G覆盖、SIM不支持
LTE 或 IMS 就是根因。本次对照被 LTE 驻网失败阻断，不能比较4G/5G短信成功率，
也不能记成“4G短信同样返回331”。恢复初期 ERAT 当前制式曾为255，配置仍22/0；
随后 COPS/CEREG 和常规 MM 均确认回到 NR/home，未只凭配置恢复就宣布联网正常。

本地 IDA 复核原机 `requestSetNetworkSelectionManualWithRan`（`0x380440`）
和 `...WithAct`（`0x3807b4`），LTE确实使用相同的 COPS/AcT7 格式；没有找到
应将7换成别值的依据。失败后的 `updateSbpInfos`（`0x3aa6d0`）只查询 SBP 并
更新 Android property，不是隐藏的LTE恢复/短信使能指令；未将它当作修复写入。

两轮修改前均设置 transient 自动回退保护；第二轮先创建 RAT 和 operator 两个
恢复标记，再改变配置。发生明确错误后由 EXIT trap 立即恢复，不等待定时器。
两个标记均已清除，确认恢复后停止本轮回退 timer；未留下定时选网操作。
未重启手机、MD 或 MUX，未使用59超时通道，原五口监听和2/5临时 fd holder保留。

## 原厂网络口、NR选项与注册通知取证

06:34 UTC 独占只读检查进一步确认：`E5GOPT=7`、`CEMODE=1`，EPBSE 的 LTE
低/高掩码为223/482，包含B1/2/3/4/5/7/8和B34/38/39/40/41。这只排除了
“LTE频段掩码全零”，不等于这些频段实际可用、射频校准或当地覆盖已通过。
未修改频段。标准 `CNEC=?` 返回CME100，未据此启用未知拒绝报告。

原机 IDA 新核对两组全局注册器：`RmcNetworkRequestHandler`
（`0x394ae4`）在逻辑通道1，即pttycmd1/DLCI3；radio/RAT handler在通道8，
即pttycmd9/DLCI59。短信口5不是这些控制指令的通用替代品。
`requestSmartRatSwitch`（`0x387194`）明确包含将NR选项7改为1的路径，
而不只是改ERAT偏好；本轮依据这个原厂路径做有回退的临时对照。

| 时间（UTC） | 操作与证据 | 结论 |
| --- | --- | --- |
| 06:35:34 | 在5尝试原值 `E5GOPT=7`，30秒只有回显、无终结结果 | 未继续写1，未将超时记成成功或反复重发 |
| 06:37:33 | 按原厂映射在3读取原值，再执行同一原值7并读回 | 完整OK；明确存在通道差异，不能据此前5的结果认定NR配置不支持 |
| 06:38:29–06:39:13 | 在3将E5GOPT改为1，六次读取仍显示原NR驻留；随后同运营商LTE选网 | 仍返回CME100，立即恢复NR选项7、ERAT22/0和原手动选网 |
| 06:41:07–06:41:48 | 临时EREG=3，在3组合E5GOPT1和ERAT3/0；同步被动读1/2/5/44/45，再做一次LTE选网 | 仍CME100；本次保留了失败后的状态和异步通知，而不只看恢复后的home |

这次通知在2观察到EREG从1变2（搜索态）。失败后COPS只剩模式1、没有运营商，
ERAT当前制式为255、配置3/0；CEREG/EREG/EGREG均为搜索态2，未观察到明确
拒绝态3、真实LTE/AcT7或非零拒绝原因，CEER仍0/NONE。旧TAC/小区/NR字段在
搜索态仍可出现，不能将它们写成当时仍成功注册NR，也不能把无拒绝原因当成
网络侧一定没有问题。被动抓取有时限和容量限制，未发送短信、确认或IP业务。

本轮诊断回退曾因重复停止已被systemd卸载的临时observer而提前退出；已修正为
检查active后再停止，并将启动阶段也纳入EXIT保护。06:42:35立即手动执行修正
脚本，EREG0、NR选项7、ERAT22/0、原手动NR选网均读回确认。MM暖启动短窗曾
尚无modem对象，随后实际registered/home/5gnr已复核；未把短窗失败漏记为恢复。
所有恢复标记已清除、回退timer停止、observer停止，重复清理不重启MM或发AT。

为防止新增诊断口关闭/重开，transient `pecm30-gsm-network-lease` 只持有3的
raw fd，不读写AT，BindsTo既有MUX；没有新增开机服务或改写旧ready.json。
它与此前2/5的临时holder分别记录，不伪称原attach已持有这些新增fd。

## AT诊断工具的raw TTY缺口修复

发现既有 `scripts/pecm30-modem-at.py` 打开新tty后未设置raw，只因常驻口已由
MUX/MM设raw而未暴露。主机PTY实际复现了命令CRLF被改为CRCRLF、响应分行和
响应向基带回显的风险；不能把新口的回显/超时全部当成固件不支持。

现改为独占flock成功后、任何读写前，仅对TTY调用
`tty.setraw(..., when=termios.TCSANOW)`，不flush待处理通知；打开加O_NOCTTY。
非TTY的原始ccci设备保持原路径，抢锁失败不会改termios。新增实际PTY字节保真、
无回显、保留待处理通知、调用顺序和抢锁失败检查，18项AT检查通过；相邻19项
device与27项MM worker检查也通过，共64项，另诊断脚本Bash/ShellCheck通过。

06:44:30增量部署helper，SHA256为
`6f2be257e3228368500944aa7caa223d02a04e773a0fed2617004ece13527394`。
设备旧版备份 `pre-raw-tty-modem-at.py`。随后仅只读重试59上的AT仍无响应，
没有继续向该口发配置或重置MUX。因此raw缺口已修，但59重开异常和真实短信
仍未解决，不能把这个工具修正写成短信修复。旧完整业务包未覆盖或伪造更新。

## 一次授权冷恢复与原生控制口持有修正

用户已明确确认 Android 同卡4G可用，并授权仅一次基带控制面冷恢复，不重启
手机、不切USB角色、不启用蜂窝IP或发送短信。06:56 UTC起实际执行一次
`pecm30-md-runtime-test --cold-scp`，HS2/SCP/AT均通过；前后内核 boot ID一致。
这次授权已经用完，不将后续失败解释成可自动再复位。

`pecm30-gsm-mux.py`现在自己持有1/2/3/5/59/45/44七个raw通道，worker接受
精确新集合，同时保留旧已验证集合；没有放松序列号、pid/starttime或DMA保护。
原先2/5和3的transient holder随旧MUX停止，不再依赖临时补口，也没有增加服务。
07:12 UTC只读审计确认ready与真实八个设备fd相符，包括物理ttyCCCI0。

新包位于 `out/pecm30-native-radio-20261209/staging/`，安装前备份位于设备
`/var/lib/pecm30-cellular-mm/backups/20261209T065613/`。业务插件和n_gsm二进制
未变。冷恢复后在59上CFUN/EFUN/ERAT均正常响应，3上COPS/E5GOPT正常响应；
因此此前失步控制口已恢复，不再把59异常继续记成当前阻塞项。

原厂radio路径已确认使用 `EFUN` 控制射频。fresh状态CFUN/EFUN均0，在59
执行EFUN=1后原手动NR驻网恢复。06:58:39 UTC另做有回退的射频关/开顺序对照：
EFUN0、ERAT3/0，网络口3设置E5GOPT1/EREG3，再EFUN1。随后同运营商LTE
选网仍返回CME100，未驻网、未发短信，06:59:27 UTC起恢复原配置并确认NR/home。
该射频对照不是第二次MD/SCP冷恢复。

## 自动选网延长观察：找到LTE小区，不是注册成功

原机 `requestSetNetworkSelectionAutomatic`（`0x37ff98`）使用 `AT+EOPS=0`。
为区分手动选网差异，分别进行了短窗和42次有界采样；两轮均有独立回退timer、
EXIT恢复和五口被动监听，没有发短信或激活APN/IMS PDN。

| 时间（UTC） | 实际结果 |
| --- | --- |
| 07:01–07:03 | ERAT配置3/0、E5GOPT1、EOPS0后先保留NR/home；07:03:11首次出现AcT7的小区字段，但CEREG stat0、COPS仅模式0 |
| 07:04–07:09 | 42次延长采样，先NR，再出现多个LTE小区；CEREG仍0，EREG在0/2间变化，未出现LTE/home或roam |
| 07:09:00起 | 恢复ERAT22/0、EFUN1、EREG0、E5GOPT7、原手动46000/AcT11及格式0，全部完整OK且读回确认 |

延长版EOPS0之后读回ERAT `11,0,3,0,0`、E5GOPT1，排除“自动选网指令立即
恢复原NR偏好”的猜测。被动口2同样出现EREG0/2和LTE技术位4096；LTE TAC/小区
发生变化说明不只是原NR字段未清，但不能据此证明EPS附着或短信承载可用。
最终EGREG0/0、CIREG0/0/0、CEER0/NONE，仍无具体拒绝原因。

未写入 `actual-lte-confirmed`；测试服务的exit-code表示“未达到LTE驻网条件”，
不是回退失败。三轮均有 `original-mode-restored`，无 `needs-restore`残留，
回退timer和observer已停止。最后MM实际registered/home/5gnr，不只确认了配置。

## 原厂实录与下一步：对齐切网序列，而非继续猜写配置

08:05:56 UTC的Android实际对照现已成功：只写ERAT3/0、E5GOPT保持7，约2.4秒
后EGREG stat1/eAct4096，快照确认slot0 CS/PS LTE/HOME。普通数据仍关闭，原机
CGACT查询0–8均为0；没有借机发送短信。08:06:17 UTC恢复完整原集合，随后
NR_SA/HOME重新确认。完整日志、回退和Binder输出FD修复见上述Android对照记录。

因此下一轮Linux应先保持E5GOPT7、对齐自动选网，再单独ERAT3/0；此前测试
额外把E5GOPT写成1，不能称为严格复现原机流程。还不能认定7/1就是根因，
也没有取得本轮早期附着初始化的完整日志；暂不猜写EGTYPE/EDALLOW/ECNCFG。
保持Android，不再复位来补日志。以下保留前期采集器和IDA分析的来由。

Android能驻4G已经确认，不再要求重复核对SIM能力。还缺关闭移动数据条件下的
原厂启动和5G→4G切换radio日志，用以比较实际通道、初始化顺序和附着流程。
截至07:12 UTC尚未切换Android；后续授权切换和实际日志见上述Android对照记录。
没有操作当前连接的其他ADB手机。

新增 `scripts/collect-pecm30-android-radio.sh`：默认dry-run，不访问ADB；执行时
固定 `-s PECM30TEST000001`，再核对Android ro.serialno。要求mobile_data及已有
数字后缀项严格等于0；启用、缺失或畸形值均停止，不自行改设置。仅采getprop、
telephony/phone快照和 `logcat -b radio -d`，不清日志、不碰RIL的tty或写AT。
证据目录须全新且父目录已存在，目录0700、文件0600，成功后生成SHA256SUMS；
没有AT trace也保留原始radio日志，不伪称采到了初始化。

仅当用户已准备好目标Android、关闭移动数据并落实返回Linux路径后执行：

```sh
bash scripts/collect-pecm30-android-radio.sh --execute artifacts/pecm30-android-radio-NEW
```

本地IDA继续核对到：数据handler逻辑通道4对应pttycmd4/DLCI1；attach路径
`0x322e48`发送EGTYPE=4，detach路径`0x323114`发送EGTYPE=0,1；EDALLOW的
默认数据SIM/allow状态与ECNCFG同步的dataOn字段是不同配置，后者在`0x3399d8`。
这些分支依赖实际SIM/请求/功能配置，不能只见到字符串就认定本机必发或是根因。
本轮未新写EGTYPE/EDALLOW/ECNCFG，更未将它们偷偷加入MM初始化；需原厂实录
判断移动数据关闭时的实际顺序，避免为短信试验启动未知流量的默认/IMS PDN。

6套92项Python测试通过，另包含实际接收代码7组ASan/UBSan和23个SMS/Voice
离线生命周期场景；新采集器8项覆盖双重身份、数据保护、私有权限、禁止覆盖、
采集失败无成功manifest和只读命令。ShellCheck/Bash检查与已部署文件manifest
核对通过；离线通过不代表短信或LTE业务成功。

最新插件仍为 `89a5378a48d9160670c4ccacc2d839bf888649e33c9118038d2b2bb1c75319f1`，
没有为了诊断修改业务插件或引入新开机服务。07:12 UTC检查结束 MM/MUX 正常、registered/
home、Calls/Bearers为空、MD异常0、probe/run/faulted=N、AP侧RX/TX字节为0。
历史CMGS日志仍只有05:40那一次，没有新增短信或IP业务；MM日志已恢复 INFO，诊断均在
`artifacts/pecm30-sms-receive-20261209/`，保留私有权限和校验清单。
