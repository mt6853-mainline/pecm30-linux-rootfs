# PECM30：持久 owner 首次实机租约与 LTE/NR 验收

后续已真正归还原第一代，并发现第二代的regulator电压请求缓存问题；已安全归还失败
第二代，部署启动电压同步修正版并恢复新owner实例NR注册。当前包为6aea2bd2/owner3aa131af，
详见[后续完整记录](pecm30-md-voltage-sync-recovery-20261210.md)。本页以下保留首次租约历史，
不是当前owner实例状态；新实例同owner第二代和新版LTE/PM仍未验收。

## 实机结果与边界

2026-12-10 已完成完整打包、原子准备、有序交接、一次临时启动；新 systemd 自动完成
SCP/HS2/AT/MUX/MM，随后 LTE-only→全 RAT 自动 NR 往返实测通过。
**首次真实供电/CCF 租约通过；资源归还和同 boot 第二世代恢复仍未测试。**

固定 serial `PECM30TEST000001`，新 boot
`5521dcea-a22d-451d-85cf-b0f0ea8f848a`，仍 kernel #303
`7.3.0-00055-g3eb8974ab7f6-dirty`，WLAN SSH 为 `alarm@192.0.2.159`。

| 当前产物 | SHA256 |
| --- | --- |
| bundle manifest | `8199ef7fd2c9e65d9039da4e9fa579dab7846b59bc1a5b627e09aacecea871b0` |
| 持久 owner | `00abea5f1baa3e2e543ba0c679741ec0ec64aeb64bec059087e78ddc71cbfb15` |
| MD 模块 | `fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a` |
| SCP 映射清理模块 | `725cbce86a2625449d243739a7d855172108207ea44eb4709d301c3c8cf158b8` |
| runtime wrapper | `749ea79921c138ce9019c74a8ddeda38b0fe925771bc5eb24efc698ddc071ac3` |
| boot verifier | `4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d` |
| stage verifier | `570a2edc1cfbd75a313242a5d0cef60e27fdd5b4219be8b9ef67c1b94501066b` |

MM 插件仍CB版本，固件、模板、AP IMU所有权及所有已安装服务/软件不变。
DPMAIF候选没有打包、上传或加载；没有短信、拨号或蜂窝IP测试。

## 严格打包与原子准备

`scripts/build-pecm30-radio-resource-owner.py` 从已实测2cb1f812基线构造完整包：
仅新增owner模块，严格替换已审核的MD、SCP、wrapper、stage/boot verifier和pins。
两个资产清单同时扩展，要求 `atf-witness-ready-v2` 和SCP mapping cleanup profile。
旧verifier必须拒绝新清单，不以忽略未知模块的方式兼容。

新wrapper先拒绝已有MD/SCP/owner，再加载owner和自己的临时power_off_only MD，
之后才走既有SCP与正常MD启动。不卸载陌生在线owner，失败不盲目归还资源或force rmmod。

`scripts/upgrade-pecm30-radio-resource-owner.py` 核对精确旧boot、MM2943/MUX2873及
starttime、原记录、PM counter9、无bearer/数据owner、WLAN唯一路由和睡眠mask；使用
与PM测试同一独占锁。实机预检与准备unit成功，准备期间原MM/MUX未停止。

目录通过已测试的 `renameat2(RENAME_EXCHANGE)` 原子交换；独立回退timer在成功后取消。
失败只恢复已知原包，拒绝覆盖未知部署。接受标志只表示资产准备，不代表新模块已运行。
原包及原once-per-boot记录完整留在设备：
`/var/lib/pecm30-md-owner-atf-20261210/package-v1/owner-assets-0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/previous-bundle/`。
其manifest仍为2cb1f812，旧provider/PM/睡眠证据均未改写。

## 有序交接和自动启动

新交接绑定沿用已逐寄存器测试的stop/reset实现，全程持PM锁。停止MM/MUX、排空两个
SCP IRQ接收者、卸载原MD，再用**原包旧MD**执行power_off_only；不拿依赖新owner的
候选替代旧MD。实读primary ACK及PWR_ON/RESET_B清零、buck isolation两位已置位、
两组完整protection已建立，然后SCP reset与RTC marker读回通过，才提交一次WDT复位。

主机只匹配固定serial，并再次getvar核验；使用原fa7a8558 opt-in镜像临时fastboot boot，
命令成功，没有刷分区。确认新boot后仅终止了残留旧host SSH进程，没有重复设备复位。

新boot MM2743/MUX2706、NRestarts0；startup/ready成功且MainPID0。kernel.json已记录
真实HS2/AT、SCP ownership/logger/sensor-event和owner状态：

| 实机字段 | 结果 |
| --- | --- |
| generation / MD resource_generation | 1 / 1 |
| stage / client_ready / pinned | 6 / Y / Y |
| clock_enables / rail_enables | 4095，即12位均置位 / 3 |
| owner refcnt | 2：自身租约pin加MD客户端 |
| last_error / fault_events / source_error | 0 / 0 / 0 |
| source_pending / source_users / source_awake | N / 0 / N |
| wakeup source | active_count1、active_since0，启动后已放松 |

这不再只是constructor get/put：owner已实际提供启动资源，并在HS2/服务线程创建后ready；
捕获前后租约一致，未因bootstrap对象退出丢掉引用，也未永久保持启动wakeup。

**ATF握手仍未实机验收。** md_src_lock_en为0，请求开/关计数均0，held/error/wake_try也为0。
原厂返回值契约和REQ/ACK本地测试不能替代真实请求/释放见证；没有直写SPM伪造握手。

## LTE、CCISM及当前闲置状态

通过已有标准MM控制器，只设置allowed modes。独立记录证明LTE-only时实际
LTE/home/attached、模式4g、信号有效且recent=yes；恢复全RAT后实际NR/home/attached，
原自动模式恢复。两个阶段bearer均空，路由仅WLAN，没有APN/PDP/IMS/IP业务测试。
注册/附着仍可能有运营商信令，不表述为绝对零计费保证。

模式unit成功终止，恢复timer inactive，没有待执行模式测试或恢复任务。
随后只读固定窗口证实AP runtime848、feature14 NOT_SUPPORT/data_len0；有效新SCP日志
6468字节，无length(0)/ret(-258)。不推进消费游标、不填环元数据；仍是按本机原厂禁用
未协商路径，不是可选SCP↔MD后端已实现。

八核在线，trace0、alarm空、pm_test none、freeze_filesystems0、四sleep target仍masked，
MD/IRQ/TTY/PM故障均0。**本boot PM counters及kernel success/fail均0**；旧boot的9次
成功只作历史，不能算本候选睡眠回归。

## 证据与剩余

原始归档 `artifacts/pecm30-md-owner-atf-20261210/device-owner-validation-5521.tar.gz`，
SHA256 `550cf9cbf11a7ca284e13e30b84a94f5acbccf9012770c240ad8e42f16a9f602`，含准备/旧包/
交接、新启动记录、MM两阶段、runtime/SCP日志及clock/regulator/wakeup快照。含私有数据，
不公开分发。`scripts/test-pecm30-owner-boot-evidence.py` 重验原始归档5项通过；完整包13项、
交接6项也通过，均为本地检查，不执行硬件操作。
完整离线回归46套件/286项通过，见 `full-regression-v8.log`，SHA256
`b2ba0da795cbc88424d40bd2bbda5c17feddb4adbd93020765a6aa3f3cb054e8`。

下一步需受保护地MD off/双SCP reset后归还，再独立记录同boot新世代启动；不能重放
现有startup/handoff/mode/temporary-boot脚本。还需真实ATF请求见证与新包PM回归。
自然失网/异常恢复、300秒连续窗口、长待机功耗、WDT SPI78、SA/NSA及跨覆盖仍未完成。
完整目标保持active，无人值守继续不短信/通话/蜂窝联网，不写NV/分区/USB角色或固件指令。
