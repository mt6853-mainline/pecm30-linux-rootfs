# PECM30 蓝牙基础链路实测（2026-11-18）

**结论：蓝牙基础链路实机验收通过，但不等于完整蓝牙日常功能已完成。**
RF校准、FUNC_CTRL、HCI初始化、连续3次关闭/开启、BLE被动扫描及扫描后版本查询均通过。
工厂唯一地址配置、配对、ACL数据传输、蓝牙音频及系统休眠恢复仍待完成或验证。
总表见[硬件适配状态](../HARDWARE_STATUS.md)，协议细节见
[长期调试记录](../reference/notes/bt-bringup-state.md)。

## 测试基线

| 项目 | 本次记录 |
|---|---|
| 设备 | OPPO A53 5G，PECM30 / OP4E49，MT6853；A-die为MT6631 |
| ADB / fastboot序列号 | `PECM30TEST000001`；VID:PID随启动模式变化，不作为固定身份 |
| 内核 | `7.3.0-00055-g3eb8974ab7f6-dirty #187`，构建时间2026-11-18 20:42:06 CST |
| 源码 | `linux/`，分支`mt6853-v7.3`，HEAD `3eb8974ab7f6922bee57c5ae2d9df03eca6fcabc`及本地未提交修正 |
| 镜像 | `artifacts/boot-mainline.img`，仅通过`fastboot boot`临时启动，未刷分区 |
| 镜像SHA256 | `6c447e2cf1d8b6f59501f4ca7885d8350a5f5efe63d94e09f07ecb5452f3acbe` |
| 测试工具 | 官方BlueZ 5.79静态AArch64版`hciconfig` / `hcitool`，不依赖蓝牙守护进程 |
| 固件 | 本机提取的`reference/device-firmware/live/`，MCU patch版本`211124...`，不是较旧的OFP `210415...` |

镜像路径会被后续构建覆盖，复测前应校验哈希。当前工作区还含显示/电源等其他改动；
本次蓝牙专项测试不能作为它们全部经过整机回归的依据。

## 已通过的实机验证

| 验证项 | 结果 | 证据 |
|---|---|---|
| MCU patch与RF校准 | PDA目标`0x0001c000`；收到558字节WMT响应，结果字节为1，内核确认`RF calibration completed` | [初次启动及完整dmesg](../device-info/bt-20261118-long-calibration/live-checksum-boot.log) |
| 蓝牙FUNC_CTRL | 收到成功响应，内核确认`CONNSYS Bluetooth function enabled successfully!` | 同上 |
| HCI初始化 | 官方`hciconfig hci0 up`返回0；`hci0 UP RUNNING`，`hcitool dev`列出控制器 | 同上 |
| 连续关闭 / 开启 | 3次`hciconfig hci0 down` / `up`全部通过，最终验收PASS | [重开验收记录](../device-info/bt-20261118-long-calibration/live-checksum-reopen.log) |
| BLE被动扫描 | 8秒扫描退出码0，输出336行，收到实际广播 | [扫描后状态](../device-info/bt-20261118-long-calibration/checksum-le-scan.txt) |
| 扫描后收发 | HCI/LMP版本5.2查询成功；仍为UP RUNNING；RX/TX统计错误均为0，dmesg传输错误计数为0 | 同上 |

336是扫描输出行数，包含重复广播及标题，不表示336台唯一设备。证据摘要不包含周边设备地址。
重开记录为同一次#187启动内的`--direct`测试，其日志明确标记“现有内核，镜像未独立验证”；
不能只凭direct日志中的本地镜像哈希，就断言手机运行的是该文件。应结合初次临时启动记录
与内核版本一起核对。本次没有重新回归显示、触摸、GPU或其他外设。

## 关键修复与历史失败

1. **PDA patch地址错误。**从本机`wmt_launcher`及`wmt_drv.ko`的IDA分析确认：
   header偏移24的`11 c0 01 00`需要屏蔽低字节，目标为`0x0001c000`，不是0。
   固件28字节头之后还有2字节checksum，真正payload从偏移30开始。
2. **校准长响应导致SKB越界。**#183已收到成功结果及校准数据，但旧代码用HCI的8位
   `plen`分配558字节WMT响应，发生`skb_over_panic`，杀死RX worker；后续超时不是RF失败。
   修复为按真实STP长度分配、检查tailroom，内部不再伪造HCI事件头，并按WMT的16位长度解析。
3. **HCI发送未支持命令。**固件LMP特征声明同步训练，但supported commands第31字节为0；
   `0x0c77`实际返回Unknown HCI Command。初始化补充第31字节bit7检查，不屏蔽其他扩展能力。
4. **重开后的STP错误同步。**旧接收路径未检查full-set头校验和，把`89 04 0e 06`误当成
   长度1038的头，吞掉后续重传。增加头校验，并让H4错误继续走帧消费/ACK路径；#187三次重开通过。

保留的失败日志与分析入口：

- [#183长响应溢出](../device-info/bt-20261118-long-calibration/dmesg-full.txt)
- [#184校准与FUNC_CTRL成功、HCI仍失败](../device-info/bt-20261118-long-calibration/live-fixed-rx.log)
- [不支持0x0c77的HCI抓包](../device-info/bt-20261118-long-calibration/hci-init-monitor.txt)
- [#186重开失步及误认的STP头](../device-info/bt-20261118-long-calibration/h4-recovery-cycles.txt)
- [BTIF / WMT历史分析](../reference/notes/btif-wmt-findings.md)

这些历史失败已由后续#187结果取代，但原始证据不删除。

## 复现与验收

以下命令在项目根目录执行。需要已配置的AArch64交叉编译器、打包工具，以及主机ADB、
fastboot和Python libusb环境。只操作指定手机，不使用flash命令。

```sh
python3 scripts/test-mt6853-bluetooth.py
python3 scripts/test-pecm30-live-verification.py
./scripts/build-pecm30-boot.sh
sha256sum artifacts/boot-mainline.img
python3 scripts/test-consys-live.py --force-reboot --console-serial '' --keep-running --wait-timeout 180
```

构建会生成新的产物，构建编号及哈希不保证与历史#187逐字节一致。
自动验收包括校准、FUNC_CTRL、HCI开启、3次重开、UP RUNNING、设备列表和内核传输错误检查；
缺少命令完成标记、超时或任一门槛失败均返回非零。最新日志为`artifacts/test-consys-live.log`，
该文件会被下一次运行覆盖；重要记录应另存至`device-info/`，长期分析留在`reference/notes/`。

若手机已经在fastboot，也可手动临时启动：

```sh
fastboot -s PECM30TEST000001 boot artifacts/boot-mainline.img
python3 scripts/pecm30-console.py --serial '' --cmd 'uname -a; hciconfig hci0; hcitool dev'
```

LK未传真实序列号时，mainline USB gadget使用`PECM30-<boot UUID>`，每次启动可能不同。
`--console-serial ''`只允许唯一的mainline产品名匹配，自动验收还检查DT兼容串`oppo,pecm30`。
旧占位USB序列号`0123456789ABCDEF`、本机ADB序列号和蓝牙BD_ADDR是不同身份，不可混用。
有多个同名gadget时必须使用本次实际序列号，不得取第一个设备。自动验收不包含BLE扫描；
可在已确认身份的手机shell中另做以下测试，扫描后继续核对状态和dmesg：

```sh
timeout -s INT 8 hcitool -i hci0 lescan --passive
hciconfig hci0 -a
hcitool dev
```

## 本地验证与来源

- 生产C函数抽取测试以ASan/UBSan覆盖STP编码、CRC、分片、序号回绕、558字节校准响应、
  越界拒绝、同步训练能力检查及STP/H4恢复；它不模拟真实RF硬件或完整H4实现。
- 10项主机验收脚本测试通过；最终内核构建无编译警告/错误；相关源码`git diff --check`通过。
  构建日志为`out/bt-stp-checksum-build.log`，硬件成功必须以独立实机记录为准。
- 原厂文件取自本机；参考源码为用户的OPPO MT6853 `android-12`树
  `reference/oppo-kernel-mt6853/`。IDA地址、固件哈希和顺序依据见长期调试记录。
- BlueZ使用kernel.org官方包，来源、校验和与构建方法见[工具说明](../reference/notes/bluez-tools.md)。
  未使用他人设备固件；不再用曾将HCIDEVUP失败误报为退出码0的本地简化`hciconfig.c`进行验收。

## 剩余事项

当前BD_ADDR为固件默认值`00:00:46:67:61:01`，尚未配置并核实本机工厂唯一地址，不能原样发布。
配对、ACL数据、音频、CONNSYS完整断电恢复、系统suspend/resume和长时稳定性均需另行验证；
本次蓝牙成功也不证明Wi-Fi可用。测试结束时设备留在临时mainline，该描述仅是11月18日的
记录，不是实时连接状态。
