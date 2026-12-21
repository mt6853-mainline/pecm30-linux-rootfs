# PECM30 IMS：正式部署 4003dd56 和隔离监听器验证（2026-12-14）

接 [入口和接口下线修复](pecm30-ims-ifdown-20261214.md)。本次已经把该包部署到目标机，替代 `5c310f33`。未进行实网注册，**不代表 NR 短信、VoLTE、VoNR 或媒体验收通过**。

## 实机交接

1. 正常启动 `e13012e3-3264-4b4c-8e0b-1ef24c5cccee`：核对固定序列号、WLAN SSH、旧发布和新包、原始 NV 五块只读及哈希、语音所有权和无业务状态。正式 MM 加载新插件的隔离实例正常退出。首次服务语法检查因沙箱无可写工作目录失败，补充临时挂载后校验通过，失败时尚未开始关停。
2. 正式 ExecStop 报告 `native-quiesced`、0 重试，语音 `retired`，所有者正常释放。射频只关一次，复读两轮 CFUN 0、CGATT 0、上下文 0–8 均未激活。确认 MUX、客户端、MD、SCP 和资源代次已释放，临时启动隔离 #305 `7ed9eb1e-54c6-4b13-a774-19578f5a8b47`。确认 LK 遗留 MD 关闭后，插件、服务、bundle 从 `[0,false]` 交换到 `[3,true]`，复核发布及回退件。
3. 再次临时启动正常 #305 `2ae4c680-e83e-4e4f-96a4-ea0743b766d1`，两次均核对前次落盘的 SCP、RTC 0→8192、WDT 回执。未刷分区、切换 USB 角色、写原始 NV、合并 COW 或强行清除租约。

## 当前状态

- 约 63 秒时四项服务已 active；约 223 秒再次核对均未重启，MM PID 4321、MUX PID 4086。实际 MM `bab35d4c`、插件 `0e6c734f`、bundle `1d0f36fd`，保留 MM 私有只读挂载及源文件。`/var/lib/pecm30-ims-speech-4003dd56` 的 29 项与本机一致。
- 只执行 `ColdSession` 的构造及 `guard(None)`、只读发布校验和状态读取。服务预检查、助手 main 的插件常量、客户端构造参数、运行插件一致。NR 接入 32768、本地驻网、无普通承载或通话、WLAN 默认；语音 `claimed-idle`，没有复制参数或启动音频，MD 异常、语音错误和 LHIF 请求均为零。五个原始 NV 哈希匹配。
- 仍处于 `speech-claimed-idle-before-transport-inspection`。没有调用四项一次性查询、创建真实尝试目录、启动专用助手或请求注册。旧窗口脚本与旧 PID 和启动代次绑定，不可重放。

## 监听器回放

`bash scripts/test-pecm30-ims-listener.sh`：使用实际包中的客户端、助手入口、Journal、SEQPACKET 和 SO_PEERCRED。在无物理设备、只有回环接口的沙箱中，助手模拟进程切换到另一个网络命名空间，检查切换前后监听 inode、持有 fd、日志写入者和启动身份不变。确认拒绝再次使用初始状态、transport 不符、前缀确认缺失和助手退出。主机与手机 ARM64 沙箱结果一致。

测试模拟管理器映射、systemd 状态、硬件、NV 和 DMA 事件，用子进程代替真实服务、命名空间链接代替网络句柄挂载，不执行真实的网络配置或 IMS 业务。证据 `artifacts/pecm30-ims-iflive-20261214/`，维护脚本 `out/pecm30-ims-iflive-20261214/`。
