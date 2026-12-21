# PECM30 用户总线按桌面身份认证（2026-12-11）

## 本阶段结果

承接[可信桌面身份解析](pecm30-speech-session-20261211.md)，已经在目标手机验证：
**一次性子进程以真实桌面 UID1000 完成 EXTERNAL 认证，交付连接后退出，父进程 UID0 使用原生 GDBus 继续通信。**
没有增加常驻服务，没有放宽用户总线 policy，没有热加 ModemManager capabilities。
当前仍未注册 IMS；这解决的是后续标准声卡预约的认证阻碍，不是58口恢复或运营商 IMS 成功。

实机最终三组对照见 `artifacts/pecm30-speech-connector-20261211/live-inspector-final-v3.log`：

| 模式 | CapEff/CapBnd | 结果 |
| --- | --- | --- |
| 原 MM 等效权限，仅身份 | `0000000000201000` | resolve/check/O_PATH成功 |
| 原 MM 等效权限，尝试认证 | `0000000000201000` | EPERM，按预期拒绝；没有绕过缺少SETUID/GID |
| 独立一次性诊断权限 | `00000000000000c0` | 用户总线 UID1000、唯一名 `:1.61`，成功 |

三组均 NoNewPrivs=1。最后一组仅有 SETUID/GID，没有 DAC、KILL、RAWIO、NET_ADMIN 或 SYS_ADMIN。
这是独立诊断进程的权限，不是运行 MM 已获得的权限。
诊断器在认证后再次执行原 session check，身份仍是session1、Leader390、TimestampMonotonic10690752。
打印的 `fd-passing=0` 表示没有协商 D-Bus UNIX_FD 协议能力；父子私有IPC仍用 SCM_RIGHTS 交付唯一 transport fd。

## 显式连接原语

新增 `scripts/pecm30-speech-bus.c/.h`、`pecm30-speech-bus-helper.c` 与私有 protocol header。
API为 `pecm30_speech_bus_connect_sync()`：**同步阻塞原语，只适合诊断器或未来专用 worker，不可直接阻塞 MM 主 context**。
输入必须来自可信 session resolver 的 O_PATH runtime fd及对应UID；它不会自己解析任意环境地址或重新选择用户。

1. 父进程要求 UID0、NoNewPrivs=1；逐级核对 helper 路径均 root-controlled、不可共享写、无软链。
   最终文件须普通、root-owned、单链接、可执行、无setuid/setgid；pin fd后经 `/proc/self/fd/5` 执行。
2. 使用专用 SOCK_SEQPACKET 通道，只继承 runtime、IPC及已pin的执行fd，清空环境，仅保留固定PATH与C locale。
3. helper核对目录UID/0700/O_PATH，以目录真实GID清补充组、设置全部real/effective/saved GID和UID，清空所有capabilities并保持NNP。
   重新设置parent-death signal并核对父PID；不是以root伪造UID字符串完成认证。
4. 降权后才读取 socket leaf 元数据。拒绝软链、非socket、错owner/group；连接后核对真实SO_PEERCRED。
5. 用真实SCM_CREDENTIALS发送初始NUL，再仅尝试EXTERNAL；严格读取一个有效32位GUID的OK行，不降级匿名或cookie。
   认证后再次核对socket inode/元数据，发送BEGIN。不发送Hello，不协商D-Bus FD passing。
6. 返回固定80字节回执和恰好一个CLOEXEC fd；父进程检查完整性、版本/保留位/错误码/目录身份、真实peer凭据，并等待子进程退出。
7. 父进程以仅 MESSAGE_BUS_CONNECTION 的 GIO 接管，发送唯一一次Hello；再由真实daemon查询本连接的认证UID及GetId。
   不重复SASL，不把root地址直连当成功，也不请求任何 ReserveDevice 名字。

同步原语的私有等待context不改变调用者的thread-default context。
连接对象在原context构造，再单独在等待context执行GAsyncInitable；否则其closed信号会被永久留在无人迭代的私有context。
新增回归已先复现该问题，再验证返回连接的closed实际交付到原调用context，不以is_closed缓存代替事件交付。
返回连接不代表当前会话可永久不变；调用者仍须持有原session身份、在使用前后check，并把失代信号接入未来backend。
身份组件快照中的 socket/auth/audio 三个false仍只描述身份组件本身；不会因独立诊断成功而改写成音频proof。

## 超时、取消与实际发现

所有socket等待共用单调时钟deadline；取消发生在EXTERNAL之前/过程中或Hello期间都必须收尾。
restricted root 没有 CAP_KILL 时，不能靠 `g_subprocess_force_exit()` 停掉已降UID的子进程。
当前通过关闭私有IPC触发helper协作退出，不要求额外KILL能力；父进程死亡也使helper退出。
首次测试发现的约2秒取消延迟已修正，最终native及ARM64均覆盖100毫秒取消。

官方GIO2.90.1的初始化Hello没有传递cancellable；只取消任务不足以终止25秒等待。
本实现为该阶段设置deadline source并shutdown底层socket，真实fake-server停在Hello时的350毫秒对照通过。
另外，真实dbus-daemon证明AUTH的per-address GUID与GetId的per-bus ID可以不同；
官方规范也明确它们无关，已去除最初错误的相等要求，分别校验其格式。

官方原文及SHA在 `reference/glib-2.90.1-session-bus/`，未引用第三方代码或放宽daemon规则。

## 验证与部署范围

- 11组跨UID测试在带真实0/1000映射的私有user/mount/net namespace、隔离 `/dev` 与 `/run` 中通过。
  native父端ASan/UBSan、helper UBSan；同一11组的父端及helper都以ARM64/QEMU再次通过，不是native helper替身。
- 真实user dbus-daemon明确拒绝root直连，接受降权后的连接；父UID0读回bus UID1000，且未协商UNIX_FD能力。
- 覆盖目录/软链/文件共享写/硬链接、错误peer UID、缺SETUID/GID、认证坏行/socket替换、取消/超时、Hello停滞及坏IPC回执无fd泄漏。
- 直接读取实际子进程 `/proc`，确认全部UID/GID=1000、补充组空、有效/允许/继承/ambient capabilities全零、NNP=1，并验证随父退出。
- session 3项（含8组C）及原MM 5项回归通过；本轮开始也复跑过media-guard/reservation/prepare/transport，未改其实现。
- ARM64 Werror构建通过、stderr为空；父端/helper的Clang静态分析最终无诊断。
  初次静态分析发现初始NUL发送若返回0会读取未定义errno，已改为明确EPROTO，并重新构建/实机验证。

仅安装SHA命名的独立只读诊断文件到root0700目录：
`/var/lib/pecm30-diagnostics/speech-connector-20261211/`。
最终 inspector 为 `session-inspect-164b7985e410`，helper为 `session-bus-helper-9c0ca854bc21`。
初版helper也保留，未覆盖运行软件。**这不是未安装任何软件，但没有安装生产helper、MM插件、内核或rootfs功能文件。**

最终候选 `out/pecm30-speech-connector-20261211/candidate-v5/`：

```text
dbd51c4c401a1cb3d0d4ea8d5eec37d2e6fdf3efc3017c2d8a6386267d994232  libpecm30-speech-session.a
164b7985e41077970f6440ef3f4738a2580b94097255fa2e1fd569ab278d85e7  session-inspect
9c0ca854bc2170d0f3982b94fe56e376569476282cca026face3343926acc525  session-bus-helper
```

候选metadata的 `explicit_bus_handoff_primitive_implemented=true` 仅指连接原语；
`cross_uid_connector_implemented=false` 指完整MM/session/reservation生命周期适配尚未完成，
`bus_handoff_helper_installed=false` 指构建时未安装生产helper，不否认上述独立诊断文件的安装。

## 仍未完成

返回的连接还没有交给现有预约器；其旧地址构造仍不能解决root跨UID认证，不应直接用于部署。
还需组合可信会话生命周期、预约、guard、媒体空闲、VoiceCall/UCM及PCM/MD ON-OFF-ACK，补正常MD owner释放。
新的权限与组件只能纳入新受控冷包，不能热加当前MM权限或重用旧单次冷恢复许可。

实机最终只读JSON仍与上阶段逐字一致：原boot/#303/v19/MM106065/MUX2877、故障lease/provider/运行权限不变，
IMS未注册/busy=1、WLAN唯一路由、无ccmni0、MD exception0；WirePlumber525/:1.5与旧jack helper527/hash不变，guard文件仍未安装。
本阶段没有ReserveDevice RequestName/RequestRelease、ALSA open/cset/播放、AT、复位、短信、拨号、IMS承载或普通数据测试。
**完整IMS/SMS/VoLTE/VoNR目标仍未完成，不能用身份或连接测试通过代替运营商注册验收。**
