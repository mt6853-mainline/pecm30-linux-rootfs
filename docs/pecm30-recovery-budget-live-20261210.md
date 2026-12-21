# 基带恢复预算正式部署及新插件睡眠恢复验收

> 后续已补齐本页当时未验收的“最新整套软件冷启动”：当前是新cca99c0c实例、同33c8/8a28、
> MM2924/MUX2877、fresh PM0。最新入口和证据见[正式软件冷启动验收](pecm30-budget-coldboot-20261210.md)。
> 本页86fd/MM30291/PM8是关停前历史，不再是当前设备；原记录和睡眠结论保留。

## 当前结论

2026-12-10，同目标 `PECM30TEST000001`，boot
`86fddef6-2174-497c-8e7f-bdc8b8f74797`、#303。恢复预算修正已实际部署，
不再是本地候选；新插件真实LTE→自动NR、一次标准logind睡眠及原生对象重建通过。
没有重做旧300秒窗口、四级debug或冷启动，没有短信、通话或蜂窝IP/PDP/APN测试。

| 身份 | 最新已验证值 |
| --- | --- |
| 安装bundle SHA256 | `33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5` |
| MM插件 SHA256 | `8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100` |
| MM | PID30291、starttime579166、NRestarts0，实际映射插件inode526767 |
| MUX | PID2867、starttime4212、NRestarts0，未停止或重建 |
| Provider | 原owner43663、MD44372、SCP44041、logger44253、sensor44323、n_gsm44832 |
| Owner | generation1/released0、stage6/ref2/12CCF/3rails、ready/pinned、fault0、source1 |
| PM | driver8/noirq7、kernel success8/fail0：四debug＋四次真实睡眠，不称八次深睡 |
| 驻网 | 新MM的modem0→1，自动全RAT、NR/home/attached/recent正信号、bearer空、默认路由仅WLAN |
| 最新检查点 | source20349/20349、users0/pendingN/error0/awakeN；计数可自然增长，不清零 |

### 部署与LTE

只改插件中的 `mm-radio-pecm30.c` 和对应bundle元数据，其他二进制、固件、服务和启动文件不变。
旧MM2896先通过原生流程真实归还EREG0、删除租约并退出，事务持有有效runtime mask后才原子替换；
新MM30291映射新inode并实际提交新的原生持久EREG租约，能力version5/mask63、选择及读回5通过。
没有MD/SCP/手机复位、模块重载或MUX停止。部署约18.229秒，独立回退timer已停止，未执行回退。

新软件独立LTE对照约55.486秒：标准MM设LTE-only，真实LTE/home/attached/recent正信号；
随后恢复全RAT/自动NR。MM/MUX进程、原provider、原始BROM/启动记录和当时PM7未变。
这是新插件自己的验证，不挪用旧软件LTE成功。

### 恢复预算修正的证明范围

旧预算随每个 `Pecm30Radio` 的g_new0重建而丢失。现在MM进程内共享三次预算和not-before，
新对象不能重领三次，也不能把原360/720秒退避缩成180秒。原失网观察、异步owner检查、
自动选网意图、RF/data-owner/DPMAIF/异常门禁和AT命令保持不变。

三个实际C/GLib异步场景在ASan/UBSan下证明跨五个对象最多三次恢复、原退避保持及禁止场景
不消耗预算；AArch64 Werror编译和动态导出符号集合检查通过。
实机进一步证明新二进制确实被加载、标准睡眠后的对象重建与原生EREG恢复可用。
**没有真实自然失网或非零预算消耗实测，不把本地C测试冒充真实掉网恢复；也不是跨MM进程重启的全boot预算。**

### 新插件标准logind睡眠

`scripts/pecm30-budget-logind-once.py` 只接续实际新软件PM7前驱，使用冻结的已验证logind算法，
独立证据目录、runtime target及cleanup timer，只允许一次RTC+30窗口。旧PM7 reader不放宽，
原controller和原始档案不改写；cleanup独立于主controller锁，成功或失败都不得重放。

- 提交前RTC剩27秒，**实际暂停24.916764078秒**；RTC子IRQ3→4、alarm消费，wake IRQ133。
- 标准logind/MM inhibitor、systemd user.slice freeze/suspend/return/thaw均有实际日志。
- 同MM30291中modem0→1，原生孤儿租约接管、EREG0恢复、重新提交租约及EREG5读回、NR驻网通过。
- PM7→8、noirq6→7、kernel7/0→8/0；原provider、owner世代、MUX及MM进程/starttime未变。
- armed到returned窗口物理RX包/字节、TX字节、CCIF IRQ均未增加；没有另开trace或改变唤醒源。
- 主unit `pecm30-budget-logind-v1-86fd.service` exit0/inactive，独立cleanup timer inactive；
  部署/LTE任务和各自timer也全部inactive，没有仍待执行的睡眠、模式切换或复位。
- 最终八核在线、USB configured/device、WLAN up、PM_test none、RTC空、trace/debug0，四sleep target恢复masked。

该窗口只验收新插件的睡眠/对象重建兼容性；此前20.979/115.289/295.066秒属于旧插件同provider历史，
不扩写成新插件长睡或新整套软件冷启动通过。

## 当前只读入口

```sh
sudo -n python /var/lib/pecm30-recovery-budget-20261210/logind-tools-v1/pecm30-budget-logind-once.py \
  --observe-only --expect-boot-id 86fddef6-2174-497c-8e7f-bdc8b8f74797
```

SHA256 `f48d070bdd84a8d5e84cdf10fcbb49eb85115e53b1637a4b5abe7f2d134ac986`。
重验实际部署证据、PM7前驱、当前bundle/实际插件映射、进程和provider身份、标准睡眠日志及PM8连续性。
返回 `new_sleep_requested=False`、`new_software_cold_boot_verified=False`。
`--execute` 已消费，不可重放；旧budget-plugin PM7 observer应拒绝当前PM8，不修改其门禁。

持久检查点：`/var/lib/pecm30-recovery-budget-20261210/checkpoint-budget-PM8-v1/` 的
`health.json`、`units.json`、`policy.json`。旧PM7检查点保留为前驱，不再称当前状态。

## 原始目标与剩余边界

| 项目 | 已完成 | 尚未完成 |
| --- | --- | --- |
| LTE | Linux真实LTE驻网、多轮标准LTE→自动NR，新插件再次通过 | 不等于LTE数据、移动性或弱覆盖验证 |
| CCISM零长度 | 本机stock不支持的feature14正确NOT_SUPPORT/data_len0，新SCP日志无零长度错误，LTE不依赖该路径 | 可选后端及旧强制共享环物理可见性未全证，不强开未协商通路 |
| 启动/恢复 | 正式source1自动启动有原冷启动证据；新插件上线、MM历史崩溃恢复、跨对象预算修复及新插件睡眠重建通过 | 新整套软件冷启动、真实自然失网、完整MD异常/WDT和data-owner协同未全验收 |
| 睡眠/功耗 | 同provider四debug＋四真实窗口，新插件一次标准logind/RTC与驻网恢复通过 | 最低SoC态、实际整机待机耗电及多小时稳定性未证明；12CCF/3rails、clk_ignore_unused仍在 |
| 网络体验 | recent正信号、自动选网、LTE/NR受控往返 | 弱覆盖、跨小区、完整SA/NSA场景未实测，generic的5gnr不能单独证明 |

完整goal仍active，不能仅因LTE和睡眠通过就宣告所有目标完成。
无人值守不主动发短信、拨号、蜂窝IP/PDP/APN，不抢MM端口、写NV/分区、切USB角色/升压、
改固件或AP IMU所有权，不用主动注销冒充自然失网，不裸复位MD或手机。
USB供电且电池Full时的支路电流不能当整机功耗；不反复重复已通过窗口换取“进度”。

## 持久证据

全部位于 `artifacts/pecm30-md-recovery-20261210/`，原始设备/SIM/网络日志私有mode600，长期留工作区和/var/lib。

| 文件 | SHA256 |
| --- | --- |
| `device-budget-deploy-v1.tar.gz` | `e1505b938c235e80530d4cc25920790f23a66ccdc58e2a2b27f3145450bfe07a` |
| `device-budget-LTE-v1.tar.gz` | `e858558a1439a4b682441a86f3d8670a4380b6524143d214e14b0426da76127b` |
| `device-budget-plugin-checkpoint-v1.tar.gz`（旧PM7前驱） | `d87dd242a73104f980ae4087d4270610931d1570e540e92f63c2448197dfe97e` |
| `device-budget-logind-v1.tar.gz`（新PM8及检查点） | `15bbe2743f6e8e23e6c9f7a9ba33a02cfd274386d38e02204c09d50b13531b87` |
| `full-regression-budget-deploy-v2.log`（115套件/711项/失败0） | `a379480f2b3c66f7b94746a5df75c19f02d55fcb1069d292a958ec1ed064bfb4` |
| `full-regression-budget-logind-v1.log`（116套件/721项/失败0） | `3240cb70e48bf5ef6e478e300d7c58646b78c8ebcaa47bebb09f9affe810ca44` |

新标准睡眠专项10项通过，含实际新插件睡眠档案回放、篡改RTC/失败历史拒绝及cleanup所有权/入口检查。
最终全量**116套件/721项通过、失败0**，包含上述实际C/ASan/UBSan和新睡眠证据检查；
py_compile与linux diff --check通过。
