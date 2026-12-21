# PECM30：真实资源归还、启动电压缓存与恢复

后续同一新owner第二代和新版LTE/NR已真正通过；四级PM也通过，但15秒真实RTC窗口
约50.695ms早醒，严格记为未验收。当前MM21400/MUX21362，详见
[第二代与PM实机记录](pecm30-md-second-lease-pm-20261210.md)。本页以下保留第一代恢复历史。

## 当前实机状态

2026-12-10，目标 serial `PECM30TEST000001`，仍为 boot
`5521dcea-a22d-451d-85cf-b0f0ea8f848a` / kernel #303；本轮没有重启手机。
WLAN SSH `alarm@192.0.2.159`。最终 MM18773 / MUX18751、NRestarts0，ready active，
SIM/NR registered/home/attached，bearer为空、默认路由仅WLAN。

| 当前资产或状态 | 结果 |
| --- | --- |
| 完整bundle manifest | `6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a` |
| 持久owner模块 | `3aa131aff1536f67cfcf309eb14a70e2bbca7cfae07791eb54c8ee5481332358` |
| MD / SCP / MM插件 | `fcba6745` / `725cbce8` / CB，均未改 |
| owner实例标识 | `voltage-sync-v1-5521dcea-a22d-451d-85cf-b0f0ea8f848a` |
| 新实例generation / released_generation | 1 / 0 |
| stage / client_ready / refcnt | 6 / Y / 2 |
| 私有CCF / 供电引用 | 4095，即12路 / 3路 |
| owner故障 / source请求开关 | 0 / 0、0 |
| wakeup / PM | 启动wakeup已放松；本boot success0/fail0，未做睡眠 |

这是**卸载已完整归还的旧owner后，新owner实例的第一代**，不是原owner第三代，
也不是新owner的同实例第二代验证。旧版LTE基本驻网和LTE→NR已有实测；本次同步修正版
只恢复了NR注册，尚需在本版重新做LTE往返。

## 原owner第一代真实归还与第二代失败

第一次恢复的SCP stop helper在写入前安全拒绝：两个reset别名同为`0xff01`并非
“另一个命令pending”。修正为核对两别名bit0一致，再向SET写1，实读均清零。
正确helper为`5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2`。
旧失败版本、日志、无写入见证及其原控制器均保留，不重放。

随后原owner的generation1已真正完成：

1. MM/MUX停止，两个SCP IRQ接收者排空，原MD卸载而owner保留12路CCF/3路供电引用。
2. `power_off_only`证明MD off、完整protection和buck isolation；双SCP core reset读回通过。
3. SCP映射清理后才写`release_generation=1`，得到generation1/released1、stage0、
   clocks0/rails0/refcnt0、wakeup放松，SCP映射为空。
4. **同一个owner对象**开始generation2，SCP成功重启，但MD启动电压读回失败，未放行启动。

真实日志第一次为`vmodem=575000->825000`，第二次为`575000->575000`、`ret=-5`。
物理provider `vproc_vpu`为575mV，持久consumer却仍缓存825mV请求。VSRAM_MD为SPMI S3
`vproc_gpu`，VMODEM为S3 `vproc_vpu`；不能拿MT6359上同名`vmodem`替代。

第二次失败后没有盲目重试：owner保留generation2/released1、stage7、12路CCF/2路供电、
refcnt1。MD模块已退出，但新SCP/接收模块仍live；初始化还曾清除总线保护，不能凭
“MD没启动”就跳过再次建立完整cold状态。

## 根因与启动阶段同步修正

`linux/drivers/regulator/core.c`的`regulator_set_voltage_unlocked()`对与该consumer上次
完全相同的请求直接返回，不重新写PMIC。MD固件在运行阶段合法降到575mV/650mV，
并不会同步更新AP持久consumer中的825mV/700mV请求缓存。

采用标准`regulator_sync_voltage()`：其文档明确适用于协作的外部控制源改变电压后，
重新应用该consumer配置。新owner仅在**MD尚未上电的启动阶段**，set voltage成功后
调用sync，再enable及严格物理读回；仍要求825mV/825mV/700mV。
不定时强压、不在MD运行中覆盖固件DVFS，不改原厂PMIC寄存器、不放宽读回门禁。
持久provider句柄、原供电/CCF归还顺序、ATF协议和MD客户端API不变。

候选在独立`out/pecm30-md-voltage-sync-20261210/module`，不改已封存的V2模块。
实际owner C代码的11个专项场景复现原缓存问题，检查同对象五代重启、各路sync失败、
物理电压未变化时仍拒绝，以及set失败不再发sync；ARM64 W=1构建通过。

完整包仅替换owner、相应pins与manifest，并新增启动电压策略元数据；所有MD/SCP固件、
模板、MM插件、已安装服务及AP IMU所有权均不变。通过原子完整目录交换部署，旧完整包
保存在新实例证据目录的`previous-bundle/`，不是直接偷换旧清单中的二进制。

## 原owner第二代的安全清理

新控制器绑定确切失败证据和owner字段，预检通过后只执行一次：排空两个SCP接收者，
用原MD的`power_off_only`重建完整cold状态，双SCP reset，清理映射，最后归还generation2。
实机为generation2/released2、stage0、clocks0/rails0/refcnt0，保留历史fault_events1。
归还成功后才卸载旧owner；独立记录旧实例终止和新实例从generation1开始，未伪造连续世代。

## 根文件系统ENOSPC与不中断MD的接续

新实例已经通过HS2及AT/ATI/CGMR，owner ready、故障0；但runtime退出时保存dmesg遇到
ENOSPC，控制器因日志写入失败终止，原`result.json`为空。没有将它回写为成功。

检查发现Linux分区`/dev/sdc61`为47,806,644,224字节，而ext4仍是1,835,008个4KiB块，
即7GiB镜像的初始大小。严格核对serial、boot、根挂载、PARTLABEL及分区大小后，
仅执行一次在线`resize2fs /dev/sdc61`，扩至11,671,544个4KiB块。
现在根文件系统约44GiB、空闲约37GiB；没有改分区表，Android userdata仍为64GiB，
没有删除用户数据或历史证据。恢复控制器的后续本地版本已加入“完整备份大小+64MiB”
空闲空间预检，拒绝在不足空间时复制或加载模块；原已消费设备脚本不覆盖。

独立接续控制器核验封存runtime hash、真实HS2/AT/IRQ状态、原控制器MainPID0及空result，
确认只是最后保存日志失败，再归档旧CMUX marker、加载n_gsm并启动MM/MUX。
**没有重跑MD runtime、复位SCP、重启手机或再发裸AT**。NR注册已恢复，原once-per-boot
kernel/registered/BROM记录保持不变，新的成功另写证据目录。

## ATF SCP资源接口订正

已只读分析本机BL31，`0xc2000232`分派到`0x4ce19304`，x1是command、x2是mask。
现有`scp_resource_req(1)`实际为command1/mask0的release callback，不是“申请resource id1”
或递增数值引用。request/release是按用户位OR/AND，重复标准stage3并非该资源的引用泄漏。
关键常量跳转需看指令，IDA伪代码对此处不完整；见原始
`artifacts/pecm30-md-recovery-20261210/own-atf-scp-resource-contract.json`。
这次分析未调用硬件SMC；MD source-clock的真实请求/释放握手仍未实测。

## 证据和剩余

- 真实generation1归还/旧generation2失败：`device-generation2-failure.tar.gz`，SHA256
  `2cf653bdc0816aed61795d9150fc2e192ddf9d0458521fa2a03ece35767547ca`。
- 原新实例ENOSPC失败完整保留：`device-restore-enospc-v1.tar.gz`，SHA256
  `77118f379a67a3a3246871693e0f8909dafe6428158d452da9f37822ae3202e6`。
- 第二代安全归还、新完整包、实例交接及接续注册：`device-voltage-sync-final-v1.tar.gz`，SHA256
  `326241cea56011b8727e51df47485bdd5676ef774d27f3fe0ee6d7ed99b935f8`。
- 原始归档由`scripts/test-pecm30-md-recovery-evidence.py`实际重验，不仅检查文字总结。
- 最终56套件/328项离线回归全部通过，`full-regression-voltage-sync-v2.log` SHA256
  `5d092bd416dc379705ad2ab8a493753fd14b85cceac2f303eb87ea8126690b82`；其中包含原始实机归档
  重验4项。`git -C linux diff --check`通过，本轮未修改既有dirty kernel源码。

以上均在`artifacts/pecm30-md-recovery-20261210/`，含私有数据，不公开分发。
**下一步仍需同一新owner的第二代真实恢复、新版LTE往返、真实ATF source-clock见证、
新版PM回归、自然失网/异常恢复、长待机功耗、SA/NSA及跨覆盖验证。** 旧包的9次PM成功不能
算本版已测；修正启动缓存不等于完整异常自动恢复。目标保持active。

无人值守仍不短信、通话或蜂窝IP测试，不刷分区、不写NV/USB角色、不修改固件指令。
