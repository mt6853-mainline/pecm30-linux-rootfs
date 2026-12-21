# PECM30 插卡、注册与移动数据 bring-up（2026-12-07）

2026-12-08 后续已增加实际 DPMAIF/raw-IP 数据驱动，零 IP 字节的 DMA 启停和
保护验证通过；EAPNACT 仍报 5841，未完成公网收发。下述无网卡/待实现为本页
12-07 阶段记录，最新进度见 [DPMAIF 首版](pecm30-dpmaif-20261208.md)。

## 实测边界

目标序列号 `PECM30TEST000001`，#303 内核，WLAN SSH 保持可用。
固件 `MOLY.NR15.R3.TC16.S.PR2.SP.V1.P57, 2024/08/14`，使用原机固件/NVRAM。
用户已插 SIM，本轮没有热拔卡、切 USB 角色、刷分区、拨号或发短信。

已通过：

- `CFUN=1` 开启射频；初始 SIM busy，初始化后 `CPIN: READY`。
- `COPS?` 返回 `0,0,"China Mobile",11`。
- `CREG?`、`CGREG?`、`CEREG?` 的注册状态均为 1（本地注册）。
- `CGATT?` 返回 1，分组域已附着。
- Linux 内 SCP/MD 冷复位后重新开启射频，再次 SIM READY、注册与附着成功。
- 上述验证过程 `md_exceptions=0`。

后续 ModemManager 控制面已接入并显示真实注册状态，见
[桌面接入记录](pecm30-modemmanager-20261207.md)。
尚未通过：移动数据 IP 收发、通话、短信与长期稳定性。
AcT=11 只是固件上报值，`C5GREG?` 返回 0，不能据此直接验收 5G SA/NSA。
`CSQ` 返回 99,99；`CESQ` 有扩展字段，信号质量解析仍待接入。

## 标准 PDP 不是当前可用路径

从本机 `serviceproviders.xml` 确认中国移动 Internet APN 为 `cmnet`。
`CGDCONT=1,"IPV4V6","cmnet"` 返回 OK，但查询没有上下文；
`CGACT?` 返回 cid 0..8 全 0，`CGDATA=?` 返回 ERROR。
`CGACT=1,1` 等待 45 秒没有最终结果，随后 `AT` 也无响应。
q5 TX/RX 均已消费、APCCIF BUSY=0、异常 0，不能归因为 AP 没有敲门铃。
已使用经验证的 `pecm30-md-runtime-test --cold-scp` 恢复 AT 与注册。

不得连续重试该激活命令或把 WLAN 的 ping 当作移动数据成功。
设备当前只有 WLAN/USB 等接口，没有蜂窝 netdev；PPP 也未启用。

## 原厂 RIL 与 MIPC 参考

只读提取原厂 C.05 `vendor.img:/lib64/libmtk-ril.so`，通过 IDA MCP 检查：

- `RmcDcCommonReqHandler::activatePdn`，地址 `0x22f120`：
  `EAPNACT=1,"<apn>","<type>",<cmdIndex>`，预期 `+CGEV: ME PDN ACT`。
- `requestSyncApnTable`，地址 `0x23fc48`：`EAPNLOCK=1`，同步 `EAPNSET` 的
  用户/密码及分号分隔参数，最后 `EAPNLOCK=0`；首个 cmdIndex 为 1。
- 单 SIM 初始化发送 `EDALLOW=1`；本机实测返回 OK。

本机实测设置 `cmnet` 参数、lock/unlock 均 OK，但激活返回 `CME ERROR: 5841`，
没有建立 PDP；该错误原因尚未确认。`EAPNSET="cmnet",0` 也无最终结果，
禁止把它当作可靠查询或加入自动重试。旧 RIL 来自 2021 C.05，运行的 MD 为
2024 版本，不能假设二者命令接口完全一致。

用户指定的 MT6895-Mainline 组织下 `modemmanager-mtk-soc`，
`mtk-soc-1.24.2`，提交 `7b55aa04ad250dec7bd0d2fb5b458cd3df9d0763`：
其参考插件使用 MIPC TEST/OPEN/DATA_ACT 控制直接 IP bearer，不依赖标准 PDP。
参考 codec 的通过不代表 PECM30 数据业务通过。

参考内核 `6.18-mt6895-oplus-qqcandy` 的 `port_cfg.c`/`ccci_core.h` 把
`ttyCMIPC1` 映射到 CCIF q5，TX=217/RX=216。本机旧官方 MT6853 端口表没有
该端口。实验只发一个无数据激活的 MIPC TEST，MD 消费后没有 CNF，约 5 秒后
异常计数变为 1；异常区明确记录：

```text
Assert fail: ccci_apis.c 1574 0xd9 0x0 0x0
```

`0xd9` 正是 217。因此已否定这组跨平台通道映射，不再重试，不能把 MIPC
作为本机已验证的数据路径。实验模块/工具已归档到证据目录 `mipc/`，从当前
工作源码和正式脚本中移除入口；设备恢复原稳定模块后再次注册，异常计数 0。
不应直接把新平台端口表或 PCIe t7xx DPMAIF 当作 MT6297 SoC 可用驱动。

## 原机现有 vendor 与后续方向

为排除旧 C.05 RIL 的版本差异，直接从目标手机当前 `super` 只读提取 vendor：
读取 LP 元数据，建立只读 device-mapper 映射；其为 EROFS，主线内核未启用该
文件系统，因此把 389,038,080 字节镜像读回工作区，由本机 `fsck.erofs --path`
提取单文件；未挂载写入，结束后已删除该映射。

- vendor 安全补丁 `2024-10-05`，增量版本 `1728657252482`。
- 当前 `libmtk-ril.so` SHA256：
  `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。
- IDA：`activatePdn` `0x323adc`，`requestSyncApnTable` `0x3373b0`，
  `requestSyncDataSettingsToMd` `0x3399d8`；仍使用 `EAPNACT/EAPNSET`。
- `isMipcSupport` 读取 `ro.vendor.mtk_mipc_support`，默认 0；本机 vendor
  属性没有启用它。这与 217 通道断言一致，不能因为库含 MIPC 符号就判断支持。
- 按当前 RIL 补发 `EDALLOW=1`、`EDALLOW=2,1`、`ECNCFG=1,0,,0`
  （数据开、漫游关、非 IMS 测试模式），全部 OK；再锁表、清表、同步 cmnet、
  解锁和激活，仍返回 5841。但 AT 未被这次激活卡住，SIM/注册/附着复查通过。

下一步应补本机 MT6297 DPMAIF 数据面，并继续定位 5841，不能再猜 MIPC 通道。
官方 `arch/arm/boot/dts/mediatek/mt6853.dts` 的依据：

| 资源 | 本机官方定义 |
| --- | --- |
| AO | `0x10014000`，长度 `0x1000` |
| PD | `0x1022d000`，长度 `0x1000` |
| PD_MD_MISC | `0x1022c000`，长度 `0x1000` |
| SRAM | `0x1022e000`，长度 `0x1000` |
| IRQ | SPI 209，level-high |
| capability | 14 |
| 时钟 | DPMAIF_MAIN 与 CLDMA_BCLK，来自 mddriver clock 列表 |

参考实现位于同一官方树的 `eccci/hif/ccci_hif_dpmaif.c`、`dpmaif_drv.c`、
`dpmaif_reg.h`（MT6297 分支）与 `drivers/misc/mediatek/ccmni/`。
当前尚未初始化 DMA、创建蜂窝接口或收发蜂窝 IP 包，5841 的根因仍未确认。

最终 `final-state.log`：`CFUN=1`、SIM READY、中国移动注册、CGATT=1，
`ccism_hs2_seen=Y`、`md_exceptions=0`、`at_rx_dump=0`；MIPC 端点不存在，
只读 vendor device-mapper 映射也已清理。此时源文件已恢复插卡前稳定版，
本地重建模块与设备稳定模块 SHA256 都为
`4607a3bb4dbc6cd6d1bd2fd0b3aef33f2c18f85c8ff262f4bbe746ae5601b2fc`。

## 工具与证据

`scripts/pecm30-modem-at.py`：严格核对序列号、HS2 与异常计数，flock 串行发送，
按完整行判断最终结果，超时立即停止；默认遮蔽长数字标识符。
默认只查询状态，不自动开启射频或激活数据。

```sh
sudo python3 /home/alarm/pecm30-modem-at.py
sudo python3 /home/alarm/pecm30-modem-at.py ATE0 AT+CMEE=2 AT+CFUN=1
sudo /usr/local/sbin/pecm30-modem-at --radio-on --wait-registered
```

`--radio-on` 是显式开启射频，`--wait-registered` 最多等待 90 秒，要求 SIM
READY、CEREG 状态 1/5、CGATT=1 同时满足；遇到 AT 超时立即停止，PIN/PUK
不猜测。只加等待选项不会自动开启射频。`registered-check.jsonl` 已实测通过。
脚本已安装到设备 `/usr/local/sbin/pecm30-modem-at`。
后续由 ModemManager 持有 TTY 时，原始 `/dev/ccci_at` 会返回 EBUSY；这是
防止抢读的保护，不是 AT 再次失效。此时使用 `mmcli -m 0` 查询，只有需要
低层诊断/复位时才先 `systemctl stop ModemManager`。
启动脚本改为默认关闭 AT payload 内核日志，避免以后把 IMSI 写入 dmesg；
同时加强序列号检查，拒绝相互冲突的 cmdline serial token。
本地 AT 单元测试 8 项、ring ASan/UBSan 通过；失败的 MIPC 实验不属于通过项。

证据位于 `artifacts/pecm30-modem-sim-20261207/`。
初始原始日志可能含 SIM 标识符，权限 0600，不应整份公开；JSONL 工具默认遮蔽。
原厂 RIL 和反编译片段位于该目录的 `vendor-ril/`，不用第三方固件。
