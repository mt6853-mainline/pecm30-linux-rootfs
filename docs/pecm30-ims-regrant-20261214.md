# PECM30 IMS：重新注册时等待承载确认（2026-12-14）

接 [接口与承载确认顺序](pecm30-ims-interlock-20261214.md)。运行中的 #305 仍是 `237b03aa`，候选 `c243e84b` 未安装。本次没有重启、发起真实 IMS 注册、收发短信、拨号、启用音频或蜂窝数据。五块原始 NV 只读且完整哈希一致，未合并 COW。

## 修复

首次 Start 要求已经接收的承载通知均处理完毕。但 Start 返回后，`ims_control_check_registered()` 以前不再检查此条件。已有会话先丢失全部服务或部分服务，随后在 `EIMSPDN` 与 `EIMSPDIS` 尚未完成时收到 `CIREGU: 1,5`，会提前开放短信提交或分配新语音代次。五条失败用例见 `before.log`。这不是先前网络侧去附着的根因证据。

`scripts/mm-ims-control-pecm30.c` 先按最新报告撤销能力，持续有效的位不变。新增或恢复的位等待应答完成。最后一个回复的回调对等待注册和已注册两种状态重新检查所有权与当前报告；迟到的否定注册、PDN 重置不会被旧回执覆盖。原先的定时查询只用于仍在等待的 Start，没有增加查询或注册重试。

## 证据与限制

- `artifacts/pecm30-ims-regrant-20261214/`：104 项控制器、6 项核心及 1 项私有 D-Bus 测试通过。手机隔离环境 15 项 ARM64 控制器回放使用模拟终端、独立网络命名空间和 TUN。实机仅只读核实三项 D-Bus 接口、安装清单、被动状态和 NV；未消耗四项一次性检查。
- 首轮虚拟机的 `AT+CNMI=?` 未模拟，MM 没有公开 Messaging。第二轮依据本机 `artifacts/pecm30-telephony-20261208/services.log` 及 12 月 10 日归档的 `final-journal.log` 补齐初始化响应。`stack-interfaces.log` 对应三份完整来宾日志。使用 `-nic none`、模拟磁盘和终端、专用测试版 MM `c7dbf0cc` 与候选插件 `469237a4`。三项接口同时存在；未生成或发送短信、呼叫。
- LTE 模拟先丢失全部服务，PDN 待答、P-CSCF 待答、全部完成依次为 `0 → 0 → 5`。NR 模拟先丢失短信，语音仍有效，依次为 `1 → 1 → 5`。VoPS 撤回组拒绝准入。三组模拟盘摘要未变。这里的服务位是 MM 状态，不证明网络支持 VoLTE/VoNR 或 IMS 短信。
- `out/pecm30-ims-regrant-20261214/stage-v1` 绑定源启动 `661c6946-d985-4481-97ea-d510e460bd82`，98 个候选源仅改变控制器。正式包仍固定无测试接口的 MM `c137ecd5`，不得将 `ModemManager.guest` 用于手机。下一次安装前须验证回退与启动代次，不能重放上次交接脚本。

```sh
python3 -IB scripts/test-pecm30-ims-private.py -vk test_regrant
python3 -IB scripts/build-pecm30-ims-regrant.py --verify-only
bash scripts/test-pecm30-ims-stack.sh --regrant
```
