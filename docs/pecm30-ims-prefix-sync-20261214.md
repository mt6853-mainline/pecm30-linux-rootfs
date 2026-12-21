# PECM30：IMS 注册结果与前缀确认交错（2026-12-14）

接 [重复通告驱动的准入入口](pecm30-ims-ra-client-20261214.md)。修复的是客户端对注册结果的判定，不是对运营商拒绝原因的猜测。手机已存放新入口，未发起真实 IMS 注册。

## 问题与修正

已有接口时基带可以先报告注册成功，MM 仍会轮询尚未到达的 IPv6 前缀。若 MM 返回快照后、客户端核对助手日志前恰好完成全局地址确认，日志已经有 `prefix-derived → sending → confirmed`，旧版按快照中的未确认位判为接口不一致。对 `Start` 返回值和随后的 `GetStatus` 都可以复现。

新客户端 `6b0aa09b` 只在原快照明确等待前缀、语音可用、同一接口和代次、日志以完整三项确认结束时进入同步。它先按已确认前缀重新做全部身份和 DMA 核验，再要求两次 `GetStatus` 的注册、承载、身份、语音和前缀都一致，不能仍在等待。最多 5 秒，不延长既有恢复时限或增加总采样上限。未完成的日志、反向变化、其他接口、VoPS 变动、持有者丢失和过期均不放行。没有第二次 `Start`、重配或新增 AT。原本完全没有收到前缀的注册仍不标成前缀已确认。

## 验证

- `artifacts/pecm30-ims-prefix-sync-20261214/`：原客户端两种时序均报 `MM and helper interface differ`。修复后 11 项测试通过。
- 无网卡 ARM64 对照使用相同正式插件、测试 MM、模拟基带和私有 DMA，令第二次已配置的注册查询先返回成功，随后才交付前缀。旧版实际重现上述错误，见 `guest-before.log`；`guest.log` 中新版一次启用、一次读回同步流程，语音与短信能力均可见，正常退役且无遗留租约，虚拟盘不变。不是运营商注册或业务成功证明。
- 实机目录 `/var/lib/pecm30-ims-ra-a7585fc8-a04797e3-sync`，时间线 `out/pecm30-ims-prefix-sync-20261214/timeline.py` 选 `--release sync`。使用前按 `files.sha256` 外部核验整个目录。正式 `a7585fc8` 的 29 项文件和原独立入口均未覆盖；仅更新客户端，配对的助手、驱动、NetAgent 和 codec 不变。新旧客户端共用按 boot 独占的尝试目录，不可换入口重试。
- `install.jsonl` 与 `passive.jsonl`：同一 boot `ec17b3da-190d-4d70-b298-7e429d4def15`，MM/MUX、NR 驻网、VoPS 和五块原始 NV 只读及哈希核对均通过。仍为 `engine=0`、`revision=2`、`registered=false`。未启用助手、加载模块、执行一次性检查、重启、发短信、拨号或做蜂窝联网测试。

```sh
python3 -IB scripts/build-pecm30-ims-prefix-sync.py --verify-only
python3 -IB scripts/test-pecm30-ims-prefix-sync.py -v
python3 -IB scripts/test-pecm30-ims-prefix-stack.py
```

两项测试加 `--baseline` 是旧版负对照，预期失败；请核对具体错误，不能把任意非零退出当作复现。
