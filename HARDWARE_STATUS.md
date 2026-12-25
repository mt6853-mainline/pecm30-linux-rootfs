# PECM30 硬件适配状态

> 最后整理：**2026-12-25**。最新细节见 [四摄硬件 ISP](docs/pecm30-camera-dip-20261222.md)、 [通话 App](docs/pecm30-calls-app-20261214.md)、
> [相机计划](docs/pecm30-camera-plan-20261214.md)、
> [IMS 语音通话实测](docs/pecm30-ims-calltest-20261214.md)、[IMS 短信实测](docs/pecm30-ims-sms-live-20261214.md)、
> [开机自愈与自动注册](docs/pecm30-ims-boot-selfheal-autoregister-20261214.md)、
> [SIM 同卡热插拔](docs/pecm30-sim-hotplug-20261214.md)。
> 下面先给出当前状态速览；其后的逐条更新按时间倒序；文末专项表已按 2026-12-21 复核校正。

## 当前状态速览（2026-12-25 更新）

| 子系统 | 当前状态 |
|---|---|
| 系统 / 桌面 | 主线 Linux `7.3.0-00105-g4fa2a618fe7d-dirty #315`（`pecm30-v7.3`，APUSYS + M4U1 测试 DTB，VDEC 禁用）+ Arch Linux ARM + Plasma Mobile；WLAN SSH 在线，USB 已枚举，未复核 ACM 通信；仅 `fastboot boot` 临时启动，未刷分区；保留 #311–#314 回退 |
| 显示 / 触摸 / GPU | BOE 1080×2400@90、原生 DRM/KMS、Plasma Wayland；Panfrost 390–730 MHz 四档实频已测。横屏下拉约 33 → 38–39 帧/秒；触摸基本操作可用，十指/休眠稳定性未验 |
| 音频 | 扬声器、听筒、主麦、耳机输出/插入检测、耳机麦均用户实测可用；通话音频由 IMS speech 后端（48 kHz PCM）驱动 |
| 无线 | Wi-Fi STA 连网可用；蓝牙 A2DP 可用；Wi-Fi AP/P2P、HFP 耳麦、Wi-Fi 睡眠唤醒未完善 |
| 传感器 / SCP | 加速度计/陀螺仪已实测；MMC5603 磁力计驱动已加载可读（Z 硬磁/软铁校准待做）；SCP/CCCI 已实测 |
| 电源 / 充电 / 睡眠 | USB-PD 9V/2A、电量计、SOC、RTC、按键、闪光灯、振动已实测；s2idle/deep/RTC 唤醒部分通过，**自动睡眠仍 masked，当前无 CPU cpufreq policies / cpuidle** |
| 蜂窝 / IMS | **当前 #315 的 pecm30-radio-start 服务失败**（#310 曾因根目录属主检查失败；本轮未复测 IMS）。此前已验证：5G NR/LTE 驻网；开机自动 IMS 注册（含语音意向回收）；LTE/NR IMS 短信双向；VoLTE/VoNR 通话（去电/来电/接听/挂断/号码/状态）均已实测；同卡 SIM 拔插后同启动内 IMS 自动恢复已实测（双卡同时拔插时槽1 同样恢复）；**换卡未验证，普通蜂窝数据上网未验收；第二 SIM 槽基带未枚举（见下）** |
| 通话 App | `gnome-calls 51.1` 已安装并修复启动崩溃；来电/去电/接听/挂断、来电号码显示均实测通过 |
| 相机 | **四摄 ISP5 P1 → DIP P2 → NV12 DMA-BUF → libcamera → Plasma Camera → 硬件 JPEG 已实测**。RRZO YV12 预览约 30 fps；IMGO 拍照：OV16A10 主摄 4608×3456、IMX355 前摄 3264×2448、GC02M1B 单色和 GC02K0 彩色各 1600×1200。四路各 16/16 帧 still，此前 UI 24/24 张硬件 JPEG，保留软件回退。预览和全幅拍照均有硬件亮度 LSC、AE、彩色 AWB，主摄连续/单次/点按对焦；支持单帧高光保护和暗部补偿，P2 按增益分档降噪和锐化，三颗彩色镜头按白平衡增益插值选择各自的色彩矩阵。四摄 4:3 预览与成片视场已对齐；已修复主摄和前摄成片偏暗，主摄拍照切流仍有约 272 ms 取景停顿。 |
| 视频与视觉处理 | #311：主摄命令行硬编无声 MP4 已实拍 1080p30，本机受限 H.264 硬解结果与 FFmpeg 一致。未接入 Plasma 录像或通用播放器。视觉 VPU：#315 前后摄新采集 IMGO → `0552` 降采样 → 用户态回读已实测，两核分别计算的三帧结果逐字节一致。已逐核验证主、前摄各 18 帧，分两次九帧异步处理；前批运行时可预装后九帧，逐帧与分批回读一致。非实时、非双核并行，`0211` 加载仍超时。 |
| 未完成（无可用实现） | GNSS、相机高级能力（独立 3A IPA、多光源色卡标定、逐通道色彩阴影校正、Plasma 硬件录像与逐镜头噪声模型标定）、指纹、普通蜂窝数据上网、**第二 SIM 槽（DSDS，基带 slot2 判 absent）**、多方通话/呼叫等待/呼叫转移/紧急呼叫、蓝牙 HFP 耳麦、CPU 调频/cpuidle、自动睡眠仍 masked |
| 未验证 / 未验收 | 通话保持/恢复与连续通话稳定性、SIM 换卡/热插拔期间通话或短信/多次拔插稳定性、双卡同时插拔后跨槽切换（槽2 未枚举）、主摄长时录像和运动场景、四摄 P2 长稳、主摄手指点按及转屏定位、真实近远景跟焦、新版镜头 DTB 冷启动、多场景画质与真人肤色、四摄手持运动画质与方向、GPU 长稳与下拉手感、触摸屏细节、磁力计校准、蜂窝移动性/长待机、Wi-Fi AP/P2P、物理按键唤醒/久睡、基础外设等 |

---

## 最近更新记录（按时间倒序）

**2026-12-24 至 25 视频编解码及视觉处理器：开发中。**

- **实机**：#310 临时适配独立 VENC 节点，V4L2 基础合规检查 48/48。640×480、1280×720、1920×1080 各 64 帧滚动色条，解码序列与颜色正常；1080p 另测 16 帧运动图案，全部可解码。固定 QP 26，全 IDR，无 RC 固件；不代表应用已能录像。
- **#311 实机**：VDEC 218.4 MHz 上下电、DMA 取码及 H.264 SPS / PPS / IDR 切片头解析通过。4 份 480p–1080p 色条、12 个头共 324 个字段与 FFmpeg 一致。修复共享 LARB7 忙导致的丢帧，三轮并发共 144 帧 1080p H.264、96 张 JPEG 均通过。
- **#311 VDEC**：V4L2 硬解本机 VENC 单参考 IDR/P，CPU 将 MM21 解块为 NV12。640×480、1280×720、1920×1080 共 13 组 328 帧（含 229 帧 P），最大访问单元 2,244,051 字节，每组输出摘要与 FFmpeg 相同。改用可缓存 CMA 并保留全部保护区检查，1080p 运动图案 GOP 8 从 11.49 提至 83.86 fps（不含显示）。VENC、VDEC 基础合规各 48/48。已验证停流重开、排空、失去参考后拒绝 P 帧和 IDR 恢复。仅限可信输入和特权用户，实验模块已卸载，常规 DTB 仍禁用 VDEC。
- **#311 VENC**：V4L2 支持 GOP 1–30（默认 1）、I/P 分别设置 QP 18–38（默认 26）和强制关键帧。GOP 30 三档各 64 帧、1080p 运动图案 GOP 1/8/30 各 16 帧均可严格解码，基础合规 48/48。已测双句柄隔离、动态 QP、强制 IDR 和停流重开。
- **主摄实录**：#311 开发工具用 OV16A10 → ISP5/DIP → libcamera → VENC 录制 1920×1080 无声 H.264 MP4。两次各 300 帧，均为 30.012 fps，最大帧间隔 33.487 ms，RRZO/AFO 均未跳帧。两段解码后的 NV12 整流摘要分别与 FFmpeg 一致。另一次中断录制的 47 帧文件可正常解码。未替换系统相机或库。
- **自动选档**：1080p 两队列启流且共享时钟空闲、VCORE 为 725 mV 时由 VENC 切换 249.6 → 364 MHz，停流回落；低分辨率、JPEG 已占用、旧 DT 缺资源时保持 249.6 MHz。JPEG 跨停流时延后恢复。#311 通过临时时钟别名验证，未改电压或 PLL。
- **串联与并发**：1080p GOP 30 滚动色条 VENC → VDEC，默认 249.6 MHz 约 26.7 fps，临时使用原厂 364 MHz 档并行 JPEG 时 36.19–36.92 fps。两档各三轮合计 384 帧视频、384 张 JPEG 全部匹配参考。高细节 8 帧样本串联仅 19.36 fps。已恢复默认频率，未改电压。
- **视觉 VPU**：原机版本 `0x21004000`（build `24101122`），不是早期 C.05。双核 reset/main/启动 IRAM、6 对预加载程序/IRAM、34 个普通算法共 52 区域的起点、长度、SHA-256 与原机分区重建结果一致。原机保留区保持只读，#315 启动使用私有副本。
- **VPU 地址实测**：#311 独立 ARM_V7S 软件页表由模拟地址换成真实物理页。12 个固定和 17 个候选动态窗口共 9,074 页，其中 6,466 页对应原机固件保留区，2,608 页为新分配的高地址零页。三轮全量映射、中途撤销、空洞及其他 3 个 4 GiB 地址段的别名检查通过。该轮未给 M4U1 写页表基址，不代表硬件 DMA 已工作。
- **VPU 供电实测**：原厂 `vvpu_6315` 对应 SPMI 3 的 `vbuck3`（Linux 名 `vproc_md`）。在 #311 上域保持关闭且隔离，专用 VVPU 775→750→775 mV 一次往返，设置与 PMIC 状态读数一致；VCORE/VSRAM 保持 725/750 mV。原始 VVPU 高于 750 mV 而 VSRAM 仅 750 mV，不能按原厂运行条件直接唤醒。
- **#312 实机**：APUSYS 连接域绑定后保持关闭，4 次独立启停均回到 off-0，拒绝 0。M4U1 bank 0 临时探针先用 4 页，再以 29 个 CODE 窗口、9,074 个独立零页装入 ARM_V7S 页表。TTBR、保护页地址回读、L1/L2 范围失效完成及撤销均通过，SPI 395 故障计数 0。未映射原机固件，未触发设备 DMA。
- **#313 实机**：`19010000.iommu` 已绑定树内 `mtk-iommu`，仅测试 DTB 启用。无 VPU 主设备，三轮运行时唤醒和自动挂起通过；DSP/IPU_IF 引用回零、专用 VVPU 恢复 775 mV、隔离恢复 0x21。
- **#314 实机**：CODE、DATA、VLM 三个测试客户端均为 34 位 DMA 域。单独与并发持有、64 KiB 一致性分配、跨界拒绝均通过。#314 和 #315 分别用 29 个窗口、9,074 个私有零页完成两轮跨断电 TTBR 与保护页读回、软件反查及撤销。
- **#315 实机**：两核逐一通过供断电、停核参数、复位和 REVISER 地址高位配置。每核用 5,410 个私有页启动原机固件三次，6/6 收到 DSP_RDY；其中四次追加 `SET_DEBUG`，4/4 收到 DBG_RDY 和 XOS 解锁通知，均确认工作区写回。临时模块已卸载，三个域回到 off-0，拒绝与 M4U1 故障中断计数为 0，原机保留区 52 项摘要未变。
- **#315 加载实测**：原机 RAM 合并头曾不符，已拒绝使用。三个分区的有效镜像摘要均匹配；显式私有重建包不依赖 LK 预装。两核分别通过停核映射、DSP_RDY、DBG_RDY、FTRACE_RDY 及断电回收。`0211` 在核 0 四次 `DO_LOADER` 超时采样 PC 均在固件 DMA `waitDone+0x27`，未收到 ALG_RDY。第三、四次按原厂打开全部三路本地时钟，超时后 kernel-lib 目标 11 页仍全零。已正常重启并临时恢复 #315。
- **#315 片内观测实测**：双核逐一完成 SRAM 通路开关、MNoC 510 周期超时监测及片内目标对照，共 12 次。6 次运行均到 FTRACE_RDY，片内引导代码匹配，加载前 iDMA 软件计数与描述符均为零。监测寄存器已还原，三域关断，无新增故障。
- **#315 等待点实测**：第四次加载时，核 0 的 iDMA 描述符区由全零变为 14 个非零字，两个片内目标已变化但都不匹配 ELF，外部代码仍全零。已开启请求/响应超时监测，未见总线报错。软件计数 0 不能证明丢中断。
- **#315 离线分析**：四份原机预加载程序确认 iDMA 描述符 7 个字段和 11 个寄存器。解析 ELF 头前和后续双描述符批次均调用 `waitDone`。`waitDone+0x27` 位于三条 WER 后、读取软件计数之前，不在已识别的状态轮询回边上。写入目标很可能是 CONTROL，不能据此确定阻塞指令或批次。是否经 DMEM1 中转仍是假设。
- **#315 DMA 基线实测**：两组共 8 次停核映射及启动对照，两核到 FTRACE_RDY 时 DMA 接口指针匹配、段表前 72 字节及描述符索引为零。分字段复测均为 `dmaAlignment_138=1`，其余八项全零。未再次加载算法。已回收临时模块与私有包，三域关断，M4U1 挂起。
- **#315 启动备份实测**：两核停核时备份全零，启动到 FTRACE_RDY 后均匹配 `.data` 的 2,892 个不变字节，另 4 字节启动标志由 1 变 0。已证实启动复制，不代表算法加载成功。该组未发加载命令；已清理临时包和模块，三域关断，M4U1 挂起。
- **#315 视觉算法加载（2026-12-25）**：原机 `0231` 避开 DMEM0 起始 16 KiB。首次核 0 已回 ALG_RDY，片内指令短读比对未通过。改为对齐读取完整指令段后，核 0、核 1 各两次独立加载均通过：外部代码 43,488 字节、片内指令 660 字节、DMEM1 前 1,408 字节均匹配。末轮两核复制表各 4 项，与 ELF 源、目标和长度逐项一致。已撤销映射，三域关断，M4U1 挂起，无故障 IRQ，未重启。`0231` 仅验证加载。
- **#315 视觉计算实测（2026-12-25）**：两核分别执行原机 `0552`（DownSample4），合成 1024×768 RAW → 256×192 三平面输出。关闭会触发 TRAX 断言的 DEBUG 日志位，按原厂调用方校验参数回写。两核均收到 `ALG_DONE`、返回 0；四档 Y 均值 109/173/225/247，两个增益均为 1024。每核撤销 5,987 页，输入和保护区完整。已清理临时模块和私有文件；三域 off-0，M4U1 挂起、故障 IRQ 为 0。
- **#315 三帧复用实测**：两核分别用合成条带和前后摄 IMGO 存档跑 A→B→A，共 12 帧。每组只上电、映射、加载各一次；首尾输出摘要相同，中间帧不同。两核均通过后摄 798 对、前摄 528 对分区亮暗顺序检查。此轮仅回放存档。
- **#315 新采集与回读实测**：ISP5 依次采集主摄和前摄，停流后用同一对裁剪图逐核做后→前→后降采样。每核 442,368 字节输出，跨核完全相同，亮暗顺序 730/730、762/762 正确。此前核 0 用同一模块接收两批封存的 `memfd` 输入（合成、重新实拍），无须重编，该版组间仍须重新加载模块。六类非法输入均在上电前拒绝。临时图像和模块已清理，三域关断，M4U1 挂起，故障 IRQ 为 0。
- **#315 同模块多批次实测（2026-12-25）**：两核分别跑基线版和优化版，每轮仅装入一次任务模块，双槽同步队列依次处理合成→实拍→合成，每批 3 帧，4 轮共 36 帧。每轮首尾批逐字节相同，中间批不同；关闭时各取消 1 批，未触发上电。合成批平均 498.5 → 420.5 ms，实拍批 422.4 → 434.0 ms，未证实实拍提速。该版批间仍重新映射、上电、加载和回收。三域关断，M4U1 挂起，故障 IRQ 为 0。
- **#315 同次上电处理两批（2026-12-25）**：两核分别用相同输入对照分批与合批。合成和实拍各 3 帧，共用一次映射、上电和 `0552` 加载。每核合批图像 884,736 字节与本核分批结果逐字节一致。出队到拷回，核 0 为 860.118 → 590.299 ms，核 1 为 862.031 → 576.324 ms，平均少 32.26%，不含采集和排队。关闭时各取消 1 批，无额外上电。三域关断，M4U1 挂起，故障 IRQ 为 0。
- **#315 M4U1 查空优化（2026-12-25）**：保留建图前、撤销后各 1,048,576 页检查，只把只读查空拆为四段。逐核同输入反序对照，两次查空合计平均 135.349 → 37.595 ms。去掉对照逻辑后，核 0、1 六帧合批分别 461.272、468.841 ms，图像与分批逐字节一致。核 1 首次复测因 USB 重新枚举在计算前取消，重新核验后通过。三域关断、M4U1 挂起，故障 IRQ 为 0。不是双 VPU 并行或实时预览。
- **#315 逐帧 RAW 校验（2026-12-25）**：每帧前后均完整比对 384 页输入，由调用线程和三个工作项分段只读检查。两核同输入反序对照，逐帧准备和中断后检查合计平均 37.651 → 19.306 ms，六帧整批 457.540 → 329.306 ms。去掉对照计时后另测核 0、1 分别 283.951、331.312 ms，输出与分批逐字节相同，三域关断、M4U1 挂起，故障 IRQ 为 0。未接入相机实时预览。
- **#315 连续九帧（2026-12-25）**：主、前摄各取 9 张不同 RAW，三槽队列一次合批；两核分别重新采集，共 36 张实拍输入，含对照与条带累计执行 138 帧。九帧出队至回读平均 450.481 ms，比分三次执行减少 37.31%，图像逐字节相同。实拍亮暗顺序 25,528/25,528。采集、入队和用户态验证不计时；不是实时预览。
- **#315 输入复核与用户态提速（2026-12-25）**：两核逐一做主、前摄同图对照，三组复核平均 77.394 → 25.877 ms，九帧出队至拷回 449.663 → 384.860 ms。原生 RAW10 统计与 Python 的 864 个块和全部相同。核 1 原生客户端配合并行复核，含准备、提交、读取和校验平均 714.539 ms/九帧，不含采集与调试等待。两轮共 72 张独立实拍输入，含条带及对照累计执行 276 帧次，合并与分批输出一致。三域关断、M4U1 故障 IRQ 为 0。
- **#315 异步队列与预装（2026-12-25）**：两核分别实测主、前摄，36 张新输入、138 帧次，合批与分批逐字节一致。当前批处理时，下一批的三组封存输入可提前写入，4 次共 12 组均在当前结果就绪前完成；读走结果并重新放行后才启动下一批。九帧复用已封存输入，含入队、计算、回读和校验，首批平均 619.996 ms，已预装的同图重复批 510.885 ms；不含采集、首次封存、主机等待或电源检查。不是新帧持续吞吐。两轮均验收关断，M4U1 故障 IRQ 为 0。
- **#315 异图预装与回读复核（2026-12-25）**：两核分别新采主、前摄各 18 帧。每路前九帧运行时预装后九帧，四次均成功；18 份输出各不相同，且逐字节匹配对应三帧基准。两轮完整实测共 72 张输入、174 帧次，亮暗顺序 53,648/53,648。九帧结果校验平均 24.939 ms；已封存输入的整批平均 472.930 ms，加首次封存按分段合计约 579.787 ms，不含采集和调试等待。核 1 首轮遇 USB 重新枚举中止，重新核验后全程复测通过；不计中断轮。三域关断，M4U1 故障 IRQ 为 0。
- **未验证**：新 DTB 的 VENC 直接选档、`0211` 超时所在传输及 iDMA 内部状态、`0231` 全量片内数据与实际传输顺序、`0552` 色彩与逐像素准确性、VPU 运行中关闭、采集与计算重叠、长时间流式处理、其他算法兼容性、视觉 VPU 高物理地址取指、VLM 读写、双核并行与 M4U1 故障恢复、长录与运动场景、接近 4 MiB 上限的有效码流、持续混合负载、跨休眠恢复、#311 Plasma Camera 拍照回归。
- **未完成**：Plasma 硬件录像、音轨、连续码率控制与多电压档协调，VDEC 通用 H.264、IOMMU 隔离与播放器接入，视觉 VPU 的 `0211` 超时修复、正式驱动、通用多客户端调度、DMA-BUF 直连与相机实时接入。详见[视频链路记录](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：#310 主摄 1080p30 录像输入候选已实测，尚未安装。**

- **已验证**：ISP5 + DIP + libcamera 0022，主摄 1920×1080 NV12 无文件写入时连续 900 帧，平均 30.012 fps，四摄原 4:3 预览回归正常。VENC 核心 249.6 MHz，上电读取和关电 4/4 次通过。
- **后续**：#311 已打通主摄命令行无声 MP4，见上。**未验证**：录像裁切下的点按对焦与长时温升。[视频链路说明](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：#310 主摄点按对焦浅峰误判已修复并部署。**

- libcamera 0021 仅在选区存在双侧下降的强信号浅峰时，增加 ±16 DAC 实测和双帧复核；未全局降低 1.25 门限。三处测试选区合焦由 6/12 提升至 12/12，左侧对照均为 12/12。欠曝和低纹理小窗仍能如实失败。
- 安装后原左右换窗 6/6，Plasma Camera 主摄点按 6/6 合焦，含两次实际浅峰复核。四摄全幅硬件 JPEG 共 12/12 通过。[选区、清晰度和复测方法](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：单侧证据不足或低纹理时仍可能无法合焦，尚无屈光度标定。
- **未验证**：真实近远目标切换、移动主体、弱光实景成功率和长期稳定性。

**2026-12-23 相机：#310 两颗彩色后摄近灰匹配已优化并部署。**

- 主摄 P1 红蓝黑电平从 65.5 校正至 64；libcamera 0020 读取 P1 的值同步 DIP 静帧和测光，并对持续的小幅白平衡偏差做微调。前摄和单色调色不变。
- 同场主摄与 GC02K0 切换，近灰分区平均色度距离 1.82 → 1.43，暗部近灰 4.03 → 1.40，彩色区 7.96 → 7.09。四摄预览约 30 fps，全幅硬件 JPEG 8/8，主摄成片相对预览 Cr 差绝对值 ≤0.24 级。[方法、代价和配套版本](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：多光源色卡拟合、逐通道阴影校正。当时左右点按两版均左侧 3/3、右侧 0/3，浅峰误判已在 0021 修复，见上文。
- **未验证**：遮光暗场、室外及混合光、跨设备温漂、长稳与冷启动。

**2026-12-23 相机：#310 主摄全幅拍照偏红修正已部署。**

- OV16A10 静帧红蓝黑电平与预览对齐，DIP 硬件校正，libcamera 0019 同步测光。两次主摄实拍 JPEG 相对预览的 Cr 均值差从 +2.26、+2.25 降到 −0.30、−0.12；亮度仍低约 0.7–0.9 级。
- 同一场景七组曝光的分区色度距离均缩小，四摄预览约 30 fps，Plasma Camera 全幅硬件 JPEG 8/8。[原理、对照和回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：多光源色卡拟合、逐通道阴影校正。近灰匹配已在 0020 优化。
- **未验证**：室外、混合光、人像、长期温漂及冷启动。

**2026-12-23 相机：#310 三颗彩色镜头的自适应色彩矩阵已部署。**

- libcamera 0018 按白平衡增益插值，DIP P2 按帧应用，GC02K0 不再固定用单位阵。单色 GC02M1B 不变。18/18 组固定增益的预览、拍照矩阵相同；四摄预览约 30 fps，Plasma Camera 全幅硬件 JPEG 8/8。
- 同场主摄与后置彩色副摄的平均 Cr/Cb 距离：彩色区 9.71 → 7.94，近灰区 1.83 → 2.13。前后摄合成暖色块差异缩小，不能替代真人测试。[对照、接口和回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：多光源色卡拟合。主摄成片 Cr 偏高已在 0019 修正，近灰一致性已在 0020 优化。
- **未验证**：前后摄同场色卡、真人肤色、混合光、长稳及冷启动。

**2026-12-23 相机：#310 四摄单帧高光保护与暗部补偿已部署。**

- libcamera 0017 对小面积高光增加测光限制，DIP 逐帧选择硬件曲线补偿暗部。前摄实景交叉测试，纯白像素占比均值 0.71% → 0.52%，暗部 P20 由 36 降至 34。不是多帧 HDR。
- 修复前摄切到全幅后成片变暗：安装版两张实拍比预览暗 1.2、1.3 级。四摄各 180 帧约 30 fps，Plasma Camera 硬件 JPEG 8/8 张通过。[测光、实测和回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：局部色调映射标定、逐通道剪切保护及多曝光 HDR。
- **未验证**：后摄强逆光、人像、暗部噪声及明暗切换长稳。

**2026-12-23 相机：#310 四摄中高增益硬件降噪已部署。**

- 只更新 DIP，按现有增益档位一起调整亮度降噪、色度抑噪和锐化。低增益档同帧输出不变。三颗彩色镜头的平坦区色度噪声在 4×/8× 预览下降 7.3%–13.5%，8× 全幅下降 13.0%–15.1%；四摄全幅中等亮度梯度保留 99.1%–99.4%。最细合成彩条的对比度最多下降 3.7%。
- 四摄各 180 帧预览约 30 fps，全幅 YVU420、NV12 各 12/12 帧；Plasma Camera 硬件 JPEG 8/8 张通过。[同帧对照、取舍和回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：逐镜头噪声模型及运动补偿多帧降噪。
- **未验证**：真实暗室、运动场景及长稳。此次为受控增益测试。

**2026-12-23 相机：#310 四摄预览自动曝光和白平衡优化已部署。**

- libcamera 0016 在大幅调整曝光时暂停本次白平衡计算，三颗彩色镜头在红蓝明显反向偏移时加快校正。三组不同触发时点下，以硬件预览画面恢复为准，曝光 24 项中位 546 → 363 ms，偏色 18 项 662 → 265 ms。提高增益后有 4/12 项因首次调整较晚多用 2–3 帧。
- 安装版四摄各 240 帧预览约 30 fps，Plasma Camera 全幅硬件 JPEG 8/8 张通过。[方法、结果和回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：多光源色卡标定及镜头间色彩匹配。**未验证**：真实色温变化、逆光人像、弱光运动和长稳。

**2026-12-23 相机：#310 主摄连续对焦重扫已部署。**

- libcamera 0015 缩短强信号合焦后的等待，持续失焦才重扫，峰值漂移时最多重试一次。首次合焦后受控移焦至 DAC 432，新旧各三轮，重新合焦中位时间 2.87 → 0.90 秒。静态 960 帧无误重扫，四摄全幅硬件 JPEG 8/8 张通过。[实测与回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：低纹理场景仍可能无法合焦。**未验证**：真实近远景切换、运动主体、弱光实景及长稳。

**2026-12-23 相机：#310 主摄快速对焦已部署。**

- libcamera 0014 对双侧证据足够的峰值省略多余细扫，保留 75 ms 移焦等待和两帧复核。三轮选区切换合焦 15/18 → 18/18；Plasma Camera 点按后立即拍照，同机安装前后各 8 张，对焦等待中位 659.5 → 486.5 ms，快门到保存 934.5 → 770 ms。
- 安装后主摄 18/18 张均确认合焦，四摄合计 24/24 张硬件 JPEG。固定曝光对照中，左右选区的预览清晰度指标变化均小于 0.2%。[实测与回退](docs/pecm30-camera-dip-20261222.md)。
- **未完成**：低对比度场景仍可能无法锁定，拍照仍需切流。**未验证**：真实近远景切换、运动主体及弱光实景。

**2026-12-23 相机：#310 四摄切流优化已部署。**

- libcamera 0013 缩减单输出 IMGO 的内部 RAW 队列，主摄每次少分配约 30.4 MiB。四颗传感器在同一供电周期内避免重复初始化。主摄普通快门各 8 张，最大取景间隔中位数 313 → 272 ms，快门至保存 322 → 295.5 ms。单色副摄取景间隔 402.5 → 134 ms（各两张）。
- 安装后 24/24 张全幅硬件 JPEG，主摄点按两次均合焦，普通快门有一次 AF 未锁定。连续输出与四轮单缓冲切换无跳帧、缺缓冲。退出后六域关闭，传感器及镜头挂起。仍需切流；冷启动、睡眠恢复和长稳未验证。[实测与回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：#310 四摄全幅拍照已从 DIP 直传硬件 JPEG。**

- Plasma Camera 0008 单张拍照改用 NV12 同一 DMA-BUF，不再复制全幅像素或软件交错色度。libcamera 0012 保持默认预览和普通客户端为 YV12。主摄 4608×3456 同机各 8 张，点击至保存中位数 466.5 → 322 ms，取景最长间隔中位数 393 → 300.5 ms。仍需切流。
- 安装重载后 20/20 张全尺寸硬件 JPEG，点按两次合焦；无编码器时软件回退 4/4。11 种合成输入对照逐字节一致。四摄各 180 帧预览、YV12 / NV12 各 16 帧静帧，六个域退出后关闭。未用闪光灯。冷启动、长稳与旋转未验证。[验证与回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：#310 四摄硬件 JPEG 已部署。**

- 同一内核、每组 8 张主摄全幅普通快门，点击至保存中位数 714 → 462.5 ms，最大取景间隔中位数 418 → 398.5 ms。硬件使用 Q87 档，样张中位大小 1.99 → 2.25 MB。该初版仍需切流和一次 NV12M 整理。
- 安装后 20/20 张全分辨率 JPEG，按中断和量化表确认硬件编码；卸载编码模块后软件回退 4/4。新版镜头 DTB 点按对焦两次通过，四摄预览约 30 fps，退出后六个域关闭。未用闪光灯。断电后自动加载、长稳与旋转未验。[实测与回退](docs/pecm30-camera-dip-20261222.md)。
- 本次临时启动仍有原有的根目录属主检查失败，基带未自动注册；USB ACM 后续掉线，WLAN SSH 可用。未改动基带、USB 角色或分区。

**2026-12-23 相机：缩短主摄全分辨率拍照时的取景中断。**

- 更新 OV16A10、ISP5、Plasma Camera 0006，沿用 libcamera 0011。普通快门取景中断中位数 754 → 516 ms，全幅帧就绪 447 → 342 ms，点击至保存 806 → 782 ms（原版 4 张、安装版 8 张）。当时保存仍受软件 JPEG 编码影响，不是零快门延迟。
- 磁盘重载后四摄各约 30 fps、16/16 帧全幅 still，主摄重复测试和四摄三轮共 20/20 张全分辨率 JPEG，含两次点按合焦。未用闪光灯。整机冷启动和长稳未验证。[计时及回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：四摄全分辨率亮度与镜头阴影校正已部署。**

- IMGO 保持原始输出；DIP P2 通过 OBC 和 IMGCI/LSC 补齐预览的数字增益与亮度校正。需配套 ISP5、DIP 和 libcamera 0011。固定场景两轮预览与 JPEG 平均亮度差：主摄约 30 → 0.7–0.9，前摄 39 → 1.4–1.5（8 位）。
- 磁盘重载后各 180 帧预览、16 帧 still，两路裁切各 4 帧，Plasma 含主摄点按的两轮加普通快门一轮，JPEG 12/12。未用闪光灯。主摄普通快门约 0.95 秒，点按后立即拍照含对焦约 1.49 秒。尚未验证冷启动和多光源画质。[硬件和回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：四摄 4:3 预览与全分辨率照片视场对齐。**

- 主摄和前摄改为 2×2 合并读出，均输出 1600×1200 预览，主摄点按对焦和两路预览 LSC 已按新有效区更新。照片分辨率不变。需要配套四个模块及 libcamera 0010。
- 安装后四摄各 180 帧预览约 30 fps、各 16 帧 still。Plasma 两轮 8 对预览帧与 JPEG 的宽高比例偏差均小于 0.1%（固定场景）。当时主摄和前摄 JPEG 偏暗（已在后续解决），拍照切流仍会停顿。未用闪光灯。[测量及回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-23 相机：四摄高分辨率 IMGO → DIP → JPEG 已部署。**

- 主摄已从 3264×1840 中心裁剪扩到 4608×3456 有效区，单独拍照模式 15 fps；前摄解除 1840 行限制，两颗副摄使用原生 1600×1200。没有插值放大。主摄在预览合焦后再切流，拍后恢复预览。
- 重载后四路各 180 帧预览、16 帧静帧，Plasma 两轮切镜 JPEG 解码/尺寸/EXIF 8/8 通过。主摄快门至保存 767–870 ms，四摄退出后五域关闭、镜头挂起。未用闪光灯。全幅亮度 LSC 后续已补，未验冷启动及多场景画质。[复现和回退](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 相机：四摄 ISP5 P1 硬件亮度 LSC 已部署。**

- 按原厂曲线保守拟合，固定曝光实测中心约 1.00–1.01 倍，角区增益主摄 1.24、前摄 1.43、单色副摄 1.59、彩色副摄 1.65 倍。尚未做独立分色阴影补偿，未验证均匀白场残余暗角。
- 磁盘重载后四路各 180 帧预览约 30 fps、still 各 4/4，Plasma 四摄 JPEG 4/4；停流后五个电源域关闭，镜头休眠。未用闪光灯。[参数、测量和旁路](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 相机：四摄按模拟增益切换 DIP 单帧降噪，已部署。**

- 低增益保留原档；约 6× 增益下同帧对比，平坦区亮度噪声标准差较上一版主摄降 42%、前摄降 26%、彩色副摄降 22%、单色副摄降 25%，中等梯度最多降 4%。这是固定场景结果，不是完整的分镜头标定。
- 逐颗 174 帧变增益测试通过；正常预览各 180 帧约 30 fps，still 各 4/4，Plasma 四摄保存 4/4。未用闪光灯。[档位、测量和限制](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 相机：三颗彩色镜头白平衡提速，主摄和前摄启用 DIP 色彩矩阵。**

- 当前场景切回主摄，红蓝增益进入各自末值 ±2% 的时间从约第 41 帧缩短至第 5–6 帧，之后仍有微调。四路合成灰阶保持中性；两颗 GC02 同一输入的 P2 输出不变。
- 安装后四路各 180 帧预览约 30 fps、still 各 4/4，Plasma 四摄切换及 JPEG 4/4。未做色卡标定，户外及混合光未验证。[实测与边界](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 四摄：DIP P2 单帧降噪和轻度锐化已部署。**

- 用同一组 RRZO 帧回放对比，平坦区亮度噪声标准差：主摄下降 55%，前摄 50%，单色副摄 48%，彩色副摄 8%。前摄、彩色副摄中等梯度约降 4%。仅限本次场景，不是全场景标定。
- 安装版逐颗 180 帧预览 30.01–30.45 fps，still 各 4/4；Plasma 两轮切换保存 JPEG 8/8。未用闪光灯。[测试方法与边界](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 OV16A10 主摄：ISP5 AFO → libcamera → DW9718TAF 自动对焦已部署。**

- 默认连续 AF；支持单次触发、取消、暂停、恢复。修复马达 runtime PM 恢复后隔次跑焦；四次独立重开均在本场景锁到 DAC 304。手动移焦后自动恢复，Y 平面中心梯度指标 246.7 → 104.3 → 246.7；人为欠曝时报告失败，恢复曝光后重新合焦。
- 系统安装后主摄 240 帧 30.01 fps，序号 36 报告合焦。仅主摄公布 AF 控件；真实远近景跟焦与新版 DTB 冷启动未验证。[实测与边界](docs/pecm30-camera-dip-20261222.md)。
- Plasma Camera 已部署快门等待合焦。切到主摄第 14 帧立即拍照，中心梯度 105.87 → 178.70，点击至保存 238 → 964 ms；已合焦时 287 ms。扫描超过 1.5 秒回退到单帧，独立测试版验证通过。安装版四摄两轮 8/8 张 JPEG 通过，未用闪光灯。
- 主摄拍照模式点按取景画面指定对焦区，长按恢复中心加权。更新 AFO 网格，实测 libcamera 左右选区、越界裁剪、暂停后换区和恢复；实机 Qt 触摸事件下，点按后立即按快门也能等到新选区合焦。安装版四摄切换及 JPEG 再测 8/8，通过后镜头和五个相机电源域均已休眠。
- 主摄对焦提速已部署。静态三轮换区 18/18 合焦，换区中位耗时 25 → 18 帧（约 833 → 600 ms）；实际换位仍等至少 75 ms，最终双帧复核。欠曝恢复、连续换区及人为失焦后重锁通过，不代表已验证运动跟焦。

**2026-12-22 Plasma Camera：四摄硬件路径 UI 切镜、快门和 JPEG 保存通过。**

- #309 修复 OV16A10 裁剪查询，应用在后台平均五帧，常规方向将全范围 YUV420P 直接压缩为 JPEG。旧版与安装版各三轮，点击至保存信号的中位数：前摄 971 → 269 ms，主摄 793 → 292 ms，GC02M1B 472 → 237 ms，GC02K0 627 → 250 ms。
- 安装版 12/12 张 JPEG 可解码且有 EXIF 时间，拍照期间 Qt 视频输入最长间隔 593 → 58 ms。通过应用内 Qt Test 点击，不等于手持运动画质或长稳验收；未启用闪光灯。[方法、边界及回退](docs/pecm30-camera-dip-20261222.md)。
- 随后修复时钟查询后 DIP 首次开流超时及 P1 偶发未掉电。24 次启停、720 帧通过；安装并重载模块后四摄 UI 另测一轮，4/4 张保存成功，停流后 CAM、CAM_RAWA/B、ISP 和 ISP2 均关闭。未重启。

**2026-12-22 Plasma 下拉：修复 MT6853 GPU 换源后仍使用 218.4 MHz 旁路的问题。**

- #308 的 devfreq、PLL 和电压会变化，但 TOPCKGEN `0x50[18]` 为 0，Panfrost 忙时计数约 218 MHz。此前 800/950 MHz 的档位或像素测试不能证明实频。
- #309 在切频结束或取消时选择时钟框架当前的父源。仅改通知后曾出现 RCU 停滞并复位；按原厂为 MFG0 补齐主、备用时钟后，实测 390 → 520 → 650 → 730 → 390 MHz 各档吻合。未锁频、未绑定 CPU，短测未再复位；单次对照不足以确定上次复位的唯一原因。
- 同一横屏、89.37 Hz 模式，模拟 Plasma 原生下拉，按 KMS 帧缓冲变化间隔统计：下拉 32.8 → 38.2 / 38.7 帧/秒，P95 间隔 46.2 → 34.3 / 33.9 ms。收起 36.0 → 38.4 / 35.9 帧/秒，仍有一次约 189 ms 长间隔。不是面板扫描帧率，也不代表真机手势已验收。
- 复测面板实际扫描 88.86 Hz。预绘画面全屏不透明约 88–89 帧/秒，半透明约 49，半透明仅更新 128×128 逻辑像素约 87。全屏透明合成是下拉的主要开销之一，不能归因于面板锁频；内存带宽是否受限未验证。
- 原版抽屉六轮 297 次缓冲更新均为整屏。桌面已声明完全不透明，KWin 6.8.3 仍因 ARGB 格式执行混合。[候选补丁](tools/plasma-mobile/kwin-6.8.3-opaque.patch) 在手机独立离屏测试中将双层合成从 19.70 降至 14.01 ms/帧，12 组末帧像素校验一致。未替换系统 KWin，补丁后的实际下拉帧率未测。
- Plasma Mobile 6.8.3 横屏误用竖屏布局。临时套用 [单行布局补丁](tools/plasma-mobile/6.8.3-action-drawer.patch) 后恢复横屏，启动不再报 6,048 条快捷开关错误，但下拉约 36 帧/秒。补丁仅留作候选，未部署；不采用破坏透明过渡的强制实色方案。
- 重启后四摄模块自然加载，ISP5 RRZO → DIP → YV12 各 45 帧，30.00–30.44 fps，均 `skip=0 starve=0`。未保存图片或启用闪光灯。
- 本次启动的限制：USB gadget 已枚举，但 `debug-shell.service` 启动失败；`pecm30-radio-start.service` 因根目录属主检查失败，当前没有自动注册。下方外设与通话记录为此前实测，不表示本次已回归。

**2026-12-22 Plasma Camera：四摄全分辨率 YUV 预览。**

- 前摄原先在相机应用逐像素转 RGB，平均每帧 1283 ms，Qt 窗口只交换约 0.77 个新帧/秒。改为复制 Y、U、V 三个平面并交给 Qt VideoOutput，避免预览时在 CPU 上逐像素转色。无内核或 libcamera 变更。
- 同一硬件链路下，按新画面的 Qt 窗口交换计数，四摄约 30 fps，仍有偶发长帧；不是面板扫描率或端到端延迟。当时尚未验证硬件路径四摄 UI 快门和保存，后续补测见上；录像仍未完成。见[实测与应用补丁](docs/pecm30-camera-dip-20261222.md)。

**2026-12-22 四摄画质第一轮：修正 P1 局部反差、主摄色偏和 P2 暗部，启用连续测光。**

- RRZO 中已有类似底片的局部反差；禁用缺少逐帧表的 LTM，按 BGGR 选择 OV16A10 像素相位，GGM3 使用独立输出曲线。1024 级灰阶无反转。
- libcamera 在 RRZO 每五帧稀疏取样控制传感器曝光和 P1 白平衡，图像仍由 DIP 生成。四摄分别通过 180 帧预览和 4 帧 still；主摄注入欠曝、过曝后均恢复，Plasma Camera 前摄交付 103 帧。未做完整 3A、AF 或色卡标定。见[构建与实测](docs/pecm30-camera-dip-20261222.md)。

**2026-12-21 相机 M4-12x：ISP5 AFO 动态接入导致 AAO 漏写修复（always-armed + AF_STAT 时序）+ 全端口与 libcamera/Plasma Camera 回归。**

- 复现：`rear aao,afo all` 下 AFO 动态 attach 后 `aao: unwritten buffer 1 seq=1 changed=0.0%`；`afo_mode=1/32` 单变量试验仍不能消除，排除单纯 AFO base/commit 路径。
- 根因：AFO 在活跃流水线上动态切换 `CTL_DMA_EN`，与之前 CRZO 动态接入同源；且 AFO DMA 已开而 `CTL_EN2.AF_STAT` 未开时 `AFO_ERR_STAT=0xffff8280` 干扰 AAO。
- 修复：`afo_relay=1` 时 `mtk_isp5_port_always_armed()` 对 AFO 返回 true，流水线启动即保持 AFO DMA 在 coherent drop buffer 上；`hw_start()` 在 rear + AFO armed 时直接开 `AF_STAT`；动态 attach/detach 只更新用户态状态，不写硬件。`afo_relay=0` 保留旧路径。
- 回归：修复前 `rear aao,afo all` FAIL；修复后 `rear aao,afo all` PASS（`aao=99.7% afo=99.9%`）、`dynamic 200` PASS（`aao=99.7% afo=99.9% crzo=99.3%`）、detach PASS；标准参数全端口/前后摄/3 cycles/dynamic/no-drain 全部 PASS（`overall fail=0`）。
- 实机用户态：默认 `rrzo_primary=0` 下 OV16A10/IMX355 viewfinder 30 帧 30.01/30.02 fps、raw 5 帧 30.01/30.02 fps，Plasma Camera 15 s 存活（GPU 11091 us/frame、CPU 1032 us/frame）；`rrzo_primary=1` 下 viewfinder 30.01/30.02 fps、raw 5 帧 30.01/30.02 fps、Plasma Camera 12 s 存活（GPU 19510 us/frame、CPU 3757 us/frame；Mesa WSI pitch 告警为用户态）；已恢复 `rrzo_primary=0 afo_relay=1`，dmesg 无 ISP/DMA/TG/GB 错误。
- 当前模块：`mtk-isp5.ko` sha256 `333ba2e7a3a9207bc1d9aa99a741a6d1c2f1a8f3eb3c352fa8ce92709b09a256`，已安装到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-isp5.ko`；目标机备份 `~/backup/pecm30-isp5-ggm-20261221/mtk-isp5.ko.afo-always-armed`（基线 `mtk-isp5.ko.before-afo-base-skip`）。
- 证据：`artifacts/pecm30-isp5-afo-dynamic-20261221/`、相机计划 §3.72。

**2026-12-21 相机 M4-12w：RRZO FG_BAYER10（15bpp）更正 + libcamera 全链路部署与实机验证通过。**

- 更正 §3.69/§3.70 的 MTK le10（4 px/5 B）与 3192/2784 结论：真实打包为 **FG_BAYER10 15 bpp**（每 2 像素 3 个 10-bit 样本，每 8 像素 15 B）；前摄 RRZO 2128×1200（有效行 3990 B / stride 4000），后摄 1600×1200（有效行 3000 B / stride 3008）；`pRMT`/`pBMT` fourcc 不变，Bayer 顺序前 RGGB、后 BGGR。
- libcamera 0.7.2：`SRGGB10_FGBAYER10`/`SBGGR10_FGBAYER10`、`BayerFormat::Packing::FGBayer10`、CPU `fgBayer10DecodeRow`、GPU `bayer_fgbayer10.frag`、SwStats FG 位流、EGL 15bpp/8x2 pattern 全部接入；旧 MTKLE10 代码移除。
- 构建/部署：主机 `build-fgbayer10` 143/143；目标机 aarch64 构建 36/36 并 `ninja install` 到 `/usr`；配套 `mtk-isp5.ko` sha256 `c40cc607b210e1c6e4d29c690e9d76c96eae73f8f2d49c54ead28b44b4f02711` 备份旧模块后安装到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/platform/mediatek/mtk-isp5.ko` 并 `depmod -a`。
- 实机验证：主机 Python/C++ 测试通过；目标机 `cam --list` 四摄；默认 `rrzo_primary=0` IMGO 回归正常；`rrzo_primary=1` 下 IMX355/OV16A10 viewfinder + raw 均稳定 30 fps，GPU/CPU 各 60 帧、raw 10 帧正常，解码图与 viewfinder 场景一致，dmesg 无相机错误；Plasma Camera 正常起流 15 s（EGL Mali-G57 Panfrost）；验证后已恢复默认 `rrzo_primary=0`。
- 未完成：`rrzo_primary` 仍为只读模块参数、默认 0；RRZO 低分辨率画质/标定、完整 AF/3A→IPA、录像、ISP5 硬件 YUV/DIP 未做。
- 证据：`artifacts/pecm30-isp5-fgbayer10-libcamera-20261221/`、相机计划 §3.71。

**2026-12-19 19:57 相机 M4-12v：RRZO MTK le10 → libcamera 接入完成（本地构建与单测通过，待上机部署）。**

> 注：RRZO 打包/几何结论已由 2026-12-21 §3.71 更正为 FG_BAYER10 15bpp、前 2128×1200 / 后 1600×1200；下列 3192/2784 与 MTKLE10 为当时误判，保留历史。

- libcamera 0.7.2 新增 `pRMT`/`pBMT` fourcc → `SRGGB10_MTKLE10`/`SBGGR10_MTKLE10`（RAW10 packed 4 px / 5 B）、`BayerFormat::Packing::MTKLE10` 全链路；CPU `mtkLe10DecodeRow()`（补齐 `x%4==3` 尾部）、GPU `bayer_mtk_le10.frag`（显式坐标钳位）、EGL 选择与 software ISP BGGR/GBRG stats 均已接入。
- 验证：`test_le10_formats.py`（打包/解码、GPU `fetch_px`、四 Bayer 顺序 stats 对照 CSI2P）通过；`test_libcamera_le10.cpp` 链接实际 `libcamera.so`，确认前 3192×1200 stride 3990 / 后 2784×1200 stride 3480 与格式双向映射；`build-le10-final` 177/177 目标完成（首帧全构建日志与 `glslangValidator` 结果已归档）。
- 未上机：尚未部署到目标机、未在设备上验证 RRZO le10 → `cam`/Plasma Camera；`rrzo_primary` 仍默认 0。设备恢复后先按相机计划 §3.69 验证 AFO dynfix，再部署本轮 libcamera 并用 `rrzo_primary=1` 实测。
- 证据：`artifacts/pecm30-isp5-rrzo-libcamera-le10-20261219/`（`README.md`、`libcamera-le10.patch`、测试源码/输出、构建日志、`SHA256SUMS`）、相机计划 §3.70。

**2026-12-19 18:50 相机 M4-12u：RRZO 几何修正（前 3192×1200 / 后 2784×1200，私有 fourcc pRMT/pBMT）；AFO 多缓冲定位为「DMA 只认 start 时的地址」+ 动态 attach 补 shadow commit + `afo_relay`（默认）规避。**

> 注：RRZO 打包/几何结论已由 2026-12-21 §3.71 更正为 FG_BAYER10 15bpp、前 2128×1200 / 后 1600×1200；下列 3192/2784 与 MTKLE10 为当时误判，保留历史。

- RRZO：回放快照的真实几何 = 前 3192×1200 stride 4000 / 后 2784×1200 stride 3488（旧文档“2128×1200”有误）；新增驱动私有 fourcc `pRMT`/`pBMT`（MTK le10 packed）、`rrzo_primary=1`（sensor 直连 RRZO）；前/后 RRZO 8 buffer 全 99% changed、解码出 PNG。`pRMT/pBMT` 的 libcamera 接入未做。
- AFO：改为只有 `/dev/video4` streaming 才 arm（`mtk_isp5_port_dynamic_enable/disable`）；`afo-after-imgo` 0% changed 根因 = 动态 attach 少一次 shadow-bank commit（CTL_EN2 bit17 / DMA_EN bit10 只进 outer）→ 已补 `mtk_isp5_db_toggle()`（`afo_mode` bit11 可关）。
- AFO 多缓冲：`afo_mode` 1/2/3/4/5/6/7/16/32/64/96/128/256/1024/1152 矩阵全部「只有 idx0 有数据」；inner 比 outer 慢一帧（DB 装载对 AFO 生效）但硬件仍写旧地址 ⇒ **AFO DMA 基址在 start 时锁存、AFO_DONE (RAW_INT2 bit10) 从不置位**。规避：`afo_relay=1`（默认，AFO DMA 固定 drop buffer，done 时 memcpy 到 vb2 缓冲）。
- 危险：`afo_mode=8`（SKIP_BASE，不写 0x4510，base=0）后设备失联（USB/SSH 无，需人工恢复）；不再重试。恢复后先确认 `afo_mode=0`，按相机计划 §3.69 的 1→2 步验证。
- 新模块 sha256 `700b4efd37afaf22b114136a2ced069adeb75b34ef3c80ef182005aa490a5112` 已编好（**尚未部署**）；备份 `work/pecm30-isp5-afo-fix-20261219/mtk-isp5.{c,ko}.bak-before-dynfix`。
- 未完成：`pRMT/pBMT`→libcamera、AAO/AFO→IPA、完整 AF 闭环、AFO base 重载的硬件触发；详见相机计划 §3.69。

**2026-12-19 15:00 相机 M4-12t：ISP5 主线新增 AFO 自动对焦统计节点 `/dev/video4`，10 点 VCM 扫描单峰在 DAC≈256，模块持久化。**

- 驱动：`mtk-isp5.c` 新增 AFO 端口（`AFO1`，49×64 blocks，stride 4704 B，sizeimage 301056 B，后摄 OV16A10 profile）；`CTL_DMA_EN/RAW_INT2` bit10、`CTL_EN2` bit17；AFO 无独立 done IRQ，随 `IMGO_DONE` 交付；`FBC_AFO_CTL1` 清零避开队列模式 4 帧坑；模块参数 `afo=1`。
- 实测：`isp5-afo-sweep` 对 DW9719 DAC 0..1023 扫描 10 点（曝光 1024/gain 2048），在 256 出现明显单峰（m1≈1.03e6、m3≈2.51e6、max1/frame=33334），其余位置快速回落，重复 0 点一致；`/dev/video4` 正常连续交付。
- 持久化：模块 sha256 `a16d588aded77bb44aac511582ef94ea2bbe7e8f7f5eb71488fa796d231b06b3` 已安装到 `/lib/modules/.../mtk-isp5.ko` 并 `depmod -a`，旧版备份 `mtk-isp5.ko.bak-20261219-before-afo`。
- 未完成：dw9719 偶发 `Error writing reg 0x0000: -6`（待核对供电/时序）、完整 AF 闭环与窗口/AE 联动、AAO/AFO→IPA、RRZO MTK le10→libcamera、硬 YUV/DIP。本轮未重启、未刷分区、未用闪光灯。
- 证据：`artifacts/pecm30-isp5-afo-20261219/`、相机计划 §3.68。

**2026-12-19 13:20 相机 M4-12s：GC02M1B/GC02K0 rotation 90→0 修复（Plasma Camera 窄竖幅根因），四摄 UI 切镜与拍照全通过，模块持久化部署。**

- 根因：`gc02m1b.c` / `gc02k0.c` 硬编码 `*_ROTATION=90` 并注册只读 `camera_sensor_rotation=90`；libcamera 暴露 `Rotation=90`，Plasma Camera 以 `softwareRotationDegrees=270` 把 1600×1200 旋成 1200×1600，横屏 UI 中呈中间窄竖幅。IMX355/OV16A10 不注册 rotation（默认 0），显示正常。
- 修复：仅两处宏 90→0（`gc02m1b.c` / `gc02k0.c`）；热重载后 `/dev/v4l-subdev2`、`/dev/v4l-subdev3` 均读出 `camera_sensor_rotation=0`，`cam -l` 四摄枚举正常。
- Plasma Camera UI：切换循环 IMX355 → GC02M1B → GC02K0 → OV16A10 → IMX355 → GC02M1B；四摄预览均为完整 4:3（无窄竖幅/全黑），后摄三颗方向一致。UI 快门四摄均成功：`image_0021.jpg`（IMX355，1274×720）、`image_0022.jpg`（GC02K0，956×720 彩色）、`image_0023.jpg`（OV16A10，1274×720 彩色）、`image_0024.jpg`（GC02M1B，960×720 纯灰度 R=G=B）。
- 持久化：新 `gc02m1b.ko`（md5 `47e4d7575ec90c97ca9054f83d2ad783`）/ `gc02k0.ko`（md5 `d38d28785b7783240f32ab80d8a312e0`）安装到 `/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media/i2c/` 并 `depmod -a`；旧 rot90 模块备份在 `/home/alarm/module-backup-20261219/`。`rmmod` + `modprobe` 重载后 controls=0、四摄枚举正常；普通方式启动 Plasma Camera（无 debug）正常。
- 未验证：GC02 标定 yaml、亮/暗场景色彩/噪声/AE-AWB 质量、长时间反复启停/切换、下次重启自然加载；本轮未重启、未刷分区、未切 USB 角色、未用闪光灯。
- 证据：`artifacts/pecm30-gc02-rotation-20261219/`、相机计划 §3.67。

**2026-12-19 03:50 相机 M4-12r：GC02M1B/GC02K0 接入 libcamera 0.7.2（mono/BGGR）+ 修掉 CPU 首帧全黑；四摄 GPU/CPU/raw 与 Plasma Camera 回归通过。**

- libcamera 0.7.2：注册 GC02 静态属性/helper；新增 mono 8/10/12-bit CPU 统计、GPU `MONO` shader、CPU mono debayer、`role=raw`；GC02M1B 输出纯灰度。
- CPU 首帧全黑根因：`DebayerCpu::configure()` 用 `params_.gamma = 1.0` 未触发 LUT 重建；改为 `gamma = -1.0` 并先执行 `updateLookupTables(DebayerParams{})`。GC02M1B CPU frame0 mean 68.8、GC02K0 15.3，均恢复出图。
- 四摄回归（#307，未重启）：GC02M1B 960×720 + raw 1600×1200 R10；GC02K0 956×720 + raw 1600×1200 SBGGR10；OV16A10 1274×720 + raw 3264×1840 SBGGR10；IMX355 1274×720 + raw 3264×1840 SRGGB10。GPU/CPU/raw 均 exit 0，停流后五电源域全 `off-0`，dmesg 无相机错误。
- 控件：GC02M1B exposure 6–16383 / gain 64–1024（16x），GC02K0 exposure 6–16383 / gain 64–512（8x）；raw streaming 调整生效，无 CCI/I2C 错误。GC02M1B CPU 60 帧约 30.22 fps。
- Plasma Camera：四摄均可加载/启动预览；IMX355/OV16A10/GC02M1B 30 帧 EGL benchmark 约 11/11/7.88 ms/帧；GC02K0 暗场长曝光约 2.3 fps 但进程正常。
- **未验证**：GC02 标定 yaml/色彩质量、Plasma Camera UI 拍照与切四摄按钮、实际照片质量、长时间反复启停压力测试；GC02 暂走 CAMSV + software ISP，非 ISP5。
- 证据：`artifacts/pecm30-gc02-libcamera-20261219/`、`work/pecm30-gc02-libcamera-20261219/libcamera-gc02-mono-firstframe.diff`；详见相机计划 §3.66。

**2026-12-18 19:50 相机 M4-12p：后摄 OV16A10 → ISP5.0 CAM_A 主线化收尾 —— 多帧只写 buffer0 的根因是后摄快照 CTL_MISC(0x54) bit21（0x200000）。**

- 症状：后摄 libcamera viewfinder 只有第 0 帧有图、其余全黑；`v4l2-ctl` 直抓也只有 buffer0 有数据（前摄同一驱动 10/10 正常）。
- 定位：新写 `bufprobe`（buffer 填 0xAA 看是否被 DMA 写）：后摄只有 idx0 每次被写，idx1..7 原样；`mon` 显示 CSI2 PKT_CNT 每帧 ~4488、TG 帧计数正常 ⇒ 不是 sensor/CSI。临时 `misc_ovr` 参数二分：后摄用前摄 `CTL_MISC=0x120075` → 10/10 好；前摄用后摄 `0x360075` → 只剩 idx0；再按位分到 **bit21 (0x200000)**（`0x320075` 坏、`0x160075` 好）。
- 修复：生成器加 `ovr[0x54] = snapshot & ~(1<<21)` → `0x00160075`，重编 `mtk-isp5.ko` md5 `4eac8a982011fcb35a25d2c9c98953f0`（前摄表未动）。无效尝试（已回退）：清 DB_EN(bit4)、同时写 inner view base。
- 回归：后摄 `bufprobe` 16/16、前摄 8/8；`cam -c 2` viewfinder 30.02 fps / 60 帧全有图（修前 5 帧只 0/4）、raw 3/3 帧 12,011,520 B；`cam -c 1` 前摄正常；`isp5-fps /dev/video0 30`=30.02 fps；无 isp error。后摄 AAO 曝光线性（22337/5776/548/93 @3912/1000/100/8）、`isp5-aeawb-rear` 收敛 lum 6000（曝光~1040）。注意 profile 由 IMGO fourcc（持久）决定，只开 AAO 时要先 S_FMT BG10。
- 未决：后摄 AWB 暗场景把 red_balance 顶到 2048（未修）、RRZO stride 3488 vs 4000、3A 仍用户态/无标定。
- 证据：`artifacts/pecm30-isp5-rear-20261218/`、`out/pecm30-isp5-20261218/rear/camfix1/`；相机计划 §3.64。

**2026-12-18 19:00 相机 M4-12o：Android 侧 P1 direct YUV（YUVO）触发试验——无 app 入口；顺带拿到 HAL 日志开关与当前 vendor 库。**

- 前情：§3.53 起 YUVO 不通（`CTL_DMA_EN` bit4 恒 0、无 YUVO_DONE），需要 Android 侧含 YUVO 的 vendor 快照做回放依据。
- Aperture 前摄 照片/视频预览/录像/扫描 4 场景 + 后摄：`DMA_EN` 恒 `0xbf385`（前）/`0xbf785`（后）、YUVO=0、几何全 0。**Aperture 本来就有 640×480 `YUV_420_888` ImageReader 流（format 0x23）但 YUVO 仍 0** ⇒ 普通 YUV 流走 P2(DIP)，不是 P1 direct YUV。
- 自写 camera2 探针（`work/android-face-test/`，javac+stub+r8 D8 出 dex，`app_process` 跑，uid 0 client package=android）：device 1、仅 640×480 YUV_420_888 单流、`STATISTICS_FACE_DETECT_MODE=FULL` → 正常 STREAMING，dump 仍 `DMA_EN=0xbf385/YUVO=0`。⇒ app 层 YUV 流 / FD metadata 都不触发。
- 静态链（新旧 libs 都成立）：`HalIspImp::setConfigParams(P1Param_T)` → `setP1DirectYUV_Port(idx,a2[3],a2[4])` → `Paramctrl::setP1DirectYUV_Port` 把 `a2[3]` 存为 feature word（this+0xC0；bit0 FD_Path / bit4 Depth_Path / bit8 Preview_YUV，`prepareHw_PerFrame_P1` 看 `&0x111`）。位来自 P1 管线/P1Node，不是 app metadata。新 `setConfigParams` 还多一个 `setP1AOV_Mode(a2[176])`。
- 顺带：`persist.vendor.mtk.camera.log_level` >2 开启 `mtkcam_testLog(...,'D')`（设 7 生效，实测进程内变量=7、logcat 出完整 HAL D 日志；收尾已回 -1）；`[DirectYUV]` 走 scenario recorder 不进 logcat；`HalIspImp` 日志始终未见。
- 设备 `/vendor/lib64` 当前库 md5 与 `work/vendor-cam-20261215/` 旧副本全不一致 → 已重拉 `work/vendor-cam-20261218/`。
- 结论：YUVO 维持关（默认 `yuvo=0`），主线 ISP5 继续“硬件 RAW 域快照回放 + libcamera software ISP”；要硬件 YUV 域需重放 tuning 库决策表（工程量大，另立）。更值得的下一步：AE/AWB 进 libcamera IPA、AFO 节点主线化、RRZO 第二流进 libcamera、后摄 ov16a10→ISP5。
- 收尾已回 Linux 并回归：`isp5-fps /dev/video{1,2,3} 40` = 29.81 / 29.87 / 29.91 fps（est_drops=0）。
- 证据：`artifacts/pecm30-camera-android-20261218-face-test/`；相机计划 §3.63。

**2026-12-18 18:30 相机 M4-12n：ISP5 主线驱动加 P1 WB 增益 V4L2 控件（red/blue_balance）+ 用户态 AE+AWB 闭环。**

- 驱动：`V4L2_CID_RED_BALANCE`/`V4L2_CID_BLUE_BALANCE`（Q9，0x100..0x800，默认=快照 R=0x47a/B=0x2ed）→ 写外层/内层 `0x600=(G<<16)|B`、`0x604=(R<<16)|G`；`hw_start` 回放后应用，streaming 中 `s_ctrl` 实时生效。IDA 证实 vendor `decision_PerFrame_P1_WB`/`ISP_MGR_WB::apply_P1` 里 `CTL_EN` bit7 = WB 使能（快照已置）。
- 验证：`/home/alarm/isp5-wbprobe` 在 `/dev/video2`(RRZO) 流中扫增益——red 只改行0、blue 只改行1（1–3 帧延迟，可逆）；RRZO 1.53× 缩放导致相位混合，平衡判据用行组均值比 `y0/y1`（1x=0.865 → 平衡 0.99）。暗场景响应线性（exp400：y0=29.7+4.2gR、y1=28.55+10.9gB）；亮场景会饱和压缩。
- AWB 闭环 `/home/alarm/isp5-aeawb`（AE+AWB 单进程，`isp5-aeawb.c`）：AAO R=u16[0]/G1=u16[2]/G2=u16[12]/B=u16[4] 灰世界 → 每 3 帧写 red/blue_balance；实测 512/512→1375/641→收敛 r≈1318 b≈636，RRZO 行组比 0.865→0.974；非 streaming 先设好再开流(hw_start 路径)=0.994；AE 同时收敛 target 6000。
- 回归：`/dev/video1/2/3` 各 30.02 fps；dualA 前 30.02/后 30.01；重载模块后正常。
- 证据：`artifacts/pecm30-isp5-awb-20261218/`；相机计划 §3.62。

**2026-12-18 18:10 相机 M4-12m：ISP5 主线加 AAO 3A 统计节点 `/dev/video3`（120×90×32B，`AAO1`）—— 修掉 FBC_AAO 队列模式导致只出 4 帧。**

- 驱动（`mtk-isp5.c`）：新增 `MTK_ISP5_PORT_AAO` 端口（base 0x44a0、sec 0x44f4、FH 0x44cc=0、`DMA_EN` bit8 / `RAW_INT2` bit8=AAO_DONE），`aao` 参数默认开；`port` 加 `sec_reg/fh_reg/fh_zero`；`stop stats` 改每端口一行；修掉 `mon` 被无条件调度。
- 坑：快照 `FBC_AAO_CTL1(0x0e38)=0xc800`（FBC_EN=1,FBC_MODE=1 队列模式）+ `FBC_AAO_CTL2=0x00043438`（FBC_CNT=4）→ AAO_DONE 只来 4 次就停（与 vb2 buffer 数无关）。按 IMGO/RRZO 做法在 `hw_start` 写 0 → 30.02 fps 连续出数。
- 实测：`isp5-fps /dev/video3 40` = 30.02 fps；与 IMGO 并发（两种先后顺序）均 30.02/30.02；3 帧样本 1,036,800 B，R/G/B 字段随曝光单调（64→1906 @gain 1x：R 8→94, G 15→232, B 17→172）；`u16[8]` 在 gain=1x 单调、gain=16x 疑似回绕（做 AE 用 1x 或 R/G/B）。
- 回归：`isp5-fps /dev/video1` 10/10=30.02 fps；双流 30.02/30.01;`cam` viewfinder 30.01–30.02 fps。
- AE 闭环（主线栈，用户态原型 `/home/alarm/isp5-ae`）：读 `/dev/video3` 的 u16[8] 中位数 → 写 `/dev/v4l-subdev0` exposure；从 512/1906/441 三组起点均 2–4 步收敛到 target 6000/10000（±1%）。
- 证据：`artifacts/pecm30-isp5-aao-20261218/`（含 `isp5-ae.c`、`ae-*.log`）；相机计划 §3.60–§3.61。

**2026-12-18 17:45 相机 M4-12k/l：前摄“偶发降速/卡死”根因实锤并修复 —— sensor 4-lane 链路速率 720 Mbit/s 与 Android 快照（528 Mbit/s）不匹配；改回 vendor custom4 速率后 30/30 次流全部 30.02 fps、est_drops=0。**

- 现象：连续 `/home/alarm/isp5-fps /dev/video1 40` 约 25–40% 异常（21–27 fps / 0.3–0.4 fps / frames=1），驱动 `stop stats` 显示帧没丢（硬件帧间隔异常）。
- 签名（`mon` 250ms 行 + `stop` 才读 `csi2: irq=`）：失败时 `csi2irq=0x0d001b3c` 类 → bit9 FE_RECEIVE 恒 0、ERR_FRAME_SYNC / 帧同步 0xff / RESYNC_FIFO_OVERFLOW，`tg_sz=0x0cc03fff`、`tg_inter` 帧计数冻结，但 CSI2 包计数仍在涨 → CSI-2 起流丢帧边界。`diag` 实验：sensor toggle 常能恢复、其它重放无效。
- 对齐 vendor：`SeninfDrvImp::reset()`（`pseudo2/33158_reset.c`）每次起流 CSI2 软复位 + SENINF mux SW_RST → 加进 `hw_start`；顺带修正 `hw_stop` 关错 mux（0x2d00 是 mux2，前摄是 0xd00 mux0）。
- 根因/验证：Android custom4=211.2 Mpix/s（528 Mbit/s/lane），主线 imx355 4-lane 默认 288 Mpix/s（720 Mbit/s）。单变量：720 Mbit/s 15 次 4 次异常（30 fps 下 10/15 异常 → 与帧率无关），528 Mbit/s 20/20 正常。
- 修复：`imx355.c` 4-lane PLL mpy 60→44（19.2M 75→55）；其它模式 `fll_def` 按比例缩放保原 fps，3264×1840 保持 1916→30.0 fps；DT `link-frequencies` 360→264 MHz（需重编 DTB）。新镜像 `out/pecm30-isp5-20261218/boot4/normal.img`（DTB `476b4776…`）。
- 结果：30/30 次流 30.02–30.05 fps、est_drops=0；双流前 29.95–29.97 / 后 29.95 fps 无 error；`mon` 改参数 `mon=1` 默认关。libcamera viewfinder 帧率由 ~41 变 ~30（与 Android 一致）。未决：其他模式 fll 缩放未实测；想回 40.9 fps 需按 720 Mbit/s 重算 resync/settle。
- 证据：`artifacts/pecm30-isp5-rate-20261218/`；相机计划 §3.58–§3.59。

**2026-12-18 16:30 相机 M4-12j：前摄 ISP5 + 后摄 CAMSV 同时 streaming 冲突修复（双流 40.94 / 30.01 fps，无 TG_FRM）。**

- 根因 A：两驱动起流时回放整张 SENINF/CSI-PHY 快照（各自含对方路径的空闲值）互相覆盖 → 加按路径过滤写表；camsv 不再清 `CAM_MUX_EN` bit0（那是前摄 cam mux0）。
- 根因 B：`0x0010` SENINF_TOP_MUX_CTRL_0 的 nibble = SENINF mux→SENINF 块号，两路原来都用 SENINF mux0。改为：前摄 mux0←块2(seninf3)、后摄 **mux1←块4(seninf5)**（`0x0404` cam mux5 源=1；`0x0010` 各改自己的 nibble 保留对方），两者都把 `0x0010` 从回放表里跳过。
- 踩坑：后摄快照里 SENINF mux1 的 `SENINF_MUX1_CTRL_1(0x1d04)` 源是 9（虚拟通道组），单 CSI 口无数据；改成 **8 (MIPI_SENSOR group0)** 后恢复 30 fps（驱动补写）。（`0xd00+0x1000*i` 是 SENINF mux i 块，之前“CSI2 port”说法更正。）
- 实测：先前后后 / 先后后前 两种次序双流 前 40.94、后 30.01 fps，dmesg 无 isp error（仅后摄首帧一次 camsv `0x00010000`，无害）；双流前摄帧统计与 PNG 正常。
- libcamera 并发实测：两个 `cam` 进程同时跑（后摄 90 帧 + 0.7s 后前摄 90 帧）→ 前 40.93–40.94 fps、后 30.01 fps，90/90 帧。
- 模块 md5：`mtk-camsv.ko b08aa02e…`、`mtk-isp5.ko 3e73e958…`（已装 `/lib/modules` + depmod，modprobe 重载复测通过）。备份 `*.c.bak-20261218-1616`。
- 未决：偶发前摄重启降速（连续启停 5 次有 1 次 ~19 fps，无报错，重起恢复）；详见相机计划 §3.57。
- 证据：`artifacts/pecm30-camera-dual-20261218/`、`out/isp5-dual-20261218/`。

**2026-12-18 15:40 相机 M4-12i：plasma-camera 前摄预览黑屏结案（实为屏幕 DPMS Off 误判）+ 清掉 [DBG] 调试代码、设备源码与主机同步重编（md5 aeedb401…）。**

- 加了 `[DBG]` 日志确认帧流、`QVideoSink::setVideoFrame`、`rhi` 都正常，`GraphicsInfo.api=3(OpenGL)` → 走 `VideoOutput`；真正原因是 `/sys/class/drm/card0-DSI-1/dpms=Off`（`bl_power=4`）→ 截图全黑造成误判。dpms=On 后前摄 ISP5 预览/拍照正常（`out/pc-clean1.png`）。
- 踩坑：`systemctl --user restart plasma-kwin_wayland.service` 会把会话搞成嵌套 Wayland + plasmashell 崩溃；恢复用 `sudo systemctl stop/start sddm`（不要往 systemd --user 环境塞 `WAYLAND_DISPLAY`）。
- 设备源码用主机 `work/plasma-camera-26.12.0` 覆盖（tar 的旧 mtime 需 `touch` 后才重编），`/usr/bin/plasma-camera` md5 `aeedb401dbfcf9253fb1a40ab2198a40`；备份 `plasma-camera-26.12.0.bak-dbg`。
- 未决：屏幕会自行 DPMS Off（idleTime=0 仍出现，待查）；前+后摄同时 streaming 卡住；无 imx355 标定（software ISP 灰世界 AWB 正常 R 2.27/B 1.24，但无 CCM 偏绿）；software ISP debayer ~11.8 ms/帧（3264×1840）。

**2026-12-18 14:15 相机 M4-12h：ISP5 接入 libcamera simple pipeline（`cam` 认到 imx355，前摄 1274×720 sRGB ~41 fps；已经 adb→fastboot boot 恢复并验证）。**

- libcamera `simple.cpp` supportedDevices 加 `mtk-isp5`。**只搬 entity 不够**：`/dev/v4l-subdevN` 的 interface 是 `v4l2_device_register_subdev_nodes()` 在 camsv 的 media0 上建的，libcamera 读到 `unsupported entity type (1)`；改 `mtk_isp5_notifier_bound()`：`v4l2_device_unregister_subdev()` → `__v4l2_device_register_subdev(&isp->v4l2_dev, sd, sd->owner)` → 无条件 `v4l2_device_register_subdev_nodes(&isp->v4l2_dev)`（media1 里建新 subdev node+interface）。
- 坑：不能用 `v4l2_device_register_subdev()` 宏（传 THIS_MODULE 写进 `sd->owner`，rmmod 后悬挂，重载 `try_module_get(sd->owner)` oops，已修）。
- imx355 新增模块参数 `mode_index`（当前 =3 → 3264×1840），否则 simple pipeline 拿 sensor mode 当 captureSize 与 ISP5 固定 3264×1840 不符（`Unable to configure capture`）。`/etc/modprobe.d/imx355-mode.conf` + 装 `/lib/modules`。
- CMA：全局 CMA 碎片 → `Wanted 4, got 3`；ISP5 probe `of_reserved_mem_device_init`，无 property 时 fallback 借 camsv 的 `cam0_cma`（dmesg `assigned reserved memory node cam0-cma@64000000`）；DT `&cam1` 也加了 `memory-region`。
- 实测：#307，`cam -l` 列 ov16a10 + imx355；`cam -c 2 --stream role=viewfinder --capture=3` 1274×720 ABGR8888 ~40.9 fps；raw 3264×1840 40.9 fps；后摄 video0 回归正常。已知：前+后摄同时 streaming 卡住；AWB 偏绿。
- **事故（已恢复）**：验证 isp5-first 次序时踩 sd->owner 悬挂 bug → `insmod` oops → 模块停在 COMING、只能 `systemctl reboot`；boot 分区是原厂 Android → 重启后回到 Android（本机 USB 重新接入后已用 adb 接回）。恢复：目标机 USB 接入后 `adb -s PECM30TEST000001 reboot bootloader` → `fastboot boot out/pecm30-isp5-20261218/boot3/normal.img`（#307 临时启动）。**恢复后已验证**：udev 按 OF alias 自动加载 imx355(mode_index=3)/mtk-camsv/mtk-isp5；开机次序为 camsv 先绑、isp5 再迁（正常）；`cam -l` 两台相机、viewfinder 40.7–40.9 fps；另行验证 isp5-first 装载次序、rmmod/insmod isp5 重载均不再 oops。
- 证据：`artifacts/pecm30-isp5-libcamera-20261218/`；详见相机计划 §3.55。

**2026-12-18 13:45 相机 M4-12g：sensor（imx355）实体并入 ISP5 media graph（/dev/media1）—— `/dev/video1` 的 SINK pad 已连到 sensor。**

- 一个 media entity 只能属于一个 media device：`mtk_isp5_notifier_bound()` 里把 sensor 实体（原属 camsv 的 /dev/media0）`media_device_unregister_entity()` 后 `media_device_register_entity(&isp->mdev)`，再 `media_create_pad_link(sensor:0 → video1:0, ENABLED)`（先建 IMGO link 让 libcamera simple pipeline 的 BFS 先到 video1）。`mtk_camsv_notifier_bound()` 加防护：实体不在 camsv->mdev 就不建 link。
- 实测：dmesg `moving sensor entity imx355 4-001a from MT6853 CAMSV to the ISP5 media graph`；media1 = mtk-isp5 + imx355(→video1 ENABLED)；media0 只剩 camsv + ov16a10；video1 抓帧 12,011,520 B、video0(camsv/ov16a10) 15,980,544 B 都 rc=0；rmmod/insmod 顺序重载后仍正确。
- 副作用：前摄从 camsv media0 消失，现有 libcamera camsv 路径只剩后摄。**下一步**：libcamera `simple.cpp` supportedDevices 加 `mtk-isp5` 并重建部署。
- 证据：`artifacts/pecm30-isp5-media-graph-20261218/`；详见相机计划 §3.54。

**2026-12-18 13:15 相机 M4-12f：YUVO 排查无果（节点默认关，`yuvo=0`）+ 修掉 CAM_A 卡死态（`CTL_SW_CTL` 软复位进 `hw_start`）。**

- YUVO（P1 direct YUV，`/dev/video3`）始终无 `RAW_INT2 bit4 (YUVO_DONE)`：修正上轮误读（`st[1]=4` 是 RRZO_DONE，不是 YUVO）；把 CTL_EN/CTL_EN2/CTL_EN3 所有 0 位单比特+组合全置仍无、INT2_EN bit4 使能也无；vendor 前摄预览快照根本没用 YUVO，无可回放 P1-YUV 配置 → 未解，节点改为默认不注册（模块参数 `yuvo`，默认 0；`yuvo=1` 才出 `/dev/video3`）。
- 意外发现：CTL_EN 扫描后 CAM_A 会卡死 —— `TG_VF_EN=1` 但无任何中断（`/proc/interrupts` 225 不涨、`TG_INTER_ST=0x105`、`TG_FRMSIZE_ST=0`），`rmmod/insmod` 也不恢复；对比 camsv+imx355 正常出帧证明传感器没问题。加 vendor `ISP_Reset()` 同序列 `mtk_isp5_sw_reset()`（`CTL_SW_CTL 0→1→等 bit1→4→0`，在 SENINF/PHY 回放后、CAM_A 回放前调用）→ 恢复：`/dev/video1` 连续 3 次 1 帧各 12,011,520 B、`rmmod/insmod` 后再抓也成功，`/dev/video2` 2 帧 9.6 MB 正常，`INTER` 回 0x103。模块 md5 `d5e168f2…`。
- 清理：删掉 `ctl_en_or/ctl_en2_or/ctl_en3_or` 三个诊断参数；`struct mtk_isp5_port` 加 `registered`（hw_start 各循环跳过未注册端口）。默认节点 `/dev/video1`(IMGO RG10) + `/dev/video2`(RRZO pRAA)。
- 仍未完成：YUVO（需 Android P1-YUV 快照）、libcamera 未接 ISP5、3A 仍用户态、后摄 ov16a10→CAM_A。下一步建议：libcamera `simple` pipeline 接 `mtk-isp5`（IMGO 已 unpacked）或 AE/AWB 进 IPA。
- 证据：`artifacts/pecm30-isp5-yuvo-20261218/`；详见相机计划 §3.53。

**2026-12-18 12:10 相机 M4-12e：IMGO 输出格式定案 —— `CTL_FMT_SEL` IMGO_FMT=13 得 10-bit unpacked，默认 `V4L2_PIX_FMT_SRGGB10`（RG10，bpl 6528）。**

- 实测 `CTL_FMT_SEL (0x48)` bits[8:4]（IMGO_FMT）：9=快照 le10 打包；**13=10-bit 数值、16-bit 容器（unpacked）**；12=8-bit 有效、14=12-bit、15=14-bit（同 16-bit 容器）；0=无 IMGO_DONE。
- 驱动新参数 `unpacked`（默认 1）：`hw_start` 把该字段写 13，IMGO 端口 fourcc 改 `V4L2_PIX_FMT_SRGGB10`、bpl 6528、sizeimage 12,011,520；`fill_fmt/enum_fmt/enum_framesizes` 全按 `port->pix.pixelformat`（修掉 s_fmt 回 pRAA 的旧硬编码）；`unpacked=0` 回旧 le10/pRAA 路径。RRZO 节点仍是 pRAA（le10）。
- 实测：IMGO RG10 10 帧 120,115,200 B 用时 347 ms（≥29 fps），逐帧 mean 75.0/四相一致；`isp5-photo` 自动识别 RG10 后 AE/AWB 复跑 lum=97.7、exp=1906 ag=674、AWB x2.221/x1.346（与 §3.50 le10 数值一致）；双路同时（RRZO 20 帧 + IMGO 5 帧）仍正常。
- 仍未完成：RRZO 仍 le10（libcamera 需 packing 或另寻 unpacked）、3A/YUV、libcamera 未接 ISP5、后摄 ov16a10→CAM_A。
- 证据：`artifacts/pecm30-isp5-rrzo-20261218/`、`out/pecm30-isp5-rrzo-20261218/`；详见相机计划 §3.52。

**2026-12-18 11:45 相机 M4-12d：ISP5 主线双输出 —— 新增 RRZO 2128×1200 第二 V4L2 节点 `/dev/video2`（与 IMGO 可同时流）。**

- `mtk-isp5.c` 重构为「每端口一个 `struct mtk_isp5_port`」：`/dev/video1`=IMGO（3264×1840，bpl 4080）+ `/dev/video2`=RRZO（2128×1200，bpl 4000，sizeimage 4,800,000）。第一个节点 `start_streaming` 启整套 pipeline，第二个只挂自己的 buffer；最后一个停才走完整 hw_stop（部分停止只把该端口 base 指到 drop buffer）。
- `hw_start` 一次 arm 两个 DMA 端口：`CTL_DMA_EN=0x5`（IMGO|RRZO）；`port_set_base()` 同步写 base、FH base(+0x2c)、sec base(+0x58)；**RRZO 的 FBC（0x0e08=0x8800）也要清 0**（否则是不可解的压缩流）；IRQ 新增 `RAW_INT2 bit2 = RRZO_DONE`，`TG_GBERR` 同时置两个端口的 skip_frame。
- 实测：单开 RRZO 3 帧 14,400,000 B（le10 解码 mean 140–145、四相正常、画面正常）；双路同时 RRZO 10 帧 + 插播 IMGO 3 帧、以及 IMGO 8 帧 + 插播 RRZO 3 帧都 rc=0 且逐帧非零；3 轮 IMGO/RRZO 交替 streamon-off 回归通过。模块 md5 `3476422c…`。
- 仍未完成：fourcc 仍为 `SRGGB10P` 占位（实际 MTK le10，接 libcamera 前要定）、无 3A/YUV、libcamera 未接 ISP5、后摄 ov16a10→CAM_A 未做。
- 证据：`artifacts/pecm30-isp5-rrzo-20261218/`、`out/pecm30-isp5-rrzo-20261218/`；脚本 `scripts/pecm30-isp5-rrzo-capture.sh`；详见相机计划 §3.51。

**2026-12-18 11:25 相机 M4-12c：ISP5 主线路径用户态 3A 拍照闭环 + 更正 IMGO 打包格式（MTK le10，非 MIPI SRGGB10P）。**

- 新工具 `work/isp5-photo.c`（`/dev/video1` + `/dev/v4l-subdev2` imx355）：连续帧 AE + 亮块灰世界 AWB + 双线性去马赛克 → PNG。实测 AE 30 帧收敛 lum=97.8/99.5，`exp=1906 ag=630`，AWB `R x2.209 B x1.337`，3264×1840 彩色 PNG 正常（两次复跑一致）。
- 更正：ISP5 IMGO 字节是 **MTK le10**（40-bit 小端位流）不是 V4L2 `SRGGB10P` 的 MIPI 打包（le10 解码梯度 5.8 vs MIPI 301.6；§3.49 的 png 已用 le10 重生成）。驱动 fourcc 仍是占位，接 libcamera 前要定：换 fourcc / 改 unpacked 16-bit / libcamera 加 packing。
- subdev 编号：imx355=`/dev/v4l-subdev2`、ov16a10=`/dev/v4l-subdev1`、dw9719=`/dev/v4l-subdev0`。
- 证据：`artifacts/pecm30-isp5-ae-20261218/`、`out/pecm30-isp5-ae-20261218/`；详见相机计划 §3.50。

**2026-12-18 11:10 相机 M4-12b：ISP5.0 主线 V4L2 收帧打通 —— `/dev/video1` 前摄 3264×1840 packed RAW10 多帧连续（单帧→多帧根因 FBC queue 模式修复 + TG 启动顺序修复）。**

- 驱动 `mtk-isp5.c` 增加 V4L2 video node + vb2-dma-contig：`V4L2_PIX_FMT_SRGGB10P` 3264×1840（bpl 4080、sizeimage 7,507,200）、`start_streaming` 走 SMI+SENINF/PHY+CAM_A 回放 → `imgo_set` → DB toggle → TG start，IRQ 在 IMGO_DONE 交帧并把下一 buffer DMA 写入 `IMGO_BASE_ADDR`（空队列写 drop buffer）；`stop_streaming` 按 TG→DMA→larb16  drain 顺序。
- 多帧只出 1 帧的根因：快照的 `FBC_IMGO_CTL1=0x8800`（FBC_EN + **FBC_MODE=1 队列模式**）使硬件只让 WCNT≤RCNT 的帧写入，`FBC_CNT=1` 用完后全丢；原厂由 HAL `updateFBCModule` 通过 CQ 对 CAM_A+0x64 每帧置位补计数，主线 direct mode 没这条路径 → 驱动在回放后清 `FBC_IMGO_CTL1=0` 关掉 FBC（每帧由 IRQ 重写 base）。
- 首帧全 0：第一拍 `RAW_INT_STATUS=0x61` 含 `TG_GBERR_ST(bit5)`（sensor 先出流再开 TG → 抓半帧）→ 改成先 `hw_start()` 开 TG 再 `s_stream(1)`；重开流时偶发 GBERR 再兜底：IRQ 见 GBERR 跳过该帧、同一 active buffer 留给下一帧。同模块连续 3 次 streamon/off，逐帧非零。
- 实测：5 帧 37,536,000 B / 10 帧 75,072,000 B / 连续两轮 10 帧均无 hang，逐帧非零，帧间隔约 24 ms（`--stream-to` 写盘慢时由 drop buffer 吸收）。
- 镜像 `out/pecm30-isp5-20261218/boot3/normal.img`（sha `029b6d56…`，kernel #307 `556a75d4…`，real DTB `6e5dbd4c…`，fastboot boot 临时启动）；模块 `mtk-isp5.ko` md5 `e7b5a87f…`；脚本 `scripts/pecm30-isp5-capture.sh`。
- 证据：`artifacts/pecm30-isp5-20261218/`（`mtk-isp5.c`、`mtk-isp5.ko`、`boot3-normal.json`、`isp5-multiframe-dmesg.txt`、`isp5-multiframe-f0.png`、`isp5-multiframe-f1.png`、`pecm30-isp5-capture.sh`）与 `out/pecm30-isp5-20261218/isp5-exp{1,4,6}.raw`；详见相机计划 §3.49。
- 仍未完成：ISP5 3A/RRZO/YUV、libcamera 接 ISP5、后摄走 CAM_A、SENINF/PHY/CAM_A 快照回放主线化（无 CQ/DB）。

**2026-12-18 10:35 相机 M4-12a：ISP5.0 主线化准备 —— PM 域/时钟/DT 补齐 + `mtk-isp5` 平台驱动骨架 probe 成功。**

- 电源域：`mt6853-pm-domains.h` 新增 ISP（BIT12、0x330、MM_2 bit8/9 bus prot）与 ISP2（BIT13、0x334）；枚举 6..13 补齐。
- 时钟：`clk-mt6853-cam.c` 新增 CAMSYS_RAWA/RAWB 门控（LARBX/CAM/CAMTG，父 `cam_ck`）；`mt6853.dtsi` 新增 `camsys_rawa@1a04f000` / `camsys_rawb@1a06f000` 及 spm 的 ISP/ISP2 子域。
- DT：新增 `cam1: isp@1a030000` / `cam2: isp@1a050000`（compatible `mediatek,mt6853-isp5`，reg 0x10000 = outer+inner 0x8000，GIC_SPI 320/321，clocks + power-domains 齐全），pecm30.dts 启用。
- 新驱动 `drivers/media/platform/mediatek/isp/mtk-isp5.c`（`CONFIG_VIDEO_MTK_ISP5`）：platform driver，映射 outer/inner、clk_bulk、irq、runtime PM；probe 读 `CTL_MISC=0x80000070` 与诊断模块 pre-replay 值一致（内外视图均同），两个实例 `irq 225/226` 注册成功；`rmmod` 干净。**尚无 V4L2 节点/收帧**（下一步）。
- 镜像：`out/pecm30-isp5-20261218/boot2/normal.img`（sha `bcb0c9b1…`，DTB `cbb133c9…`，Image `556a75d4…`；fastboot boot 临时启动 #307，未刷分区）；模块 `mtk-isp5.ko` md5 `b48440b9…`（`linux/out/second` 编译，需先 `make syncconfig` 使 `CONFIG_VIDEO_MTK_ISP5=m` 进 auto.conf）。
- 证据：`artifacts/pecm30-isp5-20261218/`；详见相机计划 §3.48。

**2026-12-18 00:05 相机 M4-11：修掉后摄周期性掉帧（EGL RG88→GR88 零拷贝导入）与前摄彩条（camsv 非一致缓存 flush）；UI 拍照/切镜头回归通过。**
- 后摄掉帧根因：Panfrost 拒绝 `DRM_FORMAT_RG88`（EGL_BAD_ALLOC）→ libcamera 回退 CPU mmap + glTexImage2D（~14 ms/帧）→ 周期性掉帧。`egl.cpp` `GL_RG` 分支改 `DRM_FORMAT_GR88`（Panfrost 接受，字节语义相同：byte0→.r、byte1→.g），输入零拷贝（IN-CACHE miss(import) ~0.3 ms，无 SLOWPATH）。
- 前摄彩条根因：camsv 队列 `V4L2_MEMORY_FLAG_NON_COHERENT`（cached MMAP），`mtk_camsv_buf_finish()` 的 `>>4 & 0x3ff` CPU 写入后未做 cache clean → GPU dma-buf 导入读到旧数据（前摄 1.8 MB 帧最明显）。`buf_finish` 末尾加 `dma_sync_single_for_device(..., DMA_FROM_DEVICE)`（不能改回 coherent：后摄 120 帧会掉到 ~1.8 fps）。
- 回归：后摄 `cam -c 1 --capture=120` 119 帧 **30.01 fps 无掉帧**；前摄 `cam -c 2 --capture=60` 60 帧 **30.03 fps**；前后摄图正常（qc-front-cacheflush.png / rear-gr88.png）。
- UI：唤醒屏幕后实测——预览正常、切镜头（dmesg 切 imx355/ov16a10）往返正常；拍照延迟 前 0.28 s（image_0016，956×720 291 KB q85 5 帧平均）/ 后 0.47 s（image_0017，1106×720）；此前截图里的“Camera not available”是 DPMS 黑屏期 KWin 返回的旧帧（时钟停在 14:32），不是真实状态。注意切镜头按钮现约在截图 (1354,761)（注入 (709,609)），旧坐标 (1247,739) 会点到快门右缘误拍。
- 失败实验已回滚：camsv 打包 RAW10（CSI2P）帧率好但字节非有效 CSI2P、图像竖彩条，PAK 配置未解 → 回到 unpacked。
- 顺带修掉 plasma-camera `setActive(true)` 状态机潜在缺陷（Ready 时误调 `startCamera()` 导致 stop→start 永远起不来），改调 `startCameraInternal()`；重编安装 `/usr/bin/plasma-camera` md5 `bd3ad78c…`（备份 `/home/alarm/m4-11/backup-plasma-camera-20261217-m4-10.bin`），重启后预览/拍照正常（image_0018，0.37 s）。
- 证据：`artifacts/pecm30-camera-20261217/m4-11/{camsv-cacheflush.diff,libcamera-egl-gr88.diff,rear120-clean.log,front60-clean.log,qc-front-cacheflush.png,ui-now.png,ui-front2.png,ui-shutter-photo-rear-0017.jpg,ui-shutter-photo-front-0016.jpg}`；详见相机计划 §3.47。

**2026-12-17 22:10 相机 M4-10：plasma-camera 静帧 5 帧平均降噪 + JPEG q50→q85（已装 /usr/bin/plasma-camera）。**
- 根因：静帧连采 5 帧但 `processCaptureImage()` 只用 `frames.head()`；JPEG 固定 q50。
- 改动：5 帧转 RGBX8888 逐像素平均后再出图；JPEG 质量 85；自编译二进制安装到 `/usr/bin/plasma-camera`（原包备份 `/home/alarm/m4-8/backup-plasma-camera-20261217.bin`，新 md5 `6f973f19…`）。
- 实测（同场景 q85 对照）：平坦区高通残差 std 3.66→2.94（约 -20%），整图 Laplacian 35.5→32.5；文件 65–75 KB→150–160 KB；拍照延迟仍 ~0.2 s。`image_0012.jpg` 为安装后二进制所拍（日志 `still capture frames: 5`）。
- 证据：`artifacts/pecm30-camera-20261217/m4-9/{plasma-camera-still-avg-q85.diff,test-0010.jpg,test-0011.jpg,photo-front-0012-avg-q85-installed.jpg,ui-final-installed.png}`；详见相机计划 §3.46。

**2026-12-17 21:55 相机 M4-9：plasma-camera UI 复测 —— 会话环境修复图标白块；切镜头/拍照复测。**
- 图标白块根因：SSH 直接启动 plasma-camera 时缺 `XDG_CURRENT_DESKTOP=KDE`/`QT_QPA_PLATFORMTHEME=KDE`/`QT_QUICK_CONTROLS_STYLE=org.kde.breeze`，Breeze symbolic 图标被渲染成纯白块；带上与 plasmashell 相同的会话环境后全部正常（`launch-pc.sh` 已更新）。**不是图标主题缺失**，不需要改 QML。
- 踩坑：`qdbus6 org.kde.KWin /KWin queryWindowInfo` 是交互式窗口拾取（抓输入等待点击），无人值守调用会把画面卡在旧帧；注入 ESC 退出后恢复。不要在不交互时调用。
- 复测（正确会话环境）：切镜头按钮（注入 (755,604)，对应屏幕 (1343,740)）可切 ov16a10↔imx355；拍照正常；首次 tap 只唤醒黑屏。
- 仍待解：前摄噪声大（室内 AGC 顶到 exposure 33 ms + gain 8.46x；无 sensor 标定 yaml / 无降噪；5 帧 still capture 只用 frames.head() 未平均；JPEG q50）；后摄周期性掉帧；录像不可用。下一步：5 帧平均 + JPEG q85。
- 证据：`artifacts/pecm30-camera-20261217/m4-9/{ui-after-esc.png,ui-cur7.png,ui-sessionenv3.png}`。

**2026-12-17 21:40 相机 M4-8：前摄 30 fps + AGC 提速 + camsv 非一致缓存/64-bit SWAR + cam0_cma reusable。**
- `imx355.c`：1284×720/1280×720 `.fll_def` 1306→5224（120→30 fps，最大曝光 8.3→33 ms），室内噪声明显下降（模块 sha `907fc938…`）。
- libcamera simple IPA `agc.cpp`：`kExpProportionalGain` 0.04→0.20、`kExpMaxStep` 0.15→0.40（冷启动 3–4 帧收敛）；`ipa_soft_simple.so` sha `b3874338…`。
- `mtk-camsv.c`：`buf_finish` 的 `>>4` 改 64-bit SWAR（`(w>>4)&0x03ff03ff03ff03ffULL`），MMAP 队列 `allow_cache_hints=1` + `V4L2_MEMORY_FLAG_NON_COHERENT`（模块 sha `369e4bfd…`）。
- `mt6853-pecm30.dts`：`cam0_cma` 去 `no-map` + `reusable`（256 MB 设备专属 CMA）；libcamera dma-buf CMA heap 失败回退 system heap。
- 实测：前摄 `cam -c 1` 30.03 fps、Debayer 9.86 ms/帧；后摄 `cam -c 2` 多数 30 fps 但有周期性 10/15 fps 单帧；UI 拍照延迟前 0.17–0.20 s / 后 0.39 s（之前 7–11 s）；前摄样张 mean≈[143,150,152]。
- 镜像 `out/pecm30-camera-front-20261217/boot-cma1/normal.img`（sha `99c931a5…`，real DTB `f542cdaa…`，临时 fastboot boot）。
- 详见 `docs/pecm30-camera-plan-20261214.md` §3.44；证据 `artifacts/pecm30-camera-20261217/m4-9/`。

**2026-12-17 17:55 相机 M4-7b：plasma-camera UI 验收 —— 触摸注入实测拍照 / 录像 / UI 内切镜头。**
- 触摸注入 `work/uinput_tap.py`（设备 `/home/alarm/uinput_tap.py`，纯 ctypes 写 `/dev/uinput`，不需要 python-evdev）：必须设 `INPUT_PROP_DIRECT`，否则 udev 判成 `ID_INPUT_TOUCHPAD`、KWin 按触控板处理，点击无效；`ABS_MT_*` + `BTN_TOUCH`，abs 范围取当前模式原生分辨率。两个坑：内核 `struct uinput_setup` 是 `id` 在前 `name` 在后（写反名字会变成 "ap"）；`UI_DEV_CREATE` 是 `_IO('U',1)`，带 direction 位会 EINVAL。
- 坐标映射（KWin 6 `Connection::devicePointToGlobalPosition`，摘录 `work/kwin-libinput-connection-20261217.cpp`）：rotation=8（KScreen right → `OutputTransform::Rotate270`，逻辑 1200×540 / 原生 2400×1080）时，注入归一化 (nx,ny) 落在截图 (X,Y)=(ny·2400, (1−nx)·1080)；要点截图 (X,Y) 需注入 (2400·(1−Y/1080), 1080·X/2400)。临时 `kscreen-doctor output.DSI-1.rotation.none`（竖屏 1080×2400）时是 1:1；测完已恢复 rotation 8。
- 实测（`/usr/bin/plasma-camera` 26.12.0）：
  - **拍照可用**：Photo 模式点快门 → `Took a photo` → 约 7–11 s 后 `saving image to /home/alarm/Pictures/image_0001.jpg`（后摄 **1106×720**、59 KB、JPEG q50），画面正常；UI 切到前摄再拍 → `image_0002.jpg`（前摄 **956×720**、120 KB）。刚切镜头后立刻拍有一次 `Could not save to file … No such file or directory`，重试即成功。
  - **录像能出文件但未达可用**：Video 模式点紫钮开始/停止 → `/home/alarm/Videos/video_0001.mp4`（300 KB，13.92 s，1106×720 H.264 High 4:4:4 Predictive yuv444p 13.65 fps，**无音轨**）。录制中 UI 有计时（00:00:06）并弹 `The video encoder is struggling to keep up…`（framesDropped 提示），日志反复 `Failed to write packet to file: Invalid argument`，主机 ffmpeg 解出 `missing reference picture / non-monotonic dts`；停录后 `"No HW decoder found"`（预览缩略图解码）；抽 5 s 帧内容正常。
  - **UI 内切镜头可用**：点快门右侧切换按钮（白色方块占位图标，中心约截图 (1247,739)）→ journal `Using camera: ".../ov16a10@36"` / `Setting camera to ".../imx355@1a"`，来回两次前后摄预览均正常。
  - 截图提速：`work/shotraw.py`（KWin ScreenShot2 写原始 XRGB，主机 `convert_shot.py` 转 PNG）1.4 s，原 `shot.py` 逐像素转换 14 s。
- 证据：`artifacts/pecm30-camera-20261217/plasma-camera-ui-test-20261217.log`、`artifacts/pecm30-camera-20261217/{uinput_tap.py,shotraw.py,convert_shot.py}`、`out/plasma-camera-20261217/ui/`（ui-01…ui-12 截图、`shutter-photo-0001.jpg`、`shutter-photo-0002-front.jpg`、`video_0001.mp4`、`video-frame-5s.png`）。测试后已退出 plasma-camera；设备保留 `~/Pictures/image_0001.jpg`、`image_0002.jpg`、`~/Videos/video_0001.mp4`。
- 未完成：录像时间戳/丢包、拍照 7–11 s 延迟、无录音音轨、图标主题缺 `circular-arrow-shape` 等（按钮显示白块但不影响点击）、AF/闪光灯/ISP5.0 主线化（同 M4-7）。

**2026-12-17 17:50 相机 M4-7：libcamera 简单管线 + software ISP 接入 —— `cam` 前后摄彩色抓帧、Plasma Camera 实时预览实测。**
- libcamera 0.7.2 本地补丁（`artifacts/pecm30-camera-20261217/libcamera/libcamera-0.7.2-pecm30.patch`，5 个文件）：
  1) `pipeline/simple/simple.cpp`：`supportedDevices` 加 `{ "mtk-camsv", {}, true }` 启用 software ISP；默认 processed 流尺寸上限 1280×720（否则默认按 sensor 全分辨率申请 32 MB 帧缓冲）。
  2) `ipa/libipa/camera_sensor_helper.cpp` + `sensor/camera_sensor_properties.cpp`：新增 imx355（gain=1024/(1024-val)）与 ov16a10（gain=val/256）增益模型与静态属性。
  3) `dma_buf_allocator.cpp`：CMA heap 分配失败时回退 `/dev/dma_heap/system`。
  4) `software_isp/swstats_cpu.cpp`：像素钳位到格式范围（偶发 >1023 异常值会触发 `std::array<unsigned int,64>` 越界断言 → SIGABRT）。
  5) 内核：`ov16a10.c` 补只读 HBLANK 控件（libcamera 必需）；`mtk-camsv.c` `CAMSV_IMGO_XSIZE` 由 `stride-1` 改 `w*2-1`（stride 16 字节对齐时 820x616/1300x736 等模式 DMA 不出帧）。
- 设备端：`libcamera 0.7.2` 自编译覆盖 `/usr/lib/libcamera*`、`/usr/bin/cam`、IPA soft 插件（**不要再用 `pacman -S libcamera` 覆盖**）；`/etc/modules-load.d/70-dmabuf-heaps.conf`（system_heap/cma_heap）+ `/etc/udev/rules.d/99-dma-heap.rules`（`SUBSYSTEM=="dma_heap", MODE="0666"`）持久化 dma-buf heaps。已装 `plasma-camera 26.12.0`（Arch 包）。
- 实测：`cam -l` 见 imx355/ov16a10；`cam -c 1` 默认 956×720 彩色（前摄）、`cam -c 2` 1106×720（后摄），前摄指定 1920×1080（1924×1080 模式）也成功；`plasma-camera` 实时预览前摄（默认）与后摄（`~/.config/plasmacamerarc` 写 `cameraDeviceId` 切换）均出图（`out/plasma-camera-20261217/shot8.png`、`shot11.png`）。
- 未验收：plasma-camera 拍照/录像（需点按快门）、UI 内切镜头、自动对焦、闪光灯、音频录制（`No audio devices found for recording`）；后摄仅 4608×2992 单模式，软件 ISP 输入 27.6 MB/帧（约 6 fps，CPU 重），前摄默认走 1280×720 binning 模式；3A 用 `uncalibrated.yaml`，偏绿偏暗待调。
- 证据：`artifacts/pecm30-camera-20261217/libcamera/`、`out/plasma-camera-20261217/`。

**2026-12-17 17:35 相机 M4-6：camsv 支持 RG10/BG10 双 fourcc（Bayer 语义与 sensor mbus code 对齐）。**
- `mtk-camsv.c`：`enum_fmt` 出 RG10/BG10；`fill_fmt` 二者皆可（其它回落 RG10）；`start_streaming` 按 pixfmt 传 `MEDIA_BUS_FMT_SBGGR10_1X10`(0x3007) 或 `SRGGB10_1X10`(0x300f)；`m4-photo --bayer bggr` 现在直接 S_FMT `BG10`。模块 sha `74b5fd79…`。
- 实测：`--list-formats` → RG10/BG10；后摄 BG10 → dmesg code 0x3007，AE 收敛 lum=62.8，彩照自然；前摄 RG10 → code 0x300f，正常。
- **坑**：subdev 编号每次启动会变（0/1/2 在 dw9719/imx355/ov16a10 间重排），必须按 ctrl 范围识别（ov16a10 gain 256..3840；imx355 0..960；dw9719 focus_absolute）。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.41；证据 `artifacts/pecm30-camera-20261217/format-bggr-rear5.txt`、`out/pecm30-camera-rear-20261217/rear_shot_bg10.png`。

**2026-12-17 17:00 相机 M4-5：后摄 AF VCM（DW9718TAF）主线化 —— 主线 `dw9719.c` + camsv lens 绑定 + `focus_absolute` 实测。**
- DTS：`&i2c2` 加 `camera_main_af: dw9718s@c`（`dongwoon,dw9718s`，`vdd-supply=<&mt6360_ldo5>` VMCH 3.5 V）+ `&camsv3 { lens = <&camera_main_af>; }`；`linux/out/second/.config` 开 `CONFIG_VIDEO_DW9719=m`（改后须 `syncconfig`）。
- `mtk-camsv.c`：notifier 加 lens fwnode，`bound` 时 `MEDIA_ENT_F_LENS` 只注册 devnode 不进 sensors[]；新 `/dev/v4l-subdev2`=`dw9719 2-000c`，`focus_absolute 0..1023`。
- 实测（暗室，固定 exp/gain，扫描时持有 subdev fd 防 autosuspend 降 DAC）：0→1023 锐度 grad 28.36→26.54、var 2031→1832 单调下降，回 0 恢复 2036；与 §3.27 诊断模块 DAC 扫描同方向（0 最锐）。`Error writing reg 0x0000: -6` 是 power_up jiggle 预期首写。
- 新 boot 镜像 `out/pecm30-camera-rear-20261217/boot-rear5.img`（DTB `ca2ae111…`，output `39fd395b…`）。下一步：对比度 AF 搜索（需亮场景靶面）、camsv BGGR 语义、CMA 缩容、ISP5.0 CAM_A 主线化。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.40；证据 `artifacts/pecm30-camera-20261217/af-sweep-rear5.txt`。

**2026-12-17 16:00 相机 M4-4：后摄 OV16A10 彩色拍照闭环（AE + 灰世界 AWB + BGGR 去马赛克 → PNG）。**
- `work/m4-photo.c`（设备 `/home/alarm/m4-photo3.c`/`m4-photo3`）加 `--width/--height/--subdev/--bayer rggb|bggr`；曝光/增益范围用 `VIDIOC_QUERYCTRL` 读取并自动切换 ov16a10 线性增益（val/256，256..3840）；BGGR 时 CFA 相位整体翻转（等效 site^3），AWB/通道增益/去马赛克一致处理。
- 注意 subdev 编号：`/dev/v4l-subdev0`=ov16a10（exp 8..3912、gain 256..3840）、`/dev/v4l-subdev1`=imx355（exp 1..2605、gain 0..960）。
- 后摄实测（4608×2992）：AE `exp=3912 ag=352→1179` ~0.5 s 收敛 lum=98.2；AWB `R x2.368 B x1.298`、`G p99.5=319`；彩色 PNG 颜色自然；同 raw 按 RGGB 渲染会 R/B 互换（确认 BGGR）。前摄回归（imx355 RGGB，3264×2448）`exp=2605 ag=529` 收敛 lum=97.1，正常。
- 下一步：后摄 AF（DW9718TAF → i2c2 0x0c）、camsv 改 BGGR 语义、AWB 进阶、ISP5.0 CAM_A 主线化。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.39；证据 `artifacts/pecm30-camera-20261217/m4-photo3-rear.log`、`out/pecm30-camera-rear-20261217/`。

**2026-12-17 15:45 相机 M4-3：后摄 OV16A10 主线 V4L2 驱动接入 + 多缓冲回归修复（DB_EN=0）。**
- 新增 `linux/drivers/media/i2c/ov16a10.c`（`ovti,ov16a10`，i2c2 0x36，4608×2992 slim 单模式，exposure/vblank/analogue_gain/link_frequency 四个 ctrl，BGGR）；DTS 新增 `cam0_vcama`（GPIO53）、`cam0_pins`、`ov16a10@36`、`&camsv3` 双 endpoint + `cam0_cma`（256 MiB @0x64000000）；`mtk-camsv.c` 改多 sensor（`sensors[]` + `sensor_name` 参数，rear 走 seninf5/PHY rear replay 表，`devm_of_reserved_mem_device_init()`）。
- **多缓冲回归**：后摄接入后回到 boot4 复测时前/后摄都只剩 buffer 0 有数据（旧 v30/v32 模块同样复现）。单变量定位：开流后清 `MODULE_EN.DB_EN`(bit30) 后 `IMGO_BASE_ADDR` 直写立即生效 → **前摄 3×20 帧、后摄 8 帧除偶发首帧外全有效**；`DB_EN=1` 时 base 写只进 shadow、等 DB_LOAD 提交，跟每帧 PASS1_DON 换 base 对不齐（0x2c=0x11 之前只是凑巧对上）。修复模块 sha `10053beb…`，已装 `/lib/modules/…/mtk-camsv.ko`。
- 后摄实测（boot-rear4 DTB）：两个 sensor 均绑定；`using sensor ov16a10 (rear=1)`，seninf5 pktcnt 非零，`v4l2-ctl` 4608×2992 `--stream-mmap=4` 4/8 帧有效（stride 5760，17,233,920 B/帧），解码画面正常（`rear5-f1.png`）。
- 坑：sysfs 写 `sensor_name` 不要带换行（`printf … | tee` 或 insmod 传参），否则回退 imx355、4608×2992 被 clamp 成 3280×2464 → 无帧挂住。
- 下一步：`m4-ae/m4-photo` 加 `--width/--height/--subdev/--bayer` 做后摄 AE/AWB/去马赛克（BGGR）彩照；后摄 AF（DW9718TAF）；ISP5.0 CAM_A 主线化。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.38；证据 `artifacts/pecm30-camera-20261217/`、`out/pecm30-camera-rear-20261217/`。

**2026-12-17 13:35 相机 M4-2f：设备端拍照闭环（`m4-photo`：AE → 取帧 → AWB → 去马赛克 → PNG）。**
- `work/m4-photo.c`（设备 `/home/alarm/m4-photo`，`gcc -O2 -o m4-photo m4-photo.c -lm -lpng`）：复用 m4-ae 的连续帧 AE（`stable>=2` 即抓帧），随后亮块灰世界 AWB（2×2 block、top 20%）→ 双线性去马赛克（RGGB）→ p99.5 拉伸 + gamma 1/2.2 → libpng 输出彩色 PNG；支持 `--rawfile`、`--awb gray|off`、`--gain-r/--gain-b`、`--render`（离线重渲染）。
- 实测 `m4-photo --out shot3.png --rawfile shot3.raw --frames 60`：f04 lum=105.7→ag=179，f08 收敛 lum=102.7，f09 抓帧；AWB R x1.836 B x1.270；PNG 3264×2448；全程 ~0.7 s。样张 `out/pecm30-m4e-20261217/shot3.png`（自然、无偏色无棋盘）。与主机 Python 原型 `work/m4-photo.py` 通道均值对照 R/G/B 77.8/85.2/83.3 vs 80.7/85.2/84.7。
- 踩坑：先减黑电平再乘增益；增益后不裁 1023；tone LUT 索引方向；AWB 采样必须按 2×2 block（逐采样阈值会把 R/G/B 采到不同区域 → 增益反了）。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.37；证据 `artifacts/pecm30-camera-20261216/m4-2f-photo-device.txt`。

**2026-12-17 01:20 相机 M4-2e：用户态连续帧 AE 原型 + 帧完成时序修正（头几帧 0/半帧根因）。**
- `work/m4-ae.c`（设备 `/home/alarm/m4-ae`）：4 个 mmap buffer 连续收帧 + `/dev/v4l-subdev0` 流中写 exposure/analogue_gain；MTK packed RAW10 采样统计；AE `ratio=(target/lum)^0.7` 限幅、先曝光后增益、settle 3 帧。target 20 从 400/0 起 ~4 步收敛 lum=19.4（exp 2605 ag 748）；到极限会打印 `AE at limit`（暗室 target 100 到不了，非 bug）。
- 根因：完成事件比 DMA 落地**早一个帧周期**（`--trace` 实测 qmean 以 ~2.1/ms 线性上升，age≈34 ms 才满；即事件 N 交出的 buffer 到事件 N+1 才写完）。v32 修：新增 `done_pending`，完成后移一个 PASS1 周期 → **100 帧坏帧 0**（开流前 4 帧也有效）；控制生效延迟由 ~5 帧降到 ~2 帧。
- 另：mt6853 CAMSV 无 `IMGO_DONE` 位（bit20 探针无反应）；sw/pass1 中断拆分（v30）保留，两位同一次中断 `0x1800`。
- 模块 v32 sha `cb10b97f…` 已装 `/lib/modules/…/mtk-camsv.ko`。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.36；证据 `artifacts/pecm30-camera-20261216/m4-2e-ae-converge-v32.txt`、`m4-2e-swpass1.dmesg`。

**2026-12-17 00:45 相机 M4-2d：sensor subdev `/dev/v4l-subdev0` 出现，曝光/增益用户态可控。**
- `mtk_camsv_notifier_bound()` 调 `v4l2_device_register_subdev_nodes()`；控制项：exposure/analogue_gain/digital_gain/vblank/hflip/vflip/test_pattern。
- 实测 exposure 100→mean 67.9、400→76.6；analogue_gain 0→80.7、960→88.7（exposure 固定 400）。
- 模块 sha `ab0826a4…`，已装 `/lib/modules/…/mtk-camsv.ko`。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.35。

**2026-12-17 00:20 相机 M4-2c：主线 `mtk-camsv` 多帧 DMA base 轮转打通（每帧写 `IMGO_FBC 0x2c=0x11`）。**
- 根因：mt6853 CAMSV 写完 `IMGO_BASE_ADDR` 后**还要写 `IMGO_FBC`(0x2c)=0x11**（FBC enqueue）下一帧才取用新 base；来自 isp6s 主线 camsv 驱动（`work/ref-isp6s-camsv/`，其 `mtk_camsv_update_buffers_add`）。同时澄清 `0x800`/`0x804` = `DMA_FH_EN`/`IMGO_FH_BASE_ADDR`（帧头），不是 base 镜像。
- 之前 DB 路线（DB_LOAD_SRC、DCIF MASK_DB_LOAD、DB_LOAD_FORCE、DB_LOAD_ERR）全部无效/相位敏感，已放弃。
- 实测（final 模块 sha `48123563…`，已装 `/lib/modules/…/mtk-camsv.ko`，`modprobe mtk_camsv` 后可用）：8/16/60 帧连续全有效，3 次 streamon-off 各 4 帧全有效；最小集 = 写 0x420 + 0x2c=0x11。
- 驱动已清理全部实验参数（只留 `debug`），并去掉 `hw_start` 里重复的 `seninf_start`；`INT_EN` 仍屏蔽 IMGO_ERR/OVERRUN（打开 = 4 帧 22.9 万次中断风暴；isp6s 主线也不使能这两 bit）。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.34；证据 `artifacts/pecm30-camera-20261216/m4-2c-camsv-multiframe.dmesg`、`out/pecm30-m4-20261216/v23-*.raw`。

**2026-12-16 23:50 相机 M4-2b：主线 `mtk-camsv` V4L2 驱动能收帧（无门控 hack）；多帧 base 轮转未解决（进行中）。**
- `mtk-camsv.c` 重写（约 900 行）+ 新 `mt6853-camsv-tables.h`（seninf/PHY/CAMSV/SMI/larb 回放表）；async notifier 绑 imx355；vb2 dma-contig `SRGGB10` 3264×2448；IRQ `PASS1_DON` → buffer done + 下一帧 base；无 buffer 时 drop DMA。
- **关键修正**：CAMSV3 时钟门是 `CLK_CAM_M_CAMSV1`（camsys_main bit10，vendor `CAMSYS_CAMSV0_CGPDN`），不是 `CLK_CAM_M_CAMSV3`(bit12)；改对后寄存器/中断/收帧都正常，`gate_mask` hack 已删。DTB `159e7aae…` + `out/pecm30-m4-20261216/boot4/normal.img`。
- 实测：`v4l2-ctl --stream-mmap --stream-count=1` → 9987840 B，解 PNG 正常（`m4c-1.png`）；连续 streamon/streamoff 3 次正常。
- **未解决**：多帧只有第 1 帧有数据（`frame_done` 写的 base 因 DB_EN 影子不生效）；`frame_mode=1`（写后 db toggle）2 帧可出但引发 IMGO_ERR 中断风暴；`frame_mode=2`（SOF 提交）导致中断风暴锁死设备（SSH/ACM 均不可达，需人工重启）。已加 `mask_err=1` 屏蔽 bit16/17。下一步 `frame_mode=3`（start 后清 DB_EN）或换提交时序。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.33；证据 `artifacts/pecm30-camera-20261216/m4-2b-camsv-capture.txt`、`out/pecm30-m4-20261216/{boot4,m4c-1.png}`。

**2026-12-16 23:05 相机 M4-2a：CAMSV3 主线 V4L2 驱动骨架（probe + `/dev/video0` + vb2 队列；还不收帧）。**
- 新 `drivers/media/platform/mediatek/camsv/`（`CONFIG_VIDEO_MTK_CAMSV`，`mtk-camsv.c`）；`mt6853.dtsi` 加 `camsv@1a092000`（IRQ 327、camsys_main 3 路门控、CAM 电源域），板级 `&camsv3 ok`。
- #306 + `out/pecm30-m4-20261216/boot2/normal.img` 实机：开机 modalias 自动加载 → `MT6853 CAMSV capture device registered (/dev/video0)`；`v4l2-ctl --list-formats` 得 `BG10`；`--stream-mmap` → `VIDIOC_STREAMON -ENOTSUPP(524)`（未实现，无 Oops）。
- 坑已修：`q->drv_priv` 必须设（否则 REQBUFS Oops）；`start_streaming` 失败要先 `vb2_buffer_done(...QUEUED)` 归还 buffer。
- 下一步：SENINF/CSI-2 + CAMSV IMGO 编程/中断收发（M4-2b）。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.32；证据 `artifacts/pecm30-camera-20261216/m4-2a-camsv-probe.txt`。

**2026-12-16 22:50 相机 M4-1：主线 V4L2 起步——前摄 IMX355 用主线 `imx355.c` 驱动 probe 成功（还没有 V4L2 收帧驱动）。**
- `mt6853-pecm30.dts` 新增：`cam1_pins`（GPIO52=CMMCLK3、GPIO60=GPIO）、`mt6360 ldo2` label、`&i2c4` 下 `imx355@1a`（`clocks=<&topckgen CLK_TOP_CAMTG4>`+assigned-clocks→univpll_192m_d8(24M)、`avdd=VTP`、`dvdd=vcn13`、`dovdd=vcamio`、`reset-gpios=<&pio 60 GPIO_ACTIVE_LOW>`、endpoint 4-lane `link-frequencies=360000000`、`bus-type=CSI2_DPHY`）；DTB 用 `out/pecm30-ims-early-20261213/kbuild`（#306 的 O=）编。
- 镜像 `out/pecm30-m4-20261216/boot1/normal.img`（内核不变 e9bba6e0…、DTB 4f7047e1…）`fastboot boot` 临时启动；`CONFIG_VIDEO_IMX355=m` 编出的 `imx355.ko` 装入 `/lib/modules/<ver>/.../i2c/` 后 `modprobe imx355`：`4-001a` 绑定 `imx355` 成功、probe 走完 power_on（clk + 3 路 regulator + reset 释放）→ `identify_module()` 读 ID 通过 → `v4l2_async_register_subdev_sensor()` → `runtime_status=suspended`；unbind/bind 一次复测仍成功。
- 没有 `/dev/video*`/media device 属预期（还没有 seninf/camsv 主线 bridge）；`cam_m_camtg` 门控目前只靠 `clk_ignore_unused` 保持，正式链路待补。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.31；证据 `artifacts/pecm30-camera-20261216/m4-1-imx355-probe.txt`、`out/pecm30-m4-20261216/boot1/normal.json`。

**2026-12-16 23:15 相机 M3 端到端：一次 insmod 走完 AE→AF→AWB→IMGO 出样张；AWB 暗块门限。**
- `e2e_photo_20261216.py`：`ae_frames=5 ae_target=6000 af_search=1 awb_frames=1 dump_path=...` 单次 insmod → AE 9952→6048(it1, shutter 1234) 收敛、AF 512→**304**(m=116084)、IMGO 整帧、AAO 75408、tg=0 dd=0x101；`sw_isp_photo_20261216.py` 出 `e2e.png`（电脑/键盘清晰）。
- `e2e3`（ae_target=12000）：AE 9806→12057，AWB gR=0x5c5 gB=0x27d，AF 304。
- AWB 门限：默认 `awb_dark_min=8` 在 mean G≈33 时把暗块全纳入 → gR=0x6ce（偏）；`awb_dark_min=60` → gR=0x570 gB=0x2c2，与用户态 AAO 估计 2.719/1.383 一致。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.30；证据 `e2e_photo_20261216.py`、`e2e*.raw/png`、`cases-e2e1..4.log`。

**2026-12-16 23:00 相机 M3 续：AFO 列语义（algolib 反编译）+ AF 窗口（AF 区域）+ AF×AE 联动。**
- 从 `vendor.img:/lib64/lib3a.af.core.so` 反编译 algolib：`af_Process` case 24 (AF_DO_FULL_AFO) → `sub_56DB0` 逐块读 **dword0..3** 做 4 个主累加量（afoVer 0/1/2 块=48 B，ver3=32 B），另有 dword4/5/6、dword8 低16（`dword4 >> shift`）。实测固定曝光细扫：**列0/1/3 是强对焦量**（峰谷比 18.1/21.5/29.2，峰 288），列2 弱，列4-6 与对焦无关，列9/10 大数带标志。afhal `AfMgr::TransStatProfileToAlgo` 是 6×6 block 窗（(x-6)>>1）对 dword1 求和 → AF 区域可用「block 窗口+列1」表达。
- 模块新增 `af_win_x0/y0/w/h`、`af_col`（默认全帧 49×64、列1）；`af_afo_metric()` 改为窗口内求和。实测（`af_window_20261216.py`）：full→304(3.16M)、left(0,15,8,30)→**272**(1.44M)、topright(30,0,19,8)→304(0.51M)、center(14,18,21,28)→304(28k 很平)；离线细扫峰 288/288/320/320 → **AF 区域生效**（场景有景深/倾斜）。
- AF×AE：`aeaf1` AE 9802→6021 收敛(it1, shutter 1252) 后 AF 512→**304** m=109870；`aeaf2` 从 128 起同样 304 → 联动可用。AE 收敛后 AFO 绝对值 ~0.11M（固定曝光时 3.2M），AF 只做相对比较。
- 仍未完成：列 0/3 命名属推断、无连续/跟踪 AF、前摄定焦；V4L2 驱动未开始。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.29；证据 `af_window_20261216.py`、`af_ae_20261216.py`、`cases-afw-*.log`、`cases-aeaf*.log`。

**2026-12-16 22:20 相机 M3 续：AF 统计（AFO）打通 + 对比度 AF 爬山收敛。**
- 由 `libcam.isptuning.so` 的 `ISP_MGR_AF_STAT_CONFIG` 构造器（IDA 反编译）拿到 71 个 AF 统计配置字段的寄存器偏移：**AF stat block = 0x1380..0x1504**（AF_CON/AF_CON2/AF_SIZE/AF_VLD/AF_BLK_*/AF_HFLT*/AF_VFLT*/AF_PL_*/AF_TH_*/AF_LUT_*/AF_SGG*）+ 已知的 `0x451c/0x4520`(AFO_XSIZE/YSIZE)。Android 后摄快照里该 block 有 **50 条非零**。
- 统计使能位由 TuningMgr `case 7 (DRV_DRV_AF)` 得出：**CTL_EN2 bit17 (0x20000)**（Android 快照 `CTL_EN2=0x3a3ffd88` 该位为 1；c24 COMBO 值 `0x3a3dfd88` 把它清了）。c24+COMBO+FRAMING 下恢复它 tg=0（修正旧结论）。只给 block 不给 bit17 → AFO=0；给 bit17 但 block 清零 → TG_ERR。
- 结果：`afo-en2` = c24(W)+COMBO+FRAMING+`8:3a3ffd88`+50 条 AF block → **AFO nonzero 24779/131072**，tg=0 dd=0x101 AAO 85881；`afo3a` AE+AW B 流程照常收敛。
- AFO 布局：block=12 dword（48 B）；行 pitch 0x1260 B=4704 B（98 block）；**每行 49 block**（AFO_XSIZE=0x92f⇒2352 px）；**64 行**（AFO_YSIZE=0x40）。填 block 后列 7/8/11 恒 0，其余列随场景/对焦变。
- 对焦响应：列1 全块求和单峰（细扫 128..544 步 32 峰在 **288–304**，2.82M vs 两端 0.6M/0.13M）；用户态爬山（步 128→16）512→384→256→320→288→**304** 收敛 → 对比度 AF 链路可用（VCM 换位后需 settle，同位置复测差 10–15%）。
- 模块内闭环：新参数 `af_search`（起点=`af_pos`）+`af_settle`；`af_afo_metric()`=AFO 列1 全块和；爬山 512→256→320→288→**304**（m=3.32M，全程 ~1.3 s），与用户态结果一致 → `afsrch1`。
- 仍未完成：AFO 每列语义、AF×AE 联动、AF 窗口；AF block 最小集未可靠 ddmin。
- 详情 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.28；证据 `work/ispcap-20261215/run_afstat_20261216.py`、`af_sweep_afo_20261216.py`、`af_search_afo_20261216.py`、`cases-afo-*.log`、`stats-afo-*.afo`。

**2026-12-16 21:30 相机 M3 续：RRZO 最小覆盖集（SAFE 343 → 16 条 + 0xb88，另需 COMBO）——后摄可同时出 IMGO/AAO/RRZO。**
- 两级 ddmin（判据 tg=0、dma_done&RRZO、EXTRA>500k、AAO>70k）：343→223（band 贪心，`run_rrzo_ddmin_20261216.py`）→**16 条**（ddmin，342 次，`run_rrzo_ddmin2_20261216.py`，`rrzo-min-set-20261216.json`）。
- 关键项：`384/540/27c4`→0xcbf0000（SEP/CRP 窗口）、`740/744/7c0/2bc0`（MRG）、`a08/a0c/a10`（统计几何）、`1104/1108/110c/1110`（RRZ 几何 2128×1200）、`6ac`、`44ac`=0xeff。
- 验证（`verify_rrzo_min_20261216.py`）：16+COMBO → tg=0 dd=0x5 AAO≈84780 EXTRA 1.044M，两次一致；**不加 e08** 也行（复位默认 FBC 关）；**去 COMBO 则 dd=0x1 AAO=0**；**加 `b88:39702ca` → dd=0x105**（回满 AAO-done 位，推荐 17 条）。
  不开 dma_en_extra 时同配置 IMGO 3264×1840 整帧 + AAO 84759；AE（起始 1024/0x800）2 步收敛、AWB 暗场保护跳过。
  与 `FRAMING`（居中）合用也可：`rrf-a` → dd=0x105、AAO 85877、RRZO 2128×1200 正常图像（此配置行 stride=3488）。
- 同轮也验证前摄（imx355）：`cam_slot=1` 无 ovr 即 `dd=0x101`、AAO 81370、IMGO 整帧、`fsp-1_rggb.png` 正常；前摄 Bayer=**RGGB**（与后摄 BGGR 相反）；前摄 RRZO、AWB（gR=0x49b gB=0x2c6）也通；前摄 AE 已加（cam_slot 分支写 imx355 的 0x1a/0x0202/0x0340/0x0204；实测 1024→758→1158 收敛，亮度帧间抖动较大）。
- 主摄 AF 马达 **DW9718TAF** 打通：VMCH 供电 + i2c 7-bit **0x0c** + vendor init 序列 + DAC(0..1023) 移动；`af_pos=N` 参数。DAC 扫描：锐度 0→1023 单调下降（0 是 1023 的 ~1.9×，本场景最锐在 ∞ 端）→ 通路可用，但 AFO 统计仍 0、对比度 AF 搜索未做。详见 §3.27。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.26。
- 模块修正：`aao_wait_frame()` 改成累计读清位（`acc |= readl(...)`），改前本配置 AE 每步 250 ms 超时，改后 wait tot=79/48 ms；c24 标准配置复测未回归。
- 仍未完成：0x6ac/0xa08/0xa0c/0xa10 语义、全宽 4608、正式 V4L2 驱动；c24 标准配置本身仍无 RRZO（缺这套几何）。
- 详情 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.25；证据 `work/ispcap-20261215/verify_rrzo_min_20261216.py`、`cases-rrm-*.log`、`cases-rrd-*.log`。

**2026-12-16 21:00 相机 M3 续：AWB 原型（模块内）—— AAO 通道语义确认、WB 不影响 IMGO/AAO、RRZO 打通并证实 WB 在 RRZO 生效。**
- AAO 通道语义（IMGO 逐块回归，后摄 BGGR，**as-is 方向**）：R=u16[0]，B=u16[4]，G=(u16[2]+u16[12])/2；线性 ~3.4×(raw−64)。修正 §3.20 的 flipxy 误判。
- WB：`CTL_EN` bit7 使能，`0x600=(G<<16)|B`、`0x604=(R<<16)|G`（Q9，0x200=1x）。
- 负结果：WB/OBC 开关和 R/B 改值对 **IMGO、AAO 都无影响**（都是 WB 前取样；统计本来就该 pre-WB）。
- RRZO：SAFE 配置 + `dma_en_extra=4` + 关 FBC `e08:0` 可出（10-bit packed 4px/5B，stride 4000、数据 2660B/行）；**是 post-WB**：R/B 增益改值改变其相位。
- AWB 原型：新参数 `awb_frames/awb_waits/awb_dark_min/awb_sat_max/awb_min_g`；灰度世界开环（R=u16[0]、G 两相平均、B=u16[4]）→ gR=G/R、gB=G/B（Q9）写 0x600/0x604。实测 R=182 G=444 B=379 → gR=0x4de gB=0x258，RRZO 四相 3.5% 内平衡（WB=1x 时 12%）。
- 仍未完成：正式驱动 AWB（色温/CCM 等）；c24 标准配置下 RRZO 不可用（RRZ 几何与裁剪不匹配，改 IN/OUT 即 TG_ERR）；FRZ_WB 副本未验。
- 详情 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.23；证据 `work/ispcap-20261215/run_rrz_probe_20261216.py`、`run_wb_path_probe_20261216.py`、`cases-awb-*.log`、`cases-rrzo-*.log`。另：AE 收敛帧 + AAO 增益 → 用户态软 ISP（`sw_isp_photo_20261216.py`）出 PNG 样张 `photo1.png`（见 §3.24）。

**2026-12-16 20:45 相机 M3 续：AE 连续帧闭环（模块内，DMA-done 帧同步）。**
- 模块加 `ae_frames / ae_target / ae_waits / ae_tol_pct`：monitor 后循环读 AAO(u16[8] 中位数)→算→写
  (`0x380e/f` vts、`0x3500..02`、`0x3508/09`)；`ISP_CTL_RAW_INT2_STATUS`(0x114) 读清，用它等帧完成（不这样做会读到半帧）。
- 收敛：2048→1 步、64→1 步、12000→2 步、闪光灯开/关各 1 步（target med8=6000）。
- 详情 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.22；证据 `work/ispcap-20261215/cases-aew3-*.log`。

**2026-12-16 20:30 相机 M3 续：AE 原型打通 —— 开环曝光/增益标定、闭环 2 步收敛、闪光灯阶跃重收敛。**
- `s_shutter` 的 VTS 改为 clamp 到表默认 3920（否则 shutter<2992 行时抓不到帧）；AAO `u16[8]` 中位数当亮度。
- 快门 64..2048 线性（med8 341→10984），gain 1x→15x 近似 2x/步（1257→19468，≥15x 压缩）；<0x100 的 gain 无效。
- 闭环 target med8=6000：2048→10763→(1142)→6023 两步；闪光灯开/关各 1 步重收敛。
- 仍是"每 insmod 一帧 + 用户态"的慢环。详情 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.21；
  证据 `work/ispcap-20261215/run_ae_sweep_20261216.py`、`run_ae_loop_20261216.py`、`ae_sweep_table.py`、`stats-ae-*.aao`。

**2026-12-16 20:20 相机 M3 续：AAO 记录格式初探（AE 闭环前置）。**
- 后摄 90×120 条 AAO 记录 = 32 B/条（16×u16）；块序相对图像 180° 翻转；u16[6/8/10] 与块亮度 r≈0.977、
  u16[0/2/4/12] 同向 r≈0.977、u16[1/3/5] 是打包高位字节、u16[11] 反向。
- IDA：`libcam.hal3a.v3.platform.so::aaoSeparation12/14` 解包；`AE_STAT_MAIN_OUT` 是 4 个 120×90 u16 数组。
- 仍**未完成**：AE/AWB 闭环、主线 V4L2 驱动、全宽 4608(RRZ)。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.20；
  证据 `work/ispcap-20261215/aao_decode_probe.py`。

**2026-12-16 20:05 相机 M3 续：居中取景配置做干净 —— TG 多给几行(1860)+MRG vsize 跟随，dd=0x101、AAO 满格。**
- `384:f5f02a0`（SEP_R1A_SEP_CROP x 672..3935）+ `1f0c:9840240`（TG_GRAB_LIN y 576 起 1860 行）+ `2748:744,2ac8:744`（MRG_R3A/R12A_VSIZE=1860）
  → img_w=3264 img_h=1840 时 IMGO == CAMSV[576:2416, 672:3936]（corr 0.9995）、dd=0x101、imgo_err/aao_err=0xffff0000、AAO 75600 满 90×120。
- 教训：TG 行数 1840 时 AA 最后一行截 4/120 条（末行 812/840）→ 缺 AAO done 位；给 ~4–20 行余量并同步 MRG vsize 即可。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.19；证据 `run_framing2_20261216.py`、`cases-c37..c40-*`、`c40-final.raw`。

**2026-12-16 19:50 相机 M3 续：取景窗口定位 —— SEP_R1A 控 x 起点、TG_GRAB_LIN 控 y 起点，居中 3264×1840 成功。**
- `0x384 SEP_R1A_SEP_CROP = (x_end<<16)|x_start`：`f5f02a0` → x=672..3935（像素级确认，干净 dd=0x101）。
- `0x1f0c TG_GRAB_LIN = ((y0+h)<<16)|y0`：`09700240` → 行 576..2415（数据完整；但 dd=0、imgo_err=0xffff80a0）。
- 两者合用 → IMGO == CAMSV[576:2416, 672:3936]（corr 0.9995）。cap 32：`img_h=2992` 能写出整帧 3264×2992（1840 只是 IMGO ysize 截断）。
- 全宽 4608（384:11ff0000 + 4608×2992）→ TG_ERR；CRP_R5A/R8A/R6A/R7A、MRG_R3A/R13A 改窗口位都无效或破坏。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.18；证据 `run_framing_20261216.py`、`cases-c30..c36-*`、`out/pecm30-ispcap-20261215/c33-txy.raw`。

**2026-12-16 19:40 相机 M3 续：后摄 AAO 最小集收敛到 11 条（严格 dd=0x101，新增 0xb88）；当前配置几何实测=左上角 1:1 裁切。**
- 严格判据 ddmin（`run_c24_20261216.py`，467 次）→ `384:cbf0000,540:cbf0000,740:1f0118,7c0:1f0110,a08:14001a,a0c:14001b,a10:5a0078,b88:39702ca,27c0:1f0110,2bc4:84f0000,44ac:eff`
  （= 上轮 10 条 + 0xb88，AE/AWB 统计块 0xa04..0xb88 末尾）；带上 0xb88 才写满 **AAO 75600**（缺它只有 37800/半格）。
- 复核 `c25-min11`：AAO 75600、`dd=0x101`、IMGO 1876800 字整帧（`stats-rear-c25.aao`、`imgo_c25.raw`）。
- 几何：开闪光灯同场景 CAMSV 全幅 4608×2992 vs IMGO 3264×1840 → **IMGO = 全幅左上角 (0,0) 起 3264×1840 的 1:1 裁切**
  （块均值相关 1.000）；试 `1698/168c/1690` 无效。取景需另找窗口起点寄存器（居中 x0=672,y0=576）。
- 仍**未完成**：取景窗口/全宽 4608、3A（AE/AWB）闭环、主线 V4L2 驱动。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.17。
- 证据：`run_c24/c25/c26/c27/c28/c29_20261216.py`、`c24-ddmin.log`、`c24-minset-dd101.json`、`cases-c25-min11.log`、`cases-c29-*`、`out/pecm30-camcap-20261215/camcap_geo3.raw`、`out/pecm30-ispcap-20261215/imgo_geo3.raw`。

**2026-12-16 19:05 相机 M3 续：AAO 工作配置收敛到 10 条寄存器（相对 Q2B+combo），IMGO 图像/AAO 记录确认有效。**
- `cl-full+combo` 抓 IMGO → 真实暗场画面 3264×1840（带暗角梯度，非错位）；AAO buffer 结构与前摄同形。
- 6 组 SAFE 子集穷举（63 次）：最小可用组集 **p2+p3+p5+p6**（p1/p4 不需要）→ AAO 75603、dd=0x101；
  部分组只出部分统计（25201 / 37800）。
- ddmin（357 次）把 314 条压到 **10 条**：`384:cbf0000,540:cbf0000,740:1f0118,7c0:1f0110,a08:14001a,a0c:14001b,a10:5a0078,27c0:1f0110,2bc4:84f0000,44ac:eff`
  → AAO 75573、整帧（此最小集 dd=0x1，缺 AAO done 位；完整组是 0x101）。
- 这 10 条= DIP 画面宽 / MRG 控制位 / AE·AWB 统计网格(120×90) / AAO_XSIZE(0xeff)。下一步按后摄尺寸把几何类换成自洽值。
- 详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.16；证据 `run_c22/c23_20261216.py`、`cases-c22-*`、`cases-c23-t*.log`、`c23-minimal-set.json`。

**2026-12-16 18:15 相机 M3 突破：后摄 AA 统计（AAO）首次出数 —— 4 个格式控制位修正。**
- 在 cl-full（Q2B+SAFE 343，3264×1840）上，把 CTL_EN bit6+bit16 清 0、CTL_EN2 bit17 清 0、CTL_FMT_SEL bit10 清 0 →
  **AAO 75612/131072 字非零、`dma_done=0x101`、IMGO 整帧**（最小改动：`4:0516ffaf,8:3a3dfd88,48:01481090`，其余后摄快照）。
  单清 bit6 或 bit16 仍 TG_ERR；带 FMT bit10 则 AAO 静默（dd=0x1）——与前摄 +bit10 同形。
- CTL_EN3/CTL_MISC 不需要（leave-one-out 仍出数）。`libcam.isptuning.so` 的 `ISP_MGR_AE_STAT_CONFIG::apply` 做
  `CTL_EN |= 0x20000`（bit17），印证 bit17=AE/AWB 统计使能。
- 仍未把后摄**原生**配置（Q2B/2360×2992 或全宽 4608）打通：Q2B+这 4 位仍 `dma_done=0`、AAO=0；不加 Q2B(后摄窗口)+4 位 → TG_ERR。
  cl-full+combo 实质是"前摄整套 ISP 几何+统计块 + 后摄 sensor"，SAFE 的 DIP 窗口/stat/RRZ 组仍缺一不可。
- 仍**未完成**：后摄原生几何的 AA 统计、全宽 4608、主线 V4L2 驱动。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.15。
- 证据：`work/ispcap-20261215/run_c8_20261216.py`…`run_c17_20261216.py`、`cases-c8-*`…`cases-c17-*`。

**2026-12-16 17:25 相机 M3 续：后摄 AA 统计 —— 前摄静态差异全克隆(343 条)可让后摄 IMGO 整帧，但 AAO 仍 0；FMT_SEL bit10 = AA 静默位（诊断模块）。**
- 新脚本自动从两份 Android 快照求差：外层 **470 条**不同（inner 456 条未用）；排除 CTL/INT/CQ/TG/基址/指针 127 条得 SAFE 343 条。
  `cl-full`（Q2B + SAFE 343，3264×1840）→ **IMGO 整帧 1876800/1876992、`dma_done=0x1`**（此前 Q2B 单用只有 992 字，属旧"基线"误判），
  `dbg_modstat` 前摄同形；**AAO 仍 0**（`aao_err=0xffff8280`，与前摄未配 AFO 时同形 = "已 arm 无数据"）。
- 在 cl-full 上把 127 条排除项逐组加回（CTL_SEL2/CTL_MISC/CTL_EN2/3/INT2/c8..d8/TWIN/TG/addr/0x5100）与 CTL_EN 单 bit 扫 → **仍 AAO=0**。
- 位实验（CTL_FMT_SEL 0x48，bits[3:2]=RRZO_FMT、[8:4]=IMGO_FMT）：**前摄 + bit10 → 复刻后摄 AAO 失败签名**；
  `bits[11:9]` 扫值 0/1 前摄正常、值 ≥2（含后摄原值 2）→ AAO 静默；后摄清 bit10（值 0/1）→ TG_ERR。
  → bit10 属"传感器/TG 格式组"，后摄不能单独清；其余非传感器差异已全克隆仍不出数。
- 文档修正：模块日志里的 `FMT_SEL=0x%08x` 读的是 **0x04c(CTL_FMT2_SEL)**，不是 0x048。
- 仍**未完成**：后摄 AA/AF 统计、全宽 4608、主线 V4L2 驱动。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.14。
- 证据：`work/ispcap-20261215/clone_lib_20261216.py`、`run_clone*_20261216.py`、`run_fmt3_20261216.py`、`cases-cl-*.log`、`cases-c3-*.log`、`cases-cf-*.log`、`cases-f3-*.log`。

**2026-12-16 00:20 相机 M3 续：后摄 AA 统计 —— 用前摄 DIP 窗口/MRG 覆盖(ovr_list)可消除 TG_ERR 并整帧，但 AAO 仍未出数（诊断模块）。**
- `ovr_list` 把 10 个后摄 DIP 窗口/MRG 寄存器换成前摄值（0x1740/1744 CRP_R8、0x1d84/1d88 SEP_R2、0x2640/2644 CRP_R6、0x2680/2684 CRP_R7、0x2740/2744 MRG_R3；前摄值=3264×1840 对应 0xcbf/0x72f/0x730）+ `ctl_en_clr=0`（CTL_EN bit1 保持）
  → **TG_ERR 消失**、`TG_FRMSIZE_ST` 恢复 0x12000bb1、IMGO 整帧 2200630 字、`dbg_modstat` req 全 0 / rdy 同基线；仍有一次瞬时 DMA_ERR 后继续。
- 但 **AAO/AFO 仍 0**，且后摄 `dma_done`（INT2）从不置位（前摄 0x101）；前摄 sanity 仍正常（AAO 75600 非零）。
- 在 TG_ERR-free 基础上再试 AAO_XS/YS=前摄值、前摄 AE 统计块(0xb18..)、仅前摄地址、CTL_EN2/3、CTL_MISC、全 DMA 端口、AAHO 等 → AAO 仍 0。
- 坑：`ovr_list` 是 charp，>1024 字符 insmod 会报 ENOSPC（`string parameter too long`）；整份前摄快照 302 条覆盖需重编模块。
- 仍**未完成**：后摄 AA/AF 统计、全宽 4608、主线 V4L2 驱动。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.13。
- 证据：`work/ispcap-20261215/probe-m-q2b*.log`、`probe-ctl0-win-frontshot.log`、`probe-bs-*.log`、`out/pecm30-ispcap-20261215/ispcap-m-q2b-dump2.raw`。

**2026-12-15 23:30 相机 M3 续：3A 统计 DMA（AAO/AFO）根因=new CTL_EN bit1 门控；前摄 AAO 已出数据；后摄开 bit1 报 TG_ERR（诊断模块）。**
- 前摄：`cam_slot=1 stats_dma=1`（CTL_EN=0x071effaf，bit6 清）→ **AAO 83928/131072 字非零**、`dma_done=0x101`（IMGO+AAO 都 done）、IMGO 整帧；
  再加 `ctl_en_clr=0x42`（把 bit1 也清）→ AAO 0、dma_done 0。→ **CTL_EN bit1 = AA/AF 统计模块使能**。
- 后摄：bit1 保持（`ctl_en_clr=0`）→ 2–27 ms 内 `TG_ERR_ST|DMA_ERR_ST`、FRMSIZE=0x12000001、IMGO 736 字、AAO/AFO 0；
  只留 AAO DMA（0x101）或只留 AFO（0x401）都同样 TG_ERR；`44d8:1` 无效；30 ms 晚开 bit1 只闪一次 TG_ERR 后恢复但 AAO 仍 0。
  `dbg_modstat` 失败时有 req 无 rdy（group0 bit0/1、group1 bit0）。→ 不是端口集合/时机问题，是后摄 AA 配置与模块要求不匹配（待查）。
- 排除：`dma_en_extra=0xbf780` 全端口一起开仍全 0（EXTRA 0/1048576）；DMA_DEBUG_SEL（DBG_SET=0xF0）读出全 0，暂放弃。
- AAO 格式：AAO_XS=每行字节数-1（前摄 0xeff→3840 B/行×90 行=86400 字，实际 86400 字）；记录 32 B/8 u32；后摄 0x77f→1920 B/行。
- 仍**未完成**：后摄 AA/AF 统计、全宽 4608、主线 V4L2 驱动。详见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.12。
- 证据：`work/ispcap-20261215/probe-{frontstats,front-bit1off,bit1-aao-only,bit1-afo-only,bit1-aao-44d8,bit1-late,base-modstat,stats-extra-all,stats-dmaport*}.log`、
  `stats-frontstats.aao`。

**2026-12-15 14:35–15:20 相机 M3 收尾：后摄截断量化 — 每帧 ≈6.89 Mpix 的"像素预算"（= 4608×2992/2，与帧期/stride 无关）。**
- **更正 14:15 条**：后摄 2360 宽并**不是整帧**（只写 2912/2992 行）；**2300×2992（stride 2880）才是整帧**（`out/pecm30-ispcap-20261215/ispcap-rw2300.raw`）。
- 排除项（单变量）：`stop_after_mon`（采样）；`s_shutter=4200/8000`（帧期 29.7→76 ms）；`img_h=3200`；`stride_ovr=2950/5760`；
  `img_w=2304` 配 stride 2888/2912；`ov1` 写 0x384 / 0x1688 / CTL_FMT_SEL 低位 — 行数都不变。
- 宽度扫描：≤2303 整帧；2304 → 1 行+DMA_ERR；2340 → 2943 行；2360 → 2912 行；2368/4608 → 1 行。截断时 `行×宽 ≈ 6.87–6.89 Mpix`。
- 追加：`ov1` 把 TG GRAB_PXL 裁成 2304 宽（输入减半）→ 输出行数也减半（1452 行），即预算 **∝ TG 输入像素数（输出≈输入×0.5）**。
- 新模块参数：`stop_after_mon`、`stride_ovr`、`ov1/ov2`（写 outer，已证实随 DB commit 进 inner）。
- 仍未完成：全宽 4608（需 Android 全分辨率快照或 0x384/0x1688 等窗口寄存器语义）；主线 V4L2 驱动与 3A 未做。见 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.9。

**2026-12-15 14:15–14:40 相机 M3：后摄 ov16a10 走硬件 ISP5.0 CAM_A 首次出图（2360×2992 RAW10，test pattern 值正确）。**
- 模块 `out/pecm30-ispcap-20261215/pecm30-ispcap.c`（`cam_slot=0` 用后摄回放表 `isp_tables_rear.h`，2294 条）。
- 两个关键点：① 清 **CTL_EN bit1**（`ctl_en_clr=0x2`）→ TG_ERR 消失（前摄是清 bit6）；② **IMG 宽必须是 2360**（快照的 DIP 配置是
  2360×2992：0x384=2359、0x388=2992、0x1688=2992×2360、0x540=1179；TG 侧才是 4608）——`img_w=4608`/`2368` 都只写 1 行 + DMA_ERR。
- 成功参数：`cam_slot=0 cold_reset=1 isp_reset=0 direct_mode=0 db_commit=1 write_ysize=1 mon_ms=120 ctl_en_clr=0x2 img_w=2360 img_h=2992`
  → `tg_err_polls=0`，buffer 非零字 2148418/2214912（行 0..2911）。
- 证据：`out/pecm30-ispcap-20261215/ispcap-h2360tp.raw`（`s_testpat=1 tp_*=0x3f` → p50/p99=768）、`ispcap-h2360g.raw`（`s_gain=0x0f00` 噪声↑）、
  `ispcap-h2360x2992.raw`（暗室黑场 64）。
- 前摄同日复核：默认参数（`skip_dyn=0`、`ctl_en_clr` 默认 0x40）→ 1876800 字整帧，`dma_err=0`。**文档已更正：`skip_dyn=1` 是错的。**
- 仍**未完成**：后摄每帧 `dma_err_polls=1` 且写到 2912/2992 行（−80 行，原因待查）；全宽 4608 需改 DIP 窗口/缩放；
  正式主线 V4L2 驱动（seninf/camsv/sensor/ISP）与 3A 未做。
- 文档 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.7（已更正）、§3.8（新）。


> 以下较早条目是当时阶段的记录，状态可能已被后续条目覆盖；当前结论以顶部速览和 2026-12-14 条目为准。

**2026-12-15 13:48 相机 M3 突破：硬件 ISP5.0 CAM_A **首次整帧出图**（3264×1840 RAW10）；TG_ERR 根因 = CTL_EN(0x04) bit6。**
- 用 `skip_lo/skip_hi` 二分 2269 条回放表 + `ctl_en_ovr` 对 CTL_EN 位二分：**只有 CTL_EN bit6 (0x40) 会触发 TG_ERR**（bit5/bit7 不会）。
- 成功配置：`cold_reset=1 isp_reset=0 direct_mode=0 tg_restart=0 db_commit=1 skip_dyn=1 write_ysize=1 mon_ms=200 ctl_en_ovr=0x071effaf`
  → `tg_err_polls=0`，buffer 非零 dword 1876800/1876992（几乎整帧）。
- 证据：`out/pecm30-ispcap-20261215/ispcap-ce-no6.raw` / `.png`（解码 mean 141.81 std 141.77，PNG 肉眼为真实房间场景：
  灯管、显示器边缘、窗帘）。这是**前摄 imx355 → seninf3 → cam mux0 → ISP5.0 CAM_A → IMGO → DRAM** 全链路首次出图。
- **危险（新踩）**：连续第二次 insmod（rmmod 后立刻再 insmod，`cold_reset=1`）会在 ISP/TG/DMA 仍活跃时切电源域 →
  **整机挂死**（USB/WLAN 全消失，需人工长按电源键）。模块 exit 目前只放 gpio/regulator，不停 TG/DMA/断电。
  待修：exit/错误路径加 teardown（停 TG → 清 CTL_DMA_EN/DMA2_EN → spm_domain_off）。
- **已加固（13:53–13:57，待实机复验）**：`isp_teardown()`（停 TG → 清 DMA → 等 larb16 → 关时钟/电源域）加进 init 出口和 module_exit；
  新增 `ctl_en_clr` 默认 0x40（回放时自动清 CTL_EN bit6）；新增后摄回放表 `isp_tables_rear.h`（`camreg-stream.txt` CAM_A，`cam_slot=0` 自动选）。
- **设备状态**：13:48 连续第二次 insmod 触发整机挂死，之后一直离线（无 USB/无 WLAN），需人工长按电源键复位后继续。
- 仍**未完成**：硬件 ISP 的正式驱动化（当前是诊断模块 + 寄存器回放）、CTL_EN bit6 模块身份未定、后摄 ov16a10 走 ISP 实拍、
  ISP 输出 YUV/3A 等；主线 V4L2 驱动仍未做。
- 文档 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.7。

**2026-12-15 深夜 相机 M2.5 + M3 进行中：前摄 imx355 经 CAMSV 出真实图；硬件 ISP5.0 CAM_A→IMGO DMA 首次写出 RAW10，但 TG 只跑 1 帧（均为诊断模块，未主线化）。**
- **M2.5 前摄出图**：imx355（i2c4@0x1a，ID 0x0355）用**原厂 lafite** init+custom4 表（3264×1840，y start 312）初始化，
  seninf3/CSI2 收包无错；临时把 cam mux5 改接 seninf mux0 走 CAMSV3：`camsv3 TG frmsize=0x0cc00731`、`TG_INTER_ST` 逐帧递增、
  buffer 1,876,785/1,876,992 非零，解码 **mean 65.60 / std 5.52**，PNG 可见真实场景。
  注意 Android 前摄本来走 **cam mux0 → CAM_A(ISP)**，所以这只是 sensor+CSI2+seninf+cammux+CAMSV 的链路证明。
- **M3 硬件 ISP5.0（CAM_A，0x1a030000，mt6853 `cam_regs.h` 偏移）**：把 Android 前摄 streaming 快照（`camreg-front-stream2.txt` 的
  `## CAM 1a030000`，2269 条回放表）replay 到主线后，切**直接寄存器模式**（`isp_reset=1` + 清 `CTL_MISC` bit4 DB_EN +
  清 CQ + 清 `CTL_DMA2_EN`/`DMA_FRAME_HEADER_EN1`）→ **IMGO 真的把 RAW10 写进 DRAM**（buffer 6496/1876992 dword 非零，
  前 6.37 行按 le10 解 mean 64.8 / p50 64，正常黑电平）；但 TG 只跑 **1 帧**就置 `CTL_RAW_INT_STATUS` bit5(TG_GBERR)|bit4(TG_ERR) 回 idle。
- **已踩的坑**：快照里 `CTL_DMA2_EN=0x308`（LSCI/CQI）与 `DMA_FRAME_HEADER_EN1=0x217f700` 在 `*_BASE_ADDR` 被生成器跳过（=0）时
  会把总线挂死（USB 还在但 ACM/ECM/WLAN 全死，只能强制重启）；模块现在回放后**无条件清零**这两项。
- **进行中**：`out/pecm30-ispcap-20261215/pecm30-ispcap.{c,ko}` 新加 `inner_view`(cam1_inner@0x1a038000 active 视图)、`inner_wr`、
  `db_commit`、`sensor_hold`、`dump_phys` 等参数；下一步先试「DB 模式 + `CTL_MISC` bit4 0→1 手动 commit」修 TG 单帧问题。
- 仍**未完成**：整帧 ISP 出图、ISP 的 DB/CQ 同步、主线 V4L2/seninf/camsv/sensor 驱动。
证据：`out/pecm30-camcap-20261215/camcap-front1.{raw,png}`、`out/pecm30-ispcap-20261215/ispcap.raw`；
文档 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.5–§3.6。

**2026-12-15 深夜 相机 M2：seninf + CSI2 + CAMSV3 IMGO DMA 打通，主摄 ov16a10 的 RAW10 已落内存（黑场，未出真实图像；诊断模块，未主线化）。**
内核仍 #306（`out/pecm30-camera-m15-20261215/boot4/normal.img`，`fastboot boot`），模块 `out/pecm30-camcap-20261215/pecm30-camcap.{c,ko}`。
- 修「buffer 全 0」根因：回放 `MODULE_EN=0x40000015` 后没有 shadow-bank DB load。`do_db=1` 先清 bit30 再 0→1 + `TG_PATH_CFG(0x140)` bit8 1→0；
  `do_rcnt=1` 每轮写 `0x014=1`(RCNT_INC1)。之后 CAMSV3 正常收帧（`frmsize=0x12000bb1`，~28 fps，17.2 MB/帧，`TG_INTER_ST` 递增）。
- `image_mode=1`：cam mux5 从 PD(VC1) 改接 seninf mux0 主图（`SENINF 0x404`、`0x434=0x002b0003`、`0x554=0x0bb01200`、`0x410` 清 bit0）；
  CAMSV3 `XSIZE=0x167f/YSIZE=0xbaf/STRIDE=0x8071680`（4608×2992）。
- 帧格式 = **MTK packed RAW10**（5 B=4 像素，40-bit 小端位流，`p[n]=(v>>10n)&0x3ff`），不是 MIPI CSI-2 布局；
  解码脚本 `out/pecm30-camcap-20261215/decode_mtk_raw10.py`。
- 帧内容：均匀**黑场 64**（mean 64.00/std 0.61）。增益 15x（`s_gain=0x0f00`）→ std 3.25（生效）；曝光 20000 行/VTS 20016（`s_shutter`）
  → 帧率 ~28→~5 fps（生效）；手电筒、sensor test pattern（`0x3019=0xf0, 0x4308=1` → 输出全 0）均有响应，
  但 test pattern 颜色寄存器 `0x4300/02/04/06` 写入后读回 0。→ 数据通路/增益/曝光都 OK，待「主摄对光」确认是否只是没光。
- 仍**未完成**：真实图像（对光验证中）、ISP5.0（M3）、主线 V4L2 驱动/传感器 probe 电源时钟。
证据：`out/pecm30-camcap-20261215/camcap-{img,gain,shut,torch,ledb,tp}.raw` + dmesg；计划 §3.3 [相机计划](docs/pecm30-camera-plan-20261214.md)。

**2026-12-15 02:2x 相机 M2 收尾：实拍对照确认「链路已能出真实光信号」——测试图 768、闪光灯下有中心亮斑（仍为诊断模块，未主线化）。**
- Android 对照（同一时刻 Aperture 实拍）：关闪光 `out/cam-android-shot-20261215.jpg` mean 3.5/255（近黑）、开闪光 `out/cam-android-flash-20261215.jpg` mean 47.85/255
  → **房间确实很暗**，Linux 的 64 黑场本身不是 bug。
- Linux sensor test pattern（`s_testpat=1 tp_*=0x3f`）→ `camcap-tp3.raw` **mean 768.00、std 1.46（均匀）** → sensor 数字通路/CSI2/CAMSV3 完全正常；
  前一条「颜色寄存器写不进」记录更正：0x4300 读回 0x03 是值本身，颜色寄存器可写（之前全 0 只是 vendor 序列把颜色写 0）。
- Linux flash strobe（`white:flash/flash_strobe=1`, `flash_brightness=750000`）+ `s_gain=0x0f00` → `camcap-strobe.raw` mean 68.41/std 5.07，
  **中心 4 块 69.7/71.2 比边缘 66.5 亮**（有中心亮斑）→ 光路、像素阵列、曝光、增益全部打通。
- 手电筒 `brightness=2`（ITORCH=1≈37.5 mA）太暗看不出来（mean 64.38，ALS 10→12 无变化，MT6360 FLEDSTAT1=0x3008 带 FLEDLVF bit3）；
  **以后带光测试优先用 flash_strobe 档（750 mA）**。
- 现象记录：**开机后第一次 insmod 有时 CSI2 `pktcnt=0`（收不到包），rmmod 再 insmod 一次就正常**（主线化时要查）。
- 仍**未完成**：主线 V4L2 驱动（seninf/camsv/sensor 驱动/电源时钟）、ISP5.0（M3）、前置 imx355 与另两颗副摄通路。
证据：`artifacts/pecm30-camera-20261215/m2-light-dmesg-20261215.txt`、`out/pecm30-camcap-20261215/camcap-{tp3,strobe,lit,lit-gain}.raw`；
文档 [相机计划](docs/pecm30-camera-plan-20261214.md) §3.4。

**2026-12-15 相机 M1.5：CAM 电源域 + camsys_main 门控 + CAMTG 时钟并入主线驱动并上机验证（仍非可用相机）。**
内核 #306（Image `e9bba6e0…`、DTB `6d036ad0…`，`out/pecm30-camera-m15-20261215/boot4/normal.img`，`fastboot boot` 临时启动，未刷分区）：
主线 `mt6853-pm-domains.h` 新增 CAM / CAM_RAWA / CAM_RAWB 域（ctl 0x35c/0x360/0x364、sta bit23/24/25、CAM 5 步 bus-protect，release 顺序 step2_0→step2_1→step2_2→step1_0→step1_1，清 ack 按原厂忽略）；
`mt6853.dtsi` 的 spm 增加对应 power-domain 子节点，`camsys_main` 挂 `power-domains = <&spm MT6853_POWER_DOMAIN_CAM>`；
topckgen 驱动新增 cam_sel / camtg_sel..camtg5_sel（可选 univpll_192m_d8=24 MHz），新增 `clk-mt6853-cam.c`（camsys_main 门控：CAM/CAMTG/SENINF/CAMSV1..3/LARB/CCU/MRAW 等）。
实测（boot `4efe14eb…`）：`pm_genpd_summary` 出现 `cam` 域并 `on`（`1a000000.syscon` 挂在域下）、SPM `PWR_STATUS=f8bd0bff`（bit23=1）、`CAM_PWR_CON=0x0000000d`（RST_B|PWR_ON|ON_2ND）；
`out/pecm30-camclk-20261215/pecm30-camclk-test.ko` 经主线 CCF：5 个 camtg mux `clk_set_rate(24M)` 均落到 `univpll_192m_d8`，
camsys_main 的 cam/camtg/seninf 门控 `clk_prepare_enable` 成功，`CAMSYS STA 0x000fffff→0x000ffe3f`（bit6/7/8 清零）；不再裸写 topckgen/SPM。
仍**未完成**：无 seninf（CSI-2 RX）/CAMSV 收帧驱动、无 ISP5.0、无 V4L2 sensor 驱动、无用户态取图。
证据：`artifacts/pecm30-camera-20261215/m15-camclk-dmesg.txt`、`m15-clk-summary.txt`；计划见 [相机计划](docs/pecm30-camera-plan-20261214.md)。

**2026-12-15 相机 M1：四颗传感器 chip ID 全部读出（诊断模块，未到可用相机）。**
诊断镜像 `out/pecm30-camera-probe-20261215/boot/normal.img`（内核 #305 + 新 DTB，i2c2/4/8 启用）上，
`out/pecm30-camprobe-20261215/pecm30-camprobe.ko` 走完 CAM 电源域 / CAMTG 24 MHz / CMMCLK pinmux / RST：
`cam0 ov16a10=0x561641`、`cam1 imx355=0x0355`、`cam2 gc02m1b=0x02e1`、`cam3 gc02k0=0x2385`，四个全 OK。
修正两处此前误解：cam1 前置实际是 **IMX355**（7-bit 0x1a，非 S5K4H7）；cam2/cam3 的 I²C 总线此前写反，
应为 **cam2→i2c8、cam3→i2c4**（来自 runtime DT 的 `camera_main_two`/`camera_sub_two` 节点）。
仍**未完成**：相机还只是诊断模块认到 ID，没有主线 pmdomain/clk 驱动、没有 seninf/camsv 收帧、没有 ISP5.0。
证据：`artifacts/pecm30-camera-probe-20261215/m1-v3-all4-ok.txt`；计划见 [相机计划](docs/pecm30-camera-plan-20261214.md)。

**2026-12-14 23:45 双卡同时热插拔（对照，boot `8c06ed31`）：槽1 热插拔/IMS 自动恢复，第二槽基带未枚举（未完成）。**
两张卡同时拔出再插回：15:18:49 MM `home -> searching`；15:18:51 `+EUSIM: 1, 2, 2`（gsmtty2）→ swap 检查（ICCID/IMSI 未变）；
15:19:19 回 `registered`、`lte, 5gnr`，同启动内 IMS 自动恢复（`mode=registered`、`active-services=5`、`private-interface-confirmed=700`、`gen=4`）。
但基带全程只枚举槽1：`AT+ESLOTSINFO?` 槽2 sim-state=0（absent，IDA 反编译原厂 RIL `decodeEslotsinfo` 确认字段判读）、
`AT+ESIMS?` = 255、无 `+EUSIM: 2`、MM 只有 `SIM/0`（Android 侧确为 `dsds`/`opt_sim_count=2`）。
已排除：pinmux 正常（按正确公式读 GPIO77/119–124 全 mode=1，与 Android 一致）；运行期补开 vsim2（1.8 V）不触发基带重发现
——槽2 只在基带早期探测过一次，当时 vsim2 关（lk 只留 vsim1 1.8 V 0 users），且 DT 只有 SIM1 hotplug EINT。
下一步：先找 `pecm30_md_loader` 加载点，让 vsim2 在基带启动前上电后复位验证；必要时补 `AT+ESIMS=1`/`AT+ESLOTSINFO=1` 或 CCCI SIM ioctl。
收尾：`at_rx_dump=0`、capture 服务已停、`pecm30_vsim2` 已 rmmod（vsim2 回 disabled），设备仍 `registered`、未复位。
证据：`artifacts/pecm30-sim-hotplug-20261214/device/{dualsim-8c06ed31.log,dualsim-evidence.txt,final-*-cleanup.txt}`；
详见 [SIM 热插拔](docs/pecm30-sim-hotplug-20261214.md) §6–§7。

**2026-12-14 23:00 SIM 同卡热插拔：拔卡→插回后同启动内 IMS 自动恢复，已实机验收（boot `8c06ed31`）。**
拔卡时 `+EIF: 100, ifdown` 被基带以 `+CME ERROR: 5636` 拒绝，插件按“记录撤接口、不隔离”处理（不 fault，helper 存活）；
插回时 `+EUSIM` 走 `mm_iface_modem_check_for_sim_swap()`（同卡 ICCID/IMSI 一致 → 不重探测、不停 IMS），
基带把 IMS 私有接口 transport 从 `100` 重编号为 `300`（中间还有一次被忽略的 `201`），helper 以
`gen=2, transport=300` 重新 `confirmed` 并重新确认全局前缀；最终 `mode=registered`、`services=5`、
`private-interface-confirmed=300`、`private-global-confirmed=true`、`md_exceptions=0`，mmcli `home/attached`、`lte, 5gnr`、SIM active。
实现：`+EIF`/`update_event` 接受任意 `N00`（`%100==0`）；`+EUSIM` 双口注册 + 改为 sim-swap 检查；自发撤回 `5636` 不隔离且允许无新 `+EDRETRY`
的替换 ifup；helper `WITHDRAWN` 分支清 socket 超时；LHIF mapping 校验改为 `rpc_lhif_requests >= baseline + generation`
（热插拔后基带会先发一次 `netif=1 result=-95` 的失败映射，`rpc #47`，再发成功 `rpc #48`）。
插件 `a7438d01…`、helper `d30ec7a4…`、netagent `3f35a449…`、native `293f8130…`、manifest `a9e50667…`、bundle `4b9e98d1…`。
仍留：**换卡**（ICCID/IMSI 变化）会走完整重探测 → IMS Stop → 需复位（未验证）；热插拔后未重新拨号/收发短信（只确认 IMS 状态与 generation=2 数据面）。
详见 [SIM 同卡热插拔](docs/pecm30-sim-hotplug-20261214.md)。

**2026-12-14 21:56 通话 App：来电号码、去电状态、开机语音意向回收修复并实机验证通过。**
去电 `dialing` 停留的根因是 dialing 的 `+ECPI` 为 `130,0,...`（mode=0，不是 20），旧插件拒绝该事件导致槽位不 live、
CLCC 报错无法容错；`scripts/pecm30-ims-voice.h` 现已识别该形状并补号码/hint（新插件 `9abfcb98…`）。实测 13:53 UTC：
`dialing → ringing-out → active`、`speech-phase=active`、`audio-ready=true`，14 s 后挂断释放，无 `couldn't load call list`。
来电号码 `unknown` 也已修：槽位保存 `+EAIC` field1 / `+ECPI` field6 的号码并上报 `MMCallInfo.number`；13:55 UTC 真实来电，
Calls 显示 `13800000000`，`ATA` 一次成功 → `ringing-in → active`，挂断后 `Calls=[]`、intent `call-idle`。
另修开机语音意向回收：支持真实通话后的 `phase='call-idle'` + 尾部 `route-before-write`
（`scripts/pecm30-speech-intent-reconcile.py` sha `dc7e5a09…`，测试 17 项）；本启动 `cf8616a4…` 回收成功、自动注册
`registered=true, services=5, voice=true`。仍留：首 ATA 仅亚秒级自动接听会遇 `+CME ERROR: 100`（UI/人工接听均一次成功）；
callaudiod/libcallaudio 告警无害；UI 缩放未验证。详见 [通话 App](docs/pecm30-calls-app-20261214.md) §5.5–§5.7。

**2026-12-14 21:30 通话 App：gnome-calls 51.1 已装好并修掉启动崩溃，去电实测通过（来电 UI 待测）。**
`gnome-calls 51.1-2` 从仓库安装。原插件 `/usr/lib/calls/plugins/provider/mm/libmm.so` 启动即 SIGSEGV：libmm-glib 对
未内置的 MM 接口（本机 `org.freedesktop.ModemManager1.Modem.Pecm30.Ims`）只给无 `GDBusInterfaceInfo` 的普通
`GDBusProxy`，gnome-calls 的 `interface_added_cb()` 直接解引用 `info->name`。已改 `calls-mm-provider.c` 判空回退
`g_dbus_proxy_get_interface_name()`（补丁 `out/pecm30-calls-app-20261214/calls-mm-provider-null-info.patch`），设备上
meson 重建插件并替换（原备份 `/var/lib/pecm30-calls-app-20261214/libmm.so.orig`，新 sha `8bc28697…`）。
修后 `gnome-calls` 正常加载 `mm` provider、`Adding origin MTK2`（在活动会话 session-1.scope 下 polkit 通过）。
**去电实测通过**（21:23 本地，观察器 1 s 采样）：`Call/3` `unknown→dialing` → `speech-phase starting→active`、
`audio-ready=true`、`call-id=3`、`transaction-id=5`（用户确认拨通且通话声音正常）→ `Hangup` → `terminated`
→ `stopping→idle`（transaction 6）、intent `call-idle`、`speech_online=Y`、`md_exceptions=0`。（21:06 从 Calls 界面的
第一通也实际接通：13:06:41 PCM 起、intent call-id=2，13:06:55 结束，此前误记为失败已更正。）
遗留：MM 的 Call 状态整通停在 `dialing`（AT+CLCC 通话期间返回裸 ERROR → 每 3 s `Unknown error`；插件
CLCC 容错对去电 live 判据不成立），Calls UI 只会显示 Calling…；来电 UI 尚未实测。（**上述两项已于 21:56 条目修复并实测**）详见
[通话 App](docs/pecm30-calls-app-20261214.md)。

**2026-12-14 20:15 IMS：VoLTE 语音通话实机通过（来电能接听、能听到、挂断干净释放）。**
首通暴露 `couldn't setup in-call audio channel: Open trusted runtime parent: Permission denied`：MM 单元自带
`ProtectHome=true`，systemd 在服务 mount namespace 用 `d---------` 覆盖 `/run/user`，而 MM 的
`CapEff=0x2210c0` 无 `CAP_DAC_OVERRIDE`（会话本身正常：seat0/wayland/active、`/run/user/1000` 0700 alarm）。
修复：drop-in `40-pecm30-ims-stop.conf` 加 `ProtectHome=read-only` 并重钉 `bundle.json`（drop-in
`56e9f5fe… → 7a51b104…`，bundle `0081a623… → d282f653…`；备份 `/var/lib/pecm30-ims-audio-ns-20261214/`）。
复位后 boot `338b8870…` 自动注册（`registered=true services=5`），`+ECPI` 来电 → `ATA` 接听 →
`speech-audio.phase idle→starting→active`、`audio-ready=true`、`call-id=1`、loader `speech_tx/rx=2/5`；
用户确认听筒听到声音。`Call.Hangup`（`+ESIPCPI … "User ends call"`、`+ESPEECH: 0,4,0`）后
`phase=idle`、`audio-ready=false`、`call-quiet-known=true`、`intent phase=call-idle`、`md_exceptions=0`、
无 cleanup 警告；`ims_speech_state=unconfirmed`/`speech_released=N` 是通话后的预期（RELEASE 退役属停机流程）。
首 ATA 曾得 `+CME ERROR: 100`（第二次 `+CRING` 后的 ATA 成功），未改插件。见
[语音通话实测](docs/pecm30-ims-calltest-20261214.md)。

**2026-12-14 18:55 IMS：NR 下 Stop/复位/自动注册闭环复测通过，语音前置条件复核就绪。**
NR 上 `Stop` 干净（`mode=stopped`、`engine-off-proved=true`、`private-interface-withdrawn=true`、DMA 卸载、`/run/netns` 空、
基带仍 `5gnr home attached`、`md_exceptions=0`）；硬复位后 boot `2fdb8054…` 自动注册一次成功（`services=5`、`mtu=1500`），
且这次 `Start` 起点是 LTE、注册过程中切到 NR 仍保持 `registered`（RA 修复对启动窗口 RAT 变化有效）。
语音就绪复核：`voice-available=true`、`backend-attached=true`、`claimed-idle`、参数集 29 项（`catalog` 摘要一致）、
WirePlumber 门与媒体目录在位、`ListCalls=0`。见 [NR 闭环复测](docs/pecm30-ims-nr-retest-20261214.md)。

**2026-12-14 18:45 IMS：NR（5G）下 IMS 注册修复 + IMS 短信双向实测通过。**
根因是 dpmaif 的 RA 槽把 LTE→NR 重选后的第二次 RA 判成 `changed` 并永久 `invalid`（此后读取一律 `ESTALE`），
助手又把该 `OSError` 当致命异常抛出 → `faulted`。已改驱动槽（交付前替换槽、交付后忽略变化）与助手
（sysfs `ESTALE/ENOENT/EINTR` 有界重试 + RA 复读稳定环），同步重钉 `MODULE_SHA`/build-id note/`HELPER_SHA`
并重装 boot-tools manifest；回退 `/var/lib/pecm30-ims-ra-update-20261214/`。
实机 boot `ef5532a5…`：`access tech=5gnr`、`mode=registered`、`services=5`、`mtu=1500`、`md_exceptions=0`；
NR 下收 `nr1214` 命中的是 `+EPSI … ipsmgw.hbq.chinamobile.com`（IP-SM-GW，即 SMSoIP），`AT+CNMA` ACK 正常；
NR 下发一条 `PECM30 NR SMS test` → `+CMGS: 85`、`state=sent`。见 [NR 修复与实测](docs/pecm30-ims-nr-20261214.md)。

**2026-12-14 18:20 IMS：LTE 下 IMS 短信（SMSoIP）收发双向实测通过。**
部署态直接实测，未改代码、未刷分区、未动 NV。出方向 `mmcli` 建短信后走 `gsmtty5` 的 `AT+CMGS`，返回
`+CMGS: 84`，`state=sent`（对端已确认收到）。入方向在 `gsmtty2` 同一行内先出现
`+EPSI: sip:APP-…ipsmgw.hbq.chinamobile.com`（IP-SM-GW，即 IMS 短信网关）再跟 `+CMT:`，正文 `ims1214`、
GSM7、`SMSC=+8613800000001`，随后 `AT+CNMA=1,2,"0000"` OK 并生成 `SMS/1 (received)`——**证明入方向是经 IMS
投递而非 NAS 信令**。前后 `GetStatus`/loader 完全一致（`registered`、`active-services=5`、
`ims_speech_state=claimed-idle`、`md_exceptions=0`、`ims_stop_stage=0`），无降级。证据 `artifacts/pecm30-ims-sms-20261214/`，
详情见 [IMS 短信实测](docs/pecm30-ims-sms-live-20261214.md)。剩余未做：NR（5G）下的同一验证。

**2026-12-14 18:15 IMS：通话前状态核对完成——语音链路在部署态已就绪，缺的只是"真打一通"。**
`GetStatus` 实测：`registered`、`services=5`、`voice-available=true`、`speech-audio.backend-attached=true`、
`cold-platform.state=claimed-idle`、`phase=idle`、`audio-ready=false`；loader `ims_speech_state=claimed-idle`、
`speech_online=Y`、`speech_fault=0`；`/etc/pecm30-speech.ini` 为 `enabled=true`、`policy=handset-wired-cold-idle`、
48000 Hz、听筒、volume 0；WirePlumber 门模块与 `root:audio 2750` 媒体目录均就位。
新增只读观察器 `scripts/pecm30-ims-callwatch.py`（设备 `/var/lib/pecm30-ims-callwatch/`，只读、不记号码）与
[通话实测手册](docs/pecm30-ims-calltest-runbook-20261214.md)。构建元数据里的 `voice_audio_implemented=false`
不代表部署态，请以本表实测为准。未拨号、未发短信、未开数据。

**2026-12-14 18:10 IMS：同启动内重注册的实验定位到基带 PIT 一次性初始化（结论：停用后需复位）。**
用助手实验副本逐层放开"单会话/`rpc_lhif_requests==0`/队列首次初始化"三道门禁后实测：`Stop` 干净（lease 已删、DMA 卸载），
第二会话 netns 与 insmod 均成功，但 `check_status(fresh=True)` 失败——寄存器快照里唯一不满足的是
`md_pit_init & BIT(7)`（`NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT` = 0）。该位由基带在 IMS PDN 拆除时清除，
只随 MD 重启恢复，故同一启动内无法重开 IMS；失败 `Start` 仍只能靠复位恢复（`Recover` 拒绝）。
部署版插件/助手未改动，实验目录与临时 unit 已清理。见 [同启动内重注册实测](docs/pecm30-ims-readmit-20261214.md)。

**2026-12-14 17:55 IMS：`Stop` 已修好，停用不再隔离 DMA，实机 4 次通过。**
下线确认被基带以 `+CME ERROR: 5636` 拒绝时，助手改为"记录并撤接口"（`rejected` → `withdrawn-unconfirmed`），
不再 `hold()` 隔离；插件把该降级写成停用证据并显式推进停用链，`GetStatus` 新增粘性
`private-interface-withdrawn`，停止证明改用等阶证明（`EIMSCFG=0` 被接受 + `EIREG` 未注册 + SIP `DE-REGISTER 200`）。
实机：`mode=stopped`、`registered=false`、`engine-off-proved=true`、`private-interface-withdrawn=true`，
`pecm30_dpmaif` 已卸载、`/run/netns` 空、`md_exceptions=0`、基带仍 LTE `home/attached`；
停用后复位，开机自愈自动注册 `services=5` 连续 4 次成功。
插件 `ec1bd309…`、助手 `2d3752e2…`；换插件需同步重钉 4 处部署清单摘要（drop-in / radio bundle / boot-tools / 助手白名单）。
**限制**：`Stop` 之后同一启动内不能再 `Start`（`rpc_lhif_requests` 本启动不回落），语义是"停用 → 复位 → 自动注册"。
**运维要点**：SPM 硬复位前必须 `sync`，否则新装文件会以 0 字节落地。
业务短信/通话仍未实测（按用户要求）。见 [撤接口降级修复](docs/pecm30-ims-stop-withdrawfix-20261214.md)。

**2026-12-14 16:45 IMS：开机自愈 + 自动注册完成并连续三次实机复现。**
新增 `pecm30-ims-speech-intent-reconcile.service`（排在 `ModemManager.service` 之前，回收死启动语音意向）与
`pecm30-ims-boot-register.service`（`pecm30-radio-ready` 之后等待门禁、记录本启动 NV 只读基线、单次交棒原生注册），
工具装到 `/var/lib/pecm30-ims-boot-tools/`（`root 0700`），可用 `install-pecm30-ims-boot-services.py --rollback` 撤销。
三次硬复位（中间过 Android，NV 四块随之改写）都在无人干预下自动完成：回收收据六项全真 → MM 起来即
`claimed-idle` → 7.9 s 内 `{"registered":true,"services":5}`、`EIREG` `lte`、`voice/sms=true`；
第三次正是 `Stop` 故障后的自愈，说明“停用失败 → 复位 → 自动恢复”闭环可用。
`Stop` 复测：仍返回 `Modem rejected IMS interface down; retain intent`（`mode=faulted`、DMA `ims_hold=1/lhif_mapping=N`），
但本次基带保持健康（`md_exceptions=0`、仍驻留 LTE `home/attached`），50 s 内未出现上一轮的 MCU fatal。
业务短信/通话仍按用户要求未实测；断线重注册与门禁链重钉待办。见
[开机自愈与自动注册](docs/pecm30-ims-boot-selfheal-autoregister-20261214.md)。

**2026-12-14 16:15 IMS：LTE(VoLTE) 实机注册成功并保持，另修好两处新阻塞。**
`SetCurrentModes` 切到 LTE 后本网驻留，原生 D-Bus `Start("volte-sms")` 注册成功：`active-services=5`
（语音+短信）、`EIREG` RAT 0→`lte`、`ESIPREGINFO` 0/200，保持 210 秒不变；无承载、无通话、
`md_exceptions=0`、DMA `faulted=N`。本轮修复：(1) 崩溃启动遗留的语音意向现在可用
`scripts/pecm30-speech-intent-reconcile.py` 有据回收（异启动、锁空闲、无持有者，12 项测试）；
(2) 确认**厂商 Android 每次启动都会改写 nvdata/nvcfg/protect1/protect2，而 nvram 恒定**，
跨启动固定哈希门禁因此失效，改为每启动记录基线（`scripts/pecm30-ims-nv-baseline.py`）。
**`Stop` 仍未再尝试**（上一轮的拒绝→隔离→MCU fatal 未修），业务短信/通话/自动注册未验收。
五块原始 NV 在 Linux 下只读且本启动内哈希稳定。见 [LTE 实机注册](docs/pecm30-ims-lte-native-20261214.md)。

**2026-12-14 15:18 IMS：NR 曾注册成功，现已注销，基带异常，未切换 LTE。**
注册确认后 2076 秒仍为服务 5。单次 `Stop` 后接口下线确认遭拒，驱动保持隔离；32 秒时内核记录一次 MCU fatal，语音通道未确认、MM 处于故障态。已停止 LTE 与正常重启流程，不得重放、强拆 DMA 或清租约。五块原始 NV 只读且哈希一致。见 [停用现场](docs/pecm30-ims-stop-fault-20261214.md)。以下为历史状态。

**2026-12-14 IMS：手机端按需激活入口及关停顺序已部署。**
NR 注册确认后 1066 秒，仍为同一 MM、助手、MUX 和语音/短信能力 5。重复按需调用没有第二次注册，五块原始 NV 只读且哈希一致。已验证三项替身服务的停止顺序及实机依赖图，未关停真实基带。自然续注册、独立 LTE 注册及业务实测未验收。见 [按需激活与关停顺序](docs/pecm30-ims-continuity-20261214.md)。

**2026-12-14 IMS：实机 5G NR 专用注册成功，语音和短信服务位均已开放。**
`a7585fc8` 配合 `6b0aa09b` 独立入口，5.87 秒确认注册。`EIREG` 明确指向 NR，`ESIPREGINFO` 为 0/200，MM 报告 `registered=true`、`active-services=5`。保持 WLAN 默认、无普通蜂窝承载，五块原始 NV 只读且完整哈希一致。未测试真实 IMS 短信、VoNR/VoLTE 通话或音频，未验证本版 LTE 单独注册或自动续注册。只读查看：`bash scripts/pecm30-ims-registered-check.sh`。见 [NR 实机记录](docs/pecm30-ims-nr-live-20261214.md)。[VoPS 复查候选](docs/pecm30-ims-vops-final-20261214.md) 未部署。以下为历史记录。

**2026-12-14 IMS：修复注册快照与前缀确认交错时的误判。**
ARM64 旧版对照复现、新版通过。手机已存放 `6b0aa09b` 并完成只读检查，NR 驻网，未发起运营商注册。见 [注册确认同步](docs/pecm30-ims-prefix-sync-20261214.md)。

**2026-12-14 IMS：新注册入口已在手机通过只读检查，尚未发起运营商注册。**
独立入口 `4186e509` 已配对新驱动，未加载模块。正式发布仍为 `a7585fc8`，NR 驻网、VoPS 支持，五块原始 NV 哈希未变。无网卡 ARM64 模拟注册已通过。见 [注册入口及回放](docs/pecm30-ims-ra-client-20261214.md)。以下为历史记录。

**2026-12-14 IMS：修复重复 IPv6 通告仍按旧时间过期的问题，驱动候选未部署。**
在用版本仍为 `a7585fc8`，NR 驻网，IMS 未注册。候选通过主机、QEMU 和手机隔离回放，不能据此认定是历史实机故障原因。见 [未读取的重复通告](docs/pecm30-ims-freshra-20261214.md)。

**2026-12-14 IMS：已冷部署 `a7585fc8` 并恢复正常 Linux，NR 驻网、VoPS 支持，IMS 尚未注册。**
实机加载 `9bc93bb4`，新准入客户端和只读时间线均通过检查。未启动 IMS 专用承载、短信、通话或普通蜂窝联网测试。五块原始 NV 只读且哈希一致。见 [注册修复实机部署](docs/pecm30-ims-setlive-20261214.md)。以下为历史记录。

**2026-12-14 IMS：修正前缀刚确认就耗尽注册查询的问题，候选 `a7585fc8` 未部署。**
手机仍运行 `e7855200`，NR 驻网、VoPS 支持，IMS 未注册。模拟机验证迟到前缀、注册结果滞后且没有通知的路径；实机仅做只读观察及隔离回放，五块原始 NV 只读且哈希一致。见 [注册读回窗口与只读时间线](docs/pecm30-ims-settle-20261214.md)。以下为历史记录。

**2026-12-14 IMS 注册：NR 实机只读查询确认 VoPS 支持，尚未注册。**
`e7855200` 当前启动使用独立客户端 `0c9461a81e87`。未启动专用承载或消耗一次性检查。正式注册流程仅在无网卡模拟机验证。见 [NR 注册前查询](docs/pecm30-ims-nr-ready-20261214.md)。以下为历史记录。

**2026-12-14 IMS：#305 已冷部署 `e7855200`，实机加载插件 `e881b2ae`。**
修复主叫先振铃或接通、号码迟到时 MM 可能误判结束的问题，手机隔离回放 56 项通过。正常重启后 5G NR 本网驻留，WLAN 默认，四项服务正常，五块原始 NV 只读且哈希一致。IMS 仍未注册，未做真实短信、通话和联网测试。见 [主叫进度与冷部署](docs/pecm30-ims-fastcall-20261214.md)。以下为历史记录。

**2026-12-14 IMS：#305 已冷部署 `077cdcd4`，实机加载插件 `30e6f6b4`。**
正常启动后 NR 本网驻留、WLAN 默认、四项服务正常，语音通道 `claimed-idle`，五块原始 NV 只读且哈希一致。IMS 未发起注册；短信、VoLTE、VoNR 和媒体仍未实网验收。见 [冷部署与被动验收](docs/pecm30-ims-probelive-20261214.md)。以下为历史记录。

**2026-12-14 IMS：候选 `077cdcd4` 修复注册查询期间 VoPS 撤回再恢复、后续没有新能力通知的情况。**
已通过手机隔离回放、ARM64 模拟整栈和回退检查，未替换实机插件。手机仍为 #305 `8d71ca2c`，NR 驻网，IMS 未注册。见 [恢复后更新注册证据](docs/pecm30-ims-vops-probe-20261214.md)。以下为历史记录。

**2026-12-14 IMS：#305 已再次受控重启，独立准入客户端 `17434209` 已放到手机，不自启。**
NR 本网驻留、WLAN 默认，四项服务正常，五块原始 NV 只读且哈希一致。VoPS 短暂撤回后的恢复只在隔离环境验证；实机未发起 IMS 注册、短信、通话或蜂窝联网测试。见 [重启与语音准入复核](docs/pecm30-ims-recheck-20261214.md)。以下为历史记录。

**2026-12-14 IMS：#305 已部署 `8d71ca2c`，包含承载确认后恢复服务和 VoPS 撤回处理。**
已核验运行中的插件 `f726334f`、四项服务、三项 D-Bus 接口和五块原始 NV。NR 本网驻留，WLAN 默认，IMS 未注册。LTE/NR 下撤回与恢复仅做了隔离回放，不能代表运营商业务已可用。见 [语音能力撤回与部署](docs/pecm30-ims-vops-gate-20261214.md)。以下为历史记录。

**2026-12-14 IMS：修复重新注册时过早恢复短信和语音能力，候选 `c243e84b`，尚未安装。**
实机仍为 `237b03aa`，NR 驻网，IMS 未注册。候选在手机隔离回放和无网卡 ARM64 虚拟机中通过；不代表真实短信、通话或联网成功。见 [恢复能力与承载确认](docs/pecm30-ims-regrant-20261214.md)。

**2026-12-14 IMS：#305 已部署 `237b03aa`，修正 45 口接口事务与 58 口承载确认并发。**
正常 Linux 已恢复，5G NR 本网驻留、WLAN 默认、四项服务正常，原始 NV 五块只读且哈希不变。99 项控制器测试和手机 15 项隔离回放通过。IMS 未发起注册，未实测 NR 短信、VoLTE、VoNR 或联网。见 [修复与重启记录](docs/pecm30-ims-interlock-20261214.md)。以下为历史记录。

**2026-12-14 IMS：#305 已部署 `98fa744a`，音频建立期间撤销支持已装入正式 MM 和插件。**
5G NR 本地驻网，IMS 未注册，四项服务正常，未做短信、通话、音频和联网测试。原始 NV 仍只读，保留本次启动的一次性检查。见 [联合部署](docs/pecm30-ims-cutlive-20261214.md)。以下为历史记录。

**2026-12-14 IMS：音频建立期间撤销，候选已在手机隔离环境验证，未替换服务。**
正常系统仍为 `4003dd56`、IMS 未注册、语音空闲。新增用例覆盖挂断与 ON 完成回调同轮就绪，不表示通话或音频已实测。见 [撤销在途语音建立](docs/pecm30-ims-cutoff-20261214.md)。

**2026-12-14 IMS：#305 已冷部署 `4003dd56`，新助手与实际插件摘要一致。**
5G NR 本地驻网，语音空闲，四项服务正常。当前启动未消耗一次性检查、未申请 IMS 注册，未测试短信、通话、音频或联网。见 [正式部署及监听器验证](docs/pecm30-ims-iflive-20261214.md)。以下为历史记录。

**2026-12-14 IMS：运行版 `5c310f33` 的专用助手入口会拒绝本版插件。已修复并预存 `4003dd56`，尚未切换。**
同时修正上线已获 OK、助手仍等待前缀时，提前下线使启动直接失败的问题。真实系统仍为 #305、IMS 未注册，未触发真实助手、短信、拨号或联网。见 [助手版本匹配与提前下线](docs/pecm30-ims-ifdown-20261214.md)。

**2026-12-14 IMS：#305 冷部署 `5c310f33`，已确认运行中的 MM 私有挂载及 VoPS 插件。**
5G NR 驻网，语音 `claimed-idle`，四项只读检查通过，IMS **未注册**。未发起注册、短信、通话或联网测试。五块原始 NV 只读且哈希一致。见 [实机联合部署](docs/pecm30-ims-mmlive-20261214.md)。以下为历史记录。

**2026-12-14 IMS：非测试版 MM 与新插件通过手机隔离装载，联合候选 `5c310f33` 已预存。**
正常系统仍为 #305、系统 MM 与 `dda778bd`，IMS 未注册。三次中断及回退使用内存副本，未改正式服务。见 [MM 私有挂载与冷安装候选](docs/pecm30-ims-mmservice-20261214.md)。

**2026-12-14 IMS：已在 ModemManager 1.24.2 候选中修复音频异步切换漏事件。**
原版可复现建立期间挂断漏清理、清理期间接续漏建立。补丁在本地及手机隔离夹具通过，未安装到正式系统。见 [通话音频异步复核](docs/pecm30-ims-incall-20261214.md)。

**2026-12-14 IMS：修复旧 VoPS 通知误挡新查询，`10198453` 已预存、未安装。**
三组无网卡 ARM64 回放通过；实机仍为 #305 `dda778bd`，NR 驻网、IMS 未注册。见 [VoPS 查询与通知顺序](docs/pecm30-ims-vops-order-20261214.md)。

**2026-12-14 IMS：#305 已冷部署 `dda778bd`，实机正常释放并重新持有语音通道。**
已核实运行中的 MM 映射新插件。NR 驻网，四项只读检查通过，VoPS 与 SMS over IP 为真，**IMS 未注册**。原始五块 NV 只读且哈希不变。没有进行真实短信、通话或联网测试。见 [冷部署和语音通道释放](docs/pecm30-ims-retire-20261214.md)。以下为历史记录。

**2026-12-13 IMS：已修复候选插件中通话编号误绑定，`dda778bd` 已预存，尚未安装。**
在用版本仍为 `87629d55`，NR 驻网、语音空闲持有，IMS 未注册。手机隔离回放 46 项、独立 MM 装载 5 组和无网卡 ARM64 回放 3 组通过。见 [通话编号冲突与候选包](docs/pecm30-ims-match-20261213.md)。

**2026-12-13 IMS：注册客户端已补上返回和复读时的语音、短信资格检查。**
实机仍是 `87629d55`，语音空闲持有，IMS 未注册。独立客户端 `92416bcc703d` 只读取了已有状态。无网卡 ARM64 回放通过 LTE、NR 及 VoPS 撤回三组场景；不代表真实运营商验证。见 [注册结果复核](docs/pecm30-ims-finalcheck-20261213.md)。

**2026-12-13 IMS：#305 已部署 `87629d55`，实机语音通道首次达到 `claimed-idle`，四项基带只读检查通过。**
已修复 MM 启动权限及 `AFA0 → AF70` 误拒，实机 RX 2、TX 1，SHM/USIP 就绪。当前 5G NR 驻网，VoPS 与 SMS over IP 配置均为真，IMS **未注册**，没有短信、通话或联网测试。原始 NV 五块只读且哈希一致。见 [冷启动和只读检查](docs/pecm30-ims-alive-20261213.md)。下列条目为历史记录。

**2026-12-13 IMS：已从 #304 自主重启，实机运行 #305 和 `1288451d`，5G 驻网恢复。**
射频关闭、9 个上下文均停用后正常释放 DMA，基带掉电、两次临时启动和 7 项安装均通过。原始 NV 五块只读且哈希一致。已在手机临时修正 MM 权限，语音设备打开但握手未通过。没有尝试 IMS 注册、短信、通话或上网。见 [实机交接和首次语音初始化](docs/pecm30-ims-radiooff-20261213.md)。

**2026-12-13 IMS：真机仍在 NR 驻网，旧插件拒绝主动读取，未证实 IMS 注册。**
当前 #304 `GetStatus` 返回未注册，单次 `Refresh` 在插件内被拒绝，未获得新的基带读数。旧 DMA 仍在运行；未重启或切换预存包。已修复配置确认前脱网后仍发布注册成功的问题，新插件通过本地回归和手机隔离回放，未装入运行中的 MM。见 [实机复查、提前脱网与隔离交接](docs/pecm30-ims-refresh-20261213.md)。

**2026-12-13 IMS：修复分段提交被段间接收确认打断的问题。**
新版在已确认分段与下一段之间优先处理接收确认，随后重新核验提交资格，只继续未入队的部分。目标机沙箱 31 项合成回放、隔离安装回滚和 #305 虚拟机 LTE/NR 模拟注册通过。新包 `1288451d` 已单独预存，实际仍运行 #304；未进行真实短信、通话或联网测试。见 [段间确认与中止](docs/pecm30-ims-smsqueue-20261213.md)。

**2026-12-13 IMS：候选包已预存到目标手机，隔离部署、加载和回滚通过，未切换在用版本。**
手机上的独立内存副本在第 3/7 项交换后中断，恢复发布后由原机 MM 加载候选插件，回滚时 74 项原文件身份全部匹配。实际系统仍是 #304，旧 DMA 运行中；只读入口按预期拒绝，五块原始 NV 仍只读。新注册检查同时核对助手、接口代次和队列。未证实运营商 IMS 注册或 NR 短信、VoLTE、VoNR 可用。见 [预存与部署验证](docs/pecm30-ims-deploy-20261213.md)。

**2026-12-13 IMS：修复通知触发注册时 `Start` 返回旧状态，接入单次注册流程，未部署。**
`pecm30-ims-admission-20261213/stage-v1` 在无网卡 ARM64 虚拟机验证模拟 LTE、NR 两种返回路径；手机隔离总线 41 项通过。旧端口故障不等于此次发现的状态发布竞态。实机 #304 仍未证实运营商 IMS 注册，未做短信、通话或联网测试。见 [单次注册与返回值一致性](docs/pecm30-ims-admission-20261213.md)。

**2026-12-13 IMS：修复迟到 IPv6 前缀导致最后一次注册查询过早用尽的问题，未部署。**
`pecm30-ims-readback-20261213/stage-v1` 保持原 90 秒时限及复查上限。独立 3/59 号模拟串口的 ARM64 回放中，约 55 秒才出现前缀且无注册通知，地址确认后末次查询读到模拟注册；同机沙箱 19 项通过。实机 #304 仍未注册，五个 NV 原块只读；旧 DMA 不能安全热换。详见 [注册读回与回放](docs/pecm30-ims-readback-20261213.md)。

**2026-12-13 IMS：已将内核语音持有快照、MM 密封日志与 IMS 助手接入同一离线候选。**
`pecm30-ims-speech-handoff-20261213/stage-v1` 在隔离进程中验证两轮合成状态转换和日志原子更替，覆盖故障撤销与锁丢失；无网卡 ARM64 虚拟机通过模拟 LTE、NR 及持有者异常退出。不是运营商注册或通话成功。当前 #304 未部署新版本。见 [持有凭据交接](docs/pecm30-ims-speech-handoff-20261213.md)。

**2026-12-13 IMS：修复冷语音先于 MM 总线导出而永久失败的问题，未部署。**
无网卡 ARM64 虚拟机内，实装版本 MM、修正插件与语音驱动代码完成空闲接管、模拟 LTE/NR 注册前后归属复核及正常释放；杀死 MM 不会被当作已释放。新候选为 `pecm30-ims-speech-stack-20261213/stage-v1`，旧 `speech-stage/stage-v3` 仅作对照。未验证运营商注册、通话、短信或真实音频。详见 [语音接管回放](docs/pecm30-ims-speech-stack-20261213.md)。

**2026-12-13 IMS：语音冷包、回退和启动只读检查已完成离线验证，未部署。**
实机复现 MM 继承 `CAP_SYS_ADMIN` 会违反语音平台要求；候选用 `setpriv --inh-caps=-all` 清理，不移除地址族限制。35 项冷包采用七项文件交换，安装与回退共 16 处中断恢复通过。手机沙箱确认预期权限位；当前 #304 仍未注册，旧 DMA 在运行，未强停或重启，无真实短信、通话、联网测试。见 [语音冷包与继承权限](docs/pecm30-ims-speech-stage-20261213.md)。

**2026-12-13 IMS：语音冷启动串口冲突已在独立候选中修正，未部署。**
开启语音时驱动拒绝旧自检用的 `/dev/ccci_at`。候选改用原生 TTY 并交还 MUX，新增 MM 语音归属核验和显式退役后的关停检查。手机沙箱通过 11 项串口及 12 项归属回放，未接触真实语音口。真机仍是 #304，IMS 未注册，旧 DMA 不能有序停止，五块原始 NV 保持只读。VoLTE、VoNR、NR 短信尚未实证。见 [语音启动与关停](docs/pecm30-ims-tty-20261213.md)。

**2026-12-13 IMS：修复等待首个前缀时过早脱网导致下线丢失，未部署。**
#305 无网卡虚拟机使用完整 ARM64 插件，通过 LTE 早到注册、NR 迟到注册、NW DETACH 加 5636 拒绝三项回放，另有 11 套 208 项回归通过。新正常启动只读预检已拒绝现有 #304。真机仍未注册，旧 DMA 无有序关停接口，原始 NV 只读及哈希一致。模拟结果不代表运营商、短信、VoLTE 或 VoNR 实测成功。见 [完整插件回放与下线](docs/pecm30-ims-withdraw-20261213.md)。

**2026-12-13 IMS：修复启用监听期间快速主叫进度丢失编号，候选未部署。**
仅在监听成功且同代唯一拨号对象仍匹配时补编号，不缓存号码。12 套 133 项本地回归、手机 40 项隔离语音回放和 5 种虚拟 MM 配置通过。USB 已按固定序列号恢复，#304 仍未注册，旧 DMA 运行且不支持有序停止。原始 NV 只读和哈希一致。未发送真实短信、拨号或联网。见 [主叫进度与编号](docs/pecm30-ims-earlybind-20261213.md)。

**2026-12-13 IMS：修复驱动和助手拒收双无限寿命 IPv6 前缀，未部署。**
RFC 7066 §2.3 所述的前缀现在可通过隔离交付。手机内核实测合成通告能产生动态 `kernel_ra` 地址，下线后清除。驱动函数、终端回报仍为模拟，尚不知原机两包是否为此类通告。本地 14 套 220 项、手机 70 项隔离回放及 12 项内核地址测试通过。#304 未注册，旧 DMA 运行，原始 NV 块只读且哈希一致。见 [双无限寿命前缀](docs/pecm30-ims-infinite-20261213.md)。

**2026-12-13 IMS：修复网络脱离至接口下线期间的旧服务误报，候选未部署。**
专用 2 口收到 `NW DETACH` 后立即撤销注册能力和语音代次，不把脱网当成释放凭据。旧现场三次注册查询在脱网前就已经失败，根因仍未证实。本地 14 套 214 项、真实串口解析器 1,800 组分片、手机 69 项隔离回放及 5 种虚拟 MM 配置通过。#304 仍未注册，旧 DMA 运行，原始 NV 只读且哈希一致。未重启或测试短信、通话、联网。见 [脱网状态处理](docs/pecm30-ims-detach-20261213.md)。

**2026-12-13 IMS：增加按有线插孔选择通话参数与路由的可选策略，默认关闭、尚未部署。**
只读实测原机 `CARD` 层两个插孔开关均关闭，候选探针识别 Hostless 21，选择听筒。三极、四极、重复选路和中途变化仅模拟验证，未开音频。13 套 103 项本地回归、5 种手机隔离 MM 配置通过。#304 仍未注册，旧 DMA 运行，原始 NV 只读且哈希一致。未做真实短信、通话或联网测试。候选 `out/pecm30-ims-jack-20261213/stage-v1`，见 [通话耳机选路](docs/pecm30-ims-jack-20261213.md)。

**2026-12-13 IMS：专用候选不再静默跳过 IPv6 前缀处理，尚未部署。**
助手缺失或路径不安全时在首条命令前拒绝；旧版握手不再进入 RSRA，首次上线不接受跳过前缀处理的普通完成应答。14 套本地 211 项、手机 66 项隔离回放、3 项助手入口和 5 种虚拟 MM 配置通过。#304 仍未注册，旧 DMA 运行，五个 NV 原块只读且哈希一致。没有真实注册、短信、通话、音频或蜂窝联网测试。候选 `out/pecm30-ims-prefixgate-20261213/stage-v1`，见 [前缀助手启动检查](docs/pecm30-ims-prefixgate-20261213.md)。

**2026-12-13 IMS：修复启用语音监听时丢失进度及停用后被旧回包重新开启的问题，尚未部署。**
同代有效的早到进度只在监听启用成功后合并，取消和销毁后丢弃。12 套本地 130 项、手机 28 项隔离回放、5 种私有 MM 配置通过。现场 #304 未注册，旧 DMA 运行，五个 NV 原块只读且哈希一致。未进行真实短信、通话、音频或蜂窝联网测试。候选 `out/pecm30-ims-voicearm-20261213/stage-v1`，见 [语音监听时序](docs/pecm30-ims-voicearm-20261213.md)。

**2026-12-13 IMS：短信提交逐段检查本轮启用结果和发送能力，尚未部署。**
停用时保留已确认的第一段，不继续入队下一段；只收模式仍可接收和确认。12 套本地 122 项、手机 30 项模拟回调及 5 种隔离 MM 配置通过。现场 #304 未注册，旧 DMA 运行，五个原始 NV 块只读且哈希一致。未做真实短信、通话、音频、联网或注册测试。最新候选 `out/pecm30-ims-smsgate-20261213/stage-v1`，见 [短信提交条件](docs/pecm30-ims-smsgate-20261213.md)。

**2026-12-13 IMS：修复候选驱动对含源链路层选项的 IPv6 通告的拒收，尚未部署。**
在与实际 DPMAIF 一致的网卡标志下，手机隔离 TUN 能处理携带 SLLAO 的 96/104 字节通告。保留地址、路由和零 TX 限制，增加不含地址的接收原因。14 套本地 189 项、手机 10 项内核对照及 57 项控制器回放通过。旧两包内容未知，不能据此认定注册失败原因。#304 仍未注册、旧 DMA 运行，五个 NV 原块只读且哈希一致。未进行真实短信、通话、音频或蜂窝联网测试。最新候选 `out/pecm30-ims-ndopt-20261213/stage-v1`，见 [通告选项与诊断](docs/pecm30-ims-ndopt-20261213.md)。

**2026-12-13 IMS：已注册会话按服务分别处理能力变化，尚未部署。**
撤销语音不再连带撤销仍被确认的短信，撤销短信立即禁提交且保留持续可用的语音代次。仅短信配置不再显示语音，未请求的视频不作为可用服务。14 套 191 项本地回归、手机 56 项隔离回放及 5 种独立 MM 配置通过。实际 #304 仍未注册，旧 DMA 运行，NV 五个原块只读、哈希匹配。无真实短信、通话、音频或蜂窝联网测试。最新候选 `out/pecm30-ims-services-20261213/stage-v1`，见 [按服务管理 IMS 能力](docs/pecm30-ims-services-20261213.md)。

**2026-12-13 IMS：修复早注册、接口换代时漏报迟到 IPv6 地址，尚未部署。**
注册查询结束不再提前取消地址等待，换代不继承旧注册。14 套 187 项本地回归、手机 52 项隔离 TUN 回放及 5 种私有 MM 配置通过。现场 #304 未注册、旧 DMA 在运行；NV 五个原块只读、哈希匹配。未作真实短信、通话、音频或蜂窝联网测试。最新候选 `out/pecm30-ims-rebind-20261213/stage-v1`，见 [注册与前缀时序](docs/pecm30-ims-rebind-20261213.md)。

**2026-12-13 IMS：修复来电和释放时列表刷新失败、等待状态残留，尚未部署。**
候选仅对已确认的 IMS 进度有限重试，并在成功合并列表后重新判断等待。14 套 185 项本地回归、182 种串口分片、手机 20 项隔离回放与 5 种私有 MM 配置通过。现场 #304 未注册，旧 DMA 仍运行，五个 NV 原块只读、哈希匹配；未测试真实短信、通话、音频或蜂窝数据。最新候选 `out/pecm30-ims-offer-20261213/stage-v1`，见 [IMS 来电与刷新](docs/pecm30-ims-offer-20261213.md)。

**2026-12-13 IMS：支持相同 IPv6 通告续期，尚未部署。**
修复第二条相同 RA 直接使会话失效的问题。手机隔离 TUN 已验证连续两次续期后地址超过初始首选寿命仍有效，停止续期后旧凭据失效。本地 13 套 172 项、手机 50 项隔离回放及驱动模拟通过。实际 #304 仍未注册，旧 DMA 运行、无有序停机接口，五个 NV 原块只读、哈希匹配。没有短信、通话、音频或蜂窝联网测试。最新候选 `out/pecm30-ims-renew-20261213/stage-v1`，见 [相同 RA 续期](docs/pecm30-ims-renew-20261213.md)。

**2026-12-13 IMS：原厂注册报告的 LTE/NR 诊断已接入候选，未部署。**
历史三次记录均未注册，RAT 10 是可由未注册路径生成的回退值，不证明制式。候选仅在匹配完整报告时提供制式提示，不能据此开启短信或语音。8 套 112 项本地回归、目标机 3 项 ARM64 回放和 5 种隔离 MM 配置通过；#304 仍未注册，旧 DMA 活动，NV 原块只读、哈希匹配。未进行短信、通话、音频或蜂窝联网测试。最新候选 `out/pecm30-ims-access-20261213/stage-v1`，见 [IMS 接入制式证据](docs/pecm30-ims-access-20261213.md)。

**2026-12-13 IMS：修复附加链路地址先到时漏掉 IPv6 前缀，尚未部署。**
候选保留原接口的前缀等待，核实内核实际继承的地址标识。20 套 267 项本地回归、手机 6 项地址实验和 48 项隔离回放通过。#304 仍未注册，旧 DMA 运行且没有有序停机接口；五个原始 NV 块只读且哈希匹配。无短信、通话、音频或蜂窝联网测试。最新隔离安装候选为 `out/pecm30-ims-iid-20261213/stage-v1`，见 [附加地址与 IID](docs/pecm30-ims-iid-20261213.md)。

**2026-12-13 IMS：修复接口上线、全局地址确认和 MTU 交错时中断注册的问题，未部署。**
候选可按到达顺序处理同一接口的一次附加链路地址与一次 MTU 更新，并处理迟到前缀与 MTU 同时到达。18 套 243 项本地回归和手机 45 项隔离回放通过。实际 #304 仍未注册，旧 DMA 活动，原始五块 NV 只读且哈希匹配。无短信、通话、音频或蜂窝联网测试。后续候选为 `out/pecm30-ims-overlap-20261213/stage-v1`，见 [IMS 接口事件交错](docs/pecm30-ims-overlap-20261213.md)。

**2026-12-13 IMS：修正接口切换时误报可用、注销后沿用旧语音状态，未部署。**
在 MM 插件候选中区分基带注册读数和服务可用性。下线事件到达即撤销旧状态；接口忙时丢失注册或所需能力后，重新取得注册须用新代次。16 套 198 项本地回归、目标机 37 项隔离回放及虚拟 MM 加载通过。现场 #304 的旧 DMA 仍活动，IMS 未注册，五个原始 NV 分区只读且哈希匹配。未测试短信、通话、音频或蜂窝联网。后续候选为 `out/pecm30-ims-boundary-20261213/stage-v1`，见 [注册和服务状态边界](docs/pecm30-ims-boundary-20261213.md)。

**2026-12-13 IMS：修复重复来电、释放残留与 MM 的 `ims` 属性错误，候选尚未部署。**
手机隔离环境中，原机 ModemManager 已加载候选，虚拟锁卡和就绪两条路径均可读取 `GetStatus`，就绪时导出 Voice。15 套 179 项本地回归、102 种串口分片、手机 13 项合成回放通过。实际 #304 旧 DMA 仍活动，IMS 未注册；五个原始 NV 块只读且哈希匹配。未发短信、拨号、测试音频或启用蜂窝数据。后续采用 `incoming/stage-v2` 对应的 #305 隔离安装候选，详见 [来电与 MM 属性验证](docs/pecm30-ims-incoming-20261213.md)。

**2026-12-13 IMS：更正来信确认命令，补齐普通及 IMS 状态报告，尚未部署。**
原机四条分支确认：`CMT/EIMSCMT` 用 `CNMA`，`CDS/EIMSCDS` 用 `ECDSCNMA`。本地 13 套 143 项、MM 真实解码和分派、手机隔离回放 26 项通过。WLAN 只读核验仍为 #304 旧 DMA 活动、IMS 未注册，原始五块 NV 只读且哈希匹配。没有实发短信、拨号或蜂窝联网。见 [确认分派与状态报告](docs/pecm30-ims-route-20261213.md)。

**2026-12-13 IMS：修正忙时漏查、迟到前缀及会话失效后仍报注册，未部署。**
本地 16 套 198 项、目标手机隔离 TUN 回放 33 项通过。当前 #304 仍为旧 DMA 活动、IMS 未注册；未确认旧包内容，未将回放结果当作实网注册证据。五个原始 NV 块只读且哈希匹配，未测试短信、通话、音频或蜂窝联网。下一版本需独立冷关停后安装。见 [注册时序和失效撤销](docs/pecm30-ims-watch-20261213.md)。

**2026-12-13 IMS：普通语音呼叫列表候选已接入 MM，仍未部署或实际注册。**
原机 RIL 将 IMS 与普通呼叫列表分开处理。新版在有语音能力且已注册的专用会话中，依据原厂 EAIC/ECPI 维护模式 20 条目，仅补充成功 CLCC 列表未返回的编号。13 套本地测试 147 项通过，手机无基带沙箱回放 7 项语音状态和 23 项接口场景。实机仍为 #304、旧 DMA 活动，五个原始 NV 只读和哈希无变化。未拨号、接听、发短信、测试音频或蜂窝联网。详见 [IMS 呼叫列表](docs/pecm30-ims-voice-20261213.md)。

**2026-12-13 IMS：修复接口换代后的状态误报和六口提交检查，#305 只读内核及冷安装包待部署。**
旧版接口下线后 `GetStatus` 仍可能报告语音和短信可用，替换非短信口后提交检查也可能放行。新版在手机隔离环境完成 23 项回放，本地 26 套 286 项通过。#305 已在 QEMU 验证五个原始 NV 分区首次枚举和重扫只读，尚未上机。实机仍为 #304 LHIF-v1、旧 DMA 活动、IMS 未注册；需独立冷关停，不能用新安装器关停旧会话。未进行短信、通话或蜂窝联网测试。见 [注册状态、NV 只读与隔离安装](docs/pecm30-ims-early-20261213.md)。

**2026-12-13 IMS：修复接口重建后沿用旧注册的错误，加入故障停机候选，尚未部署。**
在回放中复现第二代接口复用第一代注册。新版需重新取得有效注册状态；仅接口上线不算成功。23 套 228 项本地测试、手机 23 项隔离 TUN 回放及停机模拟通过。实机仍是旧 LHIF-v1、DMA 活动、IMS 未注册，不能用新停机接口处理旧会话。五个原始 NV 分区只读和哈希通过，未重试注册、发短信、拨号或启普通数据。见 [接口换代与有序停机](docs/pecm30-ims-park-20261213.md)。

**2026-12-13 IMS：专用 IPv6 前缀接收与全局地址确认已接入候选，未部署。**
候选支持按代次暂存一条受限 RA、确认接口后放行、由内核生成地址并复核、45 口回报。默认不启用。21 套 192 项本地测试、手机 23 项隔离回放通过。当前 #304 上仍为 LHIF-v1，旧 DMA 活动，IMS 未注册，未执行短信、通话或联网测试。五个原始 NV 分区保持只读，哈希通过。详见 [受限接收和地址确认](docs/pecm30-ims-prefix-20261213.md)。

**2026-12-13 IMS：候选已补 MTU、IPv6 链路本地地址增删和启动换口保护，未部署，IMS 仍未注册。**
本地 21 套 177 项和手机隔离 18 项控制器回放、4 项 IPv6 内核对照通过。原厂先配置链路本地地址再放行接收；在 #304 私有 TUN 中，原策略不会由合成通告生成全局地址，限定策略可生成且不添加默认路由。真实两包仍未知，未将合成结果用于基带。旧会话 DMA 仍活动，未重试注册。五个原始 NV 分区只读、哈希通过。见 [IMS 接口处理与 IPv6 对照](docs/pecm30-ims-eif-20261213.md)。

**2026-12-13 IMS：发现原厂基带 RSRA 初始化缺失，候选已构建，尚未实机注册。**
对照原机 Android 和同机 RIL，补入按能力和原端口约束的初始化、下线拒绝独立处理及 IPv6 被动分类。20 套 157 项本地测试和手机隔离环境 6 项回放通过。运行中的 #304 LHIF-v1 在 helper 退出后又自主映射一次 Q3，累计 RX 192 字节、AP TX 0，IMS 未注册。旧驱动仍在私有空间；禁止按空闲流程热换或直接复位共享 DMA。五个原 NV 分区仍只读，哈希通过。见 [RSRA 证据与故障边界](docs/pecm30-ims-rsra-20261213.md)。

**2026-12-13 IMS：#304 已部署 LHIF delta-v1，首次 Q3 映射、IPv6 链路本地地址上线和基带确认通过，IMS 未注册。**
单次注册中 RX 1 包 96 字节被丢弃，AP TX 0。三次 CIREG 均为未注册；网络脱离后接口已 DOWN 且无地址，45 口拒绝下线确认（5636），后续接口 1 的映射未放行。MM 保留故障，DMA 仍在隔离空间，不能视为已释放。五个原 NV 分区只读、全量哈希通过。见[实机时间线](docs/pecm30-ims-lhif-live-20261213.md)。以下为历史记录。

**2026-12-13 IMS：实机确认两次 LHIF 队列 3 映射被拒绝，仍未注册。**
拒绝分别发生在接口 100、900 上线请求前约 1.16、1.77 ms。#304 仍是被动 `release-v11`，五个原 NV 分区只读且全量哈希匹配。专用队列、私有接口、MM 45 口确认和回退已做成差分候选，18 套 144 项离线测试通过。手机隔离 TUN 的两轮 IPv6 配置与回收、73 项来源校验和物理交接预检通过。只暂存未安装，未复位，未证明 IMS 注册。见[队列诊断与候选](docs/pecm30-ims-lhif-20261213.md)。以下为历史记录。

**2026-12-13 IMS：#304 被动 `release-v11` 已上机，LTE 驻网，IMS 未注册。**
具名 APN 配置获接受，出现两次 `EDRETRY: "ims"` 和 DLCI44 的 IPv6 接口请求（100、900）。手机没有 `ccmni0`，没有向基带回复接口已配置；这是一处实际缺口，尚未证明是唯一根因。两次补查均未注册，超时后保留故障会话。五个原 NV 分区只读及全量哈希复核通过。未发送短信、拨号、测试音频或普通数据。共享接口事件分发仅在本地 ARM64 候选实现。详见[实机记录及 NetAgent](docs/pecm30-ims-netagent-20261213.md)。以下为历史记录。

**2026-12-12 IMS：修复 DLCI5 长提交与 IMS 注册、关停、接收确认交错，未部署。**
旧版在模拟长提交期间仍排入注册命令。新版在提交未终结时拒绝启动和关停，接收确认只留在本地队列；结果不明时不重发。被动 `release-v11/payload-v20` 已通过两次离线验包和 14 套 97 项回归。未访问手机、NV 或活动 COW，未测试真实业务。尚无现场 IMS 注册、NR 短信或 VoLTE/VoNR 成功证明。见[共享端口与关停保护](docs/pecm30-ims-dlci5-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复 APN 和注册命令跨端口续发，增加分轮观测，未部署。**
原机固件显示 APN 选型未通过不一定产生 `EIMSPDN: "reject"`，旧会话无该通知不能定位根因。新候选绑定 1/5/58 口的原对象，换口后不续发、不转交成功回执。`GetStatus` 区分本轮与历史的 APN、承载和拒绝通知。被动 `release-v10/payload-v18` 通过离线验包和 14 套 97 项回归，五分区本地备份 8 项校验通过。未访问手机及活动 COW，未做短信、通话或联网测试，仍无现场注册证明。见[IMS 选型与端口绑定](docs/pecm30-ims-selection-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复原机带地址列表的激活通知漏确认，以及注册提前返回，未部署。**
原机 MD 组包代码证明 `EIMSPDN` 激活通知在接口号后追加两组计数和地址。旧版没有发出确认；新版七组合成格式各确认一次，未将地址写入状态。`Start` 还会等在途和排队的承载应答结束。被动 `release-v9/payload-v16` 通过验包及 14 套 97 项离线回归。旧 v24 仅见 `init`，未见 `notify`，本修复尚不能解释此前未注册。未访问设备、NV/COW 或测试真实业务。见[承载激活格式与确认](docs/pecm30-ims-pdn-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复接收提前确认、停用后复活、同名换口及关停后重发诊断命令，未部署。**
接收端在 `CNMI` 成功前只排队，不发送确认；失去原命令口或确认结果不明时不盲重放。私有 D-Bus 复现的关停后查询已在三种时序下拦截。ARM64 被动 `release-v8/payload-v14` 通过验包和 15 套 106 项离线回归，本地五份 NV 现状备份校验通过。未访问手机或活动 COW，未做真实短信、通话和联网测试。仍无 IMS 注册、NR 短信或 VoLTE/VoNR 成功证明。详见[短信接收与关停后的诊断请求](docs/pecm30-ims-delivery-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复停用途中再次注册却误报成功的问题，尚未部署。**
新旧候选同条件复现：旧版误报已清理并移除两份模拟意图；新版等退订返回后报告冲突，保留两份意图。新增原机 `EREGRT` 四字段被动观察，不改变注册时限或触发重试。被动 `release-v7/payload-v12` 通过 ARM64 构建、验包及 13 套 95 项离线测试。未访问手机、NV/COW 或测试业务，未证明注册成功。见[停用冲突与重注册通知](docs/pecm30-ims-session-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修正非蓝牙通话 PCM 时钟，尚未部署，未证明 IMS 注册。**
本机 HAL 两段 ARM64 仿真和两份选项均确认听筒、扬声器、四极及三极耳机采用 48 kHz，MD 枚举 3。自动认领开发版 `payload-v11` 不再使用早期 16 kHz；此处不是空口编码率或声学验收。
`release-v6` 只接受被动 `payload-v10`，语音端口保持关闭。17 套 114 项离线测试通过，未操作手机、NV/COW 或业务。NR 短信、VoLTE、VoNR 与运行中切路仍待验证。见[原机非蓝牙通话时钟](docs/pecm30-speech-rate-20261212.md)。以下为历史记录。

**2026-12-12 IMS：新增 VoPS 通知和语音启用前撤回保护，尚未部署。**
原机 RIL 与 MD 证明 `+CIREPI: 1,0` 首字段为正，不能解读成 VoPS 被撤回。新控制器在语音准备阶段若遇真实撤回，等待在途操作结束，清理已取得的订阅和报告设置，不发启用配置。独立短信路径不受影响。`EIRS/EIDRS` 仅保留原始整数，不当成注册或关停证明。
被动 `release-v5/payload-v8` 完成 ARM64 构建、验包和 89 项离线回归。未访问手机、NV/COW 或测试业务，尚无 IMS 注册、NR 短信及 VoLTE/VoNR 成功证明。见[原机通知和 VoPS](docs/pecm30-ims-indications-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复注册通知早于查询终态时的误成功，增加有界的迟注册读回。**
旧 v24 首查后至清理前有 90.270656 秒未见 `CIREG?` 或 `CIREGU`，不能证明期间是否曾注册。新控制器仅在显式 Start 仍等待时最多补查两次，不重放激活，终态前不放操作锁。被动候选 `release-v4/payload-v6` 已离线验包，113 项回归通过。未部署、未连接手机、未动 NV/COW 或测试业务，仍无 IMS 注册及 NR 短信/VoLTE/VoNR 成功证据。
见[注册读回与竞态修正](docs/pecm30-ims-registration-window-20261212.md)。以下为历史记录。

**2026-12-12 IMS：修复启动清单与语音通道释放，已离线接入两阶段维护；未部署，尚无 IMS 注册成功证据。**
原 `release-v1/payload-v3` 作废：真实 radio 启动脚本只接受 12 个安装路径，旧包实际有 50 个。新 `release-v3` 只接收 150 项被动 `payload-v4`；151 项 `payload-v5` 是冷启动空闲握手开发版，不参与维护。
新版分别核对旧会话、隔离安装、物理交接证据和五块 NV 只读状态。正常 Stop 不退役语音通道，终态 PrepareShutdown 才可释放。188 项离线测试通过，含 111 个文件进程中断边界；物理停机、复位、基带与声卡并未实测。
本地五份 NV 备份共 176 MiB，SHA256 和大小与归档交接记录相符，非已证实的实验前快照。未访问手机或活动 COW，未发 AT、重启、刷写或测试短信/通话/联网。新窗口未获授权。
见[语音终态与两阶段维护](docs/pecm30-speech-terminal-mm-20261212.md)。以下为历史记录。

**2026-12-12 IMS 隔离文件安装/回退和语音空闲握手已在本地验证，仍未部署或证明注册。**
`release-v1` 绑定 #304 `boot-v4`、150 项被动 `payload-v3` 及现用 v24 来源。先更新启动保护脚本，再切换 MM、共享 APN worker 和媒体组件；回退恢复旧插件和 worker，但保留原五块 NV 的启动只读保护。没有回写原分区或合并 COW。
109 个正反向文件边界及 5 个跨阶段检查点通过进程退出恢复测试。停机、NV 和物理交接用明确替身，不是手机验证。另一个 ARM64 开发候选 `mm-idle-v1` 可单独处理 Alive/CLAIM，不提前复制参数或打开音频，未替换被动包。
实机最近只读记录仍是原 v24/旧 boot，未装新保护脚本；这份记录未读 NV。未复用旧授权、重启、发送 AT、发声、测试短信/通话或联网。**两阶段物理交接、统一语音启用与退出、IMS 注册和 NR 短信/VoLTE/VoNR 仍待完成。**
见[隔离安装与空闲语音通道](docs/pecm30-speech-cold-transaction-20261212.md)。以下为历史记录。

**2026-12-12 #304 与149项被动语音冷资格包已本地构建/验包，未部署。**
保留原安全 ramdisk/正常 DTB 和 LK release 算法，换入含 Hostless_Speech 的新 Image，重算启动布局并通过两镜像各4项 Unicorn；原72项 linux 修改未动。构建也重编了已有电源域源码，不能称仅语音差异或已实机验证。
新 MM/同版 APN worker、匹配 speech MD、真实 helper、pool 与 WP门禁/派生 monitor/jack 组成自包含包；跨组件协议/pins、原 NV保护floor与精确inventory验证通过。工厂 disabled 与 speech_port=0 配对，额外 MM权限仅暂存，不默认授予。
新启动9项/资格包16项、官方 WP0.5.19规则真实merge、namespace内root exec及原启动/APN/语音/NV回归通过；没有连接/重启手机、AT/声音/短信/拨号/移动数据或目标NV/COW访问。
**payload仍 deployment_eligible=false，没有新 speech安装/回退事务、媒体停机证明或实机验收；不代表IMS注册/VoLTE/VoNR成功。** 新维护窗口未答复，不复用旧许可。下一步补受保护的冷安装/回退及统一启用策略。
见[语音冷镜像和被动资格包](docs/pecm30-speech-cold-20261212.md)。目标继续；下方为前阶段记录。

**2026-12-12 真实语音平台装配/冷 opt-in 绑定入口已本地实现，尚未部署到手机。**
现有后端不再只靠外部注入：从固定 root 配置、真实物理 binding/epoch/generation、NV五块只读、健康与精确权限门禁装配参数池/helper/journal/public latch，并经 MM 原生代理做最终生命周期绑定；默认缺配置/disabled为passive，热改不自动重试。
生产代码只检查权限，不授予：NNP1、精确 `0x2210c0`、无继承/ambient；所选参数提前验包，任何NV RO或scope变化均拒绝，不修保护、不回写COW。仅装配不打开声卡/基带或发ON。
新7组真实装配/绑定联测（物理/NV/MM对象边界为明确fixture，真实namespace能力与文件系统）、既有MM/IMS/语音/NV/APN回归及ARM64 Werror/96项manifest/链接通过；平台核心静态分析0诊断。
这仍是 fixed-profile bring-up，不是协商策略。完整一致冷包、运行中控制、维护最终退役/服务退出和实机验收仍缺，IMS/VoLTE/VoNR未证明成功；本轮未连接/修改手机或访问目标NV/COW。
见[冷启动平台装配及接入边界](docs/pecm30-speech-platform-20261212.md)。目标继续，未标记成功；下方为前阶段记录。

**2026-12-12 运行中 WP 门禁认证已本地补齐并接入后端，未部署/正式绑定。**
复用原 RD 的认证用户总线，核对实际 Gate owner/UID/PID、用户 systemd 的 wireplumber.service MainPID/运行状态、当前 monitor generation/policy 与实际 ALSA card；旧/混装/重启后的策略不能凭磁盘文件通过。
首启必须 clear，活动时允许自己的 latch 阻断；结构/服务身份变化立即撤销证明并保留原预约/意图，不自动接管。后端固定公共目录，拒绝认证 A 却写 latch 到 B。
15组认证联测（含真正加载 WP Lua/RD/DBus 模块；session/systemd边界为fixture）、12组策略fixture、11组后端及原语音/MM/IMS/NV/APN回归通过；ARM64 Werror、92项manifest/链接与静态分析通过。
一致冷包、正式实例化/协商、维护退役及实机验收仍缺，目标旧内核不能只热装用户态；IMS注册/VoLTE/VoNR尚未证明。本轮无设备连接、部署、AT/声音/短信/拨号/联网或目标NV/COW访问。
见[运行中门禁认证及接入边界](docs/pecm30-speech-media-attestation-20261212.md)。目标继续，未标记成功；下方为前阶段记录。

**2026-12-12 逐通话持久媒体门禁已本地实现/联测，未部署；IMS 仍未证明注册成功。**
真实后端在私有路由快照持久化后、首项控制写入前发布独立公共 latch；仅 RESET、PCM stop 和路由恢复完成后、仍持预约/guard时移除，正常 idle 不因长期 channel intent 存在而禁用媒体。
新增原生 WP 同步检查/文件监控、派生官方 ALSA monitor 和 jack helper 候选，覆盖自动重建、迟到激活、旧 monitor/预约及延迟 profile 恢复；不新增常驻路由 daemon，不改 HiFi UCM。
6组文件系统、10组后端、1组真实 WP 模块/文件监控、10组 Lua fixture及既有语音/MM/IMS/NV/APN回归通过；ARM64 Werror、manifest/链接核验与静态分析通过。
**运行中 WP 的认证门禁证明、一致冷包和正式绑定仍未完成**，现用旧 WP 不会因本地候选存在而受保护；不能据此启用后端或宣称 VoLTE/VoNR 可用，也不声称阻挡全部 raw ALSA。
本轮未连接/更改手机、发 AT/声音/短信/拨号/联网测试，未访问目标 NV/COW；原分区只读及不回写约束不变。见[持久媒体门禁及剩余接入](docs/pecm30-speech-media-gate-20261212.md)。目标继续，未标记成功。

**2026-12-12 真实 Speech BackendOps 已本地组合并联测，尚未正式绑定或部署。**
新后端串起可信会话、标准预约、媒体 EX guard/FE 排空、固定参数池、静音路由、双向 Hostless PCM 与 MD ON/OFF/RESET；支持同一冷世代多次调用，显式退役才正常关闭通道。
路由首次写入前持久保存完整原始控制快照；root:0700/0600 意图用独占锁、原子事务及 fsync 保护，旧/中断/不可信文件拒绝接管，失败不删意图。
启动中取消可按真实未发布取消或已发布后的 OFF/RESET 两条路径收尾，不为满足 ACTIVE 证明而短暂启声；实际生命周期与新后端联测通过，运行故障可立即撤销 audio-ready。
9组真实组合状态机/真实文件系统测试（硬件/会话边界为明确 fixture）、生命周期16组、路由13组及既有 MM/IMS/语音/NV 回归通过；ARM64 Werror、链接核验和静态分析通过。
完整 IMS 注册、VoLTE/VoNR 音频仍未证明；实例化/协商策略、正式维护退役/崩溃启动门禁、权限与一致冷包仍待接入，默认不绑定新后端。不能据本地联测声称手机通话已可用。
本轮未连接手机、部署、重启、发 AT/声音/短信/拨号/联网测试，未访问目标 NV/COW；最后已知实机仍为 v24/faulted。见[真实语音后端组合与剩余门禁](docs/pecm30-speech-backend-20261212.md)。目标继续；下方同日记录为之前阶段。

**2026-12-12 原生语音路由组件已本地实现并链接，未部署，完整后端仍待组合。**
同一 raw ALSA control fd 锁定/读写/验证，覆盖89个内核 AFE matrix 控制及25个 codec/端点控制；不另开 UCM manager，不修改现有 HiFi。
四种原机输出 profile 从输出引脚全静音开始，按精确 enum 标签选择内部/耳机麦克风；3-pole 仍用机身麦克风。独立解静音/恢复授权、原始快照恢复、部分失败紧急输出静音及阶段期限均已补。
12组真实路由 C 测试（硬件 control/锁为明确 fixture，私有无声卡 namespace）、原 MM/IMS/语音回归及 ARM64 Werror/静态分析通过，不等于实机通路或完整卡所有权验收。
生产代码尚未实例化该组件；完整 BackendOps、真实预约/PCM/MD 组合授权、故障持久意图与正式冷包仍缺。IMS 注册成功、VoLTE/VoNR 音频均未证明。
本轮未连接手机、部署、重启、发 AT/声音/短信/拨号/联网测试，未访问 NV/COW；最后已知实机仍为 v24/faulted，不能把本地回归当注册成功。
见[原生语音路由与组合边界](docs/pecm30-speech-route-20261212.md)。目标继续，未标记成功。

**2026-12-12 语音通道正常终止原语已本地补齐，未部署；不是完整通话后端。**
新增显式 RELEASE：仅匹配的 managed owner 在 OFF/取消启动后的 RESET、软件队列及硬件 ring 排空、共享索引复核后正常关闭，不再无条件触发 EOWNERDEAD。
关闭不会自动发 OFF、清共享内存或释放整机 MD 资源；本次 speech 通道终止后禁止同代重开，多次通话仍由原长寿命 owner 的 RESET 循环承载。
42组真实内核代码提取测试、26组 GIO transport 测试及原语音/IMS/MM 回归通过；ARM64 模块、transport/prepare 库和插件编译通过，静态分析无诊断。
新原语不证明 PCM/路由/功放静音；VoiceCall 路由、完整 BackendOps 和正常组合收尾仍缺，完整 IMS/VoLTE/VoNR 目标未完成。
本轮没有连接手机、AT/声音/短信/拨号/联网测试、部署或重启，未访问/写入 NV 或活动 COW；上一次实机仍为 v24/faulted、未注册。
见[语音通道正常终止与边界](docs/pecm30-speech-terminal-release-20261212.md)。既有 APN 冷包、维护窗口和原始备份未改。

**2026-12-12 受控维护已完成本地接入，源阶段实机只读预检通过；未执行关停/重启。**
新工具只暂存到独立目录，活动插件/worker仍为原v24。窗口与固定boot、成对冷包、用户新授权强绑定，两个阶段各一次，崩溃/失败不退还次数。
原物理关停/无SIGKILL正常退出代码按固定哈希复用；逐步检查原五NV块只读和身份，先验完整SHA，不改RO位、不回写COW。
23项新测试（含实际冷释放代码的generation1/12个失败边界、真实进程死亡）、既有5/3/4/21项回归通过。
06:58 UTC实机复核：源预检passed/reset_sent=false，五分区仍RO；软件、六provider、MM/MUX及三份租约与原现场一致，运行尝试文件/物理关停证据均未创建。
未执行隔离阶段预检或APN版本安装；仍未收到新窗口授权，未生成真实approved授权，未发AT或做短信/通话/联网测试。
见[共享APN受控维护](docs/pecm30-ims-apn-maintenance-20261212.md)。完整IMS/VoLTE/VoNR目标继续，尚未注册成功。

**2026-12-12 IMS 成对冷包已本地生成/验包，未部署；回退保留 NV 保护底座。**
插件与 worker 成对切换；先在同一隔离启动内安装 NV 保护底座，再安装 APN 版本，回退只撤销 APN 版本。
启动脚本基于原 v24 resource-owner 版本移植 NV 门禁，保留资源所有者依赖/观测；不能直接覆盖为通用脚本。
24项冷部署/中断/回退/门禁测试、NV10项、启动39项、旧冷包30项通过；本地包默认模式及显式验包均不访问设备。
16:33 UTC WLAN SSH只读复核：固定序列号/boot/provider/进程/三份租约未变，仍 v24/faulted；五原分区只读且176MiB全量SHA与当前备份相符。
当前 configuration-accepted=false、engine-off-proved=false、durable-intent=true；历史启用曾返回OK，不把当前缓存或busy=0误标为停机成功。
本轮没有AT、重启、部署、NV/COW写入或业务测试。新维护窗口已询问，未收到授权前只做本地工作。
见[共享 APN 冷包与 NV 保护回退](docs/pecm30-ims-apn-cold-20261212.md)。完整 IMS/VoLTE/VoNR 目标仍未完成。

**2026-12-12 IMS APN 共存本地补齐：数据与 IMS 共用准备入口，尚未部署/注册验收。**
原生数据 worker 不再清 APN 全表或独立加解锁；先完成具名 `cmnet` 四步准备，再凭原物理代际回执启动。
MM 与 worker 双侧只接受必要数据命令，拒绝旧清表/复合命令；回执失代后不再发 AT 或操作 DMA/网卡。
取消/断开等待自身 APN 解锁，并发拒绝不覆盖原任务、不消耗尚未启动数据的 bearer；IMS 不再因别人的正常 APN 忙碌进入假故障。
13组 APN 后端、10组真实租约、7组数据准备 C 回调、34项 worker、93组 IMS/32组 D-Bus 及 speech 回归通过；ARM64 核心与 speech 候选 Werror 通过。
本轮仅本地工作，没有连接、更改或重启手机，未写 NV/COW、未做短信/通话/联网业务测试。
新的 worker 与插件需成对冷部署，旧 v24 插件单文件冷包不能用于本候选；IMS/VoLTE/VoNR 目标仍未完成。
见[共享 APN 与数据准备收敛](docs/pecm30-ims-apn-shared-20261212.md)。下方 12 月 11 日记录为当时状态。

**IMS APN本地续作：原生准备已接入Start，尚未部署/注册验收，当前候选不可发布。**
固定`46000/ims`四步具名更新、原厂DLCI1、独立APN意图和逐命令NV块只读门禁已补，不清全表、不启普通数据。
APN失败/超时/迟到不继续启用；Stop/Recover不能绕过未证明的APN表锁。11组后端C、10组真实租约及89组IMS/32组D-Bus回归通过。
ARM64插件与speech候选Werror通过；普通数据worker仍有旧清表，尚未迁移到共享owner，因此未发布新冷包。
15:43 UTC只读复核仍原v24/faulted、服务/provider/租约不变；五个NV原分区只读且与当前备份全量SHA一致，无AT/重启/业务测试。
见[原生APN准备与待完成的共存](docs/pecm30-ims-apn-native-20261211.md)。完整IMS/VoLTE/VoNR目标继续，未标记成功。

**IMS最新续查：追到IMCB→IMSM→D2AM的APN查询；发现原生启动缺少运营商IMS profile同步。**
原机Android日志明确下发`46000/ims/IPV4V6`，与默认IMS fallback开关是不同路径；尚未实机证明唯一根因。
没有照搬原厂清全表、热补APN、发AT或追加重启；原v24/faulted及三份租约不变，IMS仍未注册。
现有启动入口另补五个NV原块设备的只读门禁，先验标签/尺寸/挂载，再设只读并读回，失败不启动BROM/MD；仅本地、未部署。
NV10项/启动39项/打包4项/旧冷包30项测试通过；手机五分区只读且与当前备份全量SHA一致，未改活动COW。
见[IMSM承载链与IMS APN缺口](docs/pecm30-imcb-register-apn-20261211.md)。完整IMS/VoLTE/VoNR目标未完成。

**2026-12-11 NV 保护约束：原分区保持只读，禁止回写或合并 COW。**
工作区未找到可验证的实验前整分区 NV 备份；已补做当前五分区完整备份（176 MiB），
保存在 `backups/pecm30-nv-current-20261211T123730Z/`，前后及本地 SHA256 全部一致。
当前物理 `nvram` 与 12 月 9 日审计哈希相同；其它历史差异及缺失哈希已记录，不作“从未变化”保证。
五个原块设备现为只读、四个文件系统仍 `ro,norecovery`、`fs_write_inplace=0`；
块只读只对本次启动有效，后续 Linux 启动/部署/基带测试前必须重新验证并加固，不能依赖上次标志。
运行 COW 曾由基带自动修改，但与原分区隔离；不手改 NV，不清空活动副本，不回写原分区。
本轮无 AT/重启/业务测试，原 v24 会话不变，IMS 仍未注册。见[NV 备份与只读审计](docs/pecm30-nv-readonly-audit-20261211.md)。

**IMS续查：已找到旧现场的 EIREG 状态报告，并修复本地原生观察器遗漏；注册仍失败。**
原厂 RIL 七字段、当前 MD 八字段及 IMC sender 已关联；第八字段不是 RIL 日志中的 SIM slot。
候选被动接收原六口并导出具名整数，不把报告当 registered/engine-off、不发新 AT；尚未部署。
85组原生C/32组private-D-Bus、transport7项、旧v24冷包30项及ARM64 Werror通过。
确认 EIMSCFG 第六字段有独立 IREG 处理和向IMC的配置路径，不再按“丢失第六字段”盲补启用。
手机仍原v24/faulted，服务/provider/原始租约不变；五个NV分区仍块只读且与当前备份全量哈希一致。
无重启/短信/拨号/联网测试，完整IMS目标未完成。见[IREG配置转发与EIREG诊断](docs/pecm30-ims-iwlan-eireg-20261211.md)。

**IMS初始化续查：运行分区ROM与nanoMIPS副本SHA一致；已关联内部0x6fe5启用消息，不盲补EIMS。**
新增固定boot只读Q6残留诊断，确认启动帧为IMSA的4字节和IMSDC的12字节；应用层7/3语义仍待核对，不猜ACK。
手机仍为下述v24/faulted现场，未发AT、重启、改权限或做业务测试；正常speech释放仍缺PCM/UCM组合，未放松保护。
见[初始化门禁与只读取证](docs/pecm30-ims-init-gates-20261211.md)。完整IMS目标未完成。

**2026-12-11 IMS v24 最新：新授权的两阶段启动已完成，候选已部署；IMS仍未注册。**
当前 #303/v24，boot `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`，MM2799/MUX2773均active/NRestarts0，generation1。
167项原机MDOTA只读挂载及正式无ptrace权限通过；5/58、VoPS、`sms_over_ip=1`实测正常，首次确认注册报告开关为1。
`InspectSmsPolicy`被基带拒绝，策略值仍未知，不能推断为0；按原机Android记录仅一次`volte-sms`注册对照也在120.60秒后超时。
双方故障意图保留、无off完成证明；本窗口不再Start/Stop/Recover或第三次启动。MD健康故障均0、仍正常驻网、WLAN/ACM可用。
无短信/拨号/声音/普通移动数据测试、刷分区或USB角色切换。详见[v24冷发布与实测](docs/pecm30-ims-v24-cold-20261211.md)。以下为历史。

**2026-12-11 IMS 最新：新授权两阶段维护已完成；原机 MDOTA 及无 ptrace 的正式 MUX 权限已实机验收，注册仍超时。**
当前 #303/v23、boot `39ad9d3c-25d4-4e71-af72-12ec3bbe0693`、MM2728/MUX2691，均 active/NRestarts0。
167个原机配置已只读挂载，基带实际读取成功；MM/MUX均 `0x201000`、NNP1，无临时SYS_PTRACE。
唯一一次SMS-only IMS注册配置返回OK，但约120秒后注册/清理超时，双方故障意图保留；未重试，完整IMS/VoLTE/VoNR未完成。
两次启动许可已使用；MD健康故障均0、WLAN唯一路由，无短信/拨号/音频/普通数据测试、刷分区或USB角色切换。
详见[MDOTA补齐与两阶段实测](docs/pecm30-ims-mdota-maintenance-20261211.md)。以下为历史。

后续本地已补原生 `InspectConfiguration` 及 `InspectSmsPolicy` 固定只读查询，83组C/31组D-Bus及ARM64 Werror通过；
确认无语音短信策略与sms_over_ip同表，但实际值/抑制条件未知；v2候选未部署，手机仍为上述v23现场，无新增AT/启用/复位。见[初始化路径与只读配置](docs/pecm30-ims-engine-lifecycle-20261211.md)。
v24精确冷包和当前交接/维护窗口已本地备齐，30项冷事务/派生测试通过；仅插件字节变化，尚无新许可或手机端部署。见[v24冷发布准备](docs/pecm30-ims-v24-cold-20261211.md)。

**2026-12-11 IMS策略/权限续作：原厂自定义SIP UA函数恒为0，不盲补UA setter；IMS仍未注册。**
冷MUX候选在TTY前精确收敛NET_ADMIN/SYS_ADMIN、清其它bounding/ambient/inheritable并设置NNP，不再依赖给MM增加ptrace。
真实内核同UID双进程对照重现EACCES，收敛后同一fd无需ptrace可读；transport/core/D-Bus/旧冷包回归及ARM64 Werror通过。
新候选未部署；手机仍#303/v22、MM4371/MUX2684及原faulted租约，临时MM ptrace增补尚未撤回，无新增AT/复位/业务测试。
详见[IMS策略核查与MUX权限收敛](docs/pecm30-ims-policy-20261211.md)。以下为历史。

**2026-12-11 IMS 最新：两阶段冷部署已完成，5/58查询及58订阅实测通过；配置接受后仍未注册。**
手机为 boot `a2832972-51ed-4611-a5be-5026f82273eb`、#303/v22、MM4371/MUX2684，双方故障意图保留，通知busy=0。
本地 nanoMIPS 回调/dispatcher 已确认六字段配置路径；原厂四类注册报告被动接收和隐私过滤、71组原生控制/状态测试及ARM64 Werror通过，候选未部署。
本轮没有追加重启/Start/AT/业务测试；不能将报告、编译或5/58连通等同IMS成功，临时MM ptrace权限仍待生产收敛。
详见[IMS固件配置链与注册报告](docs/pecm30-ims-engine-init-20261211.md)及[两阶段维护实测](docs/pecm30-call-cancel-ims-live-20261211.md)。以下为历史。

**2026-12-11 可信会话/预约续作：显式异步session入口已接通认证与标准让卡，候选仅链接、未在手机预约。**
worker只返回认证socket，GDBus在原context出生；多次fresh logind、实际UID及名字仲裁重验，不自动resolve/切用户或降级地址。
统一deadline/取消与迟到排空，交付前失代撤队、交付后保留预约等硬件收尾；修复重入dispose继续管线，真实断线在原context报告fault。
14个私有namespace方法含14组组合C及既有连接测试native/ARM64通过；旧预约/session/MM及媒体/prepare/transport回归、ARM64 Werror和静态分析通过。
**尚无VoiceCall/完整MM backend/正常MD释放；IMS仍未注册/busy=1，预约与认证均不是MD或语音成功证明。**
仅更新root0700只读诊断器，未部署功能/改权限/复位；原boot/#303/v19/MM106065/MUX2877/故障租约及WirePlumber525/:1.5/旧helper527不变。
无手机RequestName/RequestRelease、ALSA/AT/业务测试/普通数据，旧冷包/pin未改。详见[异步会话预约与验收边界](docs/pecm30-speech-session-reservation-20261211.md)。完整目标继续；以下为历史。

**2026-12-11 用户总线认证续作：一次性真实降UID认证→FD交付→root原生GIO接管已在目标手机验证。**
仅SETUID/GID+NNP的独立诊断器成功连到UID1000用户总线；原MM等效权限仍按预期EPERM，未热改服务或放宽bus policy。
helper清空组/各类capabilities，核对目录/socket/真实peer，父端核对daemon认证UID；不新增常驻服务或请求让卡。
修正无KILL能力时的取消退出、GIO初始化Hello超时与closed原context交付，以及per-address GUID不等于per-bus ID；11组跨UID测试native/ARM64通过。
session/MM回归、ARM64 Werror及最终静态分析通过；仅安装root0700独立只读诊断文件，生产helper/插件/内核/rootfs功能均未部署。
**尚未组合到预约器/完整MM backend、VoiceCall及正常MD释放；IMS仍未注册/busy=1，不能据认证成功宣称IMS完成。**
原boot/#303/v19/MM106065/MUX2877、故障租约/权限及WirePlumber525/:1.5/旧helper527不变，无AT/音频/复位/短信/拨号/普通数据。
详见[按桌面身份认证及接管边界](docs/pecm30-speech-connector-20261211.md)。旧冷包/pin未改，完整目标继续；以下为历史。

**2026-12-11 可信桌面会话续作：身份解析已在目标手机以MM等效权限实测成功，尚非用户总线连接。**
固定login1唯一名并核对UID0，唯一active本地seat0图形会话、Leader/启动时间及目录身份重验；不硬编码alarm/1000。
O_PATH pin运行目录而不读其私有内容，不加DAC能力；失代/超时/取消保留fault，socket/auth/audio状态明确false。
8组C通过ASan/UBSan与ARM64 QEMU、旧MM及媒体/预约/prepare/transport回归通过，ARM64库/插件Werror通过且仅链接。
**只读实测发现root直连用户总线认证失败，可信地址不能替代跨UID认证；连接端、VoiceCall/完整backend/正常MD释放仍待补。**
仅新增root0700独立只读诊断器，未部署运行插件/内核/rootfs文件或改权限；原boot/#303/v19/MM106065/MUX2877与故障租约不变。
IMS未注册/busy=1、WLAN唯一路由；无AT/预约/音频/复位/业务测试/普通数据，旧冷包/pin未改。详见[会话身份与权限边界](docs/pecm30-speech-session-20261211.md)。完整目标继续；以下为历史。

**2026-12-11 媒体写入协调续作：原生EX互斥、现有jack脚本SH配合及PCM可用数检查已进入本地候选，未部署。**
root:audio严格空锁文件/目录身份，非阻塞/失代保留fault；每个cset持SH并核对预约唯一名/PID及真实卡ID，native EX排空在途写入，不新增服务。
短命mixer保留fd使父进程退出也不会提前接管，长命loopback/subscribe关闭fd；外部占用不cset清场，恢复无需jack变化，失败不缓存。
媒体扫描读取全部可见PCM实际可用数，只允许真实自有Hostless占用；BUSY/坏身份/失代分开，不将快照当持续排他。
11项新集成测试、guard6组及PCM12组ASan/UBSan/ARM64 QEMU与原MM/reservation/prepare/transport回归通过，ARM64库/插件Werror通过。
**真实会话解析、配套安装/旧helper退出、VoiceCall/完整backend/正常MD释放仍待完成，完整屏障与raw客户端排他均未宣称完成。**
只读确认仍原boot/#303/v19/MM106065/MUX2877与故障租约/权限，IMS未注册/busy=1；WirePlumber525与旧helper527不变，新脚本/锁未安装，无音频/AT/让卡/部署/复位/业务测试/普通数据。
详见[媒体互斥、helper配合与空闲读回](docs/pecm30-speech-media-guard-20261211.md)。旧冷包/pin未改，完整目标继续；以下为历史。

**2026-12-11 标准声卡预约续作：确认桌面已支持ReserveDevice1，完成原生显式协调和只读PCM探测候选，未部署。**
实机只读看到Audio0仍由WirePlumber525/:1.5、priority=-20持有；官方0.5.19源码确认正常让卡路径，不新增服务或强停桌面。
专用Unix总线、真实名字仲裁/唯一名读回、不强抢、true不等于获得；超时/取消不迟到接管，交付后故障先保留预约等硬件收尾。
新增probe只读control枚举、不打开PCM，后续prepare要求身份一致；13组私有D-Bus C测试通过ASan/UBSan及隔离ARM64 QEMU，PCM10组及原MM/prepare/transport回归通过。
ARM64库和完整插件Werror通过，仅链接未实例化；**会话解析、现有jack脚本配合、实际媒体FE空闲与VoiceCall/完整backend/正常MD释放仍未完成，不能据预约声称硬件排他。**
原boot/#303/v19/MM106065/MUX2877/故障租约及权限JSON不变，IMS未注册/busy=1；未在手机请求让卡、开音频/发AT/部署/复位/业务测试/普通数据，旧冷包/pin未改。
详见[标准预约、证据与剩余屏障](docs/pecm30-speech-reservation-20261211.md)。完整目标继续；以下为历史。

**2026-12-11 Hostless PCM续作：实际ALSA双向控制已加入默认被动候选，未部署，IMS仍未注册。**
私有配置、固定卡ID/真实FE身份枚举、不猜PCM编号；精确参数/状态读回、无CPU样本显式启动、DL先停及失败保留fault。
核对真实内核的boundary阈值约束；9组本地C测试通过x86 ASan/UBSan及隔离/dev和网络的ARM64 QEMU，HW身份/no-period能力仍是明确fixture。
原MM/prepare/transport/AFE回归通过，ARM64库及完整插件Werror通过并链接libasound；手机与rootfs库SHA一致。
官方UCM源码确认普通open不直接执行本机BootSequence，但manager状态不全局、独立ctl锁不能供UCM另一fd写，媒体所有权问题未绕过。
**VoiceCall/UCM路由、实际backend组合、ON/OFF接入及正常MD owner释放仍未完成，PCM不生成完整audio-ready proof。**
只读确认仍原boot/#303/v19/MM106065/MUX2877、双故障租约/busy=1及缺RAWIO不变，旧内核无Hostless/ccci_aud；无AT/握手/部署/重启/声音或业务测试/普通数据。
详见[显式双向PCM与剩余接入](docs/pecm30-speech-pcm-20261211.md)。旧冷包/pin未改，完整目标继续；以下为历史。

**2026-12-11 参数池/prepare续作：固定来源参数池与显式Alive→SHM/USIP→CLAIM→48KiB复制/info编码已组合，候选未部署。**
外部SHA固定catalog及28份默认参数，root目录fd/文件类型/权限/单链接/读前后metadata与blob实际profile/volume校验，不冒充运行时校准。
只在显式run后入队一次Alive回复；CLAIM BUSY仅在新CALL_INFO证明仍unmanaged且provider不变时可等待，已变更/未知不重试。
deadline阻止未接受回复迟到入队及后续CLAIM/复制，已接受回复不冒称撤销；池6组/prepare7组/传输20组及原回归通过ASan/UBSan，ARM64 Werror通过。
**prepared不是MD接受、音频或IMS成功；尚无真实ALSA/UCM/ON-OFF backend及正常owner释放，未注册或实例化，IMS仍未注册。**
实机/权限只读JSON逐字不变：原boot/#303/v19/MM106065/MUX2877、faulted/busy=1、root缺RAWIO、无音频节点；无手机握手/AT/部署/重启/业务测试/普通数据。
详见[可信参数与显式准备链](docs/pecm30-speech-prepare-20261211.md)。下一步补实际音频backend/正常释放，完整目标继续；以下为历史。

**2026-12-11 GIO语音传输续作：显式ccci_aud open/read/write/ioctl与19组本地C/GIO测试完成，ARM64库及MM插件编译通过，未部署。**
固定字符节点/物理binding/epoch/gen门禁，实际FD poll/背压/取消/deadline；成功仅指内核队列接受，部分/未知结果不重放，不自动Alive/ON/OFF。
核对内核纠正STAGE output_device为输出字段、USIP参数环180192字节及guard；回执/观察失代不冒充稳定proof或正常释放。
传输及生命周期GTask捕获原context，thread-default变化也不改完成归属；生命周期14组回归通过，读后失代不交付旧包。
只读确认当前MM为root但bounding/effective仅NET_ADMIN+SYS_ADMIN，缺SYS_RAWIO；open和ioctl均检查该能力，改mode/传fd不足以解决，未放宽运行权限。
原MM组合回归、端口8项/31组及协议11项通过；新库已链接默认被动候选，但**真实backend/可信参数池/ALSA-UCM/正常释放仍未接通，IMS仍未注册。**
旧boot/#303/v19/MM106065/MUX2877及故障租约不变；无手机端口打开/AT/部署/重启/业务测试/普通数据，未改旧冷包/pin。
详见[端口传输、权限缺口与验证边界](docs/pecm30-speech-transport-20261211.md)。完整目标继续，以下为历史。

**2026-12-11 IMS停止入口续作：控制器底层加入统一speech barrier，覆盖Stop/PrepareShutdown/Recover、内部回退及网络拒绝，候选未部署。**
OFF/读回/报告恢复/退订全程禁止新音频；Recover保持原quiet v2双租约预检，音频与baseline前不冲刷通知，reject不能跳过同步。
音频失败或IMS后续收尾失败保留fault/租约和guard；旧回调不驱动新owner，token不自引用modem、不冒充正常硬件释放。
新12组controller/音频替身及5组private D-Bus、原69/27/12组及生命周期13组通过ASan/UBSan；原IMS builder六项及完整ARM64 Werror通过。
**实际ccci_aud/ALSA/UCM backend与正常owner释放仍未实现，完整关闭/语音/IMS验收未完成，IMS仍未注册。**
原boot/#303/v19/MM106065/MUX2877与双租约/provider只读JSON逐字不变，faulted/busy=1；无AT/部署/复位/业务测试/普通数据，未改旧冷包/pin。
下一步补真实backend/正常释放，详见[停止入口与语音收尾](docs/pecm30-ims-speech-shutdown-20261211.md)。以下为历史。

**2026-12-11 原生MM语音生命周期续作：setup/cleanup hook及modem disable前收尾已进入独立候选，仅本地验证、未部署。**
使用原GObject/GMainContext，不加通话轮询或服务；真实物理binding/epoch/gen、kernel ACK/SHM及PCM/路由proof门禁，超时/迟到/失代不冒充成功。
修复disable等待OFF时新setup复活旧呼叫的竞态，start inhibitor覆盖音频收尾及整个parent disable；缓存GetStatus新增speech-audio，不发硬件探测。
12组生命周期、12组bridge/disable、69组IMS及27组private D-Bus通过ASan/UBSan，完整ARM64 Werror构建通过；原controls/port回归通过。
**真实ccci_aud/ALSA/UCM backend仍未实现或注册，正常owner释放及其它IMS停止/回退入口尚未接入，不能据此声称通话音频可用。**
原boot/#303/v19/MM106065/MUX2877和双租约/provider的只读快照逐字不变，faulted/busy=1、IMS仍未注册；无AT/握手/复位/业务测试/普通数据。
未改旧冷包或pin；下一步统一停止入口并补真实backend，完整目标未完成。详见[原生语音桥接及限制](docs/pecm30-mm-speech-20261211.md)。以下为历史。

**2026-12-11 IMS live-controls续作：受控增益/静音及活动参数/目标profile更新已完成本地原厂对照和内核候选构建，未部署。**
原厂实跑区分gain/codec-mute无ACK与其它mute/2F2B/2F7B需ACK；异步只标AP已发布，不伪造MD确认或等待不存在的ACK。
新增带call/transaction门禁的64字节USIP_STAGE，不放宽旧VOICE_STARTED保护；真实复制后仍须显式更新且配对ACK才改MD目标。
保留未发布/已发布取消、失代/超时/丢回执故障与private/ADSP保护；仍无真实ALSA切路由、BT/USB语音或正常owner释放。
8项新原厂对照、8项端口含31组实际C通过ASan/UBSan；同一31组及196608种gain编码AArch64 QEMU通过，#303完整W=1 ko构建通过，默认关闭。
实机原boot/v19/MM106065/MUX2877和双lease/provider不变，IMS仍未注册；未AT/握手/复位/普通数据/业务测试，未改旧冷包/pin。
详见[增益、静音与staged参数更新及边界](docs/pecm30-ims-speech-controls-20261211.md)。下一步接原生MM/UCM/正常释放；完整目标未完成。以下为历史。

**2026-12-11 IMS受控语音事务续作：ON/OFF/ACK、取消/超时及OFF后共享索引收尾已接入内核候选，未部署；IMS仍未注册。**
显式CLAIM绑定原fd/epoch/resource generation及本地call/transaction，拒绝RAW污染会话；在真正cursor发布时切WAIT并计时，错配/失代/迟到ACK不改成功状态。
在途不覆盖参数，queued取消可撤回但已发布不重发；AF21配对且MD停止读取后仅清六个CCCI索引/AP本地USIP cursor，不碰private/ADSP内容。
仍未开放正常close/quiet：Hostless/UCM、功放/资源owner释放及MM呼叫事件尚未接通；managed后续gain/mute/切路由尚待补齐。
8项端口测试含26组实际C通过ASan/UBSan及AArch64 QEMU；6项新增含原厂完整52KiB复位对照；#303 W=1完整ko构建通过，仍默认关闭。
实机原boot/v19/MM106065/MUX2877和双lease/provider不变，未AT/握手/复位/业务测试/普通数据，未改旧冷包或pin。
详见[受控事务、索引收尾及真实边界](docs/pecm30-ims-speech-call-20261211.md)。以下为历史。

**2026-12-11 IMS speech info续作：128字节编码完成原机逐字对照及ARM64运行验证，未部署；IMS仍未注册。**
接入真实48 KiB参数的common/debug及USIP复制回执，核对epoch/resource generation、版本、游标和物理路径；AP copied不冒充MD接受。
确认普通通话app0、ON=2F20/type25/128字节、OFF=2F21/mailbox；13项测试含112组路由/档位/采样率对照与ASan/UBSan。
原厂ARM64实跑发现错配/无pending的ACK仍可触发状态更新/清理，不能直接复用其宽松分派作为事务成功。
正常OFF仍需匹配当前在途事务、MD不再读取、共享索引与Hostless/UCM停流收尾；未开放手工quiet或改close故障保护。
仍原boot/v19/MM106065，未AT/音频握手/重启/普通数据，未改旧冷包/pin。下一步补ACK/call正常收尾，完整目标未完成。
详见[speech info、原厂ACK行为及验证边界](docs/pecm30-ims-speech-info-20261211.md)。以下为历史。

**2026-12-11 IMS参数打包续作：已离线生成vendor默认48 KiB参数库，未部署，IMS仍未注册。**
原机打包器/子集匹配实跑对照四条物理路径×七档索引，共28份；场景/NbQuality/counter及系数变更亦对照，不复用一份零/固定blob。
纠正0x20为Handsfree_SV而非MagiConference的错误映射，未启用超音量/loopback；DMNR两种profile的六组系数完整保留。
新增纯标准库本地编译器/参数库manifest，含逐文件源与输出SHA；默认参数生成不等于Android运行时覆盖或MD接受。
十项本地测试含真实blob至USIP C core复制/私有区保护；USIP/端口/旧CCCI/协议/AFE回归通过，无手机音频或业务访问。
仍原boot/v19/MM106065/MUX2877、双租约faulted/busy=1；未AT/握手/重启/加载模块/普通数据，未改旧冷包或pin。
speech info、MD ACK/call正常收尾、VoiceCall UCM、运营商IMS注册/承载仍待完成；完整目标未完成。
详见[默认参数库及原厂对照范围](docs/pecm30-ims-speech-pack-20261211.md)。以下为历史。

**2026-12-11 IMS参数路径纠正：本机Gen95完整48 KiB参数走USIP，不走CCCI的12 KiB环；新候选构建通过，未部署。**
原机HAL/解析库与原厂日志确认AP 0x8d400000 / MD 0x4d400000，384 KiB保留区中前192 KiB用于AP参数，ADSP区不触碰。
补USIP显式初始化/完整48 KiB连续复制及原fd ioctl；旧CCCI PARAMS明确EOPNOTSUPP，不能部署上阶段v5当作Gen95参数传输。
USIP七项原厂ARM64/全192 KiB与参数复制对照、端口八项含20组实际C及旧CCCI/协议/AFE/IRQ回归通过，#303完整W=1/modpost/link通过。
本地copied/cursor不冒充MD通知或接受；真实场景参数生成、speech info/call/ACK正常收尾、VoiceCall UCM及IMS注册仍未完成。
仍原boot/v19/MM106065/MUX2877、双租约faulted/busy=1、IMS未注册/WLAN唯一路由；无AT/握手/复位/业务测试。
新ko未并入旧v22冷包、未改pin或热换；继续等待新的受控启动窗口，不复用旧单次冷恢复许可。
详见[Gen95 USIP参数路径及边界](docs/pecm30-ims-speech-params-20261211.md)。以下为历史。

**2026-12-11 IMS参数续作：52 KiB speech共享内存与启动期参数复制接口完成原厂对照、#303完整模块构建，未部署。**
确认AP 0x8e0c9000 / MD 0x400c9000、SMF_NCLR_FIRST范围及精确布局；显式INIT/PARAMS，不启动盲清、自动ACK或启用语音。
沿用root单owner/epoch/resource_generation；PM/TX共锁、硬件HS1/exception检查、部分写入/丢回执保留故障，不允许活动语音重配置。
修复SHM忙时poll误报可写；6项SHM原厂ARM64/全52KiB及参数环对照、8项端口含17组实际C和协议/AFE/IRQ/IMS回归通过。
candidate-v5完整ARM64 W=1/modpost/link无warning，默认speech_port=false；未并入v22旧冷包、未改pin或热换。
最终只读快照确认原boot/v19/MM106065/MUX2877、双租约/ready/provider不变，faulted/busy=1、IMS仍未注册、WLAN唯一路由。
本轮无AT/音频握手/服务启停/加载模块/复位/短信/拨号/数据测试，不复用旧单次冷恢复许可。
READY/参数已复制不等于MD接受或语音可用；真实参数生成、完整speech info/call/ACK收尾、VoiceCall UCM和运营商注册仍待完成。
详见[共享内存与启动期参数接口](docs/pecm30-ims-speech-init-20261211.md)。以下为历史。

**2026-12-11 IMS音频端口续作：q0/RX4/TX5端口及异步发送候选完成本地测试与#303完整模块构建，未部署。**
以实际运行的owner/ATF loader源码为前驱生成，默认speech_port=false；仅严格event-service可启用root单owner节点。
RX完整记录校验/排队，TX只入队由原线程发布，长度/独立序列/assert位依原厂处理；没有自动Alive回复或语音启用。
补PM待发门禁/恢复poll唤醒、HS1/exception/停止epoch隔离；发布后EAGAIN也不重发，写过硬件的close保留未知故障。
6项Python含12组实际C fops/q0/retry ASan/UBSan、原厂sequence helper及协议/旧IRQ/AFE回归通过；ARM64 W=1/modpost通过。
只改变九个原函数，其余上电、资源owner、source-clock、FS/NV和AT数据函数不变；新ko未加入v22冷包、未热换或改pin。
仍原boot/v19/MM106065/MUX2877、faulted/busy=1、IMS未注册；无AT/握手/复位/短信/拨号/数据测试。
共享内存/语音参数、正常call/ACK收尾、增益/静音/活动通话睡眠及VoiceCall UCM仍待补，完整目标未完成。
详见[音频端口候选与验收边界](docs/pecm30-ims-speech-port-20261211.md)。以下为历史。

**2026-12-11 IMS语音协议续作：已还原speech报文和MD Alive握手，完成C协议层及原厂ARM64二进制对照，未部署。**
只读本机journal重建启动58字节q0/ch4包，确认它是AFA0/type26/32字节版本AA55/3000，不是FS池或loopback；
真实HAL handler仿真捕获回复2FA0/0/0，当前loader只有记录/消费分支，尚无正式音频接收者。
新增纯内存AP用户头编码、MD非对称payload解码、完整Alive版本解析及ID配对；不误将用户头当最终CCIF帧。
11项测试含768组mailbox/24组payload原厂对照、真实启动包、ASan/UBSan和ARM64 Werror通过，AFE回归不变。
未发AT/音频握手/短信/拨号/数据，未复位或改运行包；仍原v19/faulted/busy=1、IMS未注册。
独立q0音频端口、共享内存/参数同步、call生命周期与VoiceCall UCM仍待补；这不是58超时根因或完整IMS完成证明。
详见[speech协议及剩余接入](docs/pecm30-ims-speech-protocol-20261211.md)。以下为历史。

**2026-12-11 IMS冷部署准备：v22六文件包、文件回退与保持LK stage的masked启动镜像已完成，未激活。**
新增授权原生InspectTransport，仅查询5/58口真实版本，不写订阅/配置/租约，避免为传输验收再次Start。
冷包只允许新boot/固定serial/四服务masked且inactive、无provider/runtime所有权时安装；不冒充MD断电证明。
诊断镜像保留#303的kernel/ramdisk/trampoline和LK释放算法，仅追加四mask及更新DTB长度常量，未刷分区或启动。
冷包13项（含14个子进程交换退出点）、原包18项、transport5项、69项C/27项D-Bus、masked10项及LK仿真通过。
包已暂存目标手机，实机校验通过、原boot安装预检按预期拒绝，前后租约/ready/进程/provider/IMS缓存逐字一致。
**当前仍v19/faulted/通知busy=1、IMS未注册**，未发AT/业务测试/重启，不复用已用完的冷恢复许可。
下一轮需新受控启动窗口，先安装后只读验证58；完整IMS/NR短信/VoLTE/VoNR与语音音频仍未完成。
详见[冷包、镜像与验收顺序](docs/pecm30-ims-cold-package-20261211.md)。以下为历史。

**2026-12-11 IMS传输续作：确认58口先探测开/关、后建立MM常驻fd的生命周期漏项；冷启动修正v21已构建，未部署。**
新候选由原MUX在udev前raw常驻持有八口，增加原生锚点身份/真实fd检查和写前58口EMDVER只读应答验证；
失败/停止时尚未创建双租约，MM worker同步支持带marker的八口。66项C、26项D-Bus、transport/原包等回归及ARM64 Werror通过。
实机仅验证新只读门禁会拒绝旧七口现场，故障lease/ready哈希和MM106065不变；没有发送AT或再次Start/复位。
**当前仍是v19/faulted/通知busy=1，IMS未注册**；没有删记录或沿用已用完的单次冷恢复授权。
v21需新冷世代，原热更新器明确拒绝它；生命周期漏项已证实，但尚未证明是58超时唯一根因。
完整IMS/NR短信/VoLTE/VoNR/语音音频仍未完成，见[冷传输候选与限制](docs/pecm30-ims-transport-20261211.md)。以下为历史。

**2026-12-11 IMS运营商续作：已实机读到 sms_over_ip=1；首次原生 Start 被58口订阅超时挡住，仍未注册。**
v19整包3627c4d1/bundle81e99f71/插件114f30b7已部署，MM106065；原MUX2877、cca/#303和MD/SCP世代不变。
新增授权 InspectProvisioning 只读接口正确等待 EPVSGET 异步值，不能把 OK 当配置或注册成功。
单次Start仅发到 EIMSPDN="onoff",1；尚未发CIREG setter、EIMSRCS或EIMSCFG，没有短信/拨号/普通数据测试。
**当前控制/承载均faulted，双租约仍由原MM持有，通知busy=1；不是已恢复的passive基线。**
不可重试启用、强删记录或套用仅支持quiet边界的Recover；正常停止/升级可能被门禁拒绝。
只读内核快照确认58链路OPEN/FIFO0/无流控阻塞，MUX错误0，但应用层仍无应答；不是单纯缺节点或fd。
WLAN唯一路由、无ccmni0、MD/IRQ/PM/TX fault0、四个正式服务active；临时只读探针已卸载，日志恢复INFO。
64项原生C、25项D-Bus及原包/租约/telephony等回归通过。先补58应用层就绪与有证据的故障收尾，
再继续IMS注册；NR短信、VoLTE/VoNR及通话音频仍未完成，见[最新诊断](docs/pecm30-ims-operator-20261211.md)。以下为历史。

**2026-12-11 IMS整包续作：默认被动候选已实机部署、原包回退及再次部署通过；IMS仍未注册。**
当前bundle9481269f、插件a14c8109/native-v18、MM97335；原MUX2877/start4050/脚本87dd保持不变。
源码确认无需重建MUX：MM原生独自接管58口，实际持有1/2/3/5/44/45/58/59八个fd，不发generic init。
整包只变插件/udev/helper/MM drop-in和完整清单，固件/模块/供电启动策略不变；全局锁/head和
持久mask保护逐文件/整包交换，回退清理sticky udev标签。18项包测试（含10个真实进程中断点）通过。
实机GetStatus/授权Refresh读到IMS版本3、multi2、VOPS正、CIREG未注册，config passive、无IMS意图。
新MM正常关闭走原生PrepareShutdown/helper，当前PID的新日志证明EREG归还；没有Start或订阅/启用配置。
同cca/#303、原6个provider inode/generation1；source37420/37420/users0/fault0、MD exception0，
通常驻网home/attached/LTE+NR，bearer/呼叫空/WLAN唯一路由。未重测冷启动/睡眠或IMS业务/音频。
完整IMS注册、NR短信、VoLTE/VoNR、运营商PCO/P-CSCF和MD speech/UCM仍待补，详见[整包实机记录](docs/pecm30-ims-package-20261211.md)。

**2026-12-11 IMS恢复续作：增加 quiet v2 双租约的显式原生收尾候选，未部署。**
原报告模式与共享事务号在变更前持久保存，IMS命令写前busy、可靠完成后清除；旧格式、
不同事务、活跃他人owner及未知完成均拒绝，不删记录冒充恢复。Recover授权/持锁后双锁预检，
先同步只读查询，再全零配置＋新off证据/未注册读回、还原报告、退订及有序删除意图；不会重新启用。
控制fault也冻结58口ACK队列，迟到回调不续写。真实进程死亡＋真实控制器/双文件系统联测覆盖
quiet孤儿、半接管再崩溃及busy拒绝；AT/物理绑定为fixture，不是实机恢复验收。
57项核心C、24项private D-Bus、双方各9项实际文件租约、14项接收、helper/旧telephony回归及
ARM64构建通过；v17/f99a09e9仅本地候选，另补正常订阅两口之间的物理世代一致性。
任意异常自治恢复、实际off完成问题仍未解决。
实机仍cca/#303、MM54427/MUX2877、原8a28、无IMS租约/WLAN唯一路由；本轮无启用或业务测试。
IMS注册、NR短信、VoLTE/VoNR和通话音频仍未完成，详见[协同恢复及限制](docs/pecm30-ims-recovery-20261211.md)。

**2026-12-11 IMS原生接口续作：授权D-Bus/操作锁和关闭协调候选已实现，尚未部署。**
同一个MM对象导出GetStatus/Refresh/Start/Stop/PrepareShutdown，无额外daemon或TTY所有者；
授权后重验世代/状态，Stop可加入Start锁组，关闭fence拦截后续Start，合并等待真实收尾。
注册完成后发生PDN reject也重新取得原生锁才回退；新对象不能绕过配置或通知任一遗留意图。
预停用helper绑定固定序列号、boot/MAINPID/starttime/unique owner和API世代，先关闭请求再标准
Enable(false)，取代旧直接mmcli候选；失败不冒称硬件已关，孤儿协调恢复仍未实现。
20项实际private Unix D-Bus/C测试、11项helper、核心/各6项文件租约、原telephony回归及ARM64
构建通过；授权/锁调度仍用fixture，不等于Polkit/运营商或硬件验收。v15/be70fdfc仅本地候选。
实机仍cca/#303、MM54427/MUX2877、原8a28/无新IMS接口，home/attached、bearer/呼叫空、WLAN唯一路由。
本轮只读检查，无IMS启用/普通数据/短信/通话/睡眠/复位/软件替换；IMS注册、NR短信、VoLTE/VoNR
和通话音频仍未完成。详见[原生接口与关闭协调](docs/pecm30-ims-dbus-20261211.md)。完整目标继续。

**2026-12-11 IMS控制器续作：默认被动的原生启停/注册/回退候选已实现，未部署。**
新配置意图独立于EREG/58口租约；真实能力读回后才编码，配置OK不等于注册，停用需
引擎完成＋未注册读回，再还原报告、排空退订并删除意图。超时/异世代/未知完成保留记录，
孤儿不盲接管。实际modem disable前收尾，避开与quick suspend共用的URC关闭路径；
另准备未部署的标准UID预停用drop-in，处理MM在SIGTERM后仅等20秒的限制。
49项C状态/承载/控制、14项接收、配置6项/通知5项实际租约及原telephony回归/ARM64构建通过；
v11/7168f432仅本地候选，公共授权入口、孤儿协调恢复、真实注册和IMS业务/通话音频仍待完成。
同cca/#303、MM54427/MUX2877、原8a28，NR/home/attached、无bearer/呼叫，源27040/27040/fault0。
本轮仅本地及WLAN缓存状态读取，无新AT探测/启用、业务测试、睡眠、复位或软件替换。
详见[原生IMS控制器与真实限制](docs/pecm30-ims-control-20261211.md)。完整目标继续，以下为历史。

**2026-12-11 IMS注册前置诊断：版本3已实机读回，仍未注册。** 按最新许可只做IMS专用
诊断，不启用普通数据或短信/通话测试。EMULTIIMS2、CIREP1,1、CIREG0,0,0；原厂全零
EIMSCFG和禁用RCS均OK，但未见EIMCFLAG0，不把命令接受冒充停用完成，也未继续启用。
原生前置查询候选新增三阶段原子读回、竞态/对象更换保护，26项C状态/承载及旧回归、
ARM64构建通过；v5/c2101adb未部署。当前同cca/#303、MM54427/MUX2877、旧8a28插件，
自动NR、bearer/呼叫空、WLAN唯一路由、源25144/25144/fault0，两恢复timer停止。
另已本地补Hostless Speech/PCM2及非memif指针保护，离线与AFE组合对象构建通过，
未加载、未通话验收，MD speech握手/UCM仍待补。完整IMS目标未完成。
详见[注册诊断与前置查询](docs/pecm30-ims-registration-20261211.md)及
[通话音频内核准备](docs/pecm30-ims-speech-20261210.md)。以下为历史阶段记录。

**2026-12-10 IMS承载续作：已实现原生应答和持久意图候选，完整IMS未完成。** 默认被动，
仅显式内部API才在58口订阅/确认；PDN AID与P-CSCF事务按原厂格式回复，不做AP侧DNS/DHCP，
不把末尾0冒充服务器发现或注册成功。新增独立IMS通知租约，命令前后核对物理世代/记录；
超时/崩溃留下意图，新MM对象/进程不能盲接管。孤儿恢复仍未实现，安全拒绝，不声称可自治。
21项C状态/承载、14项接收、5项实际文件系统租约及旧telephony回归/ARM64构建通过；
v4/ad941758仅本地候选。实机仍原8a28/七口MUX、NR、无bearer/呼叫，未启用新租约/订阅，
没有短信/通话/联网测试。另从用户MT6853源码确认MD1用PCM2及Hostless Speech，音频后续
优先补前端/声卡后端/生命周期；IMS注册启停、业务承载及通话音频仍待完成。
详见[IMS承载与租约实现](docs/pecm30-ims-bearer-20261210.md)。

**2026-12-10 IMS续作：补原生DLCI58及IMS状态候选，完整IMS仍未完成。** 新目标暂不做
短信/通话/联网测试，本轮仅本地开发和WLAN被动快照，没有新AT探测/启用或换手机软件。
原厂RIL+完整mux表确认IMS承载handler走逻辑9/pttycmd10/DLCI58，不等于配置控制口5；
候选已补MUX/udev/MM lease及生命周期。另实现CIREG/CIREGU、引擎启停、PDN通知/拒绝的
状态处理与竞态保护，按原厂version≥2编码VoLTE/VoNR位，不把启用或NR驻网当IMS注册。
9项C状态场景、14项IMS接收、合并候选原telephony回归及ARM64编译通过，尚未部署；
实机仍原七口MUX/8a28插件、NR、无bearer/呼叫。注册/承载确认/P-CSCF及通话音频仍待补全。
详见[IMS完整目标与本地实现](docs/pecm30-ims-implementation-20261210.md)。

**2026-12-10 NR短信后续：NAS请求/重新注册未改善；IMS尚未启用。** 新读回
`C5GUSMS:0,1`（available未知、NAS使用不获准）、`CIREG:0,0,0`，不是普通接收设置错误。
用户授权IMS诊断后，试验在禁用基线`EIMS=0`返回ERROR处安全停止，没有发EIMSCFG或EIMS1；
不能称IMS注册或NR短信已修复。本机原厂IDA证明IMS接收需EIMSCMT及ECDSCNMA，已补本地
候选、14项C接收检查/ARM64编译通过，尚未部署，不替换稳定LTE插件。
最终MM26852/start461550、MUX2877/start4050，原生EREG租约匹配，radio-ready正常；
自动NR/home/attached、bearer/呼叫空/WLAN唯一路由，源17489/17489平衡/fault0，PM0/noirq0。
诊断恢复timer均停止，无普通蜂窝数据、追加外发/拨号、复位/刷写/NV或USB角色操作。
详见[NR短信/IMS排查和候选](docs/pecm30-nr-sms-ims-20261210.md)。以下为之前实测及历史。

**2026-12-10 最新短信实测：LTE 双向通过，NR 接收对照未通过。** 用户另行授权单条外发，
原厂短信口5返回MR83、MM状态sent，对端明确确认收到 `PECM30 SMS test`；LTE下收到
`sms1210`、积压的hello/hello3/hello4及真实三段中文短信。恢复自动NR后约两分钟未收到
新 `nr1210`，切回LTE后同条短信补投，未要求重发或追加外发。不能称NR短信承载已修复。
已恢复自动全RAT/NR和INFO，两个恢复timer停止；同MM2924/MUX2877、NRestarts0/0，源
10854/10854平衡/fault0，bearer空/路由仅WLAN。无呼叫/蜂窝IP、重启/刷写/NV或USB角色操作。
详见[LTE短信验收与NR定界](docs/pecm30-sms-lte-validation-20261210.md)。以下为之前任务和历史。

**2026-12-10 本轮无人值守收尾：按用户授权跳过缺少条件的场景测试。** LTE驻网、stock CCISM
协商修正、最新整套软件自动冷启动、原生EREG租约及同插件在线MD标准睡眠已有实机证据；
限次自动注册恢复代码与跨对象退避已有实际C/ASan/UBSan证据，未冒称真实自然失网恢复已实测。
自然失网、弱覆盖/跨小区、完整SA/NSA、多小时稳定性、实际整机待机耗电标记为跳过／未验证，
不再反复测试阻塞本轮收尾。**完整MD异常/WDT自治恢复、data-owner协同仍未实现，最低SoC态
未证明，默认自动sleep仍masked**，不能因跳过测试宣称这些可用。只读复核仍同cca/33c8/8a28，
MM2924/MUX2877、NRestarts0/0、NR/home/attached/recent信号、源8157/8157平衡，未新增控制操作。
详见[五项目标验收、跳过清单及真实限制](docs/pecm30-radio-goal-closeout-20261210.md)。以下为实机基线和历史。

**2026-12-10 最新：33c8/8a28整套正式软件的新冷启动已实机通过。** 旧86fd/PM8先正常归还
EREG0、排空MM/MUX/客户端、MD off/保护/隔离、双SCP reset，再release1到ref/CCF/rails全0，
source21685/21685、fault0；RTC/WDT/host nonce读回后只一次复位及同serial临时boot，未刷分区。
当前新bootcca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7/#303、同bundle33c8a4cd/插件8a28a6d9，
自动BROM/HS2/AT/MUX/MM/NR驻网通过，新MM2924/start4133实际映射插件及原生EREG5租约通过，
MUX2877/start4050、NRestarts0/0、modem0。新owner43669/MD44378/SCP44047，generation1/released0/
ref2/12CCF/3rails/fault0/source1，检查点源7619/7619平衡。**当前fresh driver PM0/noirq0、kernel0/0**，
不是清零旧8；同插件旧86fd的LTE/NR及24.917秒睡眠证据保留，本次未重复LTE或睡眠。
四正式服务active，所有冷启动操作已终止；八核/USB configured/device/WLAN正常，bearer空/WLAN
唯一路由、RTC空/PM_test none/trace0、sleep仍masked。117套件/729项回归通过、失败0。
原机IDA进一步明确EGREG位图、NR显示/限制与SCG应分开观察，不把5gnr/ENDC能力当完整SA/NSA证明。
后续已区分条件不足的跳过测试与未实现功能，收尾口径见本页顶部及目标验收清单，不把跳过写成通过。
当前只读入口见[正式软件冷启动与资源归还](docs/pecm30-budget-coldboot-20261210.md)，以下为历史。

**2026-12-10 最新：跨对象恢复预算已正式部署，新软件LTE/NR及标准logind睡眠通过。**
同86fd/#303，当前bundle33c8a4cd/插件8a28a6d9，实际MM30291/start579166映射inode526767；
旧MM先原生归还EREG0，随后新MM真实持有持久租约并读回EREG5。MUX2867/start4212、原provider/
启动记录/owner世代未变，无MD/SCP/手机复位。三次预算及360/720秒退避现在跨radio对象保持，
实际C/ASan/UBSan和AArch64 Werror通过；不宣称跨MM进程重启或真实非零恢复预算消耗已验收。
新软件标准LTE-only/home/attached/正信号→全RAT自动NR通过；只新增一次RTC+30标准logind，
实际暂停24.916764078秒、RTC子IRQ3→4/alarm消费/wake133，原生EREG0→5及modem0→1恢复。
当前driver PM8/noirq7、kernel8/0＝四debug＋四真实睡眠，新插件只验证最后一次短睡；旧300秒
窗口不归给新插件。generation1/released0/ref2/12CCF/3rails/fault0/source1，检查点源20349/20349、
users0/pendingN/error0/awakeN；MM/MUX NRestarts0/0，自动NR/正信号、bearer空/WLAN唯一路由。
所有deploy/LTE/logind任务及timer终止，八核/USB configured/device/WLAN正常，RTC空/PM_test none/
trace0、四sleep target masked。新logind专项10项、最终全量116套件/721项通过、失败0。
新整套软件冷启动、自然失网/完整异常/data-owner、实际待机耗电、最低SoC态、弱覆盖/跨小区、
SA/NSA仍未完成。无短信/通话/蜂窝IP/PDP/APN、刷写/NV/USB角色/固件或IMU改动；完整goal仍active。
当前只读入口及证据见[恢复预算部署与新插件睡眠](docs/pecm30-recovery-budget-live-20261210.md)，以下为历史。

**2026-12-10 最新：正式source1新冷启动后的标准logind睡眠链已通过。** 同86fddef6/#303、
bundleeb7d42e1、原owner/MD/SCP/MM及六模块inode；devices/platform/processors/core四debug后，
RTC+30实际暂停20.979449693秒、子IRQ0→1，RTC+120实际115.288918544秒、子IRQ1→2，alarm均消费。
每轮systemd user.slice freeze/suspend/return/thaw、实际invocation、MM inhibitor及恢复后网络口EREG5
读回均通过；modem对象0→6正常重建，MM2896/MUX2867及starttime、NRestarts0/0不变。
当前**driver PM6/noirq5、kernel6/0＝四debug＋两真实睡眠**，不是6轮完整深睡；core调试的约5秒时钟差
仍不计真实睡眠。generation1/released0、ref2/12CCF/3rails/fault0、source1，最终源13457/13457、
users0/pendingN/error0/awakeN，自动NR/home/attached/recent正信号、bearer空/WLAN唯一路由。
主任务和六cleanup timer终止，四sleep target仍masked、八核/USB configured/device、RTC空、PM_test none、
trace/debug0。新PM6只读入口重验94份实际文件；旧PM0reader按设计拒绝，未改宽、清零或挪用旧5521证据。
112套件/689项回归通过，失败0。没有短信/通话/蜂窝IP/PDP/APN、reset/刷分区/NV/USB角色/固件或IMU改动。
更长窗口、最低SoC态/实际功耗、完整异常/自然失网/data-owner、弱覆盖/跨小区和SA/NSA仍待完成；
USB充电Full下的电池支路电流不当整机功耗。当前入口及边界见[新冷启动后的标准睡眠](docs/pecm30-cold-logind-pm-20261210.md)。
完整goal active，以下为历史检查点。

**2026-12-10 最新：正式source1新冷启动已通过。首轮从旧5521 g5有序关停/release5后，新98ca
BROM/HS2/5272对源请求成功，但生成shell带字面`+`导致AT/MM前失败；原失败保留，修单行argv并
新增实际shell参数测试后，以独立g1 cold release1/ref-CCF-rails归零再一次受控复位/临时boot，
新boot86fddef6、安装bundleeb7d42e1的自动BROM/HS2/AT/MUX/MM/驻网通过。新boot LTE-only→自动NR
再次通过，源7629→8193对、控制面TX+2415/RX+3447；runtime848/feature14 NOT_SUPPORT/data_len0，
新有效SCP日志6468字节无length(0)/ret(-258)，无强发SHM_INIT/MD_STATE。当前新generation1/released0、
ref2/12CCF/3rails/ready/fault0、source1，检查点8415/8415/users0/pendingN/error0/awakeN/SPM0x40；
MM2896/MUX2867及starttime已固定、NRestarts0/0、modem0、NR/home/attached/正信号、bearer空/路由仅WLAN。
**新driver PM0/noirq0、kernel0/0**，不是清零旧22或本实例睡眠通过。八核/USB configured/device、
RTC空/PM_test none/trace0/sleep masked，LTE任务和恢复timer终止。首轮USB枚举波动只同角色重绑一次，
前后device/sink不变，未写角色/升压；无分区/NV/固件/IMU改动或短信/通话/蜂窝IP测试。最新入口及
剩余标准logind/长睡功耗/异常自然失网/SA-NSA边界见[新冷启动与LTE](docs/pecm30-managed-coldboot-lte-20261210.md)。
完整goal active，以下为历史。**

**2026-12-10 最新：动态源管理正式启动文件已原子部署，安装bundle由6dc1edc8变为72a421f7，
所有模块/固件/MM插件/n_gsm和已安装服务配置二进制均不变。修复正式runtime未显式source1、
stage却强制源请求计数0的冲突：启动健康接受合法in-flight，正式ready另验稳定idle与物理REQ归还。
实机部署/新正式check-assets及同boot verify-registration通过，原MM185272/MUX185225/starttime、
六模块inode、generation5/released4、ref2/12CCF/3rails/fault0、PM5/noirq4/kernel22/0及原启动记录
不变。检查点源9842/9842/users0/pendingN/error0/awakeN、SPM0x40；NR/home/attached/正信号、
bearer空/WLAN唯一路由，八核/USB configured/RTC空/PM_test none/trace0/sleep masked。安装和ready
检查unit均已终止exit0，文件部署回退timer停止。旧包/失败记录保留，无模块重载、MM/MUX停止、
新睡眠、短信/通话/蜂窝IP/NV/分区/USB角色或固件修改。**这不是新整套冷启动**，同boot ready
结果不能冒充新BROM/HS1/HS2验收。109套件/649项回归通过。旧6dc1edc8只读factory不再适用，当前入口及剩余目标见
[正式启动包部署](docs/pecm30-managed-source-startup-20261210.md)。完整goal active，以下为历史。**

**2026-12-10 最新：动态CCIF源管理已实机上线。先复验第四世代LTE→自动NR，再正常归还
EREG0、drain/detach、MD off/完整保护/隔离、双SCP reset和同owner release4；实际ref/CCF/rails
归零后启动第五世代md_src_lock_en1，HS2/启动AT/原生MM驻网通过，在线时源7043对、故障0。
第五世代标准MM LTE→自动NR再次通过，源7845→8370对；随后四级pm_test及一次RTC15真实deep
通过，实际13.312105539秒、RTC子IRQ7→8/alarm消费，恢复后自然MM TX+56/RX+116。
当前同5521dcea/#303/V12及原owner，generation5/released4、ref2/12CCF/3rails/ready/fault0，
检查点源8872/8872/users0/pendingN/error0/awakeN；MM185272/MUX185225、NRestarts0/0、modem0、
NR/home/attached/有效信号、bearer空/路由仅WLAN。driver PM5/noirq4，kernel22/0；新增为4debug
和1真实短睡，旧17未清零，不是22次完整睡眠。全部controller/timer终止，mask/trace/RTC恢复，
八核/USB/WLAN正常。原第三世代门禁误判证据保留，没有重放旧候选。新整套冷启动、标准logind
与长睡/最低功耗、完整异常/自然失网及SA/NSA仍未完成；无短信/通话/蜂窝IP/NV/分区/USB角色
或固件修改。107套件/628项回归通过。见[动态传输源、LTE/NR及短睡验收](docs/pecm30-managed-source-and-pm-20261210.md)。
完整goal active，以下为历史检查点。**

**2026-12-10 最新：第三世代真实CCIF源时钟启动已完成5300对get/put、HS2通过、源故障0；
但持续启动流量使用户态“5秒完全空闲快照”门禁误判，managed AT/MM尚未启动便停止。
原失败保留，未重试；同一控制器有序MD off/保护/隔离、双SCP reset、CCF/rails/ref归零后，
第四世代source-disabled回退成功。当前同5521dcea/#303/V12/原owner，generation4/released3，
ref2/12CCF/3rails/ready/fault0，source0/0、md_src_lock_en0；MM172382/MUX172323、真实NRestarts0/0、
modem0，NR/home/attached/有效信号、bearer空、路由仅WLAN。新driver PM0/noirq0，kernel17/0
未变，不是清零旧证据。任务/audit timer终止、mask/trace/RTC恢复，USB/WLAN正常。
本地已修启动健康与瞬时空闲混淆，并直接回放被拒真快照；尚未部署下一轮，不冒称managed
上线、当前世代LTE或睡眠已复验。104套件/599项回归通过。见
[真实传输时钟、误判与回退](docs/pecm30-managed-source-fallback-20261210.md)。完整goal active，以下为前序检查点。**

**2026-12-10 最新：真实源时钟get/put一次成功，SPM0x40→0x51→0x40，REQ/ACK实置位后
归还，on/off0→1/1、users0/pendingN/error0/awakeN。原厂on/off/ACK各返回-16，按实际硬件
接受，未重试；探针已卸载，owner引用2→3→2。随后自然MM收发TX+434/RX+279通过，并新做
标准MM LTE-only/home/attached/正信号→全RAT自动NR往返，原模式恢复、bearer空、路由仅WLAN。
原5521dcea/#303/V12、MM68345/MUX21362、modem7、PM17/noirq14、世代2及12CCF/3rails均未变，
故障0。主任务和两类独立timer已终止，USB/WLAN正常；md_src_lock_en仍0，不是逐次CCIF请求
或耗电闭环。专用故障收尾已离线注入及实际C验证，本次无故障，未执行冷恢复/generation3。
22项新增专项/证据测试及全量103套件/578项回归通过。见[真实源时钟及新LTE往返](docs/pecm30-source-clock-real-20261210.md)。
完整goal仍active，以下为前序检查点。**

**2026-12-10 最新：完整MUX被动采样已抓到一条新的405字节包，完整帧头FCS/长度核验为
DLCI2的398字节 `+EDMFAPP: 20000,203,...`。本机原厂RIL将其作为DMF网络信息，旧Android
日志也有同类报告；不反推旧RTC300未捕获payload，不将本次清醒采样当作新唤醒实测。
180秒窗口RX2772/TX2940与独立物理计数逐字节一致，只有正常MM查询，无新增AT/睡眠/数据。
原5521dcea/#303/V12、MM68345/MUX21362、modem7、PM17/noirq14、owner世代2及source请求0
未变；debug4已恢复0，任务和独立恢复timer已终止，USB/WLAN/NR正常。未盲发原厂周期/
moduleId setter、关闭未知报告或屏蔽MD唤醒。102套件/556项回归通过。见
[完整MUX与原厂DMF对照](docs/pecm30-full-mux-DMF-20261210.md)。完整goal继续active，以下为前序检查点。**

**2026-12-10 最新：标准RTC+120窗口通过，实际暂停110.668581853秒、RTC子IRQ5→6。
RTC+300在122.113282468秒由物理MD/CCIF IRQ223提前唤醒，子IRQ6未变、alarm当时仍armed，
返回时独立RX+1包/405字节、native TX不增；恢复后新query5、NR驻网/正信号通过。严格保留
300秒未通过，不重试、不猜旧payload。当前同5521dcea/#303/V12及原MM68345/MUX21362，
modem7、NRestarts1/0、kernel17/0/noirq14；17包含12debug+旧早醒+3RTC+此次物理早醒，
不是十七轮完整睡眠。原MD/owner/SCP/generation2/released1/fault0未变。另完成源时钟探针
实际只读装卸：execute=0、SPM读0x40、owner ref2→3→2、CCF/rails未变；已卸载，未发SMC，
source请求仍0，不能称握手或耗电闭环。所有任务/timer终止、mask恢复、trace0/RTC空，
八核/USB/WLAN正常、bearer空。无短信/通话/蜂窝IP/NV/分区/USB角色/内核替换或固件修改。
见[长窗口、物理唤醒与只读时钟探针](docs/pecm30-logind-long-and-source-inspect-20261210.md)，goal仍active。以下为历史。**

**2026-12-10 最新：标准logind四级debug及一次RTC真实deep已通过。同5521dcea/#303及
原V12包/插件、MM68345/MUX21362，NRestarts仍1/0；modem对象现5。platform原动作因
可选pm_wakeup_irq的ENODATA停止观察，失败保留，独立只读验收后未重做；新V15仅接续
processors/core/RTC，全链退出0。RTC+30窗口实际暂停24.778575540秒、子IRQ4→5、alarm消费、
wake IRQ133，恢复后新对象真实restore/query0与新query5、NR/home/attached/有效信号通过。
当前kernel15/0、noirq12，15=12debug+1旧早醒+2RTC，不是十五轮真实睡眠；core debug即使
有约5秒时钟差也不算真实deep。原MD/owner/SCP、generation2/released1、12CCF/3rails与
fault0未变，source请求仍0。全部controller/timer终止、四sleep target masked且持久mask
inode未动，trace0/RTC空、八核/USB configured/WLAN正常、bearer空。长睡/耗电/最低电源态、
完整异常/自然失网恢复和SA/NSA仍待验收；无短信/通话/蜂窝IP/NV/分区/USB角色/内核或
固件修改。99套件/529项回归通过。见[标准logind调试链与真实RTC](docs/pecm30-logind-standard-rtc-20261210.md)，goal仍active。以下为历史。**

**2026-12-10 最新：同V12包/原MM68345/MUX21362，标准logind的devices调试已实机通过。
实际PrepareForSleep、user.slice freeze/thaw、默认MM full remove/rescan让modem对象0→1，
同进程孤儿租约接管、原生restore/query0及恢复后新query5、NR注册正常，NRestarts仍1/0。
PM10→11、noirq8未变、kernel11/0；这是新增debug，不是新增真实deep。原控制器误读inactive
服务的空InvocationID而退出，清理完成、失败保留；独立只读witness从实际child journal和
冻结PM verify验收同一次请求，没有重做睡眠。持久mask inode不变，仅短窗运行时覆盖已清除，
四sleep target再masked、trace0/RTC空；八核/USB configured/WLAN正常、bearer空。source请求
仍0，MD/owner/SCP及generation2/released1未变。标准路径真实deep、长睡/功耗和完整异常/
自然失网恢复仍未完成。97套件/510项回归通过，无短信/通话/蜂窝IP/分区/NV/USB角色/内核或固件修改，goal继续active。
见[标准logind调试与恢复后实际查询](docs/pecm30-logind-radio-devices-20261210.md)。以下保留历史。**

**2026-12-10 最新：V12运行时通知租约已部署，一次MM SIGKILL自动恢复实机通过。
包6dc1edc8/插件99a15693，同5521dcea/#303及原MD/owner/SCP；旧MM56394正常归还0后
新67488实际持有root受保护文件/排他锁并query5。仅一次硬杀后systemd自动产生68345，
真实NRestarts1；原生initial5→孤儿接管→恢复/query0→新租约→设置/query5、NR驻网通过。
首次控制器因冻结reader只接受重启计数0而终止，原失败保留；独立只读witness真实接受
这一次计数1，没有再杀或手动start。MUX21362、generation2/released1、启动/BROM记录不变，
窗口原生TX+11298字节。随后本包LTE-only→全RAT自动NR/home/attached/有效信号往返通过，
约49.4秒，原模式恢复、bearer空、路由仅WLAN。本轮无PM，原kernel10/0及noirq8不变，
source请求仍0；未证明标准桌面睡眠/睡眠恢复后新EREG查询、长睡功耗、完整MD故障/自然失网、
SA/NSA或最新整套软件冷启动。全部控制器终止、timer inactive，trace0/RTC空，自动sleep
仍masked。95套件/498项回归通过，无短信/通话/蜂窝IP/NV/分区/USB角色/固件或内核改动，完整goal保持active。
见[通知租约与MM崩溃恢复](docs/pecm30-ereg-lease-crash-20261210.md)。以下保留历史。**

**2026-12-10 最新实机：EREG能力实际仅0–5(mask0x3f)，已按原厂版本5分支直接配置5并
真实读回，不盲试9。当前包67c473c0/插件0cadd10f，同5521dcea/#303及原owner/MD/SCP。
当前包LTE-only→全RAT自动NR/home/attached/有效信号通过；旧MM54702正常退出真实归还0，
新MM56394从0重配/读回5，MUX21362和资源实例不变。新四级pm_test后，一次RTC+15秒窗口
实际睡眠13.857296539秒、RTC子IRQ1→2，原MM/owner恢复；之后物理RX+20包/279字节、TX+434。
初版控制器锁目录错误在任何PM写入前安全退出并保留，修正显式base绑定的新目录链通过。
最终kernel10/0包含8debug+1旧早醒+1新RTC，不能算10次真实睡眠；noirq8、故障0、八核/
USB configured/WLAN正常。runtime848/feature14零payload、当前SCP日志6608字节无零长度错误，
消费者游标未动。source请求仍0；未证明耗电、最低电源态、桌面自动睡眠、崩溃持久恢复或SA/NSA。
全部本轮controller/timer终止，trace0/pm_test none/RTC空，四sleep target仍masked。
89套件/478项通过，无短信/拨号/蜂窝IP/NV/分区/USB角色/固件或内核改动；完整goal保持active。
见[原生EREG5、归还与RTC短窗](docs/pecm30-ereg-filter-rtc-20261210.md)。以下保留历史。**

**2026-12-10 最新能力分支：同5521dcea/#303及原owner/MD/SCP，现包e67dcb1e/插件74c2cd3e，
MM50720/MUX21362。原机RIL构造函数证实按REG_REPORT_MODE能力选通知分支，不是TTY类型；
真实EMDVER为带引号的"REG_REPORT_MODE","5"，EREG原模式0，V10已按真实格式解析并验收。
版本5原厂走EREG位置控制；V7兼容ECREG流程报错，但native已真实查回原值0后回退，未重试。
V8/V9解析不全也严格拒绝并回退；当前V10仅只读能力/原值，不能称过滤或早醒已修好。
当前包新增LTE-only→全RAT自动NR/home/attached/有效信号回归通过（约50.8秒），原模式恢复，
bearer空、WLAN唯一路由。更早ECREG0窗口本来就无CREG通知，不能据安静窗口归功于过滤。
owner仍generation2/released1、故障0，PM仍5/0，source请求仍0；无新PM/睡眠/MD/SCP/整机复位。
本轮controller/timer全部终止，trace0/pm_test none/RTC空；82套件/442项回归通过。
正确通知策略、自然失网/自动异常恢复、真实长睡/待机耗电、source-clock与SA/NSA仍待验收。
见[注册上报能力、归还与新LTE回归](docs/pecm30-reg-report-mode-20261210.md)。以下保留历史。**

**2026-12-10 最新通知/回归：仍同5521dcea/#303、owner3aa131af/MDfcba6745/SCP725cbce8，
资源generation2/released1未变。当前是V2包20658d3b、插件7d764284、MM40203/MUX21362，
不是下方旧6aea/CB状态。V3–V5均未取得实际mode1读回而被拒绝，已真实回退V2。
有界CMUX trace证实DLCI2周期CREG位置通知（44字节、home，约3.19–5.77秒），但未逐字节
捕获原早醒那一包。V5原生network口明确初始mode3，CREG=1后读回仍3；不是放宽解析就能修好。
原机RIL位置更新用独立ECREG控制，已取证但未下发新vendor设置。当前V2通知策略也未验收。
回退后已重新通过LTE-only/home/attached/有效信号→全RAT自动NR，原模式恢复、bearer空。
本轮无新睡眠/MD或SCP复位；PM仍5/0（包含4次debug和1次早醒），source请求仍0。
更新/模式unit终止，独立回退/恢复timer均inactive，trace0/pm_test none/RTC空；无短信/通话/
蜂窝IP/NV/分区/USB角色写入。自然失网、自动异常恢复、真实长睡/功耗和SA/NSA仍未验收。
见[位置通知、读回失败与LTE回归](docs/pecm30-creg-wake-and-readback-20261210.md)。以下保留历史。**

**2026-12-10 最新实机：同一个voltage-sync-v1 owner已真实完成第一代归还、第二代启动与
NR注册，不reload owner。第二代VMODEM575→825mV、严格读回通过，启动电压缓存修正确认。
仍同5521dcea/#303、包6aea2bd2/owner3aa131af/MDfcba6745/SCP725cbce8/CB插件；MM21400/
MUX21362、NRestarts0，实际LTE-only/home/attached/有效信号→全RAT自动NR往返通过。
本版四级pm_test首次通过，success0→4；随后仅一次15秒RTC真实deep约50.695ms即醒，RTC
子IRQ未增、alarm仍armed，严格记失败未重试。系统记录normal CCIF IRQ223；最终kernel5/0
包含4次debug和1次早醒，不能算5次完整真实睡眠。恢复后独立物理RX+13包/247字节、TX+56
字节，owner/原native进程不变、故障0、八核/WLAN/USB configured正常，alarm空、pm_test none。
runtime848/feature14零payload、当前6608字节有效SCP日志无零长度错误，未推进logger游标。
源时钟SMC仍0、自动sleep仍masked；完整自然失网/异常自动恢复、长睡功耗和SA/NSA仍未验收。
无短信/拨号/蜂窝IP或硬件角色/NV/分区写入。
见[同owner第二代、LTE与PM](docs/pecm30-md-second-lease-pm-20261210.md)。以下保留历史。**

**2026-12-10 前一实机：原owner的generation1、失败的generation2均已在完整MD off/
protection/isolation、双SCP reset与映射清理后真正归还。二次启动失败定位到持久regulator
consumer同值请求缓存：固件运行时已降到575mV，AP再set825mV却被内核当作no-op。
新owner3aa131af仅在MD上电前用标准regulator_sync_voltage重应用，保留严格电压读回；
完整包6aea2bd2已原子部署，MDfcba6745/SCP725cbce8/CB插件不变。旧owner安全卸载后，
新实例voltage-sync-v1从generation1开始，不冒称同实例第二代已通过。仍同5521dcea/#303，
HS2/AT及NR注册恢复，MM18773/MUX18751、NRestarts0、故障0、bearer空、WLAN唯一路由。
中途仅因根FS仍7GiB导致保存日志ENOSPC；已在线扩至现有Linux分区约44GiB，空闲37GiB，
Android64GiB不变，不改分区表/删数据；原失败证据保留，接续未再次启动MD/SCP。
本版同owner第二代、LTE往返和PM尚需回归；本boot PM0/0、ATF请求0，长期功耗/自然失网/
SA/NSA仍未验收。无短信/拨号/蜂窝IP、刷分区、NV或USB角色写入。
见[归还、电压同步与实机恢复](docs/pecm30-md-voltage-sync-recovery-20261210.md)。以下保留历史。**

**2026-12-10 前一实机：持久owner已完整打包并首次真正申请租约，不再仅为本地候选。
新boot5521dcea/#303，MDfcba6745/owner00abea5f/SCP725cbce8/包8199ef7f，自动HS2/AT/MM和
LTE-only→全RAT/NR通过；MM2743/MUX2706、NRestarts0。owner世代1、stage6、12路CCF/3路供电、
refcnt2、client_ready=Y，启动wakeup已放松、故障0。SCP映射清理首次随包部署；runtime848、
feature14零payload，6468字节有效新SCP日志无零长度错误。仅一次有序停MD/双SCP reset后
临时fastboot boot，未刷分区，不改NV/USB角色。ATF请求开/关仍0、md_src_lock_en0，不能声称
真实握手通过；本boot未睡眠，PM为0/0，旧boot9次成功只作历史。归还/第二世代、异常恢复、
自然失网、长待机与SA/NSA仍待验收。模式unit已终止、恢复timer inactive、四sleep target仍masked，
无短信/拨号/蜂窝IP。见[完整包与实机租约](docs/pecm30-md-owner-live-validation-20261210.md)。以下为历史。**

**2026-12-10 最新本地候选：已核对本机 ATF 时钟请求契约，成功的请求/ACK 也会
被外层转换为 -16，不能按返回值推断无副作用或盲目重试。第二版持久 owner 已接入
REQ/ACK 见证、源请求失败留存、启动/退出 wakeup 生命周期及 DPMAIF 父引用门禁。
7 项专项、完整 43 套件/262 项离线回归及 ARM64 W=1 构建通过；三个新模块均未
上传/加载，实机未发起该握手。
既有 LTE 驻网及 LTE↔NR 往返通过的结论不变；当前版 LTE 数据面、完整异常恢复、
自然失网、长期待机功耗及 SA/NSA 仍待验收。线上基线未替换，不将本地测试当实机证明。
见[ATF 契约与本地候选边界](docs/pecm30-md-owner-atf-20261210.md)。以下保留前一版记录。**

**2026-12-10 最新：已实现并接入独立候选的持久MD供电/CCF引用持有模块。
原MD模块卸载或初始化失败时，引用留在独立owner，不再随bootstrap对象丢失；
仅允许无依赖客户端、MD完整off/isolation/protection和双SCP core reset均成立后归还。
102个实际C新场景、127个既有资源检查、47个附加归还检查及ARM64 W=1构建通过。
新owner仅做过实机只读get/put加载/卸载：三路供电open计数均1→2→1、use计数不变，
12路时钟enable/prepare/protect不变；generation/资源启用/touched始终0，已卸载。
新MD候选a23f0222未上传/加载，线上仍0e02/#303、5b154988/a064a13f/2cb1f812、
原MM2943/MUX2873及NR，PM仍9/0。255项回归/42套件通过。
实际资源租约/有序归还、启动打包、ATF source-clock与data-owner协调仍待接入和实测，
不能把只读加载说成完整异常恢复通过。
见[持久资源owner与实机只读验证](docs/pecm30-md-persistent-resource-owner-20261210.md)。**

**2026-12-10 前一长睡检查点：同一0e02/#303、原MD/SCP/MM/MUX继续通过两轮真实deep恢复。
120秒RTC请求实际暂停118.3791秒，RTC子IRQ5→6；300秒请求在76.2343秒由normal
CCIF物理唤醒，子IRQ6未变、返回时alarm仍armed、实际RX405字节，不冒称睡满300秒。
两轮恢复后均有新的正常MM TX/物理RX；最终success9/fail0、driver suspend/resume9/
noirq8，故障0、八核/NR/原owner保持，trace0、alarm空。229项回归/38套件通过。
SCP映射清理候选已严格差量打包为4ff4286b，尚未部署；bootstrap MD的regulator/clock
引用持有尚不适用于同boot反复重载，完整异常恢复仍待补齐，不做裸reset或直接断电。
见[长窗口、重复恢复与资源生命周期](docs/pecm30-radio-long-sleep-and-lifetime-20261210.md)。**

**2026-12-10 前一检查点：q6 修正与本机配置模板已真正临时启动，当前boot
0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/#303，MD模块5b154988、SCP模块a064a13f、
bundle2cb1f812；自动HS2/AT/MM/NR、有效信号、LTE-only→全RAT/NR回归均通过。
q6已实际消费两帧/16字节payload，RX read=write=88；真实CCIF IRQ正常、异常/故障0。
首次候选boot b7a7dd4e在加载MD前因原始传感器配置RAM失效而停止，已只读取证并
用本机已存原厂配置构造同样的AP-IMU私有副本；实际私有配置hash逐字节符合“原件仅
禁用同一IMU组”，不改固件指令、原始RAM/NV或AP引脚所有权。新boot的6468字节SCP
日志无零长度错误，runtime848/feature14零payload。最新206项回归/35套件通过。
RTC保护的devices/platform/processors/core四级PM已实际通过：prepare/suspend/resume各4、
noirq3，kernel success4/fail0。随后在线MD真实deep已取得两次RTC唤醒与一次物理MD唤醒：
首次15秒RTC请求实际暂停13.5035秒、RTC子IRQ2→3；30秒窗口在25.6994秒由normal
CCIF IRQ223/MT_SYSIRQ194唤醒，RTC仍armed、子IRQ未变，独立证明物理MD唤醒，但
该窗口严格判为未睡满并停止原系列。另一次独立60秒RTC请求实际暂停58.0058秒、RTC
子IRQ4→5通过。最终success7/fail0、noirq6、异常/故障0；同boot/原MM2943/MUX2873
和NR驻网保持，恢复后正常MM新增TX56字节、物理RX10包/116字节，非缓存驻网假象。
接收trace已恢复0、RTC alarm为空。尚非长时/多轮系列、待机耗电或物理电源键唤醒验收。
四sleep target仍masked，无短信/通话/蜂窝IP测试。
见[配置RAM依赖修正与q6实机验收](docs/pecm30-scp-template-and-q6-validation-20261210.md)、
[物理CCIF唤醒与第二次RTC深睡](docs/pecm30-radio-physical-wake-20261210.md)。**

**2026-12-10 历史 PM 拒绝实测：RTC 保护的 devices 调试被 MD prepare 以 EBUSY 安全拒绝，
没有进入真实睡眠，MM/WLAN/ACM 保持正常。只读确认 q6 留有88字节：两条完整 IMSA/
IMSDC 下行消息（channel57/59）；旧 worker 不消费 q6，PM 未知队列门禁必然拒绝，
不能删除门禁冒充通过。已按本机 OPPO 原厂“未打开 IMS 端口丢包”的逻辑补 q6 有界
白名单消费者及 IRQ/PM 接入；20个实际C解析场景、77个IRQ/worker/PM场景、134项Python
回归和 ARM64 W=1 构建通过，仅本地候选5b154988，未加载。线上仍3c8a063c/#303/
66ae8352；pm_test已恢复none、RTC alarm已清。另修正测试脚本缓冲写在失败关闭时重复
触发sysfs的问题，当前实测日志中的2次prepare拒绝不能算2次独立验收。
见[PM拒绝取证与q6修正](docs/pecm30-radio-pm-test-20261210.md)。**

**2026-12-10 前一实机里程碑：已修复 n_gsm 原子上下文发送，新的异步TTY/双CCIF IRQ模块已真正
临时启动并验收，不再只是候选。当前boot 3c8a063c-4e88-4127-b4d5-886813917efe/#303，
模块66ae8352、包71be2f0a、CB插件不变；systemd自动HS2/AT/MUX/MM/NR成功，真实IRQ
递增，异常/发送故障/取消字节均0，5秒空闲窗口服务循环增量0（旧版约125次/秒）。
随后LTE-only/home/attached/有效信号→全RAT/NR往返再次通过；原模式已恢复。
stock feature14仍NOT_SUPPORT/data_len0、runtime848，6468字节有效SCP新日志无零长度错误。
72个实际C场景、118项Python回归及4项交接测试通过。在线MD整机睡眠/待机耗电、自然
失网恢复、异常恢复与数据owner协调、跨小区和SA/NSA仍未验收；四sleep target仍masked，
无短信/通话/蜂窝IP测试。空闲循环消除不是电池功耗测量。见[异步发送与实机IRQ验收](docs/pecm30-md-async-tx-20261210.md)。**

**2026-12-10 历史阶段：LTE基本驻网、有效信号及LTE→全RAT/NR已通过；当时仍为
stock验收boot dff7b216-cf4a-457a-b680-654296703fef/#303，模块f323、CB插件不变。
原厂未协商SCP-CCISM的路径已修正，不能沿用下方历史“仅NR/零长度仍触发”的现状描述。
本轮仅本地完成loader内部CCIF IRQ事件候选和HS1错误传播，106项回归（含33个实际C
IRQ/worker场景）及ARM64 W=1构建通过，尚未部署；线上只读仍约124次/秒轮询。
真正IRQ wake/freezer/在线MD整机PM及功耗、自然失网与跨小区、SA/NSA仍未验收，
四个睡眠target保持masked；没有短信、通话或蜂窝IP测试。
见[事件候选与剩余边界](docs/pecm30-md-ccif-irq-20261210.md)。以下为历史阶段记录。**

**2026-12-10 后续：native MM限次恢复策略已部署，且冷启动与LTE/NR回归通过。
当前boot738f9bcd-5953-44ef-aab1-9b065dcf2a98，插件a55fe87f…；真实RBREADY19ms，
SCP/HS2/AT/MUX/MM/注册由systemd一次完成。CCISM新增阶段证据：SHM_ACK之后、
CCISM_DONE/MD_STATE之前32KiB已全零，排除必须等后面通知才首次清坏的解释，
尚未查明初始化/映射/保护具体根因。ready只读复验现可追加且不覆盖原记录、
不重放BROM；MM/MUX PID保持。每MM进程最多3次无数据owner注册恢复，已做实际C
回调/取消/门禁/退避检查，但尚无真实失网恢复实测。在线MD整机PM/功耗、SA/NSA、
业务协调仍未完成；无短信/通话/蜂窝IP测试。见[恢复与共享环边界](docs/pecm30-radio-recovery-and-ccism-boundary-20261210.md)。**

**2026-12-10 00:24 +08:00 新 opt-in 镜像首次真正开机自动驻网通过：新 boot
69721769-246d-4ecb-8d2c-bf32c952054c，systemd 独立完成 SCP/logger/sensor-event、
HS2/AT、n_gsm/MUX/MM，无 SSH 手工接续，radio-start/ready 均退出0；boot54.46秒
已 registered/home/attached，真实 RBREADY12ms。随后标准 MM 接口 LTE-only→全 RAT
自动 NR 实际往返成功；397秒独立采样仍NR、signal86、MD异常0、bearer空、
NV只读、WLAN/ACM/IIO正常。未刷分区，新临时镜像仅追加 pecm30.radio=1；旧
镜像不启用此链。已停用危险旧 autotest。CCISM仍全零/length0；掉网恢复候选仅
本地编译未部署，在线MD整机PM/功耗、SA/NSA仍未完成。未发短信、拨号或蜂窝IP。
见[开机自动基带与新启动 LTE 验收](docs/pecm30-radio-autostart-20261210.md)。**

**2026-12-09 23:58 +08:00 Linux LTE 驻网与 MM 射频控制实测通过：同一 boot
94a5724d-d8ee-4d35-9205-006e998676f0、不复位 MD/SCP，先 EOPS0 自动 NR，再仅
ERAT3/0、保持 E5GOPT7，实际 COPS AcT7、CEREG home/AcT7、CGATT1 通过；
原选择模式完整回退。随后新 MM 插件经标准模式接口 LTE→全 RAT 自动 NR
往返通过，修复注册技术显示滞后；NR 信号由 0 恢复至约84–88、recent=yes。
当前插件905abd3b…，MM 已持有3/59，禁止活跃时用裸 AT 抢这两口。CCISM 区
只读仍全零，不能将它写为已修复，也不能继续认定它必然阻断基本 LTE 驻网。
开机自动基带、掉网恢复、在线 MD 整机睡眠/功耗和更广 SA/NSA 场景仍未完成；
未发短信、拨号、启 APN/IMS/PDP 或蜂窝 IP。当前 NR/home/attached、bearer 空、
异常0、WLAN/ACM正常。见[无人值守 LTE 与 MM 射频验收](docs/pecm30-lte-and-radio-unattended-20261209.md)。**

**2026-12-09 23:20 +08:00 SCP 服务整合验收通过：新 boot
94a5724d-d8ee-4d35-9205-006e998676f0 的 15 文件冻结包由单次入口自动完成
logger IRQ、legacy SENSOR INIT_DONE 接收、HS2、真实 RBREADY（17 ms）、
CCISM_DONE、MD READY 和 AT 三项。共享 GPR 修正为 8f000000/300000，实际 MPU8
读回正确；提前挂接 logger 避免错过固件初始化定时器，真实产出 8110 字节。
通知消费后五邮箱 TX/RX 均为 0，SCP 自行睡眠；一次 A1/A2 均 ACK a0，唤醒时
固件配置仍在、释放后再次 sleep_debug=4。睡眠中 AP 读 SRAM 为 0 不是状态丢失。
原生 MM/MUX 恢复，中国移动 home/attached/5gnr、bearer 空、MD 异常 0；
AP 加速度/陀螺仪三组三轴正常，iio-sensor-proxy 已恢复 active。未启蜂窝数据、
APN/IMS、短信或拨号，未刷分区、改 NV/固件指令、切 USB 角色或交接 IMU 引脚。
这是 SCP 子系统闭环，不是整机 suspend 或普通开机自动基带验收。CCCI
ring write(7 0 18) 零长度仍待定位；LTE/短信/通话状态不变。
见[共享内存、IRQ 服务与睡眠唤醒](docs/pecm30-scp-services-20261209.md)。**

**2026-12-09 21:45 +08:00 SCP 启动延迟实测修复：原版新启动日志确认三次
IMU SPI 探测阻塞约123秒。保持AP IMU引脚/驱动不变，仅给SCP提供不声明IMU的
私有配置副本，真实SHM_INIT→RBREADY由两次基线的108071/108108毫秒降到19毫秒。
新boot b2893448-7774-4b8c-9d12-790483887f42，HS2、CCISM_DONE、MD READY及
AT三项通过，MM/MUX与SIM恢复、中国移动registered/home/attached、实际5gnr、
异常0/bearer空；AP加速度/陀螺仪三轴读取通过，iio-sensor-proxy已恢复。
原配置逐字节不变，固件实际使用私有副本；未改固件指令或NV分区，未刷镜像、
切USB角色或启用蜂窝数据。新13文件包显式opt-in，旧包保留；这是单次受控
交接对照，不是普通开机自动基带。logger/ipi_bsy与ring7零长度问题仍待补齐，
LTE/短信/通话状态不变。见[延迟根因、修复与验收](docs/pecm30-scp-latency-20261209.md)。**

**2026-12-09 19:50 +08:00 完整启动验收通过：用户重新接回USB后，核验同一
serial的真实bootloader fastboot，仅临时启动完整内存候选一次。新boot为
0115ba4e-c004-4005-b9f4-7735a4c0608b，WLAN SSH与ACM均恢复；LK/BROM、真实
HS1/HS2、SCP RBREADY、CCISM_DONE、MD READY和AT/ATI/CGMR由冻结包一次入口
自动通过。真实RBREADY耗时108071毫秒，109份接收样本证明从pending到成功；
只发一次SHM_INIT，没有人工MMIO接续、重发、二次冷恢复或SPI2时钟干预。
随后原生MUX/MM恢复active、SIM active、中国移动registered/home/attached、
实际5gnr，MD异常0；DPMAIF/ccmni0不存在、bearer空、蜂窝profile自动连接关闭，
默认路由仅WLAN，NV仍只读。设备端结果和交接日志已取回，使用本轮已验证的
13文件冻结包；不把启动入口本身写成自动注册或普通开机自启动。108秒等待的
固件内部原因仍未确定，LTE/短信/通话仍未验收。本轮未刷分区、未切USB角色，
未启APN/IMS、蜂窝IP或发送短信。见[完整自动握手验收](docs/pecm30-linux-radio-return-20261209.md)。**

**2026-12-09 自动启动收敛（此前记录）：已将迟到RBREADY接收收进严格SCP探针，不再依赖
当前boot专用MMIO接续脚本。显式异步模式只发一次SHM_INIT，确认TX消费后释放
awake，再以10分钟绝对门限接收；pending不算成功，原请求、pin9及md0/op0/value2
全部核验后才放行CCISM_DONE。超时/信号取消接收，卸载同步排空worker，入口总
门限增至780秒并清理整个子进程组。实际C89项、启动入口22项、接收/运行时5项
及相关回归通过，W=1构建通过；新13文件冻结包已安装，无副作用加载/卸载实测
通过，加载前后MM仍registered。随后只执行一次有序关停MD/SCP、RTC/WDT标记
并复位的交接；目标尚未重新枚举，WLAN SSH也未恢复。尚未启动新一轮候选、
没有新boot的自动握手验收；不重复复位、不刷分区、不切USB角色。上轮NR/SIM
成功是复位前状态，不代表现在在线；LTE/短信仍未验收。
见[异步接收收敛与交接边界](docs/pecm30-linux-radio-return-20261209.md)。**

**2026-12-09 后续实测：受控远程复位→真实fastboot→临时启动修正镜像成功，
WLAN SSH在线；LK/BROM、真实HS1/HS2、迟到的SCP RBREADY和基本AT均已通过。
发现安全rootfs沿用了3 MiB NC SMEM，而本机LK要求11 MiB；已修复构建器和DTS，
实机确认0x8e000000..0x8eafffff全部reserved，不再绕过内存预检。另修关电前
VDNR三个ACK“任一位即通过”的缺陷，29项实际C用例通过，修正版已用于本轮。
当前boot为bb0fb7f5-1e42-42b7-a928-a27ea049fcc2，HS1=0x8001、真实HS2=Y、
MD异常0。SCP初次超过2秒门限，之后真实RBREADY留在邮箱；已严格核验原请求、
TX消费及pin9/md0/op0/value2，只接续一次迟到回复，不重发SHM、不重置SCP/MD。
CCISM_DONE、MD READY及AT/ATI/CGMR通过，MM/MUX已恢复active，SIM对象正常，
中国移动registered/home/attached、实际5gnr。DPMAIF和ccmni0不存在、bearer空，
蜂窝profile不自动连接，默认路由仅WLAN，NV分区只读，未发短信、拨号或蜂窝IP。
SCP期间曾在疑似传感器SPI传输中轮询；暂保SPI2时钟前真实回复已到，不能把它
当作时钟修复，已恢复auto，未改引脚归属。自动冷启动等待/接续尚需收敛，
本轮不算LTE或短信验收。见[最新实测与边界](docs/pecm30-linux-radio-return-20261209.md)。**

**2026-12-09 用户授权自主交接：已先关停/隔离MD，再确认SCP reset请求消费，
写回原厂RTC/WDT fastboot标志，只发起一次硬件复位；随后目标USB/WLAN未恢复。
尚未确认到fastboot，候选镜像未启动，不能记为新boot或HS1修复成功。
未刷固件/NV分区、未切USB角色或重复复位；保留现场与主机USB枚举失败日志，
继续本地准备，链路恢复后先读回再验收。详见[自主交接记录](docs/pecm30-linux-radio-return-20261209.md)。**

**2026-12-09 返回Linux续作：正常Android→fastboot→临时启动已验证#303，WLAN SSH
正常；本次基带启动却停在HS1之前，LTE对照尚未执行。SCP真实RBREADY、BROM只读
flags/done均通过，但不是MD就绪。修复SCP探针“unlock再次lock”和skip隐藏加锁，
实际BOOTING通知已消费且A1/A2配对通过，仍无HS1；不冒称已修好冷启动。
MM暂保持masked/inactive，MUX和DPMAIF未运行，没有短信/IP业务或追加冷恢复。
续作核对原厂MD1 `.prepare/.enable`，不能把先解除保护再上电误判为根因；
一次AP remap只读仍全零，不代表实际配置一定为零。已本地构建保留当前安全
kernel/ramdisk、增加显式LK release与保留页的候选，补严格阶段失败门禁，
新/旧各4项启动仿真通过；尚未重启/部署，仍无HS1，不宣称冷启动修复。
后续再修SHM_INIT把任意中断当成功、误清其他通知及module init吞错，实际C45项
检查通过；严格一次性启动入口及12文件包已安装但未执行。旧boot的只读预检
按预期拒绝缺少LK保留页，未创建新启动尝试。97项回归及8项仿真通过，
仍需手动进入fastboot后做候选实机验收，不重放直接TOPRGU交接。
见[返回Linux与启动隔离](docs/pecm30-linux-radio-return-20261209.md)。**

**2026-12-09 Android对照续作：用户授权切换后，直接软件复位首启出现
MD_BOOT_HS1_FAIL、IMEI/SIM暂不可用；另经授权正常重启Android一次，HS1/HS2
通过，用户确认IMEI/SIM恢复，自动取证LOADED/46000/NR_SA。已采原机RIL基线，
移动数据开关全0，没有短信/IP测试。USB恢复后已实测Android关闭数据也能驻LTE，
slot0 CS/PS HOME；原机仅写ERAT3/0、E5GOPT保持7。已恢复完整原集合和NR_SA。
归档期间USB短暂离线后自行恢复，08:13 UTC再次确认SIM/NR正常、数据0和回退完成；未再次复位。
Linux→Android有序关停/交接仍有缺口，不能重放运行中基带的直接TOPRGU复位。
见[对照、故障与恢复记录](docs/pecm30-android-radio-comparison-20261209.md)。**

**2026-12-09 短信/通话接口已接入：真实 MM Messaging/Voice D-Bus 已导出，
SMS PDU 模式、sm/me/mt 存储和默认 sm、CNMI 及原厂 ECPI 通知配置已确认；冷恢复
后仍正常 registered/home/attached。新增原厂单行 PDU 提交/存储实现及 native44
被动通知分派，修正早期 CPMS 未就绪、空格解析与通用来电配置阻塞。用户已确认
号码，普通来信仍未收到；随后核对原厂完整映射，补通用通知口2、SMS初始化/确认
口5和 direct-CMT/CNMA 处理，正确口上的初始化通过。hello3 仍未收到；另补 MM
对短信口5的持续读取和有界数字前导 CMT 头兼容。随后 hello4 实测全部五口持续
读取，仍未捕获入站 PDU，短信对象为0；不能把监听漏项认定为实际根因，真实
接收仍未验收，下一步宜做同卡 Android 接收/RIL 对照，而非继续重复发送。
随后获用户授权向指定号码单次外发测试短信，已明确使用原厂口5，但基带立即
返回 `+CMS ERROR: 331`（No network），未成功提交、未重发；未进行呼叫。
后续核对短信口：SMSC非空，5GS NAS当前未允许、IMS无注册证据；单次 NAS
能力请求未改变状态。随后获准4G对照：LTE-only偏好未改变实际NR驻留，
同运营商LTE重注册返回CME100，未达到驻网条件，未增加短信提交；已恢复原
ERAT22/0及手动NR选网，仍registered/home/5gnr。随后原厂网络口3的NR控制已
确认，但关闭NR/组合LTE偏好后仍搜索、无真实LTE；已全部恢复。修复了诊断
helper新开TTY未设raw的缺口。用户确认Android同卡4G可用；一次授权基带冷恢复
后原生attach持有1/2/3/5/59/45/44，3/59已恢复。EFUN顺序和自动选网延长观察
仍只出现LTE小区/注册0或2，未真正驻LTE；已全部回退NR，未增加短信或IP业务。
92项相关检查通过；现已取得Android关闭数据的LTE切网实录，下一步对齐Linux的
自动选网/E5GOPT7后单独切ERAT3/0；差异尚不是已证实根因，短信仍未修复。
电话声音、IMS/VoLTE 与实际业务仍未验收。DMA/probe OFF，普通移动数据保护
不变；相关离线回归和插件 Werror 构建通过，不能代替实际业务验收。
见 [接口实现、证据与业务边界](docs/pecm30-telephony-20261209.md)。**

发送承载诊断和4G对照回退注意事项见
[CMS331 排查](docs/pecm30-sms-send-investigation-20261209.md)。

**2026-12-08 原生 MM/NM 数据接入首次通过：原生 n_gsm 的 1/45/44 与真实
ccmni0 同组，MM bearer 创建/删除、NM 连接、动态 IPv4/32 + MTU1500、断开后的
DEACT/ifdown、地址清除和 DMA idle 已实测。发送门全程关闭，TX0，成功窗口
被动 RX96 字节被丢弃；不宣称零计费或 MM/NM 公网已验收。修正 probe 关通道、
角色标志、EIF link-local、异步 EAPNINFO 和安装 owner 等集成问题。诊断 profile
临时 root-only，避免桌面初始向导反复激活；无普通应用数据放行。bearer 仍单次
使用，下次连接需要外部冷恢复，未隐藏复位。未刷分区、切 USB 角色或重启整机。
见 [接入实测、部署和剩余边界](docs/pecm30-cellular-mm-nm-20261208.md)。**

**2026-12-08 限量蜂窝 IPv4 往返首次通过：3 个请求全部完成 TX 回收，收到
1.1.1.1 的 2 个匹配回复；PIT 消费6项、fault/MD异常0。已定位并修复启动时共享
DPMAIF 复位清掉 MD 接收配置的问题：零流量对照证实 4000008f→0，移除 start
复位并增加新鲜硬件门禁后配置保持、真实 RX 恢复；未跳 PIT 或放宽校验。另纠正
UL 0x8000 信息通知被误当致命错误。四个诊断窗口主机观察 TX+RX 合计860字节，
不是运营商计费保证。已按 idle/正常卸载条件冷恢复，MM 注册、无 bearer/netns，
DMA/probe OFF、source/预算0、MD接收初始化有效；修正模块已永久保存，未开普通
应用数据。原生 MUX 退出、首包丢失与 MM 数据 bearer 仍待完成。
见 [限量结果、根因与证据](docs/pecm30-cellular-pit-probe-20261208.md)。**

**2026-12-08 联网前准备/恢复闭环已实测：PDP、MUX/NetAgent、动态 IPv4/source、
显式 MTU、隔离 host route、关闭门控通过；PDP/DMA/netns 收尾后按 idle/正常卸载
条件显式冷恢复，MM 重新 registered/home/attached、无 bearer，默认路由仅 WLAN，
DMA/probe OFF、source0、异常0。原生 MUX→raw 退出仍失败，没有冒充修复；固件
nanoMIPS 反汇编确认还存在 UART 异步交还。新增限量 MUX 测试入口仅离线/默认
dry-run，149项回归通过；本轮未发公网包，真实 IP/RX/PIT 和 MM 数据 bearer
仍未验收。未刷分区、未切 USB 角色或重启整机。
见 [联网前闭环与下一测试边界](docs/pecm30-cellular-pretest-closure-20261208.md)。**

**2026-12-08 移动数据 1/2 项已实测通过：按原机 RIL/原厂 CCMNI/AOSP 策略，
IPv4 MTU0 使用经真实内核核对的显式主机默认 1500（不是网络报告）；source、
地址、MTU、host route 和关闭门控已验证，首次 `preprobe_ready=true`。
主通道 DEACT/OK、ifdown 和内核 DOWN 证明去激活完成，down ACK 的 CME5636
仍如实记录，未冒充成功；PDP/DMA/netns 收尾通过，TX/RX/budget0、异常0。
MUX raw 退出仍失败，已按 DMA idle/正常卸载条件冷恢复再恢复 MM；未发公网包，
未刷分区或切角色。130 项回归通过，整体数据目标仍进行中。
见 [本轮结果与剩余边界](docs/pecm30-cellular-ready-20261208.md)。**

**2026-12-08 运行时 MUX/NetAgent 实测：DLCI 0/1/45/44 建立，1/45 AT、EIFCONFIG
和配置后的 up 确认通过；EPDN 已真实返回接口及 IPv4。完整联网前准备仍未通过：
EPDN MTU 查询 ERROR、CGCONTRDP 仅有 DNS/MTU0，down 确认 CME5636，MUX 退出后
raw AT 恢复未通过。未绑定 source、未放行或发送公网包；本轮 DMA TX/RX 0，
不能据此验收此前的空 PIT。115 项测试通过；已明确冷恢复并恢复 MM 注册，无
bearer/netns，DMA/probe OFF，默认路由仅 WLAN。未刷分区或切 USB 角色。
见 [运行时进展与剩余阻塞](docs/pecm30-cellular-mux-runtime-20261208.md)。**

**2026-12-08 移动数据本地续作：完成官方 MT6297 PIT/dummy 路径复核及捕获空项
的安全回放；原机 init/IDA 确认 basic MUX 与数据/NetAgent DLCI 1/45/44，新增
纯离线帧/EIF codec。78 项测试、两端各 24,022 组 driver / 88,832 组 descriptor
检查及诊断模块 W=1 构建通过。未操作设备、未发蜂窝流量、未部署；空 PIT 根因、
运行时 MUX/NetAgent、EPDN 和公网仍未通过。
见 [PIT 与 MUX 本地进展](docs/pecm30-cellular-pit-mux-20261208.md)。**

**2026-12-08 晚间移动数据续作：已修复 loader 丢弃 LHIF 队列映射 RPC `0x400D`
导致 EAPNACT 一直等待的问题；补齐实际 netif 0 / queue 2 握手后，六轮有代码/
诊断差异的实测均在约 0.34–0.52 秒返回 AID 1 与 OK。接口绑定和上网仍未通过：
EPDN 等待时，producer=3 的第三项 PIT 全零，发布等待 2 秒后保护停机；32 位
coherent 单变量对照也失败，已撤回。未到公网 probe 分支，TX IP 字节 0；
部分轮次接收并丢弃 96 字节，不声称零计费。MM bearer 保护不变，未刷分区或切
USB 角色。结束时已冷恢复并重新注册，最终模块零 IP 字节保护复验通过；DMA/probe
OFF、ccmni0 DOWN/unmanaged、无 bearer/netns，默认路由仅 WLAN，异常 0。
见 [LHIF 修复、PIT 与 NetAgent 后续](docs/pecm30-cellular-lhif-20261208.md)。**

**2026-12-08 联网前准备已实机验证：目标 #303 通过临时 boot 启动，WLAN SSH
恢复；新 source 绑定模块的默认拒绝、晚绑定/不可换址、10 秒停机及活跃卸载保护均
通过，DMA IP 字节 0。索引 0 激活仅试一次，只收到 EWIFIPDNACT URC，8 秒及
后续 65 秒被动接收均无终结/AID，未发公网包，不能宣称 5841 已解决。
已明确冷恢复 SCP/MD，MM 再次 registered/home/attached、无 bearer、异常 0；
新模块最终 DMA/probe OFF、ccmni0 DOWN/unmanaged、无地址或残留 netns。
未刷分区、未切 USB 角色。见 [实机测试与恢复](docs/pecm30-cellular-device-test-20261208.md)。**

**2026-12-08 移动数据本地准备续作（未操作手机）：原机 RIL 复核纠正首个唯一
APN 的 EAPNACT 索引为 0（EAPNSET 仍为 1/2），ifst=20、接口取 transIntfId % 100；
关闭命令末项为关闭原因而非激活索引。此前 5841 使用 1，修正后尚未实测，不能称已修复。
已补严格激活/地址/MTU codec、隔离限量计划和故障清理离线回放，以及首次开窗前
绑定动态 source 的模块；26 项协议/生命周期测试、两端各 23,999 组 driver/
88,832 组 descriptor 检查与 W=1 交叉编译通过。未部署、不发蜂窝包，MM 保护不变。
见 [联网前本地准备](docs/pecm30-cellular-local-preflight-20261208.md)。**

**2026-12-08 DPMAIF 数据驱动首版已热加载：真实 `ccmni0` raw-IP 网卡、MT6297
DMA/IRQ、TX/RX、分片组包与乱序 BAT 回收已实现。设备实测队列启停、活跃卸载
保护、独立 netns 的关闭发送门负向测试、10 秒自动停止均通过，DMA IP 字节 0、
基带异常 0；当前 DMA OFF、网卡 DOWN/unmanaged。公网仍未通：在 DMA 正常时
EAPNACT 仍报 5841，PDP 激活/地址绑定及真实 IP 收发验收未完成；MM 保留数据保护。
驱动是受限 bring-up 版，不代表正式 PM/睡眠/吞吐闭环。见
[数据驱动与验证边界](docs/pecm30-dpmaif-20261208.md)。**

**2026-12-07 移动数据低流量准备：按 SIM 仅 30 MB 的约束，已部署 cmnet 手动
计费配置，禁止自动连接、不接管默认路由/DNS、暂禁 IPv6；未激活 PDP 或发送
蜂窝 IP。MT6297 BAT/DRB/PIT 纯软件辅助函数完成，原厂结构体比对在 native
ASan/UBSan 与 AArch64/QEMU 各通过 88,832 组向量；这不代表 DMA/网卡已实现。
MM bearer 仍明确拒绝，注册和 WLAN 调试保持正常；实际数据面及硬流量隔离待补，
当前内核未启用 nftables。见 [上网准备与流量边界](docs/pecm30-cellular-data-prep-20261207.md)。**

**2026-12-07 ModemManager 控制面已接入：新增真正的 `/dev/ttyCCCI0`，通过本机
专用 PECM30 插件与 udev 规则接入系统服务。`mmcli` 实测显示中国移动、
`registered/home/attached`，NetworkManager 已出现 `ttyCCCI0:gsm:disconnected`。
修复了本机 CEREG 双位 AcT、附加字段与 36 位小区 ID 的解析，并限制为 IRA
字符集，避免把 ASCII 运营商信息误当 UCS2。SCP/MD 冷复位后由插件自行开射频、
等待 SIM 就绪并恢复注册；原始 AT 与 TTY 互斥，避免并发窃取应答。
移动数据创建明确返回 Unsupported，不发送 CGACT/MIPC；信号条仍未验收。
详见 [桌面控制面接入](docs/pecm30-modemmanager-20261207.md)。**

**2026-12-07 插卡实测：SIM 已返回 `CPIN: READY`，中国移动本地注册成功
（`COPS: China Mobile`、`CREG/CGREG/CEREG` 的注册状态均为 1），
分组域 `CGATT: 1`。SCP/MD 冷复位后重新开启射频也能再次注册，异常计数 0。
移动数据尚未打通：没有蜂窝 netdev，标准 `CGACT=1,1` 会挂起 AT，需要冷复位恢复；
原机 2024 RIL 的完整 APN/数据设置流程仍返回 5841。参考机的 MIPC 通道 217
触发本机 `ccci_apis.c:1574` 断言，已撤下并恢复注册；接下来走本机 MT6297 DPMAIF。
未拨号、未发短信；不能仅凭 AcT=11 宣称 5G SA/NSA 验收。
详见 [插卡与数据链路记录](docs/pecm30-modem-sim-20261207.md)。**

**2026-12-07 基带 AT 双向通信已打通：修正 FS 回复丢失 CCCI `reserved`
事务标识、恢复统一 8 字节 ring 布局、及时进入 HS2 常驻服务，并补齐 SCP
复位后的 VMODEM 启动电压（575→825 mV，MD SRAM 825 mV、VRFDIG 700 mV）。
`AT` / `ATI` / `AT+CGMR` 均真实返回 `OK`；首次会话约 21 分钟后复查仍正常，
连续两轮 Linux 内 SCP/MD 冷复位启动通过、异常计数均为 0。
此段为插卡前记录；SIM/注册及 ModemManager 控制面的后续验证见页首。
DPMAIF 和正式电源所有权/休眠集成仍未完成；历史启动镜像尚未重新验收。
详见 [SIM 测试前状态与复现入口](docs/pecm30-modem-pre-sim-20261207.md)。**

**2026-12-07 启动显示问题：`Starting Virtual Console Setup...` 的真实根因是
`debug-shell.service` 在整个生命周期持有 `/dev/console` 的 `flock`，导致
`systemd-vconsole-setup` 永久等待。当前 rootfs 已静态 mask 该 unit，内核命令行也
带 `systemd.mask=systemd-vconsole-setup.service`，当前 boot 在 14.7 秒内完成
userspace 启动并进入 Plasma。构建器
`scripts/build-pecm30-rootfs-boot.py` 现会在最终 cmdline 中检测任何来源的
`systemd.debug_shell=` 并自动加入同一 mask，包括过去绕过保护的
`--cmdline-extra` 路径；安全镜像
`artifacts/boot-rootfs-vconsole-safe-20261207.img` 已复建验证。另一次纯黑屏是
闲置后 kscreenlocker/PowerDevil 关闭 DSI DPMS，已通过
禁用自动锁屏和闲置 DPMS 修复；两者不是同一故障。`systemd-analyze` 的
“kernel 11min” 是暖启动 arch timer 偏移导致的假值。详见
[rootfs 启动记录](docs/pecm30-rootfs-plasma-mobile.md#2026-12-06启动卡在-starting-virtual-console-setup)
与 [DPMS 定位](docs/pecm30-display-dpms-idle-20261207.md)。**

**2026-12-06 深夜基带突破：SCP 已能从 Linux 冷启动，不再依赖 Android/LK
的既有运行态。根因是 SCP DRAM 窗口内容被实验污染：`0x97b00000` 必须是完整
原厂 payload（`0xba600`）、`0x97d00000` 必须是 A_dram 镜像（`0x13cd`），
当时误将 `core0+0x44/0x48` 当作 DRAM 堆；2026-12-09 已纠正为共享保留区
`0x8f000000/0x300000`，堆仍由 region-info 指定，见页首最新验收。该历史启动中 `SHM_INIT → RBREADY` 仅
10 ms，`md-loader` 走到真实 HS2（`hs2 real rch=000f00b3`，
`boot ret=0 status0=5443000c`），`/dev/ccci_at` 的 URC 正常。
MD 运行态必须同时挂载 `nvdata`/`protect1`/`protect2`/`nvcfg`，否则会在
`ccci_fs.c:1302` 断言。当时的 q5 AT 上行边界现已修复，根因与最新验证见
页首 2026-12-07 记录，原先的 DHL/port-open 推断撤回。镜像
`artifacts/boot-rootfs-scpearly-cold-20261206.img`（只 SCP）与
`artifacts/boot-rootfs-scp-md-20261206.img`（SCP+MD 自动）已构建，待下次
fastboot 验证。见 [冷启动配方](docs/pecm30-scp-coldboot-20261206.md)。**

**2026-12-04 已部署安全修补版 #303：独立 release/模块目录，fastboot boot 临时
启动，未刷 boot/固件/GPT。RTC、四级 pm_test、s2idle 21 秒、直接 deep 31 秒、
logind deep 27 秒均通过，同一 boot ID 的计数 7 成功/0 失败（包含四次 pm_test）。
恢复后 GPU 12 帧、49,152 像素匹配；WLAN SSH、ACM 简单往返正常，八核在线、
零失败系统服务。univpll_d2 已实际注册。CPU/CCI 安全保护代码已部署但仍无
cpufreq policies，深 idle 未启用；clk_ignore_unused 和自动睡眠 mask 保留，
物理按键唤醒未测、USB 偶发重枚举仍在。#302 资料保留为历史/回退基线。
详见 [#303 部署验证](docs/pecm30-pm-deploy-20261204.md)。**

**2026-12-03 电源前三项续作：本地补齐 CPU/CCI 切源/PLL 失败后的禁止盲降压、
错误状态锁定及双轨失败停止；1,612 组频率转换、74,446 组原生电压模型通过。
按官方定义补齐 MCUSYS 缺失的 univpll_d2 父源；只读盘点得到 139 个时钟条目，
其中 104 个 hardware-on 且无 enable/prepare vote，不能据此判为可关闭。
PMIC 按键 wake 失败现中止 suspend 并回收已设置 IRQ；128 项 Python 回归、
C 模型、四个 object 与 DTB 本地构建通过。内核代码未部署，实机仍为 #302。
深 idle 还需原厂 MCU ready/邮箱协作；clk_ignore_unused 与自动睡眠 mask 保留，
物理按键唤醒未验收，不标记三项完成。见 [前三项续作](docs/pecm30-pm-next123-20261203.md)。**

**2026-12-03 CPU/CCI 本地续作：原厂 hybrid SRAM 内容与实测频率/电压不符，
尚未证明 AP 可独占调频，未试写固件请求。新增默认关闭的共享双轨耦合候选，
64,155 组转换模型通过；修正 native cpufreq 降压失败后未先补压就恢复高频的
回退风险。113 项 Python 回归及 C 模型通过，基线配置的独立 object 构建通过。
以上代码未部署，实机仍是 #302、无 cpufreq policies，未宣称恢复 DVFS。
详见 [CPU/CCI 本地实现与所有权审计](docs/pecm30-cpu-dvfs-local-20261203.md)。**

**2026-12-03 桌面电源续测：#302 修复遗漏的 GPU SRAM/VSRAM_MD 消费者及
双轨耦合，桌面跨过电源清理正常；8 档 GPU OPP 与低频回程共 108 帧校验通过。
桌面四级 pm_test、s2idle、systemd/logind 默认唤醒策略的 25/300/60/600 秒 deep
均通过；60 秒轮覆盖软件锁屏和静音播放/丢弃采集流恢复，最新 success=11/fail=0。
干净 rootfs 的音频 helper 权限、alsa-utils 依赖、UCM 查找与 capture 探测路由已修正。
104 项 Python 回归与既有 C 模型通过。物理按键唤醒、拔线功耗和正常关机/重启按
无人值守要求跳过；自动睡眠仍屏蔽。clk_ignore_unused 仍保留，当前无 CPU
cpufreq policies、cpuidle driver 为 none，不能把历史 DVFS 当作当前验收。
收尾 ACM 一次提示符前断开后，连续 10 次往返及 3 次重开通过；偶发 USB
重枚举尚未定位，输出为无人值守安全保持静音，不宣称全部电源管理闭环。
四轮 DPMS/GPU 校验未复现 USB 断连；已核实 A55 与 CCI 共用 VPROC2/
VSRAM_PROC2、A76 使用 VGPU11/VSRAM_PROC1。只读采样约 1048/725/675 MHz；
通用 cpufreq-dt 安全门禁仅本地构建，尚未部署，未宣称恢复 CPU DVFS。
详见 [电源续测与 CPU DVFS 审计](docs/pecm30-pm-followup-20261203.md)。**

**2026-12-03 前一阶段（#300 文本模式）：VRF12 已显式保持，不再依赖全局 regulator 保电。
进一步定位并补齐原厂 PSCI 下线后的 core-off 供电握手，#300 已内置驱动。
七个副核两轮全部下线/恢复、RTC 与四级 pm_test 全通过；s2idle 实测 21 秒，
deep 连续三轮各 26 秒由 RTC 唤醒，同一 boot ID 下 CPU/ACM/WLAN 均恢复。
78 项 Python 回归与关核 C 模型通过；未刷分区、未切 USB 角色。
仍保留 clk_ignore_unused，功耗、长时/桌面睡眠及全部 LK 依赖消除未验收。
见 [关核供电握手与睡眠实测](docs/pecm30-power-cpuhp-20261203.md)；
[先前 #299 阶段](docs/pecm30-power-sleep-live-20261203.md)保留历史失败证据。**

**2026-12-02 晚更新：#295 补齐 MT6853 PHY 的 VBUS/AVALID/SESSEND
输入选择后，BusyBox 和现有 rootfs 的 ACM 均恢复；rootfs multi-user
进入 running，无失败服务，WLAN 当前地址 `192.0.2.159`。
已核验主机密钥和设备身份并成功登录 WLAN SSH，30 分钟 uptime
复查仍 running/ACM configured。下文 `.145` 及失联描述属于历史阶段。
仍保留 regulator/clock 全局参数，未重验
Plasma、Type-C/OTG 或睡眠；见 [实机证据](docs/pecm30-usb-phy-vbus-20261202.md)。**

原整理日期：**2026-11-27**（下方专项表已按 2026-12-14 校正；历史细节以上方时间条目和 `docs/` 为准）。
以下保留 2026-11-22 的历史里程碑摘要。

### 历史里程碑摘要 (2026-11-22)

> 2026-12-22 更正：下文 GPU 高频为历史档位记录，不能作为实频依据。当前 PECM30 仅使用 390–730 MHz。

1. **CPU & GPU DVFS 硬件锁攻破与性能完全释放**：
   - 逆向分析天玑 720 (MT6853) 的 MCUPM (RV33 微控制器) 固件，定位到固件偏移 `0x014550` 处的 Turn Point 静态配置表。
   - 对物理主分区 `/dev/sdc43` (`mcupm_1`) 刷写补丁固件，成功破除原厂对大核频率的硬编码限制，释放至 **2.40 GHz**；保留物理备份分区 `/dev/sdc44` (`mcupm_2`) 完好作为防砖兜底。
   - 大核 (2× Cortex-A76) 解锁并稳定运行于 **2.40 GHz** (16 档完整调度)，小核 (6× Cortex-A55) 运行于 **2.00 GHz** (16 档完整调度)，GPU (Mali-G57 MC3) 提升至 **800 MHz (800U) / 950 MHz**。DVFS 调频与多轨供电协同稳定无宕机。
2. **液晶面板具体物理模组精确识别**：
   - 确认具体面板模组型号为 **BOE TV065FHM-NH0** (模组料号 BV065FHM-N00)，驱动 IC 为 Novatek NT36672C，规格为 6.5 英寸 1080×2400 @ 90 Hz。
3. **Wi-Fi 实际连网与出厂 MAC 注入**：
   - 从 `proinfo` 物理分区读取出厂唯一真实 MAC 地址 `02:00:00:00:00:01`。
   - STA 接口 (`wlan0`) 成功关联真实 AP、完成 4-way 握手，DHCP 自动分配内网 IP **`192.0.2.145`**（早期记录中的 `.154` 已随 rootfs 重装失效），外网 DNS、ICMP 与 pacman 软件源下载验证全通。双接口中 `wlan0` 为主连网接口，`wlan1` 为 P2P 辅助接口。
4. **蓝牙出厂物理地址 (BD_ADDR) 注入**：
   - 从 `proinfo` 物理分区解析出厂唯一硬件 BD_ADDR `02:00:00:00:00:02`，不再依赖固件默认占位地址 `00:00:46:67:61:01`。
5. **外设主线 DTS 正式合入**：
   - MT6360 双通道白色闪光灯 / 手电筒 (`white:flash`、`white:flash_1`) 和 MT6359 振动器 (`regulator-haptic`) 正式合入 `arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`，机身震感与灯光已在实机回归验证。
6. **Arch Linux ARM 用户态交互与软件包系统完善**：
   - 解决 pacman 因内核未启用 Landlock LSM 报错 `restricting filesystem access failed because landlock is not supported by the kernel` 的问题（注释 `/etc/pacman.conf` 中 `DownloadUser = alpm`），软件包安装恢复全功能。
   - 解决 Plasma Mobile 虚拟键盘 (`plasma-keyboard`) 机制问题，修复 Wayland input-panel / input-method 协议配置，实现屏幕键盘自适应弹出与中英文双语输入。
7. **音频三大件实机闭环通过（2026-11-23，Kernel #269）**：
   - **扬声器**：UCM 补开 `ADDA_DL_CH3/CH4` 并把 `LOL Mux` 切到 `Playback`（DAC_3RD）；AW87339 驱动已绑定 I2C6 `0x58`。修复 MT6359 输出 PGA 的反向增益映射后，ALSA 最大档 `18` 对应硬件 raw `0`（+8 dB）；实测旧档到最大档的 1 kHz 基波与 RMS 均提升约 **+7.8 dB**。另按原厂 Music DRC 参数加入 `+3 dB` 用户态压缩/限幅补偿，同条件声学闭环实测 RMS `+1.92 dB`、峰值 `+2.54 dB`。
   - **听筒**：按 OPPO 原厂走线把 `mt_rcv_event()` 与 DAPM route 改为 **DACR**；播放时 `0x2588=0x3006`、`0x2594=0x0097`、`DACR On`、`DACL Off`。同样修复反向增益映射后，`Handset Volume=18 -> 0x260e=0x0000`，1 kHz 基波三轮交替实测提升约 **+12.0 dB**。
   - **主麦克风**：DTS 增加 `mediatek,mic-type-0/1/2 = <3>`（DCC），录音时 `0x2508=0x5443`；录音从修复前的**精确全零**变为可拾取扬声器/听筒测试音，峰值 **2177**。
   - **耳机孔 / 三输出与动态输入设备**：ACCdet 已识别 `Headphone Jack=on` 与 `Headset Mic Jack=on`。最终不再用组合 profile 替换输出，而是由单一 `HiFi` profile 暴露 **3 个独立 sink + 1 个常驻 source**：`HiFi__Headphone__sink`（`hw:0,0`/DL1，2 声道）、`HiFi__Earpiece__sink`（`hw:0,2`/DL2，1 声道）、`HiFi__Speaker__sink`（`hw:0,3`/DL3，1 声道）与常驻 `HiFi__Mic__source`（机身主麦，ADC_R）。耳机麦路径 `AIN1 -> PGA_L -> ADC_L`，仅在 `Headset Mic Jack=on` 时由 `pecm30-audio-jack.service` 通过 `pw-loopback` 动态创建 `HiFi__Headset__source`，拔出后销毁并回到主麦。听筒不再借用 Headphone 的 `hw:0,0`，因此不需要通过切 profile 来“替换设备”。`pecm30-audio-jack.service` 由 `pactl subscribe` 事件驱动，30 秒兜底重同步；按用户选择或实际活动的输出设置 `HP Mux`/`RCV Mux`/`LOL Mux` 与对应 switch；插拔只改变默认 sink/source，不隐藏其他设备。Headphone 与 Earpiece 的模拟端仍由 mux 二选一，不要求同时发声；设备列表和选择本身已独立。用户已确认直接 ALSA 测试音可听，PipeWire 50% 音量下左右声道测试音可听且响度适中；8 秒耳机麦录音在用户发声后出现清晰人声谐波，峰值 `-26.7 dBFS`。
   - **验证方法**：极低电平 1 kHz 文件播放 + 主麦录音 + 0.5 s 窗 FFT，不是仅凭 DAPM/寄存器推断。证据与脚本见 `docs/pecm30-audio-subsystem-fix-20261122.md` 与 `artifacts/audio-tests/`。
   - **验收**：用户已在 KDE/实机上确认扬声器、听筒和主麦克风均可用；耳机孔随后完成插入检测、三 sink、双声道路由与耳机麦拾音验证。KDE 音频设备列表可同时看到 Headphones、Earpiece、Loudspeaker；录音设备平常只显示 Internal Main Microphone，插入耳麦后才动态出现 Headset Microphone，拔出即消失。选择默认 sink 或向指定 sink 播放时，路由服务会通过 `pactl subscribe` 事件快速切换物理 mux；插拔只改变默认设备。早期双 source 方案已实测耳机麦与主麦可同时采集且电平和来源不同；当前最终方案改成耳麦插入时动态创建 source。耳机麦清晰度、绝对声压级校准、失真与长时间稳定性仍待确认。Kernel #269 通过 `fastboot boot` 临时启动，**boot 分区未刷写**，重启后需重新启动该镜像或在获准后刷入。
   - **听筒“切换后无声”复核（2026-11-23 晚）**：DL2 路径本身正常。`RCV Mux/Earpiece Switch` 关闭时主麦 1 kHz 中位数 `782`，打开后 `12458`（**+24.0 dB**）；单声道 PCM 能实时到达 DACR（填 1 kHz 后放 700 Hz，录音出现 700 Hz 而 1 kHz 消失），不存在旧缓冲假象。主观听不到的原因是桌面通道测试音本身为 176–270 Hz 低频“咚”声，而听筒 300 Hz 比 1 kHz 低 **17.7 dB**（语音段 receiver）。复测请用 1 kHz/700 Hz 音，不要用 KDE `Front Left/Center`。详见 `docs/pecm30-audio-subsystem-fix-20261122.md` §0.9 与 `artifacts/audio-tests/earpiece-debug-20261123/`。
   - **KDE 播放测试 “Invalid state”**：根因是 `libcanberra` 0.30 Pulse 后端在 `pipewire-pulse` 停服后保留失败 context，之后每次播放返回 `CA_ERROR_STATE`。已加 `ensure_context()` 重连补丁并安装修复版 `/usr/lib/libcanberra-0.30/libcanberra-pulse.so`（SHA256 `2ba076e256f977f7a883ad8d0b6380b73a548009c2bc1219599a4853c29d5b84`）；完整停服复测从永久 `-3` 变为恢复后 `0 Success`，KDE `Test -> Front Left` 不再报错。
8. **USB-PD 9V/2A 与 GM3.0 风格电量管理**：
   - TCPC/MT6360 协商到 9V/2A（18W）；驱动监听 PD 契约并动态调整 MIVR/AICR，拔出或 5V 时复位。
   - 电池改用 BLP805 100 点 OCV 标定表，并加入单调性过滤、限速步进与库仑积分，消除 91%→97% 的瞬时跳变；实机到达 100% 满电锁存。
9. **桌面蓝牙服务恢复**：
   - 启用 `bluetooth.service`，补齐 D-Bus 激活链接与 `AutoEnable=true`，将 `alarm` 加入 `rfkill` 组；桌面设置可正常加载，控制器以出厂 BD_ADDR 上电并扫描到真实设备。
   - Test Headset 已实际配对并通过 A2DP/AAC 播放。内核缺少 `CONFIG_BT_RFCOMM` 与 `/dev/uinput` 时，HFP 与 AVRCP 会失败；本轮已在运行内核上热加载 `rfcomm.ko` 和 `uinput.ko`，HFP CVSD profile 可建立，AVRCP 生成 `Test Headset (AVRCP)` 输入设备。正式内核应固化 `CONFIG_BT_RFCOMM=m`、`CONFIG_BT_RFCOMM_TTY=y`、`CONFIG_INPUT_UINPUT=m`。
10. **GPU Wayland 硬件渲染与 90Hz 桌面**：
   - 使用 `KWIN_DRM_DEVICES=/dev/dri/card1:/dev/dri/card0` 将 Panfrost 渲染节点与 MediaTek 显示节点分离，消除 8 个 `llvmpipe` 软件线程。
   - 60Hz/90Hz 双模式可用，熄屏唤醒花屏已修复；KWin 当前输出配置使用 1080×2400@90Hz。
11. **LSM6DSM 加速度计/陀螺仪主线闭环（2026-11-23，Kernel #270）**：
   - 确认 LSM6DSM 接在 AP **SPI2**（CS0，GPIO24..27 mode 1），必须使用 **SPI mode 3**；`WHO_AM_I(0x0f)=0x6a`。
   - `CONFIG_IIO_ST_LSM6DSX_SPI` 改为内置，`st,lsm6dsm` 正式节点挂到 `&spi2`；GPIO3/EINT3 中断与 104 Hz FIFO 实测通过。
   - 生成 `lsm6dsm_accel` / `lsm6dsm_gyro` 两个 IIO 设备；静止时 `acc_z≈-9.70 m/s²`，陀螺仪零偏正常；最终 `mount-matrix=0,1,0;1,0,0;0,0,-1`，正常竖屏、左右横屏和屏幕朝上平放均已实测。
   - 早期“SPI2 无器件/必须上 SCP”的结论已修正：根因是 SPI mode 0，不是电源或 runtime PM。
12. **USB2 OTG Host 路径接通（2026-11-26，Kernel #276）**：
   - MTU3 的 xHCI 子节点已补入主线 DTS；USB2 root hub 实际枚举到 **1 个端口**，`usb-otg-vbus` 5V 升压轨可见。
   - 之前日志中的 `USB0 root hub has no ports` 指 USB3 root hub，不是 USB2。IPPC 报告 U3 端口数为 0，且 DTS 明确禁用 U3，因此本机 OTG host 能力为 USB2。
   - MT6360 TCPM 最终注册成功；启动早期的 `Failed to register tcpci port` 是 MTU3 role-switch 尚未就绪导致的 `-EPROBE_DEFER`，已改为不输出伪失败日志。
   - 外部 U 盘/键鼠等 OTG 设备的插入枚举仍待人工插拔验收；测试期间禁止直接写 `usb_role` 强制切换角色。

详见专项报告：
- [核心性能解锁、无线连网与外设全面回归实测报告](docs/pecm30-cpu-gpu-wifi-peripherals-20261121.md)
- [Plasma Mobile 桌面实测与花屏修复记录](docs/pecm30-rootfs-plasma-mobile.md)
- [Wi-Fi 驱动移植记录](docs/pecm30-wifi-driver-port-20261120.md)
- [XAGA 与 qqcandy 基带参考核查](docs/pecm30-baseband-xaga-reference-20261123.md)
- [基带 CCCI/FS/RPC bring-up：HS1 → HS2](docs/pecm30-modem-rpc-20261205.md)
- [基带启动链取证与 SMEM 隔离](docs/pecm30-modem-bringup-20261204.md)
- [SMEM 隔离部署与本轮 LK 启动记录恢复](docs/pecm30-modem-lk-export-20261204.md)
- [MD 电源/时钟平台层与 LK 状态交接](docs/pecm30-modem-platform-20261204.md)
- [ATF 只读查询与 BROM 前置条件](docs/pecm30-modem-brom-20261204.md)
- [首次 ROM 路径与冷态资源持有层](docs/pecm30-modem-owner-20261204.md)
- [remap/MPU 取证与 ATF 阶段限制](docs/pecm30-modem-memory-20261204.md)
- [不刷 LK 的 RAM 阶段 release 与首次 BROM PASS](docs/pecm30-modem-lk-stage-20261204.md)
- [音频子系统修复与实机验收记录](docs/pecm30-audio-subsystem-fix-20261122.md)
- [USB-PD 9V/2A 与电量计](docs/pecm30-charging-pd-9v2a-fuelgauge-20261122.md)
- [LSM6DSM 加速度计/陀螺仪主线 Bring-up](docs/pecm30-imu-lsm6dsm-bringup-20261123.md)
- [桌面蓝牙服务修复](docs/pecm30-desktop-bluetooth-fix-20261121.md)
- [充电闭环改造](docs/pecm30-charging-bringup-20261118.md)
- [蓝牙真机记录](docs/pecm30-bluetooth-test-20261118.md)

---

## 设备与测试基线

| 项目 | 信息 |
|---|---|
| 机型 | OPPO A53 5G，PECM30 / OP4E49 / Project 20041 |
| 测试设备序列号 | `PECM30TEST000001` |
| SoC | MediaTek MT6853 / Dimensity 720 (天玑 720) |
| CPU / 内存 | 8核全开（2× A76 + 6× A55；硬件频率/GPU 解锁与历史 DVFS 实测见下方 2026-11-22 归档）；8 GiB LPDDR4X。**当前主线镜像无 cpufreq policies / cpuidle driver** |
| 实际面板 | 京东方 BOE TV065FHM-NH0 (BV065FHM-N00)，控制芯片 Novatek NT36672C，6.5 英寸 1080×2400 @ 90 Hz |
| GPU | Mali-G57 MC3，Panfrost，Wayland 硬件加速；PECM30 已核对 390/520/650/730 MHz 四档实频 |
| PMIC | MT6359P、MT6360；另有 MT6315 供电节点 |
| 存储 | SK hynix `H9HQ15AFAMBDAR`，UFS，约 128 GB |
| 无线连接 | MT6631 A-die + CONNSYS，Wi-Fi 双频实测连网（DHCP，本会话 IP `192.0.2.159`；出厂 MAC `02:00:00:00:00:01`），蓝牙出厂 BD_ADDR `02:00:00:00:00:02`（来自 proinfo） |
| 最近完整回归基线 / 分支 | #307 为 2026-12-21 历史基线；#309（`pecm30-v7.3`，含 MFG0 双时钟）仅回归 GPU、桌面、WLAN SSH 和四摄采集，不是全外设复验 |
| 测试方式 | 指定设备的 `fastboot boot` 临时启动；严禁刷写 `boot` 或 `recovery` 分区 |

**状态含义：**“已实测”仅覆盖该行写明的功能；“部分实测”表示仍有关键缺口；
“待实测”表示已有配置或驱动，但没有充分的功能证据；“未完成”表示尚无可用的整条功能路径。

---

## 启动、存储与基础接口

| 部件                    | 状态    | 已确认                                                                                              | 限制 / 待办                              |
| --------------------- | ----- | ------------------------------------------------------------------------------------------------ | ------------------------------------ |
| 内核启动、CPU、内存           | 部分实测 | #305 八核在线，继承已验证的 core-off 握手，桌面深睡恢复通过；DVFS 数据保留为历史 | 当前无 cpufreq policies，cpuidle driver=none；需恢复 CPU 调频关联与安全双轨时序，不能沿用历史频率结论 |
| UFS存储                 | 部分实测  | 识别设备和分区，可读取并校验 boot/lk/lk2/mcupm，已实测在板读取与写入 `/dev/sdc43`                                         | 性能优化与休眠恢复测试待跟进                       |
| microSD / MSDC        | 不适用    | 本机无卡槽（用户确认） | 不做验证；启动仍有控制器探测超时日志                   |
| USB设备模式               | 已实测    | ECM 网络及 TCP/SSH shell 可用；ACM 枚举为 `18d1:4ee7` / `/dev/ttyACM0`，`pecm30-console.py` 可用 libusb 完成 root 登录并在退出时重新绑定 `cdc_acm`；连接 PC SDP 时 TCPM 保持 `device` 数据角色 | OTG 自动切换后设备模式回退与整机大吞吐长期稳定性待持续观察               |
| USB主机 / OTG           | 已实测 | MTU3 + xHCI USB2 host 路径、TCPM source/host 自动切换、`usb-otg-vbus` 5V boost 与 CHERRY USB HID 枚举均已在 #279 实测通过；PC VBUS 拔出后接 OTG 自动成 host，host 状态拔插约 2 秒恢复并重新枚举（device 2 -> 3） | USB3 端口数为 0；完全无 VBUS 的断电冷启动未单独复测；禁止手动写 `usb_role` 强制切换 |
| UART                  | 待实测   | 串口驱动和内核日志控制台已注册                                                                                  | 外部 UART 电气连接及独立收发未验证                 |
| I²C                   | 部分实测  | 与 MT6360 通信、ADC 和稳压器寄存器访问可用；I2C1 `0x30` MMC5603、`0x46` STK33502（光感/距离，当前 iio:device5）均已加载 | 其他总线和全部外围器件未逐一验证；STK33502 精度未校准 |
| SPI                   | 部分实测  | SPI4/CS0 触摸在 1 MHz 及 9.6 MHz 上限配置传输正常，源时钟 109.2 MHz                                              | 其他控制器、指纹、实际 SCK 波形未验证                |
| GPIO / EINT           | 部分实测  | PMIC EINT118、MT6360 EINT10、GPIO80 中断注册；输入配置已接入                                                   | 仍未逐脚验证全部 GPIO                        |
| 硬件看门狗                 | 已实测   | 多次使临时测试系统复位返回 Android                                                                            | 不是系统休眠或正常软件关机的验证                     |
| 硬件随机数                 | 待专项验证 | RNG 驱动注册，系统随机池完成初始化                                                                              | 未做输出质量及长时专项测试                        |
| NVMEM / efuse / SoC信息 | 部分实测  | 已有相关节点和驱动基础，`proinfo` 读取出厂 MAC 与序列号验证成功                                                          | DSI PHY 校准 cell 未接入，socinfo 仍有缺失数据错误 |
| ramoops / pstore      | 部分实测  | 注册、挂载和部分重启后的日志回读已有记录                                                                             | 不同重启路径的持久保留能力未系统验证                   |
| PWM                   | 待实测   | 已有控制器配置                                                                                          | 未验证实际引脚波形或外设；面板背光使用 DCS 命令           |

---

## 屏幕与GPU

| 部件 / 功能 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| 原生面板 / DRM | 已实测 | BOE TV065FHM-NH0 (Novatek NT36672C)，1080×2400 @ 90 Hz，原生扫描输出，控制台与图形界面完美显示 | — |
| 刷新率 | 已实测 | 默认标称 60 Hz，最高标称 90 Hz；历史实测约 59.34 / 88.85 Hz | 不开放高于 90 Hz 的模式 |
| 显示休眠 / 重开 | 已实测 | #302 DPMS 三路 regulator use=0→1、DCS 0x9c；桌面 300 秒 deep 后约 88.8 Hz 扫描、硬件 GLSL 与 KWin 恢复 | 无人值守未重新做主观画面/物理触摸验收 |
| 背光 | 部分实测 | DCS 亮度命令已发送，面板可见输出已确认 | 亮度曲线精细调节与自动光感联动待适配 |
| 面板供电 | 已实测 | 不再依赖 LK 常开：`panel-io` 由 GPIO41 控制、`panel-bias-positive/negative` 分别由 GPIO137/138 控制；三者保留 `regulator-boot-on` 但去掉 `regulator-always-on`，由面板驱动按 `vddio -> vsp -> vsn` 顺序上下电；GPIO86 面板 reset 已进 pinctrl | 偏压芯片 OCP2130 的故障/电流状态未读回 |
| GPU基础作业 | 已实测 | 基础作业与 Panfrost 渲染通过 | — |
| GPU shader / AFBC | 已实测 | Panfrost 驱动，通过 `PAN_MESA_DEBUG=linear,noafbc` 解决跨步与压缩花屏问题 | AFBC 硬件扫描输出直接合成待完善 |
| GPU绘制到面板 | 已实测 | GPU→线性 DMA-BUF→原生 KMS；全分辨率全通道渲染通过 | — |
| 桌面环境合成 (Plasma Mobile) | 已实测 | SDDM + KWin Wayland + Plasma Mobile 6.8.3 完整启动，1080×2400 @ 90 Hz 渲染流畅，屏幕键盘自适应弹出与输入正常 | — |
| GPU运行时电源与 DVFS | 部分实测 | `simple_ondemand`、四档频率和降频回程、运行时挂起与唤醒已观察；空闲时 MFG 域可关闭 | 长稳、系统级休眠及下拉主观体验待验收 |

---

## 电源、RTC、按键与电池

| 部件 / 功能 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| MT6359P / MT6360中断 | 已实测 | 父子中断域工作，空闲计数稳定 | 系统休眠后的中断唤醒未验证 |
| MT6359 RTC | 已实测 | 年份正确读出 2026；连续 3 次 5 秒闹钟通过 | 未测试设置硬件时钟或关机闹钟唤醒 |
| 电源键、音量键 | 已实测短按 | 电源/音量上/音量下按下与松开正常响应，空闲 IRQ 稳定；长按电源+音量上已多次人工用于强制复位进 fastboot | 休眠唤醒未验证 |
| 振动器 | 已实测 | MT6359 `regulator-haptic` 节点并入主线 DTS，工作电压 1.2V-3.3V，真机分档震动触感清晰 | — |
| 闪光灯 / 手电筒 | 已实测 | MT6360 双白色 LED (`white:flash`, `white:flash_1`) 并入主线 DTS，常亮与闪光模式实机正常发光 | — |
| MT6360 ADC | 已实测 | 11 通道可读；电压/电流/芯片温度有合理读数 | 未用外部高精度仪表校准 |
| MT6359 AUXADC电池电压 | 已实测 | 常规/阻抗采样换算修复通过 | 不等于电池电量、温度和电流算法完成 |
| 电池电量 / SOC | 已实测 | BLP805 100 点 OCV 表 + 单调性过滤 + 限速步进 + 库仑积分；消除 91%→97% 跳变，满电 100% 锁存 | 需继续做完整充放电循环与高温/低温工况验证 |
| MT6360充电器 | 已实测 | BC1.2 与 USB-PD 输入限流生效；9V/2A 契约下 AICR 2.0A、MIVR 8.1V，5V/拔出自动复位；实机充至 100% | NTC 温控、JEITA 与安全定时器仍需补齐 |
| USB-C / PD控制器 | 已实测 | TCPC 探测成功，`/sys/class/typec/port0` 为 dual-role；PD 电源完成 9V/2A（18W）协商；#279 的 VBUS 移除后 DRP 重启 workaround 已实测生效，OTG source/host 与 HID 枚举全程未手写 `usb_role` | 启动日志仍可能出现 OF graph 依赖环提示 |
| 稳压器 / PMIC供电 | 部分实测 | 当前镜像无全局 regulator 保电；VRF12 显式保持，IMU/VCN33 preflight 通过；MFG0/VPROC1、MFG1/VSRAM_MD 消费者与耦合已实测，GPU SRAM 随域启停、全 OPP 电压匹配 | 仍保留 clk_ignore_unused，CPU DVFS 与其他消费者未全部验收 |
| 整机休眠 / 唤醒 | 部分实测 | #303/#305 继承的桌面四级 pm_test、21 秒 s2idle、直接及 systemd/logind deep 通过；RTC 唤醒同一 boot ID 恢复（success≥7/fail=0） | 物理电源键唤醒、拔线功耗和多小时睡眠未测；自动睡眠仍屏蔽；无 CPU cpufreq/cpuidle |
| 正常关机 | 部分实测 | 关机命令返回 0；进入关机充电画面，USB 调试退出 | 拔线后完全断电未验证 |

---

## 音频子系统

| 部件 / 功能 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| 扬声器 | **用户实测可用** | UCM 补开 `ADDA_DL_CH3/CH4` + `LOL Mux=Playback`；AW87339 绑定 I2C6 `0x58`；修复反向 PGA 映射，`Lineout Volume=18 -> 0x260a=0x0000`（+8 dB），实测提升约 +7.8 dB；加入原厂参数近似的 Music DRC（`+3 dB`，限幅 `-0.5 dBFS`），同条件实测 RMS +1.92 dB、峰值 +2.54 dB | 绝对声压级、失真与长时间稳定性未校准 |
| 听筒 | **用户实测可用** | `mt_rcv_event()` 与 route 改为 DACR；`0x2588=0x3006`、`0x2594=0x0097`；修复反向 PGA 映射，`Handset Volume=18 -> 0x260e=0x0000`（+8 dB），1 kHz 基波三轮交替实测提升约 +12.0 dB。现使用独立 `hw:0,2`/DL2，作为 `HiFi__Earpiece__sink` 与 Headphone、Speaker 同时枚举；路由验证 DAPM `Earpiece: On`，10% 音量 `-40 dBFS` 1 kHz 经主麦回收仍可测得 1 kHz 相对邻带 **+11.17 dB**。2026-11-23 晚复核：模拟开关 off→on 主麦 1 kHz 中位数 `782→12458`（**+24.0 dB**）；单声道 PCM 实时到达 DACR；300 Hz 比 1 kHz 低 **17.7 dB**。KDE `Front Left/Center` 测试音为 176–270 Hz 低频，听筒无法还原，属预期，复测请用 1 kHz/700 Hz | Headphone 与 Earpiece 的模拟端仍由 mux 二选一，不要求并发；绝对声压级与长时间稳定性未校准 |
| 主麦克风 | **用户实测可用** | DTS `mic-type-0/1/2 = 3`（DCC）；录音时 `0x2508=0x5443`，可拾取扬声器/听筒 1 kHz 测试音，峰值 2177；UCM 将其映射到 `AIN0 -> PGA_R -> ADC_R`，作为独立 `HiFi__Mic__source` | 副麦、降噪、音量校准与长时间稳定性未验证 |
| 耳机输出 / 插入检测 | **用户实测可用** | ACCdet 同时报告 `Headphone Jack=on`、`Headset Mic Jack=on`；单一 `HiFi` profile 同时生成 48 kHz 的 `HiFi__Headphone__sink`（`hw:0,0`/DL1）、`HiFi__Earpiece__sink`（`hw:0,2`/DL2）与 `HiFi__Speaker__sink`（`hw:0,3`/DL3），均为独立设备项。DAPM 确认 Headphone 路由为 `HP Mux=Audio Playback`、`Headphone L/R On`、`DACL/DACR On`；用户确认直接 ALSA 与 PipeWire 50% 音量下的 440/660/880 Hz 左右声道序列均可听且响度适中；`pecm30-audio-jack.service` 通过 `pactl subscribe` 事件和 30 秒兜底根据默认/活动 sink 切换 mux，插拔只改变 default sink/source | 音量曲线与最大声压级未校准；机械拔插的长时回归仍可继续 |
| 耳机麦克风 | **拾音通路已通过** | `AIN1 -> PGA_L -> ADC_L`；`MIC_BIAS_1`、DCC 上电；仅在耳麦插入时由路由服务通过 `pw-loopback` 动态创建独立 `HiFi__Headset__source`，拔出后销毁；8 秒录音出现明显人声谐波与共振峰，峰值 -26.7 dBFS | 语音清晰度、底噪和 CTIA/OMTP 接线方向仍待主观复核；灵敏度低于主麦 |

---

## 无线连接与蓝牙

| 部件 / 功能 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| Wi-Fi 连网与通信 | 已实测 | STA 模式 (`wlan0`) 成功连入无线 AP，DHCP 地址（本会话 `192.0.2.159`，随 DHCP 变化）；生效出厂 MAC `02:00:00:00:00:01`；外网 DNS 解析、ping 与 pacman 软件源拉取验证畅通 | AP 模式与 P2P 实际建连待后续深入验收 |
| Wi-Fi 双频扫描 | 已实测 | 冷启动自动上电，wlan0 扫描获得 2.4/5 GHz 真实 AP，原厂 `txpowerctrl.cfg` 配合正常 | — |
| Wi-Fi 用户态开关持久化 | 已修复并实测 | 冷启动曾因 `/var/lib/systemd/rfkill/wlan=1` 与 `NetworkManager.state: WirelessEnabled=false` 被持久化关闭；已纠正为 `0` / `true`，Kernel #283 冷启动后 `rfkill` 无 soft/hard block，NetworkManager 自动连接 `TEST-AP-5` | 若用户态再次反复切开关，先查 journal 中 UID 1000 的 `wireless-enabled` 事件 |
| Wi-Fi 系统休眠恢复 | 部分实测 | CONN genpd 已加 `MTK_SCPD_ACTIVE_WAKEUP` + `device_init_wakeup()`。解绑 UDC 后 `freeze` 成功，resume 后 WLAN 地址不变并可 ping 网关；`mem` 仍会被 `Wakeup pending` 早醒或在关闭 CONNSYS wakeup 后无法按时唤醒 | 需用 PM debug 镜像定位早醒 IRQ，并验证 deep 下 RTC 唤醒与 CONN 恢复 |
| 蓝牙出厂地址 / NVRAM | 已实测 | 打通从 `proinfo` 物理分区读取出厂唯一硬件 BD_ADDR `02:00:00:00:00:02`，不再依赖固件默认占位地址 | — |
| 蓝牙基础初始化 | 已实测 | PDA patch 目标 `0x0001c000`；RF 校准、FUNC_CTRL 成功，`hci0 UP RUNNING` | — |
| 蓝牙关闭 / 重开 | 已实测 | 连续 3 次 down/up 通过，随后扫描和版本查询正常，传输错误为 0 | 未覆盖 CONNSYS 真正断电或长时压力 |
| BLE被动扫描 | 已实测 | 扫描收到广播，输出 336 行，HCI/LMP 5.2 版本查询正常 | 未验证配对与音频传输 |
| 桌面蓝牙服务 | 已实测 | `bluetooth.service` 已启用并建立 D-Bus 激活链接，`AutoEnable=true`，`alarm` 已加入 `rfkill`；Plasma 设置蓝牙页面正常加载，控制器 `Powered: yes` 并扫描到真实设备 | — |
| 经典蓝牙配对 / A2DP | 已实测 | Test Headset (`02:00:00:00:00:06`) 配对、连接与 A2DP/AAC 播放通过；SBC/AAC/aptX/LDAC/Opus 端点由 PipeWire/WirePlumber 注册 | LDAC/aptX/Opus 未逐一主观验收 |
| HFP / 耳麦 | 部分实测 | `rfcomm.ko` 与 `uinput.ko` 热加载后，`headset-head-unit-cvsd` profile、eSCO 链路和主机侧 48-byte SCO TX 均建立；AVRCP 生成 `Test Headset (AVRCP)`（`event5`）；用户佩戴后以 mSBC 复测 `1436` 个主机 TX、`0` 个控制器 RX，`parec` 仍全零（CVSD 静音回放未拉起 SCO） | Linux 端耳机麦克风方向未通；不排除 HFP 通话状态或 MTK SCO/PCM 路由缺失，暂列低优先级 |

---

## 传感器

| 部件 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| LSM6DSM 加速度计 / 陀螺仪 | 已实测 | AP SPI2 mode 3，CS0，1 MHz；`WHO_AM_I=0x6a`；IIO `lsm6dsm_accel` / `lsm6dsm_gyro`；GPIO3/EINT3；104 Hz FIFO 中断计数 104/秒；`mount-matrix=0,1,0;1,0,0;0,0,-1`；竖屏 `normal`、左右横屏正确、平放 `face-up` | `vdd`/`vddio` 已绑到 `VIO18`，需在去 `regulator_ignore_unused` 镜像上回归 |
| MMC5603 磁力计 | 部分实测 | AP i2c1 `0x30`；当前镜像驱动已加载（`iio:device6`）并可读，`iio-sensor-proxy` active；20 位 offset-binary + SET/RESET；硬磁圆心拟合 `(-21079.5,+118.2)` LSB，最终矩阵 `0,-1,0;1,0,0;0,0,1` 已写入驱动/DT | Z 硬磁与软铁未校准；系统 Compass 注册待复核 |
| 相机传感器 ×4 | 已实测：四摄 ISP5 P1 IMGO/RRZO、P2 YV12/NV12、libcamera 预览及 still、四摄自适应 AE 和三颗彩色镜头 AWB、主摄 AFO 对比度 AF 和点按选区；Plasma Camera 四摄硬件预览约 30 fps、UI 切换和 NV12 直传硬件 JPEG 保存 | OV16A10 i2c2@0x36、IMX355 i2c4@0x1a、GC02M1B i2c8@0x37、GC02K0 i2c4@0x37。RRZO 输入 FG_BAYER10 15bpp，经 DMA-BUF 到 DIP；前摄和主摄均为 1600×1200、两辅摄 1280×960。静帧使用 IMGO RAW10 和 P2 硬件亮度 LSC，主摄 4608×3456、前摄 3264×2448、两辅摄 1600×1200。AAO/AFO 已有独立统计节点 | 独立 3A IPA、镜头标定、逐通道色彩阴影校正、录像未完成；长稳、手持运动画质与冷启动未验收 |

---

## SCP 协处理器

| 项目 | 状态 | 已确认 | 限制 / 待办 |
|---|---|---|---|
| AP/SCP IMU 所有权与启动延迟 | 已实测（显式策略） | 原版两次 RBREADY 等待 108071/108108 ms；私有配置跳过 SCP IMU 探测后 19/21/17 ms，HS2/READY/AT/MM/SIM/NR 与 AP IMU 均正常 | 必须显式 `--ap-owned-imu`，不交接 SPI2 引脚；新opt-in镜像开机自动基带已实测通过，见[延迟记录](docs/pecm30-scp-latency-20261209.md) |
| SCP 固件启动与共享 GPR | 新 15 文件包完整入口已实测 | loader `0x97b00000/0x4000`、firmware `0x97b04000/0xb6600`、A_dram `0x97d00000/0x13cd` 保持；GPR1/GPR2 实际是共享保留区 `0x8f000000/0x300000`，不是堆；MPU8 读回 `0x9f000000..0x9f300000` | 撤回旧表中 GPR 必须指向 97d00000 的误解；原 13/14 文件包及失败记录保留，不把旧配方当最新入口，见[服务整合](docs/pecm30-scp-services-20261209.md) |
| SCP logger 与 legacy 初始化通知 | IRQ 接收及新日志已实测 | 释放 SCP 前挂 logger IRQ，INIT/ENABLE 读回通过，产出 8110 字节；sensor-event 真实收到精确 INIT_DONE 原包，五邮箱 TX/RX 全空、错误 0 | 仅通知接收，不是完整 sensorhub；日志 enable bit 会随空闲回落，不冒称全天连续日志；reset 前先卸载两个 IRQ 接收者 |
| SCP 空闲睡眠/唤醒 | 已实测（子系统） | sleep_debug=4 → A1 ACK a0、awake 中固件/MPU 保留 → A2 ACK a0 → 再次 4，MM/SIM/NR 与 AP IMU 正常 | 不是 AP 整机 suspend 或完整 SCP DVFS；睡眠时 SRAM 可读为 0，快照必须注明 awake 状态 |
| CCCI 握手与共享环 | AP↔MD通路可用；stock协商修正已实机通过 | 新dff7b216 boot自动HS2/AT/MM/NR和LTE往返通过；feature14真实NOT_SUPPORT/data_len0，runtime856→848，仅去掉不支持的8字节payload，不再强发SCP SHM_INIT/MD_STATE；两次有效SCP新日志6468字节无length(0)/ret(-258) | 不是可选SCP↔MD后端已实现，旧强制路径写入不可见物理根因仍未证；按本机原厂禁用该未协商路径，不假填ring元数据。维护源码与默认打包已固化，见[实机验收](docs/pecm30-radio-stock-profile-validation-20261210.md) |
| CHRE/nanohub | 未完成完整主机协议 | 共享保留区 `0x8f000000+0x300000` 及实际 MPU 已实测，legacy INIT_DONE 有严格专用接收者 | 不发布 FIFO、不 SET_CONFIG、不把传感器所有权交给 SCP；IMU 仍由 AP 直驱 |

见 [SCP 启动与 CCCI 握手](docs/pecm30-scp-bringup-20261205.md)。IMU 仍由 AP SPI2 直驱，不依赖 SCP。

---

## 手机功能状态（2026-12-21 复核）

**已实测可用**：显示与 Plasma Mobile 桌面、基本触摸、扬声器/听筒/主麦/耳机与耳机麦、Wi-Fi STA、蓝牙 A2DP、
加速度计/陀螺仪、充电/电量计/SOC、振动、闪光灯、四摄（IMX355/OV16A10/GC02M1B/GC02K0）ISP5 P1→P2 硬件 YV12、libcamera 预览/拍照帧及 Plasma Camera 四摄切换及 UI 拍照保存、5G NR/LTE 驻网、IMS 注册与开机自动注册、
LTE/NR IMS 短信双向、VoLTE/VoNR 通话、`gnome-calls` 通话 App（来电号码、接听、去电状态、挂断释放）、
USB ACM/ECM 与 OTG host 路径。细节见上方时间条目和 `docs/`。

**状态口径**：`未完成` = 尚无可用实现或功能不可用；`未验证 / 未验收` = 已有驱动或实现，但缺少足够实测证据。
“有上游驱动”不等于可用。

### 未完成（尚无可用实现 / 功能不可用）

| 功能               | 当前状态                                                         |
| ---------------- | ------------------------------------------------------------ |
| GNSS 定位          | 未完成                                                          |
| 相机高级能力 | 手动焦距标定、闪光灯联动、Plasma Camera 硬件录像、录音与音画同步、逐通道色彩阴影校正、完整 3A（AAO/AFO→IPA）、RRZO 画质标定、GC02 色彩标定未完成 |
| 硬件视频编解码 / VPU    | 主摄 1080p30 无声 MP4、受限 H.264 IDR/P 硬编硬解和 JPEG 并发已实测。视觉 VPU 两核分别通过 `0231` 加载和 `0552` 新采集前后摄三帧回读，结果跨核一致；另逐核验证三槽同步与异步队列、主摄与前摄各 18 帧分两批处理和异图预装，与本核分批结果逐字节一致。未验证：持续流、双核并行、实景画质。未完成：`0211` 修复、通用 VPU 驱动、相机实时接入、Plasma 硬件录像及通用解码。 |
| 指纹               | 未完成，SPI 节点不代表识别功能可用                                          |
| 普通蜂窝数据上网         | 未形成可验收通路：bearer 空、默认路由仅 WLAN、未启用普通蜂窝承载；data-owner 协同等未完成     |
| 通话扩展能力           | 多方通话/会议、呼叫等待、呼叫转移、紧急呼叫、视频通话/SRVCC 未实现                        |
| 蓝牙 HFP / 耳麦      | Linux 端耳机麦克风方向未通（低优先级）；A2DP 已通过                              |
| CPU 调频 / 深度 idle | 当前无 cpufreq policies、cpuidle driver=none；历史 MCUPM/GPU 频率解锁保留 |
| 自动睡眠             | 四个 sleep target 仍 masked（手动 pm_test/s2idle/deep 部分通过）        |

### 未验证 / 未验收（已有驱动或实现，缺充分实测）

| 功能 | 当前状态 |
|---|---|
| 通话保持/恢复 | 插件已实现 131/132 状态机，未实机测 |
| 通话稳定性 | 连续多通、通话中 LTE↔NR 切换、弱网掉话未测 |
| 相机长稳 / 实景画质 | 硬件路径未验收：真人手指点按定位、远近景跟焦、四摄长时间反复启停/切换、断电冷启动、亮暗场色彩/噪声/接缝、运动重影、旋转与自拍镜像。四摄 UI 切换与 JPEG 保存已通过短测 |
| 触摸屏细节 | 基本操作可用；真实十指、供电周期、系统休眠与长时稳定性未验证 |
| 磁力计 / 光感距离 | 驱动已加载可读；MMC5603 Z 硬磁/软铁未校准、系统 Compass 注册待复核；STK33502 精度未校准 |
| 蜂窝稳定性 | 自然失网/弱覆盖/移动性、完整 SA/NSA、长待机功耗未验收；Stop 后同启动重注册受 PIT 限制需复位 |
| Wi-Fi AP / P2P | 未深入验收；Wi-Fi 系统休眠恢复仍需定位早醒 IRQ |
| 整机睡眠细节 | 物理电源键唤醒、拔线功耗、多小时睡眠未测 |
| 电源 / 充电细节 | NTC 温控、JEITA 与安全定时器；完整充放电与高低温循环未验证 |
| 蓝牙细节 | LDAC/aptX/Opus 未逐一主观验收；CONNSYS 真断电与长时压力未覆盖 |
| 基础外设 | 外部 UART 收发、硬件 RNG 质量、PWM 波形、GPIO 全脚、其他 I²C/SPI 控制器未逐一验收 |

---

## 当前需要关注的问题

1. **日常连接与测试安全**：
   - 日常调试优先 WLAN SSH（`alarm@<DHCP IP>`，本会话 `192.0.2.159`）；USB ACM/ECM 作兜底。
   - 只使用 `fastboot boot` 临时启动；**严禁刷写 `boot` / `recovery`**，**绝对禁止修改 `boot0` / `boot1`**，
     物理备份分区 `/dev/sdc44` (`mcupm_2`) 保持原厂状态。
   - **不要主动写 `usb_role` 强制切换 USB 角色**；OTG host 测试需要断开主机连接，优先用 WLAN SSH 远程操作。
2. **NV / 基带只读**：五块原始 NV 保持只读，不得回写或合并 COW；不要在活动 IMS/ModemManager 会话中强改。
3. **SIM 与流量约束**：当前 SIM 仅 30 MB 流量，普通蜂窝数据默认关闭；避免额外外发/大流量测试。
4. **睡眠与电源**：自动睡眠 target 仍 masked；`clk_ignore_unused` 仍保留；当前无 CPU cpufreq policies / cpuidle；
   不要在无人值守时发起未经验证的全量 PM 测试。
5. **IMS 与通话**：开机自动注册已通过（含死亡启动语音意向回收）；`Stop` 后同一启动不能再注册
   （PIT 一次性初始化，需硬复位）。通话音频走 MM speech 后端；`callaudiod`/`libcallaudio` 的
   `no voice profile` / `SelectMode unsuccessful` 告警无害，不建议改配置。
6. **Pacman / Landlock**：`/etc/pacman.conf` 必须保持注释 `DownloadUser = alpm`，否则无 Landlock 内核上 pacman 失败。
7. **KWin Wayland 虚拟键盘**：`plasma-keyboard` 依赖 KWin 的 input-panel 协议（`VirtualKeyboardMode=1`），不可脱离 KWin 独立启动。
8. **遗留构建/调试文件**：设备 `/home/alarm/build-calls/`、`calls-51.1.tar.xz`、`calls-run.log` 等为构建/调试残留，可清理；
   长期证据放主机 `artifacts/`、`docs/`、`out/`。
9. **历史排查记录**：下方时间条目中较早的 USB/ACM 失联、rootfs 重建、IMU 电源等描述属历史阶段；
   当前结论以顶部 2026-12-19 条目与专项文档为准。

---

## 镜像与关键文档链接

- [2026-12-14 通话 App（gnome-calls）与缺陷修复](docs/pecm30-calls-app-20261214.md)
- [2026-12-14 IMS 语音通话实测](docs/pecm30-ims-calltest-20261214.md)
- [2026-12-14 IMS 短信实测（LTE/NR）](docs/pecm30-ims-sms-live-20261214.md)
- [2026-12-14 开机自愈与自动注册](docs/pecm30-ims-boot-selfheal-autoregister-20261214.md)
- [2026-12-14 LTE/VoLTE 原生注册](docs/pecm30-ims-lte-native-20261214.md)
- [2026-12-14 NR 注册修复与实测](docs/pecm30-ims-nr-20261214.md)
- [2026-11-21 核心性能解锁、无线连网与外设全面回归实测报告](docs/pecm30-cpu-gpu-wifi-peripherals-20261121.md)
- [Plasma Mobile 桌面实测与花屏修复记录](docs/pecm30-rootfs-plasma-mobile.md)
- [Wi-Fi 驱动移植记录](docs/pecm30-wifi-driver-port-20261120.md)
- [2026-11-23 音频子系统闭环验收记录](docs/pecm30-audio-subsystem-fix-20261122.md)
- [2026-12-05 SCP 固件启动与 CCCI 握手](docs/pecm30-scp-bringup-20261205.md)
- [2026-11-26 USB2 OTG Host 路径排查记录](docs/pecm30-usb-otg-host-20261126.md)
- [2026-11-26 整机 suspend/resume、面板供电与 Wi-Fi 恢复](docs/pecm30-suspend-wifi-20261126.md)
- [2026-11-27 Wi-Fi rfkill 持久化与 ACM 调试通道修复](docs/pecm30-wifi-rfkill-persistence-20261127.md)
- [2026-11-27 供电补齐与系统睡眠实测](docs/pecm30-power-supply-suspend-20261127.md)
- [2026-11-23 MMC5603 磁力计校准与航向验证](docs/pecm30-mmc5603-magnetometer-20261123.md)
- [2026-11-22 USB-PD 9V/2A 与 GM3.0 电量计](docs/pecm30-charging-pd-9v2a-fuelgauge-20261122.md)
- [2026-11-22 充电与电池里程碑](docs/pecm30-charging-battery-milestone-20261122.md)
- [2026-11-21 桌面蓝牙服务修复](docs/pecm30-desktop-bluetooth-fix-20261121.md)
- [充电闭环改造](docs/pecm30-charging-bringup-20261118.md)
- [蓝牙实测报告](docs/pecm30-bluetooth-test-20261118.md)
- [MCUPM 硬件锁解锁里程碑说明](docs/pecm30-mcupm-dvfs-hardware-unlock-milestone.md)
