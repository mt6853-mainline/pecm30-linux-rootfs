# PECM30：四摄 ISP5、DIP 和 libcamera 0.7.2

## 适用范围

内核使用 `mt6853-mainline/linux` 的 `pecm30-v7.3` 分支，包含 `7e3ea9616b4c` 及其前置提交。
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
按 0001（传感器、RAW 格式及软件路径）、0002（DIP 与单色输入）、0003（测光）顺序应用。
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

## 画质修复与实测（2026-12-22）

- 前后摄在 P1 的 RRZO 原始帧中已有类似底片的局部反差和分块；不是 Plasma 独有的问题。没有逐帧标定表时关闭 CTL_EN bit 8（LTM），改由 P2 使用独立的 GGM3 输出曲线。1024 级灰阶从 0 到 255，无逆序。
- OV16A10 的 P1 像素相位此前按 RGGB 配置，调红增益却作用于蓝。现在按 BGGR 选择相位。单独加倍红色或蓝色后，只有对应位置的样本接近加倍。GC02M1B 保持 U、V 恒为 128。
- 预览根据绿色通道均值和高亮分位数控制曝光，限制增益和长曝光，按当前约 30 fps 模式对齐 50 Hz 照明下的 10 ms 周期。彩色镜头以低饱和度样本估算白平衡，限制单步增益。单色镜头只有 AE。只请求 RAW 时不启动这条测光路径。
- 四摄分别完成 180 帧预览、4 帧 still；无超过 50 ms 的预览时间戳间隔，RRZO 无跳帧或缺缓冲。主摄 225 帧内分别人为改变曝光至欠曝和过曝，均恢复。Plasma Camera 前摄打开硬件链路，交付 103 帧；退出后 ISP/ISP2 均关闭。

**未完成**：AAO/AFO 到 IPA 的完整 3A、连续自动对焦、镜头/色卡标定、全尺寸 IMGO 到 P2 和录像。当前测光不是标定好的相机算法。V4L2 compliance 仍有一项 S_FMT 色彩空间差异（RAW 输入与全范围 YUV 输出）。

**未验证**：冷启动、长期切换和休眠恢复、不同光源下的肤色和噪声、新硬件链路上四摄的 Plasma UI 快门与 JPEG 保存。此前四摄 UI 拍照结果属于软件 ISP。没有测试闪光灯。
