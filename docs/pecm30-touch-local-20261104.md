# PECM30 NT36672C 触摸驱动：本地候选 #55

后续进展：#55已完成[控制台、实体键及外设实测](pecm30-interactive-hardware-test-20261104.md)，
该轮未启用触摸。#56已完成[触摸真机测试](pecm30-touch-test-20261104.md)：单指、双指、抬手及重新打开通过。
下文保留#55本地开发时的验证范围。

日期：2026-11-04。**本轮只做本地开发，没有启动或操作手机。**
完整 Image、DTB 和触摸模块已构建，内核为 **#55**；最新整机实测仍为 #53。
触摸驱动尚未通过真实 SPI 传输、手指操作或真机休眠恢复验证。

## 新增实现

驱动为 `linux/drivers/input/touchscreen/novatek-nt36672c-spi.c`，配置项
`CONFIG_TOUCHSCREEN_NOVATEK_NT36672C_SPI`，本地构建为模块。
保留原协议来源的 Oplus 版权及本项目署名。

| 功能 | 本地实现 |
|---|---|
| SPI 通信 | mode 0、8 bit、最高9.6 MHz；分页、写标志及读回时的一个dummy字节 |
| 芯片识别 | 匹配本机 ID 中有效的0c、72、66、03字段；不匹配时拒绝上传 |
| 固件解析 | 检查整文件校验和、NVT/MOD结束标志、版本互补字节、分区表和overlay |
| SRAM 上传 | 按分区上传，跳过保留分区；检查编码长度加1后的实际范围及控制寄存器边界 |
| 启动校验 | 配置ILM/DLM目的地址、17位长度、golden CRC；检查CRC状态、结果和固件版本 |
| 触控输入 | 十点Type B触控、坐标、接触宽度、压力扩展、报文校验、松手释放 |
| 屏幕协作 | 使用DRM panel follower，面板准备后才能启动，撤电前停止 |
| 生命周期 | 输入open/close、系统suspend/resume、shutdown，启动失败回退 |
| 复位报文恢复 | 连续四次复位特征报文后尝试重载；持续异常时限制重复重载 |

固件每次启动上传到 **SRAM**，驱动没有写设备分区或触摸flash的接口。
输入生命周期与面板/PM回调通过输入设备互斥锁串行；停止时先同步禁用IRQ，
再访问SPI或改变复位/供电，IRQ线程不获取该锁，避免等待IRQ时锁互相阻塞。

SPI传输缓冲使用堆内存；处理控制器传输长度限制，并避免下一块从保留的
0x7f写偏移开始。传输错误终止当前上传尝试，不继续写后续寄存器。
完整上传最多重试三次，全部校验通过后才开启IRQ。

## 按本机配置设备树

在已有SPI引脚组之上，新增禁用的`touchscreen@0`：

- SPI4 / CS0，0x11018000，mode 0，9.6 MHz上限。
- MISO/MOSI/CLK/CS为GPIO12/13/97/98，mux2；IRQ为GPIO14下降沿。
- 显式启用MISO的GPIO12输入缓冲；仅切换SPI mux不会自动打开IES。
- reset为GPIO43低有效；触摸尺寸1080×2400。
- `panel`引用本机BOE NT36672C原生DRM面板。
- 固件名为`tp/20041/FW_NF_NT36672C_BOE.img`。

**SPI4父节点和触摸子节点都保持disabled。**没有自动加载触摸固件或在启动时
操作触摸芯片。面板默认控制台、60 Hz默认模式和最高90 Hz模式没有改动。

真实供电轨尚未确定，因此没有填写猜测的PMIC供电phandle。驱动支持可选的
`vcc`、`iovcc`供电；未声明的供电由外部管理，不申请dummy regulator。
这项支持不等于本机供电管理完成。

## 固件来源与提取

固定厂商提交：`0322de2fcec98f0938b9475e1014eb8cb9ac64a3`。
源码`drivers/input/touchscreen/touch.c`的项目20041 BOE分支实际选择
**`FW_20041_NF_NT36672C_BOE`**，尽管日志字符串写着20001。
本轮没有按错误日志名称选择其他项目固件。

完整`touch.h`已缓存，并核验Git blob：
`67f010d18c0f2a94528ba8ece8fe0428727d01cc`，大小43,050,484字节。
提取脚本只解析目标数组的十六进制字节，不编译或执行厂商C代码；
同时检查固定固件SHA256和厂商整文件校验和，保留固件原版权/许可声明。

| 项目 | 值 |
|---|---|
| 固件文件大小 | 139,264字节 |
| NVT结束标志 | 0x20000边界，版本04 |
| 分区数 | 15；ILM、DLM、12个保留info项、1个有效header项 |
| 整文件校验和 | ff80f49a |
| SHA256 | 64a106600b48833097c9b8a1ea27c7abf71334a94a4363f9901b82d2f7f56c09 |

固件在`out/firmware/pecm30/tp/20041/`，没有加入默认initramfs。
复现提取及主机回归：

```sh
python3 scripts/extract-pecm30-touch-firmware.py out/vendor-mt6853-touch/touch.h
python3 scripts/test-nt36672c-spi.py
```

## 本地验证结果

- 完整Image、PECM30 DTB、触摸`.ko`构建和modpost通过；模块别名匹配新增compatible。
- 新增触摸绑定的`dt_binding_check`及示例编译通过。
- 原始禁用DTB检查通过；另在临时副本启用父子节点，核验全部必需属性。
  对临时副本分别加入超频、零频率、零尺寸、缺固件名、缺面板引用、错误SPI模式，
  schema均拒绝。原始DTB没有被这些检查修改。
- 对照固定版本厂商寄存器表，核验事件区、芯片ID、复位和CRC寄存器地址及dummy长度。
- 使用真实BOE固件验证解析、每个有效分区的实际SRAM字节和CRC寄存器配置。
- 对一次正常上传的全部 **776个SPI调用**逐一注入错误，确认立即返回；另检查
  CRC错误、版本不符、启动超时、ID不符及电源使能失败的回退路径。
- 覆盖不同SPI块长、读回dummy偏移、十点报文、压力高字节、边界坐标、校验失败释放，
  以及输入、面板、系统PM、shutdown和受限重载流程。
- 固件头3,000次变异、触控报文10,000组测试通过；启用AddressSanitizer、
  undefined/bounds sanitizer。
- checkpatch为0错误、0警告；`git diff --check`通过。

模拟器提供CRC状态/结果以测试驱动处理逻辑，**没有运行真实芯片的CRC引擎**，
也不能据此认定触摸可用、复位不影响显示或休眠恢复正常。

快照及原始结果位于
[`touch-local-build/`](../out/device-tests/20261104-peripherals/touch-local-build/)，
包含Image、DTB、模块、配置、源码、固件及校验清单。
没有生成新的boot镜像，没有覆盖#53实测镜像或日常artifacts。

## 后续接入条件

1. 将SPI4当前clk26m占位替换为实际时钟/门控关系，核对实际SCK。
2. 确认触摸真实供电与面板共享关系，检查reset GPIO43及工程复位命令对显示的影响。
3. 在专用临时测试镜像中加入固件和模块，启用父子节点，核对实际芯片ID和CRC启动。
4. 实测十点坐标、抬手、屏幕开关和系统休眠恢复。手势唤醒、完整ESD/显示恢复及
   长时压力测试尚未完成。

## 参考

- [厂商NT36672C驱动](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/input/touchscreen/oplus_touchscreen/Novatek/NT36672C_noflash/nvt_drivers_nt36672c_noflash.c)
- [厂商项目固件选择](https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/0322de2fcec98f0938b9475e1014eb8cb9ac64a3/drivers/input/touchscreen/touch.c)
- [原机触摸证据](../out/device-tests/20261104-peripherals/pinctrl-local-build/touch-source-evidence.json)
- [前一轮GPIO基础](pecm30-pinctrl-local-20261104.md)
