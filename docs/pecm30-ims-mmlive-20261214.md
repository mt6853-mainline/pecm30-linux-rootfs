# PECM30 IMS：联合部署和实机只读复核（2026-12-14）

接 [服务和插件联合包](pecm30-ims-mmservice-20261214.md)。当前正常 boot `e13012e3-3264-4b4c-8e0b-1ef24c5cccee`，内核 #305，已安装 `5c310f3305b107e9e0972e7874b9f571784f0ed7207f9e777ce10dd7da6b76a9`。该包包含 [通话音频状态复核](pecm30-ims-incall-20261214.md) 与 [VoPS 查询顺序](pecm30-ims-vops-order-20261214.md)。没有串行安装同一前代的 `10198453`。

## 交接与安装

1. 原 boot `e5b4894a-7f73-42cc-a5ad-db04bcf43f47`：检查组合服务语法、已发布的 `dda778bd`、74 项文件、回退件和进程身份。正式 ExecStop 正常退出并报告 `native-quiesced`、0 重试。语音通道 `retired`，意图正常释放。一次关闭射频后两次确认 CFUN 0、CGATT 0、上下文 0–8 均未激活。停止 MUX、卸载客户端、MD 掉电、SCP 复位、第一代资源释放均通过。
2. 固定串号临时启动隔离 boot `e097960f-8733-41df-bfa4-0ebb20ad91ed`，核验原机回执。关闭 LK 遗留 MD，三项交换位置 `[0,false] → [3,true]`，复核插件、服务、bundle 及回退对。第二次临时启动正常系统后验证隔离退出落盘回执。两次交接均为 RTC 0→8192、SCP 已停止；原 SSH 断开后未重复发复位。
3. 未刷写分区、切换 USB 角色、手动清理意图或合并 COW。五块原始 NV 全量哈希与既有只读基线一致。

## 正常系统

- `pecm30-radio-start`、`pecm30-gsm-mux`、`ModemManager`、`pecm30-radio-ready` 全部 active，重启次数为 0。MM PID 4593，启动时刻 4255，MUX PID 4350。复查进程未替换。
- MM 进程视图 `/usr/bin/ModemManager` 是只读私有挂载，进程 exe 哈希 `bab35d4c173cbb5502e74ad2130eae14ce43fa010b08527abc41aa0d5c53f583`，与预存非测试版同一 inode。主机视图系统文件仍为 `271fd0f8bd4796e2f376a85725977e4d524d9ef4c44e9bca45f65ae9eac8d88a`。实际映射插件 `2484226d24f05d7a0537432c6b8751c91f04a353b45d397a8ebaf24e0178b64f`。
- 5G NR 本地驻网。完成 `InspectTransport`、`Refresh`、`InspectProvisioning`、`InspectConfiguration`，每项仅调用一次。功能版本 3、multi-IMS 2、VoPS 支持，查询与通知序号均为 1；SMS over IP 和报告配置均为真。`registration-known=true`、`registered=false`、控制器 passive。档案 `ready` 仅说明检查完成，不是注册证明或授权。该 boot 后续仅可通过 `GetStatus` 复核，禁止重放冷检查。
- 语音空闲持有，RX 2、TX 1，SHM 和 USIP 就绪，未复制通话参数、未启动语音，无拒收或异常。默认路由 WLAN，无普通承载或通话，无 DPMAIF、专用网络助手或注册尝试。未做短信、通话、音频及联网测试。**仍未证明 IMS 注册、NR 短信和 VoLTE/VoNR 媒体可用。**

证据 `artifacts/pecm30-ims-mmlive-20261214/`；操作目录 `out/pecm30-ims-mmlive-20261214/` 绑定旧启动与进程，不可重放。当前运行需要保留 `/var/lib/pecm30-mm-incall-bab35d4c/ModemManager`，不能删除为旧预存文件。
