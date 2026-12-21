# PECM30 IMS 实现续作（2026-12-10）

> 最新实现见[12月11日原生启停/注册控制器](pecm30-ims-control-20261211.md)：v11仅本地，
> 默认被动，公共授权入口/孤儿恢复/真实IMS及通话音频仍未完成。本页为此前阶段。

> 最新：12月11日已按新授权进行IMS前置/停用诊断，固件版本3已真实读回；原生前置查询
> 候选更新至v5，仍未部署、未注册。见[注册诊断](pecm30-ims-registration-20261211.md)。
> 通话音频已本地补Hostless Speech/PCM2，未验收，见[音频准备](pecm30-ims-speech-20261210.md)。
> 本页授权边界和v2记录均描述当时阶段，不替代最新记录。

> 后续已增加默认关闭的原生承载应答/P-CSCF默认回复和独立持久租约，最新候选为v4，
> 仍未在手机启用或部署。见[承载应答与所有权续作](pecm30-ims-bearer-20261210.md)；
> 本页v2构建、测试数量及“确认协议未实现”部分保留为前一阶段记录。

## 范围和当前结论

当前目标保持为补全 IMS，包括短信、VoLTE、VoNR 等；**暂不做短信、通话、联网测试**。
这个新边界取代前轮“允许少量 IMS 诊断流量”的执行许可。本轮不启用普通数据或 IMS
连接，不重新注册/切 RAT，不发新的串口诊断命令，不播放测试音，不重启或替换手机软件。
仅用已有 WLAN SSH 被动读取现有状态，在工作区开发和做合成输入离线测试。

**整项目标未完成。** 当前完成了原厂路径的新定界、IMS 状态/承载观察模块、VoLTE/VoNR
配置编码和原生 DLCI58 所有权接入候选；短信接收候选也已合并。没有把引擎启用、承载
通知、NR 驻网、接口出现或编译通过说成 IMS 注册/短信/通话可用。

## 原厂和官方依据

本轮继续使用本机 Android 的 `libmtk-ril.so`（SHA256 `7349eb16…`）及之前保存的完整
原机 mux 表（SHA256 `c0b10496…`）。额外下载仅为 ETSI 官方 TS 27.007 V18.6.0，
通过本机7890代理保存到 `reference/3gpp-ts-27.007/`，来源和完整哈希见其 README。
没有下载他人的固件、运行原厂 IMS/RCS 二进制或修改参考仓库。

新增证据改变了后续实现方向：

| 证据 | 实现含义 |
| --- | --- |
| 原厂 IMS 配置/启用 handler 注册逻辑通道3，路径数组为 pttycmd3，mux DLCI5 | 配置/注册查询继续使用原厂 SMS/IMS 控制口，不移到普通数据口 |
| `RmcDcImsDataChannel2ReqHandler` 注册逻辑通道9（`0x352d04`）；路径数组第9项为 pttycmd10；mux 映射 DLCI58 | IMS 承载通知/确认有独立控制路径。旧 MUX 未持有58，不能把5当成所有 IMS 控制的替代品 |
| 原厂 handler 注册完成时发送 `EIMSPDN="onoff",1`；通知包括 init、notify、reject；确认用 `EIMSPDN="confirm",aid,result` | 后续必须实现真实通知/确认协议。当前只做被动接收，未打开该通知开关或自动确认；不把确认字段0说成公网收发或 AP 路由就绪的证明 |
| `EIMS:1`/`EIMS:0` 分别是启用/禁用开始；`EIMCFLAG:1`/`:0` 是完成 | 引擎启用完成不等于 IMS 注册完成 |
| TS 27.007 §8.71：`CIREG: n,registered[,hex-capabilities]`；URC 为 `CIREGU: registered[,hex-capabilities]` | 两种头不能混用。voice/text/SMS/video 的位分别为1/2/4/8；缺少能力字段时不猜可用服务 |
| 原厂 `triggerImsCfgCommand` 在 feature version≥2 时把 VoNR 编进首字段bit1；ViNR编进第二字段bit1 | VoLTE+VoNR首字段是3，不是只开一个布尔VoLTE。原厂还要求VoNR依赖VoLTE、ViNR依赖VoNR和ViLTE；尚未确认当前固件的实际 feature version，不盲发3 |
| 原厂 `handleSendSms`（`0x3b2860`）仍构造 `CMGS=length,"pdu"` | 不应凭空发明一套 IMS 短信发送 AT 命令；现有一次提交/不盲重发逻辑应保留。承载选择仍需注册/策略支持，尚无本轮业务验证 |

此前 `EIMS=0` 被拒绝的原因仍未确定；DLCI58 的漏项是另一个真实实现缺口，不能不经
验证就声称它解释了该拒绝。`C5GUSMS=0,0` 的 n=0 是“不改变通知设置”，不是把通知
模式设置或读回为0；前轮文档已作此语义修正。

## 本轮代码

### 协议和状态

- `scripts/pecm30-ims-protocol.h`：严格区分查询/URC，支持原厂字符串形式的十六进制能力；
  检查整数溢出、非法头、引号、附加行/字段。解析失败不部分更新调用者状态。
  同时解析 IMS PDN 的 init、notify 和 reject，保留 AID、动作、类型、接口和原始拒绝码。
- `scripts/mm-ims-pecm30.c` / `.h`：原生 MM 内的观察模块，不是额外进程/服务。
  监听原有五口及58，分别保存引擎状态、注册已知性、服务能力和 modem 通知的承载信息。
  `modem-bearers` 不代表已建立的 Linux IP bearer 或外网可用。
- 禁用/去注册、IMS PDN init/down 会作废旧的注册可用性；观察表有界，不伪造确认。
  显式只读 refresh 只允许在原厂口5执行一次 `CIREG?`，不由 setup 自动调用；无定时器、
  启用、PDP、短信或拨号操作。该查询在本轮没有对手机调用。
- 异步 query 绑定观察对象 generation/revision；查询期间收到较新的通知时，旧查询不能
  覆盖通知。dispose/重建也不能被旧回调复活；忙状态、超时、畸形响应均不触发自动重试。
- `pecm30_ims_config_command()` 只是配置编码器：保留 LTE/NR 两位、检查版本/依赖，
  不发送命令、不从当前5gnr驻网或硬件能力反推VoNR已经可用。

### 原生通道接入

`scripts/build-pecm30-ims-core.py` 基于实际部署的 recovery-budget 源码生成候选：

- MM grab/probe 允许58，使用无 generic init 的原生口处理，并正常打开/关闭读 lease。
- 候选 MUX 持有第八个口58；候选 udev 将它归入同一 PECM30 ModemManager 所有者。
- setup/dispose 接入 IMS 模块，receiver 也监听58，确认仍按每条消息的实际承载选命令。
- 保留原 `mm-radio`、进程级恢复预算、持久 EREG 租约、普通 bearer 和 SMS sender 源码。
- 不修改全局/已部署的 MUX、规则、模块、封存 release 或冷启动 observer，不偷换旧验证器的
  七口身份。**这是未部署候选，不能直接冒充已通过原整包交接的新发布包。**

最新候选为 `out/pecm30-ims-core-20261210/candidate-v2/`，ARM64 插件 SHA256：
`912f761f31c79dd6e8dc6e148ce5d37931f9fc2b07edda21d884f216b6a6dff2`。

重新生成需使用新的输出目录，随后通过候选目录内 build script 编译，设置 `OUTPUT`、
`MM_SOURCE=$PWD/reference/ModemManager-1.24.2`、`MM_HEADERS=$PWD/out/pecm30-modemmanager/sysroot`。
没有在手机上加载这个插件或部署新的58口。

## 验证和设备状态

- `scripts/test-pecm30-ims-core.py`：3项 Python 检查通过；实际 C 状态/异步回调在
  ASan/UBSan 下9项通过，包括六口、查询/通知区别、VoLTE/VoNR编码、引擎≠注册、PDN、
  查询竞态、对象替换、非法响应/忙状态/清理、观察表边界。初次编译的括号告警及修正后结果均保留。
- 合并候选的14项 C receiver场景通过，五个原口及新增58均实际进入合成输入回调；
  原五口候选的回归也通过。最新合并候选另通过原 telephony 9项 Python 检查，
  含7项普通接收和23个 SMS/voice/URC 生命周期场景；完整插件 ARM64 `-Werror` 编译通过。
  没有以合成 PDU、合成注册或离线回调当作真实短信、通话、联网测试。
- 被动首末快照均确认同一 boot、MM26852/MUX2877，active/success、NRestarts0，radio-ready正常；
  NR驻网、bearer/呼叫为空、DPMAIF未加载、MD exception0。运行的仍是原 `8a28a6d9…`
  插件和七口MUX，手机连接与软件未被本轮候选改变。

证据保存在 `artifacts/pecm30-ims-implementation-20261210/`，目录700/文件600；
包含 IDA 原文、首末被动快照、官方文档下载、测试/编译日志、候选与源码归档和 SHA256SUMS。
不在 `/tmp` 保存长期材料。

## 仍需补全的完整链路

| 要求 | 当前实现/证据 | 未完成部分 |
| --- | --- | --- |
| IMS 初始化及运营商策略 | 原厂配置、版本及独立控制路径已定位，有编码器 | 安全启停控制器、前置配置/版本的真实读回及 EIMS0 拒绝定界 |
| IMS 注册与状态 | 原生观察/只读刷新和竞态处理已实现候选 | 实际配置应用、注册和恢复，当前禁止触发新 IMS 联网测试 |
| IMS PDN/P-CSCF/路由 | 原厂通知/确认路径已定位、通知解析已实现 | APN表/PCO/P-CSCF、AID确认时序、网络配置及清理的完整驱动协作 |
| IMS 短信 | RX与承载专属ACK候选已实现，原厂TX公共CMGS路径已定位 | 部署集成、注册后的承载选择/错误处理；本阶段不做短信测试 |
| VoLTE/VoNR 呼叫控制 | 原MM Voice接口保留、两代制式配置位已定位 | IMS专属呼叫状态/控制、音频协作和失败回退，不能以generic Voice接口代替 |
| 通话音频 | 主线AFE有PCM DAI；当前PECM30声卡只有ADDA/CH34两个codec后端，UCM只有HiFi | MD语音PCM后端、DAPM/codec路由和按真实呼叫事件的音频生命周期；媒体播放正常不代表通话音频已通 |
| 其它IMS功能及发布 | 没有伪造能力、扩大接口可用性或改旧封存身份 | 补充业务策略、整包部署/升级回退与验证；VoWiFi等也未声称已实现 |

下一阶段继续本地对照原厂承载确认/P-CSCF及 MD 语音 PCM 路径，不能把范围收缩成
“只做状态显示”就标记目标完成；仍遵守不触发短信、通话或联网测试的边界。
