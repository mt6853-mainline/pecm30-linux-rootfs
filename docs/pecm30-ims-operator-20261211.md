# PECM30 IMS provisioning 与首次原生注册诊断（2026-12-11）

> 后续已完成真正冷 attach：5/58版本查询及58订阅实机通过；最新阻塞为配置接受但无引擎/注册完成。
> 见[实测续作](pecm30-call-cancel-ims-live-20261211.md)。下文 v19/旧 boot 的超时记录保留为历史。

## 当前结论

**IMS 仍未注册。原生只读 provisioning 已实机通过；首次 Start 在 DLCI58 订阅阶段超时，尚未发送 IMS 启用配置。**
本轮按用户许可只做 IMS 专用注册诊断，没有发送短信、拨号、播放声音或启用普通移动数据。
手机未复位、未刷分区、未重建 MUX，也没有改 NV、APN、USB 角色或进行睡眠测试。

当前不能沿用上一轮“config passive、无 IMS 意图”的运行结论：原 MM 仍持有超时事务的两份租约，
配置与承载控制器均为 **faulted**，通知租约 busy=1。它不是已恢复的正常基线。
不要重复 Start、强删记录、绕过正常关闭或声称 Recover 可以接管这个未知完成边界；
现有 Recover 仅允许 quiet v2 租约，不适用于当前状态。正常停用/升级可能因此被门禁拒绝。

| 项目 | 最后一次实机快照 |
| --- | --- |
| 手机 / boot / 内核 | 固定 `PECM30TEST000001`，`cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`，原 #303 |
| 部署包 | 主机 `out/pecm30-ims-operator-20261211/staging-v1/`；手机 `/var/lib/pecm30-ims-operator-20261211/staging-v1/` |
| package SHA256 | `3627c4d1ab2617162e4f7aaa61fb8e2b4ce7a5fcaff2b700fa6faca7e9535a33` |
| bundle SHA256 | `81e99f71154b44e1f5b9015fe020e6bb03ec79af984cd4b29d04120e8917cc23` |
| 插件 / 映射 inode | native-v19 / `114f30b78921418f4456f19a62a229240f864c0dfac9cdd21fe0f1ab48c53921` / 527905 |
| 已接受的部署事务 | `8cc47d37-f7e1-44bf-9447-23f5af2b37a2`；先通过被动验收，之后才进行单次 Start |
| MM / 原 MUX | MM106065/start2394951；MUX2877/start4050 不变，实际8个 GSM fd |
| MD/SCP/TTY 世代 | owner43669、MD44378、SCP44047、logger44259、sensor44329、n_gsm44838；generation1 |
| 健康 / 数据 | MD exception0、IRQ/PM/TX fault0、TX pending0；无ccmni0，默认路由只有WLAN |
| IMS 观察 | 版本3、multi2、VOPS正，CIREG reporting0、未注册；没有 IMS bearer |
| provisioning | 查询接受且异步值已收到，`sms_over_ip=1`；不等于注册或短信能力可用 |

四个正式 radio/MM/MUX 服务均 active、ExecMainStatus0、NRestarts0。
部署软件时只按既有完整包事务显式回退 v18 到33c8/8a28，再安装 v19；未片段覆盖包内文件。
初次新包预检因 tar 保留主机UID1000而拒绝，未改安装文件；修正新目录所有权后重新预检通过，
没有放宽 protected-path 或哈希校验。

## 原厂证据与只读实现

仍只分析本机提取的 `libmtk-ril.so`，SHA256 为
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。

- `requestGetProvisionValue`（`0x3c5fa8`）发送 `AT+EPVSGET="<key>"`，同步结果仅表示命令接受。
  `handleGetProvisionResponse`（`0x2d81f4`）明确等待异步 URC；`handleProvisionValueReceived`
  （`0x3ca154`）将 `+EPVSGET` 的两个字符串交给上层。不能将单独 OK 当作配置已读取。
- provisioning request handler 注册逻辑通道3，对应 pttycmd3/DLCI5；原厂配置表
  （`0x2de530`）将 id14 映射为 `sms_over_ip`。没有猜测键名或端口。
- 原厂 `onCarrierConfigChanged` 顺序为 initProvisionValue、loadProvisionedValue、processDynamicImsSwitch；
  EIMSCFG 还受运营商、资源和 VoNR 策略影响。读到某个布尔值不等于可以覆盖全部策略。
- default IMS APN 取决于 `persist.vendor.radio.ims.default_apn`，不是无条件配置；
  原厂 P-CSCF discovery 仍发送 `EIMSPDIS=<transaction>,<method>,0`。本轮未硬编码 APN/P-CSCF。

`InspectProvisioning` 加在原 MM IMS D-Bus 接口，不引入常驻 AT 服务。需要真实 Device.Control
授权及 DEFAULT 操作锁，只允许固定的 `EPVSGET="sms_over_ip"`，无任意键/AT/NV 写入口。
命令终结与异步值都满足才发布 known；兼容先到 URC，拒绝冲突、畸形布尔值、较新 IMS
状态及旧对象回调。等待值上限10秒，超时后迟到值不补作成功，同一 owner 不重试。
完整异步周期与配置/Refresh 互斥；GetStatus 仍只读缓存。实机已同时读到 accepted=true、
sms-over-ip-known=true、sms-over-ip=true，配置仍为当时的 passive。

## 首次 Start 的确切阻塞点

只调用一次 `Start("sms")`。真实 journal 顺序为：

1. DLCI5 的 EMDVER?、EMULTIIMS?、CIREP?、CIREG? 全部成功，保存原 reporting0。
2. 创建同一事务 `cb77c32b-eccc-4e10-84fe-bb56fa40f701` 的控制/通知意图。
3. 在 DLCI58 发 `AT+EIMSPDN="onoff",1`，5秒未收到应答，控制器冻结为 faulted。

**没有执行后面的 CIREG=2、EIMSRCS、EIMSCFG，也没有请求 PDP 激活。**
这次失败尚不能归因于运营商拒绝、IMS APN、P-CSCF、SIP、VoNR 或 `sms_over_ip=0`。
它证明的是承载控制通道尚未实机打通，而不是 Start 已成功进入注册流程。

只读排查结果：

- 通过 pidfd_getfd 复制原 MM fd，只做 TCGETS/TIOCINQ/TIOCOUTQ/TIOCMGET/GSMIOC_GETCONF_DLCI：
  58口与5口均为 adaption1/MTU512/UIH，输入/输出队列0；未另开 TTY 或改变 termios。
- 临时只读 snapshot 模块依据已部署 n_gsm 的精确源码/构建布局，用 nofault copy 读取状态，
  不发送 AT、MUX 控制帧或电源请求。0/1/3/5/58/59均 state4=OPEN，58无流控阻塞、FIFO0，
  MUX bad_fcs/malformed/io_error/open_error全0。模块已卸载，未纳入启动包。
  这些是非原子诊断快照，不是对任意未来时刻或应用层可用性的证明。
- 一次显式单段 `AT+EMDVER?\r` 对照复用冻结 MM 的58 fd，MM继续独占读取，journal观察3秒仍无
  58口数据；没有重发订阅或更改租约。该一次性诊断默认只输出计划，绑定原 PID/start/boot/plugin/
  租约；不是业务入口或第二个常驻 AT daemon，也不足以排除所有分片/时序问题。
- 再次解析原机 muxd 四套 SIM 通道表，pttycmd10均为58，未发现可据以改到另一口的映射。
  原厂 establish 直接 SABM，并非必然先 PN；不盲改优先级或重建 MUX。
- RIL另有 `ro.vendor.mtk_mipc_support=1` 时通过 MIPC message3/TLV33024发送 AT 的分支。
  目前未证明本机 Android 实际走这个分支，不据此擅自把 IMS 切到 MIPC。
- q6 unowned IMS 计数最后为2帧/16字节、last channel59；没有据此证明收到了本次58口响应。

## 验证和下一步

64项原生 C、25项 private-D-Bus、双方各9项租约、真实文件系统/进程退出联测、14项接收、
18项包、11项shutdown、原telephony9项以及ARM64 Werror通过。新增诊断工具4项离线边界测试通过；
只读 kernel snapshot 也已实际加载、读取、卸载。此前新 D-Bus 测试失败是 fixture 的 done 标志
复用未清零，已修正并重跑通过，不把失败日志删除。内核构建命令首次拼写错误也保留，正确命令已通过。

下一步先查清58口应用层响应与原厂初始化/传输选择，并在任何订阅写入前加入可验证的通道
就绪检查；再为本次未知完成边界制定有真实同步/停用证据的受控恢复，不能删 busy 位冒充完成。
之后才有条件继续专用注册、IMS短信提交/呼叫控制和 MD speech/UCM。完整 IMS 目标保持未完成。

私有原始记录、IDA派生证据、构建/回归、部署、租约及最终状态保存在
`artifacts/pecm30-ims-operator-20261211/`（目录700、文件600）；长期材料未放 `/tmp`，旧封存材料未覆盖。
