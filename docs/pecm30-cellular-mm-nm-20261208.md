# PECM30：原生 ModemManager / NetworkManager 数据接入

## 本轮实测

2026-12-08，目标序列号 `PECM30TEST000001`，运行 #303，通过 WLAN SSH 操作。
**原生 MM bearer → NM 连接、真实 IPv4 配置及断开收尾首次通过。**
这不是开放普通应用上网，也不是在 MM/NM 下重新做公网收发测试。

| 项目 | 实测结果 |
| --- | --- |
| MM 控制面 | `registered/home/attached`，主端口 `gsmtty1` |
| MM 真实数据端口 | 同组 `ccmni0 (net)`，不走 PPP 或伪造串口网卡 |
| bearer 创建/删除 | 创建真实 D-Bus 对象，初始 disconnected，不触发 PDP |
| NM 连接 | `nmcli connection up` 成功，设备状态 `100 (connected)` |
| MM bearer | connected，interface=`ccmni0`，IPv4 static |
| 地址/MTU | 本轮动态分配 `192.0.2.125/32`，MTU 1500，内核与 MM/NM 一致 |
| 默认路由/DNS | 默认路由仅 WLAN；不添加蜂窝网关或 DNS |
| 发送门控 | 全程 `probe=N`，TX IP 字节 0，没有 ping、DNS、HTTP |
| 被动下行 | 成功窗口 DMA RX 96 字节，门控丢弃；PIT 消费 2 项 |
| 断开 | NM deactivated，MM disconnected，真实 DEACT/ifdown、地址清除、DMA idle |
| 故障计数 | fault=0，MD exceptions=0 |

成功连接保持约 13 秒。96 字节是主机观察的被动下行，不是零计费承诺；信令及
未进入 AP 统计的下行不在这个数字内。此前单独限量公网往返的结果仍见
[PIT 根因与限量测试](pecm30-cellular-pit-probe-20261208.md)，不能替代本轮未做的
MM/NM 公网验收。

## 架构与所有权

- 外置构建原生 `n_gsm.ko`，直接包含当前树的 `drivers/tty/n_gsm.c`，不修改内核
  GSM 协议栈。模块 vermagic 匹配运行内核，显式加载，不加入启动镜像或自动加载。
- `pecm30-gsm-mux.service` 显式将 `/dev/ttyCCCI0` 切入已验证的 basic CMUX，
  line discipline 21。没有 PDP、IP gate、复位或 MM 服务管理权限逻辑。
- DLCI 1 为主 AT，45 为独立 NetAgent 确认 AT，44 只接收 URC，不发 AT 探测。
  原始 `ttyCCCI0` 在 native readiness 存在时标为 ignored。
- `MMBearerPecm30` 是真正的 `MMBaseBearer` 子类。所有 AT 都经 MM 的端口调度，
  worker 不打开原始 CCCI，不停止 MM，不执行复位、卸载或重启。
- worker 经有界 stdin/stdout RPC 请求 MM 发 AT，接收 EIF/CGEV/最终结果；沿用
  已验证的 APN、EPDN、NetAgent 和去激活证据解析。
- worker 在初始 network namespace 配置真实 `ccmni0`，绑定真实 source，确认地址
  和 MTU 后才向 MM 报告 READY。MM 向 NM 返回 NET port、static IPv4/32 和 MTU。
  不猜测网关、DNS，不建立 PPP，不让独立脚本与 MM 抢原始 AT。

就绪标记 `/run/pecm30-gsm-mux/ready.json` 为 root-private，包含目标序列号、PID、
进程 starttime 和固定端口映射。worker 必须核对真实 owner、新鲜健康 MD/DPMAIF、
home SIM、空地址/namespace、关闭 gate 和零预算后才允许启动 DMA。

## 实机发现并修正的集成问题

1. `GSMIOC_GETFIRST` 返回 `base + 1`，第一个可用端口为 1，不是 0。已按当前
   内核源码修正，并继续拒绝第二个 mux 的 65/129 等编号，不猜端口映射。
2. MM 的 `NONE_NO_GENERIC` 是独立哨兵值，不可与 PRIMARY/SECONDARY 按位组合。
   主/辅助端口现在传真正角色值，只有 URC-only 44 使用该哨兵。
3. 新鲜 native 通道首次 AT 正常，但 MM probe 关闭最后一个 fd 后，固件即使对
   再次 SABM 返回 UA，也不再回答 AT。attachment 现在持续持有 1/45/44 的 fd，
   **不在这些 fd 上读写 AT**，仅固定 DLCI 生命周期，所有命令/读取仍由 MM 独占。
   这解决的是 probe → modem 初始化交接，不宣称修复固件 native → raw 退出。
4. NM 未连接时的控制设备名为 `gsmtty1`，不是 bearer 激活后使用的 `ccmni0`。
   profile 绑定前者；实际 IP 接口仍由 MM bearer 正确报告为后者。
5. 固件 EIF family=3 同时给出 IPv4 和 `fe80::1`，EPDN 随后只报告 IPv4。
   已按原有 NetAgent 实测路径先配置并验证该 link-local，禁用 RA、autoconf、
   DAD/RS，使用 nodad/noprefixroute，再如实确认 family=3。只接纳 link-local，
   拒绝全局 IPv6；不向 MM/NM 提供 IPv6 bearer。NM 的 IPv6 disabled 配置随后
   清除 link-local，成功连接的内核最终仅有 IPv4。IP gate 从未开放。
6. `+EAPNINFO:` 异步通知曾混入 EPDN 查询结果导致安全拒绝。已为它增加专用 URC
   discard handler，保留真正的 `+EPDN:` 查询结果，不再笼统吞掉 EPDN。
7. MM 会将未知厂商 CME5636 标准化为 error100。native response parser 在标准
   parser 前捕获原始数字，再恢复真实错误码，保留 down ACK 的真实失败状态。
8. 最初安装器用 `cp -a` 继承了 staging 的普通用户 owner，NM 因 profile owner
   不安全拒绝读取。已修正为逐文件 `install -o root -g root` 并恢复受影响系统
   目录 owner；模式和 manifest 校验保留，不再复制 staging 的 owner。

## 流量与桌面保护

profile 为 `scripts/pecm30-cmnet-guarded.nmconnection`，UUID：

```text
09bfb223-02d2-4238-93a9-37d94b7cb1b2
```

限制：cmnet、home-only/46000、IPv4、metered、autoconnect=false、never-default、
ignore-auto-routes/ignore-auto-dns、IPv6 disabled，且临时仅允许 root 使用。

**root-only 不是正式桌面权限方案。** 实机的 `plasma-mobile-initial-start` 向导
忽略手动连接意图，在新 profile 出现后反复主动请求激活/取消，曾使 worker 在
CPIN 后取消，尚未启动 DMA。诊断期间短暂冻结该向导，修改 profile 权限后已
解冻；没有终止整个桌面、关闭 WLAN 或修改用户的向导完成状态。
当前普通桌面用户看不到这个诊断 profile，避免向导继续重连。待生命周期及
流量放行策略完成后再提供普通用户可操作的正式 profile。

失败的 first-port/角色/端口名对照未激活 PDP。EIF family 拒绝轮 TX/RX 均 0，
如实记录 activation uncertain 后按外部冷恢复处理；EAPNINFO 拒绝轮已有实际
DEACT/ifdown 证据、DMA idle，TX/RX 均 0。没有把失败轮改写成成功，也没有
为通过测试删除协议校验。

## 断开与下一连接的硬边界

成功轮实际观察到：

```text
AT+EAPNACT=0,1,1
+CGEV: ME PDN DEACT 1
OK
+EIF: 100, ifdown, 0
AT+EIF=100,"ifst","down",0
+CME ERROR: 5636
```

只有主通道匹配 AID 的 DEACT/OK、真实 ifdown、内核 DOWN 和 gate 关闭同时成立，
才按既有策略确认去激活完成。报告保持 `down_acknowledged=false`、
`down_completed_by_deactivation=true`，不把 CME5636 冒充 ACK 成功。
结果 `cleanup_errors=[]`、`pending_aid=null`、`dma_owner_retained=false`。

**目前仍是单次使用的 guarded bearer。** DPMAIF stop 会复位共享块，MD 接收
配置随之清零；下次必须外部显式 cold SCP/MD recovery。MM bearer 不偷偷停服务、
卸模块或执行固件复位，worker 的 preflight 会拒绝旧 DMA/MD 状态。
attachment detach 仍记录 `cold-recovery-required`，不得直接重试 raw/CMUX。

本轮收尾先删除 disconnected bearer，停止 MM/native attachment，确认 gate
关闭、AT 无 owner、DMA run/touched/pinned=0，正常卸载 DPMAIF，再显式冷恢复。
最终重新启动 native attachment 和 MM，已复核 registered/home/attached、无
bearer/netns、ccmni0 DOWN/无地址、DMA/probe OFF、source/预算/计数0、
`md_pit_init=4000008f`、HS2=Y、exceptions0，默认路由仅 WLAN；向导已解冻。
没有刷分区、切换 USB 角色、重启整机或使用其他序列号的 ADB 设备。

## 文件、构建与证据

```sh
sh scripts/build-pecm30-mm-nm-bundle.sh
python3 scripts/test-pecm30-cellular-mm.py
```

部署包：`out/pecm30-mm-nm-20261208/staging/`，包含 manifest、安装器、native
module、MM plugin、依赖 helper、udev、service、root-only NM profile。
安装器默认 dry-run；`--execute` 核对序列号、root、MM/MUX inactive、manifest、
模块 vermagic，备份旧文件后只安装/重载配置，不加载模块或启动连接。

实测二进制：

```text
libmm-plugin-pecm30.so
ba30f347b04f71359decaaef2b2f0eee666e1025d94b1b85f32b15f9d693ad90
n_gsm.ko
6d45a1d46d341e4adec3d47169cce236e3981a45eaa35070320cfe916b78e94c
```

既有修正 DPMAIF/loader 继续使用，未为本轮重编或替换。
27 项新增集成测试涵盖真实 NativeBackend 的合成生命周期、原生端口 fd 保持、
取消、错误绑定、link-local 配置/拒绝全局 IPv6、门控和安装权限等；C 协议测试
3094 组检查并启用 ASan/UBSan。完整相关回归 12 套、177 项 Python 用例通过，
native/AArch64 各 25,078 组 driver 与 88,832 组 descriptor 检查通过；外置模块
W=1、插件 Werror、ShellCheck、systemd unit 校验和包 manifest 校验通过。

永久私有证据：`artifacts/pecm30-mm-nm-preparation-20261208/`；设备 worker 证据
在 `/var/lib/pecm30-cellular-mm/sessions/`，旧文件备份在同目录 `backups/`。
原始 AT/journal 包含设备与网络标识，不作为脱敏公开日志发布。

剩余：无冷复位重连、固件退出 MUX、MM/NM 下限量公网复验、正式用户 profile、
DNS/路由/流量策略、长期稳定性及电源/休眠集成。普通数据放行尚未完成。
