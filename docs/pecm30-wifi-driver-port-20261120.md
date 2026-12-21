# PECM30 (MT6853) Wi-Fi 驱动移植：编译打通

日期：2026-11-20
状态：**内核侧移植完成并可链接进 vmlinux**，等待真机验证（设备当前不在 USB 上）。

## 1. 关键发现：参考分支选错了

上一轮用的是 `MT6895-Mainline/linux` 的 `6.18-mt6895-xiaomi-xaga`，结论是"驱动基于 6.18 的
`net_device` 版 cfg80211，而本机是 7.3"。实际上**同一个仓库的 7.2 分支已经把驱动移植到了
`wireless_dev` 版 cfg80211**：

| 分支 | connectivity 目录 | cfg80211 API |
|---|---|---|
| `6.18-mt6895-xiaomi-xaga` | 有 `wlan_drv_gen4m` | `net_device`（本机编不过） |
| `7.2-mt6895-xiaomi-xaga` | 有 `wlan_drv_gen4m` | **`wireless_dev`（与本机一致）** |

证据：`gl_cfg80211.c` 两个分支间只差 73 行，差异全部是 `struct net_device *ndev`
→ `struct wireless_dev *wdev` + 函数体首行 `struct net_device *ndev = wdev->netdev;`。

本机内核：`v7.3-55-g3eb8974ab`（`NAME = Baby Opossum Posse`）。
因此**基线改为 `7.2-mt6895-xiaomi-xaga`（tree `a0d55ce008b0`）**。

已全量下载到 `reference/mt6895-mainline-connectivity-72/`：539 个文件 / 26 MB
（`wlan_drv_gen4m` 485 + `wlan_adaptor` 14 + `connadp` 9 + `connfem` 19 + `compat` 12），
零失败。下载走 `api.github.com` + `gh auth token`，`Accept: application/vnd.github.raw`；
`github.com`/`codeload` 仍然 504。注意 `curl -k` 是必须的（python urllib 会因
`Missing Authority Key Identifier` 拒绝 api.github.com 的证书）。

## 2. 本仓落地结构

```
linux/drivers/misc/mediatek/Kconfig, Makefile              # 指向 connectivity/
linux/drivers/misc/mediatek/connectivity/
  Kconfig                                                  # CONFIG_MTK_WIFI_CONSYS
  Makefile                                                 # 芯片宏 + 子目录接管
  mtk_kbuild_compat.h                                      # -include 进每个 TU（strncpy 垫片）
  wlan_consys/                                             # 我方胶水（替代 conninfra）
    mtk_wlan_consys.{c,h}                                  # probe/remove 回调簿记 + debugfs
    mtk_wmt_shim.c                                         # WMT 导出符号 + gConEmiPhyBase
  wlan_drv_gen4m/ wlan_adaptor/ connadp/ connfem/ compat/   # 7.2 分支原样引入
```

构建开关（`connectivity/Makefile`，与 7.2 分支的取值一致或有意不同）：

```
CONFIG_MTK_COMBO_WIFI_HIF := axi
CONNAC_VER := 2_0
MTK_COMBO_CHIP := SOC2_2X2      # 必须是裸 flavor 名：vendor Makefile 用 $(filter SOC2_2X2,...)
WLAN_CHIP_ID := 6853
WIFI_IP_SET := 3                # 决定固件名 WIFI_RAM_CODE_soc2_0_3<flavor>_1.bin
MTK_ANDROID_WMT := y            # CFG_MTK_ANDROID_WMT=1 -> hif/axi 自己摇 paldo，注册 WMT
MTK_ANDROID_EMI := y            # CFG_MTK_ANDROID_EMI=1 -> gConEmiPhyBaseFinal 等
MTK_WLAN_SERVICE := yes
KBUILD_SUBDIR_CCFLAGS += MTK_WCN_REMOVE_KERNEL_MODULE
subdir-ccflags-y += -include $(src)/mtk_kbuild_compat.h
```

`CONFIG_MTK_WIFI_CONSYS=y` + **`CONFIG_CFG80211=y`**（原来是 `=m`，内置驱动无法引用模块符号，
这是最后一批 undefined reference 的唯一原因）。

## 3. 为 7.3 做的适配（逐条原因）

| 问题 | 处理 |
|---|---|
| `strncpy()` 在 7.3 已从 `string.h` 删除（驱动里有 12 处） | `mtk_kbuild_compat.h` 用 `-include` 全局提供等价实现 |
| `u64 *cookie` → 7.3 改为**按值**传递（`remain_on_channel` / `mgmt_tx` / p2p 同名函数） | 改签名 + 去掉 `*cookie =` / `(cookie == NULL)` 判断 |
| `include/linux/of_gpio.h` 及 `of_get_named_gpio()`/`gpio_is_valid()` 在 7.3 已删除 | `connfem_dt_parser.c` 改用 `fwnode_gpiod_get_index()` + `gpiod_get_value()` |
| `mtk6853/plat_priv.c` 依赖 `cpu_ctrl.h`/`topo_ctrl.h`/`mtk-pm-qos`/`helio-dvfsrc-opp` | 换成 mt6895 分支里已 mainline 化的同名文件（CPU boost 全部包在 `CFG_SUPPORT_CPU_BOOST` 内） |
| `WMTDRV_TYPE_*`/`WMTMSG_TYPE_*`/`WMTRSTMSG_*` 类型缺失 | 重写 `compat/include/wmt_exp.h`，带 `enum _ENUM_*_T` tag（gl_rst.c 用的是 tag 名） |
| `gConEmiPhyBase`/`gConEmiSize` 由 conninfra 的 `emi_mng.c` 提供，我们不建 conninfra | 在 `mtk_wmt_shim.c` 里定义并导出，取值来自 `mtk-consys.c` 新导出的 `mtk_consys_get_emi_res()` |
| `axiCsrIoremap()` 先 `of_node_put()` 再 `of_iomap()`（use-after-put） | 调换顺序 |
| `conninfra_core_pre_cal_blocking()`/`conninfra_reg_readable()` 被 wlan_adaptor 引用 | 垫片：直接返回（本机没有 conninfra，无抢占方） |
| `initWlan()` 在 `glRegisterBus()` **之前**就做 `gConEmiPhyBaseFinal = gConEmiPhyBase`，那一刻 EMI 基址还没发布（=0），之后所有 EMI 访问都拿到 0 | `mtk_wmt_publish_emi()` 同时写 `gConEmiPhyBase/Size` 与 `...Final`，并在每次 `paldo(on)` 前刷新 |

## 4. 电源/上电路径（为什么不需要 conninfra）

`CFG_SUPPORT_CONNINFRA=0`，走厂商的 "SOC + WMT" 分支：

```
initWlan (gl_init.c)
  ├─ glRegisterBus(wlanProbe, wlanRemove)         # 注册通用 HIF
  ├─ platform_driver_register(mtk_axi_driver)     # DT: compatible "mediatek,wifi"
  │    └─ mtk_axi_probe → register_wmt_cb()
  │         └─ mtk_wcn_wmt_wlan_reg(rWmtCb)       # <-- 我们的 mtk_wmt_shim.c
  │              ├─ 存下 wlan_probe_cb/wlan_remove_cb
  │              ├─ 交给 wifi_pwr_on 线程（/dev/wmtWifi 触发路径）
  │              └─ mtk_wlan_consys_register_ops() （debugfs 触发路径）
  └─ 250 ms 后 wlan_nvram_deferred_poweron()
       └─ mtk_wcn_wlan_func_ctrl(WLAN_OPID_FUNC_ON)
            └─ wifi_pwr_on 线程 → hifAxiProbe()
                 ├─ mtk_wcn_consys_hw_wifi_paldo_ctrl(1) → mtk_consys_wifi_paldo_ctrl(true)   # VCN33_WIFI
                 └─ pfWlanProbe()  # 固件下载 / PLE-PDMA 环 / 注册 wiphy
```

驱动固件（`soc2_0_ram_wifi_3c_1_hdr.bin`）已由 `mtk-consys.c` 装载到 EMI `0x1d0000`，
MCU 已运行；gen4m 再走一遍 `request_firmware` + EMI 下载（两者写同一块 EMI，顺序上无冲突）。

## 5. NVRAM：本机暂时没有，按"用默认值启动"

主线的 6895 移植把 NVRAM 改成读 `/lib/firmware/mediatek/mt6895/WIFI`（那套 `XAGA-*` 代码）。
本机目前**没有提取到 nvdata 里的 WIFI NVRAM**，所以改成：

* 路径改为 `mediatek/mt6853/WIFI`（宏重命名为 `PECM30_WIFI_NVRAM_FW`）；
* 读不到**不再阻塞上电**——只打一行 `PECM30-NVRAM: no NVRAM blob (…), using driver defaults`
  然后照常 `hifAxiProbe()`。原实现会重试 480 次（约 120 s）后放弃，等于 Wi-Fi 整轮开不了机。
* `glLoadNvram()` 在 `g_NvramFsm != READY` 时本来就直接 return，走驱动内默认配置，
  MAC/国家码用默认值。后续要拿 MAC 和 RF 校准，还需要把 nvdata 的 `WIFI` 提取出来。

## 6. 固件路径

`kalFirmwareOpen()` 用 `request_firmware()` 直接请求裸文件名，不带目录前缀，
而 initramfs 里固件放在 `lib/firmware/mediatek/mt6853/`。因此在
`initramfs/lib/firmware/` 下给每个 `.bin` 建了同名符号链接指回 `mediatek/mt6853/`。

固件名规则（`soc2_2x2ConstructFirmwarePrio`）：`WIFI_RAM_CODE_soc2_0_<IP_SET><flavor>_1.bin`。
`IP_SET=3`，`flavor` 来自 A-die：`0x6631 → "c"`、`0x6635 → "d"`
（`plat/mt6853/plat_priv.c: kalGetFwFlavorByPlat()`，改用 `mtk_consys_get_adie_chipid()`）。
DTS 里另加 `flavor_bin = "c"` 作为 A-die 未知时的兜底。

## 6.1 自带的 nl80211 客户端

initramfs 只有 busybox，没有 `iw`，而验证 Wi-Fi 必须发 nl80211 请求。因此写了
`tools/pecm30-wlan/pecm30-wlan.c`：直接走 generic netlink 与 nl80211 对话，
不依赖 libnl，静态链接，产物装到 `initramfs/bin/pecm30-wlan`
（由 `scripts/build-pecm30-wlan-tool.sh` 交叉编译，`build-pecm30-boot.sh` 会自动调用）。

```
pecm30-wlan list             # GET_INTERFACE 转储：ifindex/名称/wiphy/类型/MAC
pecm30-wlan info             # GET_WIPHY 转储
pecm30-wlan up wlan0         # SIOCSIFFLAGS 置 up
pecm30-wlan scan wlan0       # TRIGGER_SCAN + 轮询 GET_SCAN，打印 BSS/SSID/RSSI
pecm30-wlan link wlan0       # GET_STATION，看是否已关联
```

已在开发机（x86 原生编译）验证 `list`/`info` 能正确枚举本机 `wlo1`/`phy0`；
`scan` 需要 CAP_NET_ADMIN，只能在手机上验证。

## 7. 已验证 / 待验证

已验证（本机）：

* `make O=out/second ARCH=arm64 ... Image` 全绿，`vmlinux` 里有
  `mtk_axi_probe`、`hifAxiProbe`、`mtk_wcn_wmt_wlan_reg`、`mtk_wcn_consys_hw_wifi_paldo_ctrl`、`gConEmiPhyBase`。
* `artifacts/boot-mainline.img`
  sha256 `448b5ed302e496418baff6b40c08724b71f8237887827b81ea880dcebfc85f56`。

待验证（需要设备）：wiphy 注册、MCU 版本读取、`pecm30-wlan list` 出现 `wlan0`、扫描。

## 8. 下一步（设备接上后）

1. `fastboot -s PECM30TEST000001 boot artifacts/boot-mainline.img`
2. 看 `dmesg | grep -E "mtk_wmt_shim|PECM30|WIFI-OF|CSRBaseAddress|wlanProbe|hifAxiProbe"`
3. `cat /sys/kernel/debug/mtk_wlan_consys/state`
4. 若 probe 没被触发：`echo 1 > /sys/kernel/debug/mtk_wlan_consys/power`
5. `pecm30-wlan list`，然后 `pecm30-wlan up wlan0 && pecm30-wlan scan wlan0`

## 9. Wi-Fi PALDO 与原厂对齐（2026-11-20 晚）

上一轮怀疑"厂商在 `mtk_wcn_consys_hw_wifi_paldo_ctrl()` 里还多做了 WF 子系统使能 / XO /
conn_top_misc 寄存器"，逐行核对 `reference/notes/vendor-consys-hw.c:750` 与
`reference/notes/vendor-mt6853-consys.c:1946` 后**否定了这个猜测**：

```c
/* vendor-mt6853-consys.c: consys_hw_wifi_vcn33_ctrl() */
if (mtk_wcn_consys_get_adie_chipid() != SECONDARY_ADIE)   /* 0x6635 */
    return 0;                                             /* "6631 not supported" */
```

也就是说：

| A-die | 厂商 Wi-Fi PALDO 行为 |
|---|---|
| `0x6631`（本机） | **直接返回 0，什么都不做**。Wi-Fi/BT 共用 `consys_hw_vcn18_ctrl()` 在 CONNSYS 上电时已抬起的 VCN33_1 3.3 V 轨；VCN33_2 保持在 2.8 V 的 efuse/VCN28 用途 |
| `0x6635` | RC 模式：`PMRC_EN[6][5]`（VCN33_1）+ `PMRC_EN[6]`（VCN33_2）`HW_OP_EN=1/HW_OP_CFG=0`，`SW_LP=0`，两轨设 3.3 V 并 enable |

我们原来的 `mtk_consys_wifi_paldo_ctrl()` 不看 A-die，一律把 VCN33_1/VCN33_2 都拉到 3.3 V
并 enable —— 对 0x6631 属于"原厂没有的行为"。已改为按 A-die 分流（`mtk-consys.c`，函数整体
移到 PMIC 段之后以便复用 `MT6359P_LDO_VCN33_*` 定义）：

* `adie != 0x6635` → 打印一行 `Wi-Fi PALDO: no-op on A-die 0x6631 ...` 后返回 0；
* `adie == 0x6635` → 完整补上厂商 RC 模式的 PMIC 投票，再 `regulator_set_voltage/enable`。

顺带确认的另一点（曾经担心"VCN33_x 只开了 BT 子模式，Wi-Fi 没电"）也不成立：
MT6359 的 `LDO_VCN33_1/2` 有 `EN_0`(BT) 与 `EN_1`(WIFI) 两个使能位，但上游
`mt6359-regulator.c: mt6359_sync_vcn33_setting()` 在 probe 时把 `..._WIFI` 的使能状态同步到
`..._BT` 再关掉 WIFI 位，**两条使能位驱动同一个输出**。所以 DTS 里用 `mt6359_vcn33_1_ldo_reg` /
`mt6359_vcn33_2_ldo_reg`（EN_0）是正确的，不需要额外写 `EN_1`。
板级四颗虚拟 regulator（`ldo_vcn33_1_bt/_wifi`、`ldo_vcn33_2_bt/_wifi`，见
`device-info/runtime-dt/runtime.dts:2972-3068`）只是 DT 兼容占位。

另外核对了 `consys_wifi_ctrl_setting()`（`CONN_WF_CTRL2` 切 GPIO 模式）——同样只在
`adie == 0x6635` 时生效，本机不需要。

### 本轮产物

* `artifacts/boot-mainline.img` sha256 见 §10 末尾（本轮多次重打包，以最后一次为准）

### EMI 布局一致性（静态核对）

| 用途 | `mtk-consys.c` | 厂商 |
|---|---|---|
| MCU | `0x000000`（`soc2_0_ram_mcu_3c_1_hdr.bin`） | 同 |
| BT | `0x110000`（`soc2_0_ram_bt_3c_1_hdr.bin`） | 同 |
| Wi-Fi | `0x1d0000`（`soc2_0_ram_wifi_3c_1_hdr.bin`） | `WIFI_EMI_MEM_OFFSET 0x1D0000 / SIZE 0x140000` |

Wi-Fi 驱动自己的 patch 下载（`chips/common/fw_dl.c: wifi_download_fw`）用的是
`u4DestAddr & 0xFFFFFF` 作为窗口内偏移，目标地址来自 `WIFI_RAM_CODE_*.bin`
头部，因此和上面这张表自洽，不会与 CONNSYS 预载的 `ram_wifi` 冲突。

## 10. NVRAM（MAC + RF 校准）自动获取

`glLoadNvram()` 要的东西就是 nvdata 里的 `/APCFG/APRDEB/WIFI`，格式正好是驱动里的
`struct WIFI_CFG_PARAM_STRUCT`：

| 偏移 | 字段 | 本机真值 |
|---|---|---|
| 0x000 | `u2Part1OwnVersion` / `u2Part1PeerVersion` | `02 01` / `03 00`（与 `reference/notes/pecm30-factory-identity.md` 记录的 `02 01 03 00` 一致） |
| 0x004 | `aucMacAddress[6]` | `02:00:00:00:00:01` |
| 0x00A… | 国家码 + 2.4G/5G 功率表（`r2G4Pwr`/`r5GPwr`） | 每台机器出厂校准值 |

`sizeof(struct WIFI_CFG_PARAM_STRUCT) == 2048`（`CFG_Wifi_File.h` 里有编译期断言），
nvdata 记录是 2048+2 字节；`glLoadNvram()` 不校验版本，只按字段读，所以直接整块拷贝即可。

**本轮新增自动获取**（不需要人肉步骤）：

1. `scripts/extract-pecm30-nvdata.py` —— 主机侧脚本，从设备上把 `WIFI` / `BT_Addr` /
   `SERIAL_NUM` 拉到 `device-info/nvdata/`（长期资料，不放 /tmp）。同时支持
   * mainline：`/dev/sda14`（UFS 在 mainline 里是 SCSI 盘）只读挂载 ext4；
   * 原厂 Android：`/nvdata/APCFG/APRDEB/WIFI` 直读，或 `su` 挂 `/dev/block/sdc14`。
   会校验大小、头 `02010300`、MAC 合理，并用固定序列号 `PECM30TEST000001` 兜底拒绝碰另一台机器。
2. `initramfs/init` 里新增 `bootstrap_nvram()`：开机后若 `/lib/firmware/mediatek/mt6853/WIFI`
   不存在，就遍历 `/dev/sda14/15/13` 只读挂 ext4，把 `APCFG/APRDEB/WIFI` 拷进去并 umount。
   驱动那边 `wlan_nvram_deferred_poweron()` 每 250 ms 重试 `request_firmware()` 最多 120 s，
   所以 initramfs 早期拷贝一定赶得上。日志：`[pecm30-init] nvram: pulled WIFI from /dev/sda14 (2050 bytes)`。
3. `scripts/build-pecm30-boot.sh`：设置 `NVRAM_WIFI` 指向本机提取的 `WIFI` 文件时，
   就把它打进 initramfs 当兜底（UFS 挂不上时也能拿到真 MAC）。

### 为什么不是从 OFP 里提取

`PECM30domestic_11_C.05_2021123013430000/`（3.6 GB）里搜不到本机 MAC 字节
（此处以脱敏占位 `02 00 00 00 00 01` 表示）——nvdata 是逐机数据，OFP 里只有
通用固件，所以必须从设备上取。

### 本轮产物（更新）

* `artifacts/boot-mainline.img` sha256 `dbd1e085ab049820585fc45f6837ba02cbd47896c7e80d95df47d1b14e61f576`
  （含 nvram 自动拷贝 + PALDO 对齐 + `TARGET_BUILD_VARIANT=user`）

另外按参考分支（同一路径的 `connectivity/Makefile`）补上了
`export TARGET_BUILD_VARIANT := user`：vendor 的 `ASSERT()` 在 `BUILD_QA_DBG=0` 时被编空，
bring-up 阶段宁可少一次 `BUG()` 也要保住前后的 dmesg。已确认编译出的 `.gl_init.o.cmd` 里是
`-DBUILD_QA_DBG=0`。

### 取 nvdata 的三条路（按可用性排序）

1. **mainline 自己取**（已自动化）：`/init` 的 `bootstrap_nvram()` 开机就从 `/dev/sda14` 只读挂
   ext4 拷进 `/lib/firmware/mediatek/mt6853/WIFI`，日志 `[pecm30-init] nvram: pulled WIFI ...`。
2. **主机侧 adb 取**：`./scripts/extract-pecm30-nvdata.py`（mainline 或原厂 Android 都支持），
   落到 `device-info/nvdata/`（不纳入版本控制），打包时设置 `NVRAM_WIFI` 即可塞进 initramfs。
3. **回原厂 Android 取**：`fastboot -s PECM30TEST000001 boot backups/boot-stock-20261026152527.img`
   （只 boot 不刷），等 adb 起来后跑第 2 条；`/nvdata/APCFG/APRDEB/WIFI` 可直接 `cat`。

## 11. CONNSYS 上电时序逐条对表（原厂 vs 我们）

原厂入口 `mtk_wcn_consys_hw_reg_ctrl(on=1)`（`vendor-consys-hw.c:622`）按
`wmt_consys_ic_ops` 表逐项调用；MT6853 的 ops 表在 `vendor-mt6853-consys.c:236-300`。
把表里**实际非 NULL 的项**按调用顺序和我们 `mtk-consys.c: mtk_consys_power_on()` 对了一遍：

| # | 原厂步骤 | 原厂实现要点 | 我们 | 结论 |
|---|---|---|---|---|
| 1 | `reset_emi_coredump` | 只清 `0x68000..0x108000` | `memset_io(emi+0x68000, 0, 0x108000-0x68000)` | ✅ 一致 |
| 2 | `hw_vcn18_ctrl(on)` | RC 模式：VCN18 `PMRC_EN[7][6][5][4]`+`SW_LP=0`+set 1.8 V+enable；primary 再 `VCN33_1 PMRC_EN[7][6][5][4]` | `mtk_consys_pmic_rc_setup()`（同 4 位）+ `regulator_enable(vcn18/vcn33_1)` | ✅ 一致 |
| 3 | `set_if_pinmux(on)` | `CONN_IF_PINMUX_01/02/03` + driving | `mtk_consys_set_if_pinmux(true)` | ✅ 一致 |
| 4 | `udelay(150)` | 等 pinmux 生效 | 后续 `usleep_range` | ✅ 等效 |
| 5 | `clock_buffer_ctrl(on)`（co-clock 时） | 开 XO_WCN 时钟缓冲 | `mtk_consys_xo_wcn_ctrl(true)`（DCXO_CW00 buffer2 手动使能） | ✅ 等价（主线无 modem 门控，改手动） |
| 6 | `vcn28_hw_mode_ctrl` | MT6853 里是空函数（`consys_vcn28_hw_mode_ctrl` 注释 "6635 not supported"） | — | ✅ 无需 |
| 7 | `hw_vcn28_ctrl` / `efuse_paldo_ctrl` | 只服务 efuse/GPS，且 VCN33_2 已在 2.8 V | 上电时 `vcn33_2 = 2.8 V` 并 enable | ✅ 一致 |
| 8 | `hw_reset_bit_set(on)` | TOPRGU `WDT_SWSYS_RST[12]` 拉住 MCU | 同 | ✅ 一致 |
| 9 | `hw_spm_clk_gating_enable` | SPM 侧 gating | 我们写 SPM `0x0b160001` 解锁 | ⚠️ 手法不同、目的相同（BT 已验证可用） |
| 10 | `hw_power_ctrl(on)` | `CON_STA_REG[0]`（CON_PWR_ON） | `PERICFG_CON_PWR_ON` 写 1 并回读 | ✅ 一致 |
| 11 | `ahb_clock_ctrl(on)` | ccif/btif/apdma + clock squarer | 同 + `PERICFG_CLOCK_SQUARER_CR = 0xff` | ✅ 一致 |
| 12 | `polling_consys_ic_chipid` | 轮询 chip id | chip-id 轮询 + `CONSYS_RF_VERSION_CR` 校验 | ✅ 一致 |
| 13 | `set_access_emi_hw_mode` | `top_misc_on + ACCESS_EMI_HW_MODE[0]=1` | 同 | ✅ 一致 |
| 14 | `acr_reg_setting` | **函数体只有一句 `WMT_PLAT_PR_INFO("No need to do acr")`** | — | ✅ 原厂就是空操作 |
| 15 | `afe_reg_setting` | `0x180B_3010/3018/3040/3058/3078/3094/3100` 七个字 | 同七个字（且按原厂顺序放在 MCU 释放之前） | ✅ 一致 |
| 16 | `emi_entry_address` | `mcu+0x504=0xF0110000`、`mcu+0x508=0xF01D0000` | `CONSYS_MCU_BT_FW_ADDR_VAL=0xf0110000` / `..._WIFI_...=0xf01d0000` | ✅ 逐值一致 |
| 17 | `set_xo_osc_ctrl` | 仅 `!rc_mode` 时改 COCLOCK stable-time；rc_mode 时设 XO 相关位 | `mtk_consys_coclock_init()` 走 rc_mode 分支 | ✅ 一致 |
| 18 | `identify_adie` | 写 A-die id 位 | `mtk_consys_identify_adie()` | ✅ 一致 |
| 19 | `wifi_ctrl_setting` | 只对 `0x6635`，`CONN_WF_CTRL2` 切 GPIO | 不做（本机 0x6631） | ✅ 原厂同样不执行 |
| 20 | `bus_timeout_config` | `CONSYS_AHB_TIMEOUT_EN` | 同 | ✅ 一致 |
| 21 | `hw_reset_bit_set(off)` | 放 MCU 复位 | 同 | ✅ 一致 |
| 22 | `hw_vcn_ctrl_after_idle` | RC 模式下把 VCN18、VCN33_1 的 `SW_LP` 置 1（省电，MCU idle 后） | **未实现** | ⚠️ 唯一的功能性差异，只影响待机功耗，不影响 Wi-Fi 起机 |
| 23 | `msleep(20)` | — | 释放后已有轮询 | ✅ |

另外，原厂 `hw_reg_ctrl` 里调用的 `update_consys_rom_desel_value`、`set_mcu_mem_pdn_delay`、
`polling_goto_idle` 三项在 **MT6853 的 ops 表里根本没有赋值**（是别的芯片才有），
所以不需要补。

### Wi-Fi 专用内存预算核对（按**实际生效**的宏重算）

驱动不走 `dma_alloc` 的常规路径：`axiAllocHifMem()` 取 `gWifiRsvMemSize` 的置位 bit 逐块
`dma_alloc_coherent()`，再在 `grMem` 里顺次切分给各个 ring。我们的 `wifi_mem` 是
`0x600000`（bit22+bit21 → 4 MiB + 2 MiB 两块），与**原厂 runtime.dts 完全一致**
（原厂：`size = <0x600000>`，`alignment = <0x1000000>`）。

`axi.c:453` 调了 `of_reserved_mem_device_init()`，已核对打包 DTB 里 `wifi@18000000` 的
`memory-region = <0x2f>` 确实解析到 `wifi-reserve-memory@be000000`（`shared-dma-pool`,
`no-map`, 6 MiB），所以这两块相干内存来自同一个连续预留区，不存在"两块不连续"的风险。
顺带用脚本扫了 `reserved-memory` 全表：`0xbe000000-0xbe600000` 与 `vpu`(…0xb9a00000)、
`consys_mem`(0xbf000000…) 都不重叠。

实际编译宏是 `-DSOC2_2X2 -DCONFIG_MTK_WIFI_VHT80 -DCFG_TRI_TX_RING=0
-DCFG_SUPPORT_CONNAC2X=0`（后者为 0，所以 `hif_pdma.h` 里那三段 CONNAC2X 专用 buffer
不参与），于是 `TX_RING_SIZE=RX_RING0_SIZE=512`、`RX_RING1_SIZE=16`、
`NUM_OF_TX_RING=5`、`NUM_OF_RX_RING=2`、`HIF_TX_MSDU_TOKEN_NUM=1536`：

| 用途 | 计算 | 大小 |
|---|---|---|
| TxDesc | 5×512×16 | 40,960 |
| RxDesc | 512×16 + 16×16 | 8,448 |
| TxCmdBuf | 512×4096 | 2,097,152 |
| RxDataBuf | 512×(28+2312+12) | 1,204,224 |
| RxEventBuf | 16×3840 | 61,440 |
| MSDU token | 1536×(1532+32 desc+32 append) | 2,451,456 |
| **合计** | | **5,863,680 B ≈ 5.59 MiB** |

占 6 MiB 的 93%，余量约 400 KiB（`axiAllocRsvMem()` 是 `>=` 才判失败）。
和原厂用同一个尺寸、同一套宏，所以不需要改 DTS 的 reserve 大小。

CMA 128 MiB，`dma_alloc_coherent` 拿 4 MiB+2 MiB 两笔没问题。

## 12. 让驱动在 dmesg 里说话（bring-up 必需）

排查发现 gen4m 在主线默认构建里**完全静默**，三道闸门叠加：

1. `include/debug.h: #define DBG_DISABLE_ALL_LOG 1` → `DBGLOG()` 直接展开成空；
2. 就算打开它，`DBGLOG()` 也只是 `if (aucDebugModule[mod] & class) kalPrint(...)`，
   而 `aucDebugModule[]` 是零初始化的全局，没有任何东西去置位；
3. `os/linux/include/gl_kal.h`：`kalPrint()`/`kalPrintLimited()` 只在
   `BUILD_QA_DBG == 1` 时才有定义，否则被 `#define kalPrint(fmt, ...)` 抹平；
   而 `BUILD_QA_DBG` 又和 `ASSERT()` 绑在一起 —— `ASSERT` 失败会走
   `kalBreakPoint()` = `WARN_ON(1)` **+ `panic("Oops")`**，bring-up 时一次误触就整机挂掉，
   还会把已经打出来的日志留在冷启动里。

处理方式（保留"断言不 panic"，同时能看日志）：

| 改动 | 位置 | 作用 |
|---|---|---|
| `DBG_DISABLE_ALL_LOG 1 → 0` | `include/debug.h` | 编进 `DBGLOG()` |
| `kalPrintLog` / `kalPrintUTC` / `kalPrintTrace` 的守卫改成 `(BUILD_QA_DBG == 1) || (DBG_DISABLE_ALL_LOG == 0)` | `os/linux/gl_kal.c` | 非 QA 构建也有 `kalPrint()` 这个出口 |
| `#else` 分支补上 `WLAN_TAG`、`kalPrintLog` 声明、`kalPrint`/`kalPrintLimited` | `os/linux/include/gl_kal.h` | 同上，且不动 `BUILD_QA_DBG`（断言仍编空，不会 panic） |
| 新增 `dbg-mask` DT 属性 + `wlanApplyDbgMaskFromDt()` | `mt6853-pecm30.dts` 的 `&wifi` / `os/linux/gl_init.c: initWlan()` | 运行期闸门：开机时把该值写进所有 `aucDebugModule[]` |

现在 `&wifi` 里是 `dbg-mask = <0x23>`（`DBG_CLASS_ERROR|WARN|INFO`），dmesg 会出现
`[wlan][pid]func:(INIT INFO) CSRBaseAddress:0x... ioremap region 0x100000 @ 0x18000000`
这类行；`0xff` 会连 TRACE/LOUD 一起打开（很吵，只在需要时临时改）；
改成 `<0>` 就回到原厂那样的安静模式，**不需要重编内核，只要重打 DTB**。

验证：`vmlinux` 里 `strings | grep "(INIT INFO)"` 已有 407 处，`nm` 有 `kalPrintLog`；
打包后的 DTB 里 `dbg-mask = <0x23>`。

### 本轮产物（最新）

* `artifacts/boot-mainline.img` sha256 `421cdf787d1876a50a293d2e78b4f2471264b71b9accd723073bd6c331efe8ba`
  （DBGLOG 已编入 + DT 掩码 + PALDO 对齐 + nvram 自动获取；`Image` 48.3 MB → 49.2 MB）

### 日志容量与采集

* 内核命令行加 `log_buf_len=8M`（`scripts/build-pecm30-boot.sh`）：DBGLOG 打开后一次
  bring-up 能刷几千行，默认 128 KiB 的 ring buffer 会在我们读之前把关键几行冲掉。
* `scripts/test-pecm30-wlan-m1.py` 新增 `dmesg_full` / `dmesg_after_full`
  （`dmesg | tail -n 1200`），把整段尾部一起落盘，过滤后的摘要在它前面。

### 本轮产物（最终）

* `artifacts/boot-mainline.img` sha256 `5eec39cb4c1f0d4520a160b42d9bd29b6bd81ea4e7d14a45e705ba3193d7dda0`
  = 7.3 内核（DBGLOG 编入、`dbg-mask=0x23`）+ 新的 initramfs（nvram 自动拷贝 +
  `pecm30-wlan`）+ `log_buf_len=8M`

## 13. 高速调试通道：ECM 网络 + TCP shell（2026-11-20 下午）

一直靠 921600 baud 的 ACM 串口干活太慢（推一个 49 MB 的 `Image` 要好几分钟，
而且 gadget 一掉就得让用户拔插）。其实 initramfs 里早就有第二条通道：

* `setup_usb_gadget()` 同时注册 `acm.usb0` 和 `ecm.usb0`，绑定 UDC 之后
  `usb0` 是 `192.168.42.1/24`，并且 `/bin/tcpshell 23 &` 起了一个 TCP shell。
* 主机侧只要给 ECM 网卡配个 `192.168.42.2/24` 就能用：

  ```
  nmcli con modify 'Wired connection 1' ipv4.method manual \
        ipv4.addresses 192.168.42.2/24 ipv4.never-default yes ipv6.method ignore
  nmcli con up 'Wired connection 1'
  ```

  这台开发机没有免密 sudo，但 polkit 允许活动会话用 `nmcli` 改连接，
  所以不需要 root。

* 新工具 `scripts/pecm30-ncsh.py` 把 tcpshell 包装成可脚本化的命令行：

  ```
  ./scripts/pecm30-ncsh.py --cmd 'dmesg | tail -n 40'
  ./scripts/pecm30-ncsh.py --put linux/out/second/arch/arm64/boot/Image /run/Image
  ```

  实测 **49 MB / 3.8 s（约 13 MB/s）**，比串口快三个数量级。

  实现要点（踩过的坑）：
  * 哨兵必须写 `__RC$?__` 并在输出里按 `__RC(\d+)__\r?\n` 匹配——tcpshell 没有 tty，
    回显里命令和输出会贴在提示符同一行，`^...$` 锚点匹配不到。
  * 传文件时**监听端必须在手机侧**：`(nc -l -p PORT > FILE < /dev/null &)`，
    主机连过去发数据。反过来（主机监听、手机 `nc host port > FILE`）会让 busybox
    `nc` 把 tcpshell 的 stdin 也写进文件，永远不结束。
  * busybox 的 `stat` **没有 `-c`**，校验大小要用 `wc -c < FILE`。
  * busybox `ip` 不支持 `-br`，`head -3` 要写 `head -n 3`。

## 14. kexec 迭代尝试：结论是这台机器上不能 kexec

动机：`fastboot boot` 必须让用户把手机弄回 fastboot，而 `reboot` 在 PECM30 上
不生效（见 §8），代价太高。于是做了一个最小前端 `tools/pecm30-kexec/pecm30-kexec.c`
（静态 aarch64，直接发 `kexec_file_load` + `reboot(LINUX_REBOOT_CMD_KEXEC)`），
并把它打进 initramfs，这样以后连"推工具"都省了。

流程与实测：

1. DT 里没有 `dbg-mask`（kexec 会原样继承运行中的 FDT），所以给
   `wlanApplyDbgMaskFromDt()` 增加了命令行入口 `pecm30.wlan_dbg_mask=0x23`
   （DT 属性仍优先于它，命令行用于无法换 DTB 的场合）。
2. `kexec_file_load(Image, initramfs.cpio.gz, cmdline)` → **返回 0**，
   `image_size=0x2fd0000`、`text_offset=0`，段都被正确安置
   （`kexec_walk_memblock` 会绕开 memblock 保留区，所以不会压到旧 initrd）。
3. `reboot(LINUX_REBOOT_CMD_KEXEC)` 之后：

   * 主机侧 **没有任何 USB disconnect 日志**（`journalctl -k` 12:06:46 之后空白），
     `lsusb` 里 gadget 还是原来那个 device 号；
   * `/dev/ttyACM0` 消失、ECM 不再回 ARP；
   * 手动 `USBDEVFS_RESET` 之后，枚举也走不完（`device descriptor read/64,
     error -110`、`device not accepting address`）。

   结论：**软重启没有跳过去，SoC 卡在 `machine_shutdown()` / `cpu_soft_restart`
   里面挂住了**，新的内核一行都没跑（否则 mtu3 重新 probe 必然导致一次
   disconnect）。这和 `reboot` 直接挂死是同一类问题：这台机器上凡是要
   让其它 CPU 下线（PSCI `CPU_OFF`）或做 system reset 的路径都会挂。

所以迭代路线回到 `fastboot boot`：**先物理强制重启进 fastboot**，之后
`fastboot -s PECM30TEST000001 boot artifacts/boot-mainline.img`。

kexec 工具保留（`initramfs/bin/pecm30-kexec`），但在这块板子上不要用；
如果以后 PSCI/reset 路径修好了再试。

## 15. 静态审计找到的必死 bug：`wifi-reserve-memory` 缺 `size`（2026-11-20 下午）

设备不在手上时把"能不能 probe"这条链按原厂源码重走了一遍，抓到两个会直接让
AXI probe 返回 `-EINVAL`、dmesg 里连 wiphy 都看不到的问题。两者都不是移植笔误，
而是"mainline 写法"跟"原厂驱动读 DT 的方式"不一致。

### 15.1 `size` 属性（致命）

gen4m 的 `axiGetRsvMemSizeRsvedByKernel()`（`os/linux/hif/axi/axi.c`）**不从
`reg` 推大小**，而是读 `memory-region` phandle 指向节点的 **`size`** 属性：

```c
np = of_parse_phandle(pdev->dev.of_node, "memory-region", 0);
of_property_read_u64_array(np, "size", &gWifiRsvMemSize, 1);
```

原厂 DTS 正是这么写的（`device-info/runtime-dt/runtime.dts:962`）：

```
wifi-reserve-memory { compatible = "shared-dma-pool"; no-map;
                      size = <0x00 0x600000>; ... };
```

而我们按 mainline 习惯写成了固定地址节点，只有 `reg`、没有 `size`。后果：

1. `axiGetRsvMemSizeRsvedByKernel()` 返回 false →
   `_init_resv_mem()` 退回去读 wifi 节点的 `emi-size`（也没有）→ 返回 `-22`；
2. `axiDmaSetup()` 拿到 `-22` 直接 `goto exit`，**`mtk_axi_probe()` 整个失败**，
   `g_prPlatDev` 之后的 WMT 注册、CSR ioremap 全部不会发生；
3. 就算前两步放过，`axiAllocHifMem()` 是按 `gWifiRsvMemSize` 的**位**来切分
   coherent buffer 的（`while (i > 0) { if (!(gWifiRsvMemSize & BIT(i))) ... }`），
   值为 0 时循环一次都不进 → `grMem.pucRsvMemBase == NULL` → `return -1`。

修法：固定地址保留方式保留，同时把 `size` 补上（与原厂一致，且与 `reg` 同值）：

```
wifi_mem: wifi-reserve-memory@be000000 {
	compatible = "shared-dma-pool";
	reg  = <0x0 0xbe000000 0x0 0x600000>;
	size = <0x0 0x600000>;
	no-map;
};
```

顺手把驱动读的全部 DT 属性清点了一遍（`of_property_read*` 只有 4 处）：
`memory-region`(有)、`size`(本次补)、`emi-size`(仅兜底)、`flavor_bin`(有)。

### 15.2 EMI 窗口来源：确认我们的选择与原厂一致

`conninfra_get_phy_addr(CONNSYS_EMI_FW)` 在原厂里是
`emi_mng.c:159 of_parse_phandle(pdev->dev.of_node, "memory-region", 0)` ——
注意它读的是 **consys 节点**的 `memory-region`，也就是那 4 MB 的
`consys-reserve-memory`，不是 wifi 的 6 MB DMA 池。所以：

* `gConEmiPhyBase` = consys 池（我们 DTS 里 `consys-reserve-memory@bf000000`，4 MB）✔
* wifi 的 6 MB 池只给 AXI 描述符/缓冲用 ✔

这与 §11 里 EMI entry `0x504=0xF0110000`（偏移 0x110000）/`0x508=0xF01D0000`
（偏移 0x1D0000，配合 `plat_priv.c` 的 `WIFI_EMI_MEM_OFFSET 0x1D0000` +
`WIFI_EMI_MEM_SIZE 0x140000`）自洽，都在 4 MB 窗口内。

### 15.3 顺手核对的其它点（都对得上）

* `rf_tuning` 我一度怀疑地址写错（原厂 consys `reg` 里没有 0x180b3000），
  查 `vendor-mt6853.h:124 CONSYS_AFE_WBG_REG_BASE = 0x180B3000` 后确认是对的，
  那组 AFE 字（0x144B0160/0x10990C13/…）来自 `consys_afe_reg_setting()`，
  偏移 0x10/0x18/0x40/0x58/0x78/0x94/0x100 与原厂注释逐行一致。
* `kalGetFwFlavor()` 优先级：plat（A-die 0x6631→"c"）> DT `flavor_bin`，
  两条路都有，firmware 名不会拼空。
* `wifi` / `consys` 节点在 board dts 里都是 `status = "okay"`。

### 15.4 另一处稳健性修补

`mtk_wmt_shim.c`：`mtk_wmt_publish_emi()` 原来只在 `mtk_wcn_wmt_wlan_reg()`
（AXI probe 时）调用一次。若那一刻 CONNSYS 还没 probe 完（probe deferral、
PMIC 上电慢），四个 `gConEmi*` 就一直是 0，后面 `fw_dl`/`pre_cal` 会往地址 0 写。
现在 `mtk_wmt_wlan_probe()`（真正上电那一刻）会再 publish 一次。

### 15.5 当前产物

`artifacts/boot-mainline.img` sha256
`87dc4fbadebeac7ce0b810c4aa949a8d648540f88b6abd2f524f6ea287e9c596`
（含 15.1 的 DTS 修复、15.4 的 shim 修复、DBGLOG `dbg-mask=0x23`、
`log_buf_len=8M`、NVRAM 自动提取、`pecm30-wlan` + `pecm30-kexec` 工具）。

## 16. xaga `6.18` 分支有没有 wlan 参考？有，但 7.2 才是对的基线

`MT6895-Mainline/linux` 的远端分支：

```
6.18-mt6895-oplus-qqcandy
6.18-mt6895-xiaomi-xaga
7.2-mt6895-xiaomi-pearl
7.2-mt6895-xiaomi-xaga
7.2-mt6895-xiaomi-yuechu
master
port/rubens-clean
```

两个 xaga 分支都带完整的 `connectivity/`（`connadp/connfem/conninfra/wlan_adaptor/
wlan_drv_gen4m`），且 `wlan_drv_gen4m/os/linux/plat/` 下都有 **mt6853**（还有 mt6789/
mt6873/mt6879/mt6885/mt6893/mt6895）。本地已经各存了一份，来源可用 git blob 校验：

| 本地目录 | 远端分支 | `gl_init.c` blob |
|---|---|---|
| `reference/mt6895-mainline-connectivity/` | **6.18**-mt6895-xiaomi-xaga | `4be0db97…` |
| `reference/mt6895-mainline-connectivity-72/` | **7.2**-mt6895-xiaomi-xaga | `bbc8c2c6…` |

逐文件对比，两边的 `wlan_drv_gen4m` 只差 15 个文件（最多 151 行），而且差异方向
说明 **7.2 才是后做、更贴近 mainline 的那版**：

* 6.18 里还是 `COPY_MAC_ADDR(ndev->dev_addr, ...)`，7.2 换成 `eth_hw_addr_set()`；
* 7.2 多了整段「NVRAM 未就绪 → delayed work 重试 → `mtk_wcn_wlan_func_ctrl(FUNC_ON)`」
  的开机自动上电逻辑（`gl_init.c:2499-2600` 那段 90 行），6.18 没有；
* 7.2 把 NVRAM 拿不到时的 `pr_err` 降成 `pr_debug`。

我们在 6.18 上能拿到、7.2 的稀疏拷贝里没有的东西是 **`conninfra/`**（720 文件的
那份里有）。它现在有用了：`emi_mng.c:159` 证明了 EMI 基址取的是 **consys 节点**的
`memory-region`（见 §15.2），正好印证我们的实现选择。

结论：基线继续用 7.2；6.18 只作为"原厂逻辑对照"的字典，不迁代码。

## 17. NVRAM 重试丢失（会在 probe 时拿到全 0 校准）+ 调试链路提速

### 17.1 `PECM30_NVRAM_MAX_RETRIES` 定义了却没人用

移植 7.2 的"延迟上电"时，重试循环被简化掉了，实际代码是：

```
if (wlanNvramGetState() != NVRAM_STATE_READY) {
        ret = wlanLoadNvramFirmware(...);
        if (ret) pr_info("no NVRAM blob, using driver defaults");
}
wlan_power_on_or_retry();      /* 无论有没有 NVRAM 都立刻上电 */
```

而 `wlanLoadNvramFirmware()` 自己**没有**任何重试（`request_firmware` 失败即返回），
`PECM30_NVRAM_MAX_RETRIES` 只是个没人引用的宏。时序上必然踩坑：

* `initWlan()` 是 `device_initcall`，`wlan_nvram_defer_work` 在 +250 ms 触发；
* 用户态 `/init` 要等**全部 initcall 跑完**才开始，然后才 mount nvdata 把
  `APCFG/APRDEB/WIFI` 拷进 `/lib/firmware/mediatek/mt6853/WIFI`；
* 也就是说 250 ms 那次几乎一定读不到 blob → 用全 0 校准 + 空 MAC 直接 probe，
  接口 MAC 会是 `00:00:00:00:00:00`，RF 也没校准。

已恢复 7.2 的重试语义：读不到就每 250 ms 再来一次，共 60 次（≈15 s，足够
initramfs 拷完），之后才退回驱动默认值（保证没有 nvdata 的机器也能起 Wi-Fi）。

### 17.2 EMI 镜像布局复核（与固件头逐字节对上）

`mtk_consys_hw_init()` 第 10 步往 EMI 放三块镜像，偏移是硬编码的；用固件自带的
48 字节头核对了一遍，全部吻合：

| 文件 | EMI offset | 头部里的目标地址 |
|---|---|---|
| `soc2_0_ram_mcu_3c_1_hdr.bin` | `0x000000` | `0xF0000000` |
| `soc2_0_ram_bt_3c_1_hdr.bin` | `0x110000` | `0xF0110000` |
| `soc2_0_ram_wifi_3c_1_hdr.bin` | `0x1D0000` | `0xF01D0000` |

两个 MCU 写指针（`0x504`/`0x508` = `0xF0110000`/`0xF01D0000`）与之一致，
4 MB 窗口内 BT(0x110000+0xc0000=0x1d0000) 与 WiFi(0x1d0000+0x140000=0x310000)
正好首尾相接，没有重叠。

### 17.3 调试链路提速（设备回来就能一条命令跑完）

* `scripts/test-pecm30-wlan-m1.py` 增加 `--transport auto|tcp|acm`：默认先试
  usb0 的 tcpshell，连不上再退回 ACM。读 dmesg 从"几分钟"变成"一秒"。
* `scripts/pecm30-cycle.sh` 增加 `--wifi`：boot 完自动归档 dmesg，然后
  `--power on` 驱动 `hifAxiProbe`，最后打印 wiphy/wlan0/扫描结果。

### 17.4 当前产物

`artifacts/boot-mainline.img` sha256
`94afefc5baca8948e313b28d71302a7ea6516dc4409bc6b7c68fbc08e6c86c86`

## 18. Wi-Fi MAC 起来了（2026-11-20 傍晚，build #231）

这一节是本轮唯一真正的大新闻，也是三个"mainline 没有 conninfra"的坑一次
性暴露 + 一次修完的过程。

### 18.1 先解决"改一行代码就要人按按键"的问题：TOPRGU 软复位

`reboot` 在这台机器上挂死（§14），而 mainline 的 gadget 只有 ACM+ECM、没有
adb，所以每次改完源码都要人肉断电进 fastboot。绕开的办法是把 SoC 的
**硬件** 复位寄存器直接写掉，它不经过 PSCI，因此不受 CPU_OFF 挂死影响：

```
devmem 0x10007014 32 0x1209      # WDT_SWRST <- WDT_SWRST_KEY
```

* 键值 **0x1209**，不是 1。见 `drivers/watchdog/mtk_wdt.c`：
  `WDT_SWRST_KEY 0x1209`，`mtk_wdt_restart()` 就是在死循环里写它。
  写 1 什么都不会发生（第一版踩了这个坑）。
* 写下去后 1~2 s 内 USB 掉线，SoC 硬复位，正常启动进 Android。
* 之后 `adb reboot bootloader` 就回到 fastboot，`fastboot boot` 继续迭代 ——
  整条链路可以全自动，不再需要人手。

封装成 `scripts/pecm30-reset-to-fastboot.sh`：ECM 活着就 devmem 复位，等
adb 起来后 `adb reboot bootloader`，再等 fastboot（实测 ~75 s 一轮）。

### 18.2 三个 bug：Wi-Fi 驱动要么不启动，要么把 CONNSYS 顶死

复现起点：`/sys/kernel/debug/mtk_wlan_consys/state` 里 `mac_driver: none`，
dmesg 里 wlan 行 0 条。逐个修：

**(a) 驱动根本没被调用。** `wlan_drv_gen4m` 用
`MTK_WCN_HIF_AXI=1 && CFG_BUILT_IN_DRIVER=1` 编译，`gl_init.c` 末尾那个分支
只导出 `mtk_wcn_wlan_gen4_init()`，不注册 `device_initcall`（原厂由 conninfra
的 `do_wlan_drv_init()` 调）。在胶水里补一个 initcall 即可 —— 但**级别很关键**。

**(b) 级别必须是 `late_initcall`。** 一开始用 `device_initcall`，现象是：

```
[0.358] wlan 18000000.wifi: assigned reserved memory node ...
[0.804] mtk-consys 18002000.consys: error -EBUSY: can't request region for
        resource [mem 0x18002000-0x18002fff]
        probe with driver mtk-consys failed with error -16
```

原因：`mediatek,wifi` 节点的 reg 是 `0x18000000 + 0x100000`（1 MiB），把
CONNSYS 的 mcu/hif/rf/rf_tuning/bus 五个块全包进去了，而
`mtk-consys` 是用 `devm_platform_ioremap_resource_byname()` **独占** 映射的。
先后顺序决定谁活：Wi-Fi 先跑就把它抢走，CONNSYS 直接 probe 失败
（`consys_ready: no`，EMI 池不上报，后面全崩）。
`late_initcall`（第 7 级）排在所有 `device_initcall`（第 6 级，含
`mtk-consys` 的 `module_init`）之后，于是 CONNSYS 先完整 probe 完。

**(c) AXI 驱动不该独占那 1 MiB。** 只把顺序调对还不够健壮，所以
`hif/axi/axi.c:axiCsrIoremap()` 里 `request_mem_region()` 改成"能拿就拿、
拿不到也继续"（原厂这里根本不看返回值，只是 mainline 的 `devm_*` 会较真），
并用 `gCsrMemRegion` 记住是否真的拿到，`axiCsrIounmap()` 只在拿到时才
`release_mem_region()`。这样两边谁先谁后都不会互相打死。

**(d) `mtk_wcn_wmt_wifi_init()` 没人调 → 空 waitqueue 直接 panic。**
`wmt_cdev_wifi.c` 是 `MTK_WCN_BUILT_IN_DRIVER` 编译，只导出
`mtk_wcn_wmt_wifi_init()`（原厂由 conninfra 的
`do_connectivity_driver_init()` 调）。没人调意味着两件事同时发生：
`/dev/wmtWifi` 不存在，且 `wifi_pwr_on_init()` 没跑过 ——
`g_waitq_onoff` 就是一个全 0 的 `wait_queue_head_t`。于是 NVRAM 延迟上电
走到 `mtk_wcn_wlan_func_ctrl() → kalSetOnoffEvent() →
wake_up_interruptible(&g_waitq_onoff)`，在 `__wake_up_common` 里
level-0 translation fault 崩掉：

```
Workqueue: events wlan_nvram_deferred_poweron
pc : __wake_up_common+0x40/0xe8
  kalSetOnoffEvent+0x60/0xd4
  mtk_wcn_wlan_func_ctrl+0x20/0xa0
  wlan_nvram_deferred_poweron+0x88/0xa4
```

修法：胶水的 `late_initcall` 里先 `mtk_wcn_wmt_wifi_init()`（建字符设备 +
`mtk_wland_thread` + 初始化 waitqueue），再 `mtk_wcn_wlan_gen4_init()`。

### 18.3 顺手修掉自己诊断代码里的一个野指针

`mtk_consys_wf_show()` 里 `wf_top_misc` 那个偏移按
`CONSYS_WF_TOP_MISC - CONSYS_TOP_MISC_ON_BASE` 算，但 `CONSYS_WF_TOP_MISC`
(0xc1144) 是**相对 0x18000000** 的偏移，于是 `top_misc_on_base + 负数`，
`cat` 一下就把内核 oops 掉（`x0 = 0xffffffffe8000144`）。改成
`CONSYS_WF_BASE + CONSYS_WF_TOP_MISC - CONSYS_TOP_MISC_ON_BASE` (= 0x144)。

### 18.4 现在的状态（build #231，实测）

```
mtk-consys: CONNSYS probe completed successfully!     (consys_ready: yes)
mtk_wlan_consys: wmtWifi adaptor up (/dev/wmtWifi)
mtk_wlan_consys: Wi-Fi MAC driver registered (consys ready)
PECM30-NVRAM: loaded 'mediatek/mt6853/WIFI', size=2050, state=READY
XAGA-FWDL: downloadFirmware N9 ret=0                    ← 固件下载成功
[MTK-WIFI] update_driver_loaded_status: 1
wlan0: link/ether 02:00:00:00:00:01 (NVRAM MAC), state UP
/proc/interrupts: 222: ... GICv3 409 Level wlan0        ← IRQ 在跑
```

`pecm30-wlan list` 已经能看到整组接口：

```
ifindex 6 ap0    wiphy 0 type AP         mac 02:00:00:00:00:04
ifindex 5 p2p0   wiphy 0 type P2P_CLIENT mac 02:00:00:00:00:05
ifindex 4 wlan1  wiphy 0 type STATION    mac 02:00:00:00:00:03
ifindex 3 wlan0  wiphy 0 type STATION    mac 02:00:00:00:00:01
```

`pecm30-wlan link wlan0` 正常返回 `not associated`。

### 18.5 当前卡点：`scan` 阻塞（运行态 MCU 命令没有回包）

`pecm30-wlan scan` 一直不返回，`timeout 20` 杀掉；device 侧 dmesg 里
**scan 相关日志 0 条**，也就是说 `NL80211_CMD_TRIGGER_SCAN` 连 ACK 都没回来，
请求卡在驱动的 scan op 里等 MCU。对比：

* 固件下载能成功（`downloadFirmware N9 ret=0`）——它走的是 HIF 的
  **img-dl 端口 + 轮询**（`kalDevPortRead`），不依赖运行态事件环。
* 运行态命令（scan / 早期 `wlanAccessRegister`）要走 **WFDMA TxCmd 环 →
  RxEvent 环**，MCU 的回包没到，于是 `nicRxWaitResponse` 超时
  （早期现象：`RX Done bit not ready(PortRead)`、`halRxWaitResponse fail!
  status C0000001`、`wlanAccessRegister: Event reports address incorrect
  0x80021000, 0x2727203a`）。

所以下一步不是"再修一个 bug"，而是把 host↔MCU 的运行态数据通路打通：
WPDMA/PLE/PDMA 环的基址与长度是否与 EMI 布局一致、`HIF_BUS_CFG`
(0x18007100 = 0x87654321) 是否算写着、"host ready" 门铃有没有打给 MCU、
MCU 是否已经从 EMI 0x1d0000 起来（`0x18007104 = 0x1d83c` 像是 MCU 的
wait 状态戳）。手上可以直接读的寄存器快照：

```
0x18007100 = 0x87654321   0x18007104 = 0x0001d83c
0x18007108 = 0xA7001042   0x1800710c = 0x272f6f0d
0x1800713c = 0x000001b8   (wf_hif_dbg)
0x18002504 = 0xf0110000   0x18002508 = 0xf01d0000  (BT/WiFi 入口，正确)
```

## 19. 根因：Wi-Fi 自己的 6 MB 池从来没进过 EMI MPU（build #232）

### 19.1 症状拼图

| 现象 | 之前的误读 |
|---|---|
| 固件下载 `downloadFirmware N9 ret=0` 成功 | 以为"MCU 通了，只是扫描有问题" |
| 运行态命令全灭：`RX Done bit not ready(PortRead)`、`nicRxWaitResponse fail! status C0000001`、`wlanAccessRegister: Event reports address incorrect 0x80021000, 0x2727203a` | 以为是 WFDMA 环没配好 |
| `pecm30-wlan scan` 卡死、dmesg 里 **0 条** scan 日志 | 以为是 cfg80211 侧阻塞 |

三条其实是同一件事：**CONN 域根本写不进 WFDMA 环所在的显存**。

### 19.2 为什么下载能过、扫描过不去

两块预留内存是不同的区域：

* `consys-reserve-memory@bf000000`（4 MB）——CONNSYS/BT/WiFi 固件与 `img-dl`
  的共享区。`mtk-consys.c` 已经把 **EMI MPU region 27** 打开给
  AP+CONN（`mtk_consys_emi_mpu_setup()`，日志里 `apc=0x00b6da28 ret=0`）。
* `wifi-reserve-memory@be000000`（6 MB）——**所有 WFDMA 描述符环、TX/RX
  buffer 都在这里**。

固件下载走的是前者的 `img-dl` 通道（MCU 把状态写回 0xbf000000 池子），所以
一路绿灯；而运行态命令要走后者：MCU 得 **读** TxCmd 环、**写** RxEvent 环。
未配置的 MPU 区域对非 AP 域默认是只读/受限，于是"命令能进去、回包出不来"，
表现就是 `RX Done bit not ready`。

### 19.3 原厂是怎么做的——两层都被 mainline 掉了

原厂驱动自己（不是 consys）会给这块池子上 MPU：

```c
/* wlan_drv_gen4m/os/linux/plat/mt6853/plat_priv.c */
void kalSetDrvEmiMpuProtection(phys_addr_t emiPhyBase, uint32_t offset, uint32_t size)
{
        mtk_emimpu_init_region(&region, 18);          /* region 18 = Wi-Fi EMI */
        mtk_emimpu_set_addr(&region, start, end);
        mtk_emimpu_set_apc(&region, DOMAIN_AP,   MTK_EMIMPU_NO_PROTECTION);
        mtk_emimpu_set_apc(&region, DOMAIN_CONN, MTK_EMIMPU_NO_PROTECTION);
        mtk_emimpu_lock_region(&region, MTK_EMIMPU_LOCK);
        mtk_emimpu_set_protection(&region);
}
```

调用点是 `hif/axi/axi.c: axiAllocHifMem()`，紧跟在分配完池子之后：

```c
if (axiGetRsvMemSizeRsvedByKernel(pdev) == true)
        kalSetDrvEmiMpuProtection(grMem.pucRsvMemBase, 0, grMem.u4RsvMemSize);
```

这层在 mainline 上被砍成了两半：

1. `plat/mt6853/plat_priv.c` 里整段被 `#ifdef CONFIG_WLAN_MTK_EMI` 包着，而
   mainline 没有 `CONFIG_MTK_EMI` / `CONFIG_MEDIATEK_EMI` 这些 Kconfig，
   于是编译时直接消失，落到 `gl_kal.c` 的 `__weak` 空实现上：
   `"DRV EMI MPU function is not defined"`。
2. `connadp/common/mtk_compat.c` 里 `mtk_emimpu_*` 系列本来是**纯空桩**
   （只有 `return 0;`），因为 mainline 没有 `drivers/misc/mediatek/emi/`。

### 19.4 修法（两处，都在 build #232）

* `connadp/common/mtk_compat.c`：把 `mtk_emimpu_*` 换成**真实现**——按厂商
  descriptor ABI 直接发 SMC（和 `mtk_consys_emi_mpu_setup()` 同一套：
  `(addr >> 16) | (region << 24)`，每个 8-domain group 一次，
  APC 是 8 个 3-bit 权限），并把 `lock` 保留为字段但**不**发 SMC
  （锁定子命令不在 descriptor ABI 里，写错会让区域谁也改不了；bring-up
  阶段不需要）。
* `plat/mt6853/plat_priv.c`：去掉 `CONFIG_WLAN_MTK_EMI` 条件，改用
  `compat/include/soc/mediatek/emi.h`（顺手修掉那个头文件里
  `#define MTK_EMIMPU_NO_PROTECTION0` 少空格的排版 bug），
  让强符号盖住 `gl_kal.c` 的 `__weak`。

构建验证（确认不是又被 weak 版本顶掉）：

```
plat_priv.o : 0000000000000084 T kalSetDrvEmiMpuProtection
gl_kal.o    : 000000000000aba0 W kalSetDrvEmiMpuProtection
vmlinux     : ffff800080b66884 T kalSetDrvEmiMpuProtection   ← 生效的是强符号
vmlinux     : ffff800080cb2110 T mtk_emimpu_set_protection
```

开机后应该能看到（新增日志）：

```
emimpu: region 18 dgroup 1 0xbe000000-0xbe5fffff apc=0x... ret=0 (lock requested)
emimpu: region 18 dgroup 0 0xbe000000-0xbe5fffff apc=0x... ret=0 (lock requested)
```

### 19.5 顺带加的调试手段（这轮很缺）

* `/sys/kernel/debug/mtk_wlan_consys/dbgmask`：运行时写 `0xff` 就把
  `aucDebugModule[]` 全部拉满，不必为了看日志重编内核（之前只能靠 DT
  `dbg-mask` 或命令行，都要换镜像）。
* `pecm30-wlan`：`nl_recv` 加了 45 s 收发超时，`scan` 现在会明确报
  `no reply from kernel (driver op blocked)` 而不是静默挂死；输出加了
  `fflush`（ncsh 没有 tty，stdout 是管道，之前一 `head` 就丢）。
* `scripts/test-pecm30-wlan-m1.py --dbgmask 0xff`：一条命令完成
  上电 → 拉日志 → `wlan0 up` → 40 s 扫描 → 归档到 `reference/notes/`。

## 20. ✅ WLAN 通了：双频扫描成功（2026-11-20 15:35，build #235）

冷启动 → Wi-Fi 自动上电 → `wlan0 up` → 扫描出真实 AP（2.4G + 5G 一起）：

```
pecm30 # pecm30-wlan list
ifindex 6  ap0    wiphy 0  type AP         mac 02:00:00:00:00:04
ifindex 5  p2p0   wiphy 0  type P2P_CLIENT mac 02:00:00:00:00:05
ifindex 4  wlan1  wiphy 0  type STATION    mac 02:00:00:00:00:03
ifindex 3  wlan0  wiphy 0  type STATION    mac 02:00:00:00:00:01

pecm30 # pecm30-wlan up wlan0 && pecm30-wlan scan wlan0
scan started on wlan0 (ifindex 3)
  BSS 02:00:00:00:00:0b   2412 MHz  -76 dBm  "TEST-AP-3"
  BSS 02:00:00:00:00:10   2437 MHz  -86 dBm  "TEST-AP-1"
  BSS 02:00:00:00:00:0c   5220 MHz  -86 dBm  "TEST-AP-4"
  BSS 02:00:00:00:00:0e   5220 MHz  -40 dBm  "TEST-AP-2"
  BSS 02:00:00:00:00:12   5765 MHz  -37 dBm  "TEST-AP-1"
  ...
13 BSS after 0 poll rounds
```

证据归档：`reference/notes/pecm30-wlan-scan-ok-*.txt`。扫描时 dmesg 里
`halWpdmaWriteCmd` → `halWpdmaProcessCmdDmaDone` → `nicRxProcessEventPacket:
RX EVENT` → `scanReportBss2Cfg80211` 全链路都在跑，说明 **host↔MCU 的运行态
数据通路（WFDMA TxCmd 环 / RxEvent 环）是通的**。

### 20.1 让扫描真正跑起来的三件事

按发现顺序：

1. **EMI MPU region 18（§19）**——Wi-Fi 自己的 6 MB 描述符池必须开给 CONN 域，
   否则"命令出得去、回包回不来"。这是 `RX Done bit not ready` 一类错误的根。
2. **`hifAxiProbe()` 幂等**——`--power on` 再打一次会把已经跑起来的 MAC 重新
   probe，第二次固件下载必然失败（`RX Done bit not ready`），
   然后 cfg80211 就一直是 `driver is not ready`。之前把它误判成"固件下载不稳"。
   现在 `g_fgDriverProbed` 为真时直接返回 0，并导出
   `mtk_wifi_driver_probed()` 给胶水用，`/sys/kernel/debug/mtk_wlan_consys/state`
   的 `wifi_power` 也因此能反映 NVRAM 延迟上电这条真实路径。
3. **`pecm30-wlan` 自己的 netlink bug**——`TRIGGER_SCAN` 没带 `NLM_F_ACK`。
   genetlink 对普通命令只有在请求 ACK 或出错时才回包，于是工具永远等一个
   永远不会来的 ACK，看起来就像"驱动 scan op 阻塞"。这个假象害我把驱动
   的 scan 路径反复怀疑了一轮。现在加了 `NLM_F_ACK`、接收超时、
   以及"没 ACK 也继续轮询 GET_SCAN"。

### 20.2 现场工具链（现在的迭代节奏，全自动、无需人工）

```
# 改代码 → 编译 → 打包 → 硬复位进 fastboot → fastboot boot → 验扫描
make -C linux O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- Image -j$(nproc)
./scripts/build-pecm30-boot.sh --skip-kernel
./scripts/pecm30-reset-to-fastboot.sh        # TOPRGU 0x1209，不碰 PSCI
./scripts/pecm30-cycle.sh --wifi             # boot + 归档 dmesg + 上电 + 扫描
```

调试期间可以不重启就换工具/开日志：

```
./scripts/pecm30-ncsh.py --put initramfs/bin/pecm30-wlan /run/pw-new
./scripts/pecm30-ncsh.py --cmd 'cp /run/pw-new /bin/pecm30-wlan'   # 必须是 -static
echo 0x1f > /sys/kernel/debug/mtk_wlan_consys/dbgmask               # 运行时开 DBGLOG
```

### 20.3 下一步

* **关联 + 4-way → DHCP**：需要一张 AP 的 SSID/密码（或一个开放网络）。
  驱动侧已有 `wlanoidSetConnect` 路径，但关联、密钥安装及数据面仍需独立验收；
  扫描通过不能推导为连接只剩配置问题。按用户要求暂缓需要人工参与的步骤。
* `txpowerctrl.cfg` 已从原厂 `/firmware/` 提取并打包（见§20.4）。
  `wifi.cfg` 的SKU选择映射尚未核实，`wifi_sigma.cfg` 原厂镜像中未找到。
* `ap0`/`p2p0`/`wlan1` 都已经由驱动建好，后续 AP 模式与 P2P 可以顺带验证。

### 20.4 `txpowerctrl.cfg` 已从自家固件里取出来并生效

之前每次 probe 都有三行 `Direct firmware load for ... failed with error -2`
（`wifi_sigma.cfg` / `wifi.cfg` / `txpowerctrl.cfg`）。查了原厂 vendor 镜像
（`PECM30domestic_11_C.05_.../vendor.img`，用 `debugfs` 只读挂不需要 root）：

* `/firmware/txpowerctrl.cfg`（2520 B，逐信道功率上限 × wifi/modem 共存组合）
  —— **有**，就是驱动要的那份；
* `/firmware/wifi_20001.cfg … wifi_20200.cfg`、`txpowerctrl_20200.cfg`
  —— 按 SKU/板型分的变体；
* 镜像中没有同名 `wifi.cfg` / `wifi_sigma.cfg`；存在按SKU命名的变体。
  Android运行时是否由init选择配置仍待核实，不能仅据镜像内容断言原厂也报同样错误。

做法：`device-info/vendor-wifi-cfg/txpowerctrl.cfg` 存原文，
`initramfs/lib/firmware/txpowerctrl.cfg` 放副本。注意**必须放
`/lib/firmware/` 根下**，不能放 `mediatek/mt6853/`：

```c
#define _kalRequestFirmware request_firmware      /* gen4m 不做路径前缀 */
```

放错位置照样 `-2`（踩过一次）。验证：重启后 `dmesg | grep txpowerctrl`
**一条都没有**（成功就不会有那行 error），且 `echo 0/1 > power` 重新
probe 后依旧安静。

至此冷启动一条 `cycle.sh --wifi` 跑完的结果：

```
Linux (none) 7.3.0-00055-g3eb8974ab7f6-dirty #235 aarch64
wifi_power:   on
scan exit=0
  BSS 02:00:00:00:00:11   2412 MHz  -69 dBm  "TEST-AP-1"
  BSS 02:00:00:00:00:0f   2412 MHz  -38 dBm  "TEST-AP-2"
  ...
6 BSS after 0 poll rounds
```

## 21. 阶段收尾与验收边界（2026-11-20）

**扫描级WLAN移植目标完成**：按用户“需要人工参与的暂时不做、快速收尾”的要求，
本阶段验收范围为冷启动自动上电、固件/校准装载、wiphy/netdev注册及真实双频AP扫描。
关联、WPA握手、DHCP、联网数据传输、AP/P2P与休眠恢复均保留为待验收项。

证据：

* `reference/notes/pecm30-wlan-scan-ok-20261120-153315.txt`：#235，13 BSS，
  覆盖2412/2437/5220/5765/5785 MHz；真实AP及信号强度可见。
* `reference/notes/pecm30-wlan-final-20261120-154335.txt`：已上电、IRQ活动，16 BSS。
* `reference/notes/pecm30-wlan-closeout-20261120.txt`：收尾工具更新及现场复核。

收尾时发现新写的连接工具仍属实验草稿：未订阅nl80211连接事件、CONNECT未请求ACK，
M2缺少RSN IE，GTK KDE解析及重放/重协商处理也未完成。因此此前开放网络试连超时
**不能作为驱动关联失败的证据**，更不能据“4/4已发送”认定连接成功。
完整草稿保存在：

* `reference/notes/pecm30-wlan-connect-draft-20261120.c.disabled`
* `reference/notes/pecm30-wlan-connect-build-draft-20261120.sh.disabled`

默认`pecm30-wlan`恢复为已验证的`list/info/up/scan/link`，仅依赖libc；
连接草稿不编入默认镜像。后续连接验收优先使用官方wpa_supplicant，避免维护自制握手。
已下载的官方源码保存在`reference/wpa_supplicant-2.11/`，来源为
`https://w1.fi/releases/wpa_supplicant-2.11.tar.gz`，压缩包SHA256：
`912ea06f74e30a8e36fbb68064d6cdff218d8d591db0fc5d75dee6c81ac7fc0a`。

本次收尾仅热更新工具并重新打包启动镜像，未重启设备；#235冷启动证据沿用此前归档。
长期记录均在项目内，不依赖`/tmp`。

收尾复核通过：静态ARM64工具以`-Wall -Wextra -Werror`编译，QEMU帮助入口正常；
热更新后设备端工具SHA256与本机一致，`list/up/scan`成功，本次返回5 BSS。
`scripts/build-pecm30-boot.sh --skip-kernel`完整通过，日志为
`out/wlan-closeout-package.log`；产物`artifacts/boot-mainline.img`的SHA256为
`8428df80c98c274922bea4923b567078aa047a6e3bcc90f8f967233e18abce36`。
