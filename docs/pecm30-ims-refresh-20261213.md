# PECM30 IMS 实机复查与配置期间脱网（2026-12-13）

## 活动手机

固定 USB 序列号、SSH 主机密钥、Linux 命令行、原 boot 和插件核对后，经系统总线指向现有 ModemManager 唯一属主。NR 本地驻网，未建普通 bearer，无通话。`GetStatus` 显示 `registered=false`、`mode=faulted`、`command-pending=true`、`durable-intent=true`、`revision=8`。单次只读 `Refresh` 在约 15 ms 返回 GIO 20（原命令所有者或端口忙/不可用），**在先决条件查询发送前被拒绝**，没有新的 `CIREG?` 结果。不能推断是网络拒绝或端口超时。前后两份租约、版本号和 DMA 计数未变。

`run=Y`、`ims_only=Y`，AP TX 0、RX 192、丢弃 2，未见硬件 fault。仅代表此 DMA 计数。旧版处于 [LHIF-v1 的故障会话](pecm30-ims-lhif-live-20261213.md)，没有 `ims_stop` 和 `ims_park`。在用插件的 `Stop` 拒绝 faulted，`Recover` 需要新的空闲 owner。未重复调用、热换、清租约、重置 DMA 或软复位。五个原始 NV 块只读，哈希与原存档匹配；74 项文件、3 项意图均未变。没有发短信、通话或联网测试。

## 重现与修正

私有接口控制在发出配置启用、尚未收到终结时仍处于 PREPARING。此时 `NW DETACH` 曾被忽略，先前到达的正 `CIREGU` 留在公开缓存。两种新用例在修正前均复现。现在仅在己方确实提交且正在等待配置启用时扩展失效窗口，清除两个缓存并保持 PREPARING。脱网间隙的正通知和首次查询不发布注册。新接口开始时推进版本，旧查询即使跨过首次 ifup 返回也不会覆盖新代次。停止期间仍处理相反证据；不增加命令、轮询或注册重试。

本地 GLib/ASan/UBSan 82 项；手机上独立命名空间、模拟终端与 TUN 8 项。`out/pecm30-ims-refresh-20261213/mm-v1` 由 `build-pecm30-mm-speech.py --compile --require-ims-prefix` 构建，插件 `12634ea448841522657cebe32a5258d2994d8618eef8c82b6a9064ff22f7b742`。与 [已预存的 1288451d](pecm30-ims-smsqueue-20261213.md) 相比只有控制器源码、产物和清单变化。这个修正尚未进入该预存包，也不是上一轮运营商注册失败的已证原因。

## 冷启动交接

`scripts/pecm30-ims-masked-exit.py` 只面向 #305 隔离系统已完整发布的 `1288451d`。须先独立冷关停，按 [隔离安装](pecm30-ims-early-20261213.md) 流程检查 LK、NV、交换及回滚件。脚本不执行安装，不停掉活动基带。默认 `--boot` 只做预检，实际动作另需匹配正常镜像的完整 SHA256。要求同一代 7 项已发布、原文件齐全、基带已掉电、SCP 已复位、DMA 和所有者不存在，独占部署锁后才可交接。主机须另行核对实际镜像和物理 USB 序列号。一次性尝试在写标志前落盘，出现异常不重试。退出后核验真实回执；正常启动后先运行预存准入客户端的只读检查，不加注册参数。

交接脚本 7 项单元测试通过。手机实际校验了依赖、原始 boot 拒绝和 tmpfiles 配置；**尚未从 #305 实际交接**。未将 USB 重插、SSH 断线或普通软复位当作完整掉电。证据目录 `artifacts/pecm30-ims-refresh-20261213/`，不对外分发。
