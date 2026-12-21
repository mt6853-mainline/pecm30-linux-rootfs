# PECM30 IMS：短信提交条件与分段中断（2026-12-13）

接 [共享 DLCI5](pecm30-ims-dlci5-20261212.md)、[按服务管理能力](pecm30-ims-services-20261213.md) 和 [私有 IPv6 通告](pecm30-ims-ndopt-20261213.md)。此次修改共用的短信收发入口，不是 NR 收不到短信的根因认定，也不证明基带选择了 IMS。

## 复现和修改

本地 `reference/ModemManager-1.24.2/src/mm-iface-modem-messaging.c:924` 的启用回调在直送通知设置失败后仍继续启用流程，不能凭接口存在推断设置成功。旧版本在注册了端口处理器、尚未完成设置时已经允许提交。`+CSMS=1` 的设置响应按 3GPP TS 27.005 §3.2.1 依次报告 MT、MO、BM，不同于 `+CSMS?` 的四字段读回。旧代码只核对 MT，忽略了表示可发送的第二项。旧发送器每段都申请 5 口，但该申请也没检查接收器是否被停用。

- `scripts/pecm30-ims-sms-receive.c:170` 要求本轮 `CMGF`、`CSMS`、`CNMI` 设置全部成功且 MO 为 1；停用和设置失败均清除该能力。MT=1、MO=0 仍可接收、归档和确认；BM 不控制发送。拒绝四字段查询样式、非法值和尾随换行。此处只处理命令口资格，不改变 IMS 能力位、现有终结超时、串口所有权或选择策略。`sms-submit-quiet` 仍表示没有提交在途或结果不明，并非发送许可。
- 第一段已入队后停用，不撤销原命令。若收到有效参考号，保留该段成功记录，下一段在入队前返回忙。恢复接收不会自动续发。无确定终结或端口更换仍沿用原保护，不自动重试。没有新增基带命令或回退端口。

## 验证与交接

`artifacts/pecm30-ims-smsgate-20261213/` 下 `before-{lifecycle,service,disable-between-parts}.log` 分别复现旧候选三个失败。双段场景原先入队 5 项（含 3 项设置），新版仅 4 项。`counts.json` 为本地 12 套、122 项最外层结果；包含 ASan/UBSan 收发回调及两版各 15 项隔离文件事务和回退。`phone-sms.log` 为同机无设备沙箱的 30 项 ARM64 合成回放，抽取实际发送和接收回调，使用模拟命令队列。`phone-{locked,ready,lte,nr,withdrawn}.log` 是独立 MM、虚拟串口和私有 D-Bus 装载完整插件的五项结果，均未注册。

`out/pecm30-ims-smsgate-20261213/stage-v1` 含 29 项私有文件。98 个插件候选源仅 `mm-sms-receive-pecm30.c` 改变，保留 ndopt 的 DPMAIF、私有助手与 NetAgent。插件 SHA256 `6578ee1f320d3d7dcd9b56c74b6e77c275f81cfb180a7c93c2cf5a274451a12c`，delta `38c0abcd852717d3f030108139e50b3830f1156880a2cdd94a08a0e6322b099a`，bundle `40410ba170fbb682e94090f616040bf0fe3b399dbd627447915194a2d7d79bc9`。

`live.log` 经 WLAN SSH 按主机密钥、序列号与启动代次核对，74 个文件、原租约、五个原始 NV 块只读及哈希一致。`backup.log` 为 12 月 11 日现状备份八项通过，不代表实验前备份。现场 #304 未注册，USB 未匹配，旧 DMA 运行且无有序停止接口。未合并 COW、刷写、重启、切 USB 角色、热换或进行真实短信、通话、音频、蜂窝联网和 IMS 注册。必须独立物理冷关停后才可按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换，不能在旧会话强停 DMA。

```sh
python3 -IB scripts/test-pecm30-ims-core.py -v -k integrated_sms
python3 -IB scripts/build-pecm30-ims-incoming.py --smsgate --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --smsgate
```
