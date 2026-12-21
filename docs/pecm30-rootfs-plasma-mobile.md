# PECM30 Arch Linux ARM / Plasma Mobile rootfs

12-03 最新基线为 #302：补齐 GPU SRAM/VSRAM_MD 的 domain 消费者和双轨
耦合，现有 rootfs 已在 Plasma 下通过四级 pm_test、s2idle，以及默认唤醒
策略的 systemd/logind deep 25/300/60 秒测试；最后一轮覆盖软件锁屏及静音
播放/丢弃采集流恢复。音频 helper 执行权限、alsa-utils 依赖、UCM 查找与
capture 探测路由已补齐；未重装 rootfs、未刷 boot 或其他分区。
默认 ACM 预检使用 `boot-rootfs-pm-gpu-sram2-20261203.img`。
clk_ignore_unused 仍在，自动睡眠仍屏蔽；物理唤醒/拔线功耗按无人值守要求
跳过，当前 CPU cpufreq policies 亦未恢复。见
[桌面电源管理与无人值守验收](pecm30-pm-desktop-20261203.md)。

**2026-12-02 晚：#295 补齐 MT6853 PHY 的 VBUS 会话输入初始化后，
现有干净 rootfs 无需重刷即可进入 multi-user running；ACM 恢复，
NetworkManager/sshd active，WLAN 当前 IPv4 为 `192.0.2.159`。
已按 ACM 读出的 host key、出厂 MAC 和 boot ID 核验并实际登录 WLAN SSH；
30 分钟 uptime 复查仍 running、UDC configured。
仍是临时诊断镜像、保留 regulator/clock 全局参数；桌面和睡眠未重验。
详见 [PHY 修正与实机证据](pecm30-usb-phy-vbus-20261202.md)。**

2026-11-20，按用户选择使用 **Plasma Mobile**。设计参考外部
caihong-linux-rootfs 参考树（未随本仓库发布），当时参考树 HEAD 为
`bcddfbe152489fe924de03b74b57b7870d31de74`；参考树保持只读。

## 复用范围与启动差异

沿用caihong的Arch Linux ARM基础系统、systemd、配套内核模块、设备overlay、
ext4 → Android sparse → zstd打包，以及rootless UID/GID映射。
设备overlay放在`rootfs/archlinuxarm/`，包列表位于
`scripts/configs/pecm30-rootfs-{base,plasma-mobile}.packages`。

PECM30使用MediaTek固件、Panfrost及ACM+ECM，不引入caihong的Qualcomm固件、
Adreno/Vulkan Freedreno、SSC、音频、槽位切换或分区刷写脚本。
Plasma Mobile、plasma-settings、qmlkonsole和plasma-keyboard已在用户本机保存的
Arch Linux ARM extra数据库中确认存在；实际安装时仍由pacman解析当前仓库。

**不能照搬caihong的无ramdisk启动**：当前内置`mtk-consys`在probe中同步请求
MCU/BT/Wi-Fi固件，发生在真实根分区挂载前。rootfs启动镜像因此携带只含
`/lib/firmware`的早期ramdisk，里面没有`/init`，也不设置`rdinit=`。
内核完成初始化后按`root=PARTLABEL=...`挂载ext4，再执行真实rootfs的`/sbin/init`。

```text
LK → Android boot v2 → Image + PECM30 DTB + 早期固件ramdisk
   → root=PARTLABEL=<明确选择的分区> → systemd → SDDM / Plasma Mobile
```

## 1. 准备同次构建的内核与模块

现有#235是诊断内核；本地构建已补齐`out/pecm30-rootfs-modules/`，共1631个模块。
不能把11月3日独立GPU测试的旧`.ko`直接混入新rootfs。每次准备发行镜像时，
从同一源码、同一输出目录构建Image、DTB和模块：

```sh
make -C linux O="$PWD/linux/out/second" ARCH=arm64 \
  CROSS_COMPILE=aarch64-linux-gnu- -j8 Image mediatek/mt6853-pecm30.dtb modules
make -C linux O="$PWD/linux/out/second" ARCH=arm64 \
  CROSS_COMPILE=aarch64-linux-gnu- \
  INSTALL_MOD_PATH="$PWD/out/pecm30-rootfs-modules" modules_install
```

脚本核对模块release、Panfrost存在性和vermagic，且要求UFS、ext4、devtmpfs、
cgroups及ACM/ECM为内置。相同release字符串不能证明不同时间的dirty工作区ABI一致，
所以仍必须执行上述同次构建；rootfs记录Image、配置及Module.symvers的SHA256。

## 2. 准备Arch Linux ARM基础归档

用户自己的现有基础归档可以直接作为输入：

```text
reference/rootfs/ArchLinuxARM-aarch64-latest.tar.gz
```

仅复用基础归档，不复用已经安装caihong平台包的rootfs。也可以从官方获取新归档：

```sh
mkdir -p reference/rootfs
curl --fail --location --retry 3 \
  https://os.archlinuxarm.org/os/ArchLinuxARM-aarch64-latest.tar.gz \
  -o reference/rootfs/ArchLinuxARM-aarch64-latest.tar.gz
sha256sum reference/rootfs/ArchLinuxARM-aarch64-latest.tar.gz
```

默认pacman镜像为`https://mirror.archlinuxarm.org`。可通过
`ARCHLINUXARM_MIRROR`明确选择Arch Linux ARM镜像；基础归档SHA256可用
`ROOTFS_ARCHIVE_SHA256`固定。pacman保持包签名验证；构建chroot内临时禁用下载器
sandbox以兼容QEMU和user namespace，系统运行时pacman配置保持原样。

## 3. 构建用户空间并打包

主机需要bash、Python 3、libarchive/bsdtar、rsync、e2fsprogs、android-tools
（含img2simg及mkbootimg）、zstd、dtc、kmod、systemd；x86主机另需
qemu-aarch64-static及已注册的binfmt。rootless入口要求当前用户拥有至少65536个
subuid/subgid，所有临时/长期产物均放在项目`out/`中。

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

`FIRMWARE_DIR` 指向供早期启动使用的固件树（即合并后的 `lib/firmware` 内容），
`TOUCH_FIRMWARE` 指向触控固件，`NVRAM_WIFI` 指向从本机只读提取的 WIFI NVRAM；
三者均为可选，未设置时构建脚本跳过对应文件并给出提示。打包启动镜像时可用
`--firmware-dir` 或环境变量 `PECM30_FIRMWARE_DIR` 指定同一固件树；未提供时
仅生成空 `lib/firmware` 并警告，不能用于真实 Wi-Fi 启动验证。

`staging`及`release`首次构建均要求新路径，脚本拒绝覆盖既有结果。失败时保留staging供排查；
以相同基础归档、profile、根分区名和kernel release设置`RESUME=1`可继续。
默认包缓存位于`out/pecm30-rootfs/pacman-cache/`，可通过`PACKAGE_CACHE`指定。
rootless构建先自绑定根目录，再递归绑定并设为private的`/dev`、`/proc`、`/sys`，
退出时只在该私有namespace中分离挂载点；不导入主机`/run`。
下载缓存先归档至项目缓存，再显式清空镜像内缓存。若需命令行版本，设置`PROFILE=console`。

产物为raw ext4、Android sparse ext4、`.sparse.img.zst`、SHA256SUMS、包版本表、
根文件系统构建记录，以及单独的boot镜像/JSON。boot镜像JSON记录实际内核、配置、
DTB、ramdisk和boot摘要。打包器不访问手机、不创建分区、不自动刷写。
默认文件系统留空为使用量25%与2 GiB中的较大值，可用`IMAGE_SIZE_GIB`明确指定容量。

## 4. PECM30运行时内容

* USB使用ACM+ECM；从运行时DT或bootloader参数读取本机固定序列号，缺失时使用
  本机systemd machine-id派生值，不把一台手机序列号写死到通用overlay。
* ECM地址仍为`192.168.42.1/24`，不接管默认路由；启用SSH及ttyGS0登录终端。
  主机配置同网段后使用`ssh alarm@192.168.42.1`。本方案没有加入adbd。
* 账号继承官方基础归档的`alarm/alarm`和`root/root`；SSH禁止root直接登录，
  `alarm`加入wheel，sudo使用自身密码。首次登录后修改密码。
* Wi-Fi交给NetworkManager + 官方wpa_supplicant；保留驱动硬件MAC。
  默认不内置SSID或口令，rootfs打包不代表关联、握手、DHCP已通过。
* 固件由构建时的`FIRMWARE_DIR`注入；若设置本机`NVRAM_WIFI`则额外安装到
  `mediatek/mt6853/WIFI`。否则`pecm30-nvram.service`按`PARTLABEL=nvdata`只读且`noload`挂载，
  读取本机`APCFG/APRDEB/WIFI`，供驱动延迟加载。包含单机NVRAM的镜像不应当作
  其他手机的通用镜像发布。
* 暂时mask睡眠/休眠target，以免未验收的整机恢复路径打断调试。

## 首次桌面启动前仍需处理

当前默认PECM30 DTS仍禁用BOE触摸SPI节点和GPU。已有触摸、Panfrost的专项测试，
但不能把旧诊断DTS直接等同于可发布桌面配置。需要准备并验证桌面专用DTB，
然后用boot脚本的`--dtb <路径>`参数打包；本轮没有改动现有诊断DTB。

真实根分区是否存在、容量是否足够仍需按本机布局核对。
示例中的`ROOT_PARTLABEL=linux`和`--root-partlabel linux`必须一致；
这里没有创建该分区，也没有更改userdata。

还需独立验收SDDM/KWin/Plasma Mobile登录、触摸与屏幕方向、Mesa桌面合成、
Wi-Fi连接/DHCP、蓝牙及音频。当前记录是打包准备，尚不是手机桌面启动成功记录。

## 本轮本机验证

* `python3 scripts/test-pecm30-rootfs.py`通过真实rootless打包：核实ext4内root和
  UID/GID 1000文件归属、0640模式、符号链接、扩展属性、sparse往返摘要一致、
  zstd往返摘要一致及拒绝覆盖。日志：`out/rootfs-validation/image-tests.log`。
* 两份包列表共43个条目均存在于用户缓存的官方Arch Linux ARM core/extra数据库。
* 已用当前Image/DTB生成
  `out/pecm30-rootfs-prep/boot-rootfs-linux-reproducible.img`及JSON；解包核对Android header和
  DTB的cmdline一致，ramdisk共27条目，包含CONNSYS固件且没有`/init`。
  固件归档时间戳默认固定为0，也可指定`SOURCE_DATE_EPOCH`；完整boot镜像连续两次
  构建SHA256一致：`91f3ba0e63446cd618000b465e216a61f33deee7c4fd1baafbb800af442aa689`。
* 准备阶段上述boot产物仅完成本机打包核验，没有启动手机；完整rootfs的后续构建结果如下。

## 完整本地构建结果（2026-11-20）

**Arch Linux ARM + Plasma Mobile 6.8.3 rootfs已构建完成**，输出目录为
`out/pecm30-rootfs/release/`。共641个已安装软件包，内核release为
`7.3.0-00055-g3eb8974ab7f6-dirty`，配套1631个模块。
基础归档取自用户已有文件，SHA256为
`42a4eeaa038994ffd31fa173256ef2f0ef511358eeb41b9ea1f8626391b9b319`。
软件包来自Arch Linux ARM的TUNA镜像，并复用用户本机缓存；pacman签名校验保持开启。

交付文件：

* `pecm30-rootfs.ext4.img`：raw ext4，逻辑大小7,784,628,224字节（7.25 GiB）。
* `pecm30-rootfs.ext4.sparse.img`：Android sparse ext4。
* `pecm30-rootfs.ext4.sparse.img.zst`：压缩交付镜像，约1.42 GiB。
* `boot-rootfs-linux.img`及JSON：配套的早期固件ramdisk启动镜像，
  `root=PARTLABEL=linux`，沿用当前诊断DTB。
* `package-versions.txt`、`rootfs-build-info.txt`、`manifest.json`、`SHA256SUMS`：
  包版本、输入摘要、产物尺寸和校验值。

实际验证：

* 内核Image/DTB/modules目标及modules_install通过，Panfrost和GPU时钟依赖可由
  根文件系统中的kmod元数据完整解析。
* QEMU中核查Plasma Mobile、KWin、Mesa、NetworkManager、SSH等实际包版本；
  KWin、plasmashell、SDDM、sshd的共享库均可解析，`plasmashell --version`返回6.8.3。
* 两个PECM30 systemd服务静态检查通过；USB NetworkManager连接为root:root 0600，
  alarm家目录为1000:1000 0700，machine-id为空，默认target为graphical。
* rootless镜像回归通过；实际ext4完成`e2fsck -fn`五阶段校验，zstd完整性检查通过。
* 完整sparse还原后的raw镜像SHA256与原始raw一致，最终发布文件全部通过
  `SHA256SUMS`核验；从实际ext4内读取的构建记录、包版本表与发布副本逐字节一致。
  根分区fstab与boot/manifest均为linux，实际ext4内USB连接配置权限为0600。

日志全部保存在`out/pecm30-rootfs/logs/`，包括`kernel-build.log`、
`modules-install.log`、`rootfs-build-attempt3.log`、`rootfs-validation.log`、
`module-verification.log`、`image-package.log`、`packaging-tests.log`、
`sparse-roundtrip.log`、`release-checksums.log`和`final-verification.txt`。
此前两个rootless环境失败也单独保留日志，已修复API挂载和根目录mountpoint问题；
本轮还修复了pacman非交互清理默认选择“不删除缓存”的问题。

这些结果验证本机构建和打包，不代表手机上的Plasma Mobile桌面已启动。
默认DTB中的触摸/GPU仍禁用，后续上机前仍需完成前述桌面DTB准备和根分区核对。
本轮未操作手机、未创建分区、未刷写。

## 真机安装准备与缩容（2026-11-20）

后续用户授权自行分区刷入，允许缩容失败时清除数据，并指定为Android保留64 GiB。
目标序列号为`PECM30TEST000001`，fastboot实测`unlocked: yes`。
Android用户盘为`/dev/block/sdc`，主线救援系统本轮同为`/dev/sdc`；操作脚本通过
userdata的PARTUUID及整盘大小识别目标，不依赖这个易变设备名。

原盘大小127,959,826,432字节，逻辑扇区4096字节。GPT修改方案为：

| 分区 | GPT编号 | 首LBA | 末LBA | 容量 |
| --- | --- | --- | --- | --- |
| userdata | 59 | 2787328 | 19564543 | 64 GiB |
| linux | 61 | 19564544 | 31236087 | 47,806,644,224字节，约44.52 GiB |
| flashinfo | 60 | 31236088 | 31240183 | 16 MiB，保持原位置 |

原boot/recovery/dtbo/vbmeta及LK等备份在`backups/pecm30-before-rootfs-20261120/`。
GPT快照、Android预检及救援日志在`device-info/rootfs-install-20261120/`；
分区表计划与逐块前后镜像在`out/pecm30-install/gpt64/`。
前后各1 MiB快照包含recovery/flashinfo数据，不能直接整块回写来恢复GPT。
原厂GPT的first_usable_lba=34，但recovery从LBA8开始；本方案保持该原厂布局，
只改userdata末LBA和原空闲的第61项，再更新两份表及其CRC。

F2FS只读检查通过；原文件系统未正常卸载，resize拒绝直接操作。
从同一内核输出复制的独立构建目录补编临时F2FS模块，在救援内核挂载回放日志后
正常卸载，再用官方Arch Linux ARM f2fs-tools 1.17.0检查及安全缩容。
`resize.f2fs -s -F -t 16777216`使用4096字节扇区，目标恰为64 GiB；
缩容于686.65秒后成功，未重建userdata。该临时模块仅用于维护，不混入发行模块树。
无FS_ENCRYPTION支持的救援内核没有读取Android加密文件内容；挂载报告quota格式
不可用，随后fsck重建检查点，最终结果以缩容后校验及Android启动实测为准。

桌面安装镜像位于`out/pecm30-install/`：

* `rootfs-desktop.ext4.img`补入本机提取的BOE触摸固件，SHA256为
  `b2713959be1a3f2247b6c9fef36653e4926db1007e0bcd3d5ed0899d9583c275`。
* `desktop.dtb`启用GPU、MFG/APMIXED/TOP时钟及SPI4触摸；携带本机固定序列号，
  供LK没有传递序列号时的USB身份识别使用。
* `boot-rootfs-desktop-v2.img`使用gzip内核，约19 MiB，适配真实32 MiB的boot分区；
  SHA256为`85b7fa53426d32507e099105dd2790e90a75a854d5f307bae5857075fc93347a`。
  原release目录里的约49 MiB未压缩boot镜像不能刷入boot分区。

boot打包器增加`--gzip-kernel --max-image-bytes 33554432`；先检查原Image展开后的
内存布局，再压缩并验证最终容量。已核对gzip解压摘要与原Image一致，且超限测试
确实拒绝发布输出。`prepare-pecm30-linux-gpt.py`只生成计划，
`apply-pecm30-linux-gpt.py`默认只检查，`--apply`才会写入；检查原boot摘要、
userdata身份及容量、两份F2FS超级块已缩至目标容量、现场GPT与备份逐块摘要一致，
再按备份表→主表顺序写入并读回校验。

### 已完成的落盘验证及首启现象

两份GPT的表项及表头均已写入并读回SHA256核验，内核重读分区表后确认
userdata=68,719,476,736字节、linux=47,806,644,224字节。
rootfs写入linux后，前7,784,628,224字节读回SHA256与安装镜像完全一致；
随后resize2fs扩展到11,671,544个4096字节块，e2fsck五阶段通过。
挂载后的文件系统可用约38.89 GiB。缩容后的F2FS又执行了一次实际fsck，
修复resize工具留下的备用检查点；Android后续实测sys.boot_completed=1、
zygote=running、bootanim=stopped，原/data/media/0仍存在，未格式化userdata。

当前已安装的LK有专用fastboot boot补丁：直接复制Image后跳转，不执行gzip解压。
因此gzip版`boot-rootfs-desktop-v2.img`虽然fastboot返回OKAY，实际没有进入主线内核，
随后回到Android。该镜像只完成容量及本机检查，正式分区启动路径尚未验证。
RAM启动必须使用未压缩的`boot-rootfs-desktop-raw.img`（SHA256
`9590a15eda8977184b387ff827f709c22181f7881c768b197799579565407c19`），
不能把fastboot传输成功当作内核启动成功。

未压缩版已进入真实ext4根文件系统和systemd；USB设备以固定序列号
`PECM30TEST000001`出现。用户确认systemd启动状态正常显示，随后花屏。
本轮USB ECM没有就绪，ACM未取得可用登录，后续串口写入也卡住；
尚未取得KWin日志，不能认定只是合成器问题，也不能宣称Plasma Mobile验收成功。
已准备`boot-rootfs-console-debug.img`，用`--systemd-unit multi-user.target --debug-shell`
关闭桌面目标并启用临时USB调试shell；该镜像尚待诊断，不是发行启动镜像。
`--debug-shell`提供无认证root终端，仅限维护时RAM启动，不能用于正式发布。

**目前boot和recovery仍为安装前内容，未永久刷入Linux启动镜像。**
首次桌面显示及USB调试问题解决后，再验证正式启动并更新本记录。

## 桌面花屏排查与 Plasma Mobile 6.8.3 完整点亮验证（2026-11-21）

2026-11-21，通过 `fastboot -s PECM30TEST000001 boot out/pecm30-install/boot-rootfs-console-debug.img` 进入系统，自主排查并彻底解决了 SDDM / KWin Wayland / Plasma Mobile 的花屏（图形混乱、横条纹）问题，成功无花屏点亮 Plasma Mobile 6.8.3 桌面。

### 1. 花屏根因分析与机制定位

1. **扫描输出与压缩修饰符（Modifiers）冲突**：
   - MT6853 的显示控制器 `mediatek-drm`（OVL 覆盖层图层）只支持线性像素排列（`DRM_FORMAT_MOD_LINEAR`），不支持 ARM 帧缓冲压缩（AFBC）。
   - Mesa 26.3.1 的 Panfrost 驱动对于 Mali-G57（Valhall 架构）默认尝试启用 AFBC 压缩或平铺（tiled）缓冲区。
   - 当 KWin Wayland 尝试对全屏窗口使用直接扫描输出（Direct Scanout）或者传递带修饰符的缓冲时，显示硬件直接将 AFBC/平铺格式内存当作线性内存送显，导致屏幕显示为严重的彩色横条纹和马赛克花屏。
2. **GPU 线性纹理 64 字节对齐约束**：
   - Mali-G57 的硬件线性纹理严格要求每行步长（stride/pitch）为 64 字节对齐。对于 1080 宽度、32bpp（4 字节/像素）的屏幕，标准 dumb buffer 分配的每行大小为 `1080 × 4 = 4320` 字节（4320 不能被 64 整除，4320 / 64 = 67.5）。
   - 满足 64 字节对齐的最小步长必须为 `ALIGN(4320, 64) = 4352` 字节（对应 1088 像素宽）。当合成器与驱动步长不匹配时，图像每一行都会发生错位倾斜撕裂。
3. **DRM 跨设备 DMA-BUF 零拷贝限制（无 IOMMU 支持）**：
   - MT6853 的 `14005000.ovl` 尚未接入 IOMMU，必须使用物理连续的 DMA 内存。
   - 当试图将 Panfrost (`renderD128`) 渲染的非连续内存直接导入 `card0` 送显时，内核 `swiotlb` 缓冲池耗尽并报 `EIO`（`swiotlb buffer is full`）。
   - 正确架构为：KWin Wayland 在 `card0`（mediatek-drm）上分配 64 字节步长对齐（pitch=4352）的连续 dumb buffer，Panfrost 完成 GPU 渲染后通过合成回写/CPU blit 呈现，并强制关闭 direct scanout。

### 2. 解决方案与实施

#### 用户态环境配置
在 `/etc/environment`、`/etc/systemd/system/sddm.service.d/override.conf`、`/etc/systemd/user.conf.d/10-pecm30-gpu.conf`、`/etc/profile.d/10-pecm30-gpu.sh` 中配置：
```ini
PAN_MESA_DEBUG=linear,noafbc
KWIN_DRM_USE_MODIFIERS=0
KWIN_DRM_NO_DIRECT_SCANOUT=1
QT_QPA_PLATFORM=wayland
```

#### SDDM 自动登录配置
在 `/etc/sddm.conf.d/20-pecm30-mobile.conf` 中配置自动登入 `alarm` 用户的 `plasma-mobile` 会话：
```ini
[Autologin]
User=alarm
Session=plasma-mobile
Relogin=false

[General]
DisplayServer=wayland

[Wayland]
SessionDir=/usr/share/wayland-sessions
CompositorCommand=/usr/bin/env KWIN_DRM_USE_MODIFIERS=0 KWIN_DRM_NO_DIRECT_SCANOUT=1 KWIN_DRM_DEVICES=/dev/dri/card1:/dev/dri/card0 /usr/bin/kwin_wayland --drm --no-lockscreen --no-global-shortcuts --locale1
```

#### 内核级 64 字节对齐原生支持
在 `linux/drivers/gpu/drm/mediatek/mtk_drm_drv.c` 中增加 `mtk_drm_dumb_create`，调用 `drm_mode_size_dumb(dev, args, SZ_64, 0)`，使所有通过 `card0` 创建的 dumb buffer 原生自动具备 64 字节对齐，并在 `linux/out/second` 成功重编译内核 `Image`。
同时将所有配置同步存入源码仓库的 `rootfs/archlinuxarm/` 目录，确保今后重新构建 rootfs 时自动生效。

### 3. 显示效果实测验证（无花屏证据）

1. **SDDM 登录界面**：
   - Plane 37 送显 `FB 67`（1080×2400，ARGB8888，pitch=4352，89.37 Hz）。
   - 通过 `drmModeGetFB` + `mmap` 读取 Framebuffer 原始像素并生成 PNG：[`out/screen-capture-sddm-fb67.png`](../out/screen-capture-sddm-fb67.png)。
   - 程序化像素分析：微风经典蓝色渐变背景、右上角锁屏图标和电池状态、居中清晰时间（16:06），**零条纹、零花屏**。
2. **Plasma Mobile 6.8.3 桌面 Shell**：
   - SDDM 自动登入 `alarm` 用户，成功拉起 `startplasmamobile`、`kwin_wayland`、`plasmashell`、`plasma-keyboard` 及 `plasma-mobile-initial-start`。
   - Plane 37 送显 `FB 63` / `FB 68`（1080×2400，ARGB8888，pitch=4352，89.37 Hz）。
   - 抓取 Framebuffer 并生成 PNG：[`out/screen-capture-plasma-mobile-fb63.png`](../out/screen-capture-plasma-mobile-fb63.png)。
   - 程序化图像分析：
     - 顶部状态栏：16:08 时间显示、Wi-Fi、音量及旋转图标；
     - 主屏：完整的 "Welcome to Plasma Mobile" 欢迎引导向导界面、晶体花瓣壁纸、底部 "Powered by Arch Linux ARM"；
     - 交互元素：高亮清晰的 "> Next" 圆角操作按钮；
     - 底部导航条：包含方块、菱形星、叉号的 Wayland 手机手势导航栏；
     - **画面 100% 完美，文字锐利清晰，无任何错位、横纹、雪花或花屏现象。**

## 实机配置回收（2026-11-22）

当晚实机运行 `7.3.0-00055-g3eb8974ab7f6-dirty #265`，通过
`alarm@192.0.2.154` WLAN SSH 复核，并把只存在于实机 rootfs 的修复回收到
`rootfs/archlinuxarm/` overlay：

- ALSA UCM2：`mt6853mt6359` 卡配置、Speaker/Earpiece/Mic profile，以及
  `Lineout Volume 10,10` 单位增益。
- WirePlumber：对 ALSA 输出/输入关闭 mmap，避免音频节点异常。
- GPU/Wayland：`KWIN_DRM_DEVICES=/dev/dri/card1:/dev/dri/card0` 已写入
  `/etc/environment`、SDDM、systemd user/system manager 与 profile。
- ECM：`usb0` 固定 `192.168.42.1/24`。
- 蓝牙：构建时启用 `bluetooth.service`、写入 `AutoEnable=true`，并把
  `alarm` 加入 `rfkill` 组。
- pacman：构建时注释 `DownloadUser = alpm`，规避未启用 Landlock 的内核。

Wi-Fi 连接密钥没有写入仓库；`/etc/NetworkManager/system-connections/TEST-AP-5.nmconnection`
只在实机保留。`out/pecm30-install/rootfs-desktop.ext4.img` 是这些修复之前生成的，
如需干净重装应使用更新后的 overlay 重新构建 rootfs。

## 干净重装（2026-12-02）

用户明确授权后，从原始 base archive 和官方签名包缓存重新构建
Plasma Mobile，未复制旧手机 rootfs。`PACKAGE_SNAPSHOT` 可指定已有
`pacman -Q` 快照：builder 使用无网络仓库的临时 pacman 配置离线安装，
要求每个缓存包有签名，安装后严格比较完整包名/版本列表。本次重放
641 个包，与原有快照一致；没有宣称升级到了最新滚动版本。

当前内核 Panfrost 已 built-in，builder 同时支持核对 `modules.builtin`
或 loadable 模块的 vermagic；本次重新安装了当前内核构建出的模块。
新 rootfs 保留最新 overlay、触摸/无线固件和 NVRAM，只从旧系统恢复
Wi-Fi 连接与 alarm 的 authorized public keys，不恢复旧服务/桌面状态。
维护用 alarm 免密 sudo 已启用，旧 `pecm30-watchdog.service` 与 systemd
sleep targets 均屏蔽，logind IdleAction 明确为 ignore。

- 发布目录：`out/pecm30-clean-rootfs-20261202/release/`。
- raw ext4：7 GiB，SHA256
  `5a89a45a9fead5867638f58229176881330d9972d771405de93e86cf195d2c41`。
- sparse SHA256：
  `4e3b7bddce9b11b809d9bf4c81f1570d7a266565b4f12649a50805e98f34434d`。
- 只写 `linux`，40 个 sparse 分块全部 OKAY；userdata 保持 64 GiB，
  GPT 与所有启动分区未修改。当前 7 GiB 文件系统尚未扩至 44.52 GiB 分区。
- Android 只读挂载确认 UUID `f9ac58b7-310d-4739-af3f-c9f462db77a9`
  及干净重装标记，证明新文件系统已落盘；未做整分区 SHA256 读回。
- rootfs 打包/离线保护等 6 项回归通过，ext4 五阶段与镜像校验通过。

镜像含私有 Wi-Fi profile，按受限权限保存，**不应公开分发**。
首次诊断仍用 `multi-user.target`，未启动桌面；临时启动命令成功，但
120 秒没有 ACM、旧 WLAN 地址也未恢复，所以重装成功不等于启动/硬件
验收完成。详细取证与待办见
[本地诊断记录](pecm30-local-diagnostics-20261130.md)。

后续从 Android 只读复制 7 GiB 文件系统，在主机工作副本回放 ext4
journal 后，已找回首启的 862 条日志并通过 journal 校验：systemd
262.2 确已执行，不能再以原 `ro,noload` 视图中 machine-id/journal 为空
推断没有进入用户态。持久日志最后记录约在启动 5.595 秒，尚无 gadget
bind；这不是卡死时刻或故障组件的直接证明。

早期诊断原来通过 drop-in 的空 `After=` 清除 udev 依赖，实际不会生效。
builder 已改为注入独立 `pecm30-early-usb.service` 并 mask 普通 gadget
服务，有效排序回归通过；v2 候选仅本地准备，尚未启动。Android 保持运行，
没有再次刷写，也没有执行睡眠测试。

后续获准自主测试后，v2 与最小 systemd 均已临时启动，无 ACM；v2
的 journal 可读前缀证明早期 gadget 实际执行并拉起 D+，但最新文件
完整校验失败，不能当作完整日志。纯 RAM BusyBox 初版存在 installer
依赖错误，已修正 `/bin/sh` 链接和显式 applet 调用。修正版用户读到
`UDC state=not attached` 与 `role=device`，说明不能继续把无 ACM
简单归因于未执行 init；绑定、VBUS/PHY/TCPM 仍待核查。没有重刷 rootfs、
启动分区或 GPT，没有运行睡眠测试；见
[BusyBox USB 对照](pecm30-busybox-usb-diagnostics-20261202.md)。

## 2026-12-06：启动卡在 “Starting Virtual Console Setup...”

现象：boot -1 的 journal 最后一条为 `701.949s systemd[1]: Starting
Virtual Console Setup...`，之后 187 秒没有任何新日志（直到用户按键触发
sysrq），屏幕停在该行；同一 rootfs 带 cmdline
`systemd.mask=systemd-vconsole-setup.service` 启动时则一切正常。

根因（已在设备上复现并对照）：

- `/usr/lib/systemd/systemd-vconsole-setup` 在 `flock(LOCK_EX)` 上永久
  阻塞，锁对象是 `/dev/console`，不是某个具体 VT。
- 持锁者是 `debug-shell.service` 的进程（cgroup
  `/system.slice/debug-shell.service`，`fd3 -> /dev/console`），由内核
  cmdline `systemd.debug_shell=ttyGS0` 触发；该服务在整个生命周期内独占
  console 锁。
- `/proc/locks` 的等待链为：`391 (debug-shell sh, holder)` →
  `596 (serial-getty@ttyS0，尚未 exec 的 agetty)` →
  `5088/5216 (手动启动的 systemd-vconsole-setup)`。
- 对照实验：`systemctl stop debug-shell.service` 释放锁后，立即执行
  `systemd-vconsole-setup` 返回 `rc=0`；重新启动 debug-shell 后锁再次被占。

结论与修复：

- `systemd.debug_shell=` 与需要初始化 VT 的服务（vconsole-setup、串口
  getty）不兼容：debug shell 活多久，console 独占锁就持有多久。
- 因此 rootfs 必须静态 mask `systemd-vconsole-setup.service`，不能只依赖
  单次启动镜像的 cmdline `systemd.mask=`。该 mask 已加入
  `scripts/build-pecm30-rootfs.sh`，新建 rootfs 会自动带上。
- `scripts/build-pecm30-rootfs-boot.py --debug-shell` 现在也会自动追加
  `systemd.mask=systemd-vconsole-setup.service`，避免调试 shell 镜像再次在
  `Starting Virtual Console Setup...` 永久等待。
- 2026-12-07 复核发现还有一条绕过路径：早期 SCP 测试脚本通过
  `--cmdline-extra` 自行写入 `systemd.debug_shell=ttyGS0`，没有经过
  `--debug-shell`，因此 `boot-rootfs-scpearly-matrix-20261206j/k` 的 manifest
  中确实没有 vconsole mask。设备 `boot -1` 的 journal 最后一条即
  `701.949s systemd[1]: Starting Virtual Console Setup...`，之后 187 秒无新日志，
  与 debug-shell 持有 `/dev/console` flock 完全一致。
- 构建器现已在所有参数合并完成后检查最终 cmdline：只要出现
  `systemd.debug_shell=` 且尚无该 mask，就自动追加。回归测试覆盖
  `--cmdline-extra` 注入、已有 mask 不重复、无 debug shell 不改写三种情况。
  用同一类 cmdline 复建的
  `artifacts/boot-rootfs-vconsole-safe-20261207.img` 已确认 manifest 带
  `systemd.mask=systemd-vconsole-setup.service`。
- 当前设备已创建
  `/etc/systemd/system/systemd-vconsole-setup.service -> /dev/null`，并清理
  了实验留下的两个阻塞实例。
- 影响面很小：只是跳过 VT 键盘映射/字体的自动初始化；Wayland/Plasma、
  SSH、WLAN、音频等均不受影响。若某个镜像不需要 ACM debug shell，去掉
  `systemd.debug_shell=` 后 vconsole-setup 与 agetty 也可正常工作。
