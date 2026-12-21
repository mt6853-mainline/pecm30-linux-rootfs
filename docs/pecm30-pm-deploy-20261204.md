# PECM30 电源安全修补版 #303 部署验证

## 结论

按用户“部署验证”的要求，已临时启动 #303，并在同一 boot ID 下完成
RTC、四级 pm_test、s2idle、直接 deep、logind deep 和恢复后 GPU 校验。
当前运行该版本，**没有刷 boot/recovery、固件或 GPT**，没有修改 USB role
或开启 OTG 升压。扬声器输出保持静音，未播放音频或采集环境录音。

这次验收的是[前三项续作](pecm30-pm-next123-20261203.md)的安全修补部署与
已有功能回归，**不是 CPU DVFS、深 idle、物理按键唤醒或自动睡眠已完成**。

证据目录：`artifacts/pecm30-pm-deploy-20261204/`。
机读汇总：该目录下 `verification.json`。

## 镜像、模块和部署范围

| 项目 | 内容 |
| --- | --- |
| 设备 serial | `PECM30TEST000001` |
| Kernel release | `7.3.0-pm123-20261204-00055-g3eb8974ab7f6-dirty` |
| 实际构建号 | `#303` |
| 本轮 boot ID | `5df380b5-4f39-4d06-8ec3-521a21a4ec09` |
| 镜像 | `artifacts/boot-rootfs-pm123-20261204.img` |
| 镜像大小 | 52,549,632 bytes |
| 镜像 SHA256 | `aef269c6ee7f4cbc3f87c717a85c3af1969b7431772bdb53c372db2c285ad050` |
| Image SHA256 | `00f556517c59c129da5b1e2c2f50fc80e3cf453ffd2e4ad77e0b05e8f7ac6d80` |

从真实 `linux/out/second` 基线复制到独立构建目录
`out/pecm30-pm-deploy-20261204`。配置差异仅为新 localversion 和默认关闭的
`MTK_MT6853_CPU_COUPLER=n`，没有沿用上一阶段 object 实验目录里的 opt-in。
构建以 `KBUILD_BUILD_VERSION=303` 显式编号，实际版本由 generated utsversion
和实机 uname 确认；复制来的 `.version` 仍为 302，不能拿它代替实际构建号。

完整 Image、modules 和板级 DTB 构建通过，无编译 warning/error。日志确认
CPU/CCI、cpufreq-dt 门禁、PMIC keys 和 TOPCKGEN 目标 object 重新编译。
部署前 128 项 Python 回归及 CPU/CCI、PMIC 等相关 C 模型再次通过。

新模块安装到独立的
`/usr/lib/modules/7.3.0-pm123-20261204-00055-g3eb8974ab7f6-dirty`，
保留旧 #302 模块目录；核验 rfcomm/CCI 模块 vermagic、文件属主和 depmod。
原 #302 Image/config/DTB/boot 镜像 hash 全部不变。

板级 DTB 与 early-firmware ramdisk 均与 #302 相同；没有加入 CPU 原生 match、
CPU 双轨 DT 耦合或 power-down idle 节点，也没有删除 `clk_ignore_unused`。

## 启动过程

先核验 #302 的板型、固定 serial 和旧 boot ID，安装匹配模块并 sync。
只调用一次已有验证依据的 TOPRGU SWRST，随后自动等到同 serial 的 Android
ADB，再请求进入 bootloader。该路径**不是正常 reboot/poweroff 验收**，也
没有将 watchdog 当作失败后的可靠救援手段。

确认 bootloader `is-userspace=no`、max-download-size 为 128 MiB 后，仅执行
一次 `fastboot -s PECM30TEST000001 boot`。Sending/Booting 均 OKAY。
启动后通过严格主机密钥校验的 WLAN SSH 核对新 release、#303、serial 和
boot ID。设备进入 graphical.target，systemd running、八核在线。

## 分级回归

测试由独立 transient unit 执行，逐项检查返回码、匹配的本轮日志和 boot ID。
任一步失败即停止，不自动重放不确定是否已执行的电源操作。

| 项目 | 实测结果 |
| --- | --- |
| 供电 preflight | GPU core/SRAM domain supply、IMU vio18、VCN33 约束通过 |
| RTC 自检，无睡眠 | RTC 子 IRQ 0→1 |
| pm_test devices/platform/processors/core | 四级均到达并正常返回 |
| freeze / s2idle | 请求 20 秒，实测 21 秒，RTC 子 IRQ 1→2 |
| 直接 mem / deep | 请求 30 秒，实测 31 秒，RTC 子 IRQ 2→3 |
| logind/systemd mem / deep | 请求 25 秒，实测 27 秒，RTC 子 IRQ 3→4 |
| 恢复后硬件渲染 | Mali-G57/Panfrost，12 帧、49,152 像素全部匹配 |

9 个用例全部通过，transient unit `Result=success / ExecMainStatus=0`，
外层 `STAGED_RESULT=0`。内核计数 **success=7 / fail=0**，其中包含四次
pm_test，真实睡眠为三次、其中 deep 两次；不是七次真实 deep。

本轮最长真实睡眠 31 秒。#302 的十分钟测试保留为历史，不能冒充 #303
的长稳验收。恢复后没有 panic/Oops/Call trace 或电压操作拒绝。

## 新代码生效范围与收尾状态

- 新增 `univpll_d2` 已实际注册，父源 `univpll`，报告频率 **1,248,000,000 Hz**。
  CCF 条目由 139 增至 140。没有因此写共享 PLL 或宣称时钟清理已完成。
- PMIC keys 为内置新驱动；本轮四级回归与真实睡眠均经过正常 suspend/resume
  路径。未在实机注入 IRQ enable 失败，异常分支的证明仍来自本地模型。
- CPU/CCI 错误保护代码已构建部署，但当前仍无 cpufreq policies，CCI 也未
  创建调频消费者。**没有将代码安装等同于实机 DVFS 或错误注入验收**。
- 收尾只读 CPU 频率约为 Little/Big/CCI = 1048/725/675 MHz；对应核心/SRAM
  为 706250/806250 µV 与 600000/750000 µV，未改变既有电压状态。
- 同一 boot ID，systemd running、零失败系统服务、CPU0..7 online、tainted=0。
  WLAN SSH 与结果下载成功，USB UDC configured，ACM 简单往返返回 0。
- alarm 为空、pm_test=none、pm_debug_messages=0，USB/RTC wake 恢复 enabled。
  五个 sleep/hibernate target 均恢复 masked，三路播放输出保持静音。

## 仍保留的限制

睡眠期间一次 SSH 抽样连接超时；恢复后无需重启或重置网卡即可访问并下载
完整结果。不能把睡眠期间暂时没有 SSH 当作内核挂死。

较长 ACM 诊断确实读到了完整测试结果，但其完成标记的 `echo` 首字符丢失，
runner 返回 124；没有把该次调用标为成功。随后独立短命令完成标记返回 0。
旧 #302 启动前和新 #303 运行后，主机均有 USB 重枚举及 -71/-110 记录，
**USB 长期稳定性仍未闭环**，也没有通过强切角色或盲调 PHY 掩盖它。

MCUPM/AP 所有权尚未证明；原生 CPU DVFS、power-down cpuidle、移除全局时钟
保留、物理按键唤醒、自动睡眠、拔线功耗和长稳仍待后续。正常重启与关机
也仍未验收。此镜像是临时启动，重启后不会自动再次进入该 Linux 内核。
