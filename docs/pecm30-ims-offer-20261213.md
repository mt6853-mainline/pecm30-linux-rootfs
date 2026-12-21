# PECM30 IMS：来电和最后释放的列表刷新（2026-12-13）

接 [相同前缀续期](pecm30-ims-renew-20261213.md) 和 [来电预告](pecm30-ims-incoming-20261213.md)。修的是 MM 的被动语音状态同步，不是 IMS 注册。**未部署到活动系统，未验证网络来电、VoLTE、VoNR、短信或音频。**

## 复现与处理

- MM 1.24.2 `src/mm-iface-modem-voice.c` 的 `reload_all_calls_ready` 在父查询失败时不报告列表；`call_list_foreach_count_establishing` 不统计已接通的呼叫。首次来电尚无对象、最后一个活动呼叫释放时都不能依赖周期轮询补救。旧插件的 `calls_reloaded` 忽略失败；如果没有下一条进度，来电可能不出现，最后一次释放也可能不生效。旧版还在收到 ECPI 0 时永久确定 IMS 等待状态，而父列表的活动呼叫只影响当前快照。
- `scripts/mm-ims-voice-pecm30.inc` 接管原插件进度与刷新回调。保留 100 ms 合并；授权会话的状态变化给予两次额外重读机会，普通查询失败后分别等待 250、750 ms。到期复核语音、CLCC、接口、注册代次和剩余次数。新进度可以抢占等待中的重试，在途进度合并为一次新读；重复事件不补充重试次数。取消、失去资格和旧代次不自行续读。失败不构造空列表；持续失败仍需下一次外部刷新，不伪造接通或释放。`scripts/build-pecm30-mm-speech.py` 在移除旧回调前校验模板哈希。
- `scripts/pecm30-ims-voice.h` 在有效 EAIC 与 ECPI 0 配对后只保存来电状态。成功查询先让同编号 CLCC 接管，再从剩余 IMS 和父列表中判断是否有活动通话；有则把待响铃项报告为等待。仅保持、已释放或被父列表改为保持的通话不算活动。不修改父列表的状态。依据原机 RIL `0x24cfd4` 对已有条目的活动通话判断；每份成功快照重新判断是本实现的同步策略，并非声称原厂每种切换都这样处理。

## 原厂约束

证据在 `artifacts/pecm30-ims-offer-20261213/`。`out/pecm30-ims-offer-20261213/check.py` 对照同机 MD 镜像复核 IDA 记录中的 681 个不同指令起址和 30 个字符串。`verified.json` 记录原厂启动日志 `android-ccci-dump-20261205.txt` 的行号、哈希和复用帧：DLCI 4、9 上先有 ECPI 全掩码，再有 EAIC 模式 3。`md-mode.json` 和 `md-configuration.json` 在 `0x901e00f0` 分离 2 与 3，前者将 `+0xc71` 置 1，后者置 0，再写 `+0xc70`，不可把另一分支的模式 2 当作等价配置。

`md-direction.json`、`md-fill.json`、`md-configuration.json`、`md-ecpi-serializer.json` 支持普通完整 ECPI 的第五项取自 `imc_cc_get_call_dir`，第六项是模式。不能由此绕过已有来电预告：原厂 `ril-ims-call.json` 的 `0x24cfd4` 对非 130 且找不到 ID 的事件提前返回；`ril-policy.json` 的 `0x2522fc`、`0x25287c` 和 `0x311c74` 涉及多类策略与指示响应。Linux 仍只配置 ECPI，**不发送 EAIC 设置、批准或拒绝**，不假定未配置时必然产生预告。后续须先核对预告的下发条件和原厂策略，再决定是否支持；本次没有放宽无预告的 ECPI 0。

## 验证与交付

- `before.log`：旧版七个新增场景均失败。`counts.json`：14 套 185 项最外层测试通过，含语音 21 项、三个版本各 15 项隔离安装/回滚。`mm-port.log` 使用真实 MM 串口和 CLCC 解析器，182 种分片均保留回复，验证等待、接管、保持及释放。
- `phone-voice.log`：目标手机独立沙箱 20 项 ARM64 合成回放，主循环实测重试延时 250326、750840 微秒。`phone-{ready,locked,lte,nr,withdrawn}.log`：独立 MM、私有 D-Bus、虚拟串口验证完整插件加载与退出；均 `registered=false`。不访问真实基带、音频、系统总线或外网。
- `build-check.log`：98 个候选源仅 `mm-plugin-pecm30.c`、`mm-ims-voice-pecm30.inc`、`pecm30-ims-voice.h` 变化。`out/pecm30-ims-offer-20261213/stage-v1` 为 29 项私有候选，插件 SHA256 `8e928ca96ef1d212120ef09ace90597b97b51455ddc3c05f6db5d2bed0bc5335`，delta `96bf1459eb59f786274c4106af8e756f285eb0c570c572ca1e42f88a68533c51`，bundle `8a8d1b2d22a736c0184d34e2cb2795656282b583833d93265b29b64d87915021`。保留续期版驱动与助手，仍从现场 LHIF-v1 一次冷交换，无需先装中间候选。
- `backup.log` 核验 12 月 11 日现状备份，不代表实验前备份。`live.log` 经 WLAN 核对主机密钥、序列号、启动代次、五个 NV 原块只读和哈希、74 个文件及租约，现场快照未变。#304 未注册，旧 DMA 仍运行、没有有序停止接口。未操作活动租约、模块或 NV，未重启；须独立物理冷关停后才可进入 [#305 隔离流程](pecm30-ims-early-20261213.md)。

```sh
python3 -IB scripts/test-pecm30-ims-voice.py -v
python3 -IB scripts/test-pecm30-ims-report.py --voice out/pecm30-ims-offer-20261213/mm-v1
python3 -IB scripts/build-pecm30-ims-incoming.py --offer --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --offer
```
