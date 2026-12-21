# PECM30 可信桌面会话身份解析（2026-12-11）

## 实际状态

承接[媒体写入协调](pecm30-speech-media-guard-20261211.md)，新增只读 logind 身份组件。
本地与 ARM64 测试通过，并在目标手机上以当前 ModemManager 相同的权限实测成功。
**仅解析出可信活动桌面及其运行目录；未认证到用户总线、未预约声卡，更不代表 IMS 注册或语音可用。**

实机仍是原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、#303、v19、MM106065、MUX2877。
IMS 未注册，控制/承载 faulted，通知 busy=1，WLAN 为唯一路由，无 ccmni0。
最终设备/权限 JSON 与上一阶段逐字一致。没有重试故障会话、重启、清理租约、变更运行权限，
没有短信、拨号、音频播放、IMS 承载或普通数据测试；旧单次冷恢复许可不复用。

## 身份与生命周期

`scripts/pecm30-speech-session.c/.h` 使用调用者已有的可信 system-bus connection；构造不查询、不读取环境地址。
只有显式 resolve/check 才读取 logind。先固定 login1 唯一 owner，再由 bus daemon 验证其 UID0，所有后续查询发往该唯一名。

- 最多枚举128个会话，只接受唯一的本地、active、seat0、wayland/x11、正常 user class 会话。
- 核对会话 ID/UID、Leader、TimestampMonotonic、seat0.ActiveSession，并在交付前再次查询属性及 authority。
- 不硬编码 alarm/1000，不选择 SSH、manager 或 greeter；真正的 root 图形会话也可接受。
- `/run/user` 必须 root-owned 且无共享写权限；所选运行目录必须属于所选 UID、0700、非软链。
- 以 `O_PATH|O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW` pin 目录身份；不读取私有目录内容，不增加 DAC 权限。
- 比较 dev/ino/mode/uid/gid，不因普通 cache 创建导致的 size/mtime/nlink 变化误判失代。
- 会话关键属性、active seat、authority、总线连接变化后保留 fault，不自动重选；忽略 IdleHint 和无关 SSH 会话移除。
- 原线程/context 及操作 serial 约束所有完成；取消、超时及迟到回复不会完成后来的操作。

`dup_runtime()` 返回 CLOEXEC 的 O_PATH 副本及真实 UID，**不是 socket 或已认证的用户总线**。
快照明确区分 `runtime-validated=true` 与始终为 false 的 `socket-validated`、`transport-authenticated`、`audio-ready`。
组件不持有 modem scope/epoch，不生成音频或 MD 成功证明，也不关闭借来的 system bus。

## 实机权限与新阻碍

只读诊断器以 `CapEff/CapBnd=0000000000201000`、NoNewPrivs=1 运行，与当前 MM 相同。
实际解析到 session1、UID1000、Leader390、TimestampMonotonic10690752，并读回 O_PATH/CLOEXEC/UID 正确。
当前 MM 虽为 root，但没有 RAWIO、SETUID/GID、DAC_OVERRIDE/DAC_READ_SEARCH，不能据 UID0 假定拥有这些权限。

进一步只读实测确认：root 的 busctl、busctl --user 和 gdbus 直连 `/run/user/1000/bus` 均认证失败。
该 socket 由 UID1000 持有，SO_PEERCRED=(394,1000,1000)。**把可信地址交给旧预约构造并不能解决跨 UID 认证。**
因此下一步必须补真实按桌面 UID 认证的连接端，再接标准预约；不放宽用户总线 policy，不热加 MM capabilities。
若使用一次性降权子进程交付已认证 stream，必须先核对官方 GIO 的无二次认证接管行为并实测，不能假定可行。

## 部署边界与验证

本阶段确实安装了独立只读诊断器，并非“未部署任何软件”：
`/var/lib/pecm30-diagnostics/speech-session-20261211/session-inspect-d2d0f2e69ff7`，
SHA256 `d2d0f2e69ff7de4c9600964fda82541ea84de1978bd23adb404ba2dff89bb5ae`。
安装目录 root0700，按 SHA 命名且 O_EXCL，不覆盖运行插件；初版诊断器也保留在同目录。
没有部署新 MM 插件、内核、rootfs helper/tmpfiles 或更改服务。

- 3项 Python 测试包含8组真实私有 D-Bus C 测试，x86 ASan/UBSan 与 ARM64 QEMU 均通过。
- 覆盖选择/歧义/权限/目录身份、通知、authority替换/断连、超时/取消/迟到、context/dispose。
- UID0正向验证来自真实隔离 dbus-daemon；负向非root authority响应是明确 filter fixture，不能冒充真实跨UID连接测试。
- 旧 MM 5项以及 media-guard、reservation、prepare、transport 回归通过。
- ARM64 库及完整 MM 插件 Werror 通过，无未解析的 pecm30 内部符号；仅链接，未实例化身份组件。

候选库：`out/pecm30-speech-session-20261211/candidate-v1/libpecm30-speech-session.a`，
SHA256 `a59509199f755c066507ca8bfbbe54fe03769eba33f2acc372eac346aa9ef2cf`。
插件：`out/pecm30-speech-session-20261211/mm-candidate-v1/libmm-plugin-pecm30.so`，
SHA256 `19d5b9da80ea3812303abfd628cf2f5abf729b5d7030a5f79bd8295ed0bc92b8`。
证据目录：`artifacts/pecm30-speech-session-20261211/`。

仍缺跨UID认证、VoiceCall/UCM、完整 backend 组合、正常 MD owner 释放及新冷包的受控验证。
**IMS仍未注册，完整 SMS/VoLTE/VoNR 目标未完成。**
