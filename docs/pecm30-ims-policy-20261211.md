# PECM30 IMS 策略核查与 MUX 权限收敛（2026-12-11）

> 后续新授权两阶段维护已完成，v23及原机MDOTA已部署，正式权限无需ptrace且实测通过；
> IMS仍注册超时。见[最新实测](pecm30-ims-mdota-maintenance-20261211.md)。下文为当轮历史记录。

## 当前状态

**IMS 仍未注册；本轮没有实机启用、AT、复位、部署、短信/拨号/联网/音频测试。**
上一轮完成了[配置分派与报告接收](pecm30-ims-engine-init-20261211.md)，本轮继续核对根因，
并修正已确认的 MUX 过宽权限问题。完整 IMS、VoLTE/VoNR、通话音频目标未完成。

新的只读快照确认同一 serial `PECM30TEST000001`、boot
`a2832972-51ed-4611-a5be-5026f82273eb`、#303/v22、MM4371/MUX2684，均 active/NRestarts0。
控制和通知仍 faulted、意图保留；MD exception/source/IRQ/PM fault0，Q6仍2帧/16字节，
无 `ccmni0`。没有使用第三次启动或删除/重标故障记录。

## 新的策略证据

### 自定义 SIP User-Agent 不是已证实缺失的初始化

继续使用本机2024 vendor RIL，SHA256：
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。
`ImsCustomizedUtils::isSupportCustomizedUserAgent()` 位于 `0x3c9c58`，真实八字节：
`e0031f2ac0035fd6`，反汇编为 `MOV W0,WZR; RET`。该符号为8字节 GLOBAL FUNC。

原 `requestSetSipUserAgent()` 先检查 ECFGRESET feature，再检查该函数；因此这份原厂
实现不会因尚未设置自定义 UA 就继续执行其 ECFGGET/SET/RESET 分支。
这排除了盲补自定义 UA 的依据，不是断言 SIP 及所有初始化均已正常。
没有因此写入 user_agent 或其它配置。

已有 Android 只读快照显示 CMCC/46000、IMS支持、多IMS=2、动态IMS开关及 MD auto-setup
为开启状态。它们是历史原厂环境证据，不替代当前 Linux 注册或策略读回。
`processDynamicImsSwitch()` 仍按 MCC/MNC、资源能力及运营商值决定配置，不能只凭支持标志
把当前 SMS-only profile 自动替换成语音 profile。

### 版本与策略边界

- 旧本地 C.05 vendor 镜像的 RIL SHA256 为 `8e9652e914a6f2fcf1a12db8e9cf60604a0f6460d24967889e6e414d45039cfc`，
  与2024运行版本不同；旧镜像配置不能冒充当前原厂策略。
- 复用既有 `live-vendor.erofs`，只在本机提取少量库/MDOTA文件；没有切到 Android、下载固件
  或执行 Android 二进制。当前 vendor 的 MDOTA 本身也含旧生成版本信息，不能单凭时间戳
  推定当前内存配置或把整套文件直接灌入基带。
- 完整 MD 镜像中的名称表 `0x920b5ca4` 有189项，第74项为
  `ipol_ims_no_voice_sup_sms_enable`。已看到 policy/context 代码，但尚未得到该项当前值
  或证明它针对本次应用层 SMS-only profile，不能把名字当成根因。
- 原厂 `port_dev_open()`/`port_user_register()` 没有为这些 IMS 字符口发送额外“已打开”
  通知；不能仅靠新增空消费者/open节点就宣称完成 IMS 初始化。

## 已修正的确定问题：不再靠 MM ptrace 检查 MUX

当前手机真实权限仍为：

| 进程 | permitted/effective/bounding | NNP |
| --- | --- | --- |
| MUX2684 | `0x1ffffffffff` | 0 |
| MM4371（临时诊断增补） | `0x281000` | 1 |

旧 MM 正式权限只有 NET_ADMIN/SYS_ADMIN，而 MUX 保留全部 permitted capabilities。
Linux 的 ptrace-read 检查因此拒绝 MM 读取 MUX `/proc/PID/fd`；临时 SYS_PTRACE 曾用于
实机定界，但不是生产解法。前轮已修正 verifier 把 EACCES误报为缺fd的问题。

新增 `scripts/pecm30-gsm-mux-capabilities.inc`，仅由 IMS 冷八口候选生成器内联进同一个
MUX进程，不新增 daemon、服务或运行时依赖文件，也不修改原七口基线/旧冷包：

1. 先核对 serial、root和已加载 n_gsm；在任何 TTY/CMUX访问之前收敛权限。
2. 必须已有 NET_ADMIN/SYS_ADMIN permitted 和 bounding；不足即拒绝，不尝试提权。
3. 清 ambient，逐项移除其它 bounding，设置不可逆 NNP，再将 effective/permitted 精确
   收到 `0x201000`，inheritable归0；capget/prctl重新核对完整结果。
4. 不保留 SYS_PTRACE/SETPCAP；子进程不能在 exec 时重新取回被删权限。
   任何失败都发生在触及 TTY前，不能拿不确定的部分收敛结果继续 attach。

冷候选 MUX 与 MM 正式 permitted 集相同，因而可满足原有 proc-fd 检查而不用扩大 MM权限。
这修复的是已确认的启动/验收权限缺陷，不解释 IMS 引擎本身尚未注册的原因。

### 真实内核对照

不是只 mock readlink/capset。`scripts/tests/pecm30-ims-mux-capabilities.py` 在私有 user
namespace 建立两个同UID真实进程，持有 `/dev/null` 作为无硬件风险的 fd：

- owner保留宽权限，reader只留 `0x201000`：同一PID/fd的 readlink真实返回 EACCES(13)。
- 同一个owner执行实际生成的收敛函数后，reader仍不含SYS_PTRACE：读取同一个fd成功。
- effective/permitted/bounding均为 `0x201000`，inheritable/ambient0，NNP1；再次收敛幂等。
- 故意缺少必要bounding时立即拒绝，既有状态不再变化。

另有 attach负向测试证明权限错误发生时不 open TTY、不发 AT、不调用 systemctl。
原生 C verifier五组、八口记录/先持有58/worker兼容等回归保持通过。
这些不等于目标手机在收敛权限下完成了实际 GSM ioctl、udev、冷attach和注册；仍需新冷部署验收。

## 候选和验证

- 最新候选：`out/pecm30-ims-policy-20261211/mm-candidate-v2/`，**未部署、未制作新的受权冷发布包**。
- ARM64插件 `-Wall -Wextra -Werror`通过，SHA256：
  `e38b56691af20e5a7ca77095640ce1c2a02f65f4be4eaa6e45c7895ca79db7b4`。
- 冷MUX SHA256：`537b01077fe82e331868995f188079e51ce1692b8fa2754056522d0e89c64128`。
- transport 7项Python（含真实capabilities对照）及原生verifier5组通过；core 6项Python、
  71组实际C控制/状态及双方租约/receiver/真实恢复测试、私有D-Bus27组通过。
- 原 v22 冷包13项回归通过；没有放松或重写其固定前驱、插件SHA、handoff与安装/回退门禁。
  新候选不能冒充该旧冷包，需按当前v22/faulted/busy=0现场准备新的精确前驱及维护交接。

手机的临时MM SYS_PTRACE增补仍在，**本轮没有从运行服务撤掉它**；下次受控启动才能验证
正式MM权限配合新MUX的完整路径。当前故障会话不重放Start；原两阶段许可不能重复使用。

证据在 `artifacts/pecm30-ims-policy-20261211/`（目录700/文件600），候选和本地分析位于对应
`out/`。下一步继续核对 MD 的实际引擎前置/运营商组合，并准备新的精确冷发布，不触发业务测试。
