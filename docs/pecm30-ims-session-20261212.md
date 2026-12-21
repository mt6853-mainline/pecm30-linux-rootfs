# PECM30 IMS：停用冲突与重注册通知（2026-12-12）

后续候选见[短信接收与关停后的诊断请求](pecm30-ims-delivery-20261212.md)。本文 `release-v7` 为历史对照，未部署。

本轮修正的是**停用误报成功**，没有证明 v24 在启动时为何未注册。未连接或操作手机、访问目标 NV/COW、刷写、重启、发送实体 AT 或做短信、通话、联网测试。五块原始 NV 仍必须只读，不合并 COW。最近实机依据仍是 [#303/v24 的归档现场](pecm30-ims-v24-cold-20261211.md)。

## 停用误报复现与修正

旧控制器在 `EIMCFLAG: 0`、未注册读回及报告模式恢复后，等待 58 口退订。此时收到 `CIREGU: 1,5`，其后即使又收到 `CIREGU: 0`、重复 off 和退订 OK，也不能把这段矛盾的证据认作同一稳定的关闭事务。另一条路径是：在未注册验证查询在途时收到 `CIREGU: 0`，但查询本身返回已注册。旧代码只检查较新的缓存值，漏掉查询本身的矛盾。

使用相同 C 夹具、各候选自己的生成源和语音桥，单独选择 `registration-revokes-shutdown` 中退订已发出的分支。新旧运行都使用内存租约和模拟端口，不涉及手机真实记录。`artifacts/pecm30-ims-session-20261212/{before,after}-unsubscribe.log` 记录回调终态：

| 候选 | Stop 成功 | 配置意图保留 | 通知意图保留 |
| --- | --- | --- | --- |
| 旧 `pecm30-speech-rate-20261212/mm-v1` | 是（错误） | 否 | 否 |
| 新 `pecm30-ims-session-20261212/mm-v1` | 否 | 是 | 是 |

`mm-ims-control-pecm30.c` 在收到关闭完成证据后若再次注册，或停用窗口内收到启用通知，撤销 off 证明并锁定 `shutdown-contradicted`。后续未注册通知或重复 off 不解除冲突。关闭配置尚未收到 off 证据时，原会话暂时仍注册不构成此矛盾。没有发过启用配置的取消路径也不接管外部注册。

5 口有在途命令时，冻结承载应答，等原命令终态或原超时；58 口退订或退订前应答在途时，`mm-ims-bearer-pecm30.c` 在终态核验后、删除通知意图或发送下一条之前中止。未注册及恢复报告模式两次读回均要求响应本身也未注册。控制器保留故障意图，不盲重试、不启动自动恢复。若矛盾发生在某侧已经完成独立提交之后，不伪造该侧意图。

## 原机注册诊断

原机 RIL `7349eb16…` 的 `RmcImsControlUrcHandler::onHandleUrc`（`0x3c676c`）分发 `+EREGRT` 至 `handleEregrtInfo`（`0x3c8798`），按顺序取四个整数。新增 `registration-reports.EREGRT` 的 `rereg-flag`、`rereg-remain-time`、`resub-flag`、`resub-remain-time`，保留端口和顺序。未推断时间单位，不设置主机定时器、不更改 90 秒注册窗口、不把通知用作注册或引擎关闭证明。v24 这份日志没有该通知，不能据此断言当时存在退避。

原厂 `CIREGU` 的扩展字段由 `0x3c6e04` 以十六进制读入；`0x3cb53c` 的查询响应路径解析模式和状态，再设置固定值 1，不能把该常量当成实测能力。仍以实际报告的服务位判定。对照同机 Android CCCI 记录，`EIMSESS` 涉及紧急业务支持报告（`0x3cc75c`），`EDATASIM` 是首选数据调制解调器设置（`0x3480b0`），不能据它们出现就推断是缺失的普通 IMS 注册开关。未加入这些命令。

## 构建与验证

冷包根为 `out/pecm30-speech-cold-20261212/`。`release-v7` 仅接受被动 v12，维持 `speech_port=0`、`enabled=false`、`approved=false`。v13 为独立的 48 kHz 冷空闲握手开发版，实际封包入口拒收。旧 v6 仍可独立验包。两份新包均 `deployment_eligible=false`，未更换 #304 双镜像。

| 产物 | SHA256 |
| --- | --- |
| ARM64 插件 | `a183e014ae569a3c7367fb14ed1eef01df409c8f7be793f0dc9ce6663f735d83` |
| `payload-v12` 150 项 | `a3873fa441bd6c88c1123a84c615422f8febb4d1a09bc33df59f70a143bd5348` |
| `payload-v13` 151 项 | `4a9c4828d01128bb5e8d1bcd36e380eaaffbba232c6bc044063da58291d73999` |
| `release-v7` | `4f08bd49a8f5ee29b0138d3b9d7999f458a3d61036a1ac7f72c9f97022372507` |

`artifacts/pecm30-ims-session-20261212/verification.json` 记录 96 项候选源哈希复核、AArch64 ELF 无未解析 PECM30 符号、原机 IDA 依据、13 套 95 项离线用例，含私有 D-Bus 36 组。覆盖六个停用边界、相反读回、重复通知、六口定时报告、授权锁、承载排队及退订。文件事务仅重跑 12 项常规用例，维护 11 项，未重复计入更早包的逐点崩溃恢复结果。

实际 IMS 初始化与注册、NR 短信、VoLTE/VoNR 仍未证明。需要新维护授权才可复核源机和开展两阶段维护；不热换旧故障会话，不重用历史授权。
