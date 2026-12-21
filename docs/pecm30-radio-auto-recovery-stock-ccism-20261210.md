# PECM30：带选网意图门禁的恢复，以及原厂 CCISM 基线订正

后续修正已在新boot真实启动并通过LTE回归，见[stock路径实机验收](pecm30-radio-stock-profile-validation-20261210.md)。
本文件保留当时“本地候选尚未启动”的阶段状态和原厂分析证据。

## 当前部署与 LTE 回归

目标 serial `PECM30TEST000001`，仍是 boot
`738f9bcd-5953-44ef-aab1-9b065dcf2a98`、#303。当前完整包：
`out/pecm30-radio-auto-recovery-20261210/staging/`。
当前 MM 插件 SHA256：
`cb975b042ac7969737e208dafde54b34f142eaddf8e198e39b0e1a3cafe45949`。

已通过严格的 plugin-only 升级：只重启 MM，不停止 MUX，不复位 MD/SCP，
不改运行内核、分区、固件指令、NV、USB 角色或 AP IMU 所有权。
新插件实际通过 LTE-only/home/attached/有效信号 → 原全 RAT/NR/home/attached
往返；全 RAT 恢复后曾短暂继续驻 LTE，然后由基带自行回到 NR。
这证明本次模式回归及一次回选，不等于弱覆盖移动性或 SA/NSA 全场景验收。
临时验收 timer 已停止，没有留下 debug override；当前 bearer 空、异常 0，
普通 MM 和 ready active，默认路由仍 WLAN。本轮没有短信、通话或蜂窝 IP 测试。

## 恢复策略的实际修正

上一轮主动 COPS=2 注销得到 unknown，但主动注销本就不等于自然覆盖丢失。
本轮没有重发注销，也没有用修改 MM 状态来伪造真实失网。

当前策略保留原来的 180 秒失网观察、360/720 秒退避及每个 MM 进程最多3次
注册尝试，新增以下实际逻辑：

1. idle/searching/unknown 均可进入失网观察，但仅 MM enabled/searching、
   power=on、无 bearer/DPMAIF/ccmni、异常状态明确为0时才有资格。
2. 到期先经 MM 自己的 network DLCI3 发只读 COPS?，不立即发注册命令。
   只有完整有效的 mode=0 自动选网响应才允许继续；mode=1/2/4、坏响应、
   超时、空响应都不能触发 EOPS=0，更不会开启 RF 或重置硬件。
3. 查询返回后再次核对注册、MM/RF、data owner 和异常状态；查询过期或
   时钟倒退也拒绝。若已自行恢复，不额外注册。
4. 查询期间单独的 pending 锁避免重复探测和修改类命令交错；端口 owner
   被销毁/替换时不写新 owner 的标志。只有通过最后门禁才消耗一次注册预算。

实际 C/GLib ASan/UBSan 覆盖7组，包括 unknown、主动注销/手动选网、RF关闭、
状态改变、查询超时/过期、owner替换、data owner、并发及预算。
ARM64 Wall/Wextra/Werror 构建通过。**部署与 LTE 回归通过，不是自然失网后
自动恢复已获实机证明**；带数据 owner 的恢复协调仍未实现。

## 诊断清理异常的维护修正

新增 `scripts/pecm30-radio-recovery-test-cleanup.py`，作为后续控制器复用的清理实现。
网络恢复异常时仍在 finally 回收自己的已知 debug override；“已尝试注册”与
“已恢复注册”分开，不因已有 manual 标记无限重放注册；保留分阶段原始错误。
未知或中途变化的管理员配置不会被删除，也不会被旧成功标记冒充已清理。
普通 MM 与驻网均核验成功才记录 cleanup-complete，不生成自动恢复 accepted。

7项离线异常测试通过。旧 v1/v2 和其失败证据保持封存，没有回写旧脚本或重新
执行注销；该新维护 helper 不是“旧控制器已在现场重新验收”的证明。

## 关键订正：本机原厂未启用 SCP-CCISM

这次检查了目标手机已采集的原厂内核二进制，而非仅照另一平台的通用源码猜测。

- 从 `artifacts/android-sensors-20261123/boot-unpack/kernel` 提取的实际配置是
  `CONFIG_MACH_MT6853=y`、`CONFIG_MACH_MT6877` 未设置、SCP 支持开启。
- 目标原厂 kallsyms 的 `_text=0xffffff8490680000`，
  `fsm_ccism_init_ack_handler=0xffffff8491550230`。对应 Image 偏移 `0xed0230`。
- 从第一 gzip member 的 ARM64 Image 原样提取80字节，只包装分析 ELF。
  IDA 对其中 ACK handler 的实际反汇编为 `MOV W0,WZR; RET`，确实是空实现。
  相邻 fsm_scp_init 只注册 `0x107` 的 SIM type 回调，没有注册 CCISM ACK。
- 用户参考仓库 commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3` 与此一致：
  eccci Makefile 只为 CONFIG_MACH_MT6877 定义 CCCI_PLATFORM_MT6877，
  mt6853/ccci_config.h 只在该宏下启用 FEATURE_SCP_CCCI_SUPPORT。
  ccci_modem.c 在该功能未开启时将 CCISM_SHARE_MEMORY 标为 NOT_SUPPORT。

因此，旧文档中“本机原厂必定先清 SCP-CCISM，再发 SHM_INIT”和“热态 Android
已初始化 SCP-CCISM”不能再作为事实。它们把有编译条件的通用/MT6877路径误套到
本机。SCP 本身、AP↔MD CCIF/MCU 环和 SCP↔MD CCISM 是不同能力，不能混为一谈。

## 运行现场的协商不一致已只读证实

不唤醒/复位 SCP，不发额外 MD IPC，只读当前 AP runtime 固定保留窗口
`0x8e0bb800/0x800`，前后核验 serial/boot/bundle、注册及原硬件记录不变。
严格解码64项后，唯一“非支持状态却仍携带 payload”的项目为14：

```text
id=14, support_mask=1 (NOT_SUPPORT), version=0, data_len=8
payload = MD address 0x400bd000, size 0x8000
```

原厂的 NOT_SUPPORT 项只发8字节 header、data_len=0。当前运行实现却无条件
调用 runtime_feature_data，并且随后仍手动发 SCP SHM_INIT/MD_STATE，形成
“协议声明不支持、启动脚本却强行启用”的不一致。
这已经改变下一步修复方向，但**还不能认定它解释了 SCP 所有写入不可见现象**，
更不是通过改状态标记就把零长度错误判为已修复。

## 本地修复候选，尚未启动

`out/pecm30-radio-auto-recovery-20261210/stock-module/` 保持独立，不替换当前
已加载的模块或已验收 bundle。候选完成：

- 按协商结果仅为实际支持项附带 payload，不给 NOT_SUPPORT 项偷偷附地址。
- MD 若强制要求 AP 不支持的能力，在映射/清写 runtime 前直接拒绝；
  backward-compatible 请求也不能把 AP 不具备的能力提升为支持。
- 公开只读的实际协商 `ccism_scp_supported`，非支持时不发送 CCISM 初始化消息。
- 配套候选 runtime wrapper 按该结果决定是否发 SCP SHM_INIT/MD_STATE；
  非支持分支明确记录未发消息、未初始化 ring，不伪造 RBREADY。

实际候选 C 的协商/序列化测试覆盖64项 wire table、256种feature字节、
不支持项无 payload/IPI、强制不支持能力在 MMIO 前拒绝；ASan/UBSan 通过。
ARM64 W=1 模块构建通过，SHA256：
`f323133ad5ad2598e1194fc5f44e29e22226e209dcc1af95f9bae299fa264d73`。

**该候选尚未部署或启动。** 下一轮需完整打包与引脚/固件/当前模式保护，
采用既有有序 MD 关停/隔离、IRQ drain、SCP reset、精确 fastboot serial 和一次
临时启动，验证 HS2/AT/MM/SIM/LTE/NR及新 SCP 日志。不能直接替换在线 MD 模块，
也不把关闭一个原厂未协商的路径冒称可选 CCISM 后端已完整实现。

在线 MD 整机 PM/唤醒/功耗、自然失网、SA/NSA、弱覆盖、带业务恢复仍未完成，
完整目标保持 active，睡眠 target 仍 masked。

## 证据

`artifacts/pecm30-radio-auto-recovery-20261210/` 保存部署包、测试、实际模式往返、
只读 runtime 样本、原厂配置、二进制提取脚本/元数据/80字节分析 ELF、IDA输出、
参考仓库原文件与 commit。原厂 gzip kernel SHA256：
`ad92cfa5fb495891165710d4445dd1696914d411c962be0e0968366997bf6b51`。
分析 ELF SHA256：`12d36b32938e60736b2b695e59dc9929d00c24a614e609be79d9e04177fc03c0`。
持续参考不放 `/tmp`，较早证据包与失败结果均保留。
