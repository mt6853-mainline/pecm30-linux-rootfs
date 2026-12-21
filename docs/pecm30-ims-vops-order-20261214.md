# PECM30 IMS：区分已被查询覆盖的 VoPS 撤回和新撤回（2026-12-14）

接 [正常关停和重启](pecm30-ims-retire-20261214.md)。本次修复的是本地可重现的准入误拒。没有证据表明真实 SIM 曾因这个条件而注册失败。

## 时序

旧版 MM 正确处理了先收到 `+CIREPI: 0,1`、后查询得到 `+CIREP: 1,1` 的顺序。此时 `vops-supported=true`，最后一条通知仍为假，这是正确的历史记录。但旧客户端不区分先后，无条件把最后一次撤回作为当前否决条件。`before-client.log`、`before-core.log` 保存了复现。

`scripts/mm-ims-pecm30.c` 在先决条件查询成功、原子发布时附带 `vops-query-indication-revision`。该值是向串口提交 VoPS 查询前的通知序号，不是查询返回时的序号。`scripts/pecm30-ims-admission.py` 仍要求当前支持语音；仅在两序号相等且非零时，历史否定通知可以被有效的新查询覆盖。若通知在查询进行中或之后到达，它仍然优先。逆序计数拒绝，旧插件缺字段时仍按旧规则保守处理。没有改变真实注册状态、服务能力、音频或发送策略，没有新 AT 命令。

## 验证

- 本地准入客户端 26 项、助手证明 11 项、核心 6 项、D-Bus 1 项和私有控制器 82 项通过。核心包含 ASan/UBSan 下的真实 C 回调，验证了同一条撤回在新查询之前及之后的不同作用。
- `bash scripts/test-pecm30-ims-stack.sh --vops-order` 使用 `-nic none` 的 #305 ARM64 来宾、真实插件和隔离模拟终端。LTE 保留无撤回基线；NR 在首次 `EMULTIIMS?` 时先注入撤回，后续 VoPS 查询为正，确认序号 1/1 和旧记录并存，完成模拟注册及复读。第三组在同样的初始条件下，注册通知前再次撤回，序号变成 1/2，准入拒绝，未将原始报告改写为失败。三组均检查正常释放、无重复启用及模拟盘不变。未验证真实运营商业务。
- `python3 -IB scripts/build-pecm30-ims-vops-order.py --verify-only` 核对 `out/pecm30-ims-vops-order-20261214/stage-v1`。delta `10198453daf5edaf46fa159af9b5e920107daee166863099d9f5e25612992e1b`，插件 `2484226d24f05d7a0537432c6b8751c91f04a353b45d397a8ebaf24e0178b64f`。按 `dda778bd` 的发布记录和历史回退文件构建，仅交换插件和 bundle。旧客户端固化在 `artifacts/pecm30-ims-vops-order-20261214/previous/`，原包可逐字节复核。

## 真机边界

手机 `/var/lib/pecm30-ims-speech-10198453` 仅预存。74 项原文件、两份回退文件、旧发布链、活动 boot 拒绝、五块原始 NV 只读及完整哈希已核对。在用系统仍是 `dda778bd`、boot `e5b4894a-7f73-42cc-a5ad-db04bcf43f47`。新客户端对旧插件只调用了 `GetStatus`，未重放检查、未申请注册、未启动网络助手、未进行短信、通话或联网测试。继续保留本次 boot 的一次性记录，不重用此前关停脚本。证据位于 `artifacts/pecm30-ims-vops-order-20261214/`。
