# PECM30 Gen95 语音参数的 USIP 接入（2026-12-11）

> 续作：原厂vendor默认XML的48 KiB参数打包器及28份路径/音量参数库已形成本地产物，
> 完整ARM64逐字对照通过；Android运行时覆盖、MD接受、speech info/call及IMS仍未完成。
> 详见[原厂默认参数打包及验证边界](pecm30-ims-speech-pack-20261211.md)。以下保留USIP阶段记录。

## 最新结论

**发现并修正上阶段参数目标区选择错误：本机 Gen95 的完整语音参数走 USIP，不走52 KiB CCCI audio中的12 KiB参数环。**
新增真实 USIP 布局、显式初始化、48 KiB完整参数复制及现有端口 ioctl 接入，已通过原厂 ARM64 对照和完整模块构建，未部署。
没有生成真实场景语音参数、自动回复 Alive、发送 on/off、注册 IMS 或进行业务测试。

上阶段 `speech-init/candidate-v5` 的 CCCI 布局/复制原语本地测试仍成立，
**但不能据此称已接入本机 Gen95 参数，不能部署它作为完整参数传输候选。**
新实现保留52 KiB CCCI初始化，但旧 `PECM30_SPEECH_SHM_PARAMS` ioctl 明确返回 `EOPNOTSUPP`。
不通过把48 KiB拆成多份塞入12 KiB环、扩大旧环或截断参数来绕过错误。

## 原机证据

从既有原机 `live-vendor.erofs` 只提取 `/etc/audio_param` 和三个相关解析库，不接触设备分区：

- `audio.primary.mt6853.so`：SHA256 `f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`。
- `libspeechparser_vendor.so`：SHA256 `6484e99e3c68e4b7f65273b50b767a9537760ce4c5c246118c260c2ff08660c6`。
- 同源 `libmtkspparser.so`、`libaudio_param_parser-vnd.so` 和 Speech、DMNR、General等完整 XML 已保存供后续分析。
  XML 的 `SPH_PARAM_VERSION=3.0` 与真实 Alive 的 `MDVERSION=0x3000` 对应，但 XML 存在不等于已生成正确参数。

通过 IDA 串起原厂真实调用链：

| 地址 / 文件 | 证据 |
| --- | --- |
| HAL `0x17b610` | `SpeechParserGen95` 实际动态加载 `libspeechparser_vendor.so` |
| 解析库 `0x75c8` | `getParamBuffer` 按场景/设备/音量生成完整 `0xC000` 字节参数 |
| HAL `0x171014` | 把完整 dataSize 和 buffer传给 messenger，再把长度/写位置反馈至 speech info |
| HAL `0x17bca8` | Gen95共享内存对象分别持有 CCCI和USIP子对象 |
| HAL `0x17be68` | 参数写入明确分派到 USIP子对象，不是CCCI子对象 |
| HAL `0x17c330` | 打开 `/dev/usip`，不是旧CCCI audio参数环 |
| HAL `0x17c630` / `0x17cb38` | USIP格式化 / 完整参数写入及写位置回执 |

原厂内核引用仍来自用户仓库 commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3` 的
`sound/soc/mediatek/common/mtk-usip.c`。
其 EMI 表将384 KiB USIP划分为 AP参数 `0..0x30000`、ADSP通话 `0x30000..0x38000`、
ADSP SmartPA `0x38000..0x60000`。本机既有 Android dmesg明确记录 AP物理 `0x8d400000`、
MD view `0x4d400000`、总长度 `0x60000`；现有loader runtime feature31已经发布同一范围。
源版本的GET_SIZE返回AP子区，而原机日志打印总保留区长度；两者不能当成同一字段。
本轮只映射已由两者共同确认的前192 KiB，不触碰ADSP区域，也不扩展DTS保留区。

## 精确布局及写入语义

| USIP AP子区偏移 | 内容 |
| --- | --- |
| `0..3071` | 保留，不清零 |
| `3072..3103` | `0x0A` guard |
| `3104` / `3108` | MD private offset3112 / 参数offset16384 |
| `3112..16383` | MD private，保留原内容 |
| `16384..196575` | 参数区180192字节，格式化时不盲清 |
| `196576..196607` | 尾部32字节 `0x0A` guard |

原厂region_info和write index存在AP对象/mixer中，**不是CCCI式的共享read/write头，也不是向MD发布参数的通知**。
完整参数必须连续放置；剩余尾部不足48 KiB时先回到区首，不把一个参数blob拆成两段跨尾。
本轮保留16字节空隙，拒绝坏索引及原厂可能走assert后继续写的容量边界；不取模“修复”未知状态。
复制完毕只返回AP写位置和下一位置，仍需后续128字节speech info及真实MD ACK才能证明参数被使用。

## 候选实现

`scripts/pecm30-speech-usip-core.h` 提供有界布局校验、显式格式化和完整48 KiB复制。
格式化只写两个guard和8字节offset，不清private或参数数据；复制按128字节块执行，
让真实backend在每块之前检查epoch/资源世代/PM/硬件HS1或exception。任一失败立即停止。
结果始终不把普通复制标为MD发布或接受。

既有 `pecm30-speech-shm.inc` 增加 `USIP_INFO` / `USIP_INIT` / `USIP_PARAMS`，仍使用48字节固定UAPI：

- root0600、`CAP_SYS_RAWIO`、单owner fd及epoch/resource_generation边界不变，无mmap/任意物理地址入口。
- USIP INIT要求真实Alive的AA55/3000、CCCI INIT已完成、USIP未初始化且没有任何speech TX发布。
  这仍是保守的启动期顺序，不宣称完整复刻HAL并行初始化。
- USIP PARAMS仅接受完整49152字节和匹配的AP cursor，只允许首次on之前准备；已有待发记录时拒绝。
  不生成零参数，不因长度正确就宣称参数内容或场景正确。
- 沿用TX/PM共锁、操作期间write/poll门禁、scope检查和写后丢回执锁止；
  部分复制不推进cursor、不重试，copy_to_user丢回执或换代后不能重新接管。
- `USIP_READY`只表示本地格式；`PARAMS_COPIED`现在只由真实USIP复制设置，
  旧CCCI参数ioctl绝不设置它。cursor仅是AP回执，没有伪造MD确认。
- 默认 `speech_port=false`，不会自动做上述操作，未改现有MD上电、资源owner、FS/NV或AT算法。

## 验证及产物

- `python3 scripts/test-pecm30-speech-usip.py`：7项通过。
  Unicorn执行原机HAL的formatter，逐字对照全部192 KiB，覆盖0/5A/FF初值及private/参数数据保留；
  执行真实USIP参数函数，对照37组完整48 KiB复制、合法位置及尾部不足时的回到区首。
  实际执行Gen95委派函数确认它调用USIP对象；ASan/UBSan覆盖全部格式化/复制失败点，ARM64 Werror对象构建通过。
- 端口8项Python、20组实际C fops/q0/retry/双内存ioctl通过，含旧入口拒绝、未初始化/短包/越界长度、
  pending TX拒绝、参数部分写入换代、成功复制但丢回执/换代、USIP映射失败撤销CCCI映射。
- 旧CCCI原语6项、协议11项、AFE3项/4组C、IRQ4项/77场景回归通过。
  全部内存/锁/调度为主机模型；真实HAL的外部I/O由hook替代，没有访问手机音频硬件。
- **原厂参数生成器没有完整执行验收。** 复制测试使用已知输入向量，不是实际场景参数blob，
  也不是MD接收/通话验收。不能把这些对照范围扩大为完整Gen95参数生成或IMS成功。

新候选：`out/pecm30-ims-speech-params-20261211/candidate-v1/pecm30-md-loader.ko`。
SHA256：`cacae3163adeb37fef232011dd41c84805f5735103f19cac6a20f0dd5b1bdee7`。
在 `linux/out/second` / #303、ARM64 W=1下完成编译、modpost和链接，无warning；
vermagic `7.3.0-00055-g3eb8974ab7f6-dirty`，依赖仍为 `pecm30-md-resource-owner`。
manifest明确标记USIP/48 KiB、参数生成及MD接受未完成；原九个接入函数之外的旧算法不变。
未安装或加载，未并入/重标v22旧冷包，不能在当前faulted运行会话热换。

## 现场与剩余工作

本轮只读核对仍为固定serial `PECM30TEST000001`、原boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`，
MM106065/MUX2877、v19原双租约，**IMS未注册、配置/承载faulted、通知busy=1**，路由仅WLAN。
无AT/音频握手/服务启停/模块加载/复位/角色切换/短信/拨号/数据测试；未复用旧单次冷恢复许可。

仍需真实XML选择/变换及完整48 KiB参数生成、128字节speech info、MD ACK/call正常收尾、
增益/静音、VoiceCall UCM与完整音频部署；运营商IMS注册/承载也未完成。
58口超时不能凭这个独立音频缺口宣布修复，仍需新的受控启动窗口按既定顺序验收传输。

证据：`artifacts/pecm30-ims-speech-params-20261211/`，目录700/文件600。
原机XML/解析库、源镜像哈希、原厂源码及日志片段、IDA原文/新数据库、测试/构建日志、
manifest、相对前驱及v5的差量、源快照和最终只读状态均长期保存在工作区，不使用 `/tmp`。
