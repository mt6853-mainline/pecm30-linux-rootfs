# PECM30：原厂注册上报能力分支与实机查询

后续已实际读取EREG支持0–5，配置/读回5、原生归还/重配及新RTC短窗口通过；当前包/PID
见[原生EREG与RTC实测](pecm30-ereg-filter-rtc-20261210.md)。本页以下为前一只读检查点。

## 当前检查点

2026-12-10，目标serial `PECM30TEST000001`，同一boot
`5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303。当前manifest
`e67dcb1ec32cf60eadbac1279f330ebd264383fb7b4a0a9fb55c8c9dbd785ed7`，
MM插件 `74c2cd3e900fbcab60576251de50588c700c02054faae5568cd38998bff74fca`。
MM50720/MUX21362、NRestarts0，当前registered/home/attached、自动NR、bearer空、WLAN唯一路由。

**实机已确认 `REG_REPORT_MODE` 版本5，`EREG?` 原模式0。** 这一版只是查询和解析，
不是已启用省电过滤。当前版标准MM LTE-only → 全RAT自动NR新回归通过，约50.8秒；
两阶段信号有效且recent，原模式恢复。没有启用蜂窝IP或新睡眠。

## ECREG 原值取得、失败和恢复

V6首次通过MM自有native network DLCI3读取 `+ECREG?`，真实模式0，无新vendor设置。
插件 `5ea7dc64` / manifest `c6d4f1cf` 当时被接受，MM43932。

随后V7本地加入原值归属、设置/严格查询、失败恢复及disable恢复：

- 只在本进程实际查到0后才申请0→1；原模式1不当作本进程可随意改回0的资源。
- 成功必须实际query读回1，不接受单独OK或registered。
- 设置/验证失败时归还原值0并query核实；restore失败不盲目重放。
- disable在归还后才调用父类；有并发操作、无native端口或未知状态就拒绝。
- 更新器停止新MM后另查该PID的归还证明；独立回退timer指向带此门禁的包装器，
  不绕回未经检查的旧工具。

21项实际GLib异步C场景和7项打包/交接检查通过。但实机MM46446在设置/验证流程报
`Unknown error`，**没有取得mode1证明**。现有日志未标出错误来自setter还是其后的query，
不能进一步猜具体失败点。native流程实际查回原值0，更新器保存
`MM-stop-restoration-46446.json`，随后才回退V6，MM46717再次查到ECREG0。
没有重发ECREG=1，也没有把这个失败候选当成省电策略在线保留。

该候选的归属是进程内GObject状态，不是已解决MM被SIGKILL/基带硬故障后的持久恢复；
本轮没有进行这种异常注入，也不能把一次正常失败归还算成完整自动异常恢复。

## 关键订正：原厂分支不是不同channel类型

前一轮只看 `requestSetLocationUpdates()`，把 `this+48` 的0/1粗略称为handler分支。
本轮继续从构造函数追到来源，IDA用的仍是本机采集libmtk-ril.so，SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`：

1. `0x37eb8c RmcNetworkRequestHandler` 构造函数调用
   `getFeatureVersion("REG_REPORT_MODE", 0)`，结果恰为5时把该字段置1，否则置0。
2. `0x226cb4` 的BaseHandler包装器转入 `RfxVersionManager`；后者使用基带上报的能力表，
   不是按RAT、slot或TTY号选择。
3. `0x2eaa60 requestMdVersion()` 的真实查询是 `AT+EMDVER?`，多行 `+EMDVER:` 回复送入
   `RfxVersionManager::initVersion()`。
4. 版本5的关闭位置更新路径使用 `EREG=9`，原厂失败分支再用5，打开路径用3。
   `0x381828/0x38182c` 可见立即数3/9，`0x38189c/0x3818a0` 可见3/5。
   非5版本才走前述ECREG兼容路径。

因此，不能因为ECREG查询支持，就忽略本机上报能力去继续试兼容setter；也不能未经
实际能力/当前原值和通知验证，直接整体复制原厂NetworkState过滤函数。

## 实际 wire 格式与解析修正

V8对EMDVER采用未加引号的数字解析，没取得能力证明，被严格拒绝并回退。
V9只补有界原始回复诊断，并在能力未解析时仍完成只读EREG原值查询；没有setter。
真实MM49369回复757字节，其中：

```text
+EMDVER: "REG_REPORT_MODE","5"
```

两列都带引号，之前的解析器是本地实现不足，不是“固件没上报能力”。V9仍拒绝，
原始回复和EREG0均保留。V10按真实格式支持完整成对引号，也兼容原有不带引号形式，
拒绝重复feature、缺项、非ASCII、越界值和不配对引号。

V10在当前MM50720中实际取得：

```text
native feature REG_REPORT_MODE version 5 on network DLCI3; no notification settings changed
native EREG query mode 0 on network DLCI3; no notification settings changed
```

更新器必须同时取得该PID的能力和原值证据才接受。插件只新增原生MM查询，不加守护服务，
不开放裸TTY，不改其它radio/bearer/SMS/voice源码或硬件模块，不写EREG/CEREG/CGREG/ECREG。

## 被动窗口不能拿来冒充过滤效果

V6 ECREG0时的25秒trace（总持有约28.12秒）本来就没有捕获CREG位置通知，且没有截断包。
这与更早25秒捕获5条通知并不矛盾，说明覆盖/小区活动有自然变化。不能把后来某个安静
窗口直接归功于ECREG设置，更不能据此说早醒已经修复。V7从未验收，不存在其“通过后的
过滤trace”；预备的filter capture脚本未部署/运行。

早期normal CCIF早醒那一包仍未逐字节取证，本轮没有新的真实睡眠。下一步先验证本机
版本5对应EREG支持范围，再从已读原值0建立native配置、读回和归还；不能盲目照抄原厂
对任意错误重试5的分支。必须独立检查新的正常MM收发/注册，不能仅看缓存D-Bus状态。
现有CEREG解析器仅支持报告模式0–5，不先假定EREG设置会或不会改变它，不无证据放宽。

## 供电、状态和测试边界

同owner `3aa131af` / MD `fcba6745` / SCP `725cbce8` 不变；generation2/released1、stage6、
refcnt2、clock4095/rails3，fault0。没有reload owner、复位MD/SCP或整机，也没有再跑RTC/PM。
PM仍attempt/suspend/resume5、noirq4、kernel success5/fail0，包含历史4次debug和1次早醒。
source请求开/关仍0，真实握手及长待机功耗未验收。

V6/V10与最新LTE unit成功终止；V7/V8/V9失败终止且均有真实回退。所有本轮独立回退/
trace恢复/模式恢复timer均inactive；trace0、pm_test none、RTC空，四sleep target仍masked。
LTE复用validator的历史result含automatic-boot字样，单独context明确不是新整机启动验收。

无短信、拨号、蜂窝IP、APN/IMS启用、NV/分区/USB角色写入、固件修改或AP IMU归属变更。
完整goal保持active：基础LTE与模式往返有新证明，正确通知配置、自然失网/异常自动恢复、
在线基带真实长睡/功耗、source-clock握手、跨覆盖和SA/NSA仍待验收。

## 持久证据和回归

`artifacts/pecm30-md-recovery-20261210/device-reg-feature-v10-checkpoint.tar.gz`，SHA256
`e5b6626fba17fa007d441b0be492a36d1fd9d81e552e35d0191cdd002d3737f8`，含V1–V10包、
查询/失败/归还/回退记录、最新LTE/NR原始快照、checkpoint-v10当前健康/journal/timer终态。
归档含设备私有信息，不公开分发。`test-pecm30-reg-feature-evidence.py`八项独立重验通过。

完整82套件/442项离线回归通过，`full-regression-reg-feature-v10-v1.log` SHA256
`da0dc2000f6f77389f47a6013f791d9997cb41aeff74697177bee41196f34770`。
五个新候选均ARM64 Wall/Wextra/Werror构建通过，内核源码/模块未变，`git -C linux diff --check`通过。
