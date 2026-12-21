# 源时钟真实REQ/ACK与归还：单次实机握手已通过

后续第三世代实际CCIF已完成5300对源请求/归还，但忙碌采样门禁误判触发有序回退；当前
第四世代source-disabled、modem0/新MM/MUX，driver PM0而kernel17不变。见
[真实传输时钟与回退](pecm30-managed-source-fallback-20261210.md)。以下为第二世代检查点，
不能继续使用其旧PID/modem7/PM17作为当前设备状态。

## 实机结果

目标serial `PECM30TEST000001`，同boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303，
原V12包、MM68345/NRestarts1、MUX21362/NRestarts0、modem7、MD/owner/SCP均未换代。
本轮不再只是execute=0读寄存器，而是明确执行了一次owner API get/put：

| 项目 | 实测 |
| --- | --- |
| 探针参数 | execute=Y、attempted=Y、completed=Y、operation_error=0 |
| SPM `0x10006430` | 请求前0x40 → 持有时0x51 → 归还后0x40 |
| 所有权 | held_get=1 → held_final=0；实际REQ bit0及ACK bit4同时置位后REQ清零 |
| owner请求计数 | on0→1、off0→1；users0、pending=N、error0、awake=N |
| 原厂SMC返回 | on/off/ACK原始值均为18446744073709551600，即有符号-16；settle=3 |
| 模块引用 | 原owner ref2 → 探针加载时3 → 成功卸载后2 |
| 原生收发 | 归还后另等正常MM轮询，TX+434字节、RX+279字节/20包，未附加AT |
| PM | driver attempts/suspend/resume17、noirq14，kernel17/0均不变；本轮未睡眠 |

这实证了本机BL31的误导性返回值契约：成功仍可能返回-16，硬件REQ/ACK及独立状态才是
结果依据。没有据该返回码重试，也没有直接写SPM请求位。整个owner世代仍为2/released1，
stage6、12路CCF/3路供电、ready/pinned、fault0，原记录和MM/MUX进程不变。

## 先补失败路径，再允许请求

此前用户态verify_cold把“MD断电/隔离/保护”和“源REQ已清”放在同一门禁，无法用于回收
已经issued但ACK超时的请求。新控制器把两种物理见证分开，但没有放宽内核保护或接管
外来REQ：

1. 固定serial/boot、PM17前驱、原模块hash及无数据owner；探针必须是唯一generation2请求，
   明确执行、实际issued、owner引用+1。不接受未知fault、多请求或额外引用。
2. 唯有已知get/put超时才进入专用路径：MM正常归还EREG0、停MM/MUX、同步排空SCP接收者/
   n_gsm、detach MD、完整MD off/protection/isolation，再用已有冷态门控helper复位双SCP。
3. 双SCP reset且接收者已排空后，才允许卸载只做iounmap的失败探针，owner仍保留请求；
   随后同一个owner的release_generation=2才可drain它自己的issued请求及归还资源。
4. put已发off而REQ仍在时，不再调用release或off，停在MD已off/双SCP已reset的保留状态。
   未擅自重试、卸载owner或冒称恢复成功。
5. 已证明归还后，专用generation3运行脚本才可重新启动，保留历史fault_events，不能写成0。
   该脚本仅替换冻结generation2脚本的归还检查和实际世代检查，不改硬件启动顺序。

新实际C测试直接提取当前已部署的voltage-sync owner/source/power代码，在ASan/UBSan下
验证10个场景，覆盖ACK超时、请求无副作用、独立冷态门禁、put超时禁止重试、迟到清REQ和
下一代初始化保留故障历史；用户态另逐项注入恢复动作失败。实机先只读预检通过再发请求。

**本次握手一次即成功，上述故障恢复和generation3分支没有实机执行。** 不能把离线故障
注入写成真正的完整MD异常自动恢复验收。原generation2/原进程从始至终保留。

## 保护、持久文件与只读入口

- 控制器 `scripts/pecm30-source-clock-once.py`，实机冻结SHA
  `970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e`。
  默认离线，execute及恢复入口均要求明确boot；根证据路径为
  `/var/lib/pecm30-creg-state-20261210/source-request-v1/request-BOOT`，已消费，不重放。
- 冻结探针模块SHA `9b074202dd8cf5d63895fe3a18c231383daae738e6d3a9e278efeb304e04cca3`；
  `scripts/build-pecm30-source-clock-once.py` 生成完整私有候选及独立generation3运行脚本。
- 主unit `pecm30-source-clock-v1-5521` exit0/MainPID0；主运行上限1200秒覆盖已有780秒的
  runtime上限及恢复观察，独立1260秒timer只处理未终结的唯一尝试，不重放已记录动作。
  本次主任务和timer都已终止，探针卸载；没有遗留源请求、wakeup引用或自动睡眠覆盖。
- 最新只读入口为
  `/var/lib/pecm30-creg-state-20261210/source-success-tools-v1/pecm30-source-clock-state.py`，SHA
  `40a844d3cbf121331837f6fe7848375f5af4dcb469fcb32f3fd6f6a19941c172`。
  --execute加--expect-boot-id仅观察，hardware()返回core/device/pm/reader。严格核对已封存
  源请求记录、on/off1、PM17/noirq14、原owners和modem7，不将旧0计数观察器改成宽松版本。
  返回的旧core.validate_owner仍是历史0计数约束；后续控制器须明确使用source-aware guard，
  不得靠把真实计数改回0复用旧脚本。
- 私有原始归档 `artifacts/pecm30-md-recovery-20261210/device-source-clock-v1.tar.gz` SHA
  `2c8777db60097142d27615c6028926f4cfd33eb3d8d11428ffdfcf529c36cfde`。
- 含当前只读工具及最终health/units/policy的私有检查点
  `device-source-clock-v1-checkpoint.tar.gz` SHA
  `b180a85341a5aeca7ea5a3101968736af5c5e6baa4729e9b549141bdc43b5a51`。
  都含设备/SIM私有信息，不公开分享；长期文件没有放到/tmp。

完整回归已完成：103套件、578项Python测试通过，失败0；含22项新源时钟/模式/真实证据
测试及10个当前owner实际C场景。日志 `full-regression-source-clock-LTE-v5.log` SHA256：
`768b7bb3d6216e8c17de096b2a607d6506e033222dda8bbb33686c9626783485`。
`git -C linux diff --check`通过；本轮没有替换内核或重编覆盖已有实机模块。

## 验收边界与下一步

### 握手后新的LTE/自动NR实测

源请求计数为1/1后，又通过标准MM接口完成一次LTE-only → 全RAT自动NR往返。两阶段均是
同一modem7实际home/attached及有效recent信号84，不只核验偏好字段；原模式已恢复，
bearer始终空，默认路由仍只有WLAN，原MM68345/MUX21362、source1/1和PM17/noirq14不变。
本轮没有再发源时钟请求，也不是新的整机冷启动验收。

模式控制器 `scripts/pecm30-source-clock-modes-once.py` 复用已冻结的模式验收代码，新增
source-aware精确guard和独立恢复timer，并将旧modem0选择替换为实际modem7；没有把
真实source计数伪装成0，也没有修改旧观察器。主unit `pecm30-source-modes-v1-5521` exit0，
独立 `pecm30-source-modes-restore-v1-5521.timer` inactive/GC，四sleep target仍masked。
私有 `device-source-clock-LTE-v1.tar.gz` SHA256：
`1024f2f9bda1efee02e4247325b9cd61e738c960dd0493fd3439c054342ae3ae`。
冻结验收的result保留历史automatic-boot命名，独立context明确automatic_boot_retested=false。

当前 `md_src_lock_en` 仍为0：这证明一次源时钟握手及释放后原生业务正常，不是每次CCIF
doorbell都已使用它，也不是最低SoC态或待机耗电完成。12CCF/3rails引用仍持有，本轮没有
新增睡眠测试。若要接入真实transport，须准备有序的下一代启动和显式参数，不能热写只读
参数、盲目切供电或重放本次once。

原RTC120通过、RTC300由物理MD提前唤醒且payload未捕获的结论不变；后续清醒态捕获的新
405字节EDMFAPP不能回填旧包。完整MD异常/自然失网、data-owner协调、待机耗电、弱覆盖/
跨小区、SA/NSA和最新整套冷启动仍未完成。完整goal active，无短信、通话、蜂窝IP、NV/
分区/USB角色/固件指令或AP IMU归属修改。
