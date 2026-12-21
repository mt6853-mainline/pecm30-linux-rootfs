# PECM30 Gen95 speech info 与 ACK 收尾边界（2026-12-11）

## 当前结论

**128字节 speech info 编码器完成本地原厂对照和 AArch64 运行验证，未部署、未向 MD 投递。IMS 仍未注册。**
承接[原厂默认48 KiB参数库](pecm30-ims-speech-pack-20261211.md)。
本次不是短信、通话、播放声音或联网测试，也没有启动 IMS 连接、复位或改变 USB 角色。
完整 IMS 目标仍未完成，不将参数生成或 ACK 仿真作为业务验收。

新增 `scripts/pecm30-speech-info.c/.h`，作为纯 C 用户态编码层；不增加服务、AT daemon、
硬件访问或运行时 Python 依赖，尚未接入 MM 控制器及内核端口的事务状态机。
旧 v22 冷包、caca speech 模块、运行插件及 pin 均未替换。

## 原机依据

固定原机 `audio.primary.mt6853.so` SHA256：
`f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`。
本次在新的 IDA 副本分析，未修改旧封存数据库。

| 地址 | 确认内容 |
| --- | --- |
| `0x165fec` | `configSpeechInfo` 精确128字节布局与条件分支 |
| `0x16cc0c` / `0x16c620` | 普通语音 application=0；ON 为 `2F20`、payload type25、128字节 |
| `0x16cac8` | OFF 为 `2F21`、mailbox参数0/0；请求发送不等于收到 OFF ACK |
| `0x1b4a50` | 8000/16000/32000/48000 Hz 对应枚举0/1/2/3 |
| `0x17c028` | Gen95 shared-memory type=2，不是 USIP 地址或通话路径编号 |
| `0x1665ac` | 当前四条非BT物理路径、非SWB-BT配置得到 bt_info=0 |
| `0x168734` | AF20设置MD语音状态；AF21触发共享索引复位、额外清理并清MD状态 |
| `0x178e30` / `0x17c918` | CCCI 与 USIP 的共享索引复位语义，不是直接清零全部共享内存 |

原厂对不支持采样率静默降到32000；本地编码器改为明确拒绝，避免上层误以为44100等生效。
当前仅支持已生成参数的 Normal、Handsfree、4-pole、3-pole 四条物理路径。
BT、USB、OpenDSP、application1及“沿用旧参数”状态2尚未实现，不能通过裸字段伪装已支持。
application2仅保留已核实的离线loopback编码分支，未在手机启用。

## 编码布局

| 偏移 | 内容 |
| --- | --- |
| 0 / 1 / 2 / 3 | application / bt_info / rate_enum / OpenDSP |
| 4 / 5 | Gen95类型2 / 本次参数已复制标记1 |
| 6..9 | Gen95分支的旧参数长度/索引，均0 |
| 10 | ext_dev_info：有线6；普通内置0；显式SmartPA echo-ref为3或双PA扬声器7 |
| 12 / 13 | 仅app2：loopback_flags XOR3 / delay；app0为0 |
| 14 | 当前非BT路径echo-ref delay=0 |
| 16 / 17 / 18 | SmartPA delay微秒整除1000、mute字节、enhancement u16 |
| 20 / 24 | 本次USIP复制回执的长度49152 / 区内写位置，不是next_index或物理地址 |
| 28 / 52 | 参数blob内的12个common / 16个debug u16，非冻结零数组 |
| 84 / 85..127 | SmartPA数量配置1或2 / 保留0 |

SmartPA是否需要echo-ref及实际延迟由调用者显式提供；没有把测试fixture当作本机SmartPA探测结果。
原厂有效延迟上限是整毫秒64；64999微秒编码为64，65000及以上在需要此字段时拒绝。
有线不使用此延迟，遵循原厂分支。当前 mute/enhancement 只完成编码，不等于实时增益/静音控制。

## 回执与来源门禁

编码器仅消费调用者保存的**成功 `PECM30_SPEECH_USIP_PARAMS` 回执**及同次复制的blob：

- ABI1、非零且匹配的当前epoch/resource generation、AA55/3000、reserved为0。
- ALIVE、SHM_READY、PARAMS_COPIED、USIP_READY完整，VOICE_STARTED拒绝；不接受未知flags。
- 精确49152字节、连续写位置不越参数区且留16字节、next_index与本次复制结果一致。
- 校验Common section头/结束标记、common/debug计数及blob的output设备与请求匹配。
- 短输入/容量不足、失代或坏输入均不写任何输出字节。

只读 INFO 的length=0，不能冒充复制回执；valid=1只表示AP已复制，**不是 MD 参数接受、注册或语音成功**。
纯编码器不能认证调用者传入结构是否真的来自ioctl，也不能证明两份相同设备的blob属于同次复制。
后续事务控制器必须在同一个持有fd的owner中保存成功回执及实际blob/SHA，串行化复制/发送，
并在提交时再次核对内核世代；调用者仍须核对参数库manifest及运行时校准来源。
不能从旧日志重建回执、由只读状态拼字段，或因本函数成功就重标ready。

## ACK发现：不能照抄原厂宽松分派

在真实ARM64 `processModemAckMessage` 中复现了：

1. pending=2F21却收到AF20时，原厂只告警、保留pending，同时仍设置MD语音状态。
2. 没有pending却收到AF21时，仍调用reset-indices与OFF清理。
3. param16/param32即便为全1也没有被此函数解读为失败；不能擅自定义它们为成功码或事务号。

因此既有 `pecm30_speech_ack_ids_match()` 只能用于ID配对，不能替代完整事务状态机。
不能以“原厂也更新状态”为理由接受迟到/错配ACK或清除故障。
后续必须绑定当前owner/epoch/resource generation、唯一在途请求、真正TX发布边界、
接收序列及呼叫生命周期；超时、取消或发布后不确定错误不得重发或用新呼叫吸收旧ACK。

AF21之后原厂的实际收尾还包括：

- CCCI临时设置AP读操作标记；MD仍在读取（md_flags bit1）时不清索引。
- 仅清三个CCCI ring的读写索引；不抹掉共享区或参数内容。
- USIP的本地ring读写索引归0，同时更新AP mixer cursor；并非重新格式化ADSP/USIP全部区域。

本次**没有实现或开放正常close/quiet ioctl**。现有模块写过硬件后close仍保留EOWNERDEAD；
没有删faulted/busy租约、清VOICE_STARTED或用手工quiet绕过ACK和硬件收尾。
VoiceCall UCM/Hostless PCM2的真正停流、功放/资源释放仍需一并接通。

## 验证范围与产物

`python3 scripts/test-pecm30-speech-info.py -v` 共13项通过：

- 四路径×七档×四采样率，逐字比较完整128字节原厂输出。
- SmartPA单/双配置、echo-ref、毫秒边界，及loopback/mute/enhancement编码逐字对照。
- 更换common/debug内容后输出同步改变，不复用固定黄金数组。
- 真正的USIP C core复制及回区首结果接入info；保留private区，不伪造published/MD接受。
- 150字节ON/update完整报文与原厂codec对照；真实ON/OFF函数验证消息类型和ACK后独立清理顺序。
- 真实原厂ACK错配行为复现，明确它不是可靠成功验证器。
- 失代、缺flags、已启动语音、坏回执、坏section、空指针等负向门禁且输出不变。
- ASan/UBSan运行实际C；校验48字节ioctl/20字节配置ABI、49152种短输入长度、128种不足容量和前后哨兵。

仿真使用原机HAL、严格SHA及真实重定位；执行的是原厂config、采样率枚举、非BT选择、
SmartPA数量/延迟读取及ON/OFF/ACK分派函数。
外部OpenDSP实例、SmartPA echo判定、parser/mixer/锁/时间及参数复制是**明确的fixture**；
没有运行Android完整音频服务、真实并发/超时、MD握手或底层共享索引复位。
未知外部调用报错，不把未知I/O一律吞掉作为成功。

ARM64产物：`out/pecm30-ims-speech-info-20261211/arm64-v1/`。
`aarch64-linux-gnu-gcc` Werror编译静态库及测试程序，既有本地QEMU运行同一C测试；
最终128字节与真实原厂HAL仿真输出逐字一致。它是用户态库，不是新内核ko或已部署IMS包。
静态库SHA256：`7a0dd15a0e0add8398c099764ad5b6876443403b4e999f70a46d4c93cd8f13bb`；
本次Normal/volume3/32000Hz、fixture写位置49152的128字节输出SHA256：
`a02ff0e912a87018d0cd2b0549b3c1accbe5dd9c644743a6717f5fb38c42e1c1`。

参数打包10项、USIP7项、旧CCCI6项、协议11项、端口8项（含20组实际C）及AFE3项（含4组实际C）回归全部通过。

本阶段证据：`artifacts/pecm30-ims-speech-info-20261211/`，目录700/文件600。
保留原厂反编译、测试日志、当前源码快照、ARM64产物及SHA，不修改上一阶段封存资料。

## 现场与下一步

本轮开始只读确认固定serial `PECM30TEST000001`，仍原boot
`cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、#303、MM106065，WLAN唯一路由。
未操作现有不确定控制会话；旧单次冷恢复授权不复用。
最终只读快照与上一阶段一致：MM/MUX PID及starttime、六provider inode、双lease/ready/plugin/bundle SHA、
cached IMS状态、路由、无ccmni0及MD exception0均未变。
首次比较仅有字符串/数值及route文本/JSON的表示差异；保留原始记录，补充只读查询后同格式比较无变化，
见 `device-comparison.json`，未把表示差异当作设备故障或修改手机来消除差异。

下一步先补MD事务/正常OFF收尾，再把info/参数/VoiceCall接到同一生命周期。
运营商IMS注册及5/58冷传输验证仍需新的受控启动窗口；不得以离线协议进展替代注册验收。
