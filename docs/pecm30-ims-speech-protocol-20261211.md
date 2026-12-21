# PECM30 IMS speech 报文与 MD Alive 握手（2026-12-11）

## 状态

> 续作：独立q0音频端口、异步TX及PM/退出保护已形成本地模块候选，仍默认关闭且未部署。
> 详见[音频端口候选与限制](pecm30-ims-speech-port-20261211.md)。以下保留协议阶段记录。

**已还原本机 speech 报文封装和 MD Alive 握手，完成独立 C 编解码/版本解析及原厂二进制对照；未部署。**
这是[通话音频内核准备](pecm30-ims-speech-20261210.md)之后的协议层工作，不是通话音频完成。
完整 IMS/NR短信/VoLTE/VoNR 目标保持，当前 IMS 仍未注册。

前轮冷包准备是实际进展，但没有取得新的受控重启窗口。本轮继续本地工作，未复用旧一次性冷恢复授权。
手机仍为固定 serial `PECM30TEST000001`、原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`，
MM106065/MUX2877和原 busy 双租约未改。仅通过 WLAN SSH 读取已有 kernel journal 和身份信息，
未发 AT、未启停 IMS、未复位、未加载模块、未切 USB 角色，没有短信、通话、播放声音或上网测试。
v22 冷包仍只暂存，未安装，见[冷部署准备](pecm30-ims-cold-package-20261211.md)。

## 直接原厂依据

只分析用户本机已经提取的 `audio.primary.mt6853.so`：
`f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95`。
IDA 分析使用新的私有 IDB 副本，原封存二进制/IDB哈希保持；没有执行 Android HAL。

| 原厂地址 | 已确认用途 |
| --- | --- |
| `0x16680c` / `0x166838` | 内部32字节 mailbox / payload 消息构造 |
| `0x1774ac` | 内部 speech 消息转 CCCI 用户头 |
| `0x177630` | CCCI 接收报文转内部 speech 消息 |
| `0x1b5228` / `0x1b4d0c` | 应答ID配对 / 同步类别 |
| `0x169718` | 将 `0xAFA0` 分派到 MD Alive，而不是 IPC loopback |
| `0x168be4` | 解析32字节 MD版本并调用 mailbox `0x2FA0,0,0` |
| `0x168734` | `0xAF20`/`0xAF21` 分别更新原厂 speech on/off 状态 |

同时从用户仓库 `Osilvfe/android_kernel_oppo_mt6853` 的既有 commit
`0322de2fcec98f0938b9475e1014eb8cb9ac64a3` 读取原始 `port_cfg.c`、`port_proxy.c`、`ccci_core.h`。
`ccci_aud` 使用 q0、TX5/RX4 和 `PORT_F_USER_HEADER`，不是 AT DLCI5/58，也不是 q6 IMS数据通道。
名称中的数字5不能作为两个接口相同的依据。

## 已纠正的启动包解释

本次只读 journal 找到同一真实 boot 的原始记录：

```text
[28.958582] data0=04035cb4 data1=0000003a ch=4 seq=32768 reserved=afa0002a len=58
[28.958659] payload 34 12 1a 00 20 00 01 00 01 00 55 aa 00 30 00 00 ...
[30.072427] data0=ffffffff data1=af700000 ch=4 seq=32769 reserved=00000000 len=16
```

重建的完整58字节包 SHA256：`a6162523cb67e3b796dab7b91cc18edd6c0c90dc5cb7d17f3799266a072726c4`。
它在原厂转换器中实际得到：

- ID `0xAFA0`，inline payload，type26、size32、分片 index/total均1。
- 版本头 `0xAA55`，modem version `0x3000`；其余28字节保留为未解释的 opaque 数据。
- 原厂 `processModemAlive()` 复制这32字节版本信息，随后调用 `sendMailbox(...,0x2FA0,0,0)`。
  对真实58字节输入的 Unicorn 执行已捕获这一实际虚调用参数；没有在手机发送回复。

因此，早期文档对该包的“C2K/疑似FS池描述/loopback internal test”解释不再成立。
当前 loader 的 q0/ch4 分支只保存/记录后消费报文，没有正式 speech 接收者；默认 `ctl4_reply=0`。
旧 `ctl4_reply` 原包 echo 不是原厂 MD Alive 应答，不应作为未来 speech 握手实现。
这定位了语音初始化缺口，**尚未证明与58口 IMS 订阅超时有关，不能用来宣布注册问题已修复**。

## C 协议层实现

新增 `scripts/pecm30-speech-protocol.c` / `.h`，只做内存转换，无 open/read/write/ioctl/mmap、
线程、服务、定时器或自动硬件操作：

- `pecm30_speech_encode_ap_user()` 精确产生原厂 `PORT_F_USER_HEADER` 侧的 AP mailbox/inline payload。
  mailbox固定16字节；AP payload为16字节头+6字节元数据+数据，sync为`0xA2A2`。
- **用户头不是已可直接写进 CCIF ring 的最终帧。** payload的用户 `data[1]` 为数据长+6，
  原厂 `port_dev_write()` 再改成实际整包长；channel和CCCI序列也由内核层处理。
  不把 HAL 内部3458处的长度成员或64位指针序列化成线上内容。
- `pecm30_speech_decode_md()` 验证 RX4、AF消息族、整包长度和`0x1234` sync。
  MD payload是16字节头+10字节元数据+数据，包含分片 index/total，不对称套用 AP 的6字节布局。
- MD payload 的 `data[0]` **可以非0**。本机真实值是`0x04035CB4`，原厂仅用`0xFFFFFFFF`区分mailbox，
  不能因非0把真实 MD Alive 丢弃，也不把这个值当主机可解引用指针。
- 整包最多3456字节，AP/MD inline数据上限分别3434/3430；显式小端读写支持未对齐输入。
  输出容量不足或坏消息不发布部分结果；payload借用输入packet内存，由调用者保持其生命周期。
- `pecm30_speech_parse_md_alive()` 只接受 AFA0、type26、32字节完整inline版本消息且分片index/total相等，
  不盲从mailbox中的共享内存偏移读数据，不把碎片当完整版本，不写 shared memory init 标志。
- `pecm30_speech_ack_ids_match()` 只复现原厂2F→AF、bit15置位的ID配对；
  不是命令成功、当前call所有权、注册或音频可用证明。报文codec不做呼叫状态机决策。

## 验证

`python3 scripts/test-pecm30-speech-protocol.py` 11项通过：

- Unicorn执行真实本机 ARM64 `configMailBox/configPayload/speechMessageToCcciMessage`，
  对照768组 mailbox向量及24组payload向量，覆盖128字节speech info、空数据和最大长度。
- 执行真实 `ccciMessageToSpeechMessage`，对照MD mailbox/payload、非0data0和两个分片索引字段。
- 执行真实应答ID配对，并确认speech on/off的同步类别为1、应答类别为129。
- 使用真实启动58字节包执行原厂接收转换和 `processModemAlive()`；
  日志/mixer边界及最终虚发送被内存hook替代，仅捕获`0x2FA0,0,0`，不进行任何host/device I/O。
- 错方向/通道/大小/sync、截断/尾随数据、错误版本消息和碎片均拒绝，失败输出不变。
- 实际C在ASan/UBSan下遍历全部AP payload长度/容量边界，检查重叠拷贝、空指针和
  60000组畸形缓冲区；ARM64 `-Wall -Wextra -Werror`对象构建通过。

首次负向测试误改了ID低字节、仍是合法AF族，已改为测试方向的高字节，失败日志保留。
随后核对旧实机记录发现非0data0是合法输入，修正了本轮初版decoder过严的0值限制，并加入原厂对照回归。
原 Hostless Speech/AFE 的3项Python与4组C回归同样通过，没有修改内核音频源码或媒体设备顺序。

固定构建产物位于 `out/pecm30-ims-speech-protocol-20261211/`：

| 产物 | SHA256 |
| --- | --- |
| `pecm30-speech-protocol.o` | `2e85531dff93175d8172b92f7bb805cf7d4549e51b9ee20e60c1a2531b565622` |
| `libpecm30-speech-protocol.a` | `30691a44ddc46adce9d2815094ad1d291bc8ffba0c23a172dd5b4047055dc422` |

## 仍需完成

1. 在实际MD资源世代里接入q0/ch4独立音频端口和TX5发送，正确处理用户头长度/CCCI序列/ring锁，
   不与既有control、FS、AT或IRQ/PM所有权冲突；当前codec没有假装存在`/dev/ccci_aud`。
2. 对新MD Alive做有所有权/异常/参数代次边界的正常初始化，完成共享内存与原厂语音参数同步，
   再实现真实call事件驱动的on/off/ack、取消、异常清理、codec/增益/静音。
3. 接上Hostless Speech/PCM2和VoiceCall UCM；媒体听筒/扬声器可用不等于通话音频可用。
4. IMS注册仍需另走前轮新冷世代/5+58只读传输验证，再处理运营商承载与注册；
   不在当前busy未知边界中发送音频握手试探，更不做短信、通话或联网业务验收。

证据：`artifacts/pecm30-ims-speech-protocol-20261211/`，目录700/文件600。
包含本机journal/58字节包、IDA原文、未改动原厂内核引用、测试失败/通过日志、源快照和SHA256SUMS。
