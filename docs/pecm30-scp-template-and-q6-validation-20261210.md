# PECM30：配置 RAM 依赖修正、q6 实机消费与分级 PM

## 当前权威状态

- boot `0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f`，仍为 #303 内核；两次都是原有已验证镜像
  的精确序列号临时启动，没有刷分区。目标始终是 `PECM30TEST000001`。
- MD 模块 `5b154988`，SCP 模块 `a064a13f`，wrapper `dd87931a`，manifest `2cb1f812`。
  CB MM 插件、固件 TCM/DRAM 镜像、已安装服务均不变。
- systemd 自动 HS2/AT/MUX/MM/NR 和 ready 验收成功；MM PID2943、MUX PID2873，
  NRestarts0。两条真实 CCIF IRQ 已建立，normal 实际递增、exception0，MD/TTY/IRQ fault0。
- 标准 MM 接口 LTE-only/home/attached/有效信号 → 完整原 all-RAT/NR 实际往返通过，
  原模式恢复，恢复 timer 已停；无 bearer、无数据 netdev、默认路由仅 WLAN。
- q6 实际消费2帧、16字节payload，最后channel59；只读正常环证明 RX read=write=88。
  不把 build/metadata 或 IRQ ACK 本身当成消费证明。
- 往返后实际 AP runtime848，feature14 NOT_SUPPORT/data_len0；新有效 SCP 日志6468字节，
  无 length(0)/ret(-258)。这是 stock 未协商路径正确禁用，不是可选 SCP↔MD 后端已实现。
- RTC保护的 devices/platform/processors/core 四级调试均已通过；调试本身仍不是实际
  深睡、物理 CCIF 唤醒或电池功耗验收。
- 随后首次真正 `pm_test=none`、已选deep的在线MD短睡通过：时钟证明实际暂停
  13.503514155秒，RTC子IRQ2→3，alarm自然触发清空，同boot/原MM及MUX/八核/NR恢复。
  当时kernel success5/fail0、driver suspend/resume5/noirq4、异常和故障0。
- 后续30秒窗口在25.699381079秒由normal CCIF IRQ223/MT_SYSIRQ194提前唤醒，RTC
  子IRQ未变且alarm仍armed，已经独立证明物理MD唤醒；原系列仍严格停止、不算睡满。
  另一次独立60秒RTC请求实际暂停58.005769925秒、RTC子IRQ4→5，成功恢复原owner。
  当前kernel success7/fail0、driver suspend/resume7/noirq6、异常和故障0；恢复后正常
  MM新增TX56字节、物理RX10包/116字节，trace恢复0、RTC alarm空。不是待机耗电或
  长时/多轮系列验收，见[后续物理唤醒与RTC证据](pecm30-radio-physical-wake-20261210.md)。

## 第一轮确实失败，未冒称部署成功

q6-only 包是从已验收 async 基线严格差量构建，只改 MD 模块和 pins。原子交换保留完整
async 回退包，实际文件交换/失败回滚测试和有序交接测试均通过。停 MM/MUX、排空
SCP IRQ receiver、MD关电/isolation、SCP reset 后，只临时启动一次。

该 boot `b7a7dd4e-3242-46fa-8a20-82f684144234` 的 MD **从未正式加载或释放**：SCP
准备在 `scp_apply_ap_imu_policy()` 返回 EINVAL，wrapper 停止，故不能说 q6 解析器失败。
之后桌面依赖曾再次触发 startup job，但 once-per-boot 文件门禁始终拒绝，未重复硬件
初始化。首次 kernel/runtime/BROM/result 和 journal 均已归档，没有删除证据后再试。

## 已取证的另一个启动依赖

在无 MD/SCP/IRQ receiver/MUX owner、SCP reset-release bit0为0时只读捕获：

- TCM 和 DRAM stage 的 sensor pointer 都正确指向 `0x97f00000`。
- 该原始配置 RAM 已不满足既定 `0x37847857/type1/driver6/4/2` 格式，9012字节hash为
  `2828bc4bc37ddc57292bbccaa4f627b14e634dd8537b850c07c77cba6b98fa13`。
- 私有旧 RAM 也无合法格式。不能依赖 fastboot 后这些固定 RAM 总仍保留原配置，
  更不能把未单独定位的实际改写者直接归罪为内核或 LK 某一条代码。

修正不改固件指令、不恢复写原始配置 RAM、不碰 NV 或 AP SPI2 所有权，而是把本机
此前保存且已经实机使用过的板级数据作为显式、可验证的输入源：

| 资料 | SHA256 |
| --- | --- |
| 本机1MiB原始 capture | `87cfd6437f26449d114bdc9d3eb69b4f984ac9e971b8e20f6b9dc2a20d1526d3` |
| 取前0x2334字节原配置 | `bfa285e62558eaad1b8ed8a21870de1581b66583d090e02c5f09538f6f3183ed` |
| 仅禁用同一IMU组的私有副本 | `87dcde7027430263d2631fce79f576e517d84c4e379fe74045446b99ed2e8578` |

`build-pecm30-scp-sensor-template.py` 先核验完整原 capture 的尺寸/hash/schema，再生成
编译期板级数据，不嵌入其他人的文件。新 SCP 模块新增默认关闭的 `use_sensor_template`；
只有原有 `ap_owns_imu=1`、固定 serial/board、保留区与 AP IMU driver 检查通过才能使用。
私有副本仍仅把 offset4 的同一 IMU group type 从1改0，其余9008字节不变。仍逐 word
核验副本及原始 RAM 未被这次写入改变，两个原有指针读回成功后才置 ready。

新 wrapper 在原 `--ap-owned-imu` 路线显式传 `use_sensor_template=1`，必须读回
`sensor_template_used=Y` 才允许 MD 继续；不借此修改 IMU 引脚或让 SCP 接管传感器。
原 firmware image 和默认关闭策略都保留。新 boot 只读私有 RAM 的实际 hash 与表中
值完全一致，stage pointer为 `0x97f10000`，AP `st_lsm6dsx_spi` 仍绑定。

## 第二轮是修正后的一次有序恢复

模板包仅增加 SCP 模块、wrapper、pins 的严格差量及模板hash元数据；q6 MD模块、
插件、固件与服务不变。预检要求精确失败 boot、first-attempt failure 记录、MD从未
授权释放、所有 radio owner/PID0、实读 MD关电/复位/isolation 和 SCP保持reset。
只对这个状态原子准备，不用假 MM 注册状态套用在线升级器。

随后一次新 controller 从已经 off 的状态设置已验证的 SCP reset/RTC marker，并沿用
既有、逐寄存器测试过的单次 WDT fastboot commit；没有重放 BROM/MD 初始化。
修正后的新 boot 才重新由 systemd 完整自动启动，取得本页开头的实际验收证据。

完整 q6/async/模板回退链保存在设备各 `/var/lib/.../staging/.../previous-bundle/`。
两个交接、两个临时启动以及模式验证脚本均已消费，不可重放。升级准备的接受只表示
文件交换完成，不冒充运行成功；运行结果以新 boot 的 kernel/ready/runtime/MM 记录为准。

## 本地验证

- 178项 Python 回归 / 30 suites通过，含真实原子交换/失败回滚、临时交接寄存器写入
  顺序及每项失败门禁，全部无离线硬件接触。
- q6解析20个实际C场景，IRQ/worker/PM77个实际C场景；模板沿用原 ownership实际C
  回归并增加坏继承RAM/原始RAM不变/同一私有策略，合计27个checks。使用ASan/UBSan。
- 模板 wrapper 的真实 shell 分支覆盖 ready=Y/N/缺文件，拒绝在未证实模板使用时放行。
- SCP模块 ARM64 W=1 构建通过。首次误复制多模块 Makefile 的构建失败已保留，修正
  仅构建 scp-pwr2 后通过；首次回归调用不存在的独立sensor-event脚本也保留为失败日志，
  实际sensor-event的C检查由已通过的logger套件覆盖，最终总数只统计完整成功轮。

当前 SHA256：

| 项目 | SHA256 |
| --- | --- |
| MD模块 | `5b15498898e7e6d4ee95565159d219114491a8c603df3087f0cc1461336c40bc` |
| SCP模块 | `a064a13f179ed4c3acf63662ef4cdae2a3d88d69d117f82d68f3e66489ef7589` |
| wrapper | `dd87931a48de2bbf2450562ef6362dcf23f53a598f6c59f18d886a7e2260ea5e` |
| manifest | `2cb1f81239a7cd72bddb380f2338cc9403fdda0fe9ca06791f30b8ec8e5ed220` |

## PM 当前边界

新 helper 为 `/sys/power/state` 等使用单次无缓冲 write，失败及短写不重试，避免上次
缓冲关闭造成的重复请求。固定当前boot/manifest、原生owner与启动证据hash，要求已
实际处理q6、原AP-IMU策略/模板状态、无bearer/数据owner、RTC wake、无既有alarm、
自动睡眠仍masked。每级独立、不可重放；后级要求同boot同包的前级通过。

每次只选择明确的 pm_test 阶段，读回后才写 mem，并注册wakeup_count和90秒RTC回退；
恢复 none/清自己的alarm，核对回调增量、kernel success/fail、MM/MUX PID及原 BROM/
startup记录未变。返回SSH或单条“suspend entry”日志都不算通过。

已完成 devices/platform/processors/core：prepare/suspend/resume各4，noirq3，kernel
success4/fail0；八核、原owner/注册恢复，RTC及pm_test清理成功。这些只证明调试路径，
不据此宣称实际 deep 或待机功耗通过。
物理 CCIF/SPM wake 不能从 IRQCHIP_SKIP_SET_WAKE 下的 API 返回成功推断。

另新增只允许当前boot、四级结果/计数/原owner完全连续的单次15秒真实deep helper。
不改mem_sleep或自动睡眠mask，必须原已选deep且pm_test=none；只设置自己的RTC
alarm，并有wakeup_count及再次读回门禁。证明要求 CLOCK_BOOTTIME相对MONOTONIC
确实增加相应睡眠时间、唯一mt6397-rtc子IRQ增加、alarm自然触发后清空、MD/原native
owner及八核恢复，不能用共用PMIC IRQ或单纯等待15秒代替。这12项新保护回归通过。

实际一次结果为 `online-MD-deep-RTC-and-native-owners-verified`：

| 证据 | 实际值 |
| --- | --- |
| 请求 | 当前boot/manifest、debug none、已选deep、RTC当前秒数+15 |
| 写入前CLOCK_BOOTTIME / MONOTONIC | 829227975432 / 824227578587 ns |
| 返回后CLOCK_BOOTTIME / MONOTONIC | 843852468273 / 825348557273 ns |
| 本轮时钟差增量 | 13503514155 ns，即约13.5035秒 |
| 唯一RTC子IRQ | Linux IRQ151 / mt6397-rtc，2→3 |
| RTC alarm返回值 | 空，确已自然触发并关闭，不是事后清空伪造触发 |
| PM累计 | attempts/suspend/resume5，noirq4，refused0，kernel success5/fail0 |
| 运行状态 | 原MM2943/MUX2873、八核、NR/home/attached、recent signal38、无bearer |

15秒是设置RTC时相对当前整数秒的请求，不把它说成恰好睡满15.000秒。之前core调试
已经让BOOTTIME相对MONOTONIC增加约5秒，本次证明使用前后差的增量，不把旧debug
时间混为本轮实际睡眠。首次结果本身只证明RTC保护下在线MD的真实短睡/恢复，不单凭
它认定外部MD物理唤醒；后续独立证据见页首链接。当前helper和前四级结果均已消费，不能直接再运行，后续多轮
必须以最新成功周期的counter/owner为新连续基线，而非删除现有记录或跳过前级。

额外5秒普通运行采样为17个worker循环、10个IRQ和56字节native TX，属于真实后台
控制流量，不能把它写成“本次空闲0循环”或据此宣称电池功耗改善；此前async独立
空闲窗口的0循环证据仍保留在原记录。

恢复后又做一次只读等待：约14秒内正常MM后台发送新增56字节，物理AT RX新增10包/
115字节、CCIF IRQ新增10，fault/exception仍0。未额外发送命令或开裸AT口，证明深睡后
确实有新收发进展，不只是查询MM缓存的registered属性。

无短信、通话、蜂窝IP测试，无NV/分区/USB角色写入。自然失网、异常恢复/data-owner
协调、跨小区、SA/NSA及在线MD长待机耗电仍未完成；完整目标保持active。

证据长期保存在 `artifacts/pecm30-md-unowned-ims-20261210/` 和
`artifacts/pecm30-scp-template-20261210/`。失败boot的原始材料已完整拉回，成功boot的
独立模式、只读runtime/环/私有配置、PM及服务证据另存；含设备私有板数据与SIM记录，
不公开分发，不使用 `/tmp`。
