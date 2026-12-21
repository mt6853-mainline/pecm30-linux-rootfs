# PECM30 GIO 语音端口传输层（2026-12-11）

## 当前状态

后续已组合外部固定参数池与显式 prepare，并收紧 CLAIM BUSY 的读回证明，见[参数与准备链续作](pecm30-speech-prepare-20261211.md)；本页保留仅传输层阶段记录。

**新增可执行真实 open/read/write/ioctl 的 GIO 语音传输层，并链接进默认被动的 MM 候选；本地测试和 ARM64 编译通过，未部署。**
承接[IMS 停止入口收尾](pecm30-ims-speech-shutdown-20261211.md)。
这不是已注册的 MM speech backend：Alive/ON/OFF/ACK 控制、已验证参数池、ALSA Hostless/VoiceCall UCM 与正常 owner 释放仍需组合接入。
`native_mm_backend_registered=false`、`normal_release_supported=false`、hardware_validated=false；IMS 仍未注册，完整目标未完成。
本轮没有在手机打开音频端口或发 ioctl，也没有 AT、音频握手、加载模块、部署、服务重启、复位或 USB 角色操作。
没有短信、拨号、声音播放、IMS 连接或普通数据测试；设备仅接受固定序列号核验后的只读 WLAN SSH 查询。

## 实际权限缺口

只读实机进程及 unit，确认当前 MM106065 **是 UID/GID 0，不是普通用户进程**，但：

- CapEff/CapPrm/CapBnd 均为 `0000000000201000`，仅 CAP_NET_ADMIN、CAP_SYS_ADMIN。
- `CapabilityBoundingSet=cap_net_admin cap_sys_admin`，NoNewPrivileges=1，无 ambient capabilities。
- 当前 `/dev/ccci_aud` 不存在；运行的旧 loader 尚未启用新 speech port，不能把它误判成声卡断连。

新端口的 open，以及 SHM/CALL/STAGE ioctl **都会检查 CAP_SYS_RAWIO**。
因此单纯改节点 mode 或由特权进程传入 fd，都不能让当前 MM 执行这些 ioctl；root 身份也不能绕过缺失能力位。
在保留现有能力检查的前提下，未来受控冷部署还需评审并显式准备 unit 权限、对应模块/节点和正常关闭边界。
本轮没有修改 service capabilities、文件权限、Polkit 或设备访问策略，不能从当前 busy/faulted 会话热改权限并重启 MM。

## 传输与所有权

新增 `scripts/pecm30-speech-transport.c/.h`：

- 构造只保存弱 owner、binding、非零 epoch/generation、显式 deadline 与强制验证 callback，不访问设备。
- 显式 open 固定 `/dev/ccci_aud`，使用 NONBLOCK/CLOEXEC/NOFOLLOW；与 `/sys/class/misc/ccci_aud/dev` 核对真实字符设备号。
- 每次 I/O 前后重验 provider，动作前还核对节点 inode/rdev/root 所有权及不可组/全局写的权限；禁止换节点后续写。
- 只在 owner 线程/context 操作和释放；验证 callback 必须由未来 MM backend 接真实物理 binding 校验，不能用任意字符串冒充身份。
- 发送及原生命周期的 GTask 都显式捕获最初 context；同一线程后来更改 thread-default context，也不会把完成回调送到其它 context。
- 显式接收后，原 context 上的 Unix FD GSource 每次最多读8个完整记录，调用已有 MD codec 后才发 packet signal。
- 不重组半条记录，不自动回复 Alive，不自动发 ON/OFF；坏帧、HUP、owner 丢失或失代进入 fault，不把旧包交给替换后的 owner。

发送复制既有 AP codec 的完整记录，同一时间只有一项内核入队操作；实际 poll/背压、deadline 和 GCancellable source 均在原 context。
仅对尚未接受的 EAGAIN/EINTR 等待下一次可写，不在部分写入、异常或成功后重放。
成功只表示 `write()` 将完整记录交给内核队列，**不是 q0 已发布、doorbell 成功、MD ACK、MD 接受或声音有效**。
入队前取消不写入；已经完整接受后取消不能把该成功改写为“未发生”，应由上层 managed CANCEL/OFF 协议收尾。
队列等待超时不会自动重发，也不产生硬件 quiet 证明。

## ioctl 适配与回执

提供独立 INFO、SHM/USIP 初始化、完整48 KiB复制、STAGE、CLAIM/CANCEL/RESET 方法，没有任意 ioctl 的公共透传入口。
查询的输出仅在全部成功时交给调用者；CALL_INFO 前后读回，期间状态或 SHM/USIP 全局观察变化返回 BUSY，不发布混合时刻的稳定状态。
查询 BUSY 可由上层显式重查；变更操作失败则保留 attempted/uncertain 并 fault，不自动重试未知结果。
close 始终不声称正常释放，写过硬件的内核 close 仍保留原 EOWNERDEAD 保护。

与真实内核 UAPI 逐项核对时纠正两处易错点：

- STAGE 的 `output_device` 是**输出字段**，输入必须为0；transport 用实际 blob 的 profile 做本地比对，不能把期望设备号写进该输入字段。
- AP USIP 总长192 KiB，但参数环是180192字节，不是196608；采用现有 core 的范围、回区首和16字节 guard 规则校验 cursor/复制回执。

原 fd/epoch/generation/call/transaction 均保留；所有 ioctl 回执都重新校验 ABI/作用域，复制/stage 还检查实际长度、地址、profile 和 cursor。
transport 不把合法48 KiB数据等同可信参数：运行时 manifest、源校准、profile选择及 MD 实际接受仍是后续后端责任。
也没有自行把 AP 入队、CLAIM 或调用正常返回组合成 `Pecm30SpeechProof` 来绕过原生命周期的 PCM/UCM/ACK 门禁。

## 验证与产物

`test-pecm30-speech-transport.py` 两项通过，含19组实际 C/GIO 流程及 ASan/UBSan：

- 真实本地 SOCK_SEQPACKET/poll、内核 socket 背压、固定 record framing、重复发送与 ioctl 排他。
- 入队前/后取消、工作线程取消、真实 GSource deadline、关闭、部分接受及接受后失代均不重放。
- 节点身份、权限拒绝、坏回执、查询竞态、坏帧、HUP、弱 owner 消失与接收预算/私有 context。
- 变更失败不发布回执、输入拒绝无写入，以及最后外部引用/失败信号内释放对象的寿命边界。
- thread-default 改变后，实际入队及 GTask 完成仍仅在最初的私有 context 执行；读取后才失代也不交付旧包。
- ioctl 编码测试使用已核对 manifest SHA 的 vendor-default handsfree-volume0 完整48 KiB，不把零 blob 当已验证声学参数。

节点、ioctl 与 MD/参数接受仍是明确 fixture；这些 socket 不是实际 CCIF/MMIO，不能作为手机接受/物理 SMP/声学验收。
早期新 harness 的断言宏参数及局部变量位置问题日志保留，没有修改旧测试或放宽编译告警。
原生命周期增至14组通过；MM bridge/controller/private D-Bus 全组合、原端口8项/31组实际 C及协议11项/60000坏输入回归通过。

ARM64 静态库：`out/pecm30-speech-transport-20261211/candidate-v4/libpecm30-speech-transport.a`，
SHA256 `14b8de9e9a510e6e87719c6ff1f50fc4cc947fc694ba5a4cba143101f9b63ef8`。
MM 候选：`out/pecm30-speech-transport-20261211/mm-candidate-v4/libmm-plugin-pecm30.so`，
SHA256 `3d50f416e9c97fa343712a5577d9c3c10e6b3429d212336e24b80b36f0c5ab7e`。
两者均完整 ARM64 `-Wall -Wextra -Werror` 编译通过，stderr为空；插件无未解析的 pecm30 内部符号。
只链接未实例化 transport，未注册真实 backend；没有改旧六文件冷包或原 pin。

## 现场与下一步

固定 serial `PECM30TEST000001`、原 cca99c0c boot/#303、v19/MM106065/MUX2877 与旧双租约/provider 不作修改。
本轮最终只读 JSON 与上一阶段逐字一致，权限快照前后也一致；MD exception0、无ccmni0、WLAN唯一路由。
当前配置/承载 faulted、通知 busy=1、IMS未注册；不删记录、不伪造 ready/quiet、不复用旧单次冷恢复许可。
下一步将传输层与显式握手/managed事务、可信参数库和 ALSA/UCM 接成真正的 backend，再补正常 channel/owner 释放与受控冷部署权限。
运营商注册、真实5/58传输及 MD 接受仍未证明，不以本轮本地进展替代 IMS/SMS/VoLTE/VoNR 可用。
证据：`artifacts/pecm30-speech-transport-20261211/`，目录700/文件600，长期资料不放 `/tmp`。
