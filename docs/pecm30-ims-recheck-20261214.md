# PECM30 IMS：正常重启与短暂语音撤回后的复核（2026-12-14）

## 实机

在 [8d71ca2c](pecm30-ims-vops-gate-20261214.md) 上执行一次受控重启，未重复安装或刷写镜像。旧 boot `fcade229-a3a9-4cc8-9c0e-befedf6c7cd1` 先正常停止 MM（`native-quiesced`、零重试），两次确认无附着和活动数据上下文，释放 MD 和 SCP，核对 RTC 0 → 8192 与 WDT 回执。同序列号 fastboot 临时启动原 #305 正常镜像。未切换 USB 角色、写原始 NV 或合并 COW。

新 boot `38bb5cd5-4f7a-4fd8-a9b8-b94dd1288bc7`，安装来源仍为 `0dd316e7-57f9-4e5c-bb0e-f514b014fe5e`。MM 4610/4264、MUX 4310/4095（PID/启动时刻）。服务全部 active、零重启，Messaging、Voice、Pecm30.Ims 三个接口可见。NR home、WLAN 默认、语音 `claimed-idle`，无普通承载、呼叫、DPMAIF、LHIF 或 MD 异常，五块原始 NV 只读且哈希与基线相同。

手机上独立入口为 `/var/lib/pecm30-ims-client-174342093203/pecm30-ims-admission.py`，仅手动使用，不自启。线上只跑了默认只读预检，未消费一次性四项检查、未启动专用网络助手、未请求 IMS 注册。旧的 29 项目录、正式 MM `c137ecd5`、插件 `f726334f` 与 bundle `0bc3d4e7` 均未替换。重启脚本已绑定旧 boot，不可重放。

## 修复与验证

旧客户端将语音短暂撤回视为最终失败，收到仍保留短信的注册结果后会立即退出。新客户端只在确有新撤回通知、原始能力仍包含 5、请求位为 5、活动位为 4 且各项证据一致时，允许在同一次请求内只读复核。VoPS 恢复本身不等于语音恢复；必须连续两次确认同一通知版本下的完整能力。仅有短信、通知过期、承载应答未完成、前缀回退、接口或所有者变化等情况不会授予语音。

自首次明确撤回起 8 秒内才可接受恢复，最多 12 份样本（含首次结果）。单次状态读取受剩余时间约束，其他校验若超时返回也不能放行。不会重新启动助手、重复注册、自动发出停止请求或删除租约。正常路径仍只读回一次。

- 主机 35 项准入、5 项 VoPS 控制器测试通过。手机独立无网命名空间内 9 项模拟准入及监听器回放通过，未接入真实基带。
- 无网卡 ARM64 来宾四组通过：LTE、NR、持续撤回、短暂撤回。持续撤回在 12 份仅短信样本后拒绝准入；短暂撤回按 4 → 4 → 5 → 5 确认。同一事务仅配置一次，模拟盘摘要不变。这不证明真实运营商 IMS、NR 短信、VoLTE、VoNR 或媒体可用。
- 证据目录 `artifacts/pecm30-ims-recheck-20261214/`，以根目录 `client.sha256`、`stack.log`、`stage.log`、`stable.json` 为准。`first/` 仅为追加过期通知检查前的中间版本，原始构建输入保留在 `previous/`。

```sh
python3 -IB scripts/test-pecm30-ims-admission.py -v
python3 -IB scripts/build-pecm30-ims-recheck.py --verify-only
bash scripts/test-pecm30-ims-stack.sh --recheck
```
