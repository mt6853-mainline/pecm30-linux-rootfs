# PECM30 GPU 默认启用镜像（2026-11-03）

用户已手动启动本轮镜像，并确认修正后的 GPU 色带和棋盘格显示正常。
测试已结束，原生 DRM 控制台已恢复。用户要求后续默认保留正常控制台，
继续推进其他驱动；源码中的 GPU 自动启动现仅加载模块和进行离屏校验。

本轮启动的历史产物：`artifacts/boot-mainline-gpu.img`；对应独立构建目录：
`out/device-tests/20261103-gpu/ram-05-gpu-auto-scanout/`。
SHA-256：`73f672efaa68fa79aeba42d0405d1a51f5af861637361ee73fef4601429290e1`。
原 `artifacts/boot-mainline.img` 保留。

## 本轮历史镜像的预期行为

- 原生 MediaTek DRM，默认标称 60 Hz，最高仍只有标称 90 Hz。
- 等待原生显示初始化后自动加载 GPU 时钟、shmem、scheduler 和 Panfrost。
- Mesa 默认启用 AFBC，先执行此前真机通过的 64×64 shader 像素校验。
- 随后在 1080×2400 原生显示 DMA-BUF 上由 Panfrost 绘制三帧，逐像素校验
  7776000 个像素后，将同一缓冲交给原生 KMS 显示。
- 预期画面为规则的六条色带和青/紫棋盘格；保持 20 分钟后恢复原始控制台。
- 30 分钟停止喂硬件看门狗，随后自动返回 Android。仅用于 RAM 临时启动。

显示缓冲由 DRM DMA helper 分配连续内存后导出，Panfrost 通过 EGL DMA-BUF
导入并写入；测试程序没有 CPU mmap/填充显示缓冲。当前显示端尚无 IOMMU，
因此没有使用 GPU 分散页缓冲直接导入显示端的方式。
扫描输出采用 XRGB8888 的线性共享缓冲，AFBC 的压缩渲染另由开机 shader
检查覆盖；不宣称当前显示控制器已经支持 AFBC 扫描输出。

## 复现

新增 `scripts/pecm30-gpu-scanout.c`，由 `build-pecm30-mesa.py` 与 EGL/GLES
环境一并构建，并将源码及哈希存入 runtime manifest。
`scripts/pecm30-gpu-auto.sh` 保存日志至 `/run/pecm30-gpu-*.log`，
`package-pecm30-test.py --gpu-auto` 将自动启动逻辑合入独立 initramfs。

ARM64 `-Wall -Wextra -Werror` 构建、QEMU `--help` loader 检查、shell/Python
语法及 runtime 文件哈希检查通过。完整分辨率的 DMA-BUF 导入和实际扫描
输出已完成本节之后所述的真机修正复测。

准备启动的命令为：

```sh
fastboot -s PECM30TEST000001 boot artifacts/boot-mainline-gpu.img
```

显式结束目视测试并恢复控制台，可通过主线 USB 网络 shell 执行：

```sh
kill -TERM "$(cat /run/pecm30-gpu-scanout.pid)"
```

此前已经通过的 AFBC 修复硬件结果见
[AFBC 真机复测](pecm30-afbc-hardware-test-20261103.md)。

## 本轮实际结果与行跨度修正

原自动启动的 12 帧 64×64 离屏 shader 检查通过，共 49152 个像素；
显示程序在 EGL DMA-BUF 导入阶段失败，原因是原生 dumb buffer 的
4320 字节行跨度不满足 Mali-G57 线性图像的 64 字节对齐要求。

修正仅将存储宽度补齐到 1088 像素，取得 4352 字节行跨度；EGL 图像、
DRM FB 和面板显示模式仍为 1080×2400。修正后的 68384 字节程序只上传
到当前系统的 `/tmp`，SHA-256 为
`b12d023f56e5f9a582e09c9594a56e4a5a5195abe391fcfad4f7b38e6628c415`。

三帧全分辨率 GPU 绘制均通过逐像素校验，共 7776000 个像素。KMS 状态
确认 plane 使用 FB64、XRGB8888、线性 modifier 0 和 pitch 4352；GPU 进入
runtime suspended 后仍正常扫描显示。用户目视确认色带和棋盘格显示正常。
随后向显示程序发送 SIGTERM，程序返回 0，并恢复原 FB62 / fbcon 控制台。

证据保存在上述构建目录的 `manual-boot-observation/`，包括原失败日志、
修正后的像素校验和 KMS 状态、恢复控制台的状态；机器可读结果为
`validation-state.json`。

本轮仅补齐 GPU→线性 DMA-BUF→原生 DRM→面板的验证。AFBC 压缩渲染的
证据仍来自独立离屏测试，不将线性扫描输出说成 AFBC 扫描输出。

修正验证后用户要求不再打包显示测试镜像。`ram-06-gpu-auto-stride64` 是
此要求到达前已经生成的内部未启动产物，没有替换 `artifacts` 中的镜像。
后续源码默认保留控制台，显示测试程序保留为手动工具。
