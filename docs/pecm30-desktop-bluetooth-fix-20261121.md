# Plasma Mobile 桌面蓝牙服务与 BlueZ 协议栈修复记录

## 1. 问题根因分析

在桌面端（Plasma Mobile 6.8.3）开启或配置蓝牙提示损坏/不可用的根本原因包括以下几点：

1. **BlueZ 守护进程处于未激活且未自启状态**：
   - Arch Linux ARM 官方打包的 `bluez` 默认 `preset: disabled`，系统启动后 `bluetooth.service` 处于 `Active: inactive (dead)` 状态。
   - 关键的 D-Bus 激活符号链接 `/etc/systemd/system/dbus-org.bluez.service` 缺失，导致桌面用户态（BlueDevil / `bluez-qt` / `plasma-settings`）在通过 D-Bus 请求 `org.bluez` 服务时无法按需拉起守护进程。
2. **BlueZ 自动使能未开启**：
   - `/etc/bluetooth/main.conf` 中 `#AutoEnable=true` 被注释，导致控制器发现后未默认处于上电受控状态。
3. **用户态 rfkill 权限缺失**：
   - `/dev/rfkill` 属于 `root:rfkill`，普通用户 `alarm` 默认未加入 `rfkill` 附加组，导致桌面快速设置尝试写软阻塞时受阻。

---

## 2. 修复步骤

1. **启用并拉起系统级 Bluetooth 守护进程**：
   ```bash
   systemctl enable --now bluetooth
   ```
   自动建立了 D-Bus 激活软链接：
   - `/etc/systemd/system/dbus-org.bluez.service` → `/usr/lib/systemd/system/bluetooth.service`
   - `/etc/systemd/system/bluetooth.target.wants/bluetooth.service` → `/usr/lib/systemd/system/bluetooth.service`
2. **启用全局自动上电配置**：
   在 `/etc/bluetooth/main.conf` 中开启：
   ```ini
   AutoEnable=true
   ```
3. **补充用户组权限**：
   ```bash
   usermod -a -G rfkill alarm
   ```
4. **会话刷新与状态验证**：
   重启 SDDM 桌面会话，确保普通用户 `alarm` 的各进程（`plasmashell`、`kded6` 等）获取到新的 `rfkill` 组身份，且 BlueDevil 模块自动绑定 `org.bluez`。

---

## 3. 实机验证成果

1. **BlueZ 控制器与硬件地址**：
   - `bluetoothd` 正常管理 `/org/bluez/hci0`，识别到天玑 720 出厂真实 BD_ADDR：`02:00:00:00:00:02`。
   - `Powered: yes`，`PowerState: on`。
2. **周围真实蓝牙设备扫描验证**：
   执行 `bluetoothctl --timeout 5 scan on`，瞬间扫描并枚举到周边多台真实设备：
   ```text
   [CHG] Controller 02:00:00:00:00:02 Discovering: yes
   [NEW] Device 02:00:00:00:00:0d Test Bluetooth Device 1
   [NEW] Device 02:00:00:00:00:07 Test Bluetooth Device 2
   [NEW] Device 02:00:00:00:00:09 02-00-00-00-00-09
   [NEW] Device 02:00:00:00:00:0a Test Headset 2
   [NEW] Device 02:00:00:00:00:08 02-00-00-00-00-08
   ```
3. **音频媒体端点自动注册**：
   PipeWire / WirePlumber 成功向 `bluetoothd` 注册 A2DP（SBC、AAC、aptX、LDAC、Opus）全部音频端点。
4. **桌面界面与状态栏**：
   - Plasma Mobile 桌面右上角状态栏显示蓝牙图标常亮。
   - 打开设置应用蓝牙页面（`plasma-settings -m kcm_bluetooth`）正常加载，未见报错提示。
   - 实机界面验证截图未随仓库发布。
