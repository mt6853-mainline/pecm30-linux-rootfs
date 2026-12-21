# PECM30 BOE 驱动加入后的真机回归（2026-11-03）

最新内核通过一次 RAM-only `fastboot boot` 启动，USB shell 正常。用户现场
确认“能看到 Linux 控制台文字”。MFG 电源域重新完成 10 轮上下电，结果为 0。
测试结束后已返回原 Android，`sys.boot_completed=1`、启动动画停止，电量 69%。
boot、lk、lk2 分区哈希与测试前一致，没有刷写分区。

**此次显示使用 simplefb 接续 LK 的扫描输出。** BOE 驱动已编入内核并注册，
原生 DSI 和整条 DDP 管线在运行时 DT 中仍为 disabled，没有创建 BOE 面板
设备，没有执行新驱动的 prepare、背光写入或 Linux DSC 编码配置。因此本次
不能作为原生 BOE/DSC 接管、关屏重开或 suspend/resume 的通过结论。

## 镜像与日志

完整产物位于 `out/device-tests/20261103-boe/`，测试镜像及 RAM-boot 内日志
位于其 `ram-01/` 目录。

- 内核：`7.3.0-00039-g37d0fe1f3803-dirty #32`。
- Image SHA-256：
  `e54e2851e108393fbcacb20ac2fba3817c9ee0752f580ed9a0ef7d7423ba2b68`。
- boot.img SHA-256：
  `ee87587b301331bbcdd67cdb8dcec6dcc33bd169629c45480450f05b87c0d9cc`。
- `manifest.json`、`source.patch`、`source-untracked/` 保存构建输入。修复了
  测试打包脚本漏存未跟踪新增驱动和 binding 的问题，新增文件也有哈希清单。
- 镜像内置 300 秒自动返回机制，本次约 172 秒时主动重启返回 Android。
- 原有 `artifacts/boot-mainline.img` 和 SHA 清单未覆盖。

重启进入 fastboot 前主机曾有 USB 重新枚举和 descriptor `-71` 错误，导致
一次 ADB 命令找不到设备；检测到目标设备已在 fastboot 后继续，镜像传输和
`Booting` 均返回 OKAY。测试内的 USB shell 全程可用。

## 显示与电源域

- simpledrm 的 fb0：1080×2400、32 bpp、stride 4320。
- OVL0 layer 1 的地址仍为 `0x7ac06000`；MFG 循环后配置不变。
- `framebuffer.png` 是通过 `/dev/fb0` 导出的 backing store，文字布局正常；
  它不是物理屏幕照片。实际面板可见控制台由用户现场反馈单独确认。
- DISP 常开，消费者为 `7ac06000.framebuffer`；未关闭 DISP。
- 临时 MFG 模块针对三个叶子域各循环三次，再联合开启、反序关闭一次，
  `result=0 completed=10`。模块卸载后无残留消费者，五个 MFG 域均关闭。
  包括此前三轮测试，目前累计通过 40 轮；没有运行 Panfrost 或 GPU 渲染。
- 两组 SPM 状态在结束时均为 `0xf81d0b41`，MFG 掩码为零、DISP bit 20 为一。

## BOE DSC / DSI 实机配置核对

在保留 LK 输出的状态下只读采集了 DSC、DSI、MMSYS、mutex、OVL0 和 SPM
共 112 个寄存器，没有向显示寄存器写入。原始数据为 `display-registers.log`
和 `display-registers.json`。其中 45 项已与 BOE 原厂参数及 MT6853 编码器
寄存器布局核对通过，结果为 `display-check.json`，可复现：

```sh
python3 scripts/check-pecm30-display-snapshot.py \
    out/device-tests/20261103-boe/ram-01/display-registers.json
```

| 项目 | 实测值 | 解码 |
| --- | --- | --- |
| DSC CON `0x14012000` | `0x00014001` | DSC 开启，非 bypass |
| DSC PIC_W `0x14012018` | `0x01670438` | 宽 1080，360 组 |
| DSC PIC_H `0x1401201c` | `0x095f095f` | 高 2400 |
| DSC SLICE_W/H | `0x00b3021c` / `0x012b0007` | 540×8，300 个 slice 行 |
| DSC CHUNK/BUF | `540` / `4320` | 与原厂参数一致 |
| DSC PPS0/1 | `0x000c8089` / `0x020e00aa` | 8 bpc、8 bpp、xmit 170 / dec 526 |
| DSC PPS4/5 | `0x0cb70db7` / `0x1ba01800` | 原厂 BPG 与 offset 参数 |
| DSC MODE `0x14012030` | `0x00010201` | 原始值保留，低位为双 slice 模式 |
| DSC SHADOW `0x14012200` | `0x00000020` | DSC 1.1 版本字段 |
| DSI PSCTRL `0x1401301c` | `0x2c050438` | PS_SEL=5，压缩 word count 1080 |
| DSI SIZE `0x14013038` | `0x09600168` | 高 2400，输出总线宽 360 |
| DSI VSA/VBP/VFP/VACT | `10 / 10 / 1275 / 2400` | 与 BOE LK 一致 |
| DSI HSA/HBP/HFP word count | `56 / 56 / 1056` | 记录实际配置，供 host 适配参考 |

DSC PPS0..19 全部符合此次核对的 BOE / MT6853 参数，包括 14 个 RC 阈值和
15 个 RC range。MMSYS 的 `0xf00..0xf6c` 路由区和 mutex 配置同时保存，
但没有把一次快照直接解释成完整路由位定义。`DSC_MODE` 的原值也不能用公开
源码某一分支的默认 init-delay 常数代替，后续编码器实现需单独核实。

这将 DSC 数据从“二进制提取与公开源码一致”推进到“本机 LK 正在运行的配置
也一致”，仍不代表 Linux 已能独立配置编码器。

## 日志与返回检查

- 没有 kernel panic、Oops、BUG、调用栈或 MFG ACK 超时。
- 没有内核装载 misaligned、ramoops 重复注册或不完整原生 DRM bind 错误。
- 仍有此前已记录的 x1 非零 boot protocol / VHE 固件警告、EINT 注册失败、
  RTC alarm IRQ、socinfo 和 UFS reset/control 等旧问题，本轮未扩展修改。
- ramoops 注册成功，但仍有旧 buffer invalid 提示；未新增跨重启持久化验证。
- `android-before.log` / `android-after.log` 中 boot 哈希均为
  `583c015750ea42d6052d5b1926c8893e738625fe2a30367e0513df5cccdce550`，
  lk、lk2 均为 `cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15`。
- 主机临时 `pecm30-boe-test` 网络连接配置已删除。
- Android 完成启动的 ADB 检查返回 `1 / stopped`，观察记录保存在 `result.json`。
  随后原 PECM30 断开，USB 接入了序列号为 `PECM30OTHER00002` 的另一台
  fastboot 设备，故未继续采样，也未对另一台设备执行命令。
