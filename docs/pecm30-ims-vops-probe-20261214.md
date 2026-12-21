# PECM30 IMS：初次注册查询期间 VoPS 撤回再恢复（2026-12-14）

## 缺口

[客户端复核](pecm30-ims-recheck-20261214.md)可以等候新结果，但只读状态本身不会刷新基带能力。若 5 口的首次注册查询尚未返回，2 口先后通知 VoPS 撤回、恢复，随后旧查询才返回已注册和掩码 5，旧控制器正确阻止了过期语音授权，却按仅短信结束 Start，取消尚未使用的查询。若此后没有新 CIREGU，语音可能持续不可用。此处是隔离复现的时序问题，不能解释为之前 #304 实网去附着的确切原因。

## 修正

`scripts/mm-ims-control-pecm30.c` 在 Start 仍在等待、首次查询提供语音能力但该能力需要更新、VoPS 已恢复时，提前使用原有的第一份复查预算。沿用原端口、租约、私有接口、承载应答和截止时间检查，短信提交忙、接口未确认、无预算或时间不足时不会为此再发查询。不会重发启用配置，也不在 Start 完成后发起后台查询。已有初查加两次复查的上限不变。若网络再次撤回或更新注册状态，查询结果不能覆盖更新的通知。

## 测试与实机边界

- `artifacts/pecm30-ims-vops-probe-20261214/` 下 `before.log` 记录旧版三例过早完成，`focused.log` 九例专项通过。`private.log` 113 项控制器测试、`core.log` 六项核心及 `dbus.log` 私有总线测试均通过。`phone.log` 为真机隔离命名空间、模拟终端和独立 TUN 的 11 项回放。
- `vops-probe.log` 中无网卡 ARM64 来宾使用候选插件、模拟 DMA、测试版 MM 和虚拟 2/5 口。在第一次查询待答时先后核对两个 VoPS 通知被处理；没有补发新能力通知。配置只启用一次，启用期间读回两次，第二次后语音和短信均可用，随后确认释放。此处不代表运营商 IMS、短信、VoLTE、VoNR 或媒体已实测。
- `out/pecm30-ims-vops-probe-20261214/stage-v1` 共 29 项，绑定源 boot `38bb5cd5-4f7a-4fd8-a9b8-b94dd1288bc7`，插件 `30e6f6b4`，bundle `8084ff13`，含前轮客户端修正。正式包仅使用 MM `c137ecd5`，不是测试版 MM。三个回退文件与当前实机版本逐字节一致。手机 tmpfs 模型在插件、服务、bundle 交换后分别模拟中断，恢复并回退 74 项。未在运行系统交换文件。
- 实机仍运行 `8d71ca2c`，四项服务 active、零重启，WLAN 默认，NR 本网驻留，语音 `claimed-idle`，五块原始 NV 只读、哈希一致。未消费检查、未启动 IMS 注册、未做短信、通话或联网测试；未重启、刷分区、写原始 NV 或合并 COW。

```sh
python3 -IB scripts/test-pecm30-ims-private.py -vk test_vops
python3 -IB scripts/build-pecm30-ims-vops-probe.py --verify-only
bash scripts/test-pecm30-ims-stack.sh --vops-probe
```
