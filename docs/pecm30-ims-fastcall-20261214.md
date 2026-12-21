# PECM30 IMS：主叫进度早于号码（2026-12-14）

接 [上一版冷部署](pecm30-ims-probelive-20261214.md)。本次针对 `077cdcd4` 的 MM 语音列表合并，不改变基带命令、IMS 注册、短信或音频策略。

## 问题与修复

普通 CLCC 可以不含 IMS 呼叫。若 ECPI 130 还不能给本机 `DIALING` 对象分配编号，2、6 或 131 已在列表合并前抵达，匿名补充项就会变成振铃、接通或保持。MM 的 `match_single_call_info` 此时无法按编号、号码或方向加状态匹配，`report_all_calls_foreach` 将原对象标为已结束，剩下的未知主叫不会重建。这会丢掉随后由明确号码接管的机会。模拟复现不代表运营商实网已经观察到此故障。

`scripts/mm-ims-voice-pecm30.inc` 只对父类列表之后的 ECPI 补充项统计未被存活对象占用的主叫编号。若本地仍有未编号、无明确 CLCC 号码匹配的拨号对象，且有未归属主叫补充项，就丢弃本次临时列表并返回 `G_IO_ERROR_BUSY`，而不是向 MM 发布会误终止呼叫的列表。保持原来的同状态、反方向冲突保护。后续事件仍须按唯一精确号码绑定，不新增号码缓存、拨号或音频操作。已有两次重读用尽后不继续轮询；真实释放、同编号 CLCC 接管、换代、其他已有归属的呼叫不被这个条件拦住。

## 验证边界

- `scripts/test-pecm30-ims-voice.py` 提取 MM 1.24.2 实际匹配和完整列表逐项处理函数。旧逻辑在 `ring`、`active`、`held`、`late` 四个场景错误接受列表。第一版修复过度拦截了另一个编号下有明确号码的 CLCC；增加 `other` 对照修正，`retry` 覆盖重读耗尽与随后恢复。主机 ASan/UBSan 32 项外层、56 个 C 场景和手机 bwrap 隔离 56 个场景均通过。真实基带、系统总线、声卡和 TUN 不可见。
- `test-pecm30-ims-incall.py`、`test-pecm30-mm-speech.py`、`test-pecm30-speech-lifecycle.py`、`test-pecm30-speech-backend.py` 均通过。无音频播放，没有真实通话。
- `python3 -IB scripts/build-pecm30-ims-fastcall.py --verify-only` 核对 29 个文件及 98 个编译输入，唯一变化为语音适配器。手机私有 tmpfs 模型三处中断恢复，最终还原 74/74 个原始模拟文件。`bash scripts/test-pecm30-ims-stack.sh --fastcall` 首次因虚拟机仍锁定旧插件哈希退出；为新候选单独固定哈希后，ARM64 无网卡 QEMU 注册读回回归通过，模拟盘未变。该项只验证插件整栈兼容性，不证明语音业务。
- 测试证据在 `artifacts/pecm30-ims-fastcall-20261214/`。本次没有解决所有缺失结束通知、同向编号快速复用、注册代次切换或真实语音媒体问题；不能由驻网或回放判断 IMS 已注册。

## 实机冷部署

`077cdcd4` → `e7855200`。源 boot `c8ff8bda-573f-4185-9171-2bd08f1985f7` 核对序列号、SSH 密钥、旧发布和回退对象后正常关闭 MM，语音通道已释放。两次确认无附着或活动数据上下文。关停 MUX、MD 和 SCP 后，隔离 boot `ae4a0420-26ff-44a3-9a58-56395e438a57` 确认 MM/MUX 均被屏蔽，关闭 LK 遗留 MD，插件、服务配置和 bundle 交换从 `[0,false]` 到 `[3,true]`。两次交接均核对 RTC 0 → 8192、SCP、WDT 回执。仅临时启动，不刷分区、不改 USB 角色、不合并 COW。

正常 boot `245030a2-5670-4b49-924b-c04bb9364ddc`，内核 #305。约 24 秒时服务仍未启动，约 65 和 135 秒时四项服务均已 active 且零重启。核对 MM 4618/4281、MUX 4353/4134（PID/启动时刻）、MM `c137ecd5`、实际进程映射插件 `e881b2ae` 和 bundle `32d8216e`。5G NR 本网驻留，WLAN 默认，语音 `claimed-idle`，Messaging/Voice/Pecm30.Ims 均可见。无通话、承载、DPMAIF 或 LHIF 请求。五块原始 NV 只读且完整哈希一致。没有发起 IMS 注册、真实短信、拨号、音频或蜂窝联网测试。

`artifacts/pecm30-ims-fastlive-20261214/` 保存启动回执、安装、状态和被动检查；当前配套客户端在 `/var/lib/pecm30-ims-speech-e7855200/`。`out/pecm30-ims-fastlive-20261214/session.sh` 的 `live` 是已退出的源 boot，不能重放关停、安装或复位流程。复核正常启动使用 `normal-id.txt` 和 `masked-id.txt`。
