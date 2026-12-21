# PECM30 共享 APN 受控维护入口（2026-12-12）

## 结论与现状

受控两阶段维护工具已本地接入并暂存手机独立目录；**仅源阶段只读预检实机通过，未执行正常退出、物理关停、重启或 APN 版本安装。**
当前活动软件仍是旧 v24/faulted，IMS 未注册，完整 IMS/短信/VoLTE/VoNR 与 speech 生命周期目标未完成。
新维护授权已询问，尚未收到；没有把自动 goal 续作或旧窗口授权当成新的重启许可。

## 固定产物

- 本地：`out/pecm30-ims-apn-maintenance-20261212/window-v3/`。
- 手机仅暂存工具：`/var/lib/pecm30-ims-apn-maintenance-20261212/window-v3/`，并非活动 ModemManager 插件目录。
- window SHA256：`0f645abd021ee3051c73bee43b20717c75418dca1a5ec96fb42970e2d52bcd0c`。
- 内嵌 cold package 仍是 `eb24217635e077b61a185ecda201dc702e973e458d618735ce5450e437666a8b`，没有重建或修改上一阶段发布包。
- handoff 仍是 `cda6abb0a23b1259a96e6eb31d197cfc90353242d7f9c5709b5a1780d378e5ce`，新预检逐项核对其现场仍成立。

v1/v2 是本地旧候选，已被替代，不可部署。capsule 包含完整成对冷包、原物理控制器、原正常退出逻辑和新窗口入口，
没有新增后台服务、固件、NV 数据或第三方材料。两张原 #303 临时启动镜像也按已验证哈希检查，不刷分区。

## 执行与授权门禁

入口 `pecm30-ims-apn-maintenance.py` 默认只打印被动说明，不加载硬件控制器。
执行必须显式指定当前 boot、阶段 bundle、window SHA，以及独立的 mode-0600 授权文件和它的 SHA。
授权绑定同一 window/package/source boot，精确限定两次启动、只做 IMS 初始化/注册、不启普通数据、
不测试短信/拨号/音频、不刷分区、不切 USB 角色、不写原 NV、不合并 COW、不自动重试或第三次启动。

构建器只产生 `approved=false` 模板，模板不在不可变 capsule 内；不会自行批准，也不能使用旧 v24 授权文件。
每阶段使用持久化 flock 与排他创建、fsync 的 attempt 记录。在调用原控制器的执行入口前即消费该阶段，
即使子进程死亡、通信消失或动作失败，也不自动回收次数、删除记录或重复复位。
只读预检不消费次数。D-Bus/systemd 的外部路由环境变量一律拒绝，防止“核对本机、却操作另一条系统总线”。

## 关停与原 NV 保护

原 `pecm30-ims-maintenance-reboot.py`（`c22f250b…`）和正常退出实现（`7febf3f3…`）字节不变。
新入口只装配固定引用和门禁，不重新实现 WDT、MD/SCP 电源关闭或资源释放时序。

源预检核对固定 serial、boot、内核、软件/进程/provider/代际、三份原始租约、MD健康、`fs_write_inplace=0`，
并仅调用缓存 `GetStatus` 与 Calls/Bearers 属性，不调用 Inspect/Start/Stop/Recover 或发送 AT。
当前 `configuration-accepted=false`、`engine-off-proved=false`、`durable-intent=true` 必须与归档一致。

每次维护先通过只读 fd 检查五个原块设备的类型、root所有权、唯一设备、PARTNAME、尺寸、BLKROGET=1、
只读且不回放日志的挂载，并全量核对176MiB哈希。后续每个物理步骤的策略检查只重复身份/只读状态，不重复全量哈希。
维护入口没有 BLKROSET、更不会解除只读；若保护丢失直接拒绝，不在故障源会话中修复或重试。
隔离安装阶段仍由冷包的 NV 保护底座先设置/验证只读；APN 回退保留该底座，具体见冷包文档。

获新授权后才会进入原正常退出流程：先加载 no-SIGKILL 策略，再停 MM；退出不明确、进程仍活、租约变化都停止后续动作。
两份 IMS 意图不删除；EREG 只接受精确保留的原记录，或来自本次新 journal cursor 的真实原模式恢复证明。
无论哪种情况都不宣称 IMS quiet。只有后续 MD-off、双 SCP reset 和资源代际实际释放证明成立，才能触发一次 fastboot 交接。

## 两阶段顺序

1. 源阶段：只接受原 faulted source boot 与原 bundle；执行许可、预检和 once-only 记录通过后才调用原物理关停控制器。
2. 隔离阶段：必须是新 boot、四服务命令行 mask 生效且 provider 未启动；同一授权/source attempt 的完整物理释放和一次 reset 前证据必须存在，无 failure 记录。
3. 此隔离 boot 必须已完成同一成对包安装，active head/journal 都匹配包和当前 diagnostic boot，且源 boot 正确。
4. 原控制器仅以未使用的 generation0 owner 做 LK 残留 MD 的 power-off-only；验证 MD-off/双 SCP reset/源时钟空闲后才做第二次 fastboot 交接。

隔离阶段不能凭“安装成功”直接跳过源物理证据，也不能把新的 isolated boot 当成重试借口。
本轮没有执行上述任一交接；隔离阶段预检与真实部署仍需新维护窗口。

## 测试和实机证据

`test-pecm30-ims-apn-maintenance.py` 23项通过，涵盖：

- 默认/缺参数/旧授权/未批准模板零硬件执行；严格窗口、来源、阶段和权限/链接/FIFO门禁。
- source/isolated 各一次、真实子进程死亡后仍保留消费记录、第二锁句柄不能进入、不允许第三次启动。
- 真实 NV fd/ioctl 读取边界和完整哈希、可写块/错误label/坏hash/rw挂载拒绝，零BLKROSET或NV修复。
- 实际缓存源状态门禁、原三份租约保留、物理 delegate hook 的逐步 NV/APN 检查。
- 固定哈希的实际冷释放函数在 generation1 模型上运行，并逐一注入12个动作失败；从不启动新基带代际或数据。

既有物理控制器5项、正常退出3项、实际 WDT 写寄存器的虚拟映射4项、managed-source21项回归通过。
这些是主机替身/虚拟寄存器测试，不代表实机已关停或注册成功。

手机此次仅新增私有工具目录并运行 `--preflight-only`（干净的系统总线环境）。
结果为 `preflight=passed, isolated=false, reset_sent=false`，包含真实保留依赖哈希/内核 vermagic、源时钟、PM/RTC和只读 NV检查。
2026-12-12 06:58:36 UTC 再次只读核对：原软件哈希、六个 provider inode、generation、MM/MUX PID/starttime、三份租约哈希都未变；
五原块仍 RO、`fs_write_inplace=0`，APN意图、两阶段attempt、physical证据、MM runtime mask和no-kill dropin均未创建。
因此只证明源阶段只读准备就绪；没有修改活动软件、停服务、加载卸载模块、写 NV/COW、重启、发 AT或做业务测试。

证据目录：`artifacts/pecm30-ims-apn-maintenance-20261212/`，目录700/文件600。
下一步仍须获得新维护授权，再重新预检并受控部署/验证 APN 与 IMS 注册；不能仅凭本页绿色测试标记完整目标成功。
