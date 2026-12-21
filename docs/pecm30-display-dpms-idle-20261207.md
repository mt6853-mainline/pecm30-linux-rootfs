# PECM30 显示：闲置后黑屏是 DPMS/锁屏，不是 virtual console 卡死

日期：2026-12-07（UTC 2026-12-06 夜）
设备：PECM30TEST000001，内核 `7.3.0-00055-g3eb8974ab7f6-dirty #303`，
WLAN SSH `alarm@192.0.2.159`。

## 现象
用户反馈屏幕停在启动画面。实际系统已正常起来：
`systemctl is-system-running=running`，`sddm`/`kwin_wayland`/`plasmashell`
均在运行，`graphical.target reached`。但屏幕是黑的。

## 诊断
- `cat /sys/class/drm/card0-DSI-1/dpms` → `Off`；`enabled` → `disabled`。
- `/sys/kernel/debug/dri/0/state`：`plane[37] crtc=(null) fb=0`（无扫描输出）。
- `kwin supportInformation`：Screen 0 = `DSI-1`，`Enabled: 1`（逻辑上启用），
  说明是 **KWin/PowerDevil 主动 DPMS 关屏**，不是驱动/桥接失败。
- 用 uinput 注入一次按键（`work/display-20261207/uinput_wake.py`）后立即：
  `dpms=On enabled=enabled`，`plane[37] crtc=crtc-0 fb=64 allocated by kwin_wayland`，
  面板重新初始化（`panel-boe-nt36672c ... BOE initialized`）。
  → 确认是**闲置后 DPMS 关屏**，屏幕可被输入唤醒。

## 根因（两段叠加）
1. **kscreenlocker 自动锁屏**：默认闲置 5 分钟后 `kscreenlocker_greet
   --immediateLock` 启动，`org.freedesktop.ScreenSaver.GetActive=true`；
   KWin 随之把 DSI-1 DPMS 关掉（`dpms=Off`、`plane fb=0`），屏幕全黑。
2. Plasma 6 PowerDevil 默认“闲置后关屏/调暗”（`powerdevilrc` 为空即用默认）。

二者都会表现为“屏幕黑掉、像卡在启动”。唤醒（uinput 注入按键）后 DPMS 会回到
`On`，但若 kscreenlocker 仍锁着，只会看到锁屏界面。

另有一个独立问题：`Starting Virtual Console Setup...` 的真正原因是
`debug-shell.service` 长期持有 `/dev/console` 的 `flock`，使
`systemd-vconsole-setup` 永久等待。该 unit 已在 rootfs 中静态 mask，构建器的
`--debug-shell` 以及任何通过 `--cmdline-extra` 注入的 `systemd.debug_shell=` 都会
自动追加内核 mask；详见
[rootfs 启动记录](pecm30-rootfs-plasma-mobile.md#2026-12-06启动卡在-starting-virtual-console-setup)。
本文记录的是系统已正常启动后出现的另一类纯黑屏。

## 修复（已验证）
禁用锁屏（主因）：

```
kwriteconfig6 --file kscreenlockerrc --group Daemon --key Autolock false
kwriteconfig6 --file kscreenlockerrc --group Daemon --key LockOnResume false
kwriteconfig6 --file kscreenlockerrc --group Daemon --key Timeout 0
sudo loginctl unlock-sessions      # 立即解锁当前会话
```

禁用所有电源 profile 的 DPMS/调暗/自动挂起（叠加项）：

```
for prof in AC Battery LowBattery; do
  for act in DPMSControl DimDisplay SuspendSession; do
    kwriteconfig6 --file powerdevilrc --group "$prof" --group "$act" --key idleTime 0
  done
done
gdbus call --session --dest org.kde.Solid.PowerManagement \
  --object-path /org/kde/Solid/PowerManagement \
  --method org.kde.Solid.PowerManagement.reparseConfiguration
```

结果：`GetActive=false`、`dpms=On enabled=enabled`、`kscreenlocker_greet`
退出，`crtc-0 fb=64` 保持。之后再按电源键也不会进入锁屏（Autolock=false）。

## 备注
- 若需要临时点亮屏幕而不动会话：`sudo python3 uinput_wake.py`（创建虚拟键盘
  按一次 KEY_A，KWin 收到输入即取消 DPMS）。写入
  `/sys/class/drm/card0-DSI-1/dpms` 对 atomic 驱动无效（写 on 后仍 Off）。
- `systemd-analyze` 报 “kernel 11min” 是假的：fastboot 暖启动后 arch timer
  计数未清零，`/proc/uptime` 与 printk 单调时钟带 ~697s 固定偏移；实际内核到
  userspace 仅数秒。
