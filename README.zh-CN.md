# PECM30 Linux 主线适配

本仓库是 PECM30（OPPO A72，MediaTek MT6853 / 天玑 720）主线 Linux 用户空间的
脱敏发布快照，包含 Arch Linux ARM / Plasma Mobile rootfs overlay、构建脚本、
硬件验证记录与历史排查文档。

English: [README.md](README.md)

## 相关仓库

- `mt6853-mainline/linux`：内核源码，分支 `pecm30-v7.3`
- `mt6853-mainline/initramfs`：BusyBox 早期启动 initramfs 与工具
- `mt6853-mainline/modemmanager-mt6853`：ModemManager PECM30 插件与语音助手

## 仓库结构

- [四摄硬件 ISP 构建与验证](docs/pecm30-camera-dip-20261222.md)：libcamera 0.7.2 补丁、ISP5/DIP 可选配置

- `rootfs/archlinuxarm/`：设备 overlay（systemd、NetworkManager、ALSA/UCM、
  WirePlumber、USB gadget、NVRAM helper）
- `scripts/`：构建、打包、诊断、验证与历史适配脚本
- `tools/`：辅助工具源码
- `docs/`：硬件适配报告、提取的文本/DTS 证据与测试记录
- `HARDWARE_STATUS.md`：当前硬件状态与已知限制
- `source-provenance.md`：来源与发布说明
- `config/dependencies.env`：环境变量与主机工具示例

## 构建 rootfs 与启动镜像

Arch Linux ARM 基础归档、同次构建的内核模块、提取的固件、触控固件与本机
Wi-Fi NVRAM 均不随仓库发布，需要用户自行准备。完整流程与验证边界见
`docs/pecm30-rootfs-plasma-mobile.md`。

```sh
FIRMWARE_DIR=/path/to/firmware \
TOUCH_FIRMWARE=/path/to/FW_NF_NT36672C_BOE.img \
NVRAM_WIFI=/path/to/nvdata/WIFI \
KERNEL_OUT="$PWD/linux/out/second" \
PROFILE=plasma-mobile ROOT_PARTLABEL=linux \
scripts/pecm30-rootfs-rootless.sh scripts/build-pecm30-rootfs.sh \
  out/pecm30-rootfs/staging \
  reference/rootfs/ArchLinuxARM-aarch64-latest.tar.gz \
  out/pecm30-rootfs-modules

scripts/pecm30-rootfs-rootless.sh scripts/package-pecm30-rootfs-image.sh \
  out/pecm30-rootfs/staging out/pecm30-rootfs/release

scripts/build-pecm30-rootfs-boot.py out/pecm30-rootfs/release/boot-rootfs-linux.img \
  --root-partlabel linux \
  --firmware-dir /path/to/firmware
```

`KERNEL_OUT`、`FIRMWARE_DIR`、`TOUCH_FIRMWARE`、`NVRAM_WIFI` 均可在构建时覆盖；
未提供的固件项会跳过并提示。`build-pecm30-rootfs-boot.py` 接受
`--firmware-dir` 或环境变量 `PECM30_FIRMWARE_DIR`；两者都未提供时只打包空的
`lib/firmware` 目录，仅适用于离线镜像测试。

## 固件与设备数据

本仓库不包含固件镜像、`.dtb`/`.dtbo`、内核模块、启动镜像、NVRAM/校准数据、
设备密钥或含身份信息的截图。历史记录中的序列号、手机号、IMSI/ICCID、MAC、
SSID 与本机路径已替换为 `PECM30TEST000001`、`13800000000`、`460000000000000`、
`192.0.2.x`、`02:00:00:00:00:xx` 等占位值。

## 状态与检查

当前硬件状态见 `HARDWARE_STATUS.md`。`scripts/` 中许多主机侧测试需要已构建的
内核、rootfs 或真实设备，缺少输入时会跳过或失败。CI 运行
`scripts/check-publication.py`，检查 Python/Shell 语法并禁止二进制、固件、
备份文件与本机路径进入仓库。

## 许可证

见 `LICENSE`。各源文件保留其原有 SPDX/许可证声明。
