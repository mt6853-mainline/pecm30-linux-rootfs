# PECM30 移动数据准备与 30 MB 流量约束（2026-12-07）

后续 2026-12-08 已实现并热加载 DPMAIF/raw-IP 首版，队列启停与驱动内流量
保护已通过零 IP 字节验证；PDP 激活仍报 5841，没有完成真实联网。
本页下述“尚无网卡/只有格式”的内容是 12-07 准备阶段快照，最新状态见
[数据驱动首版与验证边界](pecm30-dpmaif-20261208.md)。

12-08 本地续作还纠正了激活索引：EAPNSET 1/2 对应首个唯一 APN 的
EAPNACT cmdIndex=0，不是此前实测所用的 1；ifst=20、接口取 transIntfId % 100。
解析/清理回放与动态 source 本地构建已补，但没有向手机发修正激活，也未验证联网。
见 [联网前本地准备](pecm30-cellular-local-preflight-20261208.md)。

## 当前边界

用户说明 SIM 只有 **30 MB** 流量，不能按普通不限量卡测试。
本轮只准备配置、分析原机 RIL 和验证本地描述符，不激活 PDP、不发蜂窝 IP 包。
没有测速、下载、DNS/HTTP 探测、电话或短信，也没有改 USB 角色、重启或刷机。
构建与文件部署通过主机/WLAN 完成，不通过 SIM。

目标序列号 `PECM30TEST000001`，#303 内核，WLAN SSH `192.0.2.159`。
部署后 ModemManager 仍为 `registered/home/attached`，异常计数 0，默认路由
仍在 `wlan0`。**仍没有蜂窝网卡或可用的数据 bearer，不能称为已能上网。**

## 已部署手动测试配置

配置源：
`rootfs/archlinuxarm/etc/NetworkManager/system-connections/pecm30-cmnet-manual.nmconnection`。
已安装到手机同名 `/etc/NetworkManager/system-connections/` 文件，`root:root 0600`；
准备阶段只执行 `nmcli connection load`；随后按用户要求进行了一次受保护的
`connection up`，在创建 bearer 阶段被拒绝，见下节。
rootfs 构建脚本也为此文件设置 0600，避免下次重建丢失配置或被 NM 拒绝。

| 项目 | 设置 |
| --- | --- |
| 名称 | `PECM30 cmnet (manual, 30MB)` |
| UUID | `5ef09435-dd8f-46c7-ac93-44b44a551a18` |
| APN / 网络 | `cmnet` / `46000` |
| 自动连接 / 自动 APN | 均关闭 |
| 漫游 | `home-only=true`，不允许自动漫游 |
| 计费提示 | `connection.metered=yes` |
| IPv4 | 不设默认路由、不接受自动路由或 DNS |
| IPv6 | 暂时禁用，避免未经隔离的自动配置流量 |

`metered` 是给应用的提示，**不是硬限额**；没有默认路由也不是防火墙。
当前真正阻止误拨号的是专用 MM 插件的 `create_bearer=Unsupported`，本轮
保持它不变。不要为了试配置而去掉这个保护或改回 generic PPP。

当前运行内核没有 `CONFIG_NF_TABLES`，虽然已装 `nft` 命令，实际创建 Netlink
socket 返回 `Protocol not supported`。不能声称已经部署 nftables 字节配额。
旧 xtables 也没有 quota 支持。正式 IP 测试前仍须完成可验证的隔离/限额机制。

## 按要求快速连接尝试（22:29 CST）

2026-12-07 14:29:36 UTC，再次核对目标序列号和已部署插件 SHA256 后，
执行一次 `sudo nmcli --wait 10 connection up uuid 5ef09435-dd8f-46c7-ac93-44b44a551a18`。
没有移除 bearer 保护，也没有重复尝试 CGACT/EAPNACT。

结果：nmcli 返回 4，表面错误为 `Unknown error`；MM/NM 日志明确显示已通过
register/attached 阶段，但在 bearer 阶段拒绝：

```text
couldn't create bearer: PECM30 control-plane only: DPMAIF/ccmni data path is not implemented
failed to connect modem: Unsupported: PECM30 control-plane only: DPMAIF/ccmni data path is not implemented
```

这次**未能进行真正的蜂窝 IP 连通测试**。没有数据 bearer 或蜂窝网卡，因此没有
发送 ping、DNS、HTTP 或下载，也没有用 WLAN 的公网结果冒充蜂窝成功。
已取消该配置的连接请求；最终状态仍为 `registered/home/attached`、无 bearer、
异常 0、GSM autoconnect=no，活动网络和默认路由仍只有 WLAN。

证据：`artifacts/pecm30-cellular-prep-20261207/quick-connect-attempt.log` 与
`quick-connect-reason.log`。下一步仍必须实现 DPMAIF/ccmni 数据通路和流量隔离，
之后才能做限量 IP 验证；不能把这次连接请求当作联网通过。

## MT6297 数据面本地进展

使用用户镜像中的原厂 MT6853 内核分支：

- 路径 `reference/oppo-kernel-mt6853`，分支 `android-12`。
- remote `https://github.com/Osilvfe/android_kernel_oppo_mt6853.git`。
- 提交 `0322de2fcec98f0938b9475e1014eb8cb9ac64a3`。
- 依据 `eccci/mt6853/ccci_config.h`、`hif/ccci_hif_dpmaif.h`、
  `hif/ccci_hif_dpmaif.c`、`hif/dpmaif_drv.c` 与原厂 `port_net.c`。

新增 `out/pecm30-dpmaif/pecm30-dpmaif-format.h`，仅有纯软件格式辅助函数：

- 小端 BAT、DRB 编码与 **MT6297 的 16 字节 PIT** 解码，不使用旧 12 字节 PIT。
- 首版线性 IP 包为 message DRB + payload DRB；不把 16 字节 CCCI header
  当作 IP payload 发进 DMA。message.channel 是 ccmni 索引，不是 AT/CCCI 通道号。
- BAT/DRB 的 40 位 DMA 地址和范围检查，拒绝地址截断、跨界和超长输入。
- RX 区分 message/payload、fragment、IG dummy、DP drop、checksum/error。
  提供 BAT 缓冲地址/长度校验，但尚不实现 DMA 所有权、分片拼接或 BAT 回收。
- UL 硬件索引以 **4 字节 word** 为单位，一个 8 字节 DRB 占两个 word；
  两个 DRB 的初始单包提交应计四个 word。拒绝越界/奇数索引。

关键原厂配置已核对，不能套用未启用分片时的默认值：

| 参数 | 本机原厂配置 |
| --- | --- |
| RX / TX queues | 1 / 4 |
| BAT / PIT / 每队列 DRB entries | 8192 / 16384 / 2048 |
| packet / fragment buffer | **1664 / 1920 字节**，启用 `HW_FRG_FEATURE_ENABLE` |
| BAT / PIT / DRB entry bytes | 8 / 16 / 8 |
| RX 特殊处理 | `_97_REORDER_BAT_PAGE_TABLE_`、`_HW_REORDER_SW_WORKAROUND_` |

测试直接提取同一原厂 header 中的实际结构体，与新格式逐字节比对。
native ASan/UBSan 与 AArch64 静态交叉编译/QEMU 各通过 **88,832** 组正常向量，
另有零长度、地址溢出、缓冲越界、无效索引等拒绝测试。
**这是格式测试，不是 DPMAIF 硬件或蜂窝收发验收。** 未映射寄存器、启用 DMA、
请求 IRQ、创建假网卡或改动正在运行的基带模块。

## 初始化前置条件

原厂 DTS 定义 AO `0x10014000`、PD `0x1022d000`、PD_MD_MISC `0x1022c000`、
SRAM `0x1022e000`，均为 0x1000；IRQ 为 SPI 209 level-high，capability=14。
MT6297 在 AO 内再分 UL(+0)、DL(+0x400)、MD DL(+0x800)，
PD 内分 UL(+0)、DL(+0x100)、RDMA(+0x200)、WDMA(+0x300)、MISC(+0x400)。

正式驱动仍需完成：

1. 合法的 platform/DT 资源、DPMAIF_MAIN 与 CLDMA_BCLK 时钟和电源所有权，
   不把现有 loader 的临时 clock vote 当作正式驱动 PM。
2. 原厂 `drv_dpmaif_common_hw_init()` 包含 WDMA、MD 域/地址 remap、interrupt mask
   和 power flag；不能只设置 BAT/DRB 基址便放开 DMA，也不能照搬 PCIe t7xx。
3. coherent ring/streaming buffer 的 DMA API、同步屏障、IRQ/NAPI、IG dummy、
   fragment 与乱序 BAT 回收；错误/停机时先停 DMA 再释放，禁止设备仍 DMA 时卸载。
4. 真实 raw-IP ccmni 数据口及 APN 激活/地址绑定；数据测试保护到位后才能开放 MM bearer。

## 原机 RIL 追加核查

仍使用原机 2024 vendor 的 `libmtk-ril.so`，没有拉第三方固件。
IDA 核对 `convertFailCauseToRilStandard`，地址 `0x33aadc`：
现有 EAPNACT 返回的 **5841 会落到未知错误 0xffff**，不在其已知厂商码白名单。
因此没有依据把它命名为欠费、APN 错误或 DPMAIF 缺失；这些解释都尚未证明。
静态路径证据保存于 `artifacts/pecm30-cellular-prep-20261207/ril-cause-5841.json`。

`requestSetupDataCall` 为 `0x327990`；`updatePdnInformation` `0x325a68`
包含 `AT+EPDN=%d,"ifst",%d` 的接口状态同步。只记录后续绑定线索，
本轮没有试发它或再次激活，也不重试已知挂起的 CGACT/EAPNSET 查询。

## 后续首次 IP 验证的限制

以下是执行条件，不是已部署的硬限额：

- 先隔离数据接口与桌面进程，禁止转发、默认路由、系统 DNS 和 IPv6 自动配置；
  WLAN SSH 保留，不能靠断 WLAN 迫使应用走蜂窝。
- 在激活前装好并验证默认拒绝规则及字节/时间保护；当前 nft 不可用时先补实现，
  不能悄悄退化为只靠 `metered`。
- 首次最多向单个数字 IPv4 地址发送 3 个、每个 payload 16 字节的 ICMP echo，
  不用域名，不做 HTTP/TLS、联网检测或测速；10 秒内结束，不自动重试。
- 首轮主机侧 RX+TX 观察预算不超过 **64 KiB**，异常立即停数据连接并保存计数，
  不把 30 MB 总额当作可以反复耗尽的测试预算。
- 网卡统计/防火墙计数不是运营商精确计费；下行在本机丢弃也可能已被计费，
  不能保证某个本机计数就是 SIM 的实际扣量。

验证入口：

```sh
python3 scripts/test-pecm30-cellular-prep.py
python3 scripts/test-pecm30-modemmanager.py
python3 scripts/test-pecm30-modem-at.py
python3 scripts/test-pecm30-md-ring.py
bash -n scripts/build-pecm30-rootfs.sh
```

部署证据 `artifacts/pecm30-cellular-prep-20261207/profile-state.log`。
当前没有执行上述蜂窝 ping；准备配置和格式辅助函数已完成，实际数据通路仍待开发。
