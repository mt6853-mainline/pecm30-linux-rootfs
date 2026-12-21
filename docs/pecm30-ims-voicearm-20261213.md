# PECM30 IMS：语音监听启用窗口（2026-12-13）

接 [来电刷新](pecm30-ims-offer-20261213.md)、[服务能力](pecm30-ims-services-20261213.md) 与 [短信提交](pecm30-ims-smsgate-20261213.md)。本次修改语音事件监听，不改变呼叫制式、注册、拨号、接听或媒体策略。没有真实基带测试。

## 复现和修复

`artifacts/pecm30-ims-voicearm-20261213/before.log`：旧版五项失败。启用命令尚未终结时，早到的 EAIC 和 ECPI 被忽略，包括预告先到、振铃在终结后才到的情况。停用后的旧响应仍能重新开启上报。并发启用会重复排入命令，缺失终结可能返回失败却不提供错误；本地 MM 1.24.2 `src/mm-iface-modem-voice.c:2813` 在失败时读取错误消息。

- `scripts/build-pecm30-mm-speech.py` 将生成插件的语音启用、回包、停用及销毁接到 `scripts/mm-ims-voice-pecm30.inc`。每个实例最多有一个在途启用，重复启用不重复入队。停用和销毁立即丢弃暂存状态、清理刷新计时器；旧任务直到终结前仍占有启用入口，迟到回包返回取消。明确区分空字符串成功与缺失终结，失败不自动重发。
- 启用期间只在 CLCC 支持且已取得专用语音注册代次、端口归属有效时，用原解析器暂存七个槽位。既不保存原始行、号码或名称，也不提前绑定外呼对象、触发刷新或通知桌面。只有成功终结且代次仍匹配才采用状态并更新修订号；单独预告不触发刷新，原有效期不延长，已经释放的槽位不生成来电。有效进度按原机制合并为一次列表重读，继续支持短暂失败后有限重读。失败、取消、销毁或代次不匹配的状态不发布。
- 这不证明实际原厂会在窗口中投递来电。未实现或猜测 EAIC 自动批准、号码展示权限；不能因 IMS 注册撤回直接判定既有通话已挂断。

## 回放和交接

- `counts.json`：12 套本地 130 项最外层结果，包括 29 项语音回归和新旧两版各 15 项隔离安装与回退。`mm-port.log` 用实际 MM 串口与 CLCC 解析器验证 182 种分片。`phone-voice.log` 为目标机 ARM64 无设备沙箱的 28 项回放，包含生成插件中提取的启停回调与模拟命令终端。`phone-{locked,ready,lte,nr,withdrawn}.log` 为独立 MM、私有总线、虚拟端口的五项装载验证，均未注册。
- `changes.log`：98 个候选源仅 `mm-plugin-pecm30.c` 和 `mm-ims-voice-pecm30.inc` 改变。`out/pecm30-ims-voicearm-20261213/stage-v1` 是 29 项私有候选。插件 SHA256 `0cc6d988a886b64b47a9ffcae9fe35199bdd39c14b74cfaa0ac82d2bb36a88c3`，delta `194e69ac0ad061fb938bfa8a41e8632c2aa1b844c3ae79bf8de1319b7eb15988`，bundle `7cf0be434f9ec1d32f7ee3fa16e4cddc31098dabbb2924e9886e95918661aad4`。
- `live.log`：经 WLAN SSH 核对主机密钥、固定序列号、启动代次、74 项文件及原租约；五个原始 NV 块只读且哈希一致。`backup.log` 为 12 月 11 日现状备份八项通过，不代表实验前备份。真机仍为 #304 LHIF-v1、未注册、USB 未匹配、旧 DMA 运行且无有序停机接口。未合并 COW、热换、重启、刷写或切 USB 角色。没有真实短信、通话、音频、联网或注册测试。部署仍需独立物理冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换。

```sh
python3 -IB scripts/test-pecm30-ims-voice.py -v
python3 -IB scripts/test-pecm30-ims-report.py --voice out/pecm30-ims-voicearm-20261213/mm-v1
python3 -IB scripts/build-pecm30-ims-incoming.py --voicearm --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --voicearm
```
