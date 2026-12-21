# PECM30 BOE NT36672C 本地适配（2026-11-03）

用户已在最新常规镜像上确认看到 Linux 控制台。后续 GPU shader/运行时电源
本地推进见[接续记录](pecm30-gpu-render-status-20261103.md)。

**当前状态：** 默认产品 DTS 和启动镜像已切换为原生 DRM，移除 simplefb。
BOE 支持厂商 60/90 Hz 两档，60 Hz 默认；实测分别为 59.342/88.845 Hz。
GPU 作业与 90 Hz 模式切换并行测试通过。偏压仍继承 LK，肉眼画面及真正断电
尚未验证。详见[最新实测](pecm30-gpu-bringup-20261103.md)和
[此前接管测试](pecm30-native-panel-device-test-20261103.md)。

下文介绍独立 `panel-boe-nt36672c.c` 的实现依据与本地验证。

## 证据来源

本机 `/proc/devinfo/lcd` 为 `NT36672C_BOE / nt_boe_4096`，LK 选择
`nt36672c_fhdp_dsi_vdo_dphy_boe_lcm_drv`。运行中的 Android 内核和 DTB
是通用 OPPO MT6853，不能用其中 JDI 节点反推实际面板。

1. 原始 `docs/firmware/PECM30/lk/lk.img` SHA-256：
   `86516aa34719a3532b207cef8a8ec9dde2c0dd7b49aae143fa60eec07cd8b283`。
   BOE 驱动表 VA `0x4c4ea870`，`get_params` VA `0x4c440a6c`。
   文件偏移等于 VA 减 `0x4c3ffe00`。
2. [项目 20041 的厂商 BOE 源码](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/gpu/drm/panel/panel-oppo20041_nt36672c_fhdp_dsi_vdo_dphy.c)，
   SHA-256 `96e64b79c6e84c36248cdd2fc6c409f567b7175290a29b67b0ccb663437faa6d`。
   其 `register_device_proc` 和 `ext_params` 明确标注 BOE；内部函数虽然叫
   `jdi_*`，并不代表 JDI 面板。这个公开源码用于交叉核对，未假定它与运行中
   的通用内核二进制完全一致。
3. [同一版本的 DSC 编码器源码](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/gpu/drm/mediatek/mtk_disp_dsc.c)，
   SHA-256 `c3bd9117b5356d02472338a93f0153fea18db006875e10328c1f5239a64890f2`。
   RC 阈值和 15 个 range 参数取自 MT6853 使用的默认寄存器值。

提取脚本先验证 LK 哈希和 BOE 驱动表，再读取每项 72 字节的数据表，并执行
经过限定的 Thumb `get_params` 常量赋值。参数中 66 次写入的源指令偏移也保留
在 [JSON 记录](hardware/pecm30-boe-nt36672c-stock.json) 中。命令数据包类别由
上述 BOE 源码的写入 helper 核对：命令小于 `0xb0` 为 DCS，其余为 Generic；
LK 的数据表自身不含 packet ID。

```sh
python3 scripts/extract-pecm30-boe-panel.py docs/firmware/PECM30/lk/lk.img
python3 scripts/test-pecm30-boe-panel.py
```

## 已实现的行为

- 独立 compatible `boe,nt36672c`、Kconfig 和 binding；原 NT36672E 和历史
  JDI 描述符保留。纠正 JDI binding / Kconfig 中把它认作本机面板的文字。
- BOE LK 初始化表为 80 项：77 次写入，延时 1/10/70 ms。与上述厂商 BOE
  源码相比，仅少了 Sleep Out 前冗余的 `ff 10` / `fb 01`。LK 另有独立的
  Display On 回调，会在初始化后至少 120 ms 再发一次 `29`；驱动采用完整
  init 表中的 Display On，未引入这次额外重复。
- 复位按 LK 的物理电平：低 15 ms、高 10 ms、低 10 ms、高 10 ms。
  使用 active-low GPIO 的逻辑值 1/0/1/0；供电失败时不释放复位。
- 电源通过必需的 `vddio`、`vsp`、`vsn` regulator 接口控制，按 I/O、正偏压、
  负偏压依次开启，关闭时先断言复位，再反序关闭。失败时撤销已开启的电源。
  板级暂以 always-on regulator 保持 LK 电源；驱动没有硬编码 GPIO 41 或直接写 I2C
  偏压电压。LK 的 I2C `0x3e` / `0x0f` 写入不能代替偏压芯片适配。
- 休眠采用 BOE LK 的 `28`、`10`、120 ms、`4f 01`、120 ms。
- 亮度为大端 12 位 DCS `51 hi lo`，默认 512/4095。每次先回 page `0x10`；
  未准备好的面板不发背光命令；初始化、断电和背光写入用 mutex 串行化。
  LK 背光 helper 确实将 0..255 映射到 0..1023；Android 对应的 BOE 源码
  明确使用 0..4095，故驱动依据后者及本机面板信息采用 12 位范围。
- BOE 默认模式来自 BOE 源码，并由 LK 独立确认 porch：326420 kHz，水平
  1080/1436/1458/1480，垂直 2400/3675/3685/3695，约 59.69 Hz。
  另加入同一 BOE 源码的 90 Hz 模式（VFP 48），已完成原生 KMS 实测。
- DSC 1.1、8 bpc、8 bpp、1080×2400、每行两个 540×8 slice、chunk 540。
  保留原厂 `initial_xmit_delay=170`、`initial_dec_delay=526` 等参数，不调用
  会重算成标准 512-pixel delay 的 helper。面板解码器通过原厂 C0/C1/C2
  命令配置；`dsi->dsc` 向 host 提供同一配置，`hs_rate` 标注 1107 Mbps。
- MediaTek host 现按 SoC 能力验证 DSC，并配置 MT6853 的 1107 Mbps 链路、
  selector 5、1080-byte word count 和压缩总线宽度。其他尚不支持的 SoC
  仍拒绝 DSC；MT6853 编码器使用同一份面板 DSC 配置生成硬件寄存器。

## 本地验证

`scripts/test-pecm30-boe-panel.py` 编译驱动实际的 C 初始化、供电、休眠和
背光函数，使用可观察的 DSI / regulator / GPIO 模拟接口执行，并对照原始
LK 提取结果，而非另写一份初始化实现。测试覆盖：

- 80 项初始化事件和全部休眠事件、复位电平及最短延时、正负偏压顺序。
- 全部 77 个初始化写入失败点、3 个供电开启失败点、睡眠命令失败后的断电。
- 未准备状态不发送背光，亮度 0/512/4095 的线序，以及两次切页和亮度写入失败。
- 编译后的 mode、29 个 DSC 参数、全部 RC ranges / 阈值与原厂数据一致。
- 修改过的 firmware 被哈希检查拒绝。

验证日志：`out/pecm30-boe-20261103-validation.log`。这些测试不能证明实际
DSI 传输、偏压输出或屏幕点亮，仍需后续真机验证。

其他检查已完成：

- ARM64 `Image` 和 `mediatek/mt6853-pecm30.dtb` 的最终 `W=1` 构建通过，
  日志 `out/pecm30-boe-20261103-final-build.log`，此次增量构建没有警告。
  构建配置启用 `CONFIG_DRM_PANEL_BOE_NT36672C=y`，另存为
  `out/pecm30-boe-20261103.config`；内核和 DTB 哈希保存在同名前缀的
  `SHA256SUMS` 文件中。
- 在独立 `/tmp/pecm30-dtschema-venv` 安装 dtschema / yamllint 后，对 BOE
  和 JDI 两个 binding 运行 `dt_binding_check`，schema、示例 DTB 和 YAML
  lint 均通过。日志为 `out/pecm30-boe-20261103-binding.log` 和
  `out/pecm30-boe-20261103-binding-final.log`。
- 新面板驱动的严格 checkpatch 为 0 errors / 0 warnings / 0 checks，
  工作树 `git diff --check` 通过。

## 后续依赖

BOE、DSC0、PHY、DSI 和路由已完成原生接管实测。下一步是 OCP2130 偏压、
I/O 供电映射、真正断电/上电、精确刷新率校准及肉眼图像确认；见最新实测记录。
