# PECM30 基带启动链：第一阶段取证与内存隔离

后续更新：隔离已部署，并已恢复本轮 LK header，见
[第二阶段实测](pecm30-modem-lk-export-20261204.md)。下文保留首次取证的历史状态，
其中“尚未部署/缺少本轮边界”不再代表设备最新进度。

日期：2026-12-04。状态：**已开始适配，尚未启动基带，蜂窝功能不可用**。

## 本轮完成范围

- 用 OPPO 官方 MT6853 ECCCI 源码确认本机为 **MT6297**，控制面 CCIF，数据面
  DPMAIF；不是可以直接复用 `t7xx` 的 PCIe modem。
- 新增只读启动信息工具 `scripts/pecm30-modem-bootinfo.py`，并在当前 #303
  上经 WLAN SSH 运行。固定核对板型、serial 和 boot ID。
- 读取固定的 CCCI tag 保留区，离线用历史 Android header 校验出 20 项 tag，
  解出 MD、非缓存/缓存 SMEM、CCB、扩展区和回收区布局。
- 确认当前 LK 分区与已有直跳补丁镜像完全相同；本轮没有改写 LK。
- 给已有 MD 保留内存补原厂 compatible，并把非缓存 SMEM 静态保留范围由
  3 MiB 扩至 11 MiB。独立 DTB 构建与 42 项主机回归通过。

**内存补丁尚未部署，手机仍运行 #303 的旧 DT。** 本轮没有 MD 寄存器访问、
MD 上电/SMC、固件加载、CCIF 发送、NV 读写、拨号、短信或蜂窝流量。
没有刷 boot/recovery、固件、GPT 或 rootfs，没有切 USB role。

## 来源与证据

主参考为用户工作区已有的 OPPO 官方仓库：

```text
reference/oppo-kernel-mt6853
0322de2fcec98f0938b9475e1014eb8cb9ac64a3
```

主要源文件已存到 `artifacts/pecm30-modem-bootstrap-20261204/vendor/`，附
`vendor.sha256`。包括 `ccci_util_lib_fo.c`、`ccci_util_lib_main.h`、
`ccci_modem.c`、MT6853 平台层、CCIF/DPMAIF、时钟/MD1 电源与 AMMS。

用户提供的 MT6895 参考只用于分层与校验策略，结论仍见
[XAGA / qqcandy 核查](pecm30-baseband-xaga-reference-20261123.md)。
没有采用该机型地址、MD 固件、NV 或“已支持基带”的结论。

本轮证据均在 `artifacts/pecm30-modem-bootstrap-20261204/`：

| 文件 | 含义 |
| --- | --- |
| `live-inventory.json` | 首次运行 DT 库存，尚未改变预期范围时的记录 |
| `live-inventory-candidate-check.json` | 区分候选 11 MiB 与实机仍为 3 MiB 的记录 |
| `live-iomem.txt` | root 读取的本轮实际物理内存归属 |
| `live-tag-inspection.json` | 无 live header 时整条链无法确定终点，退出码 1 |
| `ccci-tags-5df380b5.bin` | 固定 tag 区的 64 KiB 原始证据，权限 0600 |
| `offline-historical-header-check.json` | 历史 header 约束下的 20 项解析，退出码 0 |
| `offline-unbounded-check.json` | 无 header 时在 0xaa8 处停止的诊断，退出码 1 |
| `layout-coverage.json` | 实机旧范围与候选范围的覆盖对比 |
| `live-lk-identity.json` | 只读 LK 分区散列，与已有直跳补丁镜像匹配 |
| `dtb-build.log` / `host-tests-dtb.log` | 独立构建及 42 项测试日志 |
| `candidate-vs-303-dtb.diff` | 编译后 DTB 只有八项 compatible 与 NC size 改动 |
| `live-final-state.json` / `verification.json` | 运行健康检查与阶段机读汇总 |

运行设备身份：

```text
serial: PECM30TEST000001
kernel: 7.3.0-pm123-20261204-00055-g3eb8974ab7f6-dirty (#303)
boot ID: 5df380b5-4f39-4d06-8ec3-521a21a4ec09
```

## 发现一：直跳启动不提供正常的动态 modem header

本轮 live `/chosen` 没有 `ccci,modem_info_v2` 或 `ccci,modem_info`。

只读取得的 LK 分区 SHA256：

```text
cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15
```

它与 `artifacts/lk-fastboot-boot.img` 一致，而不是原厂 LK 的
`86516aa34719a3532b207cef8a8ec9dde2c0dd7b49aae143fa60eec07cd8b283`。
`scripts/patch-pecm30-lk.py` 中的直跳路径把下载的 DTB 直接复制到
`0x4bc80000` 后交给 ATF，绕开正常 Android DT 修补与启动准备。
`scripts/build-pecm30-rootfs-boot.py` 也没有生成动态 modem header。

因此，当前路径缺少该属性并不说明基带硬件损坏；也不能通过把历史属性
抄进 DTS 来补齐启动链。**本轮是否重新加载/认证过 MD 镜像，仍未证明。**

### 原生 ABI 与历史 header

用户已有 `out/android-runtime.dts` 中保存的 48 字节属性是原生小端 C
结构，不是普通大端 DT cells。已提取为
`android-reference-modem-info-v2.bin`：

```text
tag base = 0xbff70000
used size = 2728 (0xaa8)
version = 3
tag count = 20
load flags = 1
global / per-MD error = 0
```

v1 header/tag 大小为 16/28 字节；v2/v3 为 48/76 字节。tag payload 与
next offset 都相对 tag 区起点，不能按物理地址直接访问。

本轮 tag 原始证据 SHA256：

```text
1e474d933caf9e2a6e4ae4f297a60d1b5c78d1d822ad833c44fb17049c9a4a2d
```

无 header 的首次扫描在 20 项之后遇到未清零尾部，不能自动判断
`next=0xaa8` 是表尾还是下一项；当时将它简述成“不是有效结构”过于笼统。
离线使用历史 header 的 size/count 后，前 20 项完整通过边界、链表和
payload 校验。**结论是“可解析，但缺本轮权威边界与新鲜度”，不是整区
为空或整表损坏，更不是已获准启动 MD。**

所有报告中的 `freshness_verified` 与 `modem_start_authorized` 均为 false。

## 发现二：非缓存 SMEM 不能只按原厂静态 3 MiB 节点使用

tag 中的布局为：

| 资源 | AP 地址 / 大小 |
| --- | --- |
| MD bank0 逻辑窗口 | `0xe0000000 / 0x1d300000`，包含已回收的洞，不能整窗映射 |
| AP-MD1 非缓存 SMEM | `0x8e000000 / 0x00b00000`，11 MiB |
| 缓存 SMEM | `0x88000000 / 0x05460000` |
| CCB | `0x89400000 / 0x04000000` |
| MD check header | `CHECK_HEADER`，version 6，512 字节 |

NC 扩展条目：

| 原厂 ID | AP offset | 大小 | 官方枚举含义 |
| --- | --- | --- | --- |
| 27 | `0` | `0` | RAW_UDC_DATA |
| 31 | `0x800000` | `0x10000` | MD_WIFI_PROXY |
| 10 | `0` | `0x800000` | RAW_DFD |
| 34 | `0x900000` | `0x100000` | SECURITY_SMEM |

原厂运行 DT 和现有 #303 都只显式保留 `0x8e000000..0x8e2fffff`。
本轮 root `/proc/iomem` 确认 `0x8e300000..0x8eafffff` 属于 System RAM。
直接复制 vendor 的 11 MiB mapping/清零或启动 MD，可能破坏 Linux 内存。
**没有读取这段 System RAM，也没有尝试在运行中补 reserve 或清零。**

官方内核还有 `memory-amms.c` 的 CMA/SMC 与 CCCI 重新配置逻辑，不能把
“原厂 DT 只有 3 MiB”理解为原厂没有动态内存所有权协议；其精确运行配置
仍需后续核查。目前采取保守的主线 bring-up 策略：下次启动时静态隔离整个
11 MiB，不实现 AMMS 回收，不冒充已经兼容其动态协议。

本轮 DTS 改动：

- `md-nc-smem@8e000000` size 改为 `0xb00000`，仍为 `no-map`。
- 原有 cache / noncache / tag / 五段 MD usage 共八个节点补官方 compatible。
- 其他 MD/DRDI 地址与 `no-map` 不变；没有增加 MD 控制器、开启设备或
  注入历史 chosen header。

### 另一项 ABI 风险

`md_mpu_num=11`，而 `md_mpu_inf` payload 为 264 字节；所核对官方源码中的
`struct _mpu_cfg` 是五个 32 位字段，即 20 字节。不能把这段 payload
直接强转成该源码结构。当前只保存长度/hash，没有解析其权限字段，更没有
应用 MPU 配置。这也说明“同为 MT6853 官方源码”不等于所有固件 ABI 都已一致。

## 平台层审计结果，尚未执行

| 资源 | 官方/本机描述 |
| --- | --- |
| AP / MD CCIF0 | `0x10209000 / 0x1020a000`，各 0x1000 |
| MD watchdog IRQ | GIC SPI 78，rising，原厂 IRQ index 0 |
| AP CCIF IRQ0 / IRQ1 | GIC SPI 194 / 195，level-high，原厂 index 1 / 2 |
| DPMAIF | `0x10014000`, `0x1022d000`, `0x1022c000`, `0x1022e000`，各 0x1000 |
| DPMAIF IRQ | GIC SPI 209，level-high |
| HIF mask | `6`，CCIF + DPMAIF |
| MD1 电源控制 | SPM offset 0x300，状态 bit 0，EXT_BUCK_ISO offset 0x398 |

原厂 MD1 的 bus-protection prepare/unprepare 与电源 enable/disable 是分开的，
不能机械套用普通 MFG domain 的时序。bus protect 涉及 INFRACFG bit 7 和
VDNR bits 2/12/20；上电还依赖 PMIC、TOPCKGEN、MD_SRCCLKENA、source clock
buffer 与 ATF CCCI_CONTROL。这些信息不是可直接执行的 devmem 配方。

当前主线没有 MD domain、CCCI/CCIF/DPMAIF 消费者和完整时钟链。
已有 `infra_ccif4_ap` 是 CONNSYS 使用的通路，不能冒充 modem CCIF0。
`/dev/ccci*`、WWAN/AT 接口均未建立，没有 HS1/HS2 或 SIM 实测。

## 工具安全边界与复现

默认只读取 DT 库存，不打开 `/dev/mem`。只有显式 `--inspect-tags` 加
预期 boot ID，才允许映射固定 `0xbff70000 / 64 KiB`；此前必须验证固定
serial、两项 compatible、DT reg/no-map/status、非 reusable、root iomem
完整 reserved 覆盖及无 System RAM 重叠。使用只读 fd / `mmap.ACCESS_READ`，
不接受任意地址，两次读取不一致或 boot ID 变化即失败。

未知 payload 不输出内容，只记录 name/size/hash。原始证据只能独占新建为
0600 文件；不会覆盖已有文件，也不会据 tag 内容读取其他内存或分区。

离线复核本轮证据，不接触设备：

```sh
python3 scripts/pecm30-modem-bootinfo.py \
  --tags-file artifacts/pecm30-modem-bootstrap-20261204/ccci-tags-5df380b5.bin \
  --header-file artifacts/pecm30-modem-bootstrap-20261204/android-reference-modem-info-v2.bin
```

构建与回归：

```sh
make -C linux O="$PWD/out/pecm30-modem-bootstrap-20261204" \
  ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- mediatek/mt6853-pecm30.dtb
PECM30_MODEM_DTB="$PWD/out/pecm30-modem-bootstrap-20261204/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb" \
  python3 scripts/test-pecm30-modem-bootinfo.py -v
```

该构建目录从 #303 复制配置后单独生成 DTB，未改动 #303/#302 的构建产物。
另有 10 项 rootfs 主机回归通过，没有改动 rootfs 或其启动脚本。
测试覆盖 ABI、截断、计数、名字、环、越界、重叠、SMEM 子范围、地址溢出、
错误设备/boot ID、只读映射、文件防覆盖、无 header 的真实尾部、3/11 MiB
覆盖差异，以及编译后 DTB 的实际属性。主机测试不等于基带启动验收。

## 后续顺序

1. 在下一候选启动中确认 11 MiB 全部退出 System RAM；当前旧 DT 禁止 MD 上电。
2. 解决直跳启动的动态 metadata/固件认证与预加载来源，明确本轮可信边界；
   必要时去 Android 对照，只收集元数据，不导出 NV/订户身份。
3. 核清 MPU ABI、AMMS/DFD 与固件内存所有权；不能沿用旧 header 当授权。
4. 移植 MT6853 的 MD domain、真实时钟链和失败回滚，再做门控的 CCIF 启动。
5. 先验 HS1/HS2、FS/RPC，再验 AT/SIM；注册、短信、数据与通话另列验收。

当前没有后台 modem owner、自动启动服务或自动重试上电的任务。
收尾同一 boot ID，systemd running、零失败服务、八核在线、tainted=0，
WLAN SSH 正常、USB UDC configured；#303 boot 镜像与模块包散列未变。
