# PECM30：四摄 ISP5、DIP 和 libcamera 0.7.2

## 适用范围

本文对应的相机内核改动已收录在 `mt6853-mainline/linux` 的 `pecm30-v7.3` 分支，请使用包含 `1af1a79b8c6a` 的版本。
下文 #309 的对焦实测使用旧 DTB 和更新后的模块；新版 `lens-focus` DTB 仅通过编译，尚未冷启动验证。
需要带 DIP 节点的 PECM30 DTB、匹配内核的模块和补丁版 libcamera。
这里不是把 Android 的相机 HAL 放进 rootfs。请勿混用不同内核构建的模块。

四颗传感器各自经 SENINF、ISP5 P1 RRZO、DMA-BUF、DIP P2 到 libcamera。
硬件负责去马赛克、色调曲线、颜色转换、裁剪、色度抽样及 YV12 写回。
CPU 每五帧在已出队的 RRZO 上稀疏取样，决定曝光和白平衡，不生成图像。
一次使用一个镜头，不支持四路并发。

| 传感器 | RRZO 格式 | YV12 尺寸 | 行距（输入/输出 Y） | 实测预览 fps |
| --- | --- | --- | --- | ---: |
| IMX355 前置 | pRMT | 2128×1200 | 4000 / 2128 | 30.02 |
| OV16A10 后置主摄 | pBMT | 1600×1200 | 3008 / 1600 | 30.01 |
| GC02K0 后置彩色 | pBMT | 1280×960 | 2400 / 1280 | 30.45 |
| GC02M1B 后置单色 | mBMT | 1280×960 | 2400 / 1280 | 30.22 |

## 构建

在本仓库顶层设置补丁路径。在空目录解包原版 libcamera 0.7.2，不能在已含 FG_BAYER10 的树上重复应用。
测试基线压缩包 SHA-256：`edc431e93c5a4030480a0784300486507662fa0bce910e203a5643861828528f`。
按 0001（传感器、RAW 格式及软件路径）、0002（DIP 与单色输入）、0003（测光）、0004（主摄对焦）顺序应用。
需要 Meson、Ninja、C++ 工具链、libcamera 的构建依赖及 Python 的 jinja2、yaml、ply。

```sh
set -eu
camera="$PWD/tools/camera"
cd /path/to/libcamera-0.7.2
for change in "$camera"/libcamera-0.7.2/*.patch; do
    patch --batch --fuzz=0 -p1 < "$change"
done
meson setup build --prefix=/usr --sysconfdir=/etc --libdir=lib \
    -Dpipelines=simple -Dipas=simple -Dcam=enabled -Dqcam=disabled \
    -Dgstreamer=disabled -Dlc-compliance=disabled -Dpycamera=disabled \
    -Ddocumentation=disabled -Dtest=false -Dwerror=false -Dbuildtype=release
ninja -C build -j4
DESTDIR="$PWD/stage" ninja -C build install
```

内核使用 `CONFIG_VIDEO_MTK_ISP5=m`，它同时构建 `mtk-isp5` 和 `mtk-dip`、选择 V4L2 M2M。
主摄对焦另需内核包含下文的镜头绑定和恢复时序修改，以及 `CONFIG_VIDEO_DW9719=m`。测试配置未启用 `CONFIG_VIDEO_MTK_CAMSV`，不要让 CAMSV 抢先注册镜头。
确认 IMGSYS 时钟、四颗传感器和 ISP 已启用。在目标 rootfs 备份旧库、IPA、工具及模块，再按发行版打包方式安装 stage 中同一构建的文件。
不要只用新库替换不同版本的系统包。以下配置为可选项，不自动写入旧版 rootfs。

```sh
sudo install -Dm644 "$camera/mtk-dip.conf" /etc/modprobe.d/mtk-dip.conf
sudo modprobe mtk-dip
cat /sys/module/mtk_isp5/parameters/rrzo_primary
cam -l
```

`rrzo_primary` 应为 1。配置仅在加载时生效；若旧模块已加载，先退出相机应用，再重载相机模块。
内核没有 DIP 支持时不要启用此配置。按 `cam -l` 列表选择序号，设备节点编号和摄像头编号都可能变化。

```sh
LIBCAMERA_LOG_LEVELS='*:WARN,SimplePipeline:DEBUG,Converter:DEBUG' \
    cam -c 1 -s role=viewfinder -C180
cam -c 1 -s role=still -C4
```

查看日志中 `pRMT`、`pBMT` 或 `mBMT` 到 `YV12` 的协商，确认 RRZO 和 DIP 都已打开。
回退时移走该 modprobe 配置，退出占用设备的程序，卸载 DIP 和 ISP5，以 `rrzo_primary=0` 加载 ISP5，必要时恢复备份的软件包。不要强制卸载正在使用的模块。

## OV16A10 主摄自动对焦（2026-12-22，#309）

主摄处理流使用 ISP5 AFO 对比度统计和 DW9718TAF 马达，图像仍由 RRZO → DIP → YV12 生成。libcamera simple pipeline 做搜索，不是独立 IPA。仅在 OV16A10 关联到 dw9719 镜头且有 `mtk-isp5-afo` 时公布 AF 控件；前摄及两颗辅摄没有 AF 控件，不启动统计队列。不要按编号打开镜头，反向加载模块时测试机镜头节点从 subdev0 变为 subdev4。

- **内核**：新版设备树将 `lens-focus` 放到 OV16A10，由 V4L2 建立 ancillary link；ISP5 的 notifier 完成时补注册镜头节点。当前运行的旧 DTB 只有 CAMSV3 的 `lens` 属性，ISP5 沿 OV16A10 的旧端点解析，在 complete 时补链。旧 DTB 下 V4L2 核心可能先提示 `not a sub-device notifier`，需以主摄枚举出 AF 控件为准。实测配置为 ISP5 独占传感器，不同时加载 CAMSV。
- **马达恢复**：旧版从 runtime suspend 恢复时少写最后一个 DAC 步进。相同目标值可能被控制缓存跳过，实测四次独立开流依次锁到 272、304、272、304。只补最后一步仍会跑焦；DW9718S 路径上电后等 2 ms，末步前留 9 ms（SAC 周期 8.8 ms），四次从 suspended 重开均复测到 304，未再出现首写 -6。304 只是测试场景的峰值和初始搜索点，不是固定焦点。
- **统计与时序**：本版 `AFO1` 为 49×65，行距 4704 B，共 305760 B；第 65 行也有有效值。每行前 49 块各 48 B，累计第 2 个 32 位字，中心 25×33 加权 4 倍。保持 `afo_relay=1`。预热 15 帧，搜索时暂缓更新 AE/AWB；换位后丢弃时间戳早于 75 ms 的统计，平均两帧，按 48/16 DAC 粗细搜索，范围 160–544。峰谷差不足或回到峰值复测失败时回退，不报告合焦。
- **控制**：默认 `AfModeContinuous`，支持立即暂停、延迟暂停和恢复；冷却 60 个统计帧后，连续 12 帧显著失焦或失败后纹理恢复才重扫。也可设 `AfModeAuto`，以 `AfTrigger` 发起或取消单次扫描。逐请求报告 `AfState`、`AfPauseState`、`FocusFoM`。仅请求几帧 still 不保证等到合焦；拍摄前先预览并等 `AfState=2`。

**已实测**

| 项目 | 结果 |
|---|---|
| 系统安装版主摄 | 240 帧，30.01 fps，最大时间戳间隔 33.322 ms，序号 36 从扫描变为合焦，余下 204 帧维持；RRZO/AFO 均无 skip、starve |
| 单次、取消、暂停 | 第 18 帧触发，24 取消，32 再触发，57 合焦；第 92 帧转连续，96 立即暂停，108 恢复，112 延迟暂停，129 合焦并暂停，170 恢复 |
| 人为失焦 | 锁定后经 V4L2 将马达从 304 移至 368，连续 AF 自行重新搜索回 304。直接测量 Y 平面中心区域的平均平方梯度，移焦前 / 失焦 / 恢复为 246.7 / 104.3 / 246.7，平均亮度 120.2 / 118.9 / 120.1。此轮通过管道读取 YUV，不用于帧率评价 |
| 欠曝恢复 | 临时关闭 AE，曝光 8 行、增益 256，统计为 0，第 24 帧报告失败且停止搜索。第 75 帧恢复 AE/AWB，109 重新扫描，133 合焦；测试后恢复原曝光和增益 |
| Plasma Camera | 候选库两轮 8/8，系统安装后再测一轮 4/4，四摄 JPEG 可解码且含 EXIF 时间；安装版主摄快门点击至保存 237 ms，本轮在快门之前已锁焦。退出应用后镜头 suspended，五个相机电源域关闭 |

**未完成**：点按指定区域对焦、手动屈光度与全行程标定、拍照时自动等待合焦、独立 IPA 集成。

**未验证**：新版 DTB 冷启动、真实近远景切换、弱光及移动主体跟焦、长时间运行和系统睡眠恢复。上述人为失焦不等于移动主体测试。全程未用闪光灯。

在带有纹理的静止场景中退出其他相机应用，检查主摄控件和状态变化。下列命令不保存图像：

```sh
rear=/base/soc/i2c@11d21000/ov16a10@36
cam -c "$rear" --list-controls
cam -c "$rear" -s role=viewfinder --metadata -C240
cam -c "$rear" -s role=viewfinder --metadata -C190 \
    --script "$camera/libcamera-0.7.2/af-trigger.yaml"
```

## Plasma Camera 快门与切镜（2026-12-22，#309）

在同一个应用进程里，经 Qt Test 向应用窗口内实际的快门和切换按钮发送点击，依次 IMX355 → GC02M1B → GC02K0 → OV16A10 → IMX355。旧版、新版各循环三次，均使用相同的内核、libcamera、分辨率和独立测试相册。不存在后台并发开四摄或注入到其他应用的触摸事件。全程不用闪光灯。

旧版在采集线程中把五张预览帧分别转成 RGB，再在界面线程平均、旋转、写 JPEG 和 EXIF。新版保留 Qt 自有的五个帧引用，摄像头 DMA 缓冲不必等磁盘写入。后台按各平面实际行距求均值；全范围 BT.601 YUV420P 无旋转/镜像时直接交给 libjpeg-turbo，其他情况走 Qt 转换。JPEG 仍是软件编码，质量 85。提交 JPEG 成功后才写时间 EXIF 并通知界面；缩略图异步限尺寸加载。五帧平均没有运动补偿，手持运动仍可能有重影。

OV16A10 的 `VIDIOC_SUBDEV_G_SELECTION` 过去返回 ENOTTY，libcamera 误以为像素阵列就是当前输出大小。按本机 OPPO 驱动 `imgsensor_winsize_info` 的 preview / slim_video 定义报告：原生及边界 4656×3496、有效区 (24,20)/4608×3456、当前裁剪 (24,252)/4608×2992。四项只读查询、libcamera 属性和 120 帧主摄采集通过。没有改传感器寄存器或解锁全尺寸拍照；前后摄安装方向、位置和控制延迟元数据仍待完善。

| 镜头 | 点击至保存中位数（旧 → 新，ms） | 拍照期间最长预览间隔（旧 → 新，ms） |
| --- | ---: | ---: |
| IMX355 | 971 → 269 | 593 → 58 |
| OV16A10 | 793 → 292 | 446 → 41 |
| GC02K0 | 627 → 250 | 322 → 41 |
| GC02M1B | 472 → 237 | 284 → 42 |

保存时间从向快门发出点击到 `imageSaved` 信号，包含收集五帧的时间，不等于曝光延迟。预览间隔取点击至保存信号后 750 ms 内 `QVideoSink` 相邻有效帧的最大值，并非面板刷新。两版均 12/12 张 JPEG 全图解码、尺寸和 EXIF 拍摄时间检查通过，GC02M1B 各张 R=G=B；各有 13 次 RRZO 停流，均 `skip=0 starve=0`。此对照发生在下述供电修改之前。

已安装版 `/usr/bin/plasma-camera` SHA-256 为 `0b8322d54021ef2a97a51e1133593c4fe4fd431e401aae0d30c5c65f3f09ecdd`。同机退出相机后可从 `~/backup/pecm30-camera-still-20261222/` 恢复旧应用及 `previous-src.tar.gz`。仅限同一 #309 内核的模块备份也在该目录。

## 相机电源域与重开（#309）

- **DIP**：读取 `clk_summary` 会临时唤醒时钟提供者，即使没有 DIP 采集。这条路径原先不会执行 DIP 的运行时挂起回调，ISP 总线保护握手缺少 LARB9，读一次后 ISP 域关电拒绝计数 21 → 27，域仍为 on。之前也观察到下一次采集的首块 CQ 超时、RRZO `starve=21`；只看 cam 返回帧数会漏掉这类故障。现在通过 ISP 域 `GENPD_NOTIFY_PRE_OFF` 才打开 LARB9 供交接，注册后让独立的域引用完成一次收放，回收先前挂起的状态。相同读取后拒绝数保持 27，主摄重开 60/60 帧，约 30 fps。
- **P1**：原先 12 次停流有 3 次在 500 ms 后 CAM 仍为 on，此时子设备已挂起，拒绝数没有增加。结合设备链接的异步释放路径判断，时钟提供者和虚拟电源域设备同时挂起是可能原因。现在由 P1 运行时回调按 CAM → RAW 取引用，RAW → CAM 同步释放，再交还时钟提供者的运行时引用。不把握手失败当作成功，也不让电源常开。
- 装载两个修正后，分两批，各先读一次时钟汇总、再逐颗启停三轮。24/24 次各 30 帧，共 720 帧，单次流内时间戳间隔均 ≤50 ms，RRZO 无跳帧或缺缓冲。每次停流约 500 ms 后 CAM、CAM_RAWA/B、ISP、ISP2 均为 off，ISP 拒绝计数未增长。安装后卸载、用 `modprobe mtk_dip` 重载，再读时钟汇总并从 Plasma Camera 切一轮。四张 JPEG/EXIF 均通过，点击至保存 190–327 ms，五次停流 RRZO 均无跳帧或缺缓冲，最终上述五域均关闭。
- 不改 USB 角色，未重启或刷分区。此结论只覆盖本次 #309 运行时的短测，不包括冷启动、系统睡眠或整夜长稳。

这里的 OV16A10 和电源域修订需要内核中对应的 `ov16a10_get_selection`、`dip_isp_power_event` 及 `mtk_isp5_runtime_suspend`，不在最初的 `7e3ea9616b4c` 提交中。只应用本仓库的应用补丁不会更新内核。

## Plasma Camera 预览（2026-12-22，早于快门修订）

`cam` 的帧时间戳只反映采集，不代表 Plasma 显示新画面的速度。旧版在工作线程上从映射的 YV12 逐像素转 RGB32；前摄平均每帧 1283 ms，Qt 窗口只有 0.77 个新帧/秒，已完成的请求还会排队。改为把三个平面复制到 Qt 自有的 `QVideoFrame`，按 Y/U/V 排列，标明全范围 BT.601，交给 Qt VideoOutput 显示。线程池有空闲时并行复制亮度和色度，复制结束才归还相机缓冲。没有降分辨率、绑核或改 ISP。仍有一次内存复制，并非零拷贝。

| 镜头 | 计时版：窗口新帧/秒 | 安装版：Qt 渲染帧/秒 |
| --- | ---: | ---: |
| IMX355 | 29.59 | 30.00 |
| OV16A10 | 30.06 | 29.91 |
| GC02K0 | 29.86 | 30.55 |
| GC02M1B | 30.13 | 30.35 |

逐颗启动，不是并发。计时版从首帧后 1 秒起，按送往视频输出的序号关联 Qt Quick 的同步与 `frameSwapped`，相同序号只计一次。前摄 871 个新帧中有 11 次间隔超过 50 ms，偶发短顿仍存在。安装版不含计时代码，通过 `qt.scenegraph.time.renderloop=true` 记录 `syncAndRender: frame rendered`，去掉最初 2 秒；窗口重绘也会计数。这两列都不是面板扫描率或端到端延迟。四次停流 RRZO 均为 `skip=0 starve=0`，最后 ISP/ISP2 均关闭。未触发快门或闪光灯。

在干净的 Plasma Camera 26.12.0 源码根目录按顺序应用两个补丁，不要叠加此前的本机改版。实测原版源码包 SHA-256 为 `ad3b779f9bcd81a994326f313d5b8d6a9953f85ffa3edcfb8aa2d8884a147d82`。使用 Qt 6.12（含 Concurrent、Multimedia）、KF6、ECM、Exiv2、libcamera、libjpeg-turbo（pkg-config `libturbojpeg >= 3.0`）开发文件和 Ninja。0001 处理预览及帧传递；0002 包含相机重新激活修复、异步五帧降噪、JPEG 质量 85 和异步缩略图。

```sh
set -eu
for change in "$ROOTFS_REPO"/tools/camera/plasma-camera-26.12.0/*.patch; do
    patch -p1 --batch --fuzz=0 --no-backup-if-mismatch < "$change"
done
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_INSTALL_PREFIX=/usr
cmake --build build --target plasma-camera -j4
build/bin/plasma-camera
```

`ROOTFS_REPO` 指向本仓库的绝对路径。仅紧密排列、宽高为偶数的 sYCC YVU420/YUV420 使用该路径；其他输入沿用原转换方式。拍照和软件渲染需要时才生成 QImage。建议先在桌面会话运行构建产物，确认日志有 `Using planar viewfinder`，再按发行版方式打包安装。回退只需恢复原应用，系统升级覆盖本地版后需要重新应用补丁。

## 画质修复与实测（2026-12-22）

- 前后摄在 P1 的 RRZO 原始帧中已有类似底片的局部反差和分块；不是 Plasma 独有的问题。没有逐帧标定表时关闭 CTL_EN bit 8（LTM），改由 P2 使用独立的 GGM3 输出曲线。1024 级灰阶从 0 到 255，无逆序。
- OV16A10 的 P1 像素相位此前按 RGGB 配置，调红增益却作用于蓝。现在按 BGGR 选择相位。单独加倍红色或蓝色后，只有对应位置的样本接近加倍。GC02M1B 保持 U、V 恒为 128。
- 预览根据绿色通道均值和高亮分位数控制曝光，限制增益和长曝光，按当前约 30 fps 模式对齐 50 Hz 照明下的 10 ms 周期。彩色镜头以低饱和度样本估算白平衡，限制单步增益。单色镜头只有 AE。只请求 RAW 时不启动这条测光路径。
- 四摄分别完成 180 帧预览、4 帧 still；无超过 50 ms 的预览时间戳间隔，RRZO 无跳帧或缺缓冲。主摄 225 帧内分别人为改变曝光至欠曝和过曝，均恢复。Plasma Camera 前摄打开硬件链路，交付 103 帧；退出后 ISP/ISP2 均关闭。

**未完成**：AAO/AFO 到 IPA 的完整 3A、镜头/色卡标定、全尺寸 IMGO 到 P2 和录像。当前测光不是标定好的相机算法。V4L2 compliance 仍有一项 S_FMT 色彩空间差异（RAW 输入与全范围 YUV 输出）。

**未验证**：断电冷启动、长期切换和休眠恢复、不同光源下的肤色和噪声、实景手持运动、旋转/镜像。硬件路径上的四摄 UI 自动点击和 JPEG 保存短测已通过。没有测试闪光灯。
