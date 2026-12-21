# PECM30：IMS 单次注册与返回值一致性（2026-12-13）

接 [前缀读回](pecm30-ims-readback-20261213.md)。原冷包的只读检查只接受检查前的初始状态；旧 LHIF 诊断入口则固定旧版本、旧助手参数与 LTE。现有新入口连接同一 MM 实例的检查、专用助手和注册结果复核，不沿用旧诊断程序，不默认启动助手。**未部署，实机运营商注册仍未验证。**

## 发现的实质缺陷

旧 ARM64 回放只检查 `Start` 命令是否退出成功，再读另一次 `GetStatus`。改为直接检查 `Start` 返回的字典后，LTE 首查注册通过，但模拟 NR 收到 `+CIREGU: 1,5` 后，`Start` 返回的 `registered` 仍为假。相同程序在本机私有 D-Bus 也能重现。此处不是 NR 独有问题，而是通知与查询两条完成路径不同。不能用它解释未收到成功通知的原实机故障。

`scripts/mm-ims-pecm30.c` 原先先通知控制器，控制器可能在主上下文立即完成异步任务，D-Bus 已取走旧快照后才更新公开注册观察值。现在先发布这条有效注册观察，再将同一行交给控制器完成任务，保留私有接口空窗过滤、所有权、停机矛盾及命令在途判定。其他消息顺序不变。`scripts/tests/pecm30-ims-dbus-runtime.c` 从主上下文分发通知，直接断言 `Start` 返回的注册、语音、短信和能力 5，而非延后查询代替。

## 入口与边界

- `scripts/pecm30-ims-admission.py` 是独立工具，不在系统服务中自启，不修改 35 项安装目录。仅接受对应 #305 冷交换后的固定 stage 与 reader、两次不同 boot、原机序列号、首代资源、相同 MM/MUX/总线和独占语音持有者、已验证 NV、无普通数据及用户活动。默认只读检查。明确注册入口限制单一 LTE 或 NR 与对应配置，混合制式不猜测。没有短信、拨号、普通数据接口或任意 AT 参数。
- 实际尝试前按 boot 独占创建目录。逐步记录并刷盘；`InspectTransport`、`Refresh`、`InspectProvisioning`、`InspectConfiguration` 每步分别核验返回与当前状态，不将已检查状态误作初始状态。复核后仅启动一次 `--serve-speech-handoff-prefix-once` 助手，复查服务 PID、命令行、日志、私有端点与目标 MM，才调用一次 `Start`。结果及后读必须同代、同一已确认接口且包含两个有效能力位；早于全局地址的注册不冒充前缀确认。异常不自动重发、重启、清除租约或复位。该路径只供后续在允许的维护条件下使用。
- 当前版本为 `out/pecm30-ims-admission-20261213/stage-v1`。delta `f122041823138b36f8cfa5d701d9509ca4b25c28b98468888412842e7395faf1`，清单 `555b5fab3a9c9a147a014c41c775142f2605ff8355ef049bdfbc10a9367c3956`。ARM64 插件 `ad03e7b3f7bd2702887185bb2f5ccbe14470a80a9f29dbc66c7a9647c225bb7b`。98 项构建输入中仅 `mm-ims-pecm30.c` 改变。旧 `readback` 冷包仍可独立核验。

## 证据

`artifacts/pecm30-ims-admission-20261213/`：`before/volte-vonr-sms.log` 和 `dbus-before.log` 为原缺陷；`fixed.log`、`guest/`、`dbus-fixed.log`、`phone.log` 为修复后记录。两次虚拟机运行均使用 `-nic none` 与虚拟磁盘快照。新包两种模式各一次合成启用，`Start` 和 `GetStatus` 一致，随后释放。虚拟机运行候选插件和实际 D-Bus 客户端，端口、DMA、资源及网络回应为模拟，助手由测试夹具提供；未验证实机 systemd 启停、真实 DMA 和运营商。手机端 41 项使用隔离的 ARM64 控制器、私有总线和模拟终端，不接触活动 MM。`admission-v4.log` 为 19 项入口测试，历史状态缺少的新增字段只在夹具中补齐。私有控制器 80 项、冷交换 20 项、IMS core 6 项、MM 语音 6 项、语音交接 12 项、语音 30 项通过。

```sh
python3 -IB scripts/build-pecm30-ims-admission.py --verify-only
python3 -IB scripts/test-pecm30-ims-admission.py -v
python3 -IB scripts/test-pecm30-ims-dbus.py -v
python3 -IB scripts/test-pecm30-ims-park-isolated.py --admission -v
bash scripts/test-pecm30-ims-stack.sh --admission
```

`post.log` 确认真实设备 #304 的 74 项文件、三份故障意图与代次 2 未变，五块 NV 原始设备只读且内容一致。没有强停、重启、切 USB 角色、刷分区、合并 COW、向真实基带发送命令或做业务测试。部署仍需 [独立冷关停及隔离检查](pecm30-ims-early-20261213.md)。
