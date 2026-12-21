# 真实CCIF源时钟启动、空闲采样误判与有序回退

后续已经以独立封存campaign完成第五世代动态源管理、标准MM LTE/NR及RTC真实短睡；
当前是generation5、source1、driver PM5/noirq4/kernel22，非本页第四世代PM0。
见[最新managed与PM验收](pecm30-managed-source-and-pm-20261210.md)。以下保留原失败与回退事实，不改写历史。

## 实际结论

同一serial `PECM30TEST000001`、boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303，
没有换内核、owner或启动bundle。只执行了一次受保护的managed-source候选；原错误保留，
未重试候选，没有短信、通话、蜂窝IP、分区/NV/USB角色/固件指令或AP IMU归属修改。

1. 先按原厂EREG0归还、停MM/MUX、drain接收者、detach MD、完整MD off/保护/隔离、
   双SCP reset、unmap及同owner release的顺序，完整归还第二世代。实际owner ref/CCF/rails
   均为0后，才启动第三世代，显式加载 `md_src_lock_en=1`，不热写只读参数。
2. 第三世代实际HS2通过，CCIF启动期正常完成**5300对源请求/归还**，source_error与
   fault_events均为0。这不是另一个探针反复请求，而是实际HS1/FS/RPC等CCIF发布路径。
3. 但新用户态启动门禁错误要求5秒内取得“两次完全相同且源空闲”的owner快照。启动期
   连续收发不断改变计数并短暂持有源请求，门禁报
   `balanced source-idle owner snapshot is unavailable`，停止在普通AT/MM启动之前。
   **managed模式的MM驻网、LTE和PM未验收，不能记为managed模式上线成功。**
4. 同一次控制器随即执行独立有序回退：第三世代detach后实际on/off均5300、pending=N；
   MD物理off、完整保护/隔离和双SCP reset均成立，再释放第三世代。ref/CCF/rails实际归零，
   没有额外off重试，没有卸载或重建owner。
5. 第四世代加载原source-disabled参数，HS2/AT/MM及NR/home/attached/recent正信号94通过。
   原候选失败和fallback成功分别保留，不把根unit的exit0误写为候选验收通过。

## 当前权威基线

| 项目 | 当前实测 |
| --- | --- |
| owner | 原voltage-sync实例，generation4/released3、stage6、ref2、ready/pinned |
| 资源 | 12路CCF/3路供电引用，fault_events0、last_error0 |
| 源时钟 | 第四世代on/off0、users0、pending=N、error0、awake=N，md_src_lock_en=0 |
| MM/MUX | 新MM172382、MUX172323，真实NRestarts均0，modem0 |
| PM | 新driver attempts/suspend/resume/noirq均0；kernel success17/fail0不变 |
| 网络 | NR/home/attached、有效recent信号，bearer空，默认路由仅WLAN |
| 收尾 | 主unit/audit timer终止，四sleep target masked，trace0、RTC空、PM_test none、八核/USB configured正常 |

第四世代的0请求/0 driver PM计数来自实际新实例初始化，不是软件清零；旧第二世代的
source1/1、driver PM17/noirq14和MM NRestarts1都仍有封存证据。旧世代LTE及睡眠成功不作为
第四世代重新验收；本轮第四世代只验证了NR恢复，尚未复验本世代LTE或睡眠。

当前只读入口：
`/var/lib/pecm30-creg-state-20261210/managed-fallback-tools-v1/pecm30-managed-source-fallback-state.py`
SHA256 `92300c8adc533ca96d33dc2a0712bf868d66e62df327a522528b5588ea8663d9`。
--execute加明确boot只观察，不发新源请求或复位；hardware()返回core/device/pm/reader。
其严格绑定实际错误日志/冷态/两次归还/第四世代结果及原进程。返回的历史core工具仍不懂
第四世代，后续控制器不能直接调用其旧online2 guard或使用旧modem7/旧PID。

## 本地修复：启动健康不等于瞬时空闲

`scripts/pecm30-managed-source-once.py` 新增独立 `verify_starting_owner`：

- managed启动仍要求正确世代/资源/ready/ref、已完成实际源收发、source_error0及未改变的
  fault历史，并额外读实际md_src_error/md_exceptions/IRQ fault。
- 启动门禁允许合法in-flight持有，不再要求计数在持续收发中不变；非原子sysfs字段不被
  当作同时取得的原子快照，不能由某次busy采样宣布挂死。
- 正式online验收和资源归还门禁不放宽，仍需要源空闲/请求归还/资源引用与冷态的独立证明。
- 真实4938/4937、pendingY、fault0的被拒快照直接回放：新启动健康检查通过，最终online
  空闲检查仍拒绝。真实硬件错误、错误世代/引用或无完成源请求仍被拒绝。

这份本地修复**没有上传覆盖实际执行版，也没有在第四世代上直接重试**。实际执行版SHA
`5f48e06a5daafd54aab0c0841e54d3c6a95ec24b4d6052cde7601b51914366e4` 保留在设备候选和
`out/pecm30-managed-source-v2-20261210/`；本地修复版SHA
`1348ea898c821eb8edd0b59b2de97a91274f98db3c65b9313ecc3b7c32a932dc`。
旧once、错误和5300对请求证据不可重放或改绿。下一轮必须明确新第四世代前驱、新目录/
callback、第五世代managed及必要的第六世代fallback，不能继续使用旧generation2/3门禁。

独立timer只是对主任务崩溃后不确定动作做只读取证、不重复写硬件的audit；正常失败的
source-disabled回退由主控制器有序执行。不能把这个audit写成任意半途状态都能自动恢复。
若MM原生EREG归还不能证明或put已发off但REQ仍在，控制器保留状态，不丢租约或盲发off。

## 持久证据与测试

- 私有 `artifacts/pecm30-md-recovery-20261210/device-managed-source-v2.tar.gz` SHA
  `a4bd11b327fa99596bb326d21869ad1635e558ee8ed7af44f809adbca24885f8`，含失败/真实5300对/
  冷态/两次释放/第四世代注册及原实际执行工具；不公开私有设备/SIM信息。
- 含最终health/units/policy与新只读入口的私有检查点
  `device-managed-source-v2-checkpoint.tar.gz` SHA
  `2aa474729e41cd2cde9a59871158567ef4a5d71c760854a5bf7fb10d2b07885f`。
- 21项专项包含逐项动作失败、正常受控切换、get/put故障边界、禁用fallback、真实归档及
  忙碌采样修复；104套件/599项Python回归通过，失败0，`git -C linux diff --check`通过。
- `full-regression-managed-source-v3.log` SHA
  `c44657ce407a29657719be96c0f85ad9128c3efc419368e80472910000631f3b`。

完整目标继续active。最低SoC态/待机耗电、managed模式原生驻网/PM、最新整套冷启动、完整
MD异常/自然失网与data-owner协调、弱覆盖/跨小区、SA/NSA、当前世代LTE/数据面仍未完成。
不把受控软件门禁失败的实机回退当作WDT/自然失网全部恢复已完成。
