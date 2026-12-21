# PECM30：注册读回修复实机部署（2026-12-14）

接 [前缀确认后的末次注册读回](pecm30-ims-settle-20261214.md)。`e7855200` → `a7585fc8`，新包已实际装入 #305。此次验证冷部署和注册前查询，**没有发起运营商 IMS 注册**。

## 启动与保护

- 源 boot `245030a2-5670-4b49-924b-c04bb9364ddc`，固定目标串号、USB 和 SSH 主机密钥，重新绑定进程启动时刻、模块 inode、语音持有者与收据。验证 29 个暂存文件、74 项安装清单、三份回退、五块原始 NV 后，正常停 MM，语音已释放。两次核对无线电已关闭、无附着、0–8 上下文均未激活，再停 MUX、MD 和 SCP。
- 隔离 boot `b1ce66a2-02b1-4991-84ef-d06df5a58ee9`。MM 和 MUX 均 masked、inactive。确认 LK 遗留 MD 关闭，插件、服务和 bundle 交换位置 `[0,false]` → `[3,true]`，发布检查、回退与只读 NV 复核通过。两次交接都在下一次启动后取回 MD-off、SCP、RTC 0 → 8192 和 WDT 回执。不刷分区、不切换 USB 角色、不合并 COW。
- 正常 boot `ec17b3da-190d-4d70-b298-7e429d4def15`。约 66 秒和 220 秒时四项基带服务均 active、零重启。MM 4396/4362、MUX 4154/4221（PID/启动时刻），私有 MM `c137ecd5`，实际映射插件 `9bc93bb4`，bundle `78aefcad`。USB `device/configured`，默认路由 WLAN，五块原始 NV 只读且全量哈希一致。

## 注册入口

当前只能使用 `/var/lib/pecm30-ims-speech-a7585fc8/pecm30-ims-admission.py`（`c98daa00`），不要复用 `0c9461a81e87` 独立客户端或上一个 boot 的操作脚本。时间线选择 `--release settle`。`out/pecm30-ims-setlive-20261214/session.sh` 中的 `live` 是已退出的源 boot；正常运行的启动对取 `normal-id.txt` 与 `masked-id.txt`。

MM 的 Messaging、Voice 和 Pecm30.Ims 接口均可见。一次 `--refresh-only` 得到 revision 0 → 2、feature 3、multi IMS 2、VoPS 支持、报告模式 0、`engine=0`，注册状态已知且为否。`GetStatus` 确认仍为 passive，无 LHIF 请求、DPMAIF、普通数据承载或本 boot 的尝试记录。未消耗传输、配置、供应检查，未启动专用助手。NR 驻网不证明 IMS 已注册，未启用也不代表运营商拒绝。真实注册、短信和语音业务仍未验收。

证据目录：`artifacts/pecm30-ims-setlive-20261214/`。`source-reset.log` 和 `isolated-reset.log` 的 SSH 断开不是成功依据，应核对两份 `*-receipt.json`、`install.log`、`refresh.json`、`passive.jsonl`、`stable.json` 和 `final.log`。
