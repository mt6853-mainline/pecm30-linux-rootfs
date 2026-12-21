# PECM30 IMS speech 共享内存与启动期参数接口（2026-12-11）

> **后续纠正：本机Gen95参数实际走USIP，完整blob为48 KiB，不走本文的12 KiB CCCI参数环。**
> 本文v5保留为CCCI原语阶段记录，不能作为Gen95参数接入候选部署；旧PARAMS ioctl已明确拒绝。
> 新USIP接口及验证范围见[Gen95参数接入](pecm30-ims-speech-params-20261211.md)。以下为历史。

## 当前状态

**52 KiB speech 共享内存布局、显式初始化和启动期参数复制已形成本地候选，原厂 ARM64 对照和完整模块构建通过；未部署。**
承接[独立音频端口](pecm30-ims-speech-port-20261211.md)，不是 IMS 注册或通话音频完成证明。
没有自动初始化、回复 MD Alive、启用 speech、生成语音参数或新增常驻服务。

通过 WLAN SSH 仅核对固定序列号 `PECM30TEST000001`、缓存状态及既有文件：

- 原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7` / #303，MM106065/start2394951、MUX2877/start4050。
- 原 v19 插件、bundle、六个 provider inode、ready 和双租约哈希与上阶段完全一致。
- **IMS 仍未注册，配置/承载 faulted，通知租约 busy=1；不是已恢复的 passive 基线。**
- `ccmni0` 不存在，路由仅 WLAN；本轮未发 AT/音频握手、启停服务、加载模块、复位或切 USB 角色。
- 未进行短信、拨号、播放声音、普通数据或 IMS 承载业务测试；不复用旧的一次性冷恢复授权。

## 原厂依据

只分析原机提取的 `audio.primary.mt6853.so`，SHA256
`f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`，
以及用户 OPPO 内核仓库 commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3`。
使用本轮独立 IDB 副本；分析结束已保存并关闭，没有改写旧封存数据库。

| 原厂地址 | 用途 |
| --- | --- |
| `0x1789b4` | `SpeechExtMemCCCI::formatShareMemory` |
| `0x179118` | 参数写入及 AP/MD 参数忙握手 |
| `0x179500` / `0x17a1f8` | 环形区复制 / 计数 |
| `0x1b3d7c` / `0x1b3d9c` | speech memcpy / memset，包含真实 DSB |
| `0x165fec` | 构造128字节 speech info，引用参数环的长度及位置 |
| `0x170958` / `0x1710f0` | 参数生成 / type25、128字节参数更新消息 |
| `0x176338` / `0x1768f8` | 独立格式化线程 / modem-ready 后调用共享内存格式化 |
| `0x168be4` | 处理真实 MD Alive 并发出 `0x2FA0,0,0` |

原厂格式化线程与 Alive 处理是不同路径；本轮没有据此宣称它们存在已验证的总顺序。
候选要求 Alive 版本已知、初始化前未发布任何 TX，是当前启动期接口的保守限制，不是完整 HAL 行为复刻。

## 内存范围与布局

原厂 `SMEM_USER_RAW_AUDIO` 为 NC block 的112 KiB偏移、52 KiB长度，标记 `SMF_NCLR_FIRST`。
本机 AP 地址 `0x8e0c9000`，MD view `0x400c9000`，长度 `53248` / `0xD000`；
结尾恰为 CCISM MCU 区起点，不与其重叠。保留页不能在 loader 启动时盲清。

| 字节偏移 | 内容 |
| --- | --- |
| `0..31`、`53216..53247` | `0x0A` guard |
| `32`、`36` | AP / MD flags |
| `40..55` | 参数区 offset128、size12288、read / write |
| `56..71` | AP data offset12416、size8192、read / write |
| `72..87` | MD data offset20608、size32608、read / write |
| `120..121` | 原厂 formatter 保留原字节，候选同样保留 |
| `124` | 布局常量124，不是加密校验 |

参数环保留16字节空隙，单次最多12272字节。AP/MD flags 的 bit1（值2）协调参数写入/读取。
候选拒绝坏 guard、布局和越界索引，不仿照原厂把未知坏索引取模后继续。
容量不足在写 AP busy 前拒绝，不复制原厂错误分支可能遗留 busy 的副作用。

## 实现边界

新增 `scripts/pecm30-speech-shm-core.h`、`scripts/pecm30-speech-shm.inc`、
`scripts/pecm30-speech-shm-uapi.h`，由既有 builder 接入实际 MD 模块：

- core 使用有界 I/O 回调，校验布局、显式格式化、环尾 wrap、参数复制及 write index 发布。
  结果区分 touched/published/uncertain，部分失败立即停止，不自动补写或重试。
- UAPI 为固定48字节、64位指针对齐的 `INFO` / `INIT` / `PARAMS` ioctl，兼容入口使用 `compat_ptr_ioctl`。
  无 mmap、任意物理地址或用户手动清故障接口。
- 沿用 root0600、`CAP_SYS_RAWIO`、单 fd 及 epoch/resource_generation 所有权。
  `INIT` 只接受本次 RX 实际观察到的 `AA55/3000` 版本；此前不能写过硬件、初始化或处于 MD 参数读忙。
- `PARAMS` 仅在本次初始化成功、首次 speech-on 发布之前复制调用者提供的参数；
  必须匹配旧 write index。不生成零参数来冒充有效配置，也不支持活动语音重新配置。
- 与 TX 和 PM prepare 共用 `at_tx_lock`，操作期间拒绝新 write；已有待发记录时拒绝 ioctl。
  每次 I/O 前检查 fd、世代、PM、MD fault 及硬件 pending HS1/exception，使用完整 `mb()`。
- 成功复制回执前后核对 scope；部分复制、未知发布、修改硬件后丢回执都保留故障，不能声称可安全重发。
  初始化/写入之后再次收到 Alive 会失效，不把旧共享内存接管成新会话。
- 本轮发现并修正 SHM busy 时 poll 仍误报可写：现在与实际 write 的 `EBUSY` 一致；
  ioctl 结束唤醒等待者，RX 可读状态不受影响。

**READY 仅表示本地布局初始化；PARAMS_COPIED 仅表示复制和索引发布；VOICE_STARTED 仅记录 TX on 已发布。**
这些标志都不表示 MD 已接受参数、on 已获应答、IMS 注册或音频可用。
当前关闭策略仍保守：写过硬件后 close 保留 `EOWNERDEAD`，尚无经真实 ACK 验证的正常语音收尾。

## 验证与候选

- `python3 scripts/test-pecm30-speech-shm.py`：6项通过。
  Unicorn 执行本机真实 formatter，逐字对照整个52 KiB，包括0/5A/FF初值及保留字节；
  执行真实参数写入函数，对照复制、wrap、最大长度及随机合法向量。
  ASan/UBSan 覆盖格式化和参数 I/O 全部失败点、写前/写后失败、坏布局、容量边界及 MD 读忙竞态。
- `python3 scripts/test-pecm30-speech-port.py`：8项通过，包含17组实际 C fops/q0/retry/SHM ioctl 测试。
  新增丢回执/换代/PM/硬件HS1/exception、语音on后拒绝参数、再次Alive失效，
  并在实际 formatter/参数每次写入期间交错 poll/write，复现并验证上述可写误报修复。
- 协议11项、AFE3项/4组 C、旧 IRQ4项/77场景及 IMS core / private D-Bus 回归通过。
  回调、MMIO、锁和调度为主机模型；Unicorn 替代 Android 外部 I/O，不是实机 SMP/IRQ/MD 收发验收。
- `candidate-v5` 使用正确的 `linux/out/second`、ARM64 `W=1` 完成编译、modpost及模块链接，
  无 warning，未放宽缺符号检查。vermagic 为 `7.3.0-00055-g3eb8974ab7f6-dirty`，
  依赖仍为 `pecm30-md-resource-owner`。九个原函数的接入变化集不扩大。

最新产物：`out/pecm30-ims-speech-init-20261211/candidate-v5/pecm30-md-loader.ko`。
SHA256：`bb2ea3f95fe6aba069b42eeba3885f8784dedaa997c6d603a9cfa3612676aae8`。
v3为构建失败留档，v4为修复 poll 前的中间候选，不替代v5。
原实际前驱 fcba 模块和 v22 冷包未改写；**v5 不是旧六文件冷包的一部分，不得塞入旧包重标 pin 或在当前 faulted 会话热换。**

## 尚待完成

1. 真实语音参数 blob、MDVERSION/场景/设备选择与完整128字节 speech info，不能用复制接口或测试向量代替。
2. Alive/参数/MD ACK 的完整启动与 call 生命周期，正常 on/off、增益/静音、取消、干净 close 和活动call睡眠策略。
3. Hostless Speech/PCM2 的完整模块部署及 VoiceCall UCM/codec 接入；媒体音频旧实测不等于通话音频。
4. 新受控启动窗口内先验收5/58传输，再继续运营商 IMS 注册与承载；
   本轮 speech 代码未证明是58口超时根因或 NR 短信修复，完整 IMS 目标仍未完成。

证据：`artifacts/pecm30-ims-speech-init-20261211/`，目录700/文件600。
包括原厂源码/IDA原文、新IDB、失败及通过日志、v5 manifest、源快照、相对实际前驱差量、
最终只读设备状态与 `SHA256SUMS`；长期资料不使用 `/tmp`。
