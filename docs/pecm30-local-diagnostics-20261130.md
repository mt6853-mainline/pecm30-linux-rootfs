# PECM30 本地排查与诊断候选（2026-11-30 至 12-02）

**12-02 晚最新：PHY 输入初始化修正后，BusyBox 与现有 rootfs 的 ACM
均恢复；rootfs 进入 running、WLAN 获取 `.159`，连续 60 秒串口往返通过。
详见 [PHY 会话输入修正](pecm30-usb-phy-vbus-20261202.md)。以下是历史
失败阶段及当时结论；供电保留参数尚未移除，睡眠仍未验收。**

本轮先在主机上复现打包和测试流程的问题，再通过固定序列号
`PECM30TEST000001` 从 Android 临时启动候选镜像。没有执行真实 suspend。

**12-02 最新状态：获用户授权后已临时启动 trace2，随后按要求重建并重写
Linux rootfs，Android 64 GiB 保持不变。新 rootfs 首启仍未取得 ACM/SSH；
Android 只读取证确认新文件系统确已写入、曾被内核以读写方式挂载。
主机副本回放 journal 后已找回首启日志，确认 systemd 开始初始化。
随后获准自主测试，已启动独立 early USB v2、最小 systemd 和纯 RAM
BusyBox 对照，均未取得 ACM。v2 的可读 journal 前缀证明早期 gadget
已执行并拉起 D+。BusyBox 只增加 `regulator_ignore_unused` 后，用户
反馈暂未再黑屏、仍持续刷文字，但 ACM 仍缺失。随后用户指出 init
101/102 行报错；本地确认该 BusyBox 不支持 `--install`，原诊断包也未
提供 `/bin/sh`。已修正显式 applet 调用和 shell 链接并临时启动，仍无
ACM；用户确认屏幕已显示 `UDC state=not attached`。初版 BusyBox 对照
不能作为内核正常/异常的可靠证据，保留供电参数也不是完成的供电修复。
没有新增分区刷写、手工角色切换、音频或 RTC/suspend 操作。**

## 已确认的问题与修正

### 旧 peripheral DTB 没有包含供电补齐

`out/pecm30-debug-peripheral.dtb` 及其 `-wdt` 副本来自旧板级配置：

- IMU 缺少 `vdd-supply`、`vddio-supply`；
- VCN33 两路缺少 `2800000..3500000` 电压约束；
- USB 固定为 peripheral，与当前板级 DTB 的 OTG 策略不同。

`fix4/fix5` 使用了旧 peripheral 副本，`fix6` 则换回当前 OTG DTB。
两版之间同时改变了供电配置、USB 模式和 watchdog 属性，因此不能用
其连接差异单独判定某项 watchdog 改动的效果。

`build-pecm30-rootfs-boot.py` 现会检查两路 IMU 电源均引用 VIO18，以及
两路 VCN33 电压约束；缺失即停止打包，并在 manifest 记录源 DTB SHA256。
当前板级 DTB 通过检查，旧 peripheral 副本被拒绝。

### fastbootd 失败被无限重复上传

旧 runner 在 userspace fastbootd 中每几秒重复上传同一镜像，收到
`Unrecognized command boot` 后仍继续重试。

现先查询 `is-userspace`；若为 yes，执行 `reboot bootloader`。RAM boot
命令失败后直接停止，避免重复发送无效命令。设备选择使用完整序列号和状态。

### 睡眠测试可能在保护条件失败后继续

旧设备脚本在写入 `pm_test` 失败时清空变量，却保留 `MODE=mem`，后续
会进入真实睡眠路径。该行为已在本地以不可写的测试节点复现。

修正后的流程：

- 只接受明确的测试阶段；设置失败、读回不是预期阶段均立即退出。
- 保存并恢复方括号标识的原 `pm_test` 值。
- pm_test 通过 `/sys/power/state` 触发，使用内核测试延时，不依赖 RTC。
- 只有本次 `dmesg -W` 流中出现测试阶段延时记录且调用成功，才输出阶段 PASS。
- preflight 不再打开 `/dev/watchdog`；缺失任一路 IMU consumer 即失败，
  错误通过退出码返回。VCN33 是否启用按 use count 判断。
- 主机必须收到明确的 POWER/DEEP PASS；日志缺失、超时、阶段未通过都会停止。
  每次运行使用独立日志名，避免读到上一轮的 done 标记。

RTC 自检原来把所有 `mt6358-irq` 行及行中的硬件中断编号一起相加，其他
PMIC 中断也可能导致“通过”。现只统计 `mt6397-rtc` 行紧随 IRQ 编号的
CPU 计数；找不到子中断直接失败。已有闹钟不覆盖，失败时清理测试闹钟。
RTC 未通过时跳过 freeze 并拒绝真实 deep，仍可运行分级 pm_test。

### TOPRGU 日志和软件状态

旧 `Watchdog enabled` 是 probe 注册成功后无条件打印，并不证明
`WDT_MODE.EN=1`。`wdt_dev->parent` 本身就是 watchdog 平台设备，读取其
`of_node` 没有“多读了一层父节点”的问题。

诊断停狗路径已补齐 `clear_bit(WDOG_HW_RUNNING)`，使软件状态和实际停机
保持一致；否则 watchdog core 可能按“仍在运行”处理已停止的硬件。
注册日志改为 `Watchdog registered` 并显示 `hw_running`。
这项软件状态修正已通过本地 C 桩验证；没有据此宣称解决实机失联。

## 已排除的本地协议问题

通过目标 rootfs 的 systemd 262.2 生成器，在 QEMU 用户态运行后确认：
`systemd.debug_shell=ttyGS0` 能生成正确 TTYPath，且清除原 tty9 的条件；
serial-getty 的 mask 也正确生成。打包脚本现在随 `--debug-shell` 自动添加
该 mask。两个进程争用 tty 是待实机核实的可能因素，不能作为已证实的失联根因。

ACM 客户端在真实 Bash PTY 上完成命令、非零退出码和 25600 字节二进制
上传，回读内容一致。这只证明主机协议可用，不证明手机 ACM 端已经恢复。

另用现有脚本重新解析 2026-11-27 存档中的 regulator tree，两个 IMU
consumer 的直接父轨均为 VIO18；该存档里的旧 POWER FAIL 不能继续当作
当前供电绑定错误的证据。是否装载正确 DTB 仍应检查当前运行时数据。

## 验证产物

- 回归：`python3 scripts/test-pecm30-sleep-local.py -v`，16 项通过。
- 日志：`artifacts/pecm30-local-debug-tests-20261130.log`。
- 内核/DTB 构建：`artifacts/pecm30-local-debug-build-20261130.log`。
- 候选：`artifacts/boot-rootfs-desktop-localfix7-debug-20261130.img`。
- SHA256：`b4986379f07385049ad73e3903a7ca8b560db8dce21e2d8e7f5b5616b0f9f2d9`。
- 源 DTB SHA256：`ac01a15d2c24ec06cf3d902022c9bfe82f13d17b7931ec7ee74477c50a82e17f`。
- 解包目录：`out/verify-localfix7-20261130/`；kernel/ramdisk/DTB 哈希、供电
  配置、debug shell 参数、OTG 及默认 peripheral 策略均与 manifest 一致。

镜像不包含上述主机/设备测试脚本；使用时必须上传当前脚本，不能沿用
rootfs 上可能残留的旧版本。候选保持正常 OTG 配置，不写运行时 usb_role。

## 本次实机进展

Android ADB 已确认型号、完整序列号和 KernelSU root 可用。重启前已保存
dmesg；PSTORE 目录为空。归档位于
`artifacts/pecm30-localfix7-live-20261130/`。

随后 `is-userspace: no`，`fastboot boot localfix7` 返回 OKAY。初次等待
25 秒没有出现 ACM，原 WLAN SSH 地址也不可达。此时没有执行 preflight、
RTC alarm 或任何 suspend，不能把本次失联归因于睡眠测试。

该次启动后的排查计划是先确认屏幕停留位置。设备恢复 Android 或 rootfs 访问后，优先读取
PSTORE 和 Linux 分区上的 journal，区分启动停顿、USB 控制器未 probe、
gadget 服务失败或单纯网络未恢复，再继续分级睡眠验证。

## 再次启动与持久日志取证

设备恢复 Android 后，以 `ro,noload` 挂载 Linux 分区并取回当前
`system.journal`；PSTORE 仍为空。记录保存在
`artifacts/pecm30-localfix7-retry-20261130/`。

该 journal 对应 13:22 的 `fix6` 启动，显示 debug shell 在约 5.41 秒
启动时 `/dev/ttyGS0` 尚不存在，连续报 `208/STDIN`，随后约 5.51 秒触发
`start-limit-hit`。这证实存在调试 shell 的启动时序问题；前述 QEMU
生成器检查只能确认配置生成正确，不能排除 TTY 出现过晚导致的运行时失败。
此证据仍不足以解释全部 USB/WLAN 失联现象。

`--debug-shell` 现同时通过 systemd credential 注入 drop-in：

```ini
[Unit]
StartLimitIntervalSec=0
[Service]
RestartSec=1s
```

这样 TTY 未创建时每秒重试，不会提前耗尽启动次数。目标 rootfs 的
systemd 262.2 生成器已在 QEMU 下验证该 drop-in 生效。

新候选为 `artifacts/boot-rootfs-desktop-localfix8-debug-retry-20261130.img`，
SHA256 `010d4b9ddeeb220c2e91095a66259be14d512989bd2727c4dd5d16ff504f9b3a`。
已通过固定序列号在非 userspace fastboot 中执行 `fastboot boot` 并返回
OKAY；初次 25 秒观察未出现 ACM，也尚未确认 WLAN/用户态恢复。未执行
RTC 或睡眠测试，当前仍以恢复调试通道和启动日志为先。

## 旧内核对照结果

`artifacts/boot-rootfs-black-screen-oldkernel-control-20261130.img` 的 kernel
取自 fix1；与 fix8 相比，cmdline、DTB、ramdisk 和 kernel config 哈希均
相同，仅 kernel 不同。SHA256：
`56ab98127f1e9d4ee289fd31c3df5fd2e2339e52f77653f3cbf753c0a2b11380`。

该镜像临时启动返回 OKAY，初次 25 秒没有出现 ACM；用户反馈先有启动文字，
随后黑屏。这不支持把问题简单归因于最新 TOPRGU 软件状态修正，也不能
仅凭黑屏认定内核停止。用户已明确当前重点是 ACM，不继续扩展显示排查。

## USB 启动链的本地核对

重新对照 fix6 的 journal 和本地 MTU3 源码，确认：

1. `ssusb_gadget_init()` 经 `mtu3_gadget_setup()` 调用
   `usb_add_gadget_udc()`，成功后才进入 `ssusb_host_init()`。
2. journal 已有 `xHCI platform device register success...`，说明这次
   启动到该点时 UDC 曾注册成功，并非始终未 probe。
3. 后续 role-switch 初始化仍可能失败并清理 gadget；日志没有覆盖完整
   后续过程，不能断言 UDC 一直存在，或当时数据角色已经正确。
4. 普通 gadget 服务默认要等 basic/sysinit 依赖完成，并有
   `After=systemd-udevd.service`；现有持久日志窗口中没有该服务的启动或
   bind 记录。debug shell 提前失败是已证实的时序问题，gadget 服务究竟
   没被运行、初始化失败还是 bind 后没有枚举，仍待新的启动日志区分。

UDC 注册和物理 USB 枚举是两层状态。OTG 代码在选择实际数据角色之前
注册 gadget；不能由 PC 端 `lsusb` 为空直接推出“TCPC 使 UDC 未注册”。
当前 build 未启用 `CONFIG_DYNAMIC_DEBUG`/`CONFIG_DYNAMIC_DEBUG_CORE`，
单加 `dyndbg=` 不会让现有 MTU3 `dev_dbg()` 生效。

## 早期 gadget 诊断，不依赖预先更新手机脚本

`build-pecm30-rootfs-boot.py --early-usb` 通过 cmdline credential 向目标
systemd 注入临时 drop-in，使现有 gadget 服务在 configfs 挂载后、
`sysinit.target` 前执行，不再等待 udev/basic；保留正常关机时的停止顺序。
这是 trace2 的原设计意图；12-02 的有效依赖检查证明其中 `After=`
不能清除 udev 依赖，实际仍会等待 udev，修正见本文末尾。
诊断模式用 `/bin/bash -ex` 执行手机上已有的 gadget 脚本，把逐步执行
记录发送到 journal 和 console。这样即使暂未部署新的 overlay，也能
看到函数创建、UDC 查找或绑定在哪一条命令失败。

此选项只用于诊断，没有永久修改服务顺序，没有添加 `/init` 或 BusyBox
启动路径，也没有修改 OTG、默认 peripheral 或运行时 USB 角色策略。
若 early gadget 恢复枚举，说明晚启动依赖是重要线索，但还需排除时序改变
掩盖内核问题；若没有恢复，trace 可进一步区分函数/控制器/bind 失败。

准备的最终本地候选：

- `artifacts/boot-rootfs-acm-early-trace2-20261201.img`
- SHA256：`7f2391ec5aa5e8d69c8caccb20eb65da73b8a13942b017c61159177bc9ec1ce7`
- cmdline 920 字节，使用 `multi-user.target`，不启动桌面。
- kernel 与 fix8 相同；源 DTB SHA256 仍为
  `ac01a15d2c24ec06cf3d902022c9bfe82f13d17b7931ec7ee74477c50a82e17f`。
- boot header 与 DTB cmdline 一致，kernel/ramdisk/DTB 哈希与 manifest
  一致，ramdisk 仅含固件，均已解包验证。
- `scripts/pecm30-acm-boot-preflight.sh` 默认候选已更新，但本轮没有运行。
- 构建与核验日志：`artifacts/pecm30-acm-early-trace2-build-20261201.log`、
  `artifacts/pecm30-acm-early-trace2-verify-20261201.log`。

此前的 `boot-rootfs-acm-early-gadget-20261130.img` 仅调整启动顺序、没有
强制执行 trace；`boot-rootfs-acm-early-trace-20261201.img` 是补齐关机
排序前的中间产物。均未实机验证，下一次诊断使用上述 trace2。

## overlay 阶段日志与主机选择保护

`rootfs/archlinuxarm/usr/local/sbin/pecm30-usb-gadget` 增加 configfs、
identity、ACM/ECM 创建、函数链接、等待 UDC、绑定等阶段日志；失败时记录
阶段、退出码、UDC state/driver 和只读的 USB role。已有 gadget 处于 bound
状态但缺少 ACM 函数或配置链接时不再误报成功。成功日志只称 bound，
不把它当作 PC 已完成枚举。

**上述 overlay 新脚本尚未部署到手机，也不在 firmware-only ramdisk 中。**
trace2 使用的仍是手机现有脚本；不能把 overlay 本地测试结果当成手机
已经运行新版日志。下次能访问 rootfs 时再部署。

另发现主机 runner 原来仍固定等待 `/dev/ttyACM0`，若连接别的手机可能
误选。现 ACM 客户端和 runner 按 USB serial 精确选择
`PECM30TEST000001`，不依赖 VID/PID 或 ACM 编号。显式 `--port` 也校验
serial；找不到目标或同 serial 对应多个端口时拒绝自动发送命令，符号链接
与实际路径会去重。这是主机选择保护，不解释手机完全不枚举的根因。

本地验证：

- `python3 scripts/test-pecm30-usb-gadget.py -v`：19 项通过，包括目标
  systemd 262.2 生成器的 QEMU 验证、host systemd 排序检查及误选设备保护。
  排序模型仅把 ExecStart 替换为主机 `/bin/true`，不执行真实 gadget。
- `python3 scripts/test-pecm30-sleep-local.py -v`：16 项通过，含 Bash PTY
  协议/上传、pm_test 失败闭锁、RTC 计数、fastbootd 和 TOPRGU 状态测试。
- Bash 语法、Python 编译、`git -C linux diff --check` 均通过。
- 日志：`artifacts/pecm30-usb-local-tests-20261201-v3.log`、
  `artifacts/pecm30-sleep-local-tests-20261201.log`。

未操作设备、未改变 USB 角色、未做 RTC 或 suspend。后续允许实机操作时，
若 Android 可访问，先以 `ro,noload` 读取 Linux 持久 journal/PSTORE；
再临时启动 trace2 观察枚举及阶段日志。调试通道稳定后才恢复分级睡眠测试。

## 12-02：实际 rootfs 依赖与 PSTORE 取证缺口

对 staging rootfs 的实际服务文件运行：

```sh
systemd-analyze --root="$PWD/out/pecm30-rootfs/staging" \
  --generators=no --man=no verify multi-user.target pecm30-usb-gadget.service
```

返回 0，没有静态排序环或缺失可执行文件错误。这只核对本地 staging 和
静态依赖，不代表手机 rootfs 与其完全相同，也不能排除运行时卡在某个 job。
`systemd-tmpfiles-setup-dev-early`、sysusers、udevd 和 sysinit 是普通
gadget 服务前面的依赖链，已有 journal 窗口在这段初始化期间结束；没有
证据把其中某个服务单独认定为根因。early USB 候选继续用于绕开该依赖链取证。

还发现 `scripts/pecm30-pstore-fetch.sh` 只复制 `/sys/fs/pstore`，遗漏
`/var/lib/systemd/pstore`。目标 systemd-pstore 默认 `Storage=external`、
`Unlink=yes`，会把记录归档到该目录后移除 live 节点。因此 `/sys/fs/pstore`
为空不能说明前次启动未到 PSTORE 初始化。fix6 journal 本身已有 ramoops
backend 注册成功的记录。该事实也不意味着失联时的记录一定仍可找回。

修正后的 collector：

- 同时读取 live 记录和 systemd archive；archive 保存为
  `systemd-pstore.tar`，保留原目录结构且不在本地解包。
- 任一路读取失败仍尝试另一来源，但整体返回失败；不把权限/传输错误
  误报为没有记录。未完成的传输保留为 `.partial`，不冒充完整证据。
- 不删除远端记录，不更改 USB 角色；空目录不再被解释为启动未到某阶段。

此前 Android 只读取证索引只覆盖 `/var/log`，**还没有核查该 Linux
分区的 `/var/lib/systemd/pstore`**。下次 Android 可访问时，应先在
`ro,noload` 挂载点下检查这一目录，再决定是否继续重启。不要为了找日志
先启动更多镜像，避免旧证据被后续启动覆盖或归档。

新增 `python3 scripts/test-pecm30-pstore-fetch.py -v`：7 项通过，覆盖
live 空但 archive 有数据、两者并存、两者皆空、索引失败及部分传输失败。
测试使用假的 SSH 端点，没有连接设备；日志为
`artifacts/pecm30-pstore-local-tests-20261202.log`。与此前 USB 19 项、睡眠
保护 16 项合计 42 项；没有新增实机 RTC 或睡眠结论。

## 12-02：启动复测与干净 rootfs 重装

16:06 在固定序列号、`is-userspace: no` 下临时启动 trace2，boot 命令
返回 OKAY。初次 65 秒未出现目标 ACM，旧 WLAN 地址 `.145` 不可达；
主机只看到 fastboot USB 断开，没有随后重新枚举的记录。用户反馈有文字，
稍后黑屏。这些现象本身不能证明发生 reset。归档：
`artifacts/pecm30-acm-early-trace2-live-20261202-160610/`。

用户随后明确要求干净重装 rootfs。经 fastboot 重新核对：

- `linux`：`0xb217f8000`，47,806,644,224 字节；
- `userdata`：`0x1000000000`，仍为 64 GiB；
- bootloader 已解锁。只执行 `flash linux`，没有改 GPT，没有写
  boot/recovery/boot0/boot1/mcupm_2。

新 rootfs 从已记录 SHA256 的原始 Arch Linux ARM base 解包，使用官方
签名缓存离线重放 641 个包，最终包名/版本列表与原构建快照逐行一致；
这是干净重建，不是把旧手机文件系统打包，也不是更新到最新滚动仓库。
重新构建/安装了匹配当前 kernel 的模块；修正 builder 只接受 loadable
Panfrost 的过时检查，当前 GPU 已 built-in，改为核对 `modules.builtin`。

新系统包含当前 overlay 的 gadget 阶段日志、固件和硬件配置。只恢复旧
Wi-Fi 连接与 alarm 的 authorized public keys，没有恢复旧 systemd 服务或
桌面状态。为继续维护保留 alarm 的免密 sudo，已用 visudo 核对。
旧停狗服务和所有 systemd sleep targets 均 mask，并明确设置
`RuntimeWatchdogSec=off`、`RuntimeWatchdogPreSec=off`、`IdleAction=ignore`。

取证也发现旧系统的 `pecm30-watchdog.service` 与对应脚本实际都是
0 字节，因此不能把“仓库旧脚本会 open watchdog”直接当成旧系统本次
失联的原因；新系统屏蔽它属于消除重装后的风险。

安装产物：

- 目录：`out/pecm30-clean-rootfs-20261202/release/`。
- raw ext4：7,516,192,768 字节（7 GiB），SHA256
  `5a89a45a9fead5867638f58229176881330d9972d771405de93e86cf195d2c41`。
- sparse SHA256：
  `4e3b7bddce9b11b809d9bf4c81f1570d7a266565b4f12649a50805e98f34434d`。
- ext4 UUID：`f9ac58b7-310d-4739-af3f-c9f462db77a9`。
- e2fsck 五阶段、sparse 逻辑大小、全套 SHA256 和签名包安装校验通过。
- `fastboot -S 120M flash linux` 共 40 块全部 OKAY，耗时 140.746 秒；
  写后 Android userdata 容量仍为 64 GiB。未做整分区读回 SHA256 验证。
- Linux 分区仍约 44.52 GiB，当前文件系统只有 7 GiB，尚未扩容。

镜像含已恢复的私有 Wi-Fi profile，文件/发布目录按私有权限保存，不能
把它当作可公开分享的通用发行镜像。日志、安装状态及受限备份位于
`artifacts/pecm30-clean-rootfs-20261202/`；大 journal 传输曾中断，明确
标记为 `.incomplete.tar.zst`，另保存并核验了小型关键文件 tar 和当前
8 MiB journal，不能把不完整备份当作已完整保存旧日志。

17:06 临时启动
`artifacts/boot-rootfs-clean-reinstall-debug-20261202.img`，SHA256
`ec921aafd0759117d83cf7269c1a8a8f7c4420c828c0d1ffc8a58bc068a10a89`。
先强制文本目标、early USB 和 debug shell，带固定 serial 参数；boot 命令
返回 OKAY，120 秒内仍未出现目标 ACM，旧 IP 的 SSH 也不可达。
没有启动 KDE，没有运行 RTC、pm_test 或 suspend。

用户恢复 Android 后，以 `ro,noload` 挂载 Linux，确认新 UUID 和新安装
标记均正确。可见的 journal/pstore 目录为空，machine-id 长度为 0。
但随后直接读取超级块确认 mount count 从 0 变为 1、挂载时间已更新，
且 incompat flags 从 `0x22c2` 变为 `0x22c6`（需要 journal recovery）：
**内核至少已挂载新根分区，不能简单说没有读到 rootfs；也不能凭未回放
视图中日志为空就认定 systemd 从未执行。**

正只读复制 Linux 文件系统，准备在主机副本回放 ext4 journal；不对手机
分区执行恢复或修复。Android 当前 live PSTORE 和 `/proc/last_kmsg` 均空。
Android boot reason 为 PowerKey，用户已手动重启，不能用它追认 Linux
是否曾自行 reset。

新启动镜像已实际解包：ramdisk 仅含 32 个目录/固件/符号链接条目，
没有 `/init`、BusyBox、systemd 或自动睡眠/reset 脚本；内核的
`CONFIG_INITRAMFS_SOURCE` 也为空。使用的是直接挂载 ext4 后执行
`/sbin/init` 的路径，不是 BusyBox 救援启动。

rootfs 新增 6 项回归通过（含 built-in GPU 元数据、离线缺失签名/版本
不符闭锁及真实 rootless 镜像测试）；USB 19 项、睡眠保护 16 项、PSTORE
7 项也重新通过。rootless 安装期间 tmpfiles 对绑定的主机 dev/sys 节点
chown 受限，相关 hook 报告已保留；没有绕过包签名、没有修改主机设备权限。

## 12-02：本地 journal 回放与 early USB 排序修正

通过固定 serial 的 Android root ADB，只读复制了 Linux 文件系统的前
7,516,192,768 字节，逐个 64 MiB 分块检查长度。原始快照受限保存为
`artifacts/pecm30-clean-rootfs-20261202/private/linux-after-first-boot.ext4.img`，
另存 SHA256；不是整个 44.52 GiB 分区的校验或备份。

对主机上的独立工作副本运行 `e2fsck -E journal_only -y`，返回 0。
**未在手机上执行 journal recovery、fsck 或读写挂载。** 回放后
machine-id 与 8 MiB `system.journal` 均出现，`journalctl --verify` 通过。
这也证实先前 `ro,noload` 视图不能用于判断用户态未执行。

恢复的 862 条记录属于新 rootfs 的首次启动：

- boot ID：`4c709497c5724b6bb4d66771f7714129`；
- 内核成功挂载新 UUID，执行 `/sbin/init`；systemd 262.2 已读取两个
  cmdline credentials，并排入 Multi-User System 启动事务；
- configfs、根文件系统 remount、模块加载、随机种子和 sysctl 已完成；
- debug shell 首次尝试仍早于 `ttyGS0`，报 `208/STDIN`；持久窗口里
  没有 gadget 启动或 bind 记录；
- 最后条目在单调时间约 5.595 秒，报告向持久 journal 刷入 857 条记录；
  此前有 `Starting User Database Manager`。**日志截止位置不等于实际
  卡死位置，不能据此认定 userdbd、journald 或某个内核驱动是根因。**
- pstore archive 仍为空，没有找到 panic、自动睡眠或自动 reset 的证据。

完整解码日志为 `artifacts/pecm30-clean-rootfs-20261202/recovered-first-boot.log`。

进一步用主机 systemd 262.2 的 `--test --system` 加载 trace2 的实际服务
与 credential drop-in，确认有效 `After` **仍包含** `systemd-udevd.service`。
`systemd.unit(5)` 明确说明依赖项在 drop-in 中只能增加，空 `After=` 不会
清除原依赖。此前测试只检查生成内容及静态合法性，漏检了实际排序。
这解释了“early USB 为什么仍在等待 udev”，但还不解释整个系统失联。

`--early-usb` 现改用 `systemd.extra-unit.pecm30-early-usb.service` 注入
独立完整 unit，显式禁用默认依赖；只在 configfs 之后、sysinit 之前运行
现有 gadget 脚本，同时 mask 普通 gadget unit，避免两套服务并发绑定。
仍使用正常 OTG/default peripheral，不写 `usb_role`，不打开 watchdog。
生成器及有效依赖回归确认新服务不再 After udev/basic/sysinit；USB 19 项
回归通过。有效依赖记录为 `early-usb-v2-effective-ordering.txt`。

新候选：`artifacts/boot-rootfs-clean-early-usb-v2-20261202.img`，SHA256
`0d056db7a33a6003289624a061f7807d1cdcde897e1d8332a9f99d839e2a1280`。
cmdline 1171 字节；kernel、源 DTB 和仅固件 ramdisk 均保持不变。
**仅完成本地构建和回归，未临时启动、未刷写。** Android ADB 已读取，
当前保持 Android，不再擅自重启、重刷或尝试睡眠。

## 12-02：获准自主测试后的分层对照

用户随后明确允许自行测试。各镜像均通过完整 serial 核对，在
`is-userspace: no` 下仅执行一次 `fastboot boot`；本阶段没有 `flash`、
GPT 修改、睡眠、音频播放或 USB 角色写入。

| 对照 | 临时启动时间 | 结果 |
| --- | --- | --- |
| early USB v2 + multi-user | 17:48:51 | 无 ACM，旧 WLAN IP 不可达 |
| 只启动 early USB 和 debug shell 的 systemd | 17:58:47 | 120 秒无 ACM；普通 sysinit/udev/NetworkManager 不进入初始事务 |
| 纯 RAM BusyBox + ACM | 18:10:12 | 120 秒无 ACM；用户反馈仍黑屏 |
| 同一 BusyBox，仅增加 `regulator_ignore_unused` | 18:16:47 | 120 秒无 ACM；用户反馈目前不黑屏、文字持续快速刷新 |
| 上一对照再只增加 `loglevel=4` | 18:26:08 | 已启动，等待低日志画面的阶段信息；主机仍未取得 ACM |

用户确认中途回 fastboot 是手动重启，不是系统自行回退。短暂出现的
同 serial `0e8d:201c` 也不能单独作为 reset 证据。历史成功系统含
`regulator_ignore_unused`，而 regulator core 在 late init 后约 30 秒
清理未使用电源。因此该单参数对照有诊断价值，但还没有定位是哪条供电，
更不能用全局保留电源代替最终 consumer/supply 修复。

Android ADB 恢复后，先以 `ro,noload` 读取了现有 journal 和 pstore archive，
再继续启动 BusyBox，归档在
`artifacts/pecm30-busybox-usb-live-20261202-180800/`。没有在手机上做文件
系统恢复。新可读 boot ID 为 `b657abc1e25a425dbffe08f69ada78a9`，对应
17:48 的 v2：

- 出现 `Starting PECM30 early USB` 与 `Finished PECM30 early USB`；
- 内核出现 `gadget (high-speed) pullup D+`，寄存器为
  `misc=0x80000000, devctl=0x81, u2ctrl=0x18c8`；
- 这证明排序修正已实际执行，不能再把本次无 ACM 归因于 gadget 服务
  完全没启动；但绑定和拉起 D+ 不等于主机已完成物理枚举。

**最新 `system.journal` 的完整 `--verify` 未通过，报对象 hash 错误；
只将其可读前缀作为阶段证据，不声称取得完整启动日志。** 旧归档
`system@….journal~` 验证通过。强制重启、未回放视图或未完成落盘均可能
影响日志完整性，不能凭这个错误认定存储硬件损坏或已经找到内核根因。

纯 BusyBox 镜像保留相同 kernel、源 DTB 和早期固件，只增加静态 BusyBox
及小型 `/init`；它不挂载任何块设备，不启动 systemd、SSH、网络服务，
不打开 watchdog。只创建 ACM 并等待内核正常角色策略，不写 `usb_role`。
构建和排查方法见
[BusyBox USB 对照](pecm30-busybox-usb-diagnostics-20261202.md)。

USB 本地回归现为 27 项，新增完整 multi-user/最小 systemd 事务检查、
BusyBox 镜像解包及纯 ACM/安全约束检查；rootfs 6 项仍通过。它们不能
替代真机 ACM 验证。后续先确认屏幕上的 PID 1/存活/UDC 状态，再修
实际 VBUS/PHY/TCPM 或供电问题；不继续重复重装 rootfs。

### BusyBox init 构造错误与修正版实测

低日志版本中用户看到 init 101/102 行报错，对应当时的 `sleep` 与
`cat`。本地实际执行该静态 BusyBox 的 `--install -s` 返回 127：
`--install: applet not found`。原诊断包没有 `/bin/sh`，却依赖未启用
的 installer。这是新增诊断脚本的错误，不能把快速报错当成内核卡死
或驱动日志洪泛，不能拿初版试验作合格的用户态排除实验。

已在构建时直接加入 `bin/sh -> busybox`，移除 installer 依赖；所有
外部命令均显式调用 `/bin/busybox APPLET`，包含 proc 挂载之前的
bootstrap。关键 API 文件系统挂载失败会报告 `BOOTSTRAP FAILED` 并
低频等待，不进入错误忙循环。

新增解包后 rootless chroot + AArch64 BusyBox/QEMU 的烟雾检查，在没有
`/proc`、没有 installer 的镜像目录里，通过 `/bin/sh` 执行显式
mkdir/sleep/printf。该检查不是完整内核启动。27 项 USB 回归再次通过。

修正版：`artifacts/boot-busybox-usb-bootstrapfix-20261202.img`，SHA256
`1c3e24dd60f2ff4fb7c7646070b662b1f751d60a74f35d9f72f009295b8dc5da`。
18:42:36 临时启动返回 OKAY，120 秒无 ACM。用户随后明确读到屏幕
`UDC state=not attached`，说明 init 状态循环和 UDC sysfs 可访问，
但它本身还不能证明 gadget 已成功绑定。后续区分绑定结果、角色和
VBUS/PHY/TCPM 连接检测，不再把整个用户态未执行当作唯一假设。

kernel、源 DTB、正常角色策略未改；保留供电诊断参数和低日志等级。
归档：`artifacts/pecm30-busybox-bootstrapfix-live-20261202-184236/`。

随后用户确认当前看到 `role=device`，但没有看到开机时一次性输出的
`ACM bound`；它可能已经滚出画面，因此不以此断言绑定成功或失败。
已准备定时状态版 `boot-busybox-usb-status-20261202.img`，将 `phase`、
configfs `bound UDC`、Type-C 角色和 power_supply online 纳入循环。
新增测试覆盖 ACM 创建失败时保留准确 phase 且不误报绑定；USB 回归
现为 28 项通过。没有更改内核功能或尝试强制 VBUS/角色。

### 最新实机反馈与附着层诊断

用户进一步抄回 `phase=bound`、`bound UDC=11201000.usb`，但
`UDC state=not attached`。软件角色为 device，Type-C 角色为 device/sink，
charger online=1、TCPM online=0。后者取自 `vbus_charge`，不能等同于
原始 VBUS 检测；默认角色也不能代替 partner 建立证据。连接为 A→C 直连。
现已明确 gadget 绑定完成而主机未枚举，不再归因于 init 根本没有执行。

TCPC GPIO9 改低电平 IRQ 的单变量对照两次启动仍无 ACM，尚未定位根因。
最新 RAM init 仅增补 partner、TCPC IRQ 计数与 TCPM debugfs 日志缓存，
已从精确 serial 的 bootloader fastboot 临时启动，未刷分区或强切角色。
32 项 USB 和 6 项 rootfs 本地检查通过。镜像、哈希、证据路径及判读见
[BusyBox USB 对照](pecm30-busybox-usb-diagnostics-20261202.md)。
