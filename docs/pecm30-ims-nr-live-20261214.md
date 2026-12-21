# PECM30：实机 NR IMS 注册成功（2026-12-14）

以 [前缀确认同步入口](pecm30-ims-prefix-sync-20261214.md) 配合 [在用发布](pecm30-ims-setlive-20261214.md)，只发起一次专用注册。手机保持运行。此前的 `未注册` 是启用前状态，不是本次结果。**已验证 NR 上 IMS 注册及短信、语音两项服务位，未验证业务实际送达、接通或媒体。**

## 证据链

证据目录 `artifacts/pecm30-ims-nr-live-20261214/`。使用固定 USB 序列号、SSH 主机密钥及内核启动串号确认目标，复核 29 项正式文件和独立目录五项文件。#305 正常 boot `ec17b3da-190d-4d70-b298-7e429d4def15`，MM 4396/4362、MUX 4154/4221。正式 `a7585fc8`、插件 `9bc93bb4`、独立客户端 `6b0aa09b`、助手 `0dacbd5b`、驱动 `a04797e3`。本次没有安装 [0da2a1c4 候选](pecm30-ims-vops-final-20261214.md)。

| 环节 | 实机证据 |
| --- | --- |
| 前置 | `pre.log`、`timeline.jsonl`：MM 本网 5G NR，VoPS 支持，初始未注册，LHIF 请求 0，未启动助手。 |
| 激活 | 依次检查传输、刷新、供应、配置，唯一 `Start` 使用 `volte-vonr-sms`。LHIF 映射 1 次成功，接口 100，代次 1，私有网络命名空间，承载确认 3 项，无积压。 |
| 前缀 | 时间线先见接口，后见一次 `prefix-derived` 并得到完整确认，随后 `registered=true`。两次 96 字节和后续 60 字节是计数差；不凭长度推断报文类型，也不把 `rx_dropped` 视为前缀未交付。不能据此单独确定旧 #304 失败原因。 |
| 注册 | `registration.log`、`reports.json`、`access.json`：从 `start` 到客户端 `registered` 回执 **5870 ms**，包括复核。未用延迟查询。`EIREG` 八项，状态 1、类型 0、注销原因 0、RAT 5、扩展 2，插件返回 `reported-access-hint=nr`，与 MM `32768` 一致。`ESIPREGINFO` 两个整数字段为 0、200。不是仅凭驻网或请求配置判为成功。 |
| 能力 | `capabilities=5`、`requested-services=5`、`active-services=5`，语音 1、短信 4；`sms-over-ip=true`，`voice-available=true`、`sms-available=true`。Messaging、Voice、Pecm30.Ims 均可见。顶层 `engine=0` 是 `IMS_ENGINE_UNKNOWN`，不是 `IMS_ENGINE_DISABLED`；未取得单独引擎通知，不能以此否定注册或证明已关停。 |
| 保持 | 180 秒观察从注册前开始，按变化记录。另见 `stable.json`、`recheck.json`、`status.json`：回执后第 230、382、449 秒复核均为同一注册、相同接口和前缀，`revision=12`。`EREGRT` 是上报值，不据此推断时间单位或续注册成功。 |

## 只读复核

在工作区主机上运行 `bash scripts/pecm30-ims-registered-check.sh`。无参数，不启动助手、不重放 `Start` 或四项检查，不发送 AT。要有目标 USB 及原 WLAN SSH。只支持指定发布和独立客户端。脚本对比本 boot 完整回执、MM 与 MUX 身份、注册代次、接入制式、助手、设备租约、接口、前缀、空闲语音和路由，并在两次采样间校验原始 NV。失败表示无法证明这一稳定状态，不等同于网络拒绝；通话中、制式变化、服务位撤回或本 boot 未注册也会拒绝。不得删除回执、热换 MM 或强拆 DMA 后重试。

`python3 -IB scripts/test-pecm30-ims-registered-check.py -v` 8 项通过，准入 39、前缀同步 11、时间线 6 项通过。`shellcheck -x` 通过，带注册参数的调用在连接前拒绝。脚本支持交叉核对单一 LTE 或 NR，LTE 这里只做合成测试。

## 边界

普通承载 0、WLAN 默认、蜂窝自动连接未启用、通话列表空、语音后端 `claimed-idle`。私有驱动 AP TX 为 0；这不是运营商计费统计，不代表基带 IMS 信令零流量。五块原始 NV 均只读且完整哈希与基线一致，`fs_write_inplace=0`，无 COW 合并。无短信、拨号、音频或普通联网测试，未改 USB 角色或重启。首次注册不是重启后自启，也没有强制切到 LTE。后续先观察自然续注册；LTE 单独注册应使用独立的干净窗口。
