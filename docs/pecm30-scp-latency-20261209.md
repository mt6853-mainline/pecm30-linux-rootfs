# PECM30 SCP 启动延迟定位与 AP IMU 所有权隔离

## 结论与边界

2026-12-09 21:45 +08:00，已完成一次新策略实机对照：真实 SHM_INIT→RBREADY
等待从原版两次的 **108071 / 108108 ms 降到 19 ms**。真实 HS2、CCISM_DONE、
MD_STATE/READY、AT/ATI/CGMR 均通过；原生 MUX/MM 恢复后，中国移动 46000 为
registered/home/attached、实际 5gnr、SIM 正常、MD 异常 0、bearer 空。

这证明的是受控 MD/SCP 关停、进入真实 fastboot、同一镜像临时启动后的单次
所有权隔离策略验收，不是电池冷上电、普通 reboot 或开机自动基带服务的普适验收。
LTE、短信、通话和 SCP 完整电源管理不因此改为可用。没有启用蜂窝 IP/APN/IMS，
没有短信提交、拨号、刷分区、修改 NV 或切换 USB 角色。

**后续更新（23:20 +08:00）**：下文 logger/ipi_bsy 待补项是 21:45 时的历史状态。
已修正共享 GPR、提前挂 logger IRQ，并接收 legacy SENSOR INIT_DONE；新 15 文件
整合包在 boot `94a5724d-d8ee-4d35-9205-006e998676f0` 单次完整入口实测通过，
真实 RBREADY 为 17 ms、DRAM 日志 8110 字节、五邮箱全空，SCP 自行睡眠且
一次 A1/A2 后再次睡眠。MM/SIM/NR 与 AP IMU 保持正常。ring 零长度、LTE、
短信/通话和整机 suspend 仍未验收，不能把子系统睡眠当成整机电源完成。
详见[共享 GPR、服务整合与实机证据](pecm30-scp-services-20261209.md)。

## 长等待的真正来源

先用原版冻结包在 boot `b5a8d106-09b7-4c03-b310-24b904322849` 再启动一次，
取得从 SCP 启动开始的实时 TCM 日志。以下时间是 SCP 自己的启动时间：

| SCP 时间 | 事件 |
|---|---|
| 0.146 s | 开始 BMI160 SPI2 探测 |
| 49.217 s | BMI160 自动检测失败，ID=00 |
| 49.218 s 左右 | 后续 LSM6DSM 探测 |
| 86.070 s | 开始 LSM6DSO SPI2 探测 |
| 122.933 s | LSM6DSO 检测失败，ID=0 |
| 122.938 s | 后续 sarModemStart 才运行 |
| 122.943 s | Logger 初始化结束 |
| 122.944 s | CCCI 回复发出 |

固定 TCM 的 IDA 解码确认 SPI 轮询在 `0x19e16` 设置 10000001 次上限，
`0x19e1e..0x19e28` 轮询控制器完成位。对应运行结构记录 controller=2、
SCP 本地地址 `0x7002c000`。这是串行硬件探测超时挡住后续初始化，不是凭 PC
不变猜测死机，也不是 NVRAM 读取缓慢。SHM 在 SCP 启动十余秒后发送，剩余等待
因而约为 108 秒。

本机 IMU 已由 AP `11012000.spi` 上的 `st_lsm6dsx_spi` 驱动接管。GPIO24..27
仍保持 AP SPI2 复用，未切给 SCP，也未额外保 AP SPI2 时钟。SCP 本地控制器
不能只因编号相同就当成 AP 控制器。原版对照的 SPI2 runtime PM 也是 auto。

## 修复：不向 SCP 声明 AP 已拥有的 IMU

未修改固件指令、原厂配置原件或分区。固定固件的配置读取代码
`0x49e30..0x49e80` 从 region-info `+0x48` 取 sensor_data_addr，将 `0x2334`
字节复制到 TCM `0xb1da4`。配置以 `0x37847857` 开头，包含 8 个 `0x40c`
字节分组，首组 type=1，前三个驱动 ID 为 6/4/2。找不到所请求的组/驱动时，
现有应用会通过 get_cust_acc_hw fail 路径正常退出。

新增 `ap_owns_imu=1` 是显式 opt-in，默认关闭。启用时必须先通过固定序列号、
两项板级 compatible、5 MiB no-map SCP 保留区和 AP IMU 已绑定等检查；只允许
已验证的 stage5/reset1、固定固件及 staging 地址组合。SCP 保持 reset 时：

1. 将 `0x97f00000` 的原配置复制到保留 RAM 中的私有副本 `0x97f10000`。
2. 私有副本仅将 offset4 的 IMU group type 从 1 改为 0，其他 9008 字节保持原样。
3. 逐 word 校验副本及原件，并将 TCM/staging 两个 region-info 指针改指副本。
4. 两指针均读回通过才置 sensor_policy_ready；失败不释放 SCP，指针写入失败则回滚。

启动入口显式使用 `--ap-owned-imu`，必须读回 ap_owns_imu=Y 和
sensor_policy_ready=Y，才继续 MD 启动。原有真实 RBREADY 门禁、单次 SHM、
异步接收及超时清理不变，没有伪造回复或抢先写 CCISM_DONE。

## 实机结果

镜像仍为 `out/pecm30-lte-reference-20261209/safe-lk-full-md/boot-rootfs-safe-lk-full-md-20261209.img`，
SHA256 `01551cb379444084b8987acf5dcb109314b0cc2522d812e373380b88a1e83e02`。
新 boot 为 `b2893448-7774-4b8c-9d12-790483887f42`，WLAN SSH/ACM 正常。

内核时序：

```text
 64.493133s  AP owns IMU；私有配置已逐 word 读回，原件不变
 79.481594s  真实 HS2 control packet
 79.570671s  本 boot 唯一一笔 SHM_INIT sent
 79.589697s  async SHM_INIT result=0 elapsed=19ms consumed=1
 80.349770s  MD_STATE/READY sent，value=2
 80.359085s  MD_STATE consumed=1
```

新 SCP 日志在 0.146–0.147 s 即经缺少 IMU 配置的正常退出路径跳过各候选，
0.151 s 进入 sarModemStart；不再发生三次 SPI 超时。Logger 在 1.047 s 超时
结束，仍是未处理的独立项。启动 unit 用时 32.239 s 正常退出 0；这不是整机
从上电到驻网的时间，也不是 SHM 等待时间。

现场只读快照进一步确认：原配置与上一 boot 的 9012 字节完全相同；私有副本
只在 byte offset4 不同；TCM/staging 指针均为 `0x97f10000`；固件真正复制到
TCM 的配置与私有副本逐字节相同。不是仅看到参数变为 Y 就推断生效。

AP 陀螺仪 raw 读数正常。加速度计初次 direct read 为 EBUSY，确认是桌面的
iio-sensor-proxy 已开启 IIO buffer，而非硬件故障；短暂释放该用户态消费者后，
三组加速度/陀螺仪三轴 raw 均成功读取，随后恢复 proxy 为 active。
本次只确认未破坏 AP 采样，没有重复人工姿态/方向验收。

最后恢复原生 n_gsm/MUX 和 MM，SIM 对象正常、NR 驻网通过。两份蜂窝 profile
均 autoconnect=no，DPMAIF/ccmni0 不存在、bearer 空，默认路由仍只有 WLAN。

## 冻结包、测试与剩余项

设备新包为 `/var/lib/pecm30-scp-ownership-20261209/verified-start-ap-imu/`，
主机副本为 `artifacts/pecm30-scp-ownership-20261209/verified-start-ap-imu-pack/`。
13 文件均有 pins.json；与原版只差 scp-pwr2.ko 和两个显式启动脚本。
模块 SHA256 为 `246b333ff7f58721e60b1c7401448a2ddb3a915f2bccee7f45a5e6e2fbf11541`。
原版冻结包、固件 payload 及其 pins 均未覆盖，回退仍需受控关停/交接，不在
现有 MUX 上直接重用 raw AT 或复位 SCP。

W=1 模块构建、24 项策略实际 C 检查、89 项握手实际 C 检查及 49 项 Python
测试通过。测试覆盖原件不写、单 word 差异、读回、分配失败、指针回滚、身份
冲突、显式开关、失败门禁、单次启动及取消清理。新快照读取器首版曾因未对齐
Device-memory memcpy SIGBUS；已改为先按 64 字节对齐复制到普通 RAM，随后
原版 240 s 和新策略 180 s 采样均退出 0，未将旧失败样本改写为成功。

仍有两个原版已存在的 SCP 缺口：mailbox3 logger INIT 未完成导致 ipi_bsy，
以及 CCCI ring7 长度 0、18 字节写入失败。原版与新策略日志都已复核，不能
归因于本次隔离，也不能因 NR 注册成功就称这些路径或 SCP 睡眠已经补齐。
没有清整邮箱、伪造 logger ACK 或猜测 ring 布局写内存。后续应先按原厂实现
补 logger 的持久处理，再单独核对 ring7 的配置/消费者与 LTE 业务关系。

根因证据位于 `artifacts/pecm30-scp-latency-20261209/`；新包、交接、unit 日志、
现场内存和恢复驻网证据位于 `artifacts/pecm30-scp-ownership-20261209/`。
其中旧 Android 共享日志残留不作为本 boot 的时序证据，结论使用新 boot 的
TCM 发布游标和内核接收结果。各目录使用独立 SHA256SUMS，不覆盖历史清单。
