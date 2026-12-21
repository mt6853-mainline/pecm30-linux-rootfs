# PECM30 显式 Hostless 双向 PCM（2026-12-11）

## 状态与边界

承接[可信参数与 prepare](pecm30-speech-prepare-20261211.md)，新增真正调用 libasound 的 Hostless 双向 PCM 控制候选。
已完成本地回归、隔离的 x86 ASan/UBSan 与 AArch64 QEMU 运行，以及 ARM64 库和 MM 插件构建；**未部署，未在手机打开音频设备**。
PCM 控制仍是独立组件，尚未组合成完整的 `Pecm30SpeechBackendOps`，不能据此声称通话音频、IMS 注册或 NR 短信已修复。

固定 serial 核对后的只读 SSH 确认：仍是原 cca99c0c boot/#303/v19/MM106065/MUX2877，IMS 未注册、控制/承载 faulted、通知 busy=1。
旧内核的 PCM 列表仅有原21个媒体 FE，**没有 Hostless_Speech**；`/dev/ccci_aud` 也不存在，MM 仍缺 CAP_SYS_RAWIO。
完整设备 JSON、故障租约/provider/plugin/bundle 和权限 JSON 与上一轮逐字一致。
没有新发 AT/握手、恢复租约、安装软件、改权限、切 USB 角色、重启、短信、拨号、声音播放、IMS 连接或普通数据操作。
不复用已经用完的单次冷恢复许可；用户允许 IMS 注册诊断不等于故障现场已经具备重试条件。

## 新增实际 PCM 控制

文件：`scripts/pecm30-speech-pcm.c/.h`；构建器 `scripts/build-pecm30-speech-pcm.py`。
构造只复制 scope、弱引用 provider 和记录调用线程，不执行 ALSA I/O。
准备、启动、读回、停止均为显式同步入口，不添加服务、音频采样线程或通话轮询。

- 用私有 ALSA 配置和 `snd_ctl_open_lconf` / `snd_pcm_open_lconf`，不依赖默认 PCM、全局 alias 或用户 `.asoundrc`；明确禁止自动重采样/通道/格式转换。
- 固定卡 ID `mt6853mt6359`，从实际 control 枚举发现 `Hostless_Speech (*)`，不猜 card0、device21。
  核对两个方向的 card/device/subdevice/stream/总子设备数，并拒绝缺失、歧义、错误类型或打开后身份变化。
  该 ID 来自现有 ASoC dynamic FE 的真实命名规则，而非只匹配模糊的显示名。
- 在任何 hw_params 前验证已打开 PCM 的 HW 类型和身份。固定 S16_LE、双声道、8/16/32/48kHz、10ms period、4 periods、MMAP interleaved，禁止 period wakeup。
- 用真实接受的 hw/sw params 和 `snd_pcm_status` 检查 PREPARED/RUNNING；这些不是 AFE 寄存器或声学输出的测量。
  provider/scope 在准备、启动、观察与停止边界重验，成功观察只代表该次读回，不是持续存活承诺。
- capture 先启动、playback 后启动；停止按 playback → capture 执行 `drop`、状态 SETUP 读回、hw_free、close。
  不读写 CPU 音频样本、不 drain、不自动 XRUN recover/resume、不在失败后重放 start。
- 一侧失败仍清理另一侧；drop/状态/hw_free/close 失败、失代或 provider 在关闭期间消失均保持 fault，不能把“fd 已关闭”改写成正常停流证明。
  对象准备仅允许一次，故障后不复活；正常重复呼叫须由未来 backend 建立新的 per-call PCM 对象，并继续使用原冷世代的 speech transport。

`Pecm30SpeechPcmInfo` 只有本组件的 PCM 状态。它不生成完整 `Pecm30SpeechProof`，没有 route-enabled、MD ACK、参数接受或 IMS 成功字段。
正常 stop 的 stop_confirmed 是这一次本地停流/关闭的历史回执，**不是 MD channel/resource owner 已释放，也不是其它进程此后没有重开媒体**。
所有操作及销毁由构造线程串行调用；私有配置和 raw PCM 不等于已经排除 PipeWire 的其它 FE 占用。

## 空缓冲启动的实际内核约束

Hostless 路径没有 CPU playback 数据。直接 start 配合普通 buffer-size stop threshold，会被内核 `snd_pcm_pre_start()` 的 `snd_pcm_playback_data()` 检查拒绝。
本实现把 start/stop threshold 均设为实际 ALSA boundary，并读回核验；本树 `include/sound/pcm.h` 在 stop_threshold >= boundary 时明确允许无 CPU 样本的显式启动。
这不是向 MD 注入静音音频，也没有通过填充假样本来伪造 Hostless 数据通路。
本地 null 插件测试不能代替这一内核检查或 AFE 实测，因此另外核对真实内核 helper 的条件。

## 官方 UCM 调查与未解决项

从 **alsa-project 官方仓库的 v1.2.16.1 tag** 保存源码至 `reference/alsa-lib-1.2.16.1/`，未使用第三方实现。
手机与已有 rootfs 均为 alsa-lib 1.2.16.1，libasound SHA 同为
`5ab60457a31f4f47ff5bfa9d6541631828eb826e71bd49672949b4444b4ff92e`。

核对该版本后纠正了调查阶段的一个假设：普通 `snd_use_case_mgr_open()` 导入配置，本机 Syntax4 的 BootSequence **并非 open 即执行**，而是通过 `_boot` 等显式入口执行。
但选择首个活动 `_verb` 会执行 defaults/verb 序列，reset 也会写控制；不能因此贸然切换路由。
UCM 的活动 verb/device 状态仍是每个 manager 私有，另开 manager 显示 Inactive 不证明 PipeWire 已停止使用卡。

内核 ALSA 控制锁绑定的是 `snd_ctl_file`，不是 PID；独立 control handle 加锁后，同进程 UCM 内部另一个 handle 的写入仍会 EPERM。
官方 `_alibcfg`/`_alibpref` 返回私有配置及名字前缀，不是已有 UCM control FD 的公开访问接口，不能解决这个所有权问题。
本轮没有伪造全局 quiet、改写 HiFi UCM、另起路由服务，或用独立 advisory flock 冒充实际卡所有权。

**VoiceCall 路由、与现有媒体栈的所有权协调、功放/静音保护以及 ON/OFF/ACK 组合尚未实现。**
独立 PCM 组件不具备这些前提，不注册、不实例化、不通过 D-Bus 开放；未来 backend 取得真实卡所有权之后才可调用。

## 验证与候选

`scripts/test-pecm30-speech-pcm.py` 三项通过，含9组 C 运行测试：
构造无 I/O/scope、发现拒绝、四种 rate 双向启动/停流、hw_params 前身份拒绝、部分准备失败、单边启动/provider 丢失、活动状态变化、停止故障及线程/销毁。
测试使用真正的 libasound null PCM 做 hw/sw 参数、prepare/start/status/drop/hw_free/close；**卡枚举、HW 身份及 null 不具备的 no-period-wakeup 能力为明确 fixture**。
因此不把 null 的 RUNNING 冒充目标手机 AFE/DPCM/MD 路由成功。
x86 ASan/UBSan 与 AArch64 QEMU 的9组测试均在 bubblewrap 的私有 `/dev` 和隔离网络中通过，根本没有主机 `/dev/snd` 可供打开。
设置不存在的 ALSA_CONFIG_PATH 后仍通过，验证路径不依赖默认全局 ALSA 配置。

原 MM 5项组合回归通过，涵盖12/69/27/12/5组 C/GIO/D-Bus；prepare 3项含6组池/7组准备、transport 2项含20组，以及 AFE 3项回归通过。
MM 构建器现复制并编译 PCM 源码，使用目标 rootfs sysroot 链接 libasound；修正了直接 `-L` 造成目标 libc linker script 误找宿主 `/usr/lib` 的交叉链接问题。
最终 PCM 库与完整 MM 插件均 ARM64 Werror 通过、stderr 为空，插件有 libasound DT_NEEDED，无未解析 pecm30 内部符号。

- 库：`out/pecm30-speech-pcm-20261211/candidate-v2/libpecm30-speech-pcm.a`
  SHA256 `8e93409bb3a5e2b8112330dc70e8b36c1534fd3bda4b2a422772d18ca157148a`。
- 插件：`out/pecm30-speech-pcm-20261211/mm-candidate-v3/libmm-plugin-pecm30.so`
  SHA256 `234576e260351f55009ed62a6dcbfe3ce2f1aa99687f556ec7b8d28aaa076d3b`。

仅链接未激活；旧冷包、pin、运行插件及启动镜像均未改变。新 libasound 依赖和完整 backend 将来仍须进入正式冷包核验，不能单独热换此插件。
证据：`artifacts/pecm30-speech-pcm-20261211/`，旧封存资料未修改。

## 下一步

先补卡所有权/VoiceCall 路由，再把已存在的 prepare、参数池、transport、PCM 与 per-call ON/OFF/ACK 接为真实 backend。
随后处理 queued ON 取消的真实 proof、正常 channel/resource owner 释放、权限及冷包；5/58传输和运营商注册仍需新的受控启动窗口。
当前 faulted/busy=1 会话不直接重试，不以本地编译或 PCM 状态替代完整 IMS/SMS/VoLTE/VoNR 验收。
