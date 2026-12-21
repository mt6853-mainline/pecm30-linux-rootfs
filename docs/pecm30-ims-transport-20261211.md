# PECM30 IMS 58口生命周期修正候选（2026-12-11）

## 结论与现场

**已确认原实现缺少58口全生命周期持有保证；已完成冷启动候选和原生写前就绪检查，未部署。**
这修正的是确实存在的开关口漏项，尚未证明它是上轮58口超时的唯一根因，不能据此声称 IMS 注册已恢复。
完整 IMS、NR 短信、VoLTE/VoNR 和通话音频目标继续，未缩为“端口存在”或“离线测试通过”。

现场仍是原 boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`/#303，固定序列号 `PECM30TEST000001`，
MM106065/start2394951、原 MUX2877/start4050 和 v19 运行包不变。
上轮通知订阅的未知完成边界也未变：控制/承载 faulted、双租约由原 MM 持有、通知 busy=1，IMS未注册。
本轮没有 Start/Stop/Recover、发送 AT、停止服务、冷恢复或重启，更没有短信、拨号、音频或蜂窝上网测试。
没有删除、重标 quiet 或覆盖故障租约，没有伪造新 ready 记录。

## 新的直接证据

同一 boot 的真实 MM journal 显示：

| MM PID | 58口首次探测打开 | 探测关闭 | modem 创建 |
| --- | --- | --- | --- |
| 94600 | 21487.339850 s | 21487.350957 s | 21489.340197 s |
| 97335 | 21964.272874 s | 21964.282442 s | 21966.273583 s |
| 106065 | 23951.796839 s | 23951.806223 s | 23953.797464 s |

`native_probe_init()` 禁止 generic AT 初始化，并不代表 probe 不打开/关闭 TTY。
`setup_native_urc_port()` 取得常驻 MM fd 的时机在 modem 创建/setup 之后；
原 MUX ready 只有1/2/3/5/59/45/44七个 anchor，没有58。
因此原方案无法保证58在 probe 与 MM 常驻持有之间、以及 MM 重启时不经历最后一个 fd 关闭。
`n_gsm` 的最后关闭可以进入 DLCI close；此前59口关闭/重开后无应答、冷恢复后恢复的历史已经存在。

**修正上一阶段的推断：** “节点已存在、MM后来持有fd，所以无需 MUX anchor”不足以证明生命周期正确。
被动部署/回退成功只验证软件文件与资源归属，不验证58口 AT 应用层可用；现在不再用它支持此推断。
日志没有证明每一瞬间系统不存在任何其他58 fd，也没有直接捕获本次 DISC；不把推断扩写为已验证的唯一固件根因。

## 候选实现

候选为 `out/pecm30-ims-core-20261211/candidate-v21/`，ARM64 插件 SHA256：
`584350bc3dd243c82824357b80992219c37817ac8b222c00e5c7f303e3feb2f5`。
v20 是中间构建，未部署；v21 包含以下完整源文件与 manifest。

### MUX 生命周期

- 仅在新冷世代 attach 时，由既有 MUX 进程打开并设 raw、全程持有1/2/3/5/59/45/44/**58**。
  在全部 anchor 就位前不发布 ready 或触发 udev。MUX本身仍不在逻辑口读写 AT；MM 是业务读写者。
- ready 精确记录八个逻辑口，并增加 `ims_anchor="cold-before-probe-v1"`。不是在旧会话补开fd后写标志。
- 没有新增常驻服务、替换 n_gsm、手工切 USB 角色或修改电源/固件启动策略。
- 生成相应的 MM worker，精确兼容旧已验证集合及带新 marker 的八口集合；
  新八口记录缺 marker、重复/缺项等仍拒绝，未为了 IMS 把普通数据预检一并放松。
  源码中的既有七口 helper/worker保持原样，变化只在新的完整候选中生成，不暗改已部署包。

### 原生写前检查

`mm-ims-transport-pecm30.c` 在 Start 前检查：

1. 私有目录/单链接普通记录、非symlink、大小/完整性和精确 cold schema。
2. 固定 serial、原 MUX PID/starttime、存活状态及其真实 fd 链接。
3. 原 MUX 必须同时持有物理口和全部八个逻辑口，且每个恰好一个；检查前后进程身份一致。

随后保持已有5口 prerequisites/未注册观察，并在任何控制/通知意图或订阅写入之前，
用58口只读 `EMDVER?` 验证应用层响应及与5口相同的 IMS feature version。
58使用整段发送而非默认逐字节延时，贴近本机 RIL `writeline()` 的发送形式；
不把这个形式调整单独当成已经证实的根因修复。

超时、空/畸形或不同版本响应、显式 Stop、anchor丢失时，不创建订阅/配置意图，不发 setter。
尚未取得租约时的验证失败归还本次内部命令所有权；已有配置/未知写入的故障保护仍保留。
较新 MM 状态与真实注册能力仍独立，不把 transport-verified 当 registered。
quiet v2 Recover 原有边界保持，不借新 gate 接管当前 busy=1 的未知事务。

## 验证

- 66项真实控制器 C 场景及双方各9项租约、真实文件系统/进程退出联测、14项接收通过。
  新增旧 anchor 在任何查询前拒绝、58只读超时/错误/版本不同/停止/anchor丢失时无意图等路径。
- 26项 private-D-Bus 通过，包括只读 readiness 期间 Stop 加入同一锁组，等真实回调后才解锁，未发送订阅。
- 5项 transport Python 测试通过：实际生成的 MUX 在 udev 前持有全部 raw fd，
  原生 C verifier 在真实私有文件系统上验收**该生成记录**并拒绝坏元数据、陈旧进程及缺失/重复fd；
  同时运行原 worker 回归，新八口有/无 marker 的正反检查，以及真实 live-builder 拒绝冷候选。
  C verifier 的4组场景由 ASan/UBSan运行；没有用这些模拟 fd 声称手机已通过冷启动。
- 原包18项、shutdown11项、telephony9项（含23个C生命周期）以及 ARM64 Werror构建通过。

### 实机只读负向检查

将**同一 verifier C 源码**另行编译为小型 ARM64 只读共享对象，在独立短命 Python/GLib进程调用，
不是替换 MM 插件。它在真实旧七口现场明确返回：

`DLCI58 must be held raw from cold MUX attachment before MM probing; a late fd is not sufficient`

前后两份故障 lease 与原 ready 的 SHA256 完全相同，MM PID不变、MD exception0、无ccmni0。
只读对象位于手机 `/var/lib/pecm30-ims-transport-20261211/`，进程退出后不常驻，无新增服务。
这证明新门禁会拒绝旧现场，**不是新冷 transport、58正向应答或 IMS注册的实机验收**。

## 部署边界与后续

v21 改变 MUX 生命周期，因此故意标记 `ims_base_mux_preserved=false`、`ims_cold_mux_attach_required=true`。
既有 live-upgrader 仍拒绝它；新增 `build-pecm30-ims-package.py --candidate` 允许明确选择来源并实际检验这种拒绝，
没有把标志改成 true 或伪装成保持旧 MUX 的热更新。

当前部署仍是 v19；不能直接重启旧 MUX、重写 ready、改包 pin 或强杀 MM 来套用新候选。
此前单次基带冷恢复授权已用完，本轮没有自动沿用。下一阶段先补完整的受控冷启动部署/回退清单，
包含新 MUX/worker，明确旧 busy 意图只能在真实旧物理世代结束后处理，再安排新冷世代的只读正向检查。
在此之前仍可本地推进其余 IMS 协议/语音实现；暂不做短信、通话或联网业务测试的原目标不变。

证据：`artifacts/pecm30-ims-transport-20261211/`，目录700/文件600。
旧 `ims-operator` 封存证据未改写，第一次因新增就绪阶段而需更新的测试失败日志也保留。
