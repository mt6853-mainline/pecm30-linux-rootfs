# PECM30 IMS：`077cdcd4` 实机部署（2026-12-14）

接 [VoPS 恢复后的注册读回](pecm30-ims-vops-probe-20261214.md)。本轮将受限读回复核与 [客户端检查](pecm30-ims-recheck-20261214.md) 一起部署到 #305。未启动运营商 IMS 注册，不把 5G 驻网、配置文件或 D-Bus 接口可见视为业务成功。

## 实机交接

- 原 boot `38bb5cd5-4f7a-4fd8-a9b8-b94dd1288bc7`，发布 `8d71ca2c`。目标 USB 序列号、SSH 主机密钥、手机命令行、MM/MUX 进程及语音通道均核验；候选 29 项、原 74 项及回退对一致。MM 正常关停，`native-quiesced`、零重试；两次确认无附着、无活动数据上下文，再关停 MUX、MD、SCP。
- 隔离 boot `3c1d6ab7-7352-47f1-ad00-376c843e4087`，MM、MUX 未运行。确认五块原始 NV 只读，关闭 LK 遗留 MD 后才交换插件、服务配置与 bundle，位置 `[0,false]` → `[3,true]`，发布和回退对复核通过。两次临时启动都确认 SCP、RTC 0 → 8192、WDT 回执，未刷分区或切换 USB 角色。
- 正常 boot `c8ff8bda-573f-4185-9171-2bd08f1985f7`，MM 4745/4391、MUX 4492/4245（PID/启动时刻）。约 55 秒时 radio-ready 仍在启动、语音为 `unconfirmed`，不能当作就绪。约 92 秒及 133 秒均确认四项服务 active、零重启、语音 `claimed-idle`，真实进程映射包含 `30e6f6b4` 插件；MM 为 `c137ecd5`，bundle `8084ff13`。

## 使用边界

当前配套客户端在 `/var/lib/pecm30-ims-speech-077cdcd4/pecm30-ims-admission.py`。旧独立入口 `17434209` 只绑定前一发布，保留备用，不用于新安装。默认只读检查选择 `volte-vonr-sms`，未消费四项检查、未启动专用网络助手。原始 NV 五块重新校验只读及哈希，未合并 COW。5G NR 本网驻留，默认路由 WLAN，无普通承载、呼叫、DPMAIF 或 LHIF 请求，短信、语音与 IMS 接口同时可见。

`artifacts/pecm30-ims-probelive-20261214/` 保存两次交接回执、安装记录、`passive.json`、`entry.json`、`stable.json` 和 `final.log`。`out/pecm30-ims-probelive-20261214/session.sh` 可用 `verify_stage` 复核正常启动，但其中 `live` 为已退出的旧 boot，关停和安装脚本不可重放。未执行短信、呼叫、音频或蜂窝联网测试。
