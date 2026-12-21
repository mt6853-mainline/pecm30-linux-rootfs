# PECM30 联网前准备实机验证（2026-12-08）

同日晚间已定位并补齐被丢弃的 LHIF RPC，EAPNACT 开始返回 AID 与 OK；
新的阻塞是接收 PIT 发布和后续 NetAgent/EPDN，而不是本页早期的无激活结果。
最新代码、受限测试与恢复见 [LHIF 修复记录](pecm30-cellular-lhif-20261208.md)。
下文保留此前实测快照，不将旧结果覆盖成成功。

## 结果摘要

目标序列号 `PECM30TEST000001`，内核 #303；通过 WLAN SSH 测试。
**新模块的默认拒绝流量、动态 source 绑定和停机保护已实测通过，蜂窝联网未通过。**

修正索引后的 `EAPNACT ... ,0` 实际只尝试一次：设置命令全部 OK，但仅收到两条
`+EWIFIPDNACT: 0`，没有 `+CGEV: ME PDN ACT <aid>` 或结束结果。
8 秒事务超时后停止 DMA，随后额外被动接收 65 秒仍没有回复；没有再次发激活或探测 AT。
**未得到 AID、接口/地址或 MTU，未开启公网 ping，DMA TX/RX IP 字节均为 0。**
不能把“这次没有立即返回 5841”解释为错误已修复，或把等待状态当作已激活。
8 秒是当前工具的保守事务期限，不是已核实的原厂 PDP 完成期限；后续被动等待时
DMA 已关闭，因此也不能排除过早停 DMA 对激活的影响，不能据此宣称命令永久挂死。

已主动恢复基带并重新注册；结束时 MM 为 `registered/home/attached`、无 bearer、
异常计数 0。新 DPMAIF 模块默认参数重新加载，DMA/probe OFF，ccmni0 DOWN、
无地址且 NM unmanaged，没有残留 netns，默认路由仍只有 wlan0。

## 启动与控制面恢复

连接时设备在 Android，已核对 USB 序列号与 Android `ro.serialno`，移动数据设置为 0。
主机 ADB 原先不列设备，重启主机 ADB 服务后恢复；不是目标手机不存在。
随后从目标 fastboot **临时 boot** 已校验的
`artifacts/boot-rootfs-vconsole-safe-20261207.img`，没有刷分区、改 GPT 或切 USB 角色。
镜像 SHA256：`2486c341e4a4d65ba9b9923cd04aa905a9e5cad0d517ab8165b9e06b7212e9da`。

该镜像只准备固件，不会自动加载新基带模块，因此显式以 `ro,noload` 挂载
nvdata/protect1/protect2/nvcfg，再运行既有 SCP/MD 冷启动流程。
首次误用了 pre-SIM 目录的旧模块 `4607a3...`，没有通过 HS2；这次失败日志保留，
不冒称启动通过，也不能据此认定硬件坏了。切换到已经验证的原生 TTY 模块后，
HS2、SCP 握手和 AT/ATI/CGMR 均通过，MM 正常注册。

当前正确入口是：

```sh
sudo /usr/local/sbin/pecm30-md-runtime-test \
  /usr/local/lib/pecm30-modemmanager-20261207/pecm30-md-loader.ko \
  /home/alarm/NEW-EVIDENCE --cold-scp
```

该模块 SHA256：`a878e17794d4590f8f1c7cbef9a9f567b25f9e36e873e929a6e6b13408438f29`。
必须先停止 MM 并正常停卸 DPMAIF；不要复用旧 pre-SIM 模块路径或跳过已有互斥保护。

## 新模块的零流量验收

安装并校验的 DPMAIF 模块 SHA256：
`56095585de7a3bff26eaf10c81daf9da7c3cd6526c663efbf19d14a5cc39de71`。

`scripts/pecm30-dpmaif-runtime-test` 已扩展并部署，实际验证：

- 默认 `probe_source=0.0.0.0`，加载不启动 DMA，ccmni0 为 NM unmanaged。
- DMA 启动后模块自持引用，活跃 `rmmod` 预期失败。
- 独立 netns、禁 IPv6、RFC 文档地址的关闭 gate 负向 ping：tx_dropped 增长，
  DMA tx_packets/tx_bytes/rx_bytes 仍为 0；ping 的 transmitted 不等于已发进基带。
- 未绑定 source 时开窗预期返回 EPERM；不会因缺少地址退化成允许任意流量。
- DMA 已运行时绑定 `192.0.2.1` 成功，但 probe 仍为 N；修改为另一地址返回 EBUSY。
- 只开窗不发包，10 秒后自动停止；窗口使用后，即使写回相同 source 也返回 EBUSY。
- 最后 `run=0/touched=0/pinned=0/fault=0`，停止并正常卸载，netns 清理，异常 0。

上述 source 是零流量测试地址，**不是运营商实际分配的 IP**；这只证明安全接口可用，
不能代替 PDP 地址绑定或真实 TX completion/RX IRQ 验收。

## 实机执行器与激活边界

新增 `scripts/pecm30-cellular-device-test.py`，复用纯软件 Session/codec，
不改 `pecm30-cellular-plan.py` 的默认离线行为。设备执行器默认 dry-run，
必须显式 `--execute` 和新建的持久证据目录；仅在已加载受保护模块、MM 已停止、
固定序列号、HS2/home/attached、AT 独占等前置条件通过时执行。
它不会自动复位、改 USB 角色、停 MM、加载模块、重试激活或猜 AID。

本次执行器先隔离，再启动关闭 gate 的 DMA；依次同步 EDALLOW/ECNCFG/APN，
仅调用一次 `AT+EAPNACT=1,"cmnet","default",0`。由于未完成激活，后续
ifst/addr/mtu/source 配置和 3 包公网探测分支**没有执行**。

首次报告中的 `unexpected activation response` 是当时 codec 先检查数据行、
再检查结束结果造成的不精确分类，不是 MD 返回的错误字符串。
现已把真实 `+EWIFIPDNACT: 0` 加入无关 URC 处理，并优先报告缺少结束结果的
timeout；它既不是 OK，也不是 AID。新增真实片段回归，不为修解析再激活手机。
也没有靠增大重试次数掩盖无回复。

超时后状态机按设计保留未知 PDN/AT 同步状态和隔离，确认 DMA idle 后不释放仍活跃
的硬件资源；本次 DMA 停机成功，无 buffer/module pin 泄漏。
被动接收仍无终结后，由操作者侧明确执行一次已有的 SCP/MD 冷恢复，取消未知事务。
该恢复不是执行器自动重试，且先确认 DMA OFF、正常卸载 DPMAIF，再删除本次空 netns。
恢复后的 AT 和 MM 注册再次通过，未重试数据激活。

`scripts/test-pecm30-cellular-plan.py` 当前 27 项、
`scripts/test-pecm30-cellular-device.py` 10 项通过；后者覆盖默认不访问硬件、身份保护、
子进程超时、idle 未确认、过期 gate、预算被重置、部分 netns 创建与不删除外来 netns。
既有两端 driver/descriptor、MM/AT/CCIF 回归、W=1 构建和 ShellCheck 也通过。

## 最终安装与证据

设备持久安装目录：`/usr/local/lib/pecm30-cellular-device-20261208/`。
包含新 `.ko`、设备执行器、离线 codec 与 AT helper；未改 boot/initramfs，未设自动加载。
MM 插件仍为 `39efd802743bd9a67b68ca0c4e35300a40d32c291faa908846c0c0da9a5480ef`，
bearer 保持 Unsupported，不允许 KDE/NM 绕过首轮保护。

主机证据：`artifacts/pecm30-cellular-device-20261208/`。

| 文件 | 含义 |
| --- | --- |
| `modem-coldboot.log` | 误用旧模块的失败记录，不算通过 |
| `modem-coldboot-tty.log` / `registration.log` | 正确模块冷启动及注册通过 |
| `zero-traffic-validation.log` | 动态 source、门控、停机的零 IP 字节实测通过 |
| `at-index0-redacted.jsonl` / `result-index0.json` | 唯一一次索引 0 激活，没有完成 |
| `activation-late-response.json` | 65 秒被动等待，无新增 AT 命令、无结束回复 |
| `recovery.log` / `recovered-registration.log` | 明确冷恢复并重新注册通过 |
| `final-state.log` | DMA/probe OFF、网卡 DOWN、无 bearer/netns、异常 0 |
| `local-regressions.log` / `SHA256SUMS` | 本地回归、构建与工件校验 |

本轮没有发送公网 ICMP/DNS/HTTP/TLS、下载、测速、电话或短信。注册/激活信令确实发生过；
host DMA 0 字节不应包装成运营商计费层的绝对保证。

**剩余首要阻塞：为什么合法索引的 EAPNACT 未完成。先核实原机的激活时限及等待期间
DMA 生命周期，再核对数据控制面/AT 代理及 IWLAN/PDN 协作前置条件；不是再把 5841
命名为欠费或盲猜 APN/通道。
实际 PDP/EPDN、真实数据收发、MM bearer 和 PM 集成都仍未完成。**
