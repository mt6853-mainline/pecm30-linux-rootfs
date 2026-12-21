# PECM30 IMS：完整插件回放与等待前缀期间的下线（2026-12-13）

接 [早到主叫进度](pecm30-ims-earlybind-20261213.md) 和 [脱网后的能力撤销](pecm30-ims-detach-20261213.md)。**本轮新增的是模拟注册闭环，不是运营商注册成功。** 当前真机仍为 #304 LHIF-v1，未部署候选。

## 复现与修复

原机曾在接口上线约 65 秒后收到 NW DETACH，再收到 100 下线，45 口下线确认返回 CME 5636。此次构造更早的脱网：45 口上线确认已经成功，私有助手仍在等待首个 IPv6 前缀，约 0.8 秒后在 2 口报告脱网，再过约 0.25 秒在 44 口报告同一接口下线。旧版 `earlybind-before.log` 中，控制器直接判定事务不明，助手准备回复 WAIT 时连接已断，45 口没有机会确认下线。此问题不是上次真机未注册的已证原因。

`scripts/mm-ims-control-pecm30.c` 区分 45 口确认前和确认后。在已收到上线 OK、等待助手确认且已明确脱网的窗口，只暂存一条同 transport 的纯下线。助手返回匹配 WAIT 后，继续走原下线流程，不重新发布已撤销的能力；出现前缀、错号、重复、在途更新等冲突仍停止。`withdraw-after.log` 中 45 口进入下线确认，模拟拒绝传至助手并得到 HELD，控制器进入 faulted，两个意图均保留，短信及语音均不对外可用。HELD 只表示保留而非释放，虚拟机退出不证明真实 DMA 可以关停。

## 验证范围

`bash scripts/test-pecm30-ims-stack.sh` 使用本地 #305 Image、ARM64 rootfs 中真实 MM 1.24.2、完整候选插件、私有总线和包内助手的 `serve`。QEMU 禁用外部网卡，独立临时空白 GPT 快照的五个同名块由 #305 在公布前置为只读；没有使用手机 NV 数据。模拟 MUX、AT 对端、基带、DMA 和所有权信息；六个 MM 串口为虚拟 Unix 端口。地址处理使用独立 TUN 和来宾内核，未装载手机驱动。该测试不验证真实 SIM、射频、网络接入、真实租约身份认证或媒体。三组回放均通过前置四项检查，模拟磁盘哈希不变。

- `volte-sms.log`：模拟 LTE 接入 16384。先返回 CIREG 成功，随后上线、取得双无限寿命前缀、45 口确认全局地址，检查服务掩码 5；停止后无配置、通知和 APN 租约。
- `volte-vonr-sms.log`：模拟 NR 接入 32768。先返回未注册，地址确认后才提供 NR EIREG 和 CIREGU，检查接入提示、注册和服务掩码，随后正常释放。
- `detach.log`：无前缀，按上述时序脱网。下线被拒后检查没有假成功或删除意图。不发真实 AT，不测试短信或通话，不联网。

`artifacts/pecm30-ims-withdraw-20261213/counts.json` 另列 11 套 208 项测试，包括 75 项助手集成、两版各 15 项安装及回退、11 项正常启动检查。手机旧版已确认实机启动脚本哈希与候选的未变文件一致；在回放的 74 项真实文件交换后运行 `verify_bundle` 和 `verify_pack`，使用实际模块 vermagic、依赖和模拟的 #305 uname。单独在手机无硬件沙箱中用第 18 版验证了真实 GetStatus 格式和六端口前置查询；拒绝错误运营商，也拒绝缺少只读块的 APN 配置。因此后续完整回放改在带模拟盘的虚拟机中执行，未减弱生产校验。

## 正常启动只读预检

`scripts/pecm30-ims-normal-check.py` 只适用于 [#305 隔离交换](pecm30-ims-early-20261213.md) 后的新正常启动。要求候选目录 `/var/lib/pecm30-ims-withdraw-a3b32c6c`，显式提供 `--boot` 和 `--installed-from` 两个不同启动 ID。必须使用隔离 root 环境 `env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB`。脚本检查板型、序列号、#305 notes、交换计划与已发布头、回退文件、插件映射、动态 MM/MUX 进程及 EREG 归属、六个内核模块、HS2、原始 NV 五块只读及哈希、MDOTA、数据关闭和被动 IMS 状态。只读取公开缓存，不调用 InspectTransport、Start 或 Stop，不启动助手。成功只表示可以继续评估后续检查，不授予启动权限。当前 #304 已在内核检查处拒绝，非实机正向验收。

第 19 版私有包 `out/pecm30-ims-withdraw-20261213/stage-v1` 共 29 项。98 个插件源只有控制器变化，插件 `9fd9741fd677c4bc906ff1a9cc59732f09e5f4e9686a2278619618bca7bd8700`，delta `a3b32c6cc0f88a5f5ac3e424c1e2264bcb72cab5ac4bba201a8799f8db0216d9`，bundle `b363c3a4e0d90f5bc12d92c43ed1650fefaf3db165b4dba8e8248cf6fec17129`。`python3 -IB scripts/build-pecm30-ims-incoming.py --withdraw --verify-only` 与原包校验通过。

`live.log`、`reject.log`、`backup.log`：目标 USB 序列号、SSH 主机密钥、启动代次、74 项文件、旧租约及原始 NV 核验通过；12 月 11 日备份为当时现状。旧 DMA 运行，AP TX 0，缺少有序停机接口。没有强停、复位、刷写、改变 USB 角色或合并 COW。实际注册验证仍需独立冷关停后再走隔离安装；不能使用旧维护许可或旧诊断入口。
