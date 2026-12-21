# PECM30：限次注册恢复与 CCISM 初始化边界实测

这是前阶段验收快照；后续插件 9e14、MM/ready 自动生命周期恢复和主动注销对照
见[最新进程恢复记录](pecm30-radio-owner-recovery-20261210.md)。下面的 a55 插件、
完整包路径和“独立 MM restart 关系待补”描述只代表本阶段当时的状态。
更晚的[原厂基线订正](pecm30-radio-auto-recovery-stock-ccism-20261210.md)已证实
本机SCP-CCISM未启用；下面“原厂 AP 正常 clear”只适用于有条件启用的通用路径。

## 已取得的结果与边界

2026-12-10，固定 serial `PECM30TEST000001`。本轮先在原 boot
`69721769-246d-4ecb-8d2c-bf32c952054c` 部署新 MM 插件，再有序交接到新 boot
`738f9bcd-5953-44ef-aab1-9b065dcf2a98`，保持 #303、同一临时镜像和同一批内核模块。

1. MM 原厂自动选网入口和限次恢复策略已部署。仅重启 MM 的升级实际用时约15秒，
   原生 MUX PID 不变、MD/SCP 未复位，恢复 home/attached/NR。
2. 新插件在原 boot 和新的自动启动 boot 均实际通过 LTE-only → 全 RAT 自动 NR
   往返；mode、真实注册技术、home/attached 和有效信号均独立检查，未启数据。
3. 新 boot 仍由 systemd 一次完成 SCP/HS2/AT/MUX/MM/注册，没有 SSH 手工接续。
   kernel-start 在 boot10.257秒开始、33.975秒结束；真实 RBREADY 为19毫秒。
4. **CCISM 在 CCISM_DONE/MD_STATE 通知前就已全零**，不再仅凭最终静态快照猜测
   是后面通知才清坏共享区。下面给出两个阶段的实测。
5. 修正只读注册验收不能重跑的问题。新 boot 单独重跑 ready 后，原始注册、
   kernel/BROM 记录 SHA 和 MM/MUX PID 均不变，未重复硬件初始化。

这不是完整掉网恢复或在线基带睡眠验收：未人为制造真实失网，未尝试整机 suspend，
SA/NSA、跨覆盖切换和长期功耗仍待验证。完整目标保持 active。

全程无短信、拨号、APN/IMS/PDP 或蜂窝 IP 测试；bearer 空、DPMAIF/ccmni0 不存在，
蜂窝 profile 禁止自动连接、默认路由仅 WLAN。四个 NV 挂载仍 ro/norecovery，
未刷分区、写 NV/固件指令、切 USB 角色或交接 AP IMU 引脚。

## MM 注册入口与恢复策略

原厂 RIL 的 `requestSetNetworkSelectionAutomatic` (`0x37ff98`) 使用 EOPS=0，
已有原机上下文证明属于 network DLCI3。MM 通用 register_in_network 原来可能
在 primary 口用 COPS=0；新 3GPP vtable 改为 MM 自己拥有的 network3 EOPS=0，
传递 GCancellable、与 RAT setter 共用并发门禁，拒绝已有 bearer/数据 owner。
目前明确拒绝非空手动 operator_id，不冒称手动选网已验收。

每30秒一次、成功完成的注册查询才会更新恢复策略：

- home/roaming 清除失网计时；idle/searching 连续180秒才允许首次恢复。
- 第一次之后等待360秒、第二次之后等待720秒；**每个 MM 进程最多3次**，
  成功驻网不会清掉已使用的预算。不是跨 MM 重启保持的全 boot 预算。
- denied/unknown 等其他状态、正在改 RAT、有数据 owner、MD异常或缺少异常
  状态文件时不发恢复命令；已有恢复 pending 时不并发重入。
- 使用 MM 的标准强制自动注册流程与90秒注册观察，失败只记录并退避；
  不做 EFUN/CFUN、ERAT/NR 选项写入、不复位 MD/SCP、不自动建立数据连接。

真实 C 测试提取并编译维护源码中的注册/完成回调、并发锁和恢复函数，使用
真实 GLib GTask、取消机制和 MM 3GPP skeleton；覆盖成功、缺端口、并发、
三类 data owner、取消前后、AT超时、空响应、限次退避及各恢复门禁。
ASan/UBSan 通过。交叉编译 Wall/Wextra/Werror 通过。

**实机证据目前证明部署、正常驻网和 LTE/NR 回归没有回退；没有实际失网后
自动恢复的证明。** 正常驻网和模式往返期间未出现 bounded recovery 发起日志；
不把这称为恢复成功。已有数据网卡/业务的恢复协调仍需另补。

实际插件 SHA256：
`a55fe87f87dc0f282c98b71c71fa628f75779e017f94d671d94838426490f8f6`。
对应插件包为 `out/pecm30-radio-recovery-20261210/staging-v2/`；它只更新插件与
bundle pin，有独立原插件/manifest 备份及一次性 watchdog 回退。随后安装的
完整当前 bundle 见下一节，不混用较早的905abd3b或未部署7a7d12候选。

## ready 服务问题与修正

首次新插件模式测试在发 AT 前失败：停止 MM 会因 Requires 关系撤销
`pecm30-radio-ready.service`，重启 MM 本身不会重新启动依赖它的 ready 单元。
旧 verifier 又拒绝同 boot 已存在的 registered.json，导致不能安全复验。
失败 journal 已保留，没有把它改成 LTE 测试失败或成功。

现在只读 verifier 保留首次 registered.json；后续使用独立的
registered-单调时钟.json，仍核验原 kernel 成功记录和当前 MM 注册/数据保护。
kernel 启动入口的 once-per-boot/BROM 防重放门禁没有放宽。

本轮 bundle 更新工具显式重启只读 ready，成功恢复 active；新 boot 再实际
restart ready，证明历史记录和硬件实例不变。未来插件升级工具也会恢复 ready。
**一般的独立 MM restart 仍需补自动拉起 ready 的 unit 关系**，不能把工具内的
显式恢复当作所有异常重启都已闭环。

## CCISM：首次清零的范围已收窄

新 runtime 在真实原请求 SHM_INIT/RBREADY 核验后、写 CCISM_DONE 前取第一份
AP32KiB快照；发送原有 MD_STATE 并核验后取第二份。工具固定地址/长度、只读
mmap，检查 serial/boot/HS2/异常、前后状态一致与证据目录保护，禁止覆盖旧结果。
不会发额外 IPI、awake 或 reset，不写 ring header、游标或尺寸。

| 阶段 | boot单调时间 | ccism_done | AP非零字节 |
|---|---:|---:|---:|
| 原始 RBREADY 之后、MD通知之前 | 21.819681秒 | 0 | 0/32768 |
| CCISM_DONE与原MD_STATE之后 | 22.638674秒 | 1 | 0/32768 |
| NR/LTE往返后的稳态 | 278.95秒 | 1 | 0/32768 |

三份均为 `0x8e0bd000/0x8000`，SHA256
`c35020473aed1b4642cd726cad727b63fff2824ad68cedd7ffb73c7cbd890479`。
新的8110字节 SCP 日志仍报 writesize(18)>length(0)、ret(-258)。

由此排除“必须等到本入口后面的 CCISM_DONE/MD_STATE 通知才首次清坏”的解释。
仍不能区分 SCP 初始化未写入可见位置、地址/保护/缓存问题，或 ACK 前更早的清零。
不据此认定具体 MPU/EMI 根因；不删除原厂 AP 初始化前的正常 clear_ccism，
不猜尺寸预填，不把日志参数7叫 queue7。基本 LTE 成功也不是共享环修复证明。

下一步优先检查 SCP create 路径的实际地址、写入可见性和原厂 EMI/映射归属，
必要时只在正常 awake 窗口读取；睡眠 SRAM 全零仍不能解释为固件丢失。

## 原子部署与交接

`out/pecm30-radio-ccism-boundary-20261210/staging-v2/` 是当前完整包。
本轮第二次 bundle 更新仅允许 runtime、wait helper、wrapper 与 pins 四项变化，
不改模块、固件、插件或单元。先复制包括原运行证据的目录、验证候选，再用
renameat2(RENAME_EXCHANGE) 原子交换；旧 bundle 全量保留，MM/MUX PID 不变。
主机实际执行目录交换/回滚测试通过，设备实际交换与重新只读验收通过。

之后按原有有序 MD 关停/隔离、IRQ接收者排空、SCP reset、RTC/WDT标记，仅
复位一次。只使用一个主机等待器，核验目标真实 fastboot serial 后临时 boot
同一 SHA `fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`
镜像一次，不刷分区。完整交接日志和新 boot 两层启动结果已取回。

当前 boot278.95秒独立稳态采样仍 NR/home/attached、signal58/recent、异常0、
ACM configured、WLAN在线、IIO枚举与proxy active；这是短时稳态，不是长期待机或耗电验收。

## 剩余目标与证据

在线 MD 仍缺 freezer、CCIF wake IRQ 和系统 PM/供电握手；sleep 等目标仍
masked，临时镜像还保留既有 clk_ignore_unused，不把旧无在线MD深睡或SCP子系统
睡眠算作整机功耗闭环。SA/NSA、弱覆盖/跨覆盖、真实掉网恢复仍未验收。

证据根：

- `artifacts/pecm30-radio-recovery-20261210/`：新插件源码/二进制、实际C测试、
  原厂IDA入口、初次模式预检失败journal、部署包和升级前MM日志。
- `artifacts/pecm30-radio-ccism-boundary-20261210/`：基础77项与最终78项Python回归（其中包含实际C
  的3组运行检查）、原子交换测试、当前包、单次boot、ready复验、阶段与稳态数据。
- `pre-handoff-device-evidence.tar` / `pre-handoff-device-live/`：原boot的新插件
  LTE/NR成功、原插件/manifest备份、完整旧bundle与只读验收历史。
- `device-evidence.tar` / `device-live/var/lib/`：新boot的启动、两份早期快照、
  LTE/NR往返、稳态、只读NV与SCP日志，以及原boot的有序交接结果。

所有持续参考内容都在工作区和设备 `/var/lib`，不依赖 `/tmp`。

封存部署包后，维护版插件升级器额外加入提交/watchdog互斥文件锁与提交前新hash
复验，7项离线检查通过，另存 `future-upgrader/`。此维护修正未另行部署，不回写
已验收包，也没有为此再次重启MM；后续新包使用维护版源码。
