# PECM30 供电与睡眠：本地修正（2026-12-03）

本文保留用户授权实测之前的本地阶段事实。之后 #297/#299 的真机对照、
VRF12 清理失联定位和 RTC 自检见
[实机续测](pecm30-power-sleep-live-20261203.md)；下文“均未启动”是本地阶段状态。

## 范围与状态

本轮遵循“在本地继续”的要求：**没有连接、重启或刷写手机，没有执行
真实 RTC、pm_test、freeze 或 mem。** SSH/fastboot 相关回归使用本机
mock 命令；其结果不是设备实测。上一轮实际可用基线仍为 #295，见
[PHY 会话输入修正](pecm30-usb-phy-vbus-20261202.md)。

本轮内核 #297 及两版启动镜像已构建，均未启动。Android 64 GiB、
GPT、boot/recovery、boot0/boot1、mcupm_2 均未操作；原 rootfs 未重装。

## 1. PMIC RC 投票不再依赖旧 CFG

原 `mtk_consys_pmic_rc_vote()` 向 `OP_CFG_SET` 写零来表达硬件模式。
SET alias 的写零不改变状态，因此 LK/之前启动遗留的 CFG=1 会保留。
此外，原日志读取 `OP_EN_SET`，其零读值不能作为投票关闭的证据。

地址已与用户本地 OPPO 源码仓库 `reference/oppo-kernel-mt6853` 的
`0322de2fc` 核对：`include/linux/mfd/mt6359p/registers.h`。

| 电源 | OP_EN RW | OP_CFG RW | 本驱动负责的位 |
| --- | --- | --- | --- |
| VCN18 | `0x1c34` | `0x1c3a` | `0xf0` |
| VCN33_1 | `0x1be8` | `0x1bee` | `0xf0` |
| VCN33_2 | `0x1c0e` | `0x1c14` | `0x90` |

修正：

- OP_EN 保留逐位写 SET；CFG 改为对 RW 状态寄存器做 masked update，
  确实清除所负责位，保留其他使用者的位；SW_LP 清除也检查返回值。
- 日志读取 OP_EN RW 状态，不再读写入 alias。
- 每一步 regmap/XO_WCN 操作失败立即返回，主上电流程不再忽略失败。
- RC 设置前移到 A-die mini-cycle 之前；PMIC 未就绪或配置失败就停止，
  不再先依赖旧投票做一次 mini-cycle 后才补配置。

本地 C 模型实现 SET/CLR 与 RW 的不同语义。对旧真实函数注入
CFG=`0xffff`，已复现“目标位未清除”的断言失败；修正后以四组初值
验证清零、无关位保留、RW 读回及每个 I/O 故障点。
复现日志在 `pmic-stale-cfg-before.log`，不是手机寄存器采样。

这是确认的源码语义问题，**尚未证明它是此前黑屏/失联的实机原因**。
PMIC 多次写入不是原子事务：中途错误可能留下部分投票，但不会继续上电；
重试会重新建立负责位的确定状态，未声称所有硬件写入均能回滚。

## 2. 上电失败与资源所有权

`mtk-consys.c`：

- VCN18/VCN13/VCN33_1/VCN33_2 先明确设压并检查返回值，再顺序使能；
  任一步失败仅逆序释放本次成功使能的电源。
- MT6631 不启用、不关闭 VCN13；修正原 deinit 对未持有 VCN13 的释放。
- mini-cycle 设压或初始化失败不再继续宣告成功。
- XO_WCN、CCIF、可选 BTIF/APDMA 时钟失败立即停止；失败标签正确释放
  此前获得的时钟、供电和 TOPRGU 映射。

C 故障注入覆盖 MT6631/MT6635、可选时钟组合、设压/使能/时钟/固件失败，
检查引用计数回到进入前的值、没有重复 unmap，也不会释放别人的引用。
模拟通过不等于已验证真实上电时序或电气行为。

USB PHY 检查另扩展了 MTU3 0..4 个 PHY 的初始化/上电失败与回滚。
审查确认 `ssusb_phy_init()` 原本已经正确返回错误；没有修改
`mtu3_plat.c`，不将早期测试夹具的编译错误当成驱动缺陷。

## 3. 睡眠测试保护

设备脚本 `pecm30-wifi-resume-device.sh`：

- `flock` 排除并行测试；pm_test 进入前再次核对阶段，避免误走真实睡眠。
- 真实睡眠只接受 1..3600 秒，要求 pm_test=none，拒绝覆盖已有 RTC 闹钟。
- EXIT/INT/TERM/HUP 清理本次 pm_test、RTC/USB wakeup、pm_debug_messages、
  自己的 RTC 闹钟和日志子进程；清理完成、释放锁后才发布最终结果。
- 最终日志带 `RESULT: RUN EXIT <rc>`。清理失败不会仍发布成功退出码，
  主机也不再只看到 done 就继续下一阶段。
- 真实睡眠通过必须有本次匹配模式的 entry/exit、无中止、足够时长、
  RTC 子 IRQ 增加且闹钟清除；不能仅凭 rtcwake 返回或 SSH 存活判通过。
- RTC 隔离不再暗中改掉 WoWLAN；若原设置不是已禁用，则拒绝隔离，
  要求先明确处理。USB wakeup 的临时改动仍由清理恢复。
- preflight 保存完整 regulator/clock/genpd/deferred-device/cmdline，
  不再只保留几条电源。仍有 `regulator_ignore_unused` 时拒绝 POWER PASS。
  POWER PASS 也仅覆盖脚本明确检查的电源，不代表全板供电闭环。

主机脚本 `pecm30-sleep-selftest-run.sh`：

- 在上传/执行之前核对 `oppo,pecm30` 与固定 serial
  `PECM30TEST000001`，不再只按“某 IP 能 SSH”选择测试对象。
- SSH 参数放在目标地址之前，避免 `-o ConnectTimeout=3` 被当作远程命令。
- 默认 `SKIP_FREEZE=1`：供电/RTC 自检之后只跑分级 pm_test，不做真实
  freeze/mem。显式启用 freeze 时，也必须等全部 pm_test 通过之后。
- deep 仍需 `--final`，并检查设备成功退出及明确的本轮睡眠 PASS。
- 允许真实睡眠预期的离线窗口，等待时间随请求时长调整；不会在正常
  20/25 秒睡眠期间，仅凭三次 SSH 失败就判定设备丢失。

ACM preflight 默认改用已实测恢复通信的 #295 镜像，而非旧 trace2。
该基线带全局保电参数，所以新 POWER 检查拒绝通过是预期的；真正验证
去保电效果需显式选择对应候选。没有把未测试 #297 改成默认启动镜像。

## 4. 成对候选镜像

两版均为 multi-user 文本诊断、early USB/debug shell，保留
`clk_ignore_unused`，旧 watchdog 服务继续 mask。不包含桌面或自动睡眠操作。

| 文件（位于 `artifacts/`） | SHA256 |
| --- | --- |
| `boot-rootfs-power-control-20261203.img` | `e415d1fecdf2bb5c3900f3f362cc328bbe2e78098f0209fd98dd403290b8023c` |
| `boot-rootfs-power-no-regignore-20261203.img` | `c38c5aee70766810fb5ce81e22ed3cc8d554f5e02d464a41f223a81f3c0e9312` |

第一版保留 `regulator_ignore_unused`，第二版移除。验证了 kernel、config、
ramdisk、源 DTB 完全相同，成品 DTB 反编译只有 bootargs 差异；因此这对
镜像的单一变量是全局保电参数，不混入时钟清理或额外板级更改。

内核 #297 SHA256：
`5a5671f95bd05f26c8979b2cb29b8f6f1230d1a902c6f99a9faa33c7478eb9fc`。
原始 #295 Image/config/DTB 已保存在证据目录的 `baseline/`。
之前已实测的启动镜像保持原样。

## 5. 验证与后续边界

- Python 回归：睡眠 35、USB 32、rootfs 6，合计 **73 项通过**。
- CONNSYS PMIC/资源 C 故障注入、PHY/MTU3 C 模型检查通过。
- ARM64 Image/DTB 构建、Bash/Python 语法与 diff whitespace 检查通过。
- 两版镜像哈希与单变量差异核验通过；**均未进行实机启动或睡眠验收**。

证据：`artifacts/pecm30-power-sleep-local-20261203/`。

后续设备验证应先用控制版确认新上电流程没有回归，再只移除 regulator
保留参数，跨过 late-init 电源清理时间并采完整电源/时钟记录。
供电确认后再按 RTC 自检、devices/processors/core、显式 freeze/deep
逐级推进。`clk_ignore_unused`、CONNSYS 保持域、真实 RTC deep 唤醒和
功耗测量均未闭环，本轮不将它们标为成功。
