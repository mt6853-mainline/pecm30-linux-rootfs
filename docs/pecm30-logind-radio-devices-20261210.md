# 在线基带的标准 logind devices 调试与恢复后实际 EREG 查询

## 实机结论

在同一个 `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303、同 V12 插件和原硬件 owner 上，
通过标准 `org.freedesktop.login1.Manager.Suspend(false)` 完成一次 **pm_test=devices**。
实际覆盖用户态 PrepareForSleep、user.slice freeze/thaw、MM 默认 full remove/rescan，
以及恢复后新对象的原生 EREG 查询、孤儿租约接管、恢复 0、重新设置并实际读回 5。

**这不是新的真实 deep 睡眠。** devices 阶段在设备调试位置返回；本次 PM success10→11、
driver prepare/suspend/resume10→11、noirq8→8、kernel fail0。当前 11 次包括九次 debug、
一次旧早醒和一次既有 13.857 秒 RTC 真实睡眠，不能算成十一轮真实待机。

## 当前状态

- 唯一目标 serial `PECM30TEST000001`，SSH `alarm@192.0.2.159`，`sudo -n`。
- manifest `6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97`、
  plugin `99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b`，本轮未换包。
- MM PID68345 / NRestarts1、MUX PID21362 / NRestarts0 不变；**modem D-Bus 对象 0→1**。
- 原 MD/owner/SCP 未复位或重载，generation2/released1、stage6/refcnt2、12CCF/3rails、
  ready/pinned、fault0 不变；source-clock on/off 仍 0。
- 新对象重新注册 NR/home/attached；bearer 空、默认路由仅 WLAN。八核、USB configured。
- PM_test 已恢复 none、RTC alarm 空、trace0；四 sleep target 再次 masked，临时覆盖已移除，
  控制器 MainPID0、独立 cleanup timer inactive。没有新短信、通话或蜂窝 IP 测试。

## 如何保留自动睡眠屏蔽

本次没有删除、重命名或修改 `/etc/systemd/system/sleep.target` 和 `suspend.target` 的
`/dev/null` mask；前后检查其设备号、inode、owner 和 symlink 目标完全不变。

实机 `systemd-analyze unit-paths` 确认 `/run/systemd/system.control` 的查找优先级高于
`/etc/systemd/system`。仅在一个显式、RTC 保护的调试窗口，把本机 vendor 的两份原始
target 内容从 root 私有 `/run` 目录以同文件系统硬链接发布到上层运行时路径。实际校验
加载的 FragmentPath/LoadState 和 logind CanSuspend，再发一次明确请求。

发布前已启动独立 cleanup timer；controller 运行时持有 idle inhibitor。结束后只删除
inode/内容都属于自己的运行时覆盖，daemon-reload 后原 mask 自动重新生效。不删除、
覆盖外来 target/symlink，也不为测试永久开放桌面自动睡眠。若系统睡眠动作仍在运行，
cleanup 不把 devices 改成 none、不提前清掉 RTC，避免将迟到的调试请求变成真实 deep。

## MM 与租约的实际生命周期

1. MM 收到真实 `system is about to suspend`，清理旧 modem0，并记录
   `ready to sleep; dropping inhibitor`。
2. systemd-sleep 实际冻结 user.slice，执行 devices 调试，再返回并 thaw。
3. 同 MM68345 收到真实 `system is resuming`，重新扫描并创建 modem1，不是重新启动服务。
4. modem1 实际查询 `REG_REPORT_MODE=5`、advertised mask0x3f、当前 EREG5；接管同进程旧
   GObject 已释放锁的孤儿租约，实际恢复/query0，重新申请、设置/query5，然后重新注册。
5. 只读 witness 使用请求前保存的 journal cursor，要求新 EREG readback 出现在本次
   resuming **之后**，不是借用此前启动或 SIGKILL 的日志。整个观察窗口 native TX 增加
   12,236 字节；不是蜂窝业务流量，也不是精确恢复时延测量。

这补上了标准用户态调试恢复后的真实通知读回证据；真实 deep/长睡后的同一标准链仍需另测。

## 原控制器的验收器错误

内核及标准睡眠动作已经成功返回，但原控制器在读取
`systemctl show systemd-suspend.service -p InvocationID` 时得到空值，因而以
`systemd sleep invocation identity is absent` 终止。退出清理已经完成；原失败、唯一 request
标记和源码保留，未重做第二次睡眠。

这是 inactive service 的临时 InvocationID 属性被清空，不是睡眠失败。新独立只读 witness
等原控制器 MainPID0/exit1 后，从同一 cursor 之后的真实 child journal 提取
`_SYSTEMD_INVOCATION_ID=448a825062fd4ba3b312eb76950f83af`，要求同一 ID 下 freeze → suspend →
return → thaw，并有 PID1 对该 ID 的 `Finished System Suspend.`。再把真实前后快照交给
未改的 `pecm30-radio-pm-test.py::verify(..., 'devices')`，同时核对新 modem1、原 MM/MUX/
硬件 owner、实际原生查询及 mask inode。

- 原错误结果 SHA256：`ccec638f84ccdc8fedd2a2f2d83b3d2204b51bf45bbf92458ddc873537ca942e`。
- 原执行源码 SHA256：`7f7557265a3ed10f23157364b4d6bb503c7249cfffa70fa4c70c4cac2b99b920`。
- 本地 canonical controller 已改用 journal helper；设备原控制器仍冻结为实际执行的旧文件，
  不覆盖失败证据或更改 baseline 重放。

## 动态 modem 对象与只读入口

标准 full remove/rescan 会改变 D-Bus 对象编号；不能再把 `mmcli -m 0` 无响应当作基带失联，
也不能为了让旧诊断脚本可用而重启 MM。新的只读入口：

`/var/lib/pecm30-creg-state-20261210/logind-tools-v13/pecm30-logind-radio-live.py`

SHA256 `cacb68ef7e8711d26442faa9f6e962a456287199c1b88712e3055daa57ec5094`。
它先经固定 serial/boot/manifest/owner 检查，再从 `mmcli -L -J` 选择唯一 physdev 为
`/sys/devices/platform/pecm30-modem` 且 plugin 为 PECM30 的对象，要求 registered/home/attached、
无 bearer 和 WLAN-only 路由。`hardware()` 返回当前 core/device/pm/reader；snapshot 限定已封存
的 PM11、modem1 及原 owners。旧 PM10/Modem0 helper 的拒绝是正常的旧约束，不改弱。

## 保存与测试

- 实际原始控制器保存在 `artifacts/pecm30-md-recovery-20261210/logind-v13-original-controller.py`。
  `scripts/pecm30-logind-radio-test.py` 是本地 InvocationID 修正版；原执行记录未改。
- `test-pecm30-logind-radio.py` 覆盖真正 root user namespace 下的硬链接发布/清理、原 mask
  不变、外来 inode/symlink 拒绝、迟到 sleep 的 PM/RTC 保留、动态 modem、恢复后新查询、
  journal invocation 及默认无硬件入口。
- `test-pecm30-logind-radio-evidence.py` 直接重放真实归档，调用冻结 PM verify 和实际
  journal/native verifier，不用 mock 宣称设备成功。
- 完整 **97 套件 / 510 项 Python 测试通过**；日志 `full-regression-logind-v13-v1.log` SHA256
  `cdacfaafa8d718b440031d92b915ad141ff74dcb174f1eda2a8ba6e413e680c4`，既有实际 C 子场景也通过。
- 私有归档 `device-logind-radio-v13-checkpoint.tar.gz` SHA256：
  `fd9478a99d8818771edfdc870fa86b0cfd68916de71ef200a3542e61c30cbd9f`。包含原失败、独立 witness、
  原生 MM/内核/systemd 日志、运行时所有权、实际 lease、终态及工具；不要公开设备私有信息。

下一步用新的一次性入口接续 platform/processors/core，再做标准 logind 的 RTC 真实 deep；
继续保留独立保护与失败停止。长期功耗、实际 source-clock 握手、最低电源态、完整 MD 异常/
自然失网、data-owner 协调、弱覆盖/跨小区与 SA/NSA 仍未完成。不能复用已消费 controller，
不能裸 AT、裸 MD reset、改 NV/分区/USB 角色或扩大短信/通话/蜂窝 IP 测试。
