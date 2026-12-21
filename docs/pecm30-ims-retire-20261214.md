# PECM30 IMS：正常释放空闲语音通道并部署 dda778bd（2026-12-14）

接 [通话列表误绑定修复](pecm30-ims-match-20261213.md)。正常系统 #305 `e5b4894a-7f73-42cc-a5ad-db04bcf43f47` 已运行新插件。此次验证的是空闲状态下的关停、恢复和配置读取，不是有通话后的释放或运营商业务。

## 关停与两次临时启动

1. 原系统 `8c8385a5-f9e0-4100-a64f-f2cf6940f3e1` 无通话、无承载。确认旧发行版、进程、映射文件和 NV 后，由正式 `ExecStop` 完成 `native-quiesced`，重试 0 次，ModemManager 正常退出。内核由 `claimed-idle` 进入 `retired`，原语音意图自然消失，独占锁可取。未手工移除或归档意图。
2. MM 停止后 `CFUN?` 仍为 1，不能用服务退出替代射频关闭。一次 `CFUN=0` 后两次确认 `CFUN=0`、`CGATT=0`、上下文 0–8 均不活动。停 MUX 后 loader 引用清零，完成基带掉电、SCP 复位及第一代资源释放。
3. 对固定串号使用 `fastboot boot` 进入隔离系统 `c1d586e4-a9f4-4fb6-85a3-7c18ee4881a8`。核对上一轮落盘回执、关闭 LK 遗留的 MD，安装位置 `[0,false] → [2,true]`。仅交换插件和 bundle，核验回退文件、发布记录与安装目录，不更换 loader 和服务。随后临时启动正常系统。两次交接均在新系统取回原机 `result.json`，核对 boot、SCP、RTC 0→8192 和看门狗。主机原 SSH 超时是复位断开，没有重发复位。

## 重启后实测

- 四个服务 `pecm30-radio-start`、`pecm30-gsm-mux`、`ModemManager`、`pecm30-radio-ready` 均 active、无重启。MM 映射插件 SHA256 `d42efbcd2717552301bfdc6c57578a0421fe67ed33bf0d3236f06b17efc61dbb`。
- `claimed-idle`，RX 2、TX 1，SHM 和 USIP 就绪，语音参数未复制、语音未启动，无拒收、基带异常或语音错误。
- 本地驻网 `5gnr`，只读检查依次为 `InspectTransport`、`Refresh`、`InspectProvisioning`、`InspectConfiguration`。版本 3、multi-IMS 2、VoPS、SMS over IP 和 `report_eimsreginfo_urc` 均为真。`registration-known=true`、`registered=false`，控制器被动。一次性检查记录止于 `ready`，同一启动只可复核 `GetStatus`，不可重放冷检查或视为注册授权。
- 没有启动 IMS 专用网络助手、DPMAIF 或注册。默认路由为 WLAN，无普通数据承载、短信发送、通话或音频测试。没刷分区、没切 USB 角色、没合并 COW；`nvram`、`nvdata`、`nvcfg`、`protect1`、`protect2` 只读且完整哈希与既有基线一致。

私有证据 `artifacts/pecm30-ims-retire-20261213/` 与操作目录 `out/pecm30-ims-retire-20261213/` 在跨日前创建，脚本只适用于已结束的维护窗口，禁止重放。构建包在 `out/pecm30-ims-match-20261213/stage-v1/`。仍未验收真实 IMS 注册、NR 短信或 VoLTE/VoNR 媒体。
