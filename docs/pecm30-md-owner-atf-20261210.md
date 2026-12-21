# PECM30：持久资源 owner 的 ATF 时钟请求契约

## 状态与验收边界

后续已完成一次真实owner API get/put：SPM0x40→0x51→0x40、on/off1、原厂on/off/ACK
各返回-16但硬件REQ/ACK及归还成功，原owner/进程保留、释放后正常MM收发通过。见
[真实源时钟验收](pecm30-source-clock-real-20261210.md)。以下“尚未实机请求”是历史阶段，
不能作为当前状态；完整功耗/异常恢复和transport逐次请求仍未完成。

后续已完整打包，首次实机租约、自动启动及LTE/NR往返通过，当前boot为
`5521dcea-a22d-451d-85cf-b0f0ea8f848a`，见[实机验收](pecm30-md-owner-live-validation-20261210.md)。
ATF时钟请求仍未实机发起或验收。以下记录本地v6阶段，保留原证据边界。

这是持久供电/CCF owner 的第二版本地候选，不替换已保留的第一版。
源码位于 `out/pecm30-md-owner-atf-20261210/module/`，三个 ARM64 模块以
`W=1` 构建通过，专项 7 项测试通过；**未上传、未加载、未发起实机时钟请求**。
第一版仅 constructor 无启用 get/put 已实测，不能将其作为本版租约或恢复证据。

此前实机基线仍为 serial `PECM30TEST000001`、boot
`0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f` / #303，MD `5b154988`、SCP
`a064a13f`、bundle `2cb1f812`。LTE-only 驻网及恢复全 RAT 后 NR 驻网已通过，
但当前版 LTE 数据面、自然失网恢复、完整异常恢复、SA/NSA 和跨覆盖仍未验收。
本次本地构建不更新这些实机结论；没有短信、拨号或蜂窝 IP 测试。

## 原厂 ATF 返回值不能单独判断是否生效

只读分析本机原始 BL31，未修改固件指令。其 SHA256 为
`9142faa840bea2d219632a646520f4c1f24465e612b767cf79ad5494fc0172d2`。
同一 boot 读取 tee1 身份：5242880 字节，SHA256
`f6da588790ea343b2cd9bdfe3f757be1f7e33d67576b44e422ab24d53b2c286d`。

- CCCI dispatcher `0x4ce16df4` 的 case 5 仅接受 1–9，否则返回 `-16`。
- 时钟子 dispatcher `0x4ce17e04`：子命令 0 请求开/关，1 查询 ACK，2 查询等待时间。
- 注册表 `0x4ce36f80` 的回调 `0x4ce1f62c` 在安全锁内修改 SPM
  `0x10006430` bit 0；请求成功返回 0，ACK 成功也返回 0。
- 因而成功的请求和 ACK 也会被外层转换成 `-16`。不能据此断言没有副作用，
  更不能盲目重试请求。原厂请求→等待约 3 ms→查询 ACK 的顺序有 vendor 源码依据。

读回 SPM 寄存器为 `0x40`，REQ bit 0 和 ACK bit 4 均清零；这只是请求前快照，
不是实机握手成功证明。完整反编译与身份记录保存在
`artifacts/pecm30-md-owner-atf-20261210/own-atf-clock-contract.json` 和
`artifacts/pecm30-md-owner-atf-20261210/live-tee-identity.txt`。

## 本地候选实现

- ATF 请求状态、私有使用计数、原始返回值和失败状态由独立 owner 持有，
  不再随 MD 客户端卸载丢失。成功需要硬件 REQ/ACK 见证，不直接写该 SPM 寄存器。
- 继承的外部 REQ 拒绝接管或清除；嵌套引用不重复发请求。释放失败保留状态，
  不盲目重复关请求；遗留请求仅在无客户端、MD 完整 off/isolation/protection、
  双 SCP reset 门禁全部成立后才允许处理。
- 运行期 CCIF doorbell 集中到同一写入口；取时钟失败不写 doorbell，释放失败
  阻止后续发布，延迟发送保留 pending。`md_src_lock_en` 默认仍为 0，改为只读参数，
  未将实验握手默认开启。
- owner 申请租约后、启动未完成、客户端退出或源请求故障时持有 wakeup source；
  HS2 成功且服务线程创建后才标记 ready。每世代仅一次 ready，detach 后不得重新
  标记同世代 ready。PM 自旋锁/noirq 路径只读取非睡眠 busy 门禁，不调用互斥锁或 SMC。
- DPMAIF 在父设备锁内检查真实 MD 驱动已处于 `MODULE_STATE_LIVE` 并取得引用；
  保留 DPMAIF→MD→owner 依赖链和原有 DMA 停止失败留存策略。MD 禁止 sysfs unbind。
  这不是已完成 NM/bearer/数据业务协调，也没有加载 DPMAIF 或进行数据测试。

## 本地验证

`scripts/test-pecm30-md-owner-atf.py` 的 7 项测试通过，实际 C 覆盖包括：

- 104 个 owner 场景、127 个既有资源检查及 47 个归还状态检查。
- 13 个 ATF 契约/故障/ready-detach-wakeup 场景；模拟成功仍返回 `-16`。
- 16 个 CCIF 发布场景和 8 个 DPMAIF 父引用场景。
- 77 个既有 IRQ/worker/PM 场景及 3 个源时钟故障门禁场景。

这些是 ASan/UBSan 下运行的真实 C 提取测试，不是硬件操作次数。
完整离线回归另通过 43 套件、262 项 Python 测试，记录为
`artifacts/pecm30-md-owner-atf-20261210/full-regression-v6.log`，SHA256
`48c36a4472240d10d96900ba9f63e29d3b1a10f4f245c8bb33965e615ea17cc5`。
早期测试缩进错误及缺少 `linux/device.h` 导致的构建失败日志原样保留；修正后的
证据分别为 `tests-v6.log`、`build-v6.log`，没有忽略 undefined 符号或降低 warning 设置。

构建命令：

```sh
make -C linux O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
  W=1 M="$PWD/out/pecm30-md-owner-atf-20261210/module" -j4 modules
```

| v6 本地产物 | SHA256 |
| --- | --- |
| owner 模块 | `00abea5f1baa3e2e543ba0c679741ec0ec64aeb64bec059087e78ddc71cbfb15` |
| MD 候选模块 | `fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a` |
| DPMAIF 候选模块 | `eacbcffa6773bb12e8d035ed173d56ec6f102ff6b6af7884c10dbc5196478568` |

以上不是已部署启动包。还需补齐完整资产清单、先 owner 后 MD 的加载顺序、SCP
映射清理和原子回退，才可安排一次有序临时启动；禁止热替换在线 MD 或裸复位。
实机需独立验证资源世代/ready/wakeup、HS2/AT/MM/LTE/NR、受保护归还和同 boot
重新启动。不得删除或重放已消费的 once-per-boot、睡眠及恢复记录。

长待机功耗、300 秒连续睡眠窗口、WDT SPI78、自然失网和 SA/NSA 仍待完成。
未修改 NV、分区、USB 角色、固件指令或 AP IMU 所有权；目标保持 active。
