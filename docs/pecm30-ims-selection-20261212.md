# PECM30 IMS：区分选型、激活和拒绝，绑定原命令口（2026-12-12）

下一版 `release-v11` 增加[共享 DLCI5 的提交保护](pecm30-ims-dlci5-20261212.md)。本文的 `release-v10` 为历史对照。

**仅本地修复、离线验证。没有新实机证据。** #303/v24 的旧日志只见 `EIMSPDN: "init"`，未见 `notify`、`reject` 或 IMS 注册成功。它没有本候选的具名 IMS APN 准备逻辑。不能据此断定运营商拒绝、APN 缺失、已经激活或从未尝试激活。未发实体 AT，未重启、热换、修改租约或 USB 角色；未做短信、通话、音频或联网测试。

## 原机固件证据

仅使用目标机的 MD ROM，SHA256 `b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`。下列 JSON 位于 `artifacts/pecm30-ims-selection-20261212/`。地址为 nanoMIPS 指令地址。

- `md-failure.json`、`md-activation.json`：IMSM 先请求 profile (`0xaa1b`)。IND 路径 `0x90ba0904 → 0x90b9fe3a` 依据类型、名称和标志选择更优条目，写入有效位和优先级。CNF `0x90ba0914` 再检查完成状态、上下文、有效位及优先级小于 100，满足条件才转 `0x90ba345a` 请求激活 (`0xaa1e`)。非紧急失败路径可转 `0x90ba3046` 发内部 `0xc1aa`，不能直接当作 AT 拒绝码 31。
- `md-activation.json` 从 `0x90ba0bdc` 连续解码；`md-calls.json` 在检查的 IMSM 范围内只见 `0x90ba0e16` 直接调用拒绝上报函数 `0x90ba3830`。激活失败时部分内部值有映射，例如 `0x81 → 29`、`0x85 → 33`。不将其他内部错误编造成 AT 事件，也不依据缺少通知自动重试。
- `md-imsm-reports.json`、`md-activation-dispatch-full.json`、`md-activation-consumer.json`：`0x90ba393a` 与 `0x90ba3a34` 分别产生 `0x42ed` 和 `0x42ec`，由 `0x902f2a7a` 消费。日志字面量明确为 DMF 的 IMS PDN APN/原因事件；`md-dmf-branches.json` 和 `md-dmf-fail.json` 表明事件 `0x24` 的处理器 `0x9030088c` 保存原因。没有证明它就是上层能看到的 `+EDMFAPP: 2,801,...`。旧日志两条此类记录均不解释成拒绝。对保存字段后续读取的全范围扫描未获得结果，不作推断。
- `md-apninfo.json`、`md-selection-strings.json`：`0x900b78ae` 是 AP URC 格式化函数。具名 `EAPNSET`、两种 `EAPNACT`、`EPDN` 和 `ERROR` 属于 `+EAPNINFO:`。`+EAPNSET:` 参数错误是另一种响应，仍拒绝。`md-selection-args.json` 的 `0x900b4bbe` 支持省略 SIM 编号，与原机 RIL 的具名设置一致。没有新增设置命令、清表、普通移动数据或诊断开关。

## 修复与状态读取

1. 旧版在 DLCI1 同名对象被替换后仍向新对象发第二步；在解锁后到回执消费期间换口也会返回旧绑定。现在四步使用同一强引用，每次发出、回调及消费回执重新核对对象与 owner 代次。未证明命令终结时保留 busy 和意图；已经证明解锁但回执失效时只拒交回执，不重造意图。IMS 和默认 profile 共用此逻辑。
2. 旧控制器在配置应答前更换 DLCI5 后仍发第 10 条命令。现在启动/恢复同时绑定 DLCI5、58，承载订阅与恢复另绑定 DLCI58；对象变化不续发、不用旧结果清除未决记录。旧版四项复现见 `pre-*.log`。
3. 六口 `1/2/5/45/44/58` 只匹配有固件依据的 `+EAPNINFO:` 形状，分离异步通知与命令终结。主 `gsmtty1` 不再重复安装通用丢弃处理器；保留 `ttyCCCI0` 兼容路径。`GetStatus.selection-reports` 按事件类别只保留最后序号、端口、是否晚于最近一次受理 Start，拒绝另有原因。`start-sequence`、`start-baseline` 与 `revision` 独立于注册版本。`since-start` 只代表时间先后，并非因果或事务归属。`pdn-init` 前的记录作为历史保留，需比较各自序号。
4. `apn-ims-pair` 仅表示前两个引号字段均为 `ims`，不是 MD 选定或入表的证明；真实完整 `EAPNSET` 通知尚无采样。`apn-act-0/1`、`apn-epdn` 不能代替 `ims-up/down`。`ims-reject` 与 `emergency-reject` 分开。新增字段不保存原始文本、APN、地址，不改变注册结果或触发任何命令。

## 构建和验证

- `out/pecm30-ims-selection-20261212/mm-v1`：ARM64 插件 `43856122a53ab996485aec26db32e8cab6252a472f7a7708c8fe9afd9f3523bd`，清单 `80b48cdeb7d63f8f6bcc58b93b8949f34cf401a46d78d78ab7faf701cf546973`。96 项逐项核对，仅六个预期源文件变化，无未解析的 PECM30 动态符号。
- `out/pecm30-speech-cold-20261212/release-v10`：`66ba57e596719c50642fb67aa7ffa3337fa9eda4dd7f0427f283660ed1f231e4`，仅接受被动 `payload-v18`（150 项）。开发 `payload-v19`（151 项）单独校验通过，外层拒收。两个包均无部署资格，未批准维护。这里做的是 SHA256 固定值和内容核验，不是数字签名。
- `artifacts/pecm30-ims-selection-20261212/verification.json`：14 套 97 个顶层测试，含子套件 39 组私有 D-Bus 回放、两种 profile 四个边界换口、注册与退订换口、六口分流、脱敏和历史隔离。文件事务只重跑 12 个常规用例，没有沿用旧全量逐点退出结果。
- `backups/pecm30-nv-current-20261211T123730Z/` 的 SHA256SUMS 8 项再次全部通过。它是五分区现状备份，不能证明实验前状态或当前手机内容。本轮未接触原块设备和活动 COW，仍要求原 NV 五分区全部只读。

下一步在本地核对短信收发与 IMS 控制共享 DLCI5 的命令边界，以及语音运行中切路。真实 IMS 注册、NR 短信与 VoLTE/VoNR 仍未验收。
