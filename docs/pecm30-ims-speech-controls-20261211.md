# PECM30 受控增益、静音及通话参数更新（2026-12-11）

## 当前状态

**managed语音端口已加入增益/静音和在同一呼叫内更新参数、切换目标profile的候选实现；仅本地验证，未部署。**
承接[受控ON/OFF与共享索引收尾](pecm30-ims-speech-call-20261211.md)。
这里的“切路由”只完成MD参数描述/目标profile的受控传输；还没有切换真实ALSA/UCM路径或声学验收。
完整IMS仍未完成：MM呼叫事件、VoiceCall UCM/Hostless及正常owner释放、运行时校准、真实MD接受与运营商注册仍待接通。

本轮未发AT/音频握手、未加载模块、未复位、未改USB角色、未建立IMS连接或普通数据连接。
未做短信、通话、联网或播放声音测试；位级增益测试只操作本地内存，不向手机发送最大增益。

## 原厂消息与同步规则

只使用原机HAL，SHA256仍为
`f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`。
新IDA副本、实际ARM64方法和 `getSyncType(0x1b4d0c)` 实跑共同确认：

| 命令 | 原厂方法地址 | 形式 | 等MD ACK |
| --- | --- | --- | --- |
| 2F00 下行gain | `0x16ee6c` | mailbox，param16=short原始位，param32=0 | 否 |
| 2F01 上行gain | `0x16f39c` | 同上 | 否 |
| 2F05 enhancement1下行gain | `0x16f104` | 同上 | 否 |
| 2F02 上行mute | `0x16fde4` | mailbox，param16=0/1，param32=0 | AF02 |
| 2F03 下行mute | `0x16f634` | 同上 | AF03 |
| 2F08 上行source mute | `0x170078` | 同上 | AF08 |
| 2F09 下行codec mute | `0x16fb5c` | 同上 | 否 |
| 2F0A 动态下行mute | `0x16f8c8` | 同上 | AF0A |
| 2F2B 模式/目标profile更新 | `0x16c398` | type25，128字节speech info | AF2B |
| 2F7B 参数更新 | `0x1710f0` | 同上 | AF7B |

不能让gain或codec-mute等待不存在的ACK：原厂将AF00/AF01/AF05/AF09归为未知同步类型255，而非129。
不能把“没有ACK”解释成已获MD成功确认。
`SetSpeechMode`本身还忽略发送返回值并返回0；对照检查实际捕获的报文，不把原厂函数返回0作为事务成功。

新增共享的 `pecm30-speech-control-core.h` 供内核和纯C消息构造层使用。
`pecm30-speech-controls.c/.h` 拒绝未知ID、越界signed16 gain和非0/1 mute；坏输入不改输出。
gain仅是原始16位传输值，**尚未建立UI响度、dB/Q值或声学安全上限的映射**，不能直接接百分比滑块或当作调音结果。

## 同一受控事务

沿用原fd/epoch/resource generation、唯一在途请求、64位本地call/transaction、实际cursor发布边界、接收序列和超时门禁。
新增 `CONTROL_QUEUED` / `CONTROL_WAIT`：

- ACK类命令真正发布后进入CONTROL_WAIT，匹配ACK后回ACTIVE；错配/过早/过期/失代不改成功状态。
- 非ACK类命令只在worker发布后回ACTIVE，并设置只读 `LAST_ASYNC`；pending清0，last_ack仍是上一条真正ACK。
  这只证明AP发布，不能冒充MD应用、通话有效或响度正确。
- 所有控制均只在ACTIVE接受；在途不能并发第二条。停止请求之后只允许走OFF，不继续调参数或增益。
- 与ON/OFF一样，发布后的doorbell错误不重发；异常“gain ACK”也不会当成新的成功事件。
- managed模式仍要求显式CLAIM，旧RAW诊断不能绕过已启用的事务规则。

## 活动呼叫内的USIP staging

不放开旧 `PECM30_SPEECH_USIP_PARAMS` 的VOICE_STARTED保护。
新增独立的64字节 `PECM30_SPEECH_USIP_STAGE`（ABI1），只允许：

1. 当前同一owner/epoch/resource generation/call/transaction，ACTIVE、无在途、RX已消费完、未请求停止。
2. 本轮没有待提交stage；固定AA55/3000、49152字节、合法blob头/计数/设备，预期AP cursor匹配。
3. 在原TX mutex和SHM busy保护下使用原USIP C core连续复制，保留private/ADSP区域和guard。
4. 成功后回传实际写位置、next_index、output及带VOICE_STARTED的AP复制回执；CALL_INFO发布PARAMETERS_STAGED。

STAGE仅复制，**不发MD消息、不切真实音频设备，也不更改已获ACK的active_output**。
后续必须显式发送2F2B或2F7B；128字节内容逐字段匹配本次实际复制的profile、位置、common/debug。
暂存期间阻止覆盖和其它gain/mute插队；只有匹配的AF2B/AF7B才更新active_output、清待提交标记。
USIP不足尾部时按原厂规则先回区首，未把48 KiB塞回错误的12 KiB CCCI参数环。

新 `pecm30_speech_info_encode_staged()` 消费同一成功STAGE回执及blob，并核对当前call/transaction；
原 `pecm30_speech_info_encode()` 仍拒绝VOICE_STARTED，没有把旧启动期接口静默放宽成活动覆盖。
两者都只是编码器，不能认证用户传入结构是否真的来自内核；实际发送仍由内核持有的stage记录校验。
参数库manifest/SHA及运行时校准来源仍是将来控制器的责任。

取消与错误：

- stage或更新尚未发布：CANCEL可丢弃待提交意图/queued消息，active_output仍为旧值；USIP已复制的字节不伪装回滚。
- 更新已发布：CANCEL只标记停止，必须等原ACK；若其ACK确实到达，保留新的MD目标，再由控制器显式OFF。
- OFF可结束未提交stage；RESET仍必须AF21已配对，随后重新复制参数才可开始下一轮。
- 部分复制、失代或成功后丢用户回执保留故障，不能重试不确定操作或清VOICE_STARTED冒充quiet。

## 静音位图与前端责任

实际 `setMuteInfo(0x17030c)` 的四个位：UL=bit0、DL=bit1、UL source=bit3、动态DL=bit5。
纯C `pecm30_speech_mute_info_update()` 保留其它位，不把codec mute硬塞成未证实的位。
前端须在自己的真实完成边界更新期望位图并带入下一次speech info；此helper不替代MD ACK或自动维护MM状态。
原厂路由更新会重置AP gain缓存，后续控制器应按新profile重新应用经校准的gain，而非复用旧路由的响度假设。

仍不支持BT/USB语音、真实ALSA route切换或正常owner释放。
没有清 `speech_attempted`，close仍保留EOWNERDEAD；本轮不是“正常close已完成”。

## 验证及产物

`test-pecm30-speech-controls.py` 8项通过：

- 实际原厂8个scalar方法及codec逐字对照signed16边界和mute0/1；OFF状态无外发。
- 原厂sync类型实跑，不虚构gain/codec-mute的ACK。
- 256种初始位图×四种mute×开关，与真实setMuteInfo字段选择对照。
- 四条物理profile的完整staged info、2F2B/2F7B原厂实际方法及150字节报文逐字对照。
- 新stage的call/transaction/epoch/gen/flags/范围拒绝，坏输入不输出；host/ARM64固定64字节ABI。
- 实际C在ASan/UBSan下遍历3×65536种gain位模式及边界失败。

`test-pecm30-speech-port.py` 8项通过，实际C/fops/ioctl/worker/IRQ/SHM流程增至**31组**：

- 真实XML四profile、真实STAGE复制回执、八次连续更新及回区首；只在ACK后更新MD目标。
- gain无需ACK与mute/更新等待ACK的区别、同一事务串行化、stage期间并发write/poll阻止。
- 未发布/已发布取消、停止后拒绝新控制、异常/提前/错配/迟到/失代ACK。
- stage坏输入/旧token、部分复制、丢回执保留故障；旧参数覆盖保护、ON/OFF/RESET/PM测试仍通过。

测试首次捕获“控制ACK误回RESET_REQUIRED”的实现问题，已修正为只有AF21进入该状态；失败日志保留。
`candidate-v1` 是修正前的构建，不作为部署候选。

最终模块：`out/pecm30-ims-speech-controls-20261211/candidate-v2/pecm30-md-loader.ko`，
SHA256 `03929051045a9fc16889cdf74b1c17cd86ad9a9f0db888e2d481e66283f40aca`。
#303完整W=1/modpost/link通过，依赖仍为resource-owner，默认speech_port=false。

同一31组C流程及196608种gain编码的AArch64静态程序在既有本地QEMU通过。
纯C ARM64库：`out/pecm30-ims-speech-controls-20261211/runtime-arm64-v1/libpecm30-speech.a`；
SHA256 `9929a6c330ee5a50ac1f610ed8aad2b0862879c2bfeecbad8819ee1cd6e1e170`。
这些不是MD实机接受、物理SMP或声学验证。

info13项、call/reset6项、参数10项、USIP7项、CCCI6项、协议11项及AFE3项/4组实际C回归通过。
原厂仿真中的锁初始化、mixer、parser、MMIO及MD报文仍为明确fixture，未知外部调用拒绝。
没有因此把Android运行时覆盖配置或声学校准标记已采集。

## 现场与下一阶段

固定serial `PECM30TEST000001` 的最终只读快照与上一轮一致：原boot/#303、v19、MM106065/MUX2877、
双lease/ready/plugin/bundle、provider inode、cached IMS、WLAN唯一路由、无ccmni0及MD exception0均不变。
IMS仍未注册。未改旧v22冷包/pin，也未在当前faulted会话热换或复用旧单次冷恢复许可。

下一步把这些受控命令接入原生MM语音后端，补VoiceCall UCM/Hostless停流与正常资源释放；
运营商注册、真实MD ACK形态/接受、5/58冷传输及运行时校准仍需后续受控启动窗口。
完整目标保持，不以本轮离线进展替代注册或SMS/VoLTE/VoNR可用。

证据：`artifacts/pecm30-ims-speech-controls-20261211/`，目录700/文件600。
包含新IDA副本/原文、native sync清单、失败/通过日志、源码、候选、AArch64验证脚本与产物及现场快照；旧封存资料未修改。
