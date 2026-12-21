# PECM30 IMS 冷部署准备与只读传输验收（2026-12-11）

> 后续已获许可并完成两阶段启动、安装 v22；5/58冷传输和58订阅实机通过，注册仍超时。
> 最新 boot、临时权限及阻塞见[实测续作](pecm30-call-cancel-ims-live-20261211.md)。本页暂存状态为历史记录。

## 当前结论

**v22 冷部署包、文件回退路径和临时诊断启动镜像已完成；包已暂存手机，未安装或激活。IMS 仍未注册。**
承接[58口生命周期修正](pecm30-ims-transport-20261211.md)，本轮不再使用 Start 作为传输验收手段。
完整 IMS、NR 短信、VoLTE/VoNR 和通话音频目标未完成，也未缩小为离线构建或文件安装。

目标仍为固定序列号 `PECM30TEST000001`，WLAN SSH `192.0.2.159`。
实机前后快照一致：原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`/#303，
MM106065/start2394951、MUX2877/start4050、六个 provider inode、原 v19 插件与 bundle 均未变化。
配置/承载控制器仍 faulted，双租约仍归原 MM，通知 busy=1；原58口订阅写入超时的完成边界仍未知。
`sms_over_ip=1` 是前轮真实查询结果，不是注册证据。

本轮未发送 AT、未调用 Start/Stop/Recover、未停止服务、未复位、未加载模块、未切 USB 角色。
没有短信、拨号、音频或蜂窝上网测试；普通数据未启用，无 ccmni0、MD exception0、WLAN 唯一路由。
此前一次性基带冷恢复授权已用完，未自动复用；当前旧会话没有被删租约、重标 quiet 或伪造 ready。

## 原生只读 InspectTransport

v22 在既有 MM 插件/IMS D-Bus 接口中新增 `InspectTransport`，无新常驻服务或 AT daemon：

- 使用 Device.Control 授权和 MM DEFAULT 操作锁，与原生 IMS 操作互斥。
- 检查实际冷 attach 八口 anchor、原 MUX PID/starttime/真实 fd 和物理 provider binding；
  已有 durable IMS intent 时拒绝，不借只读接口绕过当前 busy 故障。
- 依次在5、58口各查询一次 `EMDVER?`，必须取得相同的真实 IMS feature version。
  每一步和回调均检查原生 observer generation、provider identity 与 anchor。
- 不写订阅、配置或租约，不改变配置控制器的 passive 状态。
  GetStatus 的 `transport-observation` 缓存观察结果，和 `registered`、业务能力分开。
- 失败/超时/换代不发布成功；原 AT 错误和身份验证错误使用独立 GError，避免错误覆盖。

该接口**尚未实机执行**。暂存包和旧 boot 的负向保护检查不等于58口正向应答。

## 六文件冷包

新增 `build-pecm30-ims-cold-package.py`、`pecm30-ims-cold-release.py` 和 `install-pecm30-ims-cold.py`。
复用原四文件事务的文件交换/备份/回退机制，不改变旧 live-upgrader 的默认行为。
冷包独立使用 `cold-package.json`，原热更新器不能把它当保持旧 MUX 的升级包接纳。

精确管理插件、udev、shutdown helper、MM drop-in、MUX 和 worker 六文件。
worker 安装权限保留0644；其它文件沿用既有事务规则。完整原 busy 双租约及来源世代归档到 `handoff.json`，
不是删除或放宽它们。固件、模块、供电与基带启动算法保持原样；boot verifier 仅扩展 worker 安装清单。

installer 默认只打印计划，`--check-package` 只校验包；`--execute`/`--rollback` 还必须满足：

1. root、固定 serial、相同内核，以及显式指定的当前新 boot UUID；拒绝来源旧 boot。
2. 内核命令行各有一次对四个服务的 mask：`pecm30-radio-start.service`、
   `pecm30-radio-ready.service`、`pecm30-gsm-mux.service`、`ModemManager.service`。
   四服务必须 inactive/MainPID0。
3. `/run` 为本次 boot 的 tmpfs，尚无 IMS/EREG/MUX runtime 所有权，MD/SCP/n_gsm/data providers 均不存在。
4. 普通蜂窝 autoconnect 关闭，磁盘保留回退空间；旧文件/备份/事务 head 必须与明确前驱相符。

installer 仅改文件，不 start/stop/reset/insmod/rmmod 或发送 AT。
**新 boot、空 runtime 和 provider 不存在不等于证明 MD 已物理断电。**
它只提供隔离的文件安装窗口，不能据此跳过后续实际物理世代/正常启动验收。
在包依赖 import 前先校验显式包 SHA 和控制源文件；冷依赖直接 compile 源码，不依赖 pyc。

## 保持 LK stage 的诊断启动镜像

`build-pecm30-ims-masked-boot.py` 从已验证的 radio-auto #303 镜像严格派生，
不是用普通 mkbootimg 重打包：原 boot header 的12字节 DTB 实际为 Thumb trampoline，真实 DTB 和 LK stage 位于后部。

- 固定来源镜像、manifest、LK、stage 源码及 builder 哈希；旧 stage 必须先由当前工具链逐字节复现。
- 同时给真实 DTB `/chosen/bootargs` 与 Android v2 header 命令行追加四个 mask。
  新命令行529字节，正确使用512字节 primary 与1024字节 extra 字段，未截断后面的服务 mask。
- 完整解析并对照 FDT：除 bootargs 外，节点、属性、内存 reservation 和 boot CPU/version 均相同。
- DTB 从44849增至45001字节，仍可容纳于原 stage 前空隙；stage 地址/长度不变，
  仅以同一源代码重建 `REAL_DTB_SIZE` 常量。kernel、ramdisk、trampoline、内存地址及释放算法不变。
- 拒绝覆盖原输出、错误来源、无空间而需移动 stage 等情况。保留原 manifest 的来源链，另记 diagnostic derivation。

诊断镜像仍含原 LK MD release 路径，四个 mask 不是“零硬件操作启动”承诺。
`hardware_started=false` 仅记录本地构建没有启动实机；不能解释为镜像执行时不操作 MD。
镜像尚未启动，未刷任何分区，未修改 rootfs 的持久服务 mask。

## 产物身份

| 产物 | 路径 / SHA256 |
| --- | --- |
| 原生 v22 | `out/pecm30-ims-core-20261211/candidate-v22/` |
| 插件 | `b381a58f8ea0fb7dca38972202103f0213de3ccb8d87ad203dba38b521752524` |
| 最新冷包 | `out/pecm30-ims-cold-package-20261211/staging-v2/` |
| cold-package.json | `d26dadc674fc61b619e579c49ee9639d1bede6fee9d40c36b8c27e0a4786295e` |
| bundle | `c6b65b40ef0854ac94e70971459b93ea88f52eb056a1df264e95c19cd5d5521b` |
| masked boot | `out/pecm30-ims-cold-package-20261211/boot-radio-masked-v1.img` |
| masked boot SHA | `931af06014b812cd91ae2519c4a8ad026a8b514aabc60692ebbcc9caa3dfdf26` |

`staging-v1` 是此前 v21 原型，保留但不作为最新包。
手机暂存目录为 root 私有 `/var/lib/pecm30-ims-cold-package-20261211/staging-v2/`；
tar 使用 `--no-same-owner`，避免把主机 UID1000 带到目标 root 控制目录。
这是待安装副本，**当前实际运行仍为 v19/114f30b7/bundle81e99f71**。

## 验证与真实边界

- 冷包13项通过，含六文件/bundle交换的安装、恢复两方向共14个真实子进程退出点、
  幂等续作、不同 masked boot 文件回退、worker权限、坏备份/未知文件/旧事务 head 等拒绝。
  未覆盖 prepare 阶段任意掉电，不能声称任意故障自治恢复。
- 原 live 包18项、transport5项回归通过；真实原生 C 共69项、private-D-Bus27项，
  双租约、真实文件系统/进程退出联测和 receiver 同样通过；ARM64 Werror 构建通过。
- masked boot10项 Python 测试通过，含命令行512边界、全 FDT 等价/反向破坏、来源/输出门禁；
  其中调用既有4项真实 LK helper/stage Unicorn仿真，另对最终落盘镜像再次运行4项仿真通过。
  首次测试的 reservation 损坏因被更早拒绝而断言过窄，修正测试后通过，失败日志保留。
- 实机 `--check-package` 通过，`--preflight-only` 在原 boot 明确拒绝：
  `a new masked diagnostic boot is required; the old uncertain IMS owner must not be touched`。
- 实机前后 JSON 快照逐字一致：双租约/ready/plugin/bundle 哈希、MM/MUX身份、provider inode、
  cached IMS status、路由、无ccmni0及MD exception0均相同。没有执行文件安装。

## 下一轮顺序

1. 先取得新的受控 fastboot/重启窗口，结束旧未知完成会话；不复用已用完的一次冷恢复许可，
   不以强杀 MM、重启旧 MUX、删除 lease 或 systemd 自动超时冒充干净收尾。
2. 临时启动 masked 镜像并验证真正的固定serial、新boot、四mask及所有 inactive/provider/runtime 门禁；
   只运行六文件 installer。失败时在同样的隔离窗口仅做文件回退，不启动硬件。
3. 再临时启动原已验证的 radio-auto #303 镜像，让原有正常启动路径建立新的资源世代；
   检查新 MUX 在 udev 前持有全部八口、provider状态与MM默认被动状态，不把模块重载本身当冷恢复。
4. 先只调用授权 `InspectTransport`，验证5/58实际同版本响应且仍无IMS意图、无普通数据。
   不自动链式 Start；只有传输通过并保存现场后再进入运营商 IMS 注册诊断。

完整目标仍包含运营商 IMS 承载/PCO/P-CSCF、真实注册、NR短信、VoLTE/VoNR与MD speech/UCM。
此处准备工作不是这些功能的完成验收。证据封存在 `artifacts/pecm30-ims-cold-package-20261211/`，
目录700/文件600；先前 `ims-operator` 和 `ims-transport` 封存材料未改写。
