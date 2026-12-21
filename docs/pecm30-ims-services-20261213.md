# PECM30 IMS：分别管理短信与语音能力（2026-12-13）

接 [注册与接口换代](pecm30-ims-rebind-20261213.md) 和 [服务状态边界](pecm30-ims-boundary-20261213.md)。此处只处理已获完整注册后服务能力的变化，不是对运营商策略或实际注册成功的认定。未发起真实注册、短信、通话、音频或蜂窝联网测试。

## 旧行为与验证依据

`artifacts/pecm30-ims-services-20261213/before.log` 复现四项错误。配置语音和短信且完整注册后，原控制器只要失去其中一个服务位就整体退出已注册状态：短信仍在时禁止提交，语音仍在时清掉可用代次。反过来，如果基带比配置多报能力，旧状态接口会将未请求的语音、视频报为可用。原机 `0x3c6e04` 按十六进制读取 CIREGU 扩展字段，见 [原厂解析](pecm30-ims-session-20261212.md)。最初夹具 `before-hex13.log` 误用 13（十六进制 0x13），不能证明视频问题；改用 D 或带引号的 0d 后才出现预期的旧版视频误报。

## 新行为

- `scripts/mm-ims-control-pecm30.c` 对受管会话区分请求能力与已生效能力。初始 Start 仍须配置接受、注册为正、明确具备全部请求位，并通过原端口、承载和私有接口条件。只收到部分位不能让首次 Start 成功，接口断开、无能力字段、全部服务丢失后也不能仅凭部分位恢复。
- 同一次完整注册的连续期间，先撤回消失的能力，再处理可恢复的能力。语音 1 撤回而短信 4 仍在时，语音代次立即无效；新语音能力在接口操作结束后才分配新代次。短信撤回而语音持续时，原语音代次不变，短信提交立即禁止。提交仍检查任务、串口、租约、原配置所有权及接口忙状态。不新增任何基带命令，不选择或重发短信。
- `scripts/mm-ims-pecm30.c` 保留原始 `registered`、`capabilities-known` 和 `capabilities`，受管状态的 `voice-available`、`sms-available`、`video-available` 只公开已生效且仍有报告的位。`configuration-control.requested-services` 是最近配置的请求掩码，`active-services` 是当前受管会话的有效掩码。`mode=registered` 在已有会话中不表示所有请求位都还在，按具体服务判断。被动模式保留原有观察语义；两个受管掩码不是被动报告的替代。语音位不区分 VoLTE 和 VoNR，不能据此判断呼叫技术。

## 证据和交接

- `counts.json`：14 套本地最外层 191 项，包含 56 项隔离回调及三版各 15 项文件事务与回退测试。`tun.log`：目标机独立命名空间中 56 项 ARM64 回放，使用真实 TUN、控制器源回调、包内助手和模拟 AT/DMA。核对原始能力与请求、活动掩码，覆盖忙时恢复、两次接口上线和原端口替换。`phone-{ready,locked,lte,nr,withdrawn}.log` 在独立 MM、私有总线、虚拟串口中加载完整插件，5 种配置均 `registered=false`，两个受管掩码均为 0。
- `build-check.log`：98 个候选源仅 `mm-ims-control-pecm30.c`、同名头文件及 `mm-ims-pecm30.c` 改动。插件 SHA256 `646265f4b1be89d9f385b5d5e4d9168f9279d46e6fbec8ee6e39d3bdb95e39aa`。`out/pecm30-ims-services-20261213/stage-v1` 为 29 项私有文件，delta `1b36c294650c2adc58d0937bdbc635c63246e8bec15e9e75b17f4f4de0b14d50`，bundle `589e6828b2111ca8f124405bf458a7c07a92f388512e928424b2d2e08312f3fe`。旧 rebind 包校验未变。
- `live.log`：WLAN SSH 核对主机密钥、序列号、启动代次、74 项文件和原租约，#304 仍未注册，USB 未匹配，旧 DMA 运行且无有序停机接口。五个原始 NV 块只读及哈希校验通过，`backup.log` 为 12 月 11 日现状备份八项通过，非实验前备份。未合并 COW、热换、复位、改 USB 角色或刷写。新候选未部署，仍需独立物理冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从当前 LHIF-v1 一次交换。

```sh
python3 -IB scripts/test-pecm30-ims-private.py -v
python3 -IB scripts/build-pecm30-ims-incoming.py --services --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --services
```
