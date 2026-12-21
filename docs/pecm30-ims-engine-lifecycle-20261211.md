# PECM30 IMS 初始化路径核对与原生只读配置查询（2026-12-11）

> 最新：新授权的两阶段窗口已完成，v2原生候选随v24部署；实际报告开关为1，
> `InspectSmsPolicy`被基带拒绝，值仍未知，不能把内部名称同表当作AT可读证明。
> 按原机记录唯一一次VoLTE+短信注册对照仍超时；不再启用故障会话。
> 见[冷发布与实测](pecm30-ims-v24-cold-20261211.md)。以下为部署前分析/构建记录。

## 最新：SMS-only 策略查询候选 v2

进一步核对完整原机 MD 名称表，`sms_over_ip` 位于同一189项表的index3，
`ipol_ims_no_voice_sup_sms_enable` 位于index74，起始项为 `epvs_reset`；
`volte_support`、`wfc_support` 也在其中。这将无语音短信策略与此前已实机成功的
EPVSGET 查询路径联系起来，不应把它作为 ECFGGET 的普通报告开关随意处理。
原 AT 表另确认 EPVSGET callback `0x9009e642`，ECFGGET callback `0x9009e284`。
**同表成员关系已证实；这个具体 key 的实机返回、当前值及实际抑制条件仍未证实。**

因此新增 `InspectSmsPolicy()`，无输入参数，仅查询固定
`EPVSGET="ipol_ims_no_voice_sup_sms_enable"`，不写 EPVSSET，也不自动更改 profile。
与原 SMS provisioning 共用异步值读取逻辑，但有独立 key、attempt、accepted、value和known状态：

- 必须同时得到本次命令终结及匹配 key 的布尔 URC，只有 OK 不算读到值。
- 命令原有5秒超时，OK之后最多等10秒匹配通知；超时不重试，迟到值不变成成功。
- `sms_over_ip` 与策略值不会串台；查询互斥，不为观察创建或删除任何 IMS 租约。
- 新策略查询在发送前及发布值前重验 physical binding/cold transport；状态 revision
  改变、通知冲突、provider变更或对象失代均不发布 known。
- 新增 `sms-policy` 状态对象；仅 known 时附 `no-voice-support-sms-enabled`。
  它不修改引擎、注册、语音/SMS available，也不替代 quiet 或恢复证明。

原生 D-Bus 授权和 MM operation lock 同样覆盖新接口；真实私有总线测试确认查询等待通知
时锁不会提前释放，并发 Start被拒绝，超时之后解锁而保留 faulted 租约。

最新候选为 `out/pecm30-ims-engine-lifecycle-20261211/mm-candidate-v2`，**未部署**：

- ARM64 Werror通过，plugin SHA256：
  `7fe2a63b8b73da8db0c4bfc0092a7ebf752168b072bb59d78d42f2b527ce64a6`。
- source manifest SHA256：`9af3aa1825f16e4f76ab56cf386f85d88e68c1206e6547570a1099247fede3b5`。
- core6项Python及83组C、私有D-Bus31组、transport7项/原生verifier5组通过；
  既有 SMS query 的先通知/后通知、冲突、超时和dispose测试保持通过。
- 新增策略与 SMS query隔离、实际匹配值前不解锁、0/1与未知区分、故障租约保留、
  物理换代/状态变更、超时后旧值不污染下一项查询，以及对象销毁时取消等待的覆盖。

本轮没有新的启动许可、部署、AT或业务测试；手机仍是下面所述 v23 故障现场。
原许可已用完，之前发出的新窗口询问尚不等于获准。当前只能说获得了可验证的策略读回入口，
**不能说已经找到或修好 SMS-only/NR IMS 注册的根因**。后续先取得实际值和初始化证据，
再决定是否使用已有的显式 VoLTE/VoNR profile，不盲开语音能力或移动数据。

## 状态与边界

上一轮是实际进展：完成两阶段冷部署，修复原机 MDOTA 缺失和 MUX 权限缺陷，
同时证明这两项修复仍不足以使 IMS 注册。本轮继续本地代码/原厂分析，未重启、热换服务、
重放 Start/Stop/Recover、发送 AT、发短信、拨号、播放声音或启用普通数据。

只读重核手机仍是 serial `PECM30TEST000001`、boot
`39ad9d3c-25d4-4e71-af72-12ec3bbe0693`、#303/v23、generation1，MM2728/MUX2691。
MD exception/source/IRQ/PM/TTY fault均0，Q6仍2帧/16字节/channel59，WLAN为唯一路由，
没有 `ccmni0`，原 IMS 故障意图保留。**IMS、VoLTE/VoNR及完整语音目标仍未完成。**
实机基线和两次启动记录见[MDOTA两阶段实测](pecm30-ims-mdota-maintenance-20261211.md)。

## 原厂配置与启用不是凭命令名合并的同一步

继续使用本机当前 RIL，SHA256：
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。
复用现有 RIL/MD IDA worker，只读查询，不重开 MD 数据库或运行 Android 二进制。

- `RmcImsControlRequestHandler::requestSetImsEnabled()`，地址 `0x3cb7c8`，确实生成
  `AT+EIMS=%d`；这是另一条请求，不能仅凭 RIL 含此函数，就断言本次一定缺少 `EIMS=1`。
- `requestSetImsCfg()`，地址 `0x3cabb0`，生成六字段 EIMSCFG，原厂日志明确把第六字段
  称作 `eims`。`RtcImsConfigController::triggerImsCfgCommand()`（`0x2d979c`）还会按
  原厂资源、运营商及允许关闭 IMS 的策略计算它，不是任意固定常量。
- 同一原厂路径对 feature version>=2 把 VoNR/ViNR 编到前两个字段的 bit1；现有
  `Pecm30ImsConfig` 和命令生成器已经实现并测试，未误改成六个纯布尔字段或新增重复实现。
- 原厂把 `EIMS: 0/1` 视为 disabling/enabling，把 `EIMCFLAG: 0/1` 视为
  disabled/enabled。收到前者、配置 OK 或注册查询为0，都不能替代 off 完成证明。
- 当前完整 MD 镜像存在不带加号的 `EIMS` 名称，但未找到完整 `+EIMS\0` 命令项或
  `EIMCFLAG` 字面量。动态构造/不同版本路径仍有可能；**字符串缺失不证明命令不支持，
  更不能据此取消引擎 quiet 门禁。** 本轮没有盲加任何启用/关闭命令。

MD固定窗口复核：IWLAN EIMSCFG callback `0x900c9d24` 解析六参数并发消息 `0x80d1`；
IMC 的 `set_ims_enabled` 位于 `0x90ac4e30`，写 context+`0x5cf7`，
`set_init_read_nvram_ready` 位于 `0x90ac4e94`，写 context+`0x5cf6`。
两者也不同于 `get_ims_support`（context+`0x5cd9`）和 power-on flag（context+`0x5cd8`）。
这些是正确边界解码的静态证据，不是已经读取到运行手机的内部 flag；没有向猜测的物理地址读写。

## 已补的原生查询

原厂 `enableSipRegInfoInd()` 使用
`ECFGSET="report_eimsreginfo_urc","1"`。此前新 receiver 只被动接收报告，
并没有读回这个开关。因此四类报告 observed=false，不能解释成“开关确认已开但没有 SIP”。
该开关对各类报告的完整覆盖范围也没有被推定为已知。

新增同一 native MM owner 下的 D-Bus `InspectConfiguration()`，无输入参数：

- 只允许固定 `ECFGGET="report_eimsreginfo_urc"`，不接收任意 key 或 AT 文本，不做 setter。
- 继续原 `Device.Control` 授权、有效/已启用 modem 门禁和 MM operation lock，
  不新增服务、裸TTY helper或临时提权。
- 只用原 DLCI5，发送前后验证 cold MUX anchor、physical binding、owner generation、
  provider健康/身份和观察 revision；没有端口回退。
- 一次实际查询后，无论成功、错误或超时，同 owner 不重试；使用原 AT 队列5秒超时。
- 仅接受固定 key、单行、0/1 的结构化返回，拒绝错 key、多行、多字段、越界和截断；
  失败不发布值，也不保留可能含用户资料的任意返回字符串。
- 允许在无活跃命令的 faulted owner 做这个只读查询，但不打开/清除租约、不视作恢复，
  不改变控制器状态、引擎、注册、承载或普通数据状态。
- 迟到回调不能清除新 owner 的 pending/command owner，也不能发布旧代读回。

`GetStatus` 新增 `configuration-observation`：`attempted`、`pending`、`known`，
仅 known 时附 `report-eimsreginfo-urc` 布尔值。这只是一次配置观察，
不把 true 当成注册完成，也不把 false 当成已经证明的唯一根因。

RIL 的 ECFGGET 用户代理读取分支和既有真实 modem 返回都确认其 `key,value` 单行格式。
但**这个具体报告 key 在 Linux 上的实机读回尚未发生**，当前手机仍跑不含此方法的 v23。

## 第一版构建和验证

- 新候选：`out/pecm30-ims-engine-lifecycle-20261211/mm-candidate-v1`，未部署，未替换旧冷包/pin。
- ARM64插件 `-Wall -Wextra -Werror` 构建通过，SHA256：
  `89a88d498b1853d39b4cf2360434bbeaaa831325f256f698e5d684f98b7f3c4b`。
- source manifest SHA256：`982191badc50f2b6ff44c0b27a980e789adcf83fed4c9099f93c5d1c7b36dd58`。
- core6项Python及76组实际C控制/观察场景通过 ASan/UBSan，另有真实租约/退出/恢复测试。
  新增固定解析、不激活/不恢复、保留故障租约、失败/timeout不重试、provider/revision变更、
  无原端口/忙owner、对象重建与迟到回调测试。
- 私有 Unix D-Bus29组通过，含拒绝授权、真实生成的 skeleton、operation lock、并发 Start
  被拒绝、错误后解锁、保留故障记录和只读一次性；不是仅测试直接 C 调用。
- transport7项及原生verifier5组、既有v23冷包28项回归通过。

本轮现场快照证明运行的 plugin/bundle仍是原 v23，不把本地候选混记成已上线。
代码、测试、原厂窗口和构建证据位于对应 `scripts/`、`out/` 和
`artifacts/pecm30-ims-engine-lifecycle-20261211/`，敏感目录700/文件600，未放 `/tmp`。

已询问新的两阶段维护许可，但询问不等于授权。本轮尚未建立新维护窗口、停服务或复位；
后续若获许可，仍须按当前 v23/faulted 的真实身份另做精确交接和回退包，再验证初始化/注册。
不会自动重用已耗尽的两次启动，也不会以只读接口、编译或测试通过宣称 IMS 目标完成。
