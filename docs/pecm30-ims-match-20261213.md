# PECM30 IMS：阻止补充呼叫列表误绑定（2026-12-13）

接 [注册结果复核](pecm30-ims-finalcheck-20261213.md)。在用系统仍是 #305 `87629d55`。没有启动 IMS 注册，未进行真实短信、通话、播放或联网测试。

## 复现

`reference/ModemManager-1.24.2/src/mm-iface-modem-voice.c` 的 `match_single_call_info` 可在本地对象无编号时仅按方向和状态认领列表项，已有编号相同时也可忽略方向。插件处理 ECPI 时虽然要求号码精确匹配、对象唯一、编号未占用，但列表补充阶段产生的匿名 `DIALING` 仍可绕过该要求。使用实际 MM 匹配函数和合成对象复现错号、无号码、两个同号候选及编号已被来电占用四个错误。不能据此断言实体网络已经发生错配。

## 修改和验证

- `scripts/mm-ims-voice-pecm30.inc` 只检查 CLCC 原列表之后新增的 IMS 项。若补入的编号与存活对象方向冲突，或匿名主叫项会被同状态未编号主叫对象误认领，则释放整份临时列表并返回 `G_IO_ERROR_BUSY`。不返回成功空列表，不更改真实 CLCC 对同编号的优先级，不新增号码存储或 AT 命令。沿用有限重读；后续明确号码能完成原有精确绑定。
- `scripts/test-pecm30-ims-voice.py` 的 31 项外层测试通过。实机 bwrap 隔离、真实 ARM64 回调夹具 46 项及独立 MM 私有总线装载 5 组通过，无基带、声卡、TUN 或系统总线访问。`scripts/test-pecm30-ims-stack.sh --match` 模拟 LTE、NR、VoPS 撤回三组通过，虚拟盘不变。各组仅验证合成状态或装载，不能证明真实业务。
- `scripts/build-pecm30-ims-match.py --verify-only` 校验 `out/pecm30-ims-match-20261213/stage-v1`。插件 `d42efbcd2717552301bfdc6c57578a0421fe67ed33bf0d3236f06b17efc61dbb`，delta `dda778bd9b20285621c95985d50322e851b4f3a336247120ac4b16f7458329bc`。相对 `87629d55` 的编译输入只有语音适配器改变，包内客户端包含上一轮注册复核修复。

## 实机边界

手机 `/var/lib/pecm30-ims-speech-dda778bd` 仅预存。原发行版、两代计划和备份、74 项安装文件、五块 NV 只读及完整哈希、插件和 bundle 两份回退件均通过核验，当前活动 boot 被安装器拒绝。未执行回退、切换服务或重启。现场 boot `8c8385a5-f9e0-4100-a64f-f2cf6940f3e1`，语音 `claimed-idle`、无 bearer、无通话、IMS 被动。证据在 `artifacts/pecm30-ims-match-20261213/`。

后续冷安装前须验证当前 MM 正常 `PrepareShutdown`、内核 `retired` 和原语音意图正常移除，不能复用上一轮未应答的 `channel-intent` 归档路径。射频关闭、MD 掉电与 SCP 复位后，才可按隔离流程交换插件和 bundle 两项，检查 `[2,true]` 及真实发布回执。使用新包内的客户端，不重放旧 boot 的尝试。
