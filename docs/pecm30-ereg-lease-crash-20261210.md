# PECM30：原生 EREG 运行时租约与 MM 崩溃恢复

## 结论与边界

2026-12-10，V12 已真实部署，并完成一次 **仅 ModemManager 的 SIGKILL、systemd 自动重启、
原生孤儿租约恢复、归还模式 0、重新设置并查询模式 5、重新注册**。没有手动 start/restart
MM，也没有重启 MD、SCP、资源 owner 或整机。恢复后当前包再次通过 LTE-only → 全 RAT
自动 NR、home/attached/有效信号往返，约 49.4 秒。

这证明进程崩溃这一条恢复链，不等于自然失网、MD 异常自动恢复、最新整套软件冷启动或
标准桌面睡眠已经完成。原厂未协商的 SCP↔MD CCISM 路径及既有 RTC 短睡结论没有变化。
本轮没有短信、拨号、蜂窝 IP、NV、分区、USB 角色、固件指令或内核修改。

## 当前实机

| 项目 | 实际状态 |
| --- | --- |
| 唯一目标 | serial `PECM30TEST000001`，WLAN SSH `alarm@192.0.2.159` |
| Boot / kernel | `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303 |
| 包 SHA256 | `6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97` |
| 插件 SHA256 | `99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b` |
| MM / MUX | `68345` / `21362`，实际 NRestarts 为 **1 / 0** |
| MD / owner / SCP | `fcba6745…` / `3aa131af…` / `725cbce8…`，均未更换或重载 |
| 资源 | 同 owner generation2/released1，stage6/refcnt2/ready/pinned，12 路 CCF、3 路供电，fault0 |
| 射频 / 路由 | 全 RAT 自动 NR、home/attached，bearer 空，默认路由仅 WLAN |
| PM | attempts/suspend/resume10、noirq8，kernel success10/fail0，本轮没有新增 PM |
| 安全终态 | 八核、USB configured、trace0、pm_test none、RTC alarm 空，四 sleep target 仍 masked |

PM 的 10 次仍是八次 debug、一次旧早醒、一次已验证的 13.857 秒 RTC 窗口，不能说成
十次真实长睡。source-clock 请求开/关仍为 0，不能声称实际 REQ/ACK 或最低功耗通过。

## 为什么需要跨进程租约

V11 只用 modem GObject 保存原模式 0 的归属。MM 崩溃后模式 5 留在 MD，新的 MM 无法证明
它有权把非零原值恢复成 0。此次也核对了本机 MM 1.24.2：默认 full suspend 回调仅 REMOVE，
并非必然先 DISABLE；resume 再扫描设备。不能假设旧对象正常 disable 一定会执行。

V12 在插件内部增加租约，不增加常驻守护进程：

1. 仍先实际查询 `REG_REPORT_MODE=5` 和 EREG advertised mask；本机仅 `0x3f`，只选 5，
   不试未声明的 9，且恢复 0 必须在能力列表中。
2. `/run/pecm30-ereg` 为 root/0700，`lease`、长期保留的 `lock` 为 root/0600。固定目录
   使用 nofollow/openat；拒绝符号链接、硬链接、FIFO、目录冒充、权限错误、NUL/非 ASCII、
   超长或非规范记录。检查锁和目录仍指向打开的 inode，不删除锁文件制造并发窗口。
3. 记录绑定 boot、固定 serial、owner/MD 的 sysfs inode 和 owner generation，以及 MM
   PID/starttime、原值 0、advertised 目标模式。inode 是同 boot 的模块对象标识，不假造
   内核不存在的 owner instance 参数；人工记录的 `voltage-sync-v1` 名称不作为内核身份。
4. 保持排他 flock；在任何 setter 之前，先完整写 pending、fsync、原子 rename、fsync
   目录。setter、查询或归还失败时，不把未经验证的状态标成成功。
5. 新进程只有在锁已释放，且旧 PID/starttime 不再是另一个存活进程时才接受孤儿记录。
   同进程旧对象已销毁、释放锁后的接管也有实际 C 测试。新查询必须是 0 或已记录目标；
   遇到未知外部模式、其他 boot/serial/模块对象/generation 时拒绝写入。
6. 先归还并实际查询 0，才删租约；再申请新租约、设置并实际查询 5。未验证归还会保留
   租约；目录同步失败可在已经证明模式 0 的前提下重试收尾，不重复下发 setter。

`/run` 只保证同 boot 的进程/对象恢复，整机启动会使用新 boot 身份；不是把旧模式永久写入
NVRAM。标准 logind/PowerDevil 睡眠路径仍要单独实测，不能从代码推演直接宣布完成。

## 实机顺序与观察器问题

1. 唯一新包为设备 `package-v12b`。先校验完整包和原 V11；仅停 MM，旧 `56394` 原生
   归还 0 后才替换插件及 bundle pin。新 `67488` 从 0 申请实际文件租约并设置/query5；
   验证 PID/starttime/资源 binding、真实锁描述符及锁被占用后接受更新，独立 rollback timer 停止。
2. 一次控制器向 `67488` 发送 SIGKILL。服务原有 `Restart=on-abort` 实际自动产生 `68345`，
   NRestarts0→1；MUX21362、启动/BROM 记录、MD/SCP/owner 实例均不变。
3. `68345` 原生日志依次证明 initial5 → orphan claimed → restored0 → initial0 → durable
   committed → lease requested → actual readback5，随后 NR/home/attached。
4. 首版控制器观察使用冻结 PM reader，该 reader 明确只接受 NRestarts0，因此拒绝**这次
   故意触发的 1**。控制器等到期限后以 `native radio owner is not stable` 终止；原失败和
   SIGKILL 标记原样保留。这是验收器契约不适用，不冒充硬件故障，也没有再次硬杀来凑成功。
5. 新的独立只读 witness 等原控制器 MainPID0/exit1，核对同一个失败、唯一 attempt、实际
   NRestarts1、PID68345 及完整原生顺序。直接读取真实 systemd 字段，不把 1 伪造成 0，
   也不放宽冻结 reader。通过后 TX 相对原始快照增加 11,298 字节；这是整个观察窗口的
   控制流量，不能当作精确恢复耗时或蜂窝业务数据。
6. 在同 `68345`、同租约和新包上，另一个全新一次性入口执行标准 MM LTE-only → 自动 NR
   往返。LTE/NR 均有新鲜正信号、home/attached，原模式恢复；mode restore timer 已停止。
   冻结 validator 的历史结果名称含 automatic-boot，但新 context 明确 `automatic_boot_retested=false`。

本轮 update、mode controller 均成功终止；首次 crash controller 是已解释且封存的 exit1，
不是仍在执行的任务。没有遗留运行控制器或等待执行的 timer。

## 源码、证据和测试

- 可长期重建的完整 C/H、编译脚本、ARM64 插件及校验清单：
  `artifacts/pecm30-md-recovery-20261210/ereg-lease-v12-source/`。
  其它 radio/bearer/SMS/voice 源码逐字节保持 V11；构建开启 Wall/Wextra/Werror。
- `test-pecm30-ereg-lease.py`：实际原生代码 **50 个异步策略场景 + 49 个文件/进程场景**，
  ASAN/UBSAN；真实 fork/SIGKILL 的 setter 前、readback 前、归还中窗口，另有写入/同步/
  rename/unlink 故障、非法文件、并发活 owner、同进程孤儿接管及身份变化拒绝。
- 新的完整回归包含包事务、精确 restart-count、冻结 mode/timer 包装及真实归档证据。
  `test-pecm30-ereg-lease-evidence.py` 直接把真实前后快照和日志交给实际验收函数，不依赖 mock
  宣称实机成功。
  最终 **95 套件 / 498 项 Python 测试通过**，另含上述实际 C 子场景；日志
  `full-regression-ereg-lease-v12-v3.log` SHA256 为
  `377d9cdac244fc8e774edaaf063cb6e667a4a16189f7c21aeda3875b2b53a910`。
- 私有设备归档 `device-ereg-lease-v12-checkpoint.tar.gz`，SHA256
  `b4e44aee5c102ca9cd8416d7c30fc69863aa53d2507a2d0a6327e4ca4fbbc8f8`，含原失败、独立
  witness、新 LTE/NR、完整包、实际 `/run` 租约及终态；含设备私有信息，不公开分享。
- 当前只读 accessor 是 `pecm30-ereg-lease-recovered-live.py`，SHA256
  `4da47b44683280bd928bf006cc90cbc0e414dab1f8ba9b57e63280c47b895cb0`。
  旧 reader 对 NRestarts1 拒绝是正确的旧约束，不能改它骗过。新 accessor 仅接受已封存的
  这一次恢复、当前 PID 及当前 PM10 基线，并报告真实计数。

## 剩余工作

先补睡眠恢复后真正的原生 EREG 查询及标准 MM/logind 桌面睡眠链，再设计新的 RTC 多轮/
长窗口验收。保持自动睡眠屏蔽，不复用已消费控制器。source-clock 实际握手、最低电源态/
耗电、自然失网、完整 MD 故障与 data-owner 协调、弱覆盖/跨小区和 SA/NSA 仍未闭环。
当前版数据面仍未验收；无人值守目标禁止蜂窝 IP、短信、通话，不增加这些业务测试。
