# PECM30 原机 MDOTA 补齐与两阶段实测（2026-12-11）

> 后续已本地补原生只读配置查询并继续核对原厂生命周期；候选未部署，本文v23实机结论不变。
> 见[初始化路径与配置查询](pecm30-ims-engine-lifecycle-20261211.md)。

## 结论

用户新增授权的两阶段维护已完成：隔离安装，再正常启动。**原机 MDOTA 缺失及 MUX 权限缺陷已实机修复；IMS 注册仍失败，完整目标未完成。**
本窗口两次启动均已使用，没有自动执行第三次启动的许可或任务。
未发短信、拨号、播放音频、启用普通移动数据、刷分区、切 USB 角色或直接写 NV 分区。

目标 serial 为 `PECM30TEST000001`，每次远端操作先核对命令行中恰好一个匹配的 serial。
最终 WLAN SSH 为 `alarm@192.0.2.159`，USB ACM 也已恢复。

## 确定的前置缺口

旧现场 `/vendor/etc/mdota` 整目录不存在，T: 映射到这里；真实 MD 文件请求对
`MTK_MD_OTA_CONFIG.ini`、`MTK_OPOTA_GENERAL.mcfopota`、`MTK_OPOTA_SBPID_1.mcfopota`
返回 ENOENT/协议错误 -9。S: 对应 `/mnt/nvcfg`，本轮不补造 S: 文件或 `460_00.conf`。
已有 R: TLS/ikev2 证书有真实成功读取记录，不把整个证书链说成缺失，也不顺便替换证书。

仅使用此前从本机提取的当前 vendor EROFS：

- 来源：`artifacts/pecm30-modem-sim-20261207/vendor-ril/live-vendor.erofs`，389,038,080字节。
- 来源 SHA256：`a8d147f28916ac676791c6dafdfc4bbc2a111700296e3d738df510d245a093b0`。
- MDOTA 为167个文件，共18,136字节；不解释或修改 INI/MCF 内容。
- 可复现 tar 为174,080字节，SHA256：`b75733e6fc00d1a25e1678643d91280c899c30f90137233f2221e5e26f02f7f3`。
- 清单 SHA256：`d086230066ed41ddf504f06e9ed790e0fe716e7fba676cee4dba1ed03e0217cf`。

源镜像固定 fd、O_NOFOLLOW、提取前后哈希/身份检查；只提取受限的平面普通文件，拒绝链接、
路径穿越及源变更。未运行 Android 二进制，也未采用旧 C.05 或他人固件。

## 文件部署和回退边界

v23六文件包与 MDOTA 资产是两个独立、保留各自回退记录的安装，不把 MDOTA 冒充原六文件包内容。

- v23包：`out/pecm30-ims-v23-cold-20261211/evidence-staging-v1`。
- 包 SHA256：`84a513079eabf6375f4446b73d173f7a6834d3324c0a277018b1a7ae809335bc`。
- 新 bundle SHA256：`70c0ab7f110c27165cd0f550e03b7819690e36b93212b0dcd2de020aed26f2f3`。
- 六文件事务：`/var/lib/pecm30-ims-cold-upgrades/d6351b79-a888-4337-9c70-50c6516eab34`。
- MDOTA事务和源树：`/var/lib/pecm30-mdota-20261211`。
- 两阶段控制器与固定现场：`/var/lib/pecm30-ims-mdota-maintenance-20261211/window-v1`。

仅 plugin/MUX 安装字节发生变化，其余既有 boot/module/firmware inventory 不变；worker仍0644。
新 MDOTA 安装器复用固定哈希的 fresh-masked-boot 门禁：新 boot、四服务命令行 mask、
无 radio/SCP/data providers、无旧运行租约、无蜂窝自动连接。已存在的目标、未知 COW shadow
或未知事务一律拒绝，不热加到正在运行的基带。

MDOTA 源树为 root 所有，目录0555、文件0444。另安装 `vendor-etc-mdota.mount`，将其 bind
到 `/vendor/etc/mdota`，选项 `ro,nosuid,nodev,noexec`；radio-start 有 Requires/After 依赖。
**不是用 chmod 冒充只读**：隔离安装和正常启动都核对挂载，root 只写打开探针实测 EROFS，
没有写入探针数据。驱动 `fs_write_inplace=0`，既有 COW 路径不改；最终无 MDOTA COW shadow。

安装前落盘 journal，保留明确 rollback：只在再次获准的 fresh masked boot 中，验证所属树和
挂载后移除本次 unit/dropin/目标/源树，恢复原先目录不存在的状态；未知内容不删除。
六文件回退仍由原事务引擎恢复精确 v22。当前运行现场不能直接回退，也不能重放本窗口维护器。
既有 prepared-journal/head 崩溃门禁保持 fail-closed，没有以此次维护为由放松。

## 两阶段硬件交接

| 阶段 | boot ID | 实际动作 |
| --- | --- | --- |
| 原 v22 | `a2832972-51ed-4611-a5be-5026f82273eb` | 正常停 MM；进程退出、双方故障意图及精确 EREG 租约保留；有序停 MUX/辅助客户，实证 MD off、SCP reset、资源归还后 RTC/WDT 进入 fastboot |
| 隔离 | `1e926787-7447-47d3-8b0d-be117e0e046f` | 四服务 masked，安装 v23/MDOTA；不启动 radio；关停 LK 遗留 MD，验证 unused owner generation0，再第二次 RTC/WDT 交接 |
| 正常 v23 | `39ad9d3c-25d4-4e71-af72-12ec3bbe0693` | 原 #303 镜像自动启动，恢复 MM/MUX，执行只读 IMS 检查及唯一一次注册诊断 |

没有 SIGKILL、删除故障租约或把 busy0 重标成 quiet。新维护器处理的 retained-EREG 分支必须
同时有**本次**正常退出日志、已死 PID、原样 IMS 租约及精确原 EREG 身份，随后仍必须物理关断。
不是接管旧失败目录或盲目恢复运行中的控制器。

两次均固定 serial 使用 `fastboot boot`，没有 `fastboot flash`。
隔离镜像 SHA256 为 `931af06014b812cd91ae2519c4a8ad026a8b514aabc60692ebbcc9caa3dfdf26`；
正常镜像为 `fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`。
mask 不是 MD physical-off 证明，第二阶段另走已审核 `power_off_only=1` 路径。

## 正常启动的验收

MM2728/MUX2691 均 active、NRestarts0；资源 generation1。
两者 effective/permitted/bounding 均为 `0x201000`（NET_ADMIN/SYS_ADMIN），NNP1，
均无 SYS_PTRACE。临时 `/run` ptrace dropin 已随启动消失，未热改运行服务。
MUX inheritable/ambient 均0；MM由正式 systemd 单元继承的 inheritable 为 SYS_ADMIN，未扩大权限。

这次真实验收包括新 MUX attach、MM 无 ptrace 读取 MUX fd、5/58 `EMDVER?` 查询和58订阅，
不再只是本地权限 mock 或两个无硬件进程的对照。

真实 FS 日志确认下列 T: 读取已成功，大小与原机相同：

- `MTK_OPOTA_GENERAL.mcfopota`：92字节。
- `MTK_MD_OTA_CONFIG.ini`：96字节。
- `MTK_OTA.mcfota`：320字节。
- `MTK_OPOTA_SBPID_1.mcfopota`：396字节。

MD还尝试不存在于原机清单的 `MTK_OPOTA.mcfopota`、`MTK_OPOTA_SBPID_0.mcfopota`，以及
未覆盖的 S: 路径；这些失败没有被伪造补齐。`fs_fail=5` 不等于整套配置仍未挂载，
也不能仅与旧计数3相比便判定功能退化。最终 `fs_open_ok=329`、`fs_skip_nvram=0`、stream3456。

## 唯一一次 IMS 注册诊断

先通过原生 D-Bus `InspectTransport`、`InspectProvisioning`、`Refresh`，没有私自打开裸TTY：
IMS feature version3、多IMS数量2、VoPS支持、`sms_over_ip=1`，初始 `CIREG=0,0,0`。
原样保留 SMS-only profile，未扩大为语音能力或盲改 APN/P-CSCF。

落盘不可重试记录后，仅一次 `Start("sms")`：

1. 58口 `EIMSPDN="onoff",1` 成功，2口收到 `EIMSPDN: "init"`。
2. `CIREG=2`、`EIMSRCS=0,0`、六字段 `EIMSCFG=0,0,0,0,1,1` 均返回 OK。
3. `CIREG?` 仍为 `2,0,0`；没有成功建立的 IMS bearer、P-CSCF 或引擎完成事件。
4. 约90秒后控制器原有超时路径仅发一次全零配置，仍无 off 完成；约120.54秒返回超时。
5. 最终 faulted、双方意图保留、`engine-off-proved=false`；没有第二次 Start/Stop/Recover/复位。

四类新被动注册报告均尚未观察到，**不能据此断言没有 SIP 尝试**，因为报告开关未获读回。
Q6仍只有开机时2帧/16字节，最后channel59，不能把空消费者认定为注册阻塞原因。
MD exception/source/IRQ/PM/TTY fault均0。无 calls、标准 bearers、`ccmni0`，WLAN仍是唯一路由。

因此已经确定：MDOTA全缺失是实际缺陷，但**补齐它不足以修好 IMS**；传输权限也不是本次
剩余阻塞。静态/本地测试、命令 OK、文件读取或驻网均不当成 IMS/短信/通话成功证明。

## 本地核对与后续

复用当前原厂 RIL 的现有 IDA worker，仅只读查询：

- `enableSipRegInfoInd()` 位于 `0x3ca948`，实际命令为
  `ECFGSET="report_eimsreginfo_urc","1"`；下一步先确认该项实际值及完整初始化前置，
  不能把被动 receiver 的 observed=false 等同报告已启用。
- `enableVopsStatusReport()` 为 `CIREP=1`，不是一个新的 IMS 引擎启动命令。
- 普通 `ESIMS` 在 feature `POWER_ON_WITHOUT_ESIMS=1` 时原厂主动跳过；
  `ESIMS=1` 是另一个调用，不能混为同一项，也不能凭命令名认定其决定 IMS 成败。
- `EMCI` 引用属于 ECC/emergency indication/mode，未作为 IMS 修复命令发送。

尚需核对原厂 IMS 初始化状态、运营商/能力组合及可信报告读回；当前 faulted 会话不盲启用。
完整 IMS、VoLTE/VoNR、VoiceCall及语音硬件收尾仍未完成，目标保持 active。

独立重跑：MDOTA builder37项、v23冷包28项、新安装4组、新维护3组、旧维护5组均通过。
实际两阶段/挂载/权限/FS/注册结果与离线安装回退测试分开记录，未进行真实运行态回退演练。
证据位于 `artifacts/pecm30-ims-mdota-maintenance-20261211/`（目录700/文件600）；
构建、固定窗口输入及诊断脚本在对应 `out/`，长期资料未放 `/tmp`。
