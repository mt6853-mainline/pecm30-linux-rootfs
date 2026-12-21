# PECM30 IMS 固件配置链与注册报告补齐（2026-12-11）

> 后续v23被动报告/权限修正及原机MDOTA已冷部署并实测，注册仍超时；手机已不是下述v22现场。
> 见[MDOTA补齐与两阶段实测](pecm30-ims-mdota-maintenance-20261211.md)。下文为当轮历史记录。

## 当前结论

**两阶段冷部署已经完成；5/58 传输及58订阅可用，IMS 仍未注册。** 本轮继续本地排查，
没有追加系统/基带复位、重新 Start、热换 MM、发送 AT 或进行短信、拨号、音频、普通数据测试。
原两次启动许可已用完，没有待自动执行的第三次启动。

目标 serial 仍为 `PECM30TEST000001`，WLAN SSH 为 `192.0.2.159`。
首末只读核对均是 boot `a2832972-51ed-4611-a5be-5026f82273eb`，原 #303、MM4371/MUX2684，
两服务 active/NRestarts0。运行的仍是 v22，不是本轮候选。MD exception/source/IRQ/PM fault
均0，未出现 `ccmni0`，默认路由仍只有 WLAN。IMS 控制/通知故障意图没有删除或重标。

此前维护交接、唯一一次注册与清理超时的完整现场见
[通话取消与 IMS 冷传输实测](pecm30-call-cancel-ims-live-20261211.md)。
临时 `/run` MM `CAP_SYS_PTRACE` 增补仍是诊断权限，不是已完成的生产权限方案。

## 固件定点分析

继续使用本机原厂材料，没有下载或运行第三方固件。MD 镜像为34,791,680字节，SHA256：
`b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`。
本轮 IDA 副本使用 `mipsl`、nanoMIPS、mips16=1、基址 `0x90000000`；不是 ARM。
复用原分析 worker，没有因 MCP 等待超时重开数据库。低层 Nexus 查询取得定点反汇编，
原库及旧封存证据不修改。没有把不支持 nanoMIPS 的反编译结果当成证据。

### 已确认的配置链

`ida-md-accepted-dispatch.json` 同时保存原始36字节表项、回调地址及按正确边界解码的窗口：

| AT 表项地址 | 回调 | 实际解析 |
| --- | --- | --- |
| `0x91bbc6bc` | `0x900cc508` | 六字段写入消息偏移4–9，消息号 `0xc80d` |
| `0x91bbd268` | `0x900c9d24` | IWLAN 六字段，消息号 `0x80d1` |
| `0x91bbd6e8` / `0x91bbd874` | `0x900cc9ce` | 六字段，消息号 `0x7345` |
| `0x91bbdc88` | `0x900d13ce` | 另一个四字段分支，消息号 `0x754b` |

`0x90f8e192` 的 N3EPC dispatcher 明确匹配 `0xc80d`，进入 `0x90f8e290`；
随后读取配置偏移6/9、维护 APN monitor 状态，日志名为
`_process_MSG_ID_ATP_N3EPC_EIMSCFG_REQ`。用 nanoMIPS ADDIUPC[48] 相对寻址扫描定位，
每个命中再经 IDA decoder 验证；扫描覆盖完整镜像且哈希匹配。

因此不能把当前失败简单归因为“固件不认识六字段 EIMSCFG”，也不能因为另有四字段分支
就把 v3 控制命令改成四字段。**静态调用链不证明实机此次已经进入引擎、建立承载或注册。**

### 排除与尚未证明的假设

- 本 boot 的真实 `CIREP?` 已是 `1,1`；不是尚未发送 `CIREP=1` 就能解释当前失败。
- 当前完整 MD 镜像没有完整 `EIMCFLAG` 字面量。这不是删除 engine-off 门禁的依据，
  也不能据此断言原厂 RIL 的完成事件在本版本已被取消或找到等价的 quiet 证明。
- 原厂 RIL constructor 另有 SIP 注册报告初始化；SIP UA 配置是条件路径。
  本轮不盲补 ECFGSET、EIMS=1、APN、P-CSCF 或 NV setter。
- 固件有 `ipol_ims_no_voice_sup_sms_enable` 策略名，提示 SMS-only 与语音能力组合值得对照；
  只有字符串表引用，尚未确认本运营商取值/决策。不能宣称它是根因或自动扩大到语音 profile。
- 原厂存在独立物理 IMS 通道；当前 Q6 仍只有开机时丢弃的2帧/16字节，最后 channel59。
  没有观察到这次配置后的新 Q6 消息，不能把未接消费者直接定为此次阻塞来源。

## 本地候选：不再漏掉原厂注册报告

原生观察模块此前只接收 CIREGU/引擎/承载/provisioning，忽略另四种原厂注册报告。
本机 `libmtk-ril.so`（SHA256 `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`）
的四个 handler 明确给出字段类型，原文保存为 `ida-stock-SIP-report-fields.json`：

| 报告 | 原厂字段顺序 |
| --- | --- |
| ESIPREGINFO（`0x3c8280`） | int,string,string,string,int,string,string |
| EIMSREGURI（`0x3c84a4`） | int,string,int |
| EIMSREGRESP（`0x3c8614`） | int,string,int,string |
| EIMSUI（`0x3c894c`） | int |

新增 `pecm30_ims_registration_report_parse()`，检查完整字段数、引号、带逗号字符串、
有符号32位整数、总长512字节及控制字符；失败不部分覆盖输出。字符串只校验、立即丢弃，
不缓存或向 D-Bus 增加用户标识、URI、SIP原因等原文。

六个原有 IMS AT 口均接入；GetStatus 新增 `registration-reports`，固定四项，保存最近一次
观察序号、源口及 `integer-1`/`integer-2`。整数组语义尚未证实时不命名为 SIP response code。
观察计数与注册 revision 分离，dispose 后清空；这些是历史报告，不是当前注册或引擎状态证明。
框架原有 DEBUG 串口日志仍可能含原始数据，私有日志需继续按敏感证据处理。

该路径不发送命令、不打开报告开关、不创建/修改租约，不使 voice/sms available、
不完成 Start/Stop，不拿单个200或 UI=1 替代 CIREG能力或 engine-off 完成事件。

## 验证与交付

- core 6项 Python及71组实际 C 控制/状态场景通过 ASan/UBSan；还运行双方租约、receiver、
  真实进程退出/文件系统恢复测试。新增坏格式/溢出/不部分更新、六口、隐私、对象重建、
  查询并发，以及报告不能完成注册或绕过 off/持久意图的正反测试。
- 原生私有 D-Bus 27组、transport 5组、IMS receiver 14组及普通 telephony 回归通过。
- 完整 ARM64 插件 `-Wall -Wextra -Werror` 编译成功。
- 候选为 `out/pecm30-ims-engine-init-20261211/mm-candidate-v1/`，插件 SHA256：
  `c074cd55ac9af1162bc54bad9c7aff0a900008784f91d2b8f542c531f671c15f`。**未部署**；
  包含先前本地通话取消收尾和 proc 权限错误识别改动，也不能冒充当前手机 v22。

本轮证据在 `artifacts/pecm30-ims-engine-init-20261211/`，目录700、文件600；
分析脚本和 IDA 副本在对应 `out/`，长期材料未放 `/tmp`。
索引明确区分接受的回调/dispatcher 窗口与失败查询、部分镜像扫描、未经入口验证的探索窗口，
后者不能用作配置或生命周期语义依据。完整 IMS/通话目标继续保持未完成。

下一步需要核对原厂实际启用的运营商/能力组合及 SIP 初始化读回，再安排新的受控启动窗口。
当前 faulted 会话不重复启用；不能把本轮报告接收或本地编译测试等同实机 IMS 修复。
