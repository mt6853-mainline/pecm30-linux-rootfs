# PECM30：自主关停、#305 部署与语音实测（2026-12-13）

## 旧系统已经退出，不再运行旧预存和故障采集脚本

本次按用户要求自主重启。`65074539-a982-47d8-8dd3-911ba68700f0` 的控制面故障和三项意图已归档。原始 `handoff_allowed=false` 记录不变。原 MM 正常退出并保留故障记录，`SendSIGKILL=no`，运行时屏蔽 MM，保留原 MUX。不同于仅依据 NW DETACH 或单个 ifdown 响应判定释放，本次在原 1 口执行一次 `CFUN=0`，先拿到明确 OK，再两次读取 `CFUN: 0`、`CGATT: 0` 及 `CGACT` 0 至 8 全部未激活。没有补发未确认的 IMS 下线命令，也不把它视为旧 IMS 事务正常结束。

确认私有 netns、链路 DOWN 且无地址、驱动保持原映射、硬件收发空闲、指针稳定、没有新增请求或发送；关闭 MUX 再复核。正常停 DMA 后读到 `run/touched/pinned/enabled/fault/error` 全零，引用数 0 后才卸载。用已有物理释放流程停止 AP 服务、基带、SCP 和资源持有者，再核对供电、隔离、保护、源时钟。两次 RTC 标志读回均为 0 → 8192，均获得固定序列号的 bootloader fastboot，均只临时启动，不刷分区、不切 USB 角色。是确认基带断电后的整机复位，不是整机拔电。

- 隔离 #305 `cc70724c-0d63-4ecb-8076-edb59be2bf42`：五块原始 NV 自首次检查均只读，LK 遗留 MD 已关，`1288451d` 安装位置从 `[0,false]` 到 `[7,true]`。`scripts/pecm30-ims-masked-exit.py` 预检、执行及事后回执通过。
- 正常 #305 `1f3b1bfd-b4c4-4b65-b891-cd68ccc95a32`：插件 `0e48890d…`，不是上轮单独编译的未打包插件。HS2、4 项启动服务、`speech_port=Y`、`ims_stop_enabled=Y`，MD 异常 0，`fs_write_inplace=0`。再次核对已发布文件、两次重启回执、NV 哈希全过。5G NR 本地驻网，无普通 bearer，默认路由 WLAN。未尝试 IMS 注册、短信、通话或上网。

## 真实失败点

只读准入在 `ims_speech_state=unconfirmed` 拒绝。MM 的平台报告权限不符。实测 `CapBnd=0x2210c0`，但 `CapPrm/CapEff=0x221040`，缺少为子进程降权所需的 `CAP_SETUID`。在该机 systemd 262 上以独立进程重现：显式 `User=root` 加地址族限制时发生，去掉显式用户后正常。保留权限上限、`NoNewPrivileges`、地址族限制和文件保护。仅在 `/run/systemd/system/ModemManager.service.d/50-pecm30-speech-uid.conf` 临时设置空 `User=` 及 `SendSIGKILL=no`，正常重启一次 MM；实际 UID 仍是 0，三项权限均为 `0x2210c0`，ambient 和 inherited 均为 0。**临时配置不是发布件，重启后消失，原检查不允许额外 drop-in。**

修正权限后内核 `speech_client=Y`、MM `backend-attached=true`，但准备状态机报告 `Unexpected speech event, changed Alive or unsupported version during preparation`，`speech_rx_packets=2`、TX 0、`speech_fault=0`。当前 boot 日志未提供原始音频头；[同机既往记录](pecm30-ims-speech-protocol-20261211.md) 的 `AFA0` 加 `AF70` 是待核对线索，不是这次已确认的报文。下一步补充仅包含消息类型和版本的受限诊断，用原机输入验证先后顺序，保留未知消息和版本异常的拒绝；把已验证的服务修正并入下一版，不能用删检查或重放注册代替。

本次私有证据 `artifacts/pecm30-ims-radiooff-20261213/`，工作文件 `out/pecm30-ims-radiooff-20261213/`。按本次旧 boot 绑定的操作不能重放到当前手机。主机连接可复用旧 `session.sh` 的 `usb` 和 `device` 函数，但须用本目录的 `live-id.txt`，不要调用旧动作或旧镜像。
