# PECM30：周期位置通知、严格读回失败与 LTE 回归

本页为前一检查点。后续已确认原厂该字段来自REG_REPORT_MODE能力，本机版本5，
应走EREG分支；ECREG失败已恢复原值0，当前包/PID与新回归见
[注册上报能力分支](pecm30-reg-report-mode-20261210.md)。

## 当前状态

2026-12-10，目标 serial `PECM30TEST000001`，仍是
`5521dcea-a22d-451d-85cf-b0f0ea8f848a` / kernel #303，没有重启整机或 MD/SCP。
owner `3aa131af`、MD `fcba6745`、SCP `725cbce8` 均未更换，同一个资源 owner
保持 generation2 / released1、stage6、refcnt2、12 路 CCF / 3 路供电、故障0。

当前安装包是 **V2 manifest `20658d3b` / MM plugin `7d764284`**，不是之前的
`6aea2bd2` / CB。V3、V4、V5 都因缺少实际 mode1 读回证明被拒绝，并已恢复 V2。
这些是主动的 MM-only 更新/回退，不是系统自动重启；当前 MM40203、MUX21362、
NRestarts0。V2 自身的通知策略也**未被证明成功**，不能把注册正常当成过滤已生效。

当前 V2 已重新通过标准 MM 接口 LTE-only → 全 RAT 自动 NR 实机回归：
两阶段均 registered/home/attached、有效且新鲜的信号、bearer 空，最终恢复原模式。
用时约69.8秒，过程中自动模式曾短暂驻 LTE 后再回到 NR。此处不是数据面或新整机开机验收。

## 周期 RX 已从长度推进到真实内容

原来第二代真实睡眠约50.695ms即醒，normal CCIF IRQ223，恢复时物理AT RX44字节。
本轮没有重做睡眠，而是先用有界 `at_rx_dump` 窗口离线解码完整 CMUX 帧。
codec 固定 SHA256 `4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147`，
校验帧 CRC；大于64字节的截断物理包不补造数据、不拼成完整响应。

首次25秒窗口得到5条 DLCI2 `+CREG` 位置通知，物理包各44字节，状态始终1/home、
AcT11、area0032，小区在 `2200A0004` / `22052200C` 间变化；间隔约3.19–5.77秒。
这不是 ECSQ 信号通知、反复失网或 AT 回显环。逐字符 AT 回显本身是正常固件行为。

这说明存在与早醒包长度吻合的周期控制流量；**早醒当时未开payload trace，不能把
后来捕获的通知直接说成当时那一包已被逐字节确认**。保留 CCIF 唤醒，未屏蔽中断。

## 为什么前几版注册成功仍不算通知策略成功

V1 保留父类的 CS/PS/EPS 参数，然后试图把位置型 CREG 配成状态型1；V2 加入原生
network DLCI3。但它们只接受查询模式0–2。实际初始化 trace 中，primary DLCI1 返回：

```text
+CREG: 3,1,"580032","221019002",11,0,0
```

因此前两版可能在策略读回阶段就失败。MM 通用
`enable_unsolicited_registration_events_ready()` 把该错误作为非致命问题处理，
转为周期检查并继续注册；只看 registered/home/attached 会误验收。

V3 接受已经观察到的 mode3，并新增部署门禁：必须在**当前 MM PID** 的 journal 中
看到 native network mode1 的成功读回，注册正常本身不够。V3未取得该证明，自动回退。

## 两种原因必须分开

离线直接编译本机参考 MM 的 `mm_3gpp_creg_regex_get(FALSE)`，证明：

- 上述含 vendor 扩展字段的 mode3 回复不会被这些通用 regex 删除。
- 普通 `+CREG: 1,1` 会被 unsolicited 处理消费，command finish 可得到空字符串。

因此不能笼统说“实际 mode3 回复被吞掉”。V4改为仅在已由 MM 持有、没有通用 CREG
URC handler 的 network DLCI3 查询/设置/读回，避免 primary/secondary 的这种歧义；
仍没有取得 mode1，明确报错并回退。

V5只增加诊断，不放宽读回规则，不新增 AT 设置。实际 MM39863 的日志给出：

```text
native CREG initial query returned mode 3 on network DLCI3
native CREG policy not verified: CREG readback failed; native response='+CREG: 3,1,"580032","221019002",11,0,0'
```

即 `CREG=1` 的 command 回调没有报错，但紧随其后的网络口查询仍报告3。
这已经排除了“只要接受mode3或换个查询口就修好”的解释。尚未确定是该固件的标准
CREG语义、vendor注册域设置还是其他行为；不能把3也作为成功的1接受，不能盲目重发。
V5严格拒绝，MM-only回退成功；V4/V5的独立回退timer也已清理。

## 原机 RIL 给出的下一条依据

IDA使用本机采集 `libmtk-ril.so`，SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`，只读反编译：

- `0x3817d0 requestSetLocationUpdates()` 的非1类handler、关闭位置更新分支用
  `AT+ECREG=1`，打开分支用 `AT+ECREG=0`，随后用 `AT+EREG=3`。
- `0x3901e0 setUnsolResponseFilterNetworkState()` 还调整 ECEREG、EREG、EOPS 等多类通知，
  不是可以整体搬进当前 MM 的“通用睡眠指令”。

这给出了与失败的标准 CREG setter 不同的、原机有依据的位置通知控制入口。
**本轮未向设备发送 ECREG/EREG 新命令，也未证明它能解决早醒。** 下一轮先在 MM 自有
network口验证只读能力/原值；若接入写入，必须补齐原值归属、失败/disable恢复和实际
通知窗口验收，不建立旁路裸TTY服务，不压掉注册状态或EPS位置更新。

## 清理、计数与验收边界

- V3/V4/V5更新unit均failed/MainPID0，回退均有真实 rolled-back.json；不存在accepted或
  CS-policy-verified.json。V3遗留的待执行回退timer已核对旧包hash和回退结果后停止。
- 最新LTE控制器成功结束、两种技术实际观察到；其复用控制器的历史result仍含
  `automatic-boot` 字样，独立context明确 `automatic_boot_retested=false`。
- 初版LTE包装器的独立timer callback误指向旧包装器，测试运行中另立正确的600秒以内
  独立恢复保护；主流程正常恢复后已停止两个timer。设备初版源文件保留取证，未重跑。
  本地已修正callback，新增直接执行冻结控制器的回归，检查真正发出的恢复命令指向新包装器。
- PM计数保持 attempts/suspend/resume5、noirq4，kernel success5/fail0；没有新增睡眠，
  更不能把这5次当成5次真实长睡。source请求开/关仍0。
- 最终at_rx_dump0、pm_test none、RTC alarm为空；所有本轮更新、模式unit和恢复timer终止。
- 未发短信、拨号、蜂窝IP或启用数据bearer；未刷分区、写NV、切USB角色、改固件指令或AP IMU归属。

完整目标保持active：基础LTE驻网已有多轮证明；自然失网/自动异常恢复、带数据owner协调、
真实长睡/待机耗电、source-clock握手、SA/NSA和跨覆盖仍未验收。

## 持久证据

全部放在工作区 `artifacts/pecm30-md-recovery-20261210/`，归档含设备私有信息，不公开分发。

| 归档 | SHA256 |
| --- | --- |
| `device-gen2-passive-rx-v1.tar.gz` | `4a4555574f9c8fb3f626e8fd5decc588a05f2cc330ff6d60740dcac62ecd807e` |
| `device-creg-init-wire-v1.tar.gz` | `b5fc3c32cbf7f6bb891945b8f0a848996b1887d86784d9dc99dbe89ecacefcb6` |
| `device-creg-v1-v3-checkpoint.tar.gz` | `f45bd7c7c5d300811daa61b25c1b16e6feff9d6dbbfdb6bf8cd40ae325932955` |
| `device-creg-v1-v5-checkpoint.tar.gz` | `885ab544bc2ed25e209acd445222802e607d071e361a00873a75dff3864cf4ef` |

最新完整归档包含V1–V5包/失败/回退记录、LTE/NR原始快照、当前owner/PM健康、原进程
journal和全部本轮controller/timer终态。`test-pecm30-creg-evidence.py`独立重验真实归档，
不以mock替代实机读回。离线原生C测试还覆盖“setter未生效，仍返回mode3”的严格拒绝。

最终完整离线回归74套件/397项通过，记录为 `full-regression-creg-v5-v1.log`；
`git -C linux diff --check`通过。本轮没有更改内核源码或内核模块二进制。
