# PECM30：原生EREG5归属、LTE回归与新RTC短睡窗口

## 当前结果

2026-12-10，同一目标serial `PECM30TEST000001`，boot
`5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303。当前包
`67c473c0c167c86f5b417f4cdcf4b91c022fce1c028da2bb3e91083f568eca54`，
插件 `0cadd10f6338eaf5e561011eae14298f24fefb6c181b9f76c76eb8f12065e746`。

本轮已取得以下实机证明：

- native MM确认REG_REPORT_MODE版本5，EREG能力掩码`0x3f`，只支持0–5，不盲试9。
- 从实际原值0申请模式5，设置后真实query读回5；不是只收到OK就验收。
- 当前包LTE-only → 全RAT自动NR/home/attached、新鲜有效信号回归通过，原模式恢复。
- 一次MM-only正常重启中，旧MM真的恢复0，新MM从0重新配置并读回5；MD/SCP/owner不动。
- 新的四级pm_test通过，随后RTC+15秒窗口实际暂停`13,857,296,539ns`，RTC子IRQ1→2，
  alarm已投递清空，原MM/MUX/owner恢复，之后有新的正常原生TX/物理RX。

这证明了**当前EREG5配置下的Linux deep短窗口**，不是长期待机功耗、SoC最低电源态、
桌面自动睡眠或完整异常自动恢复已通过。完整goal保持active。

## 通知配置按实际能力选择，不照抄原厂重试

源码在保留父类CS/PS/EPS参数后，由MM自己持有的network DLCI3完成：

1. `EMDVER?`必须实际解析出REG_REPORT_MODE5。
2. `EREG=?`必须返回可解析的支持集合，也必须声明恢复模式0。
3. 优先选已声明的9；未声明9但声明5则直接选5；二者都没有就拒绝，不发送setter。
4. `EREG?`必须确认当前原值0；登记本进程归属后再设置目标，严格query读回目标。
5. 错误时归还原值0并核对；正常disable也在归还后才调用父类。未知外部改动不擅自覆盖。

真实MM54702取得掩码`0x3f`，所以直接选择5，没有先试9，也不因任意错误猜测重发5。
29项实际GLib异步C场景覆盖两种已声明目标、未声明恢复值、错误、设置被忽略、
未知外部改动、父类/端口错误及归还失败；部署另有独立回退和原生归还门禁。

新插件没有修改CEREG/CGREG策略、其它radio/bearer/SMS/voice源码或硬件模块，没有裸TTY
旁路服务。初始化后的正常CEREG回复仍可按现有解析器处理，当前包真实注册及LTE/NR均通过。

## 原生归还与新进程重新读回

LTE/NR往返约59.6秒完成，之后只执行一次systemd的MM restart，不停止MUX或重置MD/SCP：

| 阶段 | 实际证据 |
| --- | --- |
| 旧MM | 54702，原生disable实际恢复EREG0 |
| 新MM | 56394，实际重新读到原值0、能力0x3f，再设置/读回5 |
| MUX / owner | 21362不变；generation2/released1，stage6，refcnt2不变 |
| 网络 / 数据保护 | NR/home/attached，bearer空，默认路由仅WLAN |

这不是SIGKILL恢复，也不是自然掉网后的自动恢复。当前归属仍存于MM进程内GObject；
崩溃后如何可靠继承/归还需补持久租约，尚未进行硬杀MM注入。

随后35秒被动trace总持有约38.11秒，取得30个CRC完整CMUX帧，没有解出DLCI2 CREG/EREG
注册通知。更早ECREG0窗口本来就曾安静，**不能凭这次无通知认定它修好了所有早醒，或是
原50.695ms早醒的唯一根因**。部分后续日志只有RX头、没有完整payload，不补造缺失帧。

## 新PM证据链与控制器目录修正

旧的50.695ms失败和原4级debug记录都保留，不把旧zero门禁改成5后直接重跑。
新链要求实际EREG5、当前包LTE/NR、正常MM归还/重新读回、被动观察、原进程/资源连续，
并绑定原早醒结果SHA256 `8d73e21c...`。初始计数明确是5/0，不伪装成零。

第一版控制器在加锁阶段安全退出，completed为空、PM计数仍5、未发起mem：修改模块
`BASE`不会修改Python函数已经绑定的默认`base=BASE`，导致内层仍申请了外层全局锁。
保留这次失败和原源文件后，第二版显式传`base=pm.BASE`并使用新证据目录。
新增回归直接运行冻结PM helper，在实际持有外层文件锁时验证四个新debug目录，
不再仅用mock调用证明目录正确。

第二版新链的实机计数为：

| 阶段 | kernel success | 说明 |
| --- | --- | --- |
| 起点 | 5 | 历史4次debug和1次早醒 |
| devices/platform/processors/core | 6/7/8/9 | 新包新目录，各自重验原进程和计数差值 |
| 单次真实RTC窗口 | 10 | CLOCK_BOOTTIME−CLOCK_MONOTONIC测得13.857296539秒，RTC子IRQ1→2 |

新RTC窗口debug为none、selected deep、八核在线；没有关闭CCIF wake来通过测试。
最终wake IRQ133，alarm空，noirq累计8、refused/fault0。**10次success不等于10次真实长睡：
其中8次debug、1次早醒、1次本轮RTC窗口。**

新窗口接收trace由独立90秒恢复timer保护，最后恢复0且timer停止；RTC只清自己的alarm。
冻结的PM/RTC验证函数本体和时间/IRQ判据未修改。原V1控制器失败并非一次硬件睡眠失败，
没有自动重试同一已消费目录。

## 恢复后不是缓存注册假象

原MM56394/MUX21362、owner实例及启动记录未变，正常原生控制面在观察期取得：

- 物理RX增加20包/279字节，native TX增加434字节。
- MD exception、IRQ、TTY与PM fault均0，八核0–7、USB UDC configured、WLAN SSH正常。
- 另一次不发AT、不改内存/游标的固定保留窗口读取：AP runtime848字节，feature14
  NOT_SUPPORT/version0/data_len0，当前有效SCP日志6608字节无length(0)/ret(-258)。
- SCP消费者游标仍0；这些是当前缓冲区的内容，不假称有新增日志，也不是可选SCP↔MD
  CCISM后端已实现。原厂不协商该路径的策略保持。

owner `3aa131af`、MD `fcba6745`、SCP `725cbce8`均未更换；clock4095/rails3、refcnt2、
generation2/released1和故障0保持。源时钟请求开/关仍0，未据短睡通过声称ATF握手已验证。

## 剩余范围

- 补进程崩溃下的通知租约与恢复、resume后实际EREG状态核对；当前不是SIGKILL或MD WDT闭环。
- 核对MM/logind/PowerDevil的标准睡眠链。本轮直接走内核PM，四sleep target仍masked，
  没有开启自动睡眠；正常MM disable会归还0，不能假定桌面路径与本轮相同。
- 新证据链下的重复/更长窗口、真实CCIF与其他物理唤醒、长期电池耗电仍待验收。
  USB仍供电，短窗不能代替拔线待机或最低电源态测量。
- source-clock真实REQ/ACK和功耗归属、自然失网/异常自动恢复、data-owner协调、跨覆盖
  及SA/NSA仍未完成。当前只证明基础LTE/NR，不进行短信、通话或蜂窝IP测试。

没有刷分区、写NV、修改固件、切USB角色、交接AP IMU或重启整机/MD/SCP/owner。

## 证据与回归

`artifacts/pecm30-md-recovery-20261210/device-ereg-filter-v11-checkpoint.tar.gz`，SHA256
`d7436f1f1b5f4d80405054803822f950b88732152480a3a75ab8f6193d2057af`，包含全部V1–V11、
原生读回/归还、LTE、两个控制器、四级debug/RTC、正常收发、只读runtime/logger及最终状态。
归档含设备私有信息，不公开分发。源码/二进制快照另存`checkpoint-ereg-v11/`，不依赖out目录。

`test-pecm30-ereg-filter-evidence.py`八项直接重验实际归档，四级PM与RTC后的差值重放未改的
实际`PM.verify`。完整89套件/478项通过，`full-regression-ereg-v11-v2.log` SHA256
`34bff1abba57d7f7799289eee3715c0d9ac63da745115ab5d23f3d6513727bb8`。
ARM64 Wall/Wextra/Werror构建和`git -C linux diff --check`通过，内核源码/模块未改。
