# PECM30 受控语音事务与 OFF 索引收尾候选（2026-12-11）

> 后续补齐未发布 ON 的取消标志、RESET 门禁及 MM 干净取消证明，仍仅本地候选、未部署。
> 最新通话边界和 IMS 实机状态见[续作](pecm30-call-cancel-ims-live-20261211.md)，不把组件测试当完整通话成功。

## 当前状态

**已把受控 ON/OFF 事务、ACK 门禁、取消/超时和 OFF 后共享索引复位接入实际内核端口候选；只做本地验证，未部署。**
承接[128字节描述及原厂ACK边界](pecm30-ims-speech-info-20261211.md)。
完整IMS仍未完成：运营商注册、MM呼叫事件、通话路由/UCM、运行时校准及正常owner释放尚未接通。
没有短信、通话、播放声音、普通数据或IMS连接测试；没有复位手机、基带或切换USB角色。

本次不是用一个只识别2F→AF的用户态函数冒充事务控制器：
状态在现有q0工作线程、真实fops、RX分派、共享内存ioctl及PM门禁中更新。
新增 `pecm30-speech-call.inc` 与64字节固定布局的 `pecm30-speech-call-uapi.h`，不增加服务或AT daemon。

## 启用边界

默认仍 `speech_port=false`，且**打开节点不等于进入managed模式**。
旧RAW诊断接口保留，不能把它称作已受控通话接口。

进入managed模式必须显式调用 `PECM30_SPEECH_CALL_CLAIM`：

1. 同一个root/CAP_SYS_RAWIO owner、当前epoch/resource generation，原有固定serial门禁不变。
2. 已收到真实MD Alive，并完成显式CCCI/USIP初始化。
3. 正确的 `2FA0,0,0` 已由原worker真正发布；无待发记录，RX队列已消费完。
4. 本epoch没有其它RAW命令、非零Alive应答、重复Alive应答或此前ON/OFF ACK污染。
5. 尚未启用语音、没有SHM忙操作，调用者显式提供100..30000毫秒超时策略。

该范围是本地策略边界，**不是声称原厂ACK超时等于300毫秒或3000毫秒**；测试采用可控的300毫秒。
CLAIM不自动格式化、不自动应答Alive、不发ON，也不启动任何业务。
已污染的RAW会话不能通过后补CLAIM、删状态或重开fd转成干净事务。

## 状态与来源绑定

状态路径：

`IDLE → ON_QUEUED → ON_WAIT → ACTIVE → OFF_QUEUED → OFF_WAIT → RESET_REQUIRED → RESET → IDLE`

- ON必须为150字节AP报文，2F20/type25/128字节普通app0描述；OFF必须为2F21 mailbox0/0。
- 内核保存**本次实际成功USIP复制**的写位置、output设备及common/debug，发送前逐字段匹配。
  不能用用户拼出的旧INFO回执、错误游标、坏长度或不同参数描述绕过。
- ON排队后即阻止参数重写，不等到语音已发布才设门禁；未收到ON ACK前不能再发OFF或第二个ON。
- 当前epoch/resource generation、同一owner、唯一在途请求和真正发布阶段全部一致，才接纳AF20/AF21。
- 错配、无pending、过早、重复、过期或失代ACK只触发故障，绝不照抄原厂“告警后照样改状态”的宽松行为。
- 原有CCCI15位接收序列检查继续生效；param16/param32原样保存为opaque，不虚构成功码/事务号。

新增本地64位 `call_id` 和 `transaction_id`：ON分配新call，ON/OFF各分配新transaction，取消的编号不复用。
INFO/CLAIM输入中的两ID须0；CANCEL/RESET必须回传当前INFO的两ID，并同时匹配epoch/resource generation。
这防止旧呼叫的取消回调落到新呼叫，或旧ON事务取消落到已在途的OFF上。
**两ID不是MD线上的nonce**，不能声称解决任意恶意/不遵循协议的MD重复消息。

当前仅保守接纳mailbox形态的AF20/AF21；实机ACK形态及声学结果尚未验证。
若实际固件返回其它形态，会故障拒绝，需依据真实协议证据补齐，不能直接放宽成任意payload即成功。
ACTIVE仅表示本地接受到配对ACK，不等于声音可用、IMS注册或端到端通话成立。

## 发布、取消、超时与PM

用户write只入队，仍不执行MMIO。原worker在共享队列cursor发布的同一个IRQ锁临界区内：

- 重查owner会话epoch、当前资源世代、HS1/exception、在线/IRQ状态和预期queued阶段。
- 发布cursor并切至WAIT、记录实际发布时刻；之后才解锁并发doorbell。
- 因此极快的MD ACK不会落在“已发布但pending尚未生效”的窗口。
  ring复制期间失代或出现HS1时不提交cursor；发布后doorbell报错（包括EAGAIN）不重发。

ACK计时从**真实发布**开始，不从入队开始。尚未发布的ring满沿用原worker的有界重试预算。
ACK期限接入原worker等待时限，超时走既有speech_fail/epoch失效路径，不靠下一条用户命令才发现。

CANCEL不自动写硬件：

- ON尚在队列中：在同一TX mutex下移除它，回IDLE，保留已分配编号及硬件初始化记录。
- ON已发布：只设置stop_requested，仍等待其ACK；收到后由控制器显式发送OFF。
- ACTIVE：标记停止请求，由控制器发送OFF；不能再发ON。
- OFF在队列或在等ACK：不丢掉它，不伪装已结束。
- ACK超时/发布后不确定错误：不通过重发、下一次呼叫或手工quiet吸收旧ACK。

queued、等ACK、ACTIVE及RESET_REQUIRED都保留PM忙门禁和wakeup。
实际 `ccif_irqs_rearm()` 仍会正常解屏蔽IRQ，不因通话忙就阻断后续ACK；新增实际函数运行测试覆盖这一点。
这不是实机睡眠或SMP验收。

## RESET仅收尾共享索引，不是基带复位

`PECM30_SPEECH_CALL_RESET` **不复位MD、不发送AT、不重启服务/手机**。
它仅允许当前已配对AF21、无待发、RX已消费完的同一call/transaction执行：

1. 检查USIP guard/layout及CCCI布局，临时设置AP共享操作标记。
2. 屏障后重新读MD标记；MD仍在读取时恢复AP标记并返回EBUSY，不改任何ring索引。
3. 仅清CCCI三个ring的六个读写索引；原AP标记完整恢复，不清音频或参数内容。
4. 成功后将AP本地USIP cursor归0，并清本次parameters_valid/PARAMS_COPIED/VOICE_STARTED。
   USIP内存、private区和ADSP区域不改；下次ON必须重新复制参数。

部分写入、失代或成功后丢用户回执都保持故障，不重试不确定写入。
每次软件状态提交在IRQ锁下再次核对owner，避免scope检查与提交之间失代却清除状态。
初始化READY位仍只代表AP布局已准备，不是MD接受或MD ready证明。

**没有开放正常close/quiet绕过。** `speech_attempted`不因RESET而清除；写过硬件后close仍EOWNERDEAD。
目前可在同一持有fd内按受控流程准备下一轮，但真正正常释放还须Hostless/UCM停流、功放和资源owner收尾。
不能用本ioctl删除faulted/busy租约或证明整条语音链路安静。

## 验证与产物

`test-pecm30-speech-port.py` 8项通过，其中实际C/fops/ioctl/控制队列/重试/重装IRQ共**26组**通过ASan/UBSan：

- 用真实XML生成的48 KiB、真正SHP/USIP ioctl复制回执和实际128字节编码器，走两轮受控生命周期。
- 在途参数覆盖、坏info、未知命令、重复/错配/提前/迟到/失代ACK、旧call/transaction取消及计数器溢出拒绝。
- queued取消、ON已发布取消、OFF不被丢弃、deadline只在发布后启动和发布后不重放。
- cursor发布期间立刻注入ACK；ring复制期间失代/HS1不提交；CALL_CLAIM/RESET丢回执保留故障。
- AF21后MD仍读取时不清索引，成功仅改六个索引及本地cursor；close仍保留故障保护。
- 真正 `ccif_irqs_rearm` 在等ACK和OFF后仍解屏蔽IRQ，RESET后才允许软件idle/relax。

`test-pecm30-speech-call.py` 6项通过：

- 在原机SHA固定HAL的 `SpeechExtMemCCCI::resetShareMemoryIndex(0x178e30)` 上实跑，与完整52 KiB结果逐字一致。
- MD busy分支、AP标记保留、读者在AP标记之后启动，以及坏布局/未初始化/已有AP busy拒绝。
- 实际C的每次read/write失败点、写前/写后故障矩阵和前后哨兵，ASan/UBSan通过。
- 新64字节UAPI的host/ARM64固定布局编译通过。

仿真中锁、时间、mixer、MMIO与MD报文为明确fixture，不是物理SMP或MD验收；未知外部调用报错。
原厂依据沿用上一阶段封存的HAL及IDA原文，没有下载他人固件或改写旧证据。

最终模块：`out/pecm30-ims-speech-call-20261211/candidate-v4/pecm30-md-loader.ko`。
SHA256：`2db7353f97ea1ed79ebd580dfc865bdc0234837a970ed788b00ec6a73dbb01f2`。
#303完整W=1/modpost/link通过，依赖仍为 `pecm30-md-resource-owner`，精确前驱仍fcba模块；默认关闭。
同一实际C测试以AArch64静态程序在既有本地QEMU运行，26组也全部通过；不在手机加载它来做业务测试。

speech info13项、参数10项、USIP7项、CCCI6项、协议11项及AFE3项/4组实际C回归通过。
未并入旧v22六文件包，未重标旧pin或在当前faulted会话热换模块。

## 实机及剩余工作

只读核对固定serial `PECM30TEST000001`，仍原boot/#303、v19、MM106065/MUX2877。
provider inode、双lease/ready/plugin/bundle SHA、cached IMS状态、WLAN唯一路由、无ccmni0及MD exception0均与上一轮一致。
IMS仍未注册，旧单次冷恢复授权未复用。

本候选尚不支持managed模式下的在途参数更新/切路由、后续gain/mute命令、BT/USB语音或loopback。
下一阶段须把这些命令纳入同一事务，再补VoiceCall UCM/Hostless停流及正常owner释放，接入MM呼叫事件。
真实MD ACK形态/接受、运行时校准、5/58传输及运营商IMS注册仍须后续受控启动窗口验证；
不因暂不做短信/通话/联网业务测试而把完整目标标记成功。

证据：`artifacts/pecm30-ims-speech-call-20261211/`，目录700/文件600，含源码、候选、manifest、失败/通过日志及最终只读快照。
