# PECM30 Wi‑Fi “打不开”与 ACM 同时消失排查

日期：**2026-11-27**
设备：OPPO PECM30 / MT6853，序列号 `PECM30TEST000001`
基线内核：`7.3.0-00055-g3eb8974ab7f6-dirty`

## 1. 结论摘要

这次现象分为两个独立层次，不能混在一起判断：

1. **用户态 Wi‑Fi 被持久化关闭**：Android 侧只读挂载 `linux` 分区后确认
   `/var/lib/systemd/rfkill/wlan` 内容为 `1`，`NetworkManager.state` 为
   `WirelessEnabled=false`。因此冷启动后 systemd-rfkill 恢复 soft block，
   NetworkManager 也不会主动打开 Wi‑Fi。驱动和硬件此时可以完全正常。
2. **内核 Wi‑Fi 上电路径存在竞态**：NVRAM 延迟上电直接调用
   `hifAxiProbe()`，绕过了新增的 CONNSYS 就绪检查。若 `mtk-consys`
   仍在 deferred probe，`hifAxiProbe()` 可能拿到空的 AXI platform data，
   或在 EMI 基址尚未发布时继续下固件，导致整机异常，连 USB ACM 一起消失。

两者都已修复。Kernel #283 实测 `wlan0` 已连入 `TEST-AP-5`，DHCP 地址
`192.0.2.145`，ACM 同时枚举为 `18d1:4ee7` / `/dev/ttyACM0`。

## 2. 用户态证据

`artifacts/pstore-android-20261126-235830/` 保留了上一次 mainline 启动的
`console-ramoops-2`。该日志中 Wi‑Fi 初始化是成功的：

```text
PECM30-NVRAM: loaded 'mediatek/mt6853/WIFI', size=2050, state=READY
mtk_wlan_consys: Wi-Fi MAC driver registered (consys ready)
mtk_wmt_shim: CONNSYS EMI window 0x00000000bf000000 +0x400000
PECM30-NVRAM: ready, powering on WiFi
mtk_wlan_consys: gen4m Wi-Fi driver initialised
```

同一 boot 的 systemd journal 显示 NetworkManager 启动时直接认定 Wi‑Fi 被
killswitch 关闭：

```text
rfkill: Wi-Fi hardware radio set disabled
manager: rfkill: Wi-Fi disabled by radio killswitch; disabled by state file
```

23:05:30–23:05:43 之间，UID 1000 的某进程（NetworkManager audit:
`pid=4847 uid=1000`）以约 30 ms 的间隔反复发送
`wireless-enabled:on` / `wireless-enabled:off`，最终停在 soft-block 状态。
这更像桌面 Wi‑Fi 开关/输入事件形成的反馈循环，而不是内核驱动自行关闭。
完整摘录见：

```text
artifacts/pecm30-wifi-rfkill-recovery-20261127/journal-rfkill-loop.txt
```

因此“Android 下 Wi‑Fi 正常、mainline 下打不开”并不代表硬件或驱动坏了，
首先应检查：

```sh
rfkill list
nmcli radio wifi
cat /var/lib/systemd/rfkill/wlan
```

## 3. 用户态恢复

在 mainline 上临时恢复：

```sh
sudo rfkill unblock wlan
sudo nmcli radio wifi on
```

若状态已经持久化，需同时修正：

```text
/var/lib/systemd/rfkill/wlan                  -> 0
/var/lib/NetworkManager/NetworkManager.state  -> WirelessEnabled=true
```

本次已在 Android 下只读挂载确认、再以读写方式修正 `linux` 分区（`/dev/block/sdc61`），
修改后立即 `sync` 并卸载。Android 的 SELinux 只在读取 ext4 时临时设为
permissive，操作结束后已恢复 `Enforcing`。

## 4. 内核修复

涉及文件：

- `linux/drivers/misc/mediatek/connectivity/wlan_consys/mtk_wmt_shim.c`
  - `mtk_wcn_wmt_wlan_reg()` 把 `mtk_wlan_probe_function` 指向
    `mtk_wmt_wlan_probe()`，不再直连 `hifAxiProbe`。
  - wrapper 在 CONNSYS 未 ready 或 EMI 未发布时返回 `-EAGAIN`，
    让 `wlan_power_on_or_retry()` 继续重试，而不是第一次失败就放弃。
- `linux/drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/hif/axi/axi.c`
  - `hifAxiProbe()` 在 `get_platform_driver_data()` 返回 NULL 时返回
    `-EAGAIN`，避免空指针。
  - `mtk_wcn_consys_hw_wifi_paldo_ctrl(1)` 失败时不再继续 `pfWlanProbe()`。
- `linux/drivers/misc/mediatek/connectivity/wlan_drv_gen4m/os/linux/gl_init.c`
  - 上电失败重试上限提高到 20 次，每次 3 s，覆盖 deferred probe 窗口。
- `linux/drivers/soc/mediatek/mtk-consys.c`
  - `g_consys` 只在 `mtk_consys_hw_init()` 成功后发布。
  - `mtk_consys_hw_deinit()` 清空 `g_consys`，避免 remove 后悬空指针。
  - probe 成功后 `device_init_wakeup(dev, true)`，配合 CONN
    `MTK_SCPD_ACTIVE_WAKEUP` 处理 suspend。

## 5. 实测结果（Kernel #283）

```text
$ uname -r
7.3.0-00055-g3eb8974ab7f6-dirty

$ ip -br addr
wlan0  UP  192.0.2.145/24

$ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device
wlan0:wifi:connected:TEST-AP-5

$ rfkill list
1: phy0: Wireless LAN
        Soft blocked: no
        Hard blocked: no

$ sudo cat /sys/kernel/debug/mtk_wlan_consys/state
consys_ready: yes
mac_driver:   registered
wifi_power:   on
```

ACM 同时可用：

```text
Bus 001 Device 011: ID 18d1:4ee7 Google Inc. Nexus/Pixel Device (charging + debug)
/dev/ttyACM0
```

`scripts/pecm30-console.py` 现已能等待 `ttyGS0` getty、自动完成
`root/root` 登录后再执行命令，作为 WLAN SSH 之外的物理兜底。

## 6. 本轮镜像与证据

- `artifacts/boot-rootfs-desktop-wlanfix1-20261127.img`
  - SHA256 `7316f67a976815c7e670622094644ff679c9ac3969377637c52e259a5a1e9107`
  - 最新内核 + 强制 USB peripheral DTB，保证 ACM，同时验证 Wi‑Fi。
- `artifacts/boot-rootfs-desktop-wlanready2-20261126.img`
  - SHA256 `a3273b207f6b25c2fd17fb5ba461bb0814b32866794169961801ae5fa78dc554`
  - 最新内核 + 正常 OTG DTB。
- `artifacts/boot-rescue-peripheral2-20261126.img`
  - SHA256 `92cebec83b916dbf5814ae728945579645cfdd122d350ca43916dc9c79905408`
  - 完整 busybox rescue initramfs，不依赖 rootfs，强制 peripheral。
- 证据目录：
  - `artifacts/pecm30-wifi-rfkill-recovery-20261127/`
  - `artifacts/pstore-android-20261126-235830/`
  - `artifacts/linux-journal-20261127/`

## 7. 复发时的判断顺序

1. `rfkill list` 是否 soft/hard blocked；`nmcli radio wifi` 是否 on。
2. 若被关闭，先执行 `sudo rfkill unblock wlan && sudo nmcli radio wifi on`，
   再清持久化状态；不要先怀疑固件。
3. 若 `wlan0`/`phy0` 根本不存在，查
   `/sys/kernel/debug/mtk_wlan_consys/state` 和 `dmesg | grep -i consys`。
4. 若冷启动后连 ACM 也消失，优先用 `boot-rescue-peripheral2` 镜像；
   它能绕开 rootfs 和 USB role switch。随后从 Android 抓 pstore。

## 8. 主机侧 ACM 消失的独立原因

2026-11-27 复测时又出现“`lsusb` 有 `18d1:4ee7`，但没有
`/dev/ttyACM0`”，与 TCPC/UDC 无关。主机日志显示该 gadget 在
`00:08:06` 已成功枚举：

```text
cdc_acm 1-2:1.0: ttyACM0: USB ACM device
cdc_ether 1-2:1.2 usb0: register 'cdc_ether'
```

随后 `pecm30-console.py` 通过 libusb 占用 ACM 接口时解绑了内核
`cdc_acm`，旧版退出路径只释放接口，没有把驱动绑回。于是 `lsusb -t`
显示：

```text
If 0, Class=Communications, Driver=[none]
If 1, Class=CDC Data,       Driver=[none]
```

设备端 `/dev/ttyGS0`、getty 和 gadget 配置均正常。脚本已改为在释放
接口后、关闭 USB 句柄前重新 `attach_kernel_driver()`；实测执行一次
pyusb 命令后，`/dev/ttyACM0` 和两个 `cdc_acm` 接口自动恢复。后续若
再遇到相同主机状态，应先重插 USB 或重新绑定驱动，不要误判为手机
gadget 或 TCPC 故障。
