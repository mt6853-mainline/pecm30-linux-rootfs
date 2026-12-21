# PECM30 原生显示接续记录（2026-11-03）

用户已在最新常规镜像上确认看到 Linux 控制台。后续 GPU shader/运行时电源
本地推进见[接续记录](pecm30-gpu-render-status-20261103.md)。

**当前默认配置：** 产品 DTS 已启用原生 BOE/DSC/DSI DRM，移除
simple-framebuffer，构建配置关闭 simpledrm。默认镜像已更新，60 Hz 为默认档，
最高标称 90 Hz；90 Hz 档实测 88.845 Hz，60 Hz 实测 59.342 Hz。
GPU 首轮 Panfrost 作业和与原生显示并行运行通过。完整偏压断电、肉眼画面及
精确刷新率校准仍待完成。详见[最新实测与配置](pecm30-gpu-bringup-20261103.md)。

下文保留此前 JDI 分析阶段的历史，不代表当前 BOE 驱动和 DSC 实现状态。

**后续真机核对更正：** 本机 `/proc/devinfo/lcd` 报告 `NT36672C_BOE` /
`nt_boe_4096`，LK 启动参数也选择 BOE。当前 Android 内核与 DTB 是通用
OPPO MT6853 版本，其中 JDI 驱动调用不能作为本机采用 JDI 面板的定论。
已移除板级 JDI 面板节点并停用整条未完成的原生显示管线；下文 JDI 提取结果
保留为历史分析材料。当前使用实机寄存器核实过的 LK simple-framebuffer，
详见 [真机测试记录](pecm30-device-test-20261103.md)。BOE 原生初始化与 DSC
仍需按实际硬件继续适配。

## 接续位置与约束

接续 Antigravity 会话 `de365732-334a-4e4f-9a6d-4e3d2bfc0480`。
会话末尾停在提取 JDI NT36672C 初始化命令，尚未将提取结果接入面板驱动。
保留之前的原生 DRM/KMS 工作树，并遵循用户最后的要求：真机测试完成后
重启回 Android，再做本地修复。

**当前原生显示尚未完成。** 之前的 `fb0`、DRM connector、PWM backlight
节点只能证明驱动注册，不能证明实际显示或背光工作。本轮没有真机测试。

## 原厂证据

- 原厂内核来自上一会话通过 ADB 读取的当前 boot 分区；解压后的 Image
  SHA-256 为 `276400d33dcd9036dcd35ba4f99ca2a0d60378eb13f0a0e9f0813c5b6a787ae4`。
- 对应 `jdi,nt36672c,dphy,vdo` 的 `jdi_panel_init` 位于 Image 偏移
  `0x9009e0`，原运行地址为 `0xffffff96029809e0`。
  `jdi,nt36672c,dphy,vdo,120` 是另一个驱动，不能混用其表。
- 成功路径包含 164 次写入：49 次 Generic、115 次 DCS；延时为首个
  `ff 23` 后 1 ms、Sleep Out 后 10 ms、Display On 后 70 ms。
- `jdi_get_modes` 的默认模式在 Image 偏移 `0x3821748`，物理尺寸
  68 × 150 mm。时序为 326420 kHz，水平 1080/1436/1458/1480，
  垂直 2400/3691/3701/3711，对应约 59.43 Hz。
- `jdi_probe` 设置的 DSI flags 为 `0xe05`：VIDEO、VIDEO_SYNC_PULSE、LPM、
  NO_EOT_PACKET、CLOCK_NON_CONTINUOUS。
- `jdi_setbacklight_cmdq` 位于偏移 `0x903b60`，发送 `ff 10`、`fb 01`，
  然后发送 `51 <brightness_hi> <brightness_lo>`，亮度最大 4095。
- LK 的 `nt36672c_fhdp_dsi_vdo_dphy_jdi_lcm_drv` 表指向参数回调
  `0x4c43ebfc`。该回调同时配置 DSC，PLL 为 553 MHz、数据率 1107 Mbps。

完整命令载荷、数据包类别、延时、模式及源偏移见
[原厂提取记录](hardware/pecm30-jdi-nt36672c-stock.json)。
可以用 `python3 scripts/extract-pecm30-jdi-panel.py /path/to/stock_Image`
重新提取；脚本需要 Python Capstone，并校验原厂 Image 哈希。
脚本沿成功分支执行，避免将错误处理分支中的延时重复计入。

## 本轮代码修复

1. JDI 描述符改用自己的 162 条初始化写入；公共函数只发送一次
   Sleep Out 和 Display On，并按面板选择延时。
2. 按 GPIO_ACTIVE_LOW 语义修复复位：初始化最终释放复位，断电时断言复位。
   JDI 使用 GPIO 供电；原 NT36672E 保留 regulator 供电和错误传播。
   删除了吞掉 regulator 错误及 GPIO probe defer 的逻辑。
3. 用面板原生的 12 位 DCS 背光替换猜测的 PWM 背光。未准备好的面板不发送
   背光命令，默认亮度设为 512/4095。
4. MT6853 DSI 上电接管时明确停止遗留的启动并切至命令模式，避免在首个面板
   写入时等待一个并未运行的视频帧。其他 SoC 不启用此处理。
5. 用原厂时序替换无来源的 175 MHz 模式，记录准确的 DSI flags 和物理尺寸；
   增加 JDI 的设备树 binding，移除泛化的 `novatek,nt36672c` 匹配。

本轮没有修改 PMIC 电压范围，也没有加入 LCD bias 芯片的 I2C 电压写入。
GPIO 电源时序以及现存 pinctrl 的正确性仍需真机测量。

## 尚未完成的 DSC 依赖

当前 `mtk_dsi.c` 按未压缩 RGB888 计算链路速率，326420 kHz × 24 / 4
为 1958520 kbps，超过其 1500000 kbps 模式限制。MIPI PHY 的 MT8183
兼容实现还会将 PLL 请求限制在 1600 Mbps。**不能仅提高限制后宣称支持。**

当前 `mtk_ddp_comp.c` 中已有的 DSC component 仅实现 bypass，没有进行
压缩参数配置；MT6853 的显示路径也尚未加入 DSC0。因此原厂面板的 DSC 设置
与现有主线输出格式仍不匹配，正常模式校验会拒绝这个模式。

下一步需要根据本机寄存器和 LK 参数实现 DSC0 编码、MMSYS 路由及 mutex
关联，并让 DSI 使用压缩后的数据率和封包参数。需要核对的原厂 DSC 参数包括
DSC 1.1、8 bpc、8 bpp、画面 1080×2400、slice 540×8、chunk size 540。
也可单独验证未压缩模式，但不能把猜测的时序当作原厂配置。

## 验证记录

- 162 条面板初始化写入、数据包类别及首个切页延时与独立原厂成功路径提取
  逐条一致；载荷字节也与中断前的提取结果一致。
- Sleep Out / Display On 保留一次；JDI 延时为 10/70 ms，原 NT36672E
  延时仍为 120/100 ms。
- DTB 构建完成，GPIO 解码为 reset 86 active-low、pm-enable 41 active-high、
  positive/negative bias 137/138 active-high。
- 编译实际的 C 上下电函数并使用 GPIO/regulator 模拟器执行，验证物理复位
  电平、正负偏压开关顺序、原 NT36672E 行为，以及供电失败时不驱动 GPIO。
  结果见 `out/pecm30-display-20261103-validation.log`。
- Binding 通过 YAML 语法和必需属性检查；环境未安装 dtschema，未运行完整
  `dt_binding_check`。
- 内核 `Image` 和 DTB 的 `W=1` 构建成功（包括最后修改后的增量构建），
  日志为 `out/pecm30-display-20261103-build.log` 和
  `out/pecm30-display-20261103-final-build.log`。全量构建包含其他现有代码的
  编译警告；本轮修改的面板和 DSI 驱动没有编译警告。
- 此执行环境没有 `/dev/bus/usb`；ADB 同时报监听 socket 权限错误。
  因此没有重启、刷写或启动真机，现有 `artifacts/boot-mainline.img` 保留。
