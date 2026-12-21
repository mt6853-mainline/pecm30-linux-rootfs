# PECM30 IMS 注册前置诊断（2026-12-11）

> 后续已有默认被动的原生配置/注册/停用控制器，以及 v17 授权 D-Bus/操作锁、预停用和受限恢复候选，
> 仍未部署、未实机启用，见[控制器续作](pecm30-ims-control-20261211.md)和
> [原生接口续作](pecm30-ims-dbus-20261211.md)及[恢复续作](pecm30-ims-recovery-20261211.md)。本页为前置诊断阶段记录。

## 当前结论和授权

用户最新明确允许继续 IMS 专用注册诊断，接受其可能产生少量、目前不能严格按字节限额的
蜂窝流量；仍不启用普通移动数据，不追加外发短信、拨号或业务联网测试。此项具体授权
更新了前轮“仅本地实现”的边界，但不是对普通数据、短信或通话测试的授权。

**IMS 尚未注册，NR 短信未修复，完整 IMS 目标仍未完成。** 本轮先完成只读前置查询及
原厂全零停用配置对照，没有发送启用配置、`EIMS=1`、PDP 激活或订阅开关。

实机新增证据：

| 原始结果 | 结论与限制 |
| --- | --- |
| `EMDVER: "IMS over 3gpp","3"` | 确认本次运行固件的 IMS 功能版本为3，不再从 NR 驻网或硬件型号猜版本。原厂版本≥2的 VoNR 配置编码可适用，但尚未应用，也不证明运营商 VoNR 可用 |
| `EMULTIIMS: 2` | 固件报告多 IMS 支持数量2，不证明两个 SIM、两个注册或双卡功能已验收 |
| `CIREP: 1,1` | 按 TS 27.007 §8.64，报告已开启、最近网络 IMSVOPS 指示为正；不等于 IMS 注册或 VoLTE/VoNR 呼叫成功 |
| `CIREG: 0,0,0` | 仍未注册 |
| `ECFGGET:"user_agent","OPPO_PECM30_11_F.15_241011"` | 原机 SIP UA 配置可以读回；本轮未改 UA、运营商配置或 NV |
| `CGACT` 的 CID0–8 全0，`CGDCONT` 仍只有 CID0/cmnet | 没有创建或激活 IMS/普通 PDP；默认路由仍只有 WLAN |
| `C5GUSMS: 0,1` | NAS 短信状态未改善，不能把前置能力查询成功说成 NR 短信恢复 |
| `EIMSRCS=0,0`、`EIMSCFG=0,0,0,0,0,0` 均 `OK` | 原厂停用配置路径可被接受；旧的 `EIMS=0` 错误不代表全部 IMS 命令都不支持 |

全零配置后在原有五个 MM AT 口有界监听15秒，**未观察到 `EIMCFLAG:0`**；后续 CIREG
仍未注册、全部 PDP 仍未激活。因此只记录“停用配置已接受”，不记“引擎停用完成”或
“已解释 EIMS0 拒绝的确切原因”。未绕过这个不确定性继续启用注册。

## 本机原厂依据

继续只分析本机已提取的 `libmtk-ril.so`，SHA256 为
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。

- `RmcOemRequestHandler::requestMdVersion`（`0x2eaa60`）发送 `EMDVER?`，
  `RfxVersionManager::initVersion`（`0x1dd5a4`）将名称/版本对保存为功能表。
  实机版本字段有引号，不能只接收裸整数。
- `RtcImsController::requestImsDisable`（`0x2c3eb8`）构造六个零，发送请求53510；
  结合已有 `requestSetImsCfg` 调用链，停用使用全零 `EIMSCFG`，不是必须先成功调用
  旧试验采用的 `EIMS=0`。这证明存在另一条原厂停用路径，不证明两者所有语义等价。
- `requestSetImsCfg` 的前置逻辑调用 `enableImsRcsStateFeature`（`0x3cbfe4`）；
  无 RCS UA 支持的原厂分支发送 `EIMSRCS=0,0`。本轮只选这个禁用 RCS 分支。
- 原厂将 `EIMS:0/1` 与 `EIMCFLAG:0/1` 分别分发为开始和完成事件，不能把配置 `OK`
  或未注册当作已收到引擎停用完成通知。

没有下载第三方固件、运行 Android 二进制、重启手机/基带、切 RAT、加载数据/音频模块，
也未改分区或 USB 角色。`EIMSRCS=0,0` 和全零 IMS 配置是本轮有意的停用操作；
旧 RCS/IMS 配置没有可靠读回，不声称精确恢复了不可读的旧配置。

## 本地实现

### 原生 MM 前置查询

`scripts/mm-ims-pecm30.c` 新增显式内部 API `pecm30_ims_probe_prerequisites()`：

- 仅由调用方显式执行，setup 不探测、不订阅、不启用。按顺序在原厂 DLCI5 查询
  `EMDVER?`、`EMULTIIMS?`、`CIREP?`，与原 CIREG refresh 互斥，没有其它端口 fallback。
- `scripts/pecm30-ims-protocol.h` 严格解析原机带引号的版本及多 IMS/VOPS字段，拒绝重复、
  缺失、溢出、畸形或追加行，不以缺失版本推断版本0或2。
- 三阶段全部成功才原子发布前置快照。错误、超时、较新 IMS 通知、对象 dispose/重建或
  端口消失都会结束操作，不部分更新或自动重试，不让旧回调复活新对象。
- 前置快照与实际注册能力分离；版本3、multi2、VOPS正均不设置 voice/sms available。
  VOPS 是该次显式查询取得的最近指示，不是对之后网络环境的持续保证。

生成的 v5 候选为 `out/pecm30-ims-core-20261211/candidate-v5/`，ARM64 插件 SHA256：
`c2101adbfdb9b30224d092966b56c047c42cc36168265c825049bb978995f53c`。
**未部署**，保留 v4 的原生58口/通知租约/承载应答和 IMS receiver；普通 bearer、SMS sender、
进程级 radio 恢复预算和 EREG 源码保持原部署基线不变。完整注册启停控制器仍待实现。

### 有界实机诊断入口

`scripts/pecm30-ims-prerequisites.py` 默认只打印计划；执行必须固定 serial、boot、root、
MM 已 masked/停止且 EREG 租约已归还，helper 内容还需匹配审核哈希。
默认模式的十条命令只读；`--off-baseline` 才显式允许两条原厂停用命令，代码没有启用流程。

事务只接受本条完整命令回显之后的终结符；短写、未同步、重复回显/终结符、MD异常或
意外普通数据驱动均停止后续命令。停用完成观察支持分片、独立通道和矛盾事件检测。

`scripts/pecm30-nr-sms-probe.sh` 增加独立、只运行一次的只读/停用阶段：

1. 先归档 MM RAM 短信对象和原始 PDU，不删除 SIM 或既有磁盘档案。
2. 创建独立180秒恢复 timer，按本次 mask 的 inode 识别所有权。
3. 正常停止 MM，只接受新 journal cursor 之后旧 PID 的真实 EREG0 恢复日志；没有抢占活 TTY。
4. worker 上限110秒、TERM 后5秒 KILL，早于恢复 timer；恢复原 MM 和 INFO，再停止 timer。

首次只读阶段十条命令全部真实成功，但汇总器只支持裸版本数字，遇到原机 `"3"` 后退出。
失败原文和源码均保留；MM 正常恢复。修正解析后对已捕获响应离线重算，**没有重复实机查询**。
另保留最早被动采集使用不支持的 mmcli 参数而退出的记录；这次退出发生在部署/停 MM 前。

## 验证和结束状态

- 前置诊断9项 Python、probe6项通过，包含默认无硬件访问、错误 boot、命令库存、回显归属、
  有界超时、畸形/重复上下文、全零停用拒绝和完成通知不能伪造。
- 原生核心4项 Python 通过；真实 C 状态/承载26项、接收14项和实际文件系统租约5项均在
  ASan/UBSan 下通过。首次新测试的断言宏/三元表达式告警已修正，失败日志保留。
- v5 原 telephony9项通过，包括普通接收7项和 SMS/voice/URC23个生命周期场景；
  完整插件 ARM64 `-Wall -Wextra -Werror` 构建通过。离线合成数据不当业务验收。
- 最后仍同 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、#303；MM 因两轮有序诊断
  从26852变为53140、再变为54427/start1134793，MUX一直为2877，自动 NRestarts均0。
  原部署8a28插件未变，新的 EREG5 租约与当前 MM 的 PID/starttime匹配。
- 自动 NR/home/attached、bearer/呼叫空、WLAN唯一路由，无 DPMAIF/ccmni0、MD exception0，
  资源 generation1/released0、源25144/25144平衡、users0/pendingN/error0/awakeN、fault0。
  两只恢复 timer均 inactive；只读阶段保留 failed unit 作为解析失败证据，没有活 worker。

原始记录位于 `artifacts/pecm30-ims-registration-20261211/`，目录700/文件600，包含两轮
设备证据、原厂 IDA 原文、首末快照、实际执行版本及最终源码、测试/构建和 SHA256SUMS。
手机原件保留在 `/var/lib/pecm30-ims-registration-20261211/`；不在 `/tmp` 保存长期材料。

下一步应定位为何全零配置已接受但未观察到引擎完成事件，并补全原生配置/启停、
承载订阅与注册控制器的协作及失败清理。未取得可靠状态前不盲发启用，不把前置就绪当 IMS 成功。
