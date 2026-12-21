# PECM30 #304 现场 IMS 注册和 NetAgent（2026-12-13）

## 已部署版本和边界

12 月 12 日晚至 13 日凌晨，按新的无人值守实机验证委托，只对 `PECM30TEST000001` 执行一次被动双阶段窗口。授权范围、校验值、日志在私有 `artifacts/pecm30-ims-live-20261212/`。不复用 v24 授权。两次控制交接均记录 MD 已关、SCP reset、RTC/WDT 复核，主机仅按序列号 `fastboot boot`，没有刷分区、切 USB 角色或第三次启动。已用窗口不可重放。

- 源 #303/v24 `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`，旧运行身份和租约匹配，单独保存原有故障边界。隔离 #304 `891c25ea-429f-4cd2-bca5-eaf7e072455d`，正常 #304 `7ce477f5-b82d-49aa-812d-a1240796183d`。隔离版曾见 debug-shell.service 失败；WLAN SSH 正常，未把 USB shell 列为通过。
- `out/pecm30-speech-cold-20261212/release-v11`：`200fdffee7824c47099c8fd4ce72bb3cce598a2047373fa067c696ba05bcd874`。`payload-v20`、`boot-v4`，正常系统 bundle `c2eb2baba865d53deb28c7fbe0e810d4eae47575a9fd185581bbc4955fb34c3a`，MM 插件 `792ab1ed5f0b5244705880876e6541f2cb8f247c62e69ff6784bfdff9d6271d6`。MM 4347、MUX 4174，generation 1，无重启。`speech_port=N`，音频平台被动，公用锁 root:audio 0640。
- 原分区 `nvram/nvdata/nvcfg/protect1/protect2`：启动前、隔离保护后及注册前后完整哈希与 12 月 11 日现状备份一致。隔离启动初期块只读位因重启重置为 0，控制器在服务被屏蔽时设为 1，保护后才进入安装。正常启动首次 SSH 即全部为 1，`fs_write_inplace=0`。未向原分区写入、未手改或合并 COW。块只读位不保证跨复位持续，更不代表 Android 只读。
- 首次安装在文件清单检查处中止。严格核实原清单后，单独把 `runs`、`assets/runs` 以及两处 `__pycache__` 移到 `/var/lib/pecm30-ims-verify-200fdffe/archived-v24`，共 13 轮历史、218 个文件、43 个目录。核对前后哈希和 inode，未删除记录、未放宽安装器集合检查。原隔离启动和文件事务继续至 `installed-inactive`。未来窗口需重新清点运行时产物，不得套用此归档清单。

## 本次唯一注册实验

`pecm30-radio-ready` 通过，普通数据未启用，默认路由仅 WLAN，无 `ccmni0`、DPMAIF、呼叫或 bearer；原 MDOTA 167 项只读挂载通过。`InspectTransport`、`Refresh`、`InspectProvisioning`、`InspectConfiguration` 通过，版本 3、VoPS 支持、`sms_over_ip=1`、`report_eimsreginfo_urc=1`。`InspectSmsPolicy` 和 v24 一样返回 Unknown error，`known=false` 且无 pending，不能推断无语音短信策略。没有再次查询或修改该项。

使用先前原机日志证实的 `volte-sms` 配置，只显式 Start 一次，未触发业务。`registration-journal.log` SHA256 `0d45f7c74aac8060d850e9832790f1b5ba9c27405acd979579ef4d4176e6e31f`，时间为启动后秒数：

| 时间 | 事实 |
| --- | --- |
| 339–340 | 1 口具名 IMS APN 两步写入及解锁响应通过；`prepared-mask=1` 不是读回或 PDN 成功。58 口订阅，2 口收到 `EIMSPDN: "init"`。配置获接受，初查 `CIREG: 2,0,0`。 |
| 341–342 | VoPS 正，2 口 `EDRETRY: "ims"`，44 口 `EIF` 请求 transport 100、ifup、family 2、链路本地 IPv6、reason 0。 |
| 353、391 | 两次注册补查都为 `2,0,0`。没有再次配置。 |
| 411–422 | `CGEV: NW DETACH`，100 ifdown；空 EDRETRY，随后再次出现 `EDRETRY: "ims"`，44 口 900 ifup，格式与上次相同。 |
| 430–431 | 90 秒总期限，发送一次关闭配置，EIREG 末字段 4→3→1，900 ifdown；没有 `EIMCFLAG: 0`，不能证明关停。 |
| 约 460 | 包含清理等待，总耗时 120.25 秒，控制器 `faulted`、`registered=false`，配置与通知意图保留，禁止热换或盲重放。普通驻网恢复，健康指标通过。 |

旧 v24 日志仅有空 EDRETRY，未见本次 44 口请求。不能单凭前后对比证明是 APN 配置导致，也不能把请求等同 `EIMSPDN: notify`、SIP 或运营商拒绝。本次未见 45 口接口确认；普通 worker 仅在有普通数据连接时运行，且只处理 transport 100、family 1/3。原机 `configureNetworkInterface` 先配置实际接口，`confirmInterfaceState` 再经独立命令通道上报。两次 ID 不能都写成 100，不能向未配置的接口发送成功确认。

## 本地后续候选，未部署

`scripts/mm-ims-pecm30.c` 统一处理 EIF，普通数据拥有 1/45/44 原对象时优先原样分发，不从 IMS 路径再消费。基于本轮 2 口 `EDRETRY` 和 44 口实际形状，只记录请求序号、ID、次数及配对冲突，不公开地址、不认定已注册、不发确认。`out/pecm30-ims-live-20261212/mm-v1/` 插件 SHA256 `81c8bfbab5534b7c14b39a26d02115b3542dbcec723040aca8c0a9f197871823`，96 项源校验、AArch64、无未解析 pecm30 符号，12 套 98 项本地回归通过，含普通数据优先、换口拒绝、释放、错序下线及两次 ID 回放。现场运行的仍是上面 v11。

## 原机接口映射与独立配置事务

IDA 复核同机 RIL（`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`）。`0x41a348` 将完整 transport 加入表，接口下标取模 100；`0x420ba0` 按余数找回完整编号，查不到返回 -1。`0x420abc` 查不到则不发，否则将完整编号、方向、地址类型交给原厂发送路径。100 和 900 都对应下标 0，但不能复用上次的完整编号。原机有 IPv6 RS 定时器，本轮没有实现或发送 RS；不能把链路本地地址配置成功当作已经获得可路由地址。

独立原型 `scripts/pecm30-ims-netagent.py` 使用已有 EIF codec。要求外部提供匹配的 IMS 独占身份、命名空间、ifindex、传输编号、单调代次、普通数据空闲和收发门关闭证明；`EDRETRY` 与 `EIF` 的时间相邻不是该证明。只接受本轮观测格式。配置前后检查命名空间、接口、路由、地址和 RA/DAD/RS 设置，生成一次 DLCI45 确认请求；支持同编号下线、结果不明冻结、旧回调和上线确认期间撤销拦截。没有打开 TTY，没有接到正式 MM 命令队列，也没有给普通数据 worker 放宽指令范围。

`scripts/test-pecm30-ims-netagent.py` 10 项测试通过，合计 **13 套 108 项**。在独立 user/net namespace 中仅使用 dummy 验证 Linux 本地 IPv6 配置与回收，生产驱动检查拒绝 dummy；测试替代驱动判定，不替代其余地址与路由检查。`replay.json` 使用实际日志的四个 EIF 事件、合成身份和合成回执完成两轮，无硬件 I/O。`post-guard.json` 复查手机：MM/MUX、provider 和租约不变，仍驻网但 IMS faulted，五个原分区全哈希再次通过。

下一步要建立真实 `ccmni0` 的独占身份来源、命名空间交接与回收、持久化事务及 MM 的 45 口调度。必须证明载波状态、重叠 ID、普通数据互斥和撤销后残留可处理；无此证明不得发 up。仍未验证短信、呼叫、语音或普通网络，仍无 IMS 注册成功证据。
