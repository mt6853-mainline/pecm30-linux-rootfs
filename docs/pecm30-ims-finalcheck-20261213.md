# PECM30 IMS：启动完成和复读时重新核对语音、短信（2026-12-13）

接 [真实语音握手及四项只读检查](pecm30-ims-alive-20261213.md)。目标机仍是正常 #305 `8c8385a5-f9e0-4100-a64f-f2cf6940f3e1`、已安装版本 `87629d55`。**没有对真实基带发起注册、短信、通话、音频或联网测试。**

## 修复

`scripts/pecm30-ims-admission.py` 在 `Start` 之前检查 VoPS 和语音空闲状态，但曾在异步命令返回后仅凭注册状态、服务位和接口等判定整个组合成功。`before.log` 复现 9 项误判。典型情况是网络先撤回 VoPS，随后基带仍报告注册与服务位 5。两者不是同一指标，不应因撤回而删除基带实际报告或自动断开现有业务。

现在 `Start` 和 `GetStatus` 两份结果分别核对原代次、服务与接口条件，以及前置查询完整、VoPS 状态和最近的指示、短信提交空闲、SMS over IP 配置、语音停止/禁止标志和真实 `claimed-idle` 平台快照。任一步矛盾时不写入 `registered` 回执，保留尝试记录和原始状态，不自动清理或重发。此判定仅用于无业务的冷启动注册验收，不改变 MM 对现有会话的原始注册与业务事件。它并不证明语音媒体或短信业务已经可用。

客户端固定当前 `87629d55` 的 reader、清单和组件。手机上独立预存 `/var/lib/pecm30-ims-client-92416bcc703d/pecm30-ims-admission.py`，没有覆盖安装包、不自启。生成旧包使用归档的 `previous/pecm30-ims-admission.py`，固定 SHA256；`build-pecm30-ims-alive.py --verify-only` 与原发布清单完全一致。原包内的客户端未改变，不能把新版独立客户端误当成已替换的常驻服务。

## 验证范围

- 本地隔离 `scripts/test-pecm30-ims-admission.py` 23 项、`scripts/tests/pecm30-ims-admission-proof.py` 11 项通过。包含返回和复读之间失去 VoPS、平台不再空闲、接口代次改变及拒绝重放。
- `bash scripts/test-pecm30-ims-stack.sh --alive` 使用 #305、实机同版 ARM64 MM 插件、独立 D-Bus、虚拟终端及无网卡 QEMU。按已观察到的 `AFA0 → AF70` 顺序输入，两包收取、仅一次应答。LTE 和 NR 均通过四步检查、模拟注册、全局前缀复核和正常释放。第三组在模拟 NR 的 `CIREGU: 1,5` 前投递 `CIREPI: 0,1`，客户端拒绝误报组合成功，MM 保留原注册事实。夹具随后显式停止、检查租约和语音释放，不是客户端自动停止。三组虚拟盘哈希不变。
- 实机固定序列号、boot、已安装文件、原 MM 和语音持有者、五块 NV 的只读和哈希核验通过。只读 `GetStatus` 仍符合四步检查结束状态，新客户端对该未注册状态明确拒绝成功。未重放原检查、未启动网络助手、未调用 `Start`，本 boot 记录仍止于 `ready`。实机运营商、专用承载前缀、VoLTE、VoNR 与 NR 短信仍未验收。

证据：`artifacts/pecm30-ims-finalcheck-20261213/`。其中 `guest/` 是最后一次三组回放，`phone.log` 仅代表实机被动读取。
