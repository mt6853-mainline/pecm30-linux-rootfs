# PECM30 媒体写入协调与 PCM 空闲读回（2026-12-11）

## 当前状态

承接[标准预约](pecm30-speech-reservation-20261211.md)，补上原生路由互斥、现有 jack helper 的配合，以及实际 ALSA 子设备可用数检查。
本轮没有再加服务，也没有用“只持有一个别人不遵守的 flock”冒充整张卡已让出。
**候选未部署、未实例化完整 backend；IMS 仍未注册，完整媒体屏障/VoiceCall/正常 MD owner 释放仍未完成。**

手机只读确认 alarm 属于 audio 组（GID995），WirePlumber PID525、jack helper PID527 均仍 active。
原 helper SHA 仍是 `fd3af37ef25bf5c105d59dee55b60ba93e7750bc8b3ad1a564c665ff8edc377a`，新 tmpfiles 和 route.lock 在手机均不存在。
Audio0 仍由 `:1.5` / WirePlumber525 持有，`/sys/class/sound/card0/id` 为 `mt6853mt6359`。
设备和权限 JSON 与前轮逐字一致：原 cca99c0c boot/#303/v19/MM106065/MUX2877、原 lease/provider/plugin/bundle，faulted/busy=1、无ccmni0、WLAN唯一路由、MD exception0。

没有手机端 RequestRelease、flock、ALSA open/cset、AT/音频握手、服务重启、软件/权限安装或复位。
没有播放声音、短信、拨号、IMS 连接或普通数据测试，没有复用已经用完的单次冷恢复许可。

## 原生路由互斥

新增 `scripts/pecm30-speech-media-guard.c/.h`。
构造只复制 scope、弱引用 owner 和记录线程，不接触文件或硬件；显式 try_acquire 才打开已安装的固定路径：

- `/run/pecm30-audio` 必须为 root:audio、0750。
- `route.lock` 必须为 root:audio、0640、空普通文件、单硬链接。
- 目录/文件使用 NOFOLLOW、CLOEXEC，文件还使用 NONBLOCK，避免 FIFO 卡住；fd 与路径的 dev/inode、mode、UID/GID、nlink/size 前后核对。
- 文件由现有 systemd-tmpfiles 创建，定义见 `rootfs/archlinuxarm/usr/lib/tmpfiles.d/pecm30-audio.conf`；库本身不创建、chmod、chown 或删除它。
- 实际 LOCK_EX|LOCK_NB 获取失败只有 EWOULDBLOCK 且 metadata/provider 再校验成立，才返回可等待的 BUSY；没有内部睡眠或无界重试。
- 交付后 scope/文件身份变化保持 fault 并继续持有原锁，等待调用者正确停流收尾；不会自动迁移到新 inode 或洗掉故障历史。
- 显式 release 只证明本组件旧 fd 的解锁/关闭，不标 MD quiet/channel-released。析构也不能充当正常硬件释放回执。

互斥的用途是排空**已配合的路由写入者**，不是 ALSA 全局卡锁；完整流程还必须先获得实际 ReserveDevice1 预约，再检查 PCM 空闲。
目录只用于固定锁文件，不在里面生成会改变其身份/尺寸的运行记录。

## 现有 jack helper 配合

修改既有 `rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack`，不新建用户服务，原 unit 不变。

每次真实 amixer cset：

1. 验证相同根目录/文件策略，取得 route.lock 的 LOCK_SH|LOCK_NB。
2. 用固定卡 ID `mt6853mt6359` 从 sysfs 找实际卡编号；缺失或歧义直接拒绝，不再把 card0 当作目标身份。
3. 读取预约当前唯一名，向 bus daemon 查询该唯一名的 PID，与现有 WirePlumber unit 的 MainPID 核对；最后再次核对唯一名和卡编号。
4. 仍持有共享锁时才执行 cset，等实际子进程结束后解锁。名字变化、总线不可用、服务 PID0/错配或互斥被占用均不写控制。

native 侧在获得预约后等待 LOCK_EX，就会等到此前已经开始的 cset 完成。
**短命 amixer 有意继承 fd9**：即使 helper 父进程被杀，仍在写的子进程也保留锁直到退出，不能提前让 VoiceCall 改路由。
相反，长命 pw-loopback 与 pactl subscribe 显式关闭 fd9，避免父进程退出后由无关后台进程长期占锁。
cleanup 只关闭父 fd，不盲目解锁一个可能仍由在途写入者持有的共享 OFD。

外部占用时暂停 helper，清掉本地应用缓存、停止它自己的耳机麦 loopback，**不通过 Speaker/Earpiece/HP 等 cset“静音清场”而破坏新 owner 的路由**。
WirePlumber 重新拿回预约后，即使 jack 未变化，也重新同步默认路由/麦克风；失败的 mixer 写入不再缓存成已成功应用。
耳机检测改用稳定的控制名，不依赖新增内核控件后可能变化的 numid；已有媒体音量和 HiFi UCM 没有改变。

不能只创建锁或替换磁盘脚本：正式部署必须成对安装 tmpfiles/新脚本、创建正确节点，使旧进程退出且新脚本实际运行，再激活 native backend。
当前手机仍运行旧脚本，因此不能把本地候选的互斥能力当作手机已建立屏障的证据。

## ALSA 媒体可用数

新增 `pecm30_speech_pcm_media_idle()`，要求已有真实 probe/prepare 得到的 card/device 身份。
使用私有 raw control 配置，重新核对固定卡 ID/编号，完整枚举当前卡所有可见 PCM 的两个方向，读取实际 subdevices_count/subdevices_avail。
不打开其它 PCM、不做 hw_params/start/cset，也不靠 `/proc` 进程名或 UCM 的私有 Inactive 状态猜测空闲。

- 初次准备前，包含 Hostless 在内的所有可见方向都必须可用。
- 已经准备/运行时，先对自有双向 Hostless 句柄做原身份/参数/状态检查，仅允许这两个真正打开的方向对应的不可用数；不能把别人的 Hostless 占用当作自有。
- 其它方向仍打开则返回 BUSY，但不擅自停止当前自有 PCM。错误计数、缺失/重复 Hostless、错卡/错方向等不会被归类为普通可等待 BUSY。
- 控制关闭和 provider 再校验完成后才返回观察结果；遇到失代，不把先前的 BUSY 读回当作当前目标状态。

这是**该次读回**，不永久禁止绕过预约的 raw ALSA 客户端稍后打开卡。
因此 raw-alsa-clients-excluded 仍为 false；未来完整 backend 必须在预约/互斥持有期间按实际步骤重新核对，不以一次空闲快照伪造持续排他或 audio-ready。

## 测试与构建

- 新11项 Python 测试通过，包含原生6组 C guard 测试和实际修改后的 Bash helper 集成。
- native 使用真实 openat/fstat/flock，覆盖共享写入排空、明确释放、缺失/软链/硬链/错误模式/非空/FIFO、inode/provider 变化保留旧锁以及线程/销毁。
- Bash 使用真实互斥，与 C 进程相互阻塞；验证父 helper 被杀后在途 mixer 仍阻挡接管、长命子进程不继承锁 fd、名字竞态/错 PID/总线故障/坏节点/错卡不写、失败不缓存，以及完整主循环无需 jack 变化即可暂停/恢复。
- guard 测试在私有 user namespace 下以真实 UID0/fstat 运行，audio=0 是明确 NSS fixture，不冒充手机 GID995；Bash 的 busctl/systemctl/amixer/PipeWire 命令是明确 stub，sysfs 卡也是私有 fixture。
  原先隔离总线的实际名字仲裁仍由独立 ReserveDevice1 回归覆盖，不能用本轮 stub 冒充真实 WirePlumber/AFE 已关闭。
- PCM 三项增至12组 C，覆盖空闲/仍被媒体占用、自有双向 Hostless、坏可用数/身份/失代；ALSA null 状态操作是真实 libasound，卡身份及 availability 是明确 fixture。
- guard 6组、PCM12组均通过 x86 ASan/UBSan 和隔离 ARM64 QEMU；私有 `/dev`、`/run`、网络和测试文件，未接触主机/手机音频硬件或真正用户总线。
- 原 MM 五项（12/69/27/12/5组）、reservation三项含13组、prepare三项含6组池/7组准备、transport两项含20组回归通过。

新构建器 `build-pecm30-speech-media-guard.py` 同时打包 guard/PCM/reservation 和两份配套 rootfs 文件及安装模式/哈希。
MM 候选也复制配套文件、编译 guard，仍不注册或实例化 backend，不自动取得预约/锁/PCM，不替换运行文件。
ARM64 库与完整插件 Werror 通过、stderr为空，没有未解析 pecm30 内部符号。

- 库：`out/pecm30-speech-media-guard-20261211/candidate-v1/libpecm30-speech-media-guard.a`
  SHA256 `196d3e08f49814ddccc9ecbac015e2f14bac2901674c30063167b1a792caaffe`。
- 插件：`out/pecm30-speech-media-guard-20261211/mm-candidate-v1/libmm-plugin-pecm30.so`
  SHA256 `0af6d246af0edfc0159bac0d4ba3ed0777c2619c1c6a1de6e202132b03c739b4`。
- 新 helper SHA256 `087d7487f0d4391c2ca085a4c7a175a37dc9e0aef4eff3a2bb43338de71640a9`，与手机仍在运行的旧文件不同；没有安装它。

证据：`artifacts/pecm30-speech-media-guard-20261211/`。旧封存资料、旧冷包/pin、权限及运行包不变。

## 后续接入顺序

1. 可信活动会话/UID/socket 解析；新 rootfs 文件的正式配套安装与旧 helper 退出核验。
2. 实际预约 → 排空共享 cset/取得 EX → 媒体 PCM 空闲读回，在整个 VoiceCall 生命周期维持这些条件。
3. VoiceCall UCM/静音功放保护，与已有 prepare、参数池、PCM、ON/OFF/ACK 组合成真实 backend。
4. queued ON 取消和正常 MD owner 释放、权限及冷包；新的受控启动窗口后再验证5/58和运营商注册。

**本轮没有完整 audio-ready/IMS 成功证明，完整 SMS/VoLTE/VoNR 目标仍未完成。**
