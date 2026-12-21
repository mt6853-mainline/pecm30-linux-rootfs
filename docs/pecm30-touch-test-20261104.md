# PECM30 #56 触摸真机测试

2026-11-04，PECM30 / OP4E49（`PECM30TEST000001`）已完成触摸短时实测。
使用 `fastboot boot` 临时启动 #56，并在 RAM 中热加载诊断模块。没有刷写分区。
**单指、双指、坐标与抬手、关闭后重新打开已验证；真实十指和系统休眠尚未验证。**

## 实测结果

两轮均由用户实际点按、滑动；采集工具只读取 evdev，没有注入输入。

| 项目 | 1 MHz诊断配置 | 9.6 MHz上限配置 |
|---|---|---|
| 有效帧 | 559 | 542 |
| 接触 / 抬手 | 13 / 13 | 12 / 12 |
| 最大同时触点 | 2 | 2 |
| 实测X范围 | 21–1021 | 43–1071 |
| 实测Y范围 | 35–2385 | 23–2378 |
| 退出时残留触点 | 0 | 0 |
| SYN_DROPPED / 坐标越界 | 无 / 无 | 无 / 无 |

两轮共1101帧、25次接触，均有对应抬手。用户在原速率测试后确认控制台正常。
输入坐标范围为X=0–1079、Y=0–2399；这些操作没有覆盖每一个边缘像素。

打开evdev成功前，驱动已完成芯片ID掩码匹配、真实固件SRAM上传、芯片CRC状态及
ILM/DLM结果校验、固件版本检查。因此本轮超出了“设备已注册”的验证范围。
后续再关闭、重新打开evdev，启动成功，并观察5秒空闲，无误触。
该空闲检查的采集器退出码为1，因为其成功条件要求有接触；它不表示重新启动失败。

最终SPI设备统计为errors=0、timedout=0。boot、lk、lk2哈希与原始基线一致，
没有挂载手机存储。诊断模块是外部模块，产生预期的out-of-tree taint。

## 本轮修正

1. 补齐SPI真实时钟链：MAINPLL÷20 → SPI选择器 → INFRACFG SPI4门控。
   实机读到源时钟109.2 MHz。首个诊断DTB漏启用APMIXEDSYS，导致源频率为0；
   后续DTB已修正。共享MAINPLL/UNIVPLL/MSDCPLL仅注册实时频率读取接口。
2. 按原机active pinctrl与厂商power_control顺序，在工程SPI复位前释放GPIO43。
   电源使能失败时仍将reset拉回有效状态；本地主机故障注入回归通过。
3. 增加片选建立时间250 ns。厂商配置为25个源时钟周期，在109.2 MHz下约229 ns，
   板级使用250 ns。仅恢复PLL和调整reset顺序时，ID仍为全ff；加入建立时间后，
   1 MHz及9.6 MHz上限配置均成功启动并输出真实手指事件。

9.6 MHz是配置上限。依据控制器整数分频计算，当前实际SCK约9.1 MHz，
没有使用示波器测量。门控表逐项与厂商固定提交
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3` 交叉核对。

供应轨继续继承LK/面板共享供电，没有填写猜测的PMIC供电引用。
真实掉电恢复、面板电源周期、系统suspend、手势唤醒、十指和长时压力另测。
默认源码DTS仍禁用触摸；本轮仅在专用DTB启用相关节点。

## 镜像与复现范围

真实启动并完成热加载测试的基础镜像：
[`ram-06-touch-pll/boot.img`](../out/device-tests/20261104-peripherals/ram-06-touch-pll/boot.img)，
SHA256 `6228a551d006300ab1c7b5abefcffb0b3ee730dd6aa06655af7fe329925e6a15`。
**该基础镜像本身不包含全部最终修正，需结合日志中的RAM诊断模块复现。**

已将reset修正及250 ns板级属性打包到新的
[`ram-07-touch-cs/boot.img`](../out/device-tests/20261104-peripherals/ram-07-touch-cs/boot.img)，
SHA256 `653ad799d6e1f833643f48577a9f290c880a1c6aa11915e39635dc2b59523838`。
**这个合并修正后的镜像尚未再次启动。**其Image仍为#56，触摸为模块，建立USB shell后加载：

```sh
insmod /bin/clk-mt6853-gpu.ko
insmod /bin/novatek-nt36672c-spi.ko
/bin/pecm30-touch-watch 120
```

保留原生DRM正常控制台，默认60 Hz、最高90 Hz，GPU禁用，不自动显示测试图。
固件只上传SRAM。测试镜像有1200秒硬件看门狗返回期限，未覆盖日常镜像。

本地Image/DTB/模块构建通过；时钟绑定和专用DTB定向schema检查通过。
触摸协议及生命周期主机回归通过，包括3000次固件头变异、10000组报文及776处SPI故障注入。
checkpatch为0错误、0警告，strict额外报告12条原有缩进CHECK。

## 原始记录

[`ram-06-touch-pll/`](../out/device-tests/20261104-peripherals/ram-06-touch-pll/)：

- `fastboot-boot.log`、`boot-session.json`、`touch-start.log`
- `touch-reset-hotload.log`、`touch-slow-hotload.log`、`touch-native-hotload.log`
- `touch-slow-events.log`、`touch-native-events.log`、`touch-reopen.log`
- `slow-probe/`、`native-timing-probe/`：实际加载的模块及源码
- `validation-state.json`、`final-hardware.log`、`return-to-android.log`
- `poweroff-state.json`、`android-poweroff.log`

测试后通过已核对的硬件看门狗返回Android，确认型号和启动完成后于16:07:04执行
关机，命令返回0。用户确认显示充电画面，主机未再检测到目标USB接口：已退出Android进入关机充电模式，
没有据此声称USB供电下已完全断电。详见 `poweroff-state.json`。
