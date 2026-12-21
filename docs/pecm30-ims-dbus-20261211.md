# PECM30 IMS 原生授权接口与关闭协调（2026-12-11）

> 后续 v17 已增加受限的、需 quiet v2 双租约证据的原生 Recover，见
> [协同恢复续作](pecm30-ims-recovery-20261211.md)。以下保留 v15 接口阶段记录，均未部署。
> 之后 v18 的GetStatus/授权Refresh/无意图PrepareShutdown已有实机证据，见[部署续作](pecm30-ims-package-20261211.md)。

## 当前结论

本轮补齐同一个 ModemManager 插件中的原生 D-Bus 入口、授权、操作锁和服务预停用候选。
**IMS 仍未实机注册，NR 短信、VoLTE/VoNR 及通话音频仍未完成。** 当前不做短信、通话、
联网业务测试。此前允许的 IMS 专用诊断不等于普通移动数据授权，本轮也没有建立 IMS 连接。

最新本地候选：`out/pecm30-ims-core-20261211/candidate-v15/`，插件 SHA256：
`be70fdfccd3bc2cd31a97af1645b72d2fbde4019d3c1a5f1e3dbcd894360bfc0`。
**未部署，不是已验收发布包**；不应将单个插件或 drop-in 混装到旧的封存软件包。
v12–v14 是中间产物，已被 v15 取代。前轮控制器见[控制器记录](pecm30-ims-control-20261211.md)。

## 原生入口

接口为 `org.freedesktop.ModemManager1.Modem.Pecm30.Ims`，直接附加到 MM 已有的 modem
`GDBusObjectSkeleton`，通过同一 ObjectManager 导出；没有新增 daemon、服务或 TTY 所有者。
XML 由官方 `gdbus-codegen` 生成骨架，生成源码不再引用本机构建目录的绝对路径。

| 方法 | 行为 | 权限/硬件 |
| --- | --- | --- |
| `GetStatus() → a{sv}` | 缓存状态、API 世代和 shutdown fence | 不申请权限、不发 AT、不创建租约 |
| `Refresh() → a{sv}` | 原生前置查询及真实 CIREG 读回 | MM Device.Control 授权及 DEFAULT 操作锁；不启用 IMS |
| `Start(s) → a{sv}` | 配置并等待真实注册/所需能力；失败有序收尾 | 同一授权和操作锁；仅接受 `sms`、`volte-sms`、`volte-vonr-sms` |
| `Stop() → a{sv}` | 停用当前拥有的配置/订阅 | 同一授权；不是永久禁止后续 Start |
| `PrepareShutdown() → a{sv}` | 授权后禁止此对象世代的新 Start，再完成 Stop | 独立授权、不可逆 fence，直至对象重新建立 |

不接受任意 AT、电话号码、短信正文、普通 APN/PDP 或任意配置位。
`Start` 成功依据仍是实际 CIREG 注册及所需能力，不是 EIMSCFG 的 OK 或单个引擎完成通知。
`api-generation` 与控制器内部世代不同，不能跨 MM 对象替换复用；`shutdown-requested`
只表示本对象已经接受关闭请求，不单独表示清理成功。

## 授权、并发与生命周期

- 通过官方 `mm_base_modem_authorize()` 请求 `org.freedesktop.ModemManager1.Device.Control`，
  不自行根据 UID 猜授权结果；获取 DEFAULT 锁后再次检查对象世代、valid 和 modem state。
  Start 需至少 REGISTERED，Refresh 需至少 ENABLED；Stop 允许失效对象清理自己仍持有的状态，
  但物理世代/租约检查不放宽。没有使用会永久阻止后续操作的 OVERRIDE。
- Start 持锁直到注册或有序失败收尾结束。已授权 Stop 可加入 Start 的操作组，不排在它的
  90 秒等待后面；只有所有组成员的回调结束才归还原 token。即使 Start 成功回调已经入队，
  后来的 Stop 仍持有同一组锁直到清理结束，避免过早解锁。
- 被拒绝的 Stop/PrepareShutdown 不影响 Start；已授权者可取消先前待授权/待锁的 Start。
  PrepareShutdown 还拦截后续 Start；普通请求最多8个，为关闭请求保留第9个位置。
  并发 Stop/PrepareShutdown 合并等待同一份真实清理结果，失败不会被改写成成功或泛化的取消。
- 已经完成注册、Start 锁已归还后到达的 IMS PDN reject，不能直接发回退 AT。本轮新增
  内部“已拥有配置的清理”队列，重新取得原生 DEFAULT 锁后才停用；重复 reject 不重复排队。
  它继承此前授权启用所产生的所有权，不是未经授权的公共启用入口。对象被替换时不再发命令。
- dispose 先断开/移除公共骨架，再销毁控制器；迟到授权/锁/控制回调不得作用到新世代。
  未证明收尾时保留配置/通知意图，不把对象销毁当作停用成功。

## 服务预停用候选

官方 MM 在 SIGTERM 后只等20秒；旧候选的 mmcli disable 又可能排在 Start 的90秒锁后面。
因此当前候选用 `scripts/pecm30-ims-shutdown.py` 取代旧的直接 mmcli ExecStop：

1. 默认仅打印离线计划。只有显式 `--execute --expect-main-pid=${MAINPID}` 才访问系统状态。
2. 要求 root 和固定序列号 `PECM30TEST000001`，绑定本次 boot、MAINPID、starttime、root
   的 `/usr/bin/ModemManager` 可执行文件，以及真实 D-Bus unique owner/PID。
3. 从原生 ObjectManager 严格选取唯一 Device=`pecm30-modem`、Plugin=`PECM30` 且具有新
   IMS 接口的对象。不固定 modem0，不选任意第一个 modem，也不向 well-known 名称发 modem 操作。
4. 读缓存世代，调用 PrepareShutdown；只有 fence、同世代、配置无意图/命令/已接受配置，
   承载 passive 且无队列/写入/意图，才进入后续。再次核对进程、owner、对象和缓存世代后，
   向同一 unique owner 调用标准 `Modem.Enable(false)`，仍由正常 disable wrapper 把关。
5. 用承载模块的 `subscription-attempted` 区分是否实际尝试过订阅。从未尝试订阅时允许
   通知模式仍为 unknown，包括首个只读查询期间被取消、进入 stopped 的控制器；这仅证明
   没有本控制器拥有的变化，**不伪造全局引擎/订阅 off**。实际尝试过订阅的收尾不能留下不确定性。

同时修补原生关闭屏障：配置或通知任一目录遗留意图都要拒绝盲关闭，不能因为新控制器
尚无内存 lease 就绕过；检查不创建目录，悬空 symlink 和不可安全检查的路径也不能当作无意图。
这仍是安全拒绝，**不是已经实现孤儿恢复**。

helper 总期限110秒，单次清理/标准 disable 最多45秒，其他调用最多10秒；无原始串口、重试、
复位或 fallback。候选现有服务 drop-in 的 `TimeoutStopSec=150s`，没有新增服务。
未安装/执行这个 ExecStop。检查与标准 Enable 是不同 D-Bus 调用，不能宣称跨调用的全局原子性；
最终安全仍依赖原生 disable 的所有权检查。helper 失败也**不能阻止 systemd 继续 SIGTERM**，
故不保证故障/崩溃情况下硬件已关；此时必须保留意图，不能删文件冒充恢复。
quick suspend 的 terse/sync 及原 EREG 策略保持不变，不因共享 URC 关闭入口自动注销 IMS。

## 验证与实机边界

- `scripts/test-pecm30-ims-dbus.py`：20项实际 C/API/控制器测试通过 ASan/UBSan，使用真实
  private Unix D-Bus、生成的骨架与 ObjectManager。授权结果和 MM 锁调度是受控 fixture，
  **不是实际 Polkit 策略、运营商注册或硬件验收**。
- 覆盖拒绝/乱序授权、原生锁等待、取消、已排队成功回调的 Stop 竞态、失败清理不丢失、
  有界队列和保留位置、关闭 fence、合并等待者在成功/超时/dispose 下的生命周期、遗留通知
  意图，以及注册后 reject 的重新持锁清理/排队期间对象替换、首个查询期间的关闭取消。
- 真实 busctl 进程通过该 private bus 获取清理后的 GetStatus，交给 helper 的严格 typed-JSON
  解析器验形；不是仅用手写 JSON 假设 busctl 的返回结构。早期过严地把 passive/unknown
  当作失败的日志保留，最终测试明确区分“无本控制器残留”和“全局 off”。
- `scripts/test-pecm30-ims-shutdown.py`：11项离线测试通过，覆盖原机缓存 ObjectManager 格式、
  非零 modem 编号、重复 UID/错误插件/缺接口、PID/owner/starttime/世代变化、清理不完整、
  JSON 重复字段/类型错误、总期限及无自动重试；没有执行手机预停用。
- 核心5项 Python/49项 C、14项接收、配置和通知各6项真实文件系统租约测试通过；
  v15 原 telephony9项（包括普通接收7项和23个 SMS/voice/URC 场景）及完整 ARM64
  `-Wall -Wextra -Werror` 构建通过。生成 C/H 在不同输出目录字节一致。
- 从当前运行的 `/proc/54427/exe` 只读保存 MM ELF，确认新增使用的授权、操作锁及 D-Bus
  错误处理6个私有符号真实导出，候选确实引用这些符号；这不是插件加载或实机激活测试。
- 最新 WLAN 被动检查仍为 boot cca99c0c、kernel #303、MM54427/MUX2877、NRestarts0，
  文件及实际映射均为原 `8a28a6d9` 插件，无新 IMS 接口/租约。缓存 home/attached，
  access49152（LTE+NR），bearer/呼叫空，默认路由仅 WLAN，无 ccmni0/DPMAIF，MD exception0。
  本轮无 AT 探测/启用、普通数据、短信、拨号、音频、睡眠、复位、模块加载、刷分区或 USB 角色修改。

证据保存在 `artifacts/pecm30-ims-dbus-20261211/`，含阶段失败日志、最终测试/交叉构建、
修改前/最终源码、候选清单和被动身份读取；目录700/文件600，不在 `/tmp` 保存长期材料。

## 下一步仍属完整目标

优先补配置与通知的**协同孤儿恢复**：持久原报告模式和可核验阶段，按物理世代/真实读回
决定能否收尾，不能只删旧 lease 或重放启用。之后才可封装8口 MUX/udev/插件/helper 的
整包升级与回退，并在授权边界内继续运营商 IMS 专用注册诊断。
实际 PCO/P-CSCF/运营商策略、IMS 短信承载、IMS 呼叫控制、MD speech 握手、UCM/呼叫音频
生命周期均未完成；不因公共 API 或本地测试通过就标记完整目标成功。
