# PECM30 纯 RAM BusyBox USB 对照

日期：2026-12-02。目标 serial：`PECM30TEST000001`。

**最新：补齐 MT6853 PHY 的 VBUS/AVALID/SESSEND 输入选择位后，
BusyBox 和 rootfs 的 ACM 均恢复，详见
[PHY 会话输入修正](pecm30-usb-phy-vbus-20261202.md)。下文保留此前失败对照，
Type-C partner absent、全局保留电源参数及睡眠验证仍未闭环。**

## 目的与边界

将 KDE、systemd、原 rootfs 和磁盘挂载从启动路径中移除，区分用户态
初始化、板级供电和 USB 枚举问题。仅临时启动，不能把测试镜像刷入
boot/recovery；不改 GPT，不写 USB 角色，不测试音频或睡眠。

镜像使用现有 kernel、当前正常 OTG/default peripheral DTB，以及与
rootfs 镜像相同的早期固件。ramdisk 中的用户态只有静态 BusyBox 与
`scripts/pecm30-busybox-usb-init`，无 systemd、动态库、SSH 或 TCP shell。
`rdinit=/init` 直接进入 RAM 根目录，不设置 `root=`，不挂载 Linux 或
Android 分区。`--root-partlabel linux` 仅供现有打包接口记录目标信息。

`/init` 挂载 devtmpfs/proc/sysfs/configfs/debugfs/pstore，在 RAM 中写
阶段日志，只创建一个 ACM function。serial 从 DT 或 cmdline 读取，
缺失或非法即拒绝创建；不以随机身份冒充目标。它不设置 Wi-Fi，未出现
SSH 是预期行为。

调试串口是无认证 root shell，仅用于本机维护，不应作为普通发行镜像。

## 构建

```sh
python3 scripts/build-pecm30-rootfs-boot.py artifacts/boot-busybox-usb-example.img \
  --root-partlabel linux --busybox-usb \
  --cmdline-extra 'androidboot.serialno=PECM30TEST000001 regulator_ignore_unused loglevel=4'
```

输出必须使用新文件名。builder 会检查 BusyBox 是 AArch64 静态 ELF，
以及 configfs/ACM 必须 built-in；`--busybox-usb` 不允许与 systemd 启动
选项混用。源码 DTB 不会被原地修改。

已构建对照：

| 文件（均在 `artifacts/`） | SHA256 |
| --- | --- |
| `boot-busybox-usb-only-20261202.img` | `5394fc1372d532dbb5195c5dd1fb12a71c1eb66e1dc793d6b43f8fd132b1f6fb` |
| `boot-busybox-usb-keep-regulators-20261202.img` | `de1c5414410a699abf314f37a648cb153c220317f4e30b6afc828ba8342e09d4` |
| `boot-busybox-usb-keep-regulators-quiet-20261202.img` | `ad6705fd1a1dfa80efbfa252e7a6b45d0aa5cbfb4fe48165f2c45ae37252330b` |

**上述三个初版镜像存在 init 构造错误，只保留作证据，不再用于测试。**
三者的 kernel、源 DTB 和 ramdisk 哈希相同。第二个只比第一个多
`regulator_ignore_unused`；第三个再只多 `loglevel=4`。这是暂时保留
LK 电源状态的定位对照，不能视为供电补齐已经完成。

当前修正版：`artifacts/boot-busybox-usb-bootstrapfix-20261202.img`，SHA256
`1c3e24dd60f2ff4fb7c7646070b662b1f751d60a74f35d9f72f009295b8dc5da`。
实际 BusyBox 没有启用 `--install`，而初版缺少 `/bin/sh`；用户随后
看到 init 101/102 行错误。现已直接加入 `bin/sh -> busybox`，所有外部
命令显式经 `/bin/busybox` 调用，关键挂载失败明确报告并等待。不能拿
初版对照推断内核一定正常或已经挂死。

## 屏幕与串口判读

正常情况下屏幕会先显示：

```text
[pecm30-busybox] PID 1 ready; ...; rootfs is RAM only
[pecm30-busybox] creating ACM gadget; serial=PECM30TEST000001
[pecm30-busybox] binding UDC 11201000.usb
[pecm30-busybox] ACM bound; waiting for host enumeration
[pecm30-busybox] starting USB serial shell
```

之后每约 10 秒输出 `alive`、只读 `role` 和 `UDC state`。默认内核日志
可能淹没这些行，因此提供仅降低控制台日志等级的第三个对照；完整
kernel ring buffer 仍保留，未屏蔽内部日志生成。

- 没有 `PID 1 ready`：不能先断言 gadget 脚本已经运行。
- `ACM bound` 后 `not attached`：绑定不等于枚举完成，继续核对 VBUS、
  PHY、TCPM 和主机连接；禁止为了试错直接强切 `usb_role`。
- 持续 `alive`：至少说明 PID 1 与调度仍在推进，不能只凭无 ACM 说
  整个内核已经挂死。
- 黑屏或画面不再滚动：不等同于 panic/reset，应结合阶段信息判断。

串口验证必须按固定 serial 选择，不依赖 VID/PID 或 `ttyACM0`：

```sh
python3 scripts/pecm30-acm-run.py --serial PECM30TEST000001 --wait-port 120 \
  --command 'cat /proc/uptime; cat /proc/mounts; cat /run/busybox-usb.log; dmesg | tail -100'
```

若无 ACM/SSH，不能远程读取 RAM 日志或重启。恢复到 Android/fastboot
需要物理按键；不要因此反复刷 rootfs。

## 当前结果

初版未取得 ACM，用户反馈曾黑屏；保留 regulator 后暂不黑屏，但随后
低日志版本暴露 init 报错，因此初版不是有效的内核隔离证据。回 fastboot
由用户手动完成，不是已证实的自动复位。

修正版已临时启动，120 秒仍无 ACM。用户确认屏幕显示
`UDC state=not attached`，说明 init 状态循环与 UDC sysfs 可访问；
绑定结果、角色和 VBUS 检测仍需进一步核查，不能标记 USB 或供电修复完成。

`python3 scripts/test-pecm30-usb-gadget.py -v`：当前 32 项通过；
`python3 scripts/test-pecm30-rootfs.py -v`：6 项通过。
USB 测试还包含解包后、没有 `/proc` 的 rootless chroot 烟雾检查，
通过 `/bin/sh` 运行 AArch64 BusyBox 的显式 applets，不依赖 installer。

为避免一次性的 `ACM bound` 已滚出画面，另准备
`artifacts/boot-busybox-usb-status-20261202.img`，SHA256
`d4868f71e71a8f7f5255a0c10347d47c718ad3c5829b4d8720d5cced8d347902`。
每约 10 秒重新显示 `phase`、configfs 的 `bound UDC`、UDC state、
软件角色、Type-C 数据/供电角色和 power_supply 的 online。新增信息
只读，不访问 TCPC 控制寄存器，不改变角色；没有改变 kernel 和源 DTB。
未绑定显示 `bound UDC=none`，不再要求用户记住开机首屏。

### 已确认绑定，但没有主机枚举

用户从状态版读回同一轮完整信息：

```text
phase=bound
bound UDC=11201000.usb
role=device
UDC state=not attached
data_role=device
power_role=sink
mt6360.chg.3.auto online=1
tcpm-source-psy-mt6360-tcpc.6.auto online=0
```

这证明 PID 1、sysfs/configfs 和 gadget 绑定均已运行，不能再将问题
归因于用户态完全没有启动。充电器检测到供电不等于 USB MAC/PHY 已
取得有效会话。TCPM 的 `online` 来自 `vbus_charge`，并非 TCPC 原始
VBUS 检测位；默认 sink/device 角色也不证明已有 Type-C partner。
用户确认电脑到手机为 **USB-A → USB-C 直连**；没有要求换线或强切角色。

### TCPC 低电平 IRQ 单变量对照

板级 `PD_IRQB` 从 GPIO9 下降沿改为低电平，编译 DTB 的 `interrupts`
从 `<9 2>` 变为 `<9 8>`。MT6360 ALERT 在挂起时保持低电平；同仓库
`mt8395-radxa-nio-12l.dts`、`mt8395-genio-common.dtsi` 的同芯片也使用
低电平。此前 GPIO9 启动时已低、漏下降沿的记录提供了诊断依据，
但这项更改尚未证实修复当前问题。

`boot-busybox-usb-tcpc-levelirq-20261202.img` 的 SHA256 为
`4d96fe916776d115840f0138701b3e76976898e1cb4f6b6946b86ba7ca8a1374`。
仅源 DTB IRQ 改变，kernel、config、ramdisk、cmdline 均不变；OTG、
default peripheral 和连接器 dual role 保持不变。19:57、20:05 两次
临时启动均返回 OKAY，随后 120 秒未取得 ACM。用户称屏幕提示看起来
未变，但没有取得本轮完整数值，不将上一版数据冒充本轮读回。
构建与 DTB diff 见 `artifacts/pecm30-busybox-tcpc-levelirq-20261202/`。

### 增加 Type-C 附着与 TCPM 状态取证

最新候选 `boot-busybox-usb-linkdiag-20261202.img`，SHA256：
`f477f6b048b8b3780af068ae8d80986f6f929b248b6f82312cd7359ae3ec9505`。
在同一个低电平 IRQ 对照上只更新 RAM init 诊断：定时显示
`port0 partner=present/absent`、TCPC IRQ 原始计数行、TCPM 最近四条日志。
没有 Type-C port、IRQ 行或 debugfs 时明确显示 unavailable，不冒充零。

TCPM debugfs 的读取会推进其日志游标，因此先将读取内容缓存到 RAM，
保留最近 256 行；即使下一轮内核没有新日志，也重显缓存尾部，方便拍照。
不读写 TCPC 控制寄存器、不操作角色、电源或块设备。源 DTB、kernel、
config、cmdline 与上一版相同；打包后 DTB 的 initrd-end 随 ramdisk
大小更新，不要求成品 DTB 哈希相同；成品 DTB 反编译比较确认只有
initrd-end 改变。20:17:36 的临时启动返回 Booting OKAY，90 秒未枚举
目标 ACM，屏幕上的新增附着诊断尚待读回。本轮日志：
`artifacts/pecm30-busybox-linkdiag-live-20261202-201736/`，指针为
`artifacts/pecm30-current-linkdiag-run.path`。

新增三项本地检查覆盖 partner 缺失/存在、零 IRQ 与不可用的区别、
有界 TCPM 缓存和下一轮空日志。32 项 USB、6 项 rootfs 检查通过；
这些不是实机连接或供电修复成功的证据。
