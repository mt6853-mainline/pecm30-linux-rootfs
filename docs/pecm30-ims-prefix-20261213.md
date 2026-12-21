# PECM30 IMS：受限接收和全局地址确认（2026-12-13）

接 [接口与内核对照](pecm30-ims-eif-20261213.md)。此处为离线 ARM64 候选，**没有替换当前手机的 MM 或驱动**。手机只跑了隔离 TUN 和只读状态检查。没有重试 IMS 注册、测试短信、拨号、音频或普通蜂窝网络。

## 原厂依据

使用同一台手机的 Android `libmtk-ril.so`，与此前记录相同。IDA `0x427adc`、`0x427b10` 分别设置 MultiHoming 与 MD_RSRA，实机两项均有能力。`0x41ac70` 对内核新全局地址走 `0x421a8c`，传入 106、99、2、实际地址、前缀长度及 MTU。MTU 初值是 0，仅未启用 MD_RSRA 时才从接口读取。此次新增 `0x43c728` 证明分配器把前缀写入字段 4、99 写入字段 11、MTU 原样写入字段 12。`0x43fc64` 仅在 -1 时省略 MTU，99 不编码成额外参数。因此此分支为 16 个大写十六进制八位组、/64 和尾随 0；不能复用基带请求增删链路本地地址的格式。属于静态依据，并非已看到真实基带接受此请求。

## 实现

- `out/pecm30-ims-prefix-20261213/src/dpmaif/` 是独立源树，`artifacts/pecm30-ims-prefix-20261213/driver.patch` 可与 RA 版比较。`ims_slaac` 默认关闭，仅允许 IMS 专用模式。Q3、netif 0、不可迁移私有 netns、原映射、无探测或 TX、无故障是前提。只接受同一代 PIT 消息后的首个无错、未丢弃且未分片的载荷。保留原始包的独立副本，不保留 BAT 指针。重映射、关闭接口、hold 和停机清空暂存。
- `pecm30-ims-ra-slot.h` 使用已有 IPv6、跳数限制、ICMPv6 校验和和前缀筛选器。仅接收 88/96 字节、单一自主非 on-link /64、有限生存期、首选期至少 10 秒、可选 MTU 1280–1500。第二条 RA 或不符合条件的直接 RA 会使本代不可用。暂存超过 3 秒不可放行；未访问不主动送包。私有空间的 `ims_ra` 只接受当前代次数字，不接收外部提供的报文或地址。接口 UP 后至多向 IPv6 栈递交一次，队列失败不允许重复。原始接收包仍按丢弃计数，私有设备另计成功入队的副本；不把两个计数当作两笔空口流量。
- `scripts/pecm30-ims-private.py` 的原 `--serve-once` 不开启交付。只有专用候选 `--serve-prefix-once` 采用前缀策略。完成接口 up 确认后等待最多约 1.5 秒；未见包不产生地址命令。`scripts/pecm30-ims-netagent.py` 验证代次、时间、前缀及寿命，核对原所有权和租约，禁止默认路由、主动 RS、通告 MTU 和临时地址。放行后必须由内核实际生成单一动态全局地址并继承 IID 1，回读路由、地址和驱动凭据。未用用户空间拼接出地址再强行配置。首次等待以外的通告、连续刷新、切换前缀、撤销和多归属持续管理尚未支持。
- `scripts/mm-ims-control-pecm30.c` 在原接口确认完成时接收同代同 transport 的可选前缀应答，另行请求一次授权，经 helper 再次核实才能使用原 45 口。明确拒绝与超时分开，拒绝不释放物理所有权。等待应答期间不能报告激活成功，重复的同代 MTU 排队受限。`private-global-confirmed` 表示本代曾获得该地址回报的终结确认，**不证明当前地址仍有效，更不证明 IMS 已注册**。没有部署新的常驻进程。

## 测试和包

- `artifacts/pecm30-ims-prefix-20261213/regression/`：21 套 192 项。ASAN/UBSAN 与 QEMU ARM64 均覆盖实际 PIT/BAT 解码、覆盖原缓冲后只交付原副本、换代、超时、重复、回调失败、无 AP TX。另含三版互斥、文件事务中断回滚、错误地址与过期凭据。首次模拟串口只接受旧命令，`tun-1.log` 为预期外中止；仅为夹具添加文档测试地址的严格匹配后通过。
- `native-1.log`：#304 上以独立 user/net/pid 空间及临时 `/run` 执行 23 项 ARM64 回放。测试用 TUN 模拟驱动投递；地址、路由及 MTU 由目标内核实际处理。覆盖两个 transport 的地址回报、无 RA、换代拒绝、明确拒绝和超时。控制器用源回调编译，终结及 DMA 为模拟，未装载新模块、未向真实基带发 AT。正式插件另用语音构建器交叉编译。
- `python3 -B scripts/build-pecm30-ims-rsra.py out/pecm30-ims-prefix-20261213/delta-v1 --prefix --verify-only`。delta `b72bbe50ca93159b0611e0994a73fca1c6bd7aa342f2e9d41a39fd44f9055667`，bundle `6b4bf7175e6a141789280d5133bb4187509bd659aa629a7f9cc81abfeff4e2d6`。仅交换插件与 bundle，驱动和 helper 不自动启动。`RsraFiles(..., prefix=True)` 要求独立冷交接和旧 DMA 消失证明。原两版仍按原哈希独立校验，不得混装。

## 现场仍未迁移

`postcheck.log` 的 False 表示 IMS registered 为假。`active.log` 复核旧 DMA 仍 pinned、IRQ 开启、Q3 generation=2、请求 3 次、RX 192 字节、AP TX 0、MD 异常 0。旧两包没有内容证据，不能认定为 RA。未操作运行中的 DMA、租约、USB 角色或分区。五个原始 NV 分区只读和 SHA256 均通过，现状备份 8 项通过。需要先走有物理关停证明的冷交接，再核实真实 RSRA、EIF、包分类、地址确认和注册状态。NR 短信、VoLTE 和 VoNR 均未完成实网验证。
