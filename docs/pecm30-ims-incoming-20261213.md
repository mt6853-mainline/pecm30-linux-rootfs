# PECM30 IMS：来电状态和 MM 属性验证（2026-12-13）

接 [短信确认与状态报告](pecm30-ims-route-20261213.md)。本次在目标机上运行了独立 ModemManager、完整 ARM64 候选和模拟 Unix 端口，**未替换活动进程或接通基带**。真实系统仍为 #304 LHIF-v1，IMS 未注册。虚拟设备导出 Voice 不代表 VoLTE、VoNR 或短信已可用。

## 来电预告、释放与列表接管

只分析同机 `libmtk-ril.so`（SHA256 `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`）的 IDA 副本，证据保存在 `artifacts/pecm30-ims-incoming-20261213/`。

- `ril-policy.json`、`ril-asm.json`：`0x30b57c` 和 `0x24c318` 表明 EAIC 前五项包含 ID、号码、模式和序号。`0x25287c` 的批准请求用 ID 和序号，`0x311c74` 组装指示响应；这不是接听。`0x2522fc` 另有跨卡、视频、紧急与呼叫等待策略。本轮不发送 EAIC、不自动批准或拒绝、不模拟响铃，也不从尚未证实的字段推断方向或显示权限。
- `ril-ecpi.json`、`ril-progress.json`：`0x30d2b0` 对 ID 1–7 的 ECPI 133 做释放处理；`0x30afc0` 对缺字段用空串，`0x24b724` 在已有 IMS 呼叫时也可转交非 IMS 模式事件，`0x24cfd4` 按 ID 移除。只对已知槽位接受省略模式的 133；非空非法模式仍拒绝。短格式是否在本机真实出现尚未证明。第三项涉及回铃音，不当作来电方向。
- `before.log` 和 `before-release.log`：旧版重复预告能延长有效期，释放或 CLCC 接管后可能复活旧来电，旧查询能覆盖新预告，已有普通活动通话时误报振铃，短释放会残留。六个回归用例均先失败。现在按注册代次和 ID 分隔，每 ID 保留最近四个序号，预告有效 30 秒，重复抑制 60 秒，释放有效来电时重新计算抑制期。不要求序号递增。窗口是本地折中，不能保证更晚重放或短时复用必然可区分。ECPI 0 仍需匹配有效预告；号码、名称、SIP URI 不进槽位。
- 父类成功列表先清除同 ID 的所有回退状态，包括还未响铃的预告。父类报告其他活动通话时，新来电显示等待。有效新预告使旧列表失效，在途事件重读会重新排队；重复预告不排队。父类失败不伪装成功空列表。

## 目标机插件实例化

`out/pecm30-ims-incoming-20261213/load-sandbox.sh` 核对主机密钥、序列号、启动代次、MM 程序和插件哈希。独立用户、进程、网络与挂载命名空间，空 `/dev` 设备环境，私有 `/run`、`/etc` 和 D-Bus，禁用扫描、udev、QRTR 和休眠管理。仅连接沙箱内的 Unix 套接字。虚拟锁卡和就绪配置都不解锁、不启用调制解调器、不触发 IMS 注册。

1. 单纯加载插件成功，但实例化时 MM 生成的 `mm_gdbus_object_notify` 在挂载、移除额外接口时按 `hyphen_name` 通知 `ims`，原插件类没定义此属性。`locked-before.log` 在这两处均出现 `GLib-GObject-CRITICAL`，即使 `GetStatus` 能读也不能忽略。最初模拟器未应答而超时，随后在相同锁卡配置下完成 A/B 对照，排除超时的影响。
2. `scripts/mm-ims-dbus-pecm30.c` 和 `scripts/build-pecm30-ims-core.py` 在 PECM30 子类安装类型为 `PECM30_DBUS_TYPE_IMS` 的只读属性。读取直接取当前 skeleton 的接口；不添加第二个强引用缓存，不变更 D-Bus XML 或授权。验证父类属性、反复挂载、移除后为空和对象释放。`locked-final.log` 两次错误均消失；`ready-1.log` 显示就绪模拟路径进入 disabled，导出 Voice 和 IMS，`registered=false`，正常退出。模拟器不提供真实 SIM 标识、字符集和硬件总线信息，相关提示预期存在。这不是运营商注册失败的已证实原因。
3. `counts-final.json`：15 套 179 项最外层回归，通过的 D-Bus 套件内含 41 个场景。`mm-port-property.log` 使用本地 MM 1.24.2 串口和 CLCC 实现，102 种分片长度保留原回复，覆盖等待、释放与接管。`phone-voice-final.log` 在手机沙箱通过 13 项状态机回放，所用两份语音源与最终版逐字节一致；完整插件另以目标机自带 MM 1.24.2-2 加载验证。

## 产物与实机边界

`out/pecm30-ims-incoming-20261213/mm-v3` 插件 SHA256 `c30adca9244a8c2b56941ce6960ffb51f74be670d84d7eae1c8b79abc087dc83`。`delta-v2` 为 `c4cb5cd9c653bda75f5207bed960687bc51ac61f9b8e6c1b4729dfabb9c2a494`，bundle `cf922ec0e6fb70cb8bb2ed5d00c495aa8e46ce04d4ba9835ab74a9a755e36400`。采用私有 `stage-v2`（29 项，内部事务子目录仍叫 `delta-v1`），从当前 LHIF-v1 一次交换，**不能安装本轮 stage-v1**。旧事务及旧哈希均拒绝，安装和回滚测试使用真实文件副本及模拟硬件。

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --property
python3 -IB scripts/test-pecm30-ims-report.py --voice out/pecm30-ims-incoming-20261213/mm-v3
```

`live.log`：WLAN 只读快照与原归档相同，五个原始 NV 分区只读、哈希匹配；`backup.log` 核验 2026-12-11 现状备份八项，不是实验前备份。未合并 COW、刷分区、切 USB 角色、复位或重试注册。未实发短信、通话、播放音频或进行蜂窝联网测试。旧 DMA 仍在运行，无有序关停接口。实际升级需独立冷关停后执行 [#305 隔离流程](pecm30-ims-early-20261213.md)，不能在线替换控制面。仍待验证专用接口、IPv6 前缀与注册，并补齐原厂来电授权策略；不以 NR 驻网证明 VoNR。
