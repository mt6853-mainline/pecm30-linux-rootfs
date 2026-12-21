# PECM30 Android radio 对照与启动交接故障（2026-12-09）

**23:58 更新**：Linux 已按同机 vendor 序列完成真实 LTE 驻网，并通过 MM 模式
接口 LTE→自动 NR 往返；下文的 Linux 未驻 LTE 为此前状态。短信/通话及在线
MD 整机睡眠仍未验收。见[无人值守实测](pecm30-lte-and-radio-unattended-20261209.md)。

后续已正常重启到fastboot并临时返回Linux #303；当前WLAN正常，但MD尚无HS1，
Linux LTE对照未执行。SCP探针配对修复、真实验证与保留现场见
[返回Linux后的启动隔离](pecm30-linux-radio-return-20261209.md)。下文保留Android对照结果。

## 当前结论

Android 中 IMEI、SIM 已恢复，用户已确认；自动取证也确认slot0为LOADED、
运营商46000、NR_SA注册IN_SERVICE。短信仍未修复。本轮未发送短信、拨号或
进行蜂窝IP测试。USB恢复后，08:05:56 UTC实际请求LTE，约2.4秒后slot0的
LTE分组注册成功，快照确认CS/PS均HOME、IN_SERVICE；08:06:17 UTC恢复完整
原允许网络集合，后续快照确认NR_SA重新HOME。Linux的LTE/短信尚未修复。
归档期间USB曾短暂离线，随后同序列号重新枚举；08:13:14 UTC再次只读确认
LOADED、NR_SA、CS/PS IN_SERVICE、原允许集合和数据开关0，needs-restore不存在。
前一次空audit文件不是检查通过证据，也不从短暂失联猜测基带或SIM再次异常。

本机当前Android为 `avium_gsi-user` / Android16，使用原机vendor；不能将整个
系统称为纯原厂ROM。对照对象是本机实际vendor RIL和Android telephony流程。
所有ADB始终指定目标序列号 `PECM30TEST000001`，没有操作其他手机。

## IMEI/SIM暂时消失的经过

| 时间（UTC） | 操作与实际证据 |
| --- | --- |
| 07:12 | Linux仍能读取此前IMEI，MM registered/home/5gnr，Calls/Bearers为空，DMA/probe关闭 |
| 07:22:59 | 获用户“自行切换”授权后，停止MM/MUX、sync，再仅一次TOPRGU软件复位到已有Android；没有刷分区 |
| Android首启 | 55.79秒开始MD启动，状态0→2；98.80秒明确报 `MD_BOOT_HS1_FAIL`，未到正常RIL/SIM读取阶段 |
| 07:30:5x | 用户另行授权仅正常重启Android一次，已执行一次 `adb reboot`，没有fallback复位 |
| 第二次启动 | 56.47秒收到HS1，状态2→3；58.24秒收到HS2，状态3→4/READY，RIL线程开始工作 |
| 07:34:53起 | 自动取证LOADED/ABSENT、46000、NR_SA；随后用户明确确认IMEI和SIM恢复 |

首轮异常与Linux→Android直接软件复位的交接有关的可能性很高，但还没有
单变量复现证明具体残留资源。停止MM/MUX不等于完整关停MD/SCP；现有loader
退出路径也不能当作完整硬件power-off证明。后续不得在基带运行时直接重放该
TOPRGU流程，必须先补充并验证基带的有序关停/交接路径。

这次没有证据表明IMEI被永久擦除。NVRAM/基带分区未被本轮命令擦写，已只读
保存当前md1img/nvram/protect1/protect2/nvcfg的hash及目录状态；缺少本次切换前
相同分区的完整hash对照，不能宣称所有NVRAM字节已证明不变，更不能盲目恢复
旧NV或刷第三方基带。`cmd phone get-imei`在本机返回权限拒绝，不是IMEI为空的
证据；IMEI恢复的结论采用用户实测确认，不伪称该API自动核对成功。

原厂枚举 `MD_STATE` 中2是BOOT_WAITING_FOR_HS1、3是HS2、4是READY；不能把
数字2误认为已就绪。`5443000C/53320000`在成功启动中也出现，单独不是损坏证据。

## 数据保护和采集边界

先将mobile_data及已有mobile_data1/mobile_data2均置0，再在phone服务可用后
完成 `svc data disable`。Android初始化时settings/phone服务一度尚未出现，
等待脚本现会有界重试；USB丢失不是身份匹配成功，不对其他设备执行配置。
最终设置均读回0，radio日志确认用户数据关闭，phone快照有DATA_DISABLED。

没有打开数据、APN/IMS测试会话，没有ping/DNS/网页、CMGS或真实呼叫测试。
Android后台和无线控制信令不能用旧Linux AP侧计数0证明零计费。仍按30MB套餐
限制工作，不将临时IMEI故障当作可反复复位、重发短信或恢复NV的理由。

## 已取得的原机RIL实录

完整只读快照在私有目录
`artifacts/pecm30-sms-receive-20261209/android-recovered-baseline-1/`，
SHA256SUMS检查可复验。包含属性、全radio缓冲、phone/telephony.registry及AT摘录。

| 实际记录 | 结论和限制 |
| --- | --- |
| SMS口3线程执行CSMS=1、CNMI=1,2,2,1,1 | 与Linux已补的direct-CMT初始化一致；不是收信成功证据 |
| radio线程执行EFUN=0,2再EFUN=1 | 原机确实存在第二参数；不能未经分析便照搬到Linux |
| network线程多次EOPS=6,1 | IDA `setUnsolResponseFilterNetworkState`（0x3901e0）确认属于通知过滤/报告控制，不是隐藏LTE附着命令 |
| E5GOPT读回7；CIREG为2,0,0 | Android基线仍NR、无该查询下的IMS注册证据，不把注册等同短信可用 |
| telephony.registry基线显示NR_SA、CS/PS HOME、DATA_DISABLED | Android基线真实驻网，普通用户数据关闭；随后LTE及恢复NR也已实测 |

现存radio缓冲起点晚于最早RIL构造阶段，缺少EGTYPE/EDALLOW/ECNCFG/ERAT的
初始写入不等于原机从不使用这些命令。下一轮应在Android框架切4G前开始持续
抓取，不清缓冲、不抢RIL所拥有的tty，不靠缺失行猜测初始化需求。

## 本轮4G实测与回退

仅通过Android已经提供的 `cmd phone set-allowed-network-types-for-users -s 0`
短暂请求LTE，参数按该机help和官方Android16源码核对，输入是二进制bitmask，
不是网络模式整数。原允许集合计算为916479，LTE集合为266240；原机mode/bitmask
与LinuxERAT值不可混用。

| 时间（UTC） | 结果 |
| --- | --- |
| 08:03 | 初版控制器的setter及restore返回Binder `Failed transaction (2147483646)`；原集合和NR均未改变，不是LTE驻网失败 |
| 08:04–08:05 | 同一个只读getter直写设备文件也失败，改成管道成功；修复命令输出捕获，读回完整原集合后清理旧needs-restore |
| 08:05:56.594 | 一次受保护续作，radio口9/DLCI59实际发送 `AT+ERAT=3,0`，随后收到OK |
| 08:05:59.023 | 原机RIL解析EGREG stat1、eAct4096；随后快照显示slot0 CS/PS均LTE/HOME，非slot1的IWLAN |
| 08:06:17.509 | 显式恢复原完整集合，RIL发送 `AT+ERAT=22,0`；后续快照确认NR_SA、CS/PS HOME |

本轮切换窗口内，ERAT/E5GOPT/EFUN/EGTYPE/EDALLOW/ECNCFG/EOPS/COPS这组控制
命令的唯一写操作是 `ERAT=3,0`。`E5GOPT?`一直为7，没有改为1，没有EFUN关/开
或额外COPS重注册。原机CGACT查询0–8均为0；所有数字后缀mobile_data设置始终
为0。没有CMGS、呼叫或蜂窝IP测试，也不能据此保证运营商绝无控制面计费。

这与Linux先前把 `E5GOPT=1`、手动选网或射频关/开组合在一起的测试不完全
等价。下一轮应先对齐原机自动选网与E5GOPT7，再单独写ERAT3/0；不能把这个
差异直接认作已证实根因，更不能把Android的成功算作Linux短信验收。

控制器源码现为 `scripts/pecm30-android-lte-control.sh`，设备路径仍为
`/data/local/pecm30-lte-control-20261209/control.sh`，两端SHA256均为
`914c16339cc9891c2e7972e97cfb1b95a79370690f9417790c9b8394a77a3a31`。
Binder调用用命令替换捕获stdout/stderr，再由shell写私有文件；没有修改SELinux
或系统权限，尚未单变量定位具体安全策略。restore先只读查询，已是原集合时
不再写setter。仍保留boot-id、目录锁、180秒设备端回退和完整集合核验。

初版switch-attempted未删除。只有旧setter和只读FD对照均精确匹配Binder拒绝、
原集合已核验恢复、没有旧LTE读回文件时，才能显式执行一次
`--resume-binder-rejection`；单独binder-fd-retry-attempted阻止再续作，旧错误文件
未覆盖。当前needs-restore已清除，original-types-restored存在；不是靠删标记重试。

新控制器14项离线回归覆盖管道输出、完整mask回退、setter返回0却打印failed、
跨boot拒绝、失败保留dirty标记和续作证据/次数限制。ShellCheck及语法检查通过。
设备私有目录已通过root只读tar取回，并核对控制器hash；普通adb pull无权限，
没有为方便取证放宽设备目录权限。

私有证据新增 `android-lte-confirmed-snapshot/`、`android-lte-restored-snapshot/`、
`android-lte-device-final/`及 `android-lte-comparison-result.json`，两份快照均有
独立SHA256SUMS。持续logcat会话在切换前已退出255；实际切换、注册和恢复的
结论来自随后取得的完整缓冲快照，而不是伪称持续抓取一直在线。

源码和设备help依据保存在 `refs/android/`；诊断脚本Bash/ShellCheck及bitmask
核算通过。Android实机LTE对照已完成；Linux LTE、短信和安全交接仍待验收。
该轮结束保持Android正常注册，没有再做Android重启或冷恢复。后续获“下一步/
继续”指示，才走正常Android→fastboot→Linux路径；不重放直接TOPRGU交接。
本轮切网没有覆盖早期附着初始化，仍不能从缺失行断言EGTYPE/EDALLOW/ECNCFG
不需要，也不将这些未知数据配置盲目写入Linux常规MM初始化。
