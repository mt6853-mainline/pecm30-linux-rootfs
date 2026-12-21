# PECM30 固定参数池与显式语音准备链（2026-12-11）

## 当前状态

**已把固定来源参数池与 GIO 传输层组合成显式 prepare 候选：实际 Alive 帧校验、SHM/USIP 初始化、单次 Alive 回复、managed CLAIM、完整参数复制和128字节 info 编码。**
仅本地验证及 ARM64 编译，未部署、未在手机执行；承接[端口传输及权限缺口](pecm30-speech-transport-20261211.md)。
prepared 仅表示该次初始化/复制具有读回证据，**不是 MD 已接受参数、IMS 注册、通话或 audio-ready**。
本轮没有实现/注册完整 ON/OFF/ALSA/UCM backend，没有正常 channel/resource owner 释放，完整目标未完成。

手机只接受固定 serial 核验后的只读 WLAN SSH 查询。没有手机端口 open/ioctl、AT、握手、模块加载、软件部署、服务重启、复位或 USB 角色操作。
没有短信、拨号、声音播放、IMS 连接或普通数据测试；未修改 capabilities、节点权限、Polkit 或旧冷包/pin。

## 从源包到可信运行时数据

新增 `build-pecm30-speech-parameter-catalog.py`，必须由调用者明确提供源 `package.json` SHA256，不能从同目录自报的 checksum 推导信任。
本轮只接受既有 vendor-default 包，外部固定 SHA：
`4ef8beabc0a30527a7b82c61c99d6162ab42d3bff604048656da64fee6055ad3`。

构建器核对全部28条目、56个源文件、每个元数据/blob SHA、四物理 profile/七档索引、scene/counter/NB quality、来源及未校准状态。
安全读取使用目录 fd、NOFOLLOW、普通单链接文件、明确字节上限及读前/后 metadata；失败不生成一个“验证成功”的空池。
输出 GLib key-file catalog 与28份原 blob，不引入新的 JSON 解析库或运行时 Python 服务。
`runtime-pool.json` 是构建记录，**不是 C 运行时自动采信的信任锚**。

本轮运行时池：`out/pecm30-speech-prepare-20261211/runtime-pool-v2/`。
`catalog.ini` SHA256：`9132e134e8065e3243ae4c6b83e4dd24ebac3fd39d43f862d45cf3ad77eaf171`。
将来冷包需要独立固定该值，并以 root 安装；本机由普通用户持有的构建目录不直接冒充手机 root-owned 部署目录。

## C 参数池

新增 `pecm30-speech-parameter-pool.c/.h`，使用调用者已可信解析的目录 fd 与外部 catalog SHA，不接受 D-Bus 传来的目录路径或“ready”标志。
**父路径查找和 trust anchor 必须来自未来的 root 安装策略**；库本身只核对传入目录 fd 及其下固定名称文件，不替代安装策略。

- 目录必须 root-owned、不可组/全局写；复制 fd 并设 CLOEXEC，调用者关闭原 fd 不会改变池身份。
- catalog/所选 blob 采用 openat/NOFOLLOW，检查普通文件、root UID、单链接、权限、长度、metadata 稳定性及 SHA256。
- catalog 固定目标 serial、版本、USIP、四条物理输入/输出、七档、28组结构及文件名；不允许路径逃逸或把 metadata 改成其它设备。
- blob 再验证实际 Gen95 布局、parser counter、output 与 volume，不因“哈希匹配”就忽略错误标签。
- 所选49,152字节复制进不可变 GBytes 缓存；磁盘随后替换不改变已验证字节，也不静默采纳新参数。
- snapshot 只返回缓存信息，始终 runtime-calibrated=false、modem-acceptance-proven=false。

这些是 vendor 默认 XML 参数的身份验证，不是 Android 运行时覆盖、NV 校准、UI 音量/dB映射或声学安全验证。
测试读取所有七档只操作本地文件和内存，没有在手机发送最大音量。

## 一次显式 prepare

新增 `pecm30-speech-prepare.c/.h`；构造只绑定原 transport/context、参数池、物理 profile、volume 与两个显式 deadline，不打开设备。
必须调用 run，且同一对象仅允许一次尝试、同一 transport 仅允许一个准备 owner：

1. 先验证所选 blob；坏参数在任何设备 open 或变更操作前失败。
2. 显式打开原端口，接收并解析真实 AFA0/type26/32字节帧，要求 AA55/3000；不把仅有 kernel ALIVE flag 当已读到帧。
3. INFO 证明原 fd/epoch/gen 下是 fresh/unmanaged、共享状态1、无旧 cursor，才依次初始化 SHM和USIP，得到状态3/19。
4. 只入队一条 `2FA0/0/0`，不发送 ON/OFF；queue success 不作为 published 证明。
5. 在有界的原 context source 中等读回/CLAIM；只有实际 managed owner、所选 ACK timeout、零 call/transaction 与 IDLE 才继续。
6. 将可信48 KiB交给原 USIP ioctl，使用实际复制回执编码128字节 info；最终 INFO 必须是managed IDLE、flags23、实际 next cursor。

该流程不发128字节 info 给 MD，不设置 PCM/功放/UCM，不构造假的 `Pecm30SpeechProof`；audio-ready 和 MD acceptance 始终 false。
这是**同一冷世代的一次通道初始化**，不是每次呼叫重做 Alive/SHM init。后续呼叫必须沿用该 fd 的真实 managed 状态，按原 COPY/ON/OFF/RESET/STAGE 流程重新处理参数。
准备结果的 kernel/info/identity 是完成边界的快照；后续 backend 在实际 ON 前仍需重新核验 provider 和当前内核状态，不能把缓存当持续存活证明。

## 取消、故障与 CLAIM 竞态

超时、失代、未知帧或旧状态不继续初始化；故障/dispose 会取消尚未入队的 Alive 回复，迟到 callback 仍 finish/drain，不再 CLAIM/复制。
已经被 write 接受的回复可能仍由内核发布；不伪装撤销，也不重发。close 继续保留原 EOWNERDEAD 保护，不宣称正常 release/quiet。
原 context 同时负责 transport、定时读回与 GTask，不能因 thread-default 改变把回调送到其它 context。

针对真实 CLAIM 的 EBUSY 竞态，传输层增加**严格的有证据拒绝分支**：

- 仅 CLAIM 返回 EBUSY 时，额外调用同 fd 的 CALL_INFO，确认相同 ABI/epoch/gen、仍 unmanaged/IDLE、无 pending/timeout/call/transaction，并重验物理 provider。
- 只有这些新证据完整成立才向显式调用者返回可等待的 BUSY；不是仅凭 errno 就猜测“尚未发生”。
- 若已 managed、INFO 失败或 provider 改变，则保持 fault/unknown，禁止重试；其它变更错误仍不重放。

这是必要边界：原驱动 CLAIM 在设置 managed 后也可能遭遇后置 scope/copy 错误，不能把所有 EBUSY 都当作变更前拒绝。
没有清 speech_attempted、故障租约或更改内核 ABI，也没有为当前实机 busy=1 的 IMS 会话提供绕过恢复的入口。

## 验证与候选

- 新3项 Python 测试通过：catalog外部 pin/拒绝覆盖、构建候选边界，以及真实 C 运行；无设备访问。
- 参数池6组：28份实际 vendor blob、外部 pin、真实文件权限/symlink/hardlink、受认证 catalog 的路径/身份/布局错误，以及不可变缓存。
- prepare7组：实际 GIO transport 链、queue与publication区别、坏/缺失 Alive、旧状态/失代/dispose、原context、deadline 后不迟写和坏blob前置拒绝。
- 文件测试使用私有 user namespace 的真实 fd/fstat/openat，不是手机 root；端口、ioctl、MD发布及回应仍为明确 fixture，没有把它们当 CCIF/MMIO 或运营商验收。
- 传输层增至20组，新增 CLAIM 的未变更/已变更、读回失败、换 provider 四类分支；上述 C 测试均通过 ASan/UBSan。
- 原 MM bridge/controller/private D-Bus 全组合、info13项及端口8项/31组实际 C 回归通过。

ARM64 库：`out/pecm30-speech-prepare-20261211/candidate-v2/libpecm30-speech-prepare.a`，
SHA256 `cfb664442bb5bfe368ee87dbb90e5fbf4aa8aa02827ea13e7d4b9d5cd813a86d`。
MM 候选：`out/pecm30-speech-prepare-20261211/mm-candidate-v2/libmm-plugin-pecm30.so`，
SHA256 `e4c6deb36da22806879c345238c0e946e7c1874fb3d165f15219a742958df49e`。
两者完整 ARM64 Werror 构建通过、stderr为空，插件没有未解析的 pecm30 内部符号。
新代码只链接未实例化；未注册真实 backend、未执行 prepare、未安装参数目录，更未更新旧包或 pin。

## 现场与下一步

最终只读 JSON 与上一轮逐字一致：固定 `PECM30TEST000001`、原 cca99c0c boot/#303、v19、MM106065/MUX2877、双租约/ready/plugin/bundle/provider 均不变。
IMS仍未注册、控制/承载 faulted、通知 busy=1；MD exception0、无ccmni0、WLAN唯一路由。
权限快照亦不变：root MM仍缺 CAP_SYS_RAWIO，尚无ccci_aud；没有热改能力位或复用已用完的单次冷恢复许可。

下一步接实际 ALSA Hostless/VoiceCall UCM、per-call ON/OFF/ACK 与正常资源释放，组合成真正的 MM backend。
运行时校准、真实 MD 接受、5/58冷传输及运营商 IMS 注册仍需后续受控窗口；完整 SMS/VoLTE/VoNR 目标继续，不以本轮 prepared 代替成功。
证据：`artifacts/pecm30-speech-prepare-20261211/`，目录700/文件600，旧封存资料未修改。
