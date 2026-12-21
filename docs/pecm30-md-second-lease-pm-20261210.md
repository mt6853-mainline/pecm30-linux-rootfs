# PECM30：同owner第二代、LTE/NR与在线基带PM回归

## 当前结论

2026-12-10，目标serial `PECM30TEST000001`，boot仍为
`5521dcea-a22d-451d-85cf-b0f0ea8f848a` / kernel #303。本轮不换包、不重启手机，
线上仍为manifest `6aea2bd2` / owner `3aa131af` / MD `fcba6745` / SCP `725cbce8` / CB插件。

**同一个voltage-sync-v1资源owner已经完成第一代归还、第二代启动及重新注册。**
没有卸载/重新加载owner伪造连续世代；上轮启动电压缓存修正已取得这项真实验证。
随后该第二代真实LTE-only/home/attached、有效信号与恢复全RAT自动NR均通过。

新版devices/platform/processors/core四级pm_test也通过，但15秒RTC真实睡眠窗口
提前醒来，仅记录约50.695ms暂停，**不能验收完整真实睡眠窗口**。已停止，不重跑失败入口。
当前MD和原MM/MUX恢复正常，四sleep target仍masked，RTC alarm已清空、pm_test为none。

## 同owner第二代及启动电压修正

实例标识保持`voltage-sync-v1-5521dcea-a22d-451d-85cf-b0f0ea8f848a`。
新控制器只接受上轮第一代真实注册证明、完整6aea2bd2包、MM18773/MUX18751的实际
PID/starttime、generation1/released0、故障0与空数据owner；持原PM独占锁。

实机顺序为：停止MM/MUX，排空两个SCP接收者和n_gsm，卸载MD但保留owner私有引用，
用原`power_off_only`重建完整MD off/protection/isolation，双SCP reset，清理SCP映射，
最后release_generation1。实际得到idle/released1、clocks0/rails0/refcnt0。

之后**不reload owner**，使用已冻结的generation2 runtime，重新启动SCP/MD：

| 项目 | 第二代实际结果 |
| --- | --- |
| generation / released_generation | 2 / 1 |
| VMODEM启动前→启动后 | 575000→825000 µV |
| VSRAM_MD启动前→启动后 | 825000→825000 µV |
| 资源 | 12路CCF、3路供电、refcnt2，ready/pinned=Y |
| 供电/协议门禁 | 严格启动电压读回、HS2、AT/ATI/CGMR全部通过 |
| 故障 | owner、MD exception、IRQ、TTY均0；source请求开/关仍0 |
| Native控制面 | MM21400 / MUX21362，NRestarts0，重新NR/home/attached |

原consumer缓存825mV、固件运行时降到575mV的条件真实重现，第二代仍升压成功，
证明启动阶段`regulator_sync_voltage()`解决了此前同值set被no-op的问题。
没有在MD运行中强压或修改PMIC原始寄存器。旧once-per-boot/BROM记录保持不变，
新证据另写`same-owner-generation2-<boot>/`，不把它描述为新整机自动启动。

## 第二代LTE与NR回归

复用已冻结、SHA256为`54f9eed0`的标准MM模式验收逻辑，新增更严格的包/owner第二代
门禁和独立证据目录。只经MM切allowed modes，不抢DLCI3/59、不发裸AT、不复位射频。
保留600秒独立模式回退timer，成功后已停止该timer。

实际先`allowed: 4g`，观察到LTE/home/attached；再恢复
`allowed: 2g, 3g, 4g, 5g; preferred: none`，观察到NR/home/attached。
两阶段signal-quality均40、recent=yes，bearer均空、默认路由仅WLAN。
此处的40是MM归一化质量，不是RF绝对标定或LTE吞吐验收。

通用旧验收器的result state含`automatic-boot`字样，独立owner-instance-context已明确
`automatic_kernel_boot_retested=false`：本轮验证的是同boot第二代，不声称新版整机开机
服务重新验收。固件、MM插件、服务文件和AP IMU策略均不变。

## PM调试通过，真实RTC窗口未通过

绑定同一第二代和新完整包，复用未改动的PM单次写入、RTC归属、cleanup与计数验证函数；
只显式绑定新boot/package，另加持久owner快照及前后连续性检查。
开始时本boot success/fail和MD PM计数均0，没有复用旧包的9次结果。

四级实际success0→1→2→3→4、fail0；每次prepare/suspend/resume均增加1，
devices不增加noirq，其余各增加1。所有原MM/MUX PID、BROM/kernel/registered记录、
owner实例及私有资源引用保持，测试阶段只代表回调/调试链通过，不等于真实长睡。

随后只发起一次RTC+15秒、debug none、selected deep的真实mem：

- CLOCK_BOOTTIME与CLOCK_MONOTONIC差值增量为`50,694,537ns`。
- RTC子IRQ前后均0，返回时原alarm仍armed；严格判定为`failed-no-retry`。
- 系统最终记录`pm_wakeup_irq=223`；当前driver的normal CCIF IRQ为223。
  恢复日志有一包44字节物理AT通道RX。已核对内核每次freeze_processes都会清除旧wakeup_irq。
- cleanup已清本轮alarm，pm_test恢复none，八核0-7在线，USB ACM仍configured，WLAN SSH正常。
- 最终kernel success5/fail0、MD attempts/suspend/resume5、noirq4、refused/fault0。
  **这5次包含4次debug和1次早醒，不能说成5次完整真实睡眠。**

目前证据指向真实CCIF活动导致的早醒，不以禁用/屏蔽CCIF唤醒“修好”测试；具体下行内容、
是否周期通知以及与控制面静默窗口的关系仍待定位。也不把SSH观察本身当成已证实原因。
下一轮应先做独立、只读、有界的CCIF/CMUX活动定位，不直接重复原15秒失败入口。

## 恢复后的通信与CCISM只读复核

PM任务确认终止后，持同一锁读取当前第二代，不写物理内存、不通过misc log设备消费游标，
不发送新的AT。固定保留窗口双读runtime与logger控制头，生产者变化即拒绝该次采样。

- AP runtime为848字节；feature14真实NOT_SUPPORT/version0/data_len0。
- 当前有效SCP日志6608字节，无`length(0)`/`ret(-258)`；read cursor仍0，未推进消费者。
- 恢复后独立约16秒观察到物理RX增加13包/247字节、native TX增加56字节，
  owner/原MM/MUX不变，故障0，证明不只是D-Bus保留了缓存注册状态。
- 原厂不协商SCP-CCISM的策略保持；这不是可选SCP↔MD共享环后端已实现。

USB供电仍online、电池状态Full，这不是拔线待机耗电测量。源时钟SMC实验仍关闭、
请求计数0，不把本次PM调试或早醒当作ATF请求/释放握手已经通过。

## 证据与下一步

原始归档`artifacts/pecm30-md-recovery-20261210/device-second-lease-validation-v1.tar.gz`，
SHA256 `46d1dd485f71df3121188e31f6e1d428c3fd714c8afa4d9ed849da2eae2adb7b`，包含新
控制器、release/第二代runtime、LTE/NR原始快照、四级PM前后、早醒失败和只读观察。
`scripts/test-pecm30-second-lease-evidence.py`直接重验真实归档5项通过，未改写失败结果。
归档含私有数据，不公开分发。

最终61套件/349项离线回归全部通过，`full-regression-second-lease-v1.log` SHA256
`e95c3ec30e775488abd52b1925c0ff19396ba23bf390ba85311fcb922ca77652`。
`git -C linux diff --check`通过，本轮未改动已有dirty kernel源码或任何模块二进制。

继续保留完整目标：自动故障/自然失网恢复、真实长睡/待机耗电、ATF source-clock握手、
SA/NSA和跨覆盖仍未完成；受控第二代冷恢复不是完整自动异常恢复。所有入口均一次性，
本轮PM已消费，不能把旧fresh-zero guard改成5后直接重跑。更长窗口需新的证据链和明确原因。

本轮无短信、通话或蜂窝IP测试，无NV/分区/USB角色写入、固件指令修改或AP IMU交接。
