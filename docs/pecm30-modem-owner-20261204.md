# PECM30 基带：首次 ROM 启动路径与资源持有层

日期：2026-12-04。承接 [BROM 只读实测](pecm30-modem-brom-20261204.md)。

## 结论

**确认当前 fastboot 直跳实现缺少原厂唤醒/等待 iothread 的交接；完成默认
不接入启动链的冷态供电/源时钟资源 helper，并通过主机故障注入和 ARM64
内核 API 编译。尚未修复实机 BROM 启动，蜂窝仍不可用。**

不是再次推测某一条电源轨损坏，也没有因为预加载成功就尝试 release。
本轮只通过 WLAN SSH 读状态和 15 项既有 AP 白名单寄存器，没有重新发送
SMC、加载模块、调整电压、启停供电/时钟、切换 USB role、重启或刷分区。
证据目录为 `artifacts/pecm30-modem-owner-20261204/`。

## 1. 修正 LK 函数边界，找到真正调用者

IDA 对此前候选 `0x4c41c96e` 的自动函数识别漏掉前十字节；真实入口为
`0x4c41c964`，先执行：

```text
SUB.W R3, R0, #8
CMP R0, #2
IT NE
CMPNE R3, #1
```

这解释了此前看似使用“继承 flags”的 BLS：flags 实际由函数自己的
boot-mode 条件计算得到。之后在 mode 2、8、9 或 load 标志非零时走
off 分支；其余满足条件的路径配置源时钟、上 MD MTCMOS，最后调用
`0x8200040b / request 6 / command 1`。

对原始 Thumb BL/B.W 编码扫描并交叉检查反汇编，找到真实调用点
`0x4c42fc8c → 0x4c41c964`。它位于 **iothread** `0x4c42fb50`，不是
fastboot 的预加载函数。LK 主函数 `0x4c42994c` 经 GOT slot
`0x4c533ff8` 将该函数作为线程入口创建。

相关证据：`lk_release_correct_entry.json`、`lk_release_callchain.json`、
`lk_init_thread.json`，完整数据库为 `lk-boot-chain.i64`。只有 IDB 中的
函数定义/分析发生变化，没有 patch 任何 LK 二进制字节。

## 2. fastboot 预加载与 ROM release 被事件门隔开

两条路径明确分开：

| 阶段 | 已核对的调用关系 |
| --- | --- |
| fastboot 取得 radio version | `fastboot_init` 中 `0x4c42f510 → 0x4c42ead4 → 0x4c442c20 → 0x4c45ab38`，加载镜像/建立记录后返回 |
| 原厂启动交接 | `0x4c42bfc2` 或解压路径 `0x4c42e91a` signal 同一 iothread 启动事件，然后等待完成事件 |
| iothread | 等待启动事件后执行加载/跳过重复加载、首次 ROM release 等准备，再 signal 完成事件 |
| 当前直跳 | `cmd_boot` 在 `0x4c4309d0` 提前进入 `0x4c4abc10` helper，复制 Image/ramdisk/DTB 后直接交给 ATF；没有上述 signal/wait |

启动事件通过 GOT `0x4c533d84` 指向 `0x4c6680b8`；完成事件经 GOT
`0x4c533c08` 指向 `0x4c66809c`。不是把 USB 传输自己的 event 误当成
modem 初始化事件。`lk_event_signal_complete.json` 另保存整个已导入
payload 的直接 BL/B.W event_signal 调用点枚举；间接调用不能仅凭该扫描
宣称不存在。

另从与前次实机 LK 散列一致的本地镜像提取实际 256 字节 helper，按
32 位 ARM/Thumb 重新核对全部调用。与原厂镜像的差异严格只有既有的
8 字节 hook 和 256 字节 helper，未新建或刷写修改版 LK。末尾调用的
实际地址是 `0x4c43e0fc`，它发送 CPU 交接用 `0x82000115`，不是 CCCI
首次 ROM 请求；没有把脚本旧注释中的地址当作反汇编结论。
证据为 `direct-helper-identity.json`、`direct-helper-disassembly.json` 和
`direct-helper-wrappers.json`。本轮未为此重新读取设备 LK 分区。

**已证明的是直跳实现漏掉原厂交接，不是实测证明 BROM 从未执行过。**
当前四项 BROM flags 为零，与该缺口相符，但没有本轮 LK 线程运行日志或
修复后 BROM PASS 对照，不能把静态调用关系冒充已经完成的根因闭环。
也不能直接回到已离开的 LK 上下文调用线程函数，或为了验证而刷写 LK。

## 3. 进一步确认 kernel release 的额外风险

本机 ATF 的 kernel command 0 不止写 `0x20000024=1`：随后还读
`0x20000070`、`0x20000074` 和 `0x20000024`。LK command 1 则写 release
并设置返回字。二者虽然都写同一 release 寄存器，**并不完全等价**；不能
假定未完成首次 BROM、未确认 MD 总线可访问时，kernel command 0 也安全。

LK 的 remap setters 与锁定请求也已进一步反编译；Linux dispatcher 不开放
同一组 LK 设置接口。静态看到镜像预加载和 remap 代码，不等于实机已核验
当前 remap/EMI MPU 完整状态，也不授权重新配置它们。
证据为 `atf_mpu_remap_dispatch.json`，本轮未实际调用这些接口。

## 4. 新资源层：只允许已确认的 cold/off 状态

新增 `linux/drivers/pmdomain/mediatek/mt6853-md-resources.h`，供后续明确的
MD owner 使用；没有接入 Kconfig、Makefile、正式 DTS 或任何开机服务。
它不是可自动加载的驱动，也没有提供 sysfs/devmem/任意 SMC 接口。

### 资源引用与供电顺序

必须由消费者 DT 显式提供全部 supply 属性，使用 optional get 的
“缺失即失败”语义，拒绝 dummy/global fallback 和重复 provider。使用手工
get/put，不注册会在 probe 失败时自动释放故障资源的 devm 清理动作。

| helper 名称 / 次序 | PECM30 后续应绑定的真实 provider | 已记录启动电压 |
| --- | --- | --- |
| vsram-md / 先 | SPMI S3 vbuck4，当前名 vproc_gpu | 825000 µV |
| vmodem / 次 | SPMI S3 vbuck1，当前名 vproc_vpu | 825000 µV |
| vrfdig / 后 | MT6359P buck_vpu，当前名 vpu | 700000 µV |

**本轮没有实际新增/部署这些 supply 连接。** helper 的实际 phandle 映射仍须
在 owner/DTS 集成时核验；它不按 Linux regulator-name 猜接线。

准备前检查 MD cold/off、reset、buck isolation 和两组 bus protection；
当前实机继承的 ON 状态会在任何供电/时钟写入前被拒绝。三条 rail 的当前
电压须与 owner 提供的已审计启动值完全一致，启用私有引用后再读一次。
不主动调压，不读写 PMIC 全寄存器，不把 775 mV 的 S3 vbuck3 当 VMODEM。

这只实现启动资源持有和电压不符时拒绝：没有电压投票/DVFS、硬件调压
所有权握手或持续电压监控，不能据此允许其他控制器同时调节 MD 电压。

### AP 源时钟与回滚

持有全部供电后，按原厂外层顺序设置 TOP mode bits 8/9、INFRACFG
MD_SRCCLKENA 低八位 `0x21`、SPM source-clock bit21；SPM 写操作前带
`0x0b160001` 保护 key。仅更新指定字段并读回，不改变 AXI/DPMAIF parent、
PLL 频率或 CCIF gate，也不修改 MD 的 ON/reset/protection。
ATF clock-request、flight mode、CCF 引用和它们的跨阶段所有权尚未实现。

在任何写入前保存三个字段；即使 update 返回错误，也将该字段计为
“可能已写”，只在重新确认 cold/off 后反序恢复。恢复保留其他 bit 和原来
已打开的字段；SPM 全局写使能 key 按既有驱动约定不恢复成任意旧值。

正常归还或错误回滚都先确认 MD off，再恢复源字段，最后按
VRFDIG → VMODEM → VSRAM_MD 归还自己真正获得的 enable 引用，不对继承引用
调用 disable。不使用会暗中批量回滚的 bulk enable。

恢复失败、未知第三种字段状态或供电 disable 失败会锁止；保留尚未归还的
引用，后续 prepare/unprepare/put 均拒绝，不自动重试或继续“清理”。MD
仍 ON 时普通 unprepare 返回 busy 并保留全部资源。将来的 owner 必须同时
解决并发、故障后的设备对象寿命、禁止不安全的 unbind/module unload，
不能在故障锁止后丢弃 resources 结构就返回普通 probe 错误。

## 5. 验证与实机收尾

新增 `scripts/test-pecm30-modem-resources.py`、实际 helper 的 C 测试与一个
只编译、不注册/执行的 kernel API 检查源。

- 3 项 Python 测试通过；实际 C helper 127 项场景检查，包括 24 个准备与
  28 个归还访问位置的错误注入、错误返回时写入已生效、读回不符、供电
  后电压变化、倒序归还、原有引用不变、原有字段/其他 bit 保留及故障锁止。
- 对实际 power helper 上电后尝试归还资源会被拒绝；正常下电后才成功归还。
- #303 独立 kbuild 副本中，ARM64 `W=1` 编译检查通过，无新 boot Image
  或可加载模块，没有修改/部署 #303/#304 内核产物。
- 平台 12 项、BROM 9 项回归通过；不重放已经执行过的一次性 SMC。

测试通过不代表实际 PMIC 总线错误、电气时序、regulator core、并发、ATF
或 BROM 已通过；C 模型只替换 API 并验证真实 helper 的分支与调用顺序。

收尾实机仍为 #303、同一 boot ID、systemd running、零失败服务、八核
online、tainted=4096。WLAN SSH 正常，**UDC 本轮读到 not attached**，
没有将上一轮 configured 写成此次结果，也没有擅自切换角色修复连接。
15 项 AP 寄存器与上一轮一致，仍是 MD ON、源请求未配置；VRFDIG off 沿用
前轮供电读取，本轮没有重新采集或操作它。

## 后续门禁

12-04 后续已验证 Linux 不开放旧 EMI READ，AP remap 窗口只读取得全零但
安全配置仍不可判定，并用 ATF log 证实 kernel dispatcher 拒绝；详见
[remap/MPU 与阶段限制](pecm30-modem-memory-20261204.md)。未放行 MD 启动。

1. 核验首次 ROM release 前的 remap/MPU、预加载新鲜度及完整资源/总线可达性；
   不以当前冷态 helper 接管 ON 状态。
2. 完成独立的首次 BROM owner 和有证据的安全失败策略；不能绕过门禁试调
   kernel command 0、LK command 1 或关闭继承电源。
3. BROM PASS、所有权交接后才组合冷态资源、domain 与 CCIF/HS1/HS2。
   NV/FS/RPC、SIM、注册和蜂窝业务仍分别后续验收。
