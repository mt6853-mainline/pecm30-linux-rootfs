# PECM30 移动数据联网前本地准备（2026-12-08）

同日后续已按用户授权进行了实测：动态 source 与门控零流量验证通过；索引 0 激活
只收到 EWIFIPDNACT URC，8 秒及随后 65 秒被动接收均无结束回复，未上公网。
已冷恢复并重新注册，DMA OFF、异常 0。下文“本地/未部署”为准备阶段快照，最新见
[实机验证记录](pecm30-cellular-device-test-20261208.md)。新增设备执行器另列于该页，
不改变本页离线 planner 的默认行为。

本轮按“本地完成联网前工作”推进：**没有访问手机、SSH/ADB、发 AT、启用 PDP、
发送蜂窝包、切换 USB 角色、刷机或重启**。SIM 仍按仅 30 MB 保护。
以下协议结论来自原机 RIL 的只读 IDA 分析；成功用例全部是合成数据，不是实测联网。

## 原厂流程复核与纠错

仍使用原机 2024 `libmtk-ril.so`，SHA256：
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。
完整函数、bitmap 常量及减一指令保存在
`artifacts/pecm30-dpmaif-20261207/ril-pdn-codec-evidence.json`。

### EAPNACT 索引不是 EAPNSET 索引

- `requestSyncApnTable`（`0x3373b0`）为首个、无重复 APN 的配置保存
  `s_ApnCmdIndex=1`，用户名/密码参数为 1，其他参数为 2。
- `getCmdIndexFromApnTable`（`0x3289dc`）返回保存值 **减 1**；反汇编也有
  `LDR W8, [...]`、`SUB W0, W8, #1`，不是只依赖反编译器参数类型。
- `requestSetupDataCall`（`0x327990`）直接把这一返回值传给
  `activatePdn`（`0x323adc`）。因此当前单个 cmnet/default 配置对应：

```text
AT+EAPNSET="cmnet",1,"",""
AT+EAPNSET="cmnet",2,"type=default;..."
AT+EAPNACT=1,"cmnet","default",0
```

此前实际返回 5841 的尝试使用了最后参数 **1**，没有复现这里的减一。
本轮只修正本地计划，**尚未向手机发最后参数 0，不能宣称 5841 的根因已证明或已修复**。
重复 APN 的 +100 分支不在首轮单 APN 工具的实现范围内。
裸 `EAPNSET="cmnet",0` 与这里的 `EAPNACT ... ,0` 是不同命令；前者已知会挂 AT，仍禁用。

### EPDN 接口/地址绑定

`requestSetupDataCall` 调用 `updatePdnInformation(aid, 3, 16)`；
`getProtocolClassBitmap`（`0x359954`）使用 `[1,2,4]`，故实际命令是
`AT+EPDN=<aid>,"ifst",20`，不是把 3 当 bitmap 后得到 19。

`updatePdnInformation`（`0x325a68`）解析的首轮响应字段为：

```text
+EPDN: <aid>,"new",<rat>,<transIntfId>,<mtu>,<addressType>,<addr1>[,<addr2>]
```

`getInterfaceId`（`0x34362c`）及 `NetAgentService::configureNetworkInterface`
（`0x41a348`）共同确认接口编号为 **`transIntfId % 100`**，不是 AID，
也不能默认始终为 ccmni0。首轮只接受本驱动已支持的 0..20，且必须与已加载
`netif` 完全一致；不匹配则关闭/清理，不自动改驱动、猜接口或重新激活。

`EPDN "addr"` 的 IPv4 行类型为 1、IPv6 行类型为 5；后者是 16 个十进制
octet 的点分格式，可附带前缀长度。`EPDN "mtu"` 的 IPv4/IPv6 类型则为 1/2，
与地址行的 1/5 不同。首轮可解析双栈，但**只配置 IPv4**；地址必须与 `ifst`
返回的 IPv4 相同，MTU 必须明确且符合驱动的 68..1500 限制，不猜默认值。
首轮只支持新的 RAT=1 路径；update、IWLAN、未知格式均保守停止。

### 关闭参数也不是激活索引

`deactivateDataCall`（`0x336cc8`）中的最后参数是**映射后的关闭原因**：
普通关闭用 1，输入原因 2/3/2005/2006 分别映射为 7/8/9/11。
本地状态机仅用成功响应中明确见到的 AID，普通关闭计划为
`AT+EAPNACT=0,<aid>,1`；不能把激活索引 0 复制到关闭命令，也不能猜 AID。
原 `ril-pdn-queries.json` 对“command index”的描述已更正。

## 动态源地址的驱动准备

原 `probe_source` 只读加载参数存在时序问题：PDP 地址要在激活后才能得知，
但 DMA 可能需要在激活前就启动，不能要求提前编造 IP 或为改 IP 在已激活时重建 ring。

本地模块现在允许 root 在**首次 probe 开窗前**通过 `probe_source` 绑定已解析的
IPv4 地址，权限 0600；可在 DMA 已运行但 gate 尚关闭时完成，不需要卸载驱动。

- 来源地址必须是可用 IPv4 unicast；允许运营商私网/CGNAT，拒绝 0/8、loopback、
  link-local、multicast、broadcast 和与 target 相同的地址。
- 已绑定地址不允许换成其他地址；首次开窗前同值写入幂等。
- `used` 或 `armed` 后拒绝写入，faulted 时拒绝写入；所有权锁与 guard 锁保护状态。
- 写源地址**不启动 DMA、不开 gate、不清计数、不重置 used/deadline**。
  原有三包、ID 6853、10 秒和 64 KiB 保护不变，target/netif 仍只读。

源码 `out/pecm30-dpmaif/module/pecm30-dpmaif.c` 与 `pecm30-dpmaif-guard.h`。
该版本只在本地构建，**手机仍是此前部署的只读 source 版本**，没有热加载或自动加载。

## 离线计划与失败清理

新增 `scripts/pecm30-cellular-plan.py`，无参数仅打印协议计划；`--replay` 仅使用
显式标注 synthetic 的 JSON。**没有 live backend 或 --execute 入口**，不会打开
设备、调用 SSH/ADB、修改 sysfs、执行 netns/ping；输出的命令数组也只是计划。
复用的 Session 状态机通过假 AT/假操作验证顺序及失败分支，不代表这些操作已部署。

离线流程包括：

1. 固定序列号、HS2、home 注册/附着、AT 独占、NM unmanaged、新 driver、关闭 gate
   和零流量等前置检查；不自动停 MM、开射频、复位或重试。
2. 先隔离接口与禁 IPv6/转发，再启动 gate 关闭的 DMA；同步 APN，只激活一次。
3. 解析成功 AID→ifst→地址→MTU，检查接口索引，绑定 source；不把 OK 当作已激活。
4. 仅计划独立 netns 内的 /32 源地址与一个目标 /32 路由；不加默认路由、网关、DNS。
5. 仅计划 3 个 payload 16 字节、ID 6853 的数字 IPv4 ping；6 秒命令超时，
   驱动仍为 10 秒窗口、64 KiB 观察预算。核对 DMA TX/reclaim、netdev RX 和应答，
   不把 ping 的 transmitted 字样当成硬件完成；无 IRQ 时单独注明 IRQ 未观察到。
6. 无论成功失败都尝试关闭 gate、link down、确认 DMA idle；已知 AID 才能关闭 PDN。
   AT 超时/残帧后不再继续发 AT，不自动冷复位。未确认 idle 时保留 DMA owner/buffer
   及隔离；关闭响应缺失/错 AID 时保留 pending 状态，不宣称清理成功。

5800 系错误没有臆断分类；5841 原样报告、立即停止，无循环换 APN/索引。
完整原始响应不出现在报告中，避免把 URC 中的身份标识写进可分享输出。
预算不是运营商计费保证：下行到达 DMA 前已可能计费，丢弃不能撤销。

## 本地验证与工件

```sh
python3 scripts/pecm30-cellular-plan.py
python3 scripts/pecm30-cellular-plan.py --replay scripts/tests/pecm30-cellular-success.json
python3 scripts/test-pecm30-cellular-plan.py
python3 scripts/test-pecm30-dpmaif.py
python3 scripts/test-pecm30-cellular-prep.py
```

当前通过 26 项协议/生命周期测试（包含多组故障注入）、native ASan/UBSan 与
AArch64/QEMU 各 23,999 组 driver 检查及 88,832 组 descriptor 检查。
MM、AT、CCIF 回归与 runtime-test ShellCheck 通过，W=1 模块交叉构建无警告。
成功 fixture 全部为 reference-derived 合成数据；5841 分支测试也不是新实机激活。

工件目录：`artifacts/pecm30-cellular-local-20261208/`，包含本地模块、回放报告、
回归/构建日志、SHA256SUMS；不放 `/tmp`，不覆盖旧设备测试日志。
本地模块 SHA256：`56095585de7a3bff26eaf10c81daf9da7c3cd6526c663efbf19d14a5cc39de71`。

## 尚不能标记联网成功

下一次获准实机测试时，先验证新版模块动态 source 接口仍默认拒绝普通 IP，
再通过现有独占 AT 工具进行**一次**修正索引的激活，核对真实成功响应是否符合
本地 codec，再绑定地址、运行隔离限量验证。不要把 replay 当成可部署执行器。
在此之前 MM bearer 继续 Unsupported、NM 不接管 ccmni，不开放桌面普通上网。

**5841 是否由激活索引导致、真实 EPDN 地址/接口分配、DMA completion/RX IRQ 和
公网收发仍待实机验证；正式 PM/reset/睡眠集成也未在本轮完成。**
