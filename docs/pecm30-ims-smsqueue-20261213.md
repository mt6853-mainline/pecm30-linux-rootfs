# PECM30 IMS：分段提交与段间接收确认（2026-12-13）

接 [共享 DLCI5](pecm30-ims-dlci5-20261212.md)、[提交资格](pecm30-ims-smsgate-20261213.md) 和 [实机预存](pecm30-ims-deploy-20261213.md)。只用了本地合成队列、无设备沙箱和无网卡虚拟机；没有向真实基带发短信、拨号、请求连接或注册。本次修复的是并发队列处理，不是对 NR 未注册的归因。

## 复现与改动

第一段仍在等待终结时收到需要确认的直送通知。旧版在拿到有效参考号后由 `pecm30_sms_submit_end` 发出接收确认，随后 `sms_next` 立刻申请同一个端口，必然得到忙。`before.log` 记录第一段已成功、确认尚未返回、原任务却已经结束。此前双段用例未插入接收事件，带接收事件的用例则只有一段。

- `scripts/build-pecm30-ims-core.py` 在生成的原生提交回调中先保存成功参考号、推进位置。只有原请求还有未入队的部分、提交仍允许且已有确认在途时，才把任务引用交给接收器。最后一段、存储路径、明确拒绝和缺少可靠终结不参与接续。不会重新提交已确认的段。
- `scripts/pecm30-ims-sms-receive.c` 只保留一个等待任务。等待时 `sms-submit-quiet` 为假，不允许竞争提交或新 IMS 配置；原接收确认队列照常排空。确认成功后交还原任务，仍通过 `sms_next` 逐段核验 IMS、命令端口、当前启用和发送能力。确认失败、停用、销毁、端口更换、请求取消或超过期限均不再发起下一段。12 秒是允许继续的单调时钟窗口，在确认回调检查，不是另一个抢占串口的定时器，也不修改底层终结超时。

## 证据

`artifacts/pecm30-ims-smsqueue-20261213/`：`cancel.log` 与 `phone-sms.log` 为本机 ASan/UBSan 及同机隔离 ARM64 回放，各 31 项。新增用例覆盖单确认、确认失败、停用、IMS 许可撤销、端口替换、超过期限、销毁、追加第二项确认、取消共九种交错。只用合成命令和模拟回调。`ims-core.log`、`ims-sms-receive.log`、`ims-dbus.log`、`mm-speech.log`、`ims-shutdown.log` 分别为 6、2、1、6、11 项通过。准入 19 项、助手证明 11 项、新旧两版冷交换各 20 项通过。

`guest/` 记录完整 ARM64 插件在 #305 无网卡虚拟机的 LTE 和 NR 模拟注册及释放；两次接口、前缀与 MM 结果核对通过，模拟磁盘不变。`phone-stage.log` 记录新包在手机内存副本中 3/7 处中断、恢复发布、实际加载候选插件、无调制解调器对象、74 项回退成功。`prestage.log`、`post.log` 和 `device.log` 为真实预存后核验：前代 74 项文件、七对回退、三份故障意图匹配，MM 与 MUX 均未重启，五块原始 NV 只读，旧 DMA 仍运行。未修改 COW、热换插件或进行重启。八项现状备份校验通过。

## 当前版本

`out/pecm30-ims-smsqueue-20261213/stage-v1` 的 98 项构建输入中只变更发送器、接收器和接收器头文件。插件 `0e48890d6151c6cf7d32ddb2d2ff2595399c7c5406160bcdc7ace3a9adf2e76d`，delta `1288451da32575ee07ceac9b945187fe869bef168ab8a97cebbad466a37a6184`，清单 `3bcef2bedb3ea906bf6e49a5ca4373f557dfaf236f3b94bf47b45a5a3ef21b1f`。

已在手机独立预存 `/var/lib/pecm30-ims-speech-1288451d` 及 `/var/lib/pecm30-ims-client-b2a3438e7fa3/pecm30-ims-admission.py`。旧版本 `f1220418` 未覆盖，旧入口副本见 `previous/`。当前脚本只核验新版配对。两者均从同一 LHIF-v1 前代交换，不得串行叠加安装。#304 没有已证明的旧 DMA 停机通道；须在独立冷关停后走 [#305 隔离流程](pecm30-ims-early-20261213.md)，当前没有实机 IMS 注册、NR 短信、VoLTE 或 VoNR 验收结论。

```sh
python3 -IB scripts/test-pecm30-ims-core.py -v -k integrated_sms
python3 -IB scripts/build-pecm30-ims-smsqueue.py --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --smsqueue -v
bash scripts/test-pecm30-ims-stack.sh --smsqueue
bash scripts/test-pecm30-ims-deploy-phone.sh
bash scripts/pecm30-ims-prestage-phone.sh
```
