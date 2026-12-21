# PECM30 IMS：网络脱离与接口下线（2026-12-13）

接 [有线选路候选](pecm30-ims-jack-20261213.md) 与 [旧现场](pecm30-ims-lhif-live-20261213.md)。这是注册状态失效处理，不是 IMS 已注册或网络拒绝原因已查明。实机当前仍在 #304 LHIF-v1。

## 现场和复现

脱敏时序保存在 `artifacts/pecm30-ims-detach-20261213/events.json`。开机后 230.454113、243.036788、281.018632 秒，5 口均返回 `+CIREG: 2,0,0`。298.071193 秒 2 口同批出现 `+CIEV: 3, 0` 和 `+CGEV: NW DETACH`。24.728 毫秒后 44 口才通知 transport 100 ifdown；298.491366 秒 45 口返回 `+CME ERROR: 5636`。不能将未注册归因于后来发生的脱网，也不能凭一次脱网判断已下线。

`before.log` 中，已注册、查询在途、拒绝下线三个模拟场景都因漏收这条通知而失败。实际旧现场从未观察到已注册。`serial.log` 证明 MM 1.24.2 的真实串口解析器把 5636 映射为移动设备未知错误 100，保留原始数字；现有模拟拒绝路径使用 100 是正确的。不能据此推断 5636 的原厂业务语义。

## 实现

- MM 通用 `set_cgev_unsolicited_events_handlers()` 仅在主副口订阅；`mm-base-modem.c` 会把没有显式标记的口选为备用。PECM30 有完整端口时主副通常为 1/45。只在 **不是当前主副口** 的 `gsmtty2` 加入精确 `+CGEV: NW DETACH`，与 CIREGU 共用一个匹配器，按线序处理。重新设置和销毁时停用另一模式的匹配器。其他 CGEV、主副口的全部 CGEV 及命令回复不归 IMS。普通数据有所有者时不转交私有控制器。没有按 CIEV 或 CIREPI 第二字段推断脱网。
- 私有会话等待注册或已注册时，控制器置 `private-network-detached`，清除旧选择，取消注册复查及前缀轮询，保留启动期限。撤销观察器注册、服务和语音代次，禁止提交。迟到的旧查询和正通知不能恢复这代服务。保留接口占用、真实 ifdown 终结处理和故障意图；下线拒绝时仍保留两份租约。成功下线后，下一次有效选择与 ifup 清除脱网标记，仍需新注册证据。未新增 AT 命令。

## 验证与交接

证据目录 `artifacts/pecm30-ims-detach-20261213/`。`counts.json` 计本地 14 套 214 项，含私有控制器 74 项和新旧冷交换安装/回滚各 15 项。`serial.log` 使用候选的实际匹配和安装函数、MM 1.24.2 串口及 CGEV 正则，覆盖六口、主副口降级、恢复和销毁，共 10 组配置各 180 种分片。`tun.log` 是目标手机独立网络空间内的 69 项 ARM64 回放，TUN 与真实 GLib 回调，终端和 DMA 为模拟。`load-*.log` 是手机隔离 MM 的五种虚拟配置，均未注册并正常退出。未接入活动基带进行测试。

候选 `out/pecm30-ims-detach-20261213/stage-v1` 共 29 项，含私有材料，不公开。98 项插件源码对照仅 `mm-ims-pecm30.c` 和 `mm-ims-control-pecm30.c` 变化。专用前缀仍必需，音频默认关闭。

| 项目 | SHA256 |
| --- | --- |
| ARM64 插件 | `8819bcad9dfb4e031ad8ad93903fdd62fccb39f4a77cf298a3d7e36832effb38` |
| delta | `ee9575a3da8867bffd139acd2aa4a7e936f3197b66d427be27f869f735e7110c` |
| bundle | `99faf8ad38e2d592925a7fba2b1d786a3b76b7a8f2d8dbff914949e3daa24865` |

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --detach --verify-only
python3 -IB scripts/test-pecm30-ims-report.py --voice out/pecm30-ims-detach-20261213/mm-v1
python3 -IB scripts/test-pecm30-ims-private.py -vk detach
```

`live.log`、`after.log` 两次通过主机密钥、序列号、启动 ID 及只读快照复核，原安装、双租约、EREG、五个原始 NV 块只读和哈希一致。`backup.log` 仅为 12 月 11 日现状备份校验。AP TX 0、RX 192，USB 未见目标，旧 DMA 运行且无有序停止接口。未重启、写原始 NV、合并 COW、换 USB 角色、刷写、重试注册或进行短信、通话、音频及联网测试。仍需独立冷关停并恢复 USB 后，按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换，验证实际前缀交付、45 口确认和注册。
