# PECM30 电源域适配记录（2026-11-03）

**后续状态（2026-11-18）：** 本文保留11月3日的域接入与验证范围。
此后CONNSYS基础供电和固件链路已接入，#187完成蓝牙RF校准、FUNC_CTRL、HCI初始化、
3次重开及BLE被动扫描实测，见[蓝牙实测报告](pecm30-bluetooth-test-20261118.md)。
这些结果不等于CONNSYS完整断电恢复、Wi-Fi或整机休眠已验证；全文当前状态以
[硬件总表](../HARDWARE_STATUS.md)为准。

本轮在 `linux/` 的 `mt6853-v7.3` 分支继续电源域适配，完成六个已核实域的
驱动数据、绑定和设备树连接。之后用户接入设备，已完成 MFG 真机上下电验证。
本机运行的是通用 OPPO MT6853 内核/DTB，硬件关系须结合本机标识和实际测量；
详细证据及限制见 [真机测试记录](pecm30-device-test-20261103.md)。

加入 BOE 驱动后的最新内核又完成 10 轮 MFG 真机循环，目前累计 40 轮通过；
DISP 继续保持常开。详见[后续回归记录](pecm30-boe-device-test-20261103.md)。

**最新原生面板阶段：** BOE/DSC/DSI 已在独立 RAM 镜像中接管，实际扫描
59.342 Hz、原生 KMS 周期及 DCS `0x9c` 回读通过。此阶段仍保持 DISP 常开，
面板偏压继承 LK，未把面板休眠周期计作 DISP 域或偏压断电测试。详见
[原生面板实测](pecm30-native-panel-device-test-20261103.md)。

## 已接入的范围

SPM 位于 `0x10006000`，电源状态寄存器为 `0x16c`、`0x170`。
以下偏移均相对于 SPM，SRAM PDN/ACK 分别使用 bit 8/12。

| 域 | 新 binding ID | 控制偏移 | 状态 bit | 父域 |
| --- | --- | --- | --- | --- |
| MFG0 | 0 | `0x308` | 2 | 无 |
| MFG1 | 1 | `0x30c` | 3 | MFG0 |
| MFG2 | 2 | `0x310` | 4 | MFG1 |
| MFG3 | 3 | `0x314` | 5 | MFG1 |
| MFG5 | 4 | `0x31c` | 7 | MFG1 |
| DISP | 5 | `0x350` | 20 | 无 |

这些 ID 是新的 genpd ABI，不是原厂时钟驱动的编号。MFG 父子关系通过嵌套
power-domain 节点表达；GPU 引用 MFG2/3/5 三个叶子域，由 genpd 处理祖先依赖。
Panfrost 的 MT6853 描述符相应改为三个域。

MFG 域使用 `KEEP_DEFAULT_OFF`，避免 probe 时主动唤醒尚未启用的 GPU。
DISP 在本阶段使用 `ALWAYS_ON`，避免 unused-domain 清理关闭启动显示域。
MMSYS、mutex、OVL0、OVL_2L0、RDMA0、COLOR0、CCORR0、AAL0、GAMMA0、
POSTMASK0、DITHER0、DSI0 共 12 个原生消费者保留 DISP 引用。当前原生 BOE/DSC 管线已在板级启用，simple-framebuffer 已移除。

其他电源域暂未加入，包括 modem、connectivity、ISP、IPE、VDEC/VENC、
audio/ADSP、camera 和 VPU。GPU 在固定 390 MHz 下已完成作业/运行时恢复验证，详见
[GPU 首轮实测](pecm30-gpu-bringup-20261103.md)。显示偏压断电仍待适配，详见
[显示记录](pecm30-native-display-status.md)。

## 原厂证据与特殊握手

依据此前从本机 boot 分区捕获并解压的原厂 ARM64 Image，其 SHA-256 为
`276400d33dcd9036dcd35ba4f99ca2a0d60378eb13f0a0e9f0813c5b6a787ae4`。
通用内核的运行时 DT 和该 Image 的 SCPSYS probe 提供了寄存器资源线索。
随后用本机真实 genpd 上下电及两组 SPM 状态寄存器读数核实了五个 MFG 域。

[原厂记录](hardware/pecm30-scpsys-stock.json) 保存了六个域的函数文件偏移、
IDA 反编译结果以及逐项整理的总线/SRAM 访问序列。关键函数包括：

- MFG1 bus protection：`0x7537f0`；电源控制：`0x753be0`。
- DISP bus protection：`0x755db0`；电源控制：`0x756160`。
- SCPSYS probe：`0x75ac70`，资源 0 为 INFRACFG `0x10001000`，资源 1 为
  SPM，资源 2 为 infra `0x1020e000`，资源 3 为 INFRA BCRM `0x10215000`。
  当前六个域的序列不需要资源 2。

MFG0/2/3/5 只需 SRAM 握手。MFG1 断电首先向 INFRA BCRM 的 `0x04c`
写 `0x1000` 并等待 bit 12；上电时在 SRAM 恢复后写 `0x1800`，等待
bit 11/12 同时置位，再解除 INFRACFG 保护。

MFG1 和 DISP 的解除保护顺序都不是断电顺序的简单逆序。因此为通用驱动
增加可选的 `bp_clr_cfg` 数据，仍按已有帮助函数的逆向遍历规则保存解除序列。
MFG1 的 BCRM 解除步骤使用 `BUS_PROT_INVERTED`，保留写入后等待置位的语义；
其余 INFRA 解除步骤按原厂行为不等待 clear ACK。
未配置 `bp_clr_cfg` 的其他平台仍使用原来的 `bp_cfg` 逆序。

电源开关主体继续使用主线通用的 RST/ISO/PWR_ON/PWR_ON_2ND/CLK_DIS 流程。
原厂断电先清 PWR_ON、再清 PWR_ON_2ND，通用实现的这两步顺序相反；
本轮没有更改该通用流程，也没有声称整个电源回调与原厂逐指令一致。

## GPU 供电与启用条件

捕获的 `device-info/runtime-dt/runtime.dts` 中，`gpufreq` 的
`_vgpu-supply = <0x83>` 指向 MT6359 `buck_vproc1`，
`_vsram_gpu-supply = <0x84>` 指向 `ldo_vsram_md`。
因此将 GPU 的 `mali-supply` 从原先猜测的 MT6315 vbuck4 改为
`mt6359_vproc1_buck_reg`，保留 `status = "disabled"`。

通用 DT 的映射本身不能证明实机接线。接入设备后，在 Android 唤醒期间重复
采样：GPU 工作时报告 VGPU=637500、VSRAM=750000 µV，同时 vproc1、vsram_md
均 enabled 且读数匹配。后续临时模块在这组已观察到的电压下完成实际 MFG
上下电，进一步验证了该映射。

当前 GPU 的 `clk26m` 仍是占位时钟，真实 MFG 时钟、GPU/SRAM 双路电压约束和
DVFS 尚未完成；仅接入电源域不足以启用 GPU。产品设备树没有改变 regulator
电压范围，也没有添加 OPP 或双路调压策略。独立的真机测试模块会临时使用上述
已实测电压，测试后恢复原电压请求。

## 本地验证

可复现命令：

```sh
make -C linux O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
    -j12 W=1 Image mediatek/mt6853-pecm30.dtb
python3 scripts/test-mt6853-power-domains.py \
    --dtb linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb
```

- 本轮 `W=1` 增量构建成功，编译了实际 SCPSYS 和 Panfrost 变更，无编译警告。
  日志：`out/pecm30-power-20261103-build.log`。
- 60 项主机测试通过。脚本每次从通用驱动提取实际 bus/SRAM 帮助函数，包含
  实际 MT6853 描述符，以独立整理的原厂序列检查所有写入、ACK 位和先后顺序；
  对每个待确认位分别模拟错误状态，并对每个 poll 注入超时，检查错误返回及
  帮助函数不继续访问后续寄存器。也覆盖旧平台的默认逆序和 subclock 过滤。
  测试启用 UBSan/bounds 检查，不模拟完整的 genpd、时钟或物理电源行为。
- 编译后的 DTB 已核验两组 access-controller 地址、六个域的层级、三个 GPU
  叶子引用、GPU 禁用状态及 vproc1 引用，以及全部 12 个 DISP 消费者。
  日志：`out/pecm30-power-20261103-validation.log`。
- 四个相关 binding 通过 YAML 语法及 MT6853 关键结构检查。
  环境没有 dtschema，尚未运行完整 `dt_binding_check` / `dtbs_check`。
- `git diff --check` 通过。针对电源域新增文件及通用驱动/绑定修改的
  checkpatch 无错误；保留用户指定的 `//` 头文件署名格式，因此仍有头文件
  SPDX 注释风格警告，另有补丁拆分及 MAINTAINERS 提示。
  日志：`out/pecm30-power-20261103-checkpatch.log`。

上述为首次本地验证记录。之后的真机临时启动均使用单独测试镜像；
`artifacts/boot-mainline.img` 及其校验文件继续保留，分区未刷写。
MFG 的电源域上下电已验证，Panfrost 的功能运行、真实 MFG 时钟与 DVFS 尚未完成。
DISP 在测试中保持常开，没有执行关闭正在输出的 LK 显示域的测试。
