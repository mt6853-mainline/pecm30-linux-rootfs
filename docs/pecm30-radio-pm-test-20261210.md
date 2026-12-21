# PECM30：在线基带 PM 拒绝取证与未打开 IMS 队列修正

> 历史拒绝与本地候选记录。后续 0e02a3ca boot 已实际加载 q6 修正，并解决一次暴露出的
> 原始配置 RAM 依赖；自动驻网/LTE往返和 devices PM 已通过。当前状态见
> [后续实机验收](pecm30-scp-template-and-q6-validation-20261210.md)，不能沿用本文的
> “当前66ae8352 / q6未加载”快照。首次失败和拒绝证据保持不变。

## 实测结论

当前依然是 boot `3c8a063c-4e88-4127-b4d5-886813917efe` / #303，已验收的 async-TTY
模块 `66ae8352` 和 bundle `71be2f0a`，没有更换运行模块或再次复位。

RTC 回退保护下选择 `pm_test=devices`、读回选择及 alarm、注册 wakeup_count 后，
写 mem 被 MD 的 `ccif_pm_prepare()` 以 `-EBUSY` 拒绝；**不是 PM 通过，也未进入真实
deep**。内核日志中的“suspend entry (deep)”只是目标状态，不能用作实际睡眠证据。
pm_test 已恢复 none，自己的 RTC alarm 已清；四 sleep target 仍 masked。
MM PID2989/MUX PID2947 均未重启，IRQ/TTY/PM fault0、MD exception0、待发队列0。

首次脚本使用 `Path.write_text()` 写 sysfs，错误关闭时缓冲层再次提交，实际出现两次
prepare 拒绝、`fail=2/failed_prepare=2`。这是脚本缺陷，不能算两次独立测试。
现已改用 `os.open/write/close` 的单次无缓冲写，短写及失败均不重试；新增真实 writer
mock 用例确认只调用一次 write/close。保留首次原始证据，未重放失败镜像或 PM 测试。

## 确定的阻塞：q6 未消费消息

固定只读窗口与维护源码的正常 AP↔MD CCCI 布局一致，不是猜测或重建元数据：
SMEM `0x8e0d6000`，q6 offset590064，RX length65536，read0/write88；其余控制、RPC、
FS、AT 队列 RX/TX 均空，CCIF receive bits0，worker idle。q6 数据在两轮只读快照间不变。

88字节由两个完整帧组成，头尾 magic 和 CCCI 长度一致：

| 队列 | CCCI channel | 长度 / stride | 原厂端口 |
| --- | --- | --- | --- |
| q6 | 57 (`CCCI_IMSA_DL`) | 20 / 40 | `ccci_imsa` |
| q6 | 59 (`CCCI_IMSDC_DL`) | 28 / 48 | `ccci_imsdc` |

旧事件 worker 只处理 q0/1/4/5，忽略 q6 的实际数据；PM 对未知队列有待收数据时拒绝。
这构成确定的 PM 阻塞，但没有额外调试信息就不把它说成所有 prepare 条件的唯一问题。
禁止简单删掉未知队列门禁、清空整环或伪造读写指针来“通过”测试。

原厂依据：
- `reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/port/port_cfg.c` 明确把
  IMSV/IMSC/IMSA/IMSDC/IMSEM 下行置于 q6。
- `.../port/port_char.c` 的 `port_char_recv_skb()` 对 usage_cnt0 的这些端口返回
  `-CCCI_ERR_DROP_PACKET`，不排队等一个不存在的 IMS 应用。
- `.../hif/ccci_hif_ccif.c` 对这个明确的 DROP 结果记录统计并正常推进消费游标。

## 本地候选，尚未加载

维护源码新增独立 `handle_unowned_ims_queue()`，仅接受本机原厂明确的下行 channel
53/55/57/59/102。当前 loader 根本不暴露 IMS 端口或用户 owner，因此采用原厂未打开
端口语义；若以后加入 IMS consumer，必须先建立 owner 分派，不能继续静默丢其数据。

每批最多16帧，检查准确的64KiB长度、游标/对齐、完整长度、CCCI data1 和两份 tail。
只在完整且属于白名单的帧上正常推进 RX 消费游标，并增加未打开端口丢包的帧/字节/
最近 channel 统计；不发送回复，不启 IMS/PDP，不复制或泄露 payload。
未知 channel、损坏包保留当前帧及游标并报错，worker 按既有 fail-stop 路径退出服务；
未完整发布的帧保留并走既有有界重试，不能盲目跳过。

q6 同时接入正常 IRQ readiness/迟到发布/worker drain 和 PM 已知队列 RX/TX 检查。
所有其他未知队列仍然阻止 PM，没有把安全门禁改为无条件成功。

- 实际提取的 C 解析器 **20 场景通过**：包括本机真实88字节、五种已知下行、坏头尾/
  长度/游标、未知 channel、发布不完整、跨尾回卷、16帧预算和前一帧已消费后的拒绝。
- 实际 C IRQ/worker/PM **77 场景通过**，新增 q6 无新 IRQ 的启动积压排空、预算续读、
  parser 错误传播及 RX/TX 有待办时 PM 拒绝，配合 ASan/UBSan。
- 总计 **134 项 Python 回归（22 suites）通过**，其中 PM 保护器14项；离线通过不是
  实机 q6 排空或在线基带睡眠通过。
- ARM64 `W=1` 构建通过，vermagic 与 #303 一致。候选目录：
  `out/pecm30-md-unowned-ims-20261210/module/`；模块 SHA256
  `5b15498898e7e6d4ee95565159d219114491a8c603df3087f0cc1461336c40bc`。
  旧 async 模块及其源码原样保留，线上仍为66ae8352，不把本地源码当成已运行版本。

## 只读取证工具的对齐修正

第一次 Python mmap 切片复制32字节，在未16字节对齐的 Device 映射 ring header 触发
SIGBUS；SSH 返回255，不能误判为整机掉线。systemd-coredump 记录了两个用户进程的
signal7，设备 boot 和 native owners 不变。修正为自然对齐的逐32位读取后取证成功。
未写物理内存、环元数据或 IPC。失败的原始输出/异常记录保留，不纳入通过次数。

## 下一步与安全边界

先为当前 async 基线构建严格差量包和新的有序交接，再对精确序列号临时启动候选，
验收真实 q6 两帧处理/后续无未知积压、MM/LTE/NR 与 IRQ/空闲回归。旧一次性 updater、
handoff 和 PM attempt 均已消费，不能重放或直接 rmmod/reset 线上基带。
只有通过这些门禁才用新版单写 PM helper 重新建立新 boot 的分级 PM 证据。

无人值守范围不变：无短信、通话、蜂窝 IP/NV 写入、USB角色切换、AP IMU所有权修改。
在线 MD 真正睡眠/物理唤醒/待机耗电、自然失网、异常恢复/data-owner协调、跨小区和
SA/NSA 仍未完成，完整目标保持未完成。

证据：`artifacts/pecm30-radio-pm-test-20261210/`，原始设备 attempt 打包、只读帧、
构建/回归、checkpoint 资料与 NEXT 均长期保存，不放 `/tmp`。原始设备资料私有。
