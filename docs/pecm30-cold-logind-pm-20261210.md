# 正式动态源冷启动后的标准 logind 与在线基带睡眠验收

后续在同实例接续RTC+300，实际暂停295.066498478秒且完整RTC唤醒通过，当前PM7/noirq6、
modem7；本页PM6当前状态入口不适用于PM7，保持原门禁不放宽。最新入口及五项目标审计见
[300秒窗口与剩余目标](pecm30-cold-long-rtc-20261210.md)。以下保留PM6验收事实。

## 当前结论

目标仍为 serial `PECM30TEST000001`，同 boot
`86fddef6-2174-497c-8e7f-bdc8b8f74797`、#303 内核及安装 bundle
`eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8`。
没有更换内核、owner/MD/SCP/MM 二进制，没有重置基带、重启手机或重启 MM/MUX。

在已通过正式 source1 新冷启动、LTE-only→自动 NR 的**同一新实例**上，现又完成：

1. 标准 logind 的 devices/platform/processors/core 四级调试检查。
2. RTC+30 与 RTC+120 两段真实 deep，实际暂停分别为
   **20.979449693 秒、115.288918544 秒**；RTC 子 IRQ 分别 **0→1、1→2**，alarm 均实际消费。
3. 每段均走真实 logind Suspend、MM 延迟 inhibitor、systemd user.slice freeze/suspend/return/thaw，
   新 modem 对象重建、原生网络口 EREG5 实际读回、正信号及 home/attached 恢复。
4. 实际传输动态源请求持续增长、归还平衡，MD/IRQ/TTY/PM/owner 故障均为0。

两个 RTC 时间是从设置 alarm 开始的窗口，包含 logind/MM 准备时间；不将实际暂停写成完整
30/120 秒。core 调试虽然观察到约5秒的 boottime/monotonic 差，仍严格记为 **debug，不是真实睡眠**。

本次新增6次 kernel success = **4次 debug + 2次真实睡眠**；不能称为6轮完整深睡。
旧5521dcea的 kernel22/RTC13.31秒仍是历史，未合并、挪用或清零任何旧证据。

## 当前权威检查点

| 项目 | 实际结果 |
| --- | --- |
| 软件身份 | 同86fd/#303、eb7d42e1；原 owner/MD/SCP/MM/n_gsm，六模块 inode 未变 |
| owner | generation1/released0、stage6/ref2、12路CCF/3路供电引用、ready/pinned、fault0 |
| 动态源 | md_src_lock_en1；PM结束13183/13183，最终检查点13457/13457，users0/pendingN/error0/awakeN |
| 原生进程 | MM2896/start4297、MUX2867/start4212，NRestarts均0；不是通过重启进程恢复 |
| modem对象 | 标准 logind 每轮正常移除/重建，0→1→2→3→4→5→6；当前modem6 |
| 网络 | 自动全RAT、NR/home/attached/recent正信号；bearer空、WLAN唯一路由 |
| driver PM | attempts/suspends/resumes6、refused0、noirq5，所有准备/挂起标志恢复 |
| kernel PM | success6/fail0，其他失败计数保持0 |
| 收尾 | 主unit inactive/exit0/MainPID0；六个独立cleanup timer均inactive；四sleep target仍masked |
| 调试环境 | 八核、deep选中、PM_test none、RTC空、at_rx_dump/debug0、USB configured/device、WLAN恢复 |

启动时的 kernel/registered/BROM 三份记录、模块 inode、进程 PID/starttime 均未修改。
源请求计数允许自然增加，但不接受减少、归零、未知世代或未归还的物理REQ。

## 当前唯一只读入口

```sh
sudo -n python /var/lib/pecm30-source-coldboot-20261210/logind-observe-v1/pecm30-cold-logind-state.py \
  --execute --expect-boot-id 86fddef6-2174-497c-8e7f-bdc8b8f74797
```

SHA256 `86ba2e59b0d88b9f19e759daaf77577d8060c9028733f238effa1c879ae13aca`。
`hardware()` 返回 `(core, device, pm, reader)`。reader 绑定原始冷启动证明、新软件身份和
**94份实际文件**的封存清单，逐级重放 PM counter、源状态、原生 EREG 日志、systemd
invocation、RTC 子IRQ和真实时钟差，再严格比对当前 PM6/noirq5、modem6及原生所有者。

清单SHA256：`76946de1b3be0d96fc10776e348a9c3788b720c4d1f9c989327883d533033609`。
原 `observe-v1/pecm30-source-cold-state.py` 只允许 PM0，现已实测按设计拒绝 PM6；没有改宽
旧reader、清零counter、修改原就绪记录或旧验收文件来强行通过。第一次并行读碰到共享锁的
拒绝记录也保留；待原checkpoint完成后独立只读复核，明确得到 PM0 门禁拒绝，而非借锁冲突冒充。

## 执行与保护

实际控制器 `scripts/pecm30-cold-logind-pm.py`，部署位置
`logind-tools-v1/pecm30-cold-logind-pm.py`，SHA256
`c91a3d11390922cf34bcd0f5aa9310b5645c56eb2fd01025348b87e7dca97b96`。
campaign已经消费，**禁止再次execute**；后续必须以当前PM6见证接续，不重放该链。

控制器复用已验证的单次sysfs写入、持久mask inode保护、私有runtime目标发布/归还、原生
EREG日志和实际systemd invocation核验。每段先布置独立cleanup timer，才选择PM阶段、
设置并读回RTC、临时覆盖sleep/suspend目标，最后只请求一次标准logind Suspend。
失败即停，不重发不明确请求、不执行后续阶段；若原睡眠仍live，只恢复mask，保留PM选择与RTC。
清理核对boot/serial/文件和模块身份，但不依赖MM必须健康，避免MM故障时无法恢复mask。
没有更改持久sleep目标，没有写USB角色或OTG升压，没有向MM拥有的TTY直接发AT。

## 功耗边界与原厂依据

- 两次真实睡眠及原生恢复已证明，但**最低SoC态、长时间待机、实际整机功耗仍未证明**。
- 仍有12路CCF/3路供电引用，cmdline仍含 `clk_ignore_unused`。引用保持不等于已证明
  硬件一直全速运行，也不等于已经达到最低功耗，不能只看计数下结论。
- 本次USB一直连接、电池Full/100%。fuel-gauge `current_now` 的快照不是整机输入功耗，
  不以充电状态下电池支路电流计算续航或宣称待机电流已达标。
- 本机OPPO原厂 `drivers/misc/mediatek/eccci/mt6853/md_sys1_platform.c` 的
  `ccci_modem_suspend/resume` 只记录并返回；`ccci_modem_syssuspend` 调用 HIF suspend，
  `hif/ccci_hif.c` 仅向DPMAIF转发。CCIF时钟关断在明确关停路径，不是凭空在每次睡眠
  清掉全部供电/时钟。后续优化应继续核对SPM/固件与真正消费者，不以盲目断电换取计数好看。

仍需推进：更长窗口与桌面日常策略、最低功耗/真实耗电、完整MD异常/WDT及自然失网恢复、
带data-owner协调、弱覆盖/跨小区、SA/NSA。stock未协商路径的零长度错误已不再出现，但
可选SCP↔MD后端和旧强制共享环物理不可见根因仍未因此完成。

**完整goal保持active**；不把本轮睡眠成功扩写为所有基带业务、功耗或异常恢复完成。

## 私有证据与回归

原始包含设备/SIM/网络标识，均模式600；长期资料在工作区及/var/lib，不放/tmp、不公开原日志。

| `artifacts/pecm30-md-recovery-20261210/` | SHA256 |
| --- | --- |
| `device-cold-logind-PM-v1.tar.gz` | `baa5fc94d25eb7e5b1274c47e3c5c5ae99cd7e2fb98fe4d04510e9fbe8e0f5d2` |
| `device-cold-logind-PM6-checkpoint-v1.tar.gz` | `ef146171327b52d84eac792f10c0d5c9cedd7ae46b0bc86433eb1e95d7cbad32` |
| `full-regression-cold-logind-v2.log` | `1395902381a5be58cb9f256b0938859ed098d22f522c2b42e809acc3d56d1bb8` |

最终checkpoint为 `/var/lib/pecm30-source-coldboot-20261210/checkpoint-logind-PM6-v1/` 的
health/units/policy三份JSON；包含上述源13457/13457、实际服务和原始功耗边界。

**112套件/689项Python回归通过，失败0**；包括新增19项控制器/真实档案用例、实际C与
ASan/UBSan检查。新增覆盖源计数自然增长/清零拒绝、各阶段精确delta、core不冒充真实睡眠、
RTC早醒/子IRQ/消费、实际EREG与invocation、外来PM/RTC所有权、live睡眠收尾保护、一次请求、
失败不重试/不执行后续，以及94份实机文件的完整回放。py_compile和linux diff --check通过。

本轮无短信、通话、蜂窝IP/PDP/APN测试；未刷分区、写NV、修改固件或AP IMU归属。
