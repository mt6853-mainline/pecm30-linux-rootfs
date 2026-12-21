# PECM30 IMS：VoPS 撤回后停止授予语音能力（2026-12-14）

`8d71ca2c` 直接替换 [237b03aa](pecm30-ims-interlock-20261214.md)，包含 [c243e84b 的承载确认修复](pecm30-ims-regrant-20261214.md)。未单独安装中间版。#305 正常 Linux 已恢复，未尝试运营商 IMS 注册或真实业务。

## 问题和修复

启用配置之前已有撤回保护，配置发出后则仅由客户端拒绝准入。旧版在网络已报告 `+CIREPI: 0,1` 时，仍可能按 `+CIREGU: 1,5` 公开语音和短信两项能力并分配语音代次。五条用例都复现了实际 5、预期 4 的错误。这是受管服务授予问题，不是对历史网络去附着原因的判断。

`scripts/mm-ims-control-pecm30.c` 现在在语音配置发出后记录 VoPS 变化，撤回立即清掉语音位，保留原始注册事实及仍有效的短信能力。单独收到 VoPS 恢复不会重新开放语音。需要支持恢复后的新能力报告，或恢复后发出的注册查询返回有效语音能力，并满足原接口和应答条件。撤回前提交的查询即便晚于恢复才返回，也不能给语音授权。没有新增 AT、挂断、退订或重试。未改变纯短信配置及启用配置前的取消顺序。

## 验证

- `artifacts/pecm30-ims-vops-gate-20261214/`：`before.log`、`focused.log` 和 `private.log` 保存复现与 109 项控制器结果。核心 6 项、私有 D-Bus 1 项、准入 26 项、监听器及手机 15 项隔离回放通过。手机回放使用模拟终端与独立命名空间中的 TUN，不与真实基带交换业务数据。
- `stack.log` 与三份来宾日志：无网卡 ARM64 虚拟机使用正式插件 `f726334f` 和专用测试版 MM `c7dbf0cc`。LTE 与 NR 两组都经过撤回 4、支持恢复 4、收到新语音能力 5；第三组在注册前撤回，客户端拒绝语音准入，MM 原始能力为 5、可用位为 4。这里只检查服务状态，不证明真实短信、VoLTE、VoNR 或媒体工作。来宾模拟盘摘要未变。
- `replay.log`：手机 tmpfs 模拟三处中断并回退 74 项。正式包不包含测试版 MM。`proof.json` 同原安装的发布记录、回退对和 NV 验证一致。

```sh
python3 -IB scripts/test-pecm30-ims-private.py -vk test_vops_gate
python3 -IB scripts/build-pecm30-ims-regrant.py --vops-gate --verify-only
bash scripts/test-pecm30-ims-stack.sh --vops-gate
```

## 实机交接

源 boot `661c6946-d985-4481-97ea-d510e460bd82` 正常停止 MM，`native-quiesced`、零重试。两次核对无附着、无数据上下文，MD 与 SCP 有序释放。固定序列号临时启动隔离 boot `0dd316e7-57f9-4e5c-bb0e-f514b014fe5e`，核对 LK 遗留 MD 关闭，三文件交换从 `[0,false]` 到 `[3,true]`。两次均复核 SCP、RTC 0→8192 和 WDT 回执。没有刷分区、切换 USB 角色、写原始 NV 或合并 COW。

正常 boot `fcade229-a3a9-4cc8-9c0e-befedf6c7cd1`：MM 4686/4264，MUX 4430/4116（PID/开始时刻），正式 MM `c137ecd5`、插件 `f726334f`、bundle `0bc3d4e7`。四项服务 active、零重启，Messaging、Voice、IMS 接口均存在。5G NR home，WLAN 默认，语音 `claimed-idle`，无呼叫、普通承载或 DPMAIF，五块原始 NV 只读且哈希一致。未消费一次性检查、未启动专用网络助手。`out/pecm30-ims-vops-gate-20261214/` 的交接程序绑定旧代次，不可重放。
