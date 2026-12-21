# PECM30：NR 下的 IMS 注册前查询（2026-12-14）

接 [主叫进度修正与冷部署](pecm30-ims-fastcall-20261214.md)。语音编号复用暂不展开。当前目标是区分无线网络能力、基带注册状态和实际 IMS 专用承载，不能用前两者推断第三项。

## 实机

`e7855200`、boot `245030a2-5670-4b49-924b-c04bb9364ddc`。原 `GetStatus` 有一次正向 VoPS 通知，但 `registration-known=false`。通过原 MM 的 `Refresh` 只读请求 DLCI5 的 `EMDVER?`、`EMULTIIMS?`、`CIREP?`、`CIREG?` 后，revision 从 0 到 2，feature 3、multi IMS 2、VoPS 查询与通知均支持，注册报告模式 0，`registration-known=true`、`registered=false`。这次未启用 IMS，不能判定运营商拒绝。MM 4618、MUX 4353 未变。五块原始 NV 只读且哈希一致，无 DPMAIF，未调用一次性检查、网络助手或 `Start`。未发短信、拨号或测试蜂窝联网。

## 后续入口

旧客户端拒绝已经查询过 `prerequisites-known` 的现场，见 `before.log`。本次启动应使用 `/var/lib/pecm30-ims-client-0c9461a81e87/pecm30-ims-admission.py`，不使用 stage 内的旧准入客户端。独立客户端仅绑定该发布；默认只读，`--refresh-only` 和注册互斥，不创建正式尝试记录。正式流程仍须四项检查，不能跳过 `Refresh`：返回值与后读均须同代次、revision 恰好增加 2（前置能力和注册各一次），过期缓存或竞争报告均拒绝。一次性配置、传输、承载和活动用户防护不变。

`python3 -IB scripts/build-pecm30-ims-nr-ready.py --verify-only` 检查客户端绑定。`scripts/test-pecm30-ims-admission.py` 39 项通过。`bash scripts/test-pecm30-ims-stack.sh --nr-ready` 验证无网卡 ARM64 模拟机：预查询、正式预检、启动内复核分别读取一次 VoPS，模拟单次启用与注册读回成功，模拟盘不变。初次测试脚本遗漏第三次复核，现按阶段验证。证据 `artifacts/pecm30-ims-nr-ready-20261214/`。实际运营商 IMS 专用承载和注册仍未验证。
