# PECM30 IMS：原机 VoPS 与启动通知（2026-12-12）

> 后续 [release-v6](pecm30-speech-rate-20261212.md) 保留本页的通知处理和保护。本文的 v9 仅为旧开发配置，不能将其 16 kHz 作为原机普通通话时钟。

## 历史故障判断

同机 RIL 哈希 `7349eb16…` 的 `RmcImsControlUrcHandler::onHandleUrc` 在 `0x3c69fc` 将 `+CIREPI` 交给 `onImsVopsIndication`（`0x3c8110`），后者取第一个整数并更新 VoPS 状态。`queryVopsStatus`（`0x3cbc8c`）和 `isVopsOn`（`0x4021d0`）的查询返回则包含报告模式在前，不能套用到通知。原机 MD 哈希 `b1f6cccc…` 在 `0x91b2f57c`、`0x91b2f59c` 含双整数及单整数的 `+CIREPI` 两种格式。`0x91a8f238`、`0x91a8f244` 确认 `EIRS`、`EIDRS` 是单整数。本轮使用 IDA 对原机副本静态核实，没有执行 Android 服务。

归档 v24 日志：435.490655 秒 `gsmtty5` 查询 `+CIREP: 1,1`，437.152974 秒 `gsmtty2` 通知 `+CIREPI: 1,0`。两者对 VoPS 都是肯定的，不支持把后一个 0 当作网络撤回。496.724311 秒 `+CGEV: NW DETACH` 后，498.035134 秒 `+CGATT: 1`，约 1.31 秒后已有附着观察。不能据此断言 IMS 注册成功或解释整个超时。未拦截共享 `CGEV`，避免影响现有数据处理。

## 实现与边界

旧观察器在六口均漏收 `CIREPI`，新增测试先复现正则拒绝。现严格接受一或两个布尔整数，只采用首字段更新 VoPS。后字段不解释成非 3GPP 能力，撤销此前的非 3GPP 快照。`vops-last-indication` 和 `vops-indication-revision` 独立于注册和能力位，通知不制造前置查询成功。发生在 CIREP 查询在途期间的新通知优先；之后发起的新查询仍可更新读回。

从本次语音 Start 发出 CIREP 查询，到发出启用配置前，收到 VoPS 撤回则锁定本次取消，不因稍后的正值自动重启。等待已发命令终态、APN 回执或订阅完成，沿用原停机顺序恢复报告、退订并处理租约。非语音的 SMS-only 不受该门禁影响，已经发出启用配置的会话不因一个 VoPS 变化自动断开。`EIRS/EIDRS` 只进入 `registration-reports` 的整数、端口和顺序字段，不触发 AT、授予注册或证明 engine-off。具体整数业务语义仍未核实。

## 候选与证据

`out/pecm30-ims-indications-20261212/mm-v2/` 是 ARM64 最终开发插件，`mm-v1` 为仅含 VoPS 的中间件。核验 96 项候选源、ELF 架构和未解析 PECM30 符号，相较上一版本只有 `mm-ims-pecm30.c`、`mm-ims-control-pecm30.c`、`pecm30-ims-protocol.h` 有变化。

| 产物 | SHA256 |
| --- | --- |
| ARM64 插件 | `c39c8535e1d7bcd8fd59d46f494a11fcc995eb0efffff1a07ad89d22575b989a` |
| `payload-v8` 被动 | `2f8c32a910d257e6c410eb826e4144bc5f4ef37320631cdab9247841b0d082cb` |
| `payload-v9` 空闲握手开发版 | `72c5b4b05ebcb308afcfa066c2bb4212d37ebf8e0c035e657cceda42bdfea061` |
| `release-v5` 只接受被动 v8 | `3eb448f3a363dfa3ae6a22fbdb38a15f6063eb042254309f078e9cc5ea48bc6c` |

冷包位于 `out/pecm30-speech-cold-20261212/`。`artifacts/pecm30-ims-indications-20261212/verification.json` 记录 11 套 89 项离线用例、IDA 证据哈希和脱敏时序。含 102 组原生回调与 34 组私有 D-Bus 测试，覆盖准备中六个命令阶段、APN 在途撤回、启用后和短信独立性。模拟端口，无实机业务；未将前版逐边界进程退出结果重复计入本版。

本轮未连接手机、改 NV 或 COW、重启、刷写、测试短信/通话/联网。仍需新的维护窗口才可做实机初始化和注册验证。受控范围、旧故障会话保护和五块 NV 只读要求见[两阶段维护](pecm30-speech-terminal-mm-20261212.md)。
