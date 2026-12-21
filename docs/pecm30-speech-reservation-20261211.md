# PECM30 标准声卡预约与只读 PCM 发现（2026-12-11）

## 当前进展

承接[双向 PCM 控制](pecm30-speech-pcm-20261211.md)，找到了现有桌面音频栈已经支持的 **ReserveDevice1** 协调路径，并完成默认被动的原生 GIO 候选。
不再把“另开 UCM manager 的 Inactive”或“独立 control fd 加锁”当作卡已让出的证据；不增加服务，不强停 PipeWire/WirePlumber。
**尚未构成完整的媒体所有权屏障，更不是 VoiceCall、IMS 注册、短信或通话可用的证明。**

手机只读核对到 WirePlumber 0.5.19、PipeWire 1.6.11：
`org.freedesktop.ReserveDevice1.Audio0` 由 WirePlumber PID525、唯一名 `:1.5` 持有，Priority=-20，ApplicationDeviceName=`alsa_card.platform-sound`。
最终再次读取，持有者和属性不变；**没有在手机调用 RequestRelease、RequestName 或 ReleaseName**。
新代码只在私有本地总线上测试，未部署、未实例化；手机没有 ALSA open/cset、AT/音频握手、服务启停、权限更改或复位。
没有短信、拨号、声音、IMS 连接或普通数据测试，没有复用已经用完的单次冷恢复许可。

完整设备 JSON 与前轮逐字一致：原 cca99c0c boot/#303/v19/MM106065/MUX2877、原故障租约和 provider/plugin/bundle；
IMS 仍未注册、控制/承载 faulted、通知 busy=1，WLAN 唯一路由、无ccmni0、MD exception0。
权限 JSON 也逐字不变，MM 仍缺 RAWIO，旧内核仍没有 speech port/Hostless 节点；没有直接重试旧58口故障会话。

## 官方依据

从 PipeWire 官方 WirePlumber 仓库的 **0.5.19 tag** 保存 XML、reserve-device/transitions 和 alsa.lua，见 `reference/wireplumber-reserve-0.5.19/`。
版本对应手机当前包，未取第三方实现。SHA 清单在本轮证据目录；源码与包版本对应不等于发行版构建选项和所有运行行为均已验证。

官方 ALSA monitor 在收到 release-requested 时撤掉 managed device，再调用 reservation 的 release；忙时不创建卡，重新获得预约后才重建卡。
官方接口只有 RequestRelease(i)→b，以及 Priority/ApplicationName/ApplicationDeviceName 三个只读属性。
这给出了通过现有音频栈正常让卡的路径，**不是名字一变就证明所有 ALSA fd 已关闭**。

## 新增只读发现

`pecm30_speech_pcm_probe()` 在未准备的 PCM 对象上，仅打开 raw control、核对固定卡 ID、枚举双向 Hostless FE、关闭 control，并重验 provider。
输出实际 card/device 编号；不打开 PCM、不做 hw_params、不启动 stream、不修改 UCM 或模拟路由。
这样未来 backend 可以先确认新内核的真实 Hostless 节点，再使用 `Audio{card}`，而不是先中断桌面音频才发现缺少节点。
后续 prepare 重新枚举并要求 card/device 与探测时一致；发现器同时仍拒绝真正的重复 FE，不把先前探测结果误判成重复。

## 显式 ReserveDevice1 组件

文件：`scripts/pecm30-speech-reservation.c/.h`。
构造只保存 scope、弱 provider、实际 card 编号和调用者提供的 Unix session-bus 地址，不连接任何总线。
必须显式 acquire；不读取进程环境自动选择用户总线，不使用共享 `g_bus_get()` 连接，不通过 system D-Bus 暴露音频操作。
**可信活动会话/UID/socket 地址解析尚待 MM adapter 实现**，不能将任意外部传入地址当作可信部署配置。

1. 在原 GMainContext 上建立专用连接，注册标准接口，用 RequestName(flags=0) 正常排队，不带 REPLACE 或 ALLOW_REPLACEMENT。
2. 若当前有持有者，从 bus daemon 获取唯一名；对该唯一名读取属性并单次请求更高优先级的自愿释放，不追随可变 well-known name 重放。
3. 对方回答 true 仅表示接受请求。仍须实际 NameAcquired/RequestName 成功、GetNameOwner 返回本连接唯一名，以及新的 scope/provider 校验，才完成 acquire。
4. 最大优先级的现有持有者、拒绝、坏属性、异常、超时和取消均不能强抢；队列连接被撤掉，迟到响应不能让失败对象重新占卡。
5. 获得后声明最高优先级并拒绝外部 RequestRelease，不在通话硬件可能活动时自动让卡；提供显式 check，用 bus daemon 再核对当前唯一名，而不是只读缓存。

每个异步调用带操作 serial，迟到 callback 只 finish/drain，不完成后来的 check/release 或重新发送请求。
GTask、总线回调和 source 固定原 context；并发/错误线程调用不替换在途任务。
用户已取消但尚未尝试的 acquire 不接总线；开始尝试后的失败对象不能自动重新 acquire。

## 故障和释放边界

交付预约前失败，关闭专用连接、撤掉排队，后续不再触发媒体让卡。
交付后 check/provider 失败仍保留尚持有的预约并报告 fault，避免在未来 backend 停流之前让桌面重新打开卡。
真实名字丢失或总线断开则清除 held 观察并报告 fault；不能继续生成音频成功证明。

显式 release 等待 bus daemon 的 ReleaseName=RELEASED 回执，只证明**预约名字**释放；原 fault-history 不被洗掉。
它不验证 PCM/UCM/MD 是否停好，不生成完整 SpeechProof、不标 modem-channel-released 或 quiet。
未来 backend 必须先完成正确的 MD OFF/ACK、PCM 停流和 UCM 收尾，再释放预约；dispose 关闭连接也不能当作正常 MD 资源释放。
实现直接管理 RequestName/ReleaseName，避免在手工释放后再让 `g_bus_unown_name()` 触发重复释放。

## 仍缺少的真实协调

`rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack` 当前仍可独立执行 amixer 和维护耳机麦 loopback，尚不遵守新的预约；本轮没有修改或部署它。
另外，直接使用 ALSA 的非协作进程不受 D-Bus 预约约束，协议成功也不证明所有媒体 FE 空闲。
因此候选明确保持 media-ownership-barrier=false、jack-helper-cooperation=false、raw-alsa-clients-excluded=false。

下一步需要把现有 jack helper 纳入同一让卡协议并排空在途写入，再核对媒体 FE 实际释放，才能安全选择 VoiceCall UCM/功放路径。
不能仅增加一个别人不遵守的 flock，或看到标准名字归属就直接配置声卡。
之后才将可信会话解析、预约、UCM、已有 prepare/参数池/PCM/ON-OFF-ACK 组合为真正 MM backend，并补正常 MD owner 释放、权限及冷包。

## 验证与候选

- 新3项 Python 测试通过：XML 与官方完整签名一致、候选不自动激活/不冒充完整排他，以及实际私有 Unix D-Bus 上的13组 C/GIO 测试。
- 覆盖空卡/正常让卡、true但不释放、拒绝/坏属性/最高优先级、超时后不迟到占卡、取消后迟到回复、交付前失代、并发拒绝、交付后故障保留预约、断连、销毁无引用环和原context。
- 名字所有权由真实 dbus-daemon 仲裁；对方 WirePlumber 行为是明确 fixture，不是手机端音频设备销毁或 AFE 收尾证明。
- x86 ASan/UBSan 与 ARM64 QEMU 均在私有 `/dev`、隔离网络的 bubblewrap 中通过13组；无主机声卡/实际会话总线可供使用。
  D-Bus 临时 socket 使用隔离的私有 tmpfs，所有长期源码/日志/候选在 reference/out/artifacts；首次只读临时目录导致的 harness 失败已修正复测，不是手机 IMS 失败。
- PCM 三项含10组 C 回归通过，新增探测无 PCM I/O、探测后正常 prepare 及身份变化前置拒绝。
- 原 MM 5项含12/69/27/12/5组、prepare 3项含6组池/7组准备、transport 2项含20组回归通过。
- ARM64 库及完整 MM 插件 Werror 通过、stderr为空，无未解析 pecm30 内部符号；MM 仅链接未实例化，所有自动激活标志仍为 false。

最终库：`out/pecm30-speech-reservation-20261211/candidate-v3/libpecm30-speech-reservation.a`，
SHA256 `41191aa2a49b15de68d4d045edcdb23691150ce3236251a47a042bc3966013c0`。
最终插件：`out/pecm30-speech-reservation-20261211/mm-candidate-v3/libmm-plugin-pecm30.so`，
SHA256 `614cfee80e47d5b7be006986973c1061ad95307fa0bcd81f054d7f03c6094d92`。

证据：`artifacts/pecm30-speech-reservation-20261211/`。旧 PCM 及更早封存资料、旧冷包/pin 和运行文件未改。
**IMS仍未注册；完整 SMS/VoLTE/VoNR 目标保持未完成，不以本轮预约成功代替验收。**
