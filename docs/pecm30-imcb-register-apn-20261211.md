# PECM30 IMS：IMCB → IMSM 承载链及 IMS APN 缺口

## 本轮状态

**IMS 仍未注册；找到原生初始化缺少运营商 IMS APN 同步这一具体缺口，尚未证明它是唯一根因。**
本轮只有原机固件静态分析、主机测试和手机只读取证，没有 AT、Start/Stop/Recover、
短信、拨号、音频、普通移动数据、重启、刷分区、USB 角色切换或活动 COW 修改。
没有热换插件/MUX、删除故障租约或追加维护启动。

2026-12-11 14:50:06 UTC 的只读快照仍为 serial `PECM30TEST000001`、boot
`f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`、原 v24。
MM2799/MUX2773 均 active/NRestarts0，六个 provider inode、generation1、插件及三份租约
SHA256 与上轮一致。IMS 控制器仍 faulted，意图保留；busy0 不是 off/quiet 证明。
MD 健康故障均0，Q6 无 owner 接收计数仍2帧/16字节，默认路由仅 WLAN，无 `ccmni0`。

## 注册请求的实际下游

继续使用同一原机 MD payload（34,791,680字节，SHA256
`b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`），没有下载第三方固件。

| 地址 | 静态确认的作用 |
| --- | --- |
| `0x90b3d446` | `imcb_imc_ims_reg_ind_handler`，按 IMCB 状态分派注册指示 |
| `0x90b3751e` | `imcb_bearer_msg_sgn_act_req` |
| `0x90b37926` | 信令承载检查；没有合适承载时可调用下一项 |
| `0x90b38758` | 原名 `imcb_bearer_send_imsa_pdn_act_ind`，构造20字节 `0xacf5` 请求 |
| `0x90b381e2` | `imcb_bearer_msg_send`，按消息范围路由，不是直接写 CCCI57 |
| `0x90ba3c60` / `0x90ba2936` | `0xacf5` 分派到 `imsm_receive_ue_pdn_act_req` |
| `0x90ba06a2` / `0x90ba3416` | IMSM 初始化承载状态后先发送 APN profile 请求 `0xaa1b` |
| `0x9026c67c` | 正常 D2AM 分支调用 `ddm_get_pdn_profile`（`0x9027ec96`） |
| `0x90ba2a3e` / `0x90ba0914` | 接收 profile 确认、检查结果和有效 profile，再决定是否发送真正激活请求 `0xaa1e` |

因此不能把内部消息名含 IMSA 直接等同于 AP 的 `ccci_imsa`，也不能仅靠新增物理端口
consumer 宣称注册已修复。`0x90b309fa` 是信令激活确认，不是另一个注册发送入口。
上述分支是静态证据，尚未读到本次运行中的 IMCB 状态或 D2AM profile 确认；
不能凭 EIREG 第八字段4就断言本次已经走完这条链或已经发出 SIP REGISTER。

## 新找到的原机 APN 证据

旧的 vendor override XML 不含中国移动 IMS 条目，且
`persist.vendor.radio.ims.default_apn` 默认0；**这不代表 Android 没有 IMS APN**。
同一手机已有 Android 采集的 framework 日志提供了先前未关联的直接证据：

- `android-lte-confirmed-snapshot/radio.log:2791`：slot0 加入中国移动 NET IMS profile，
  MCC/MNC `46000`、APN `ims`、仅 `ims` 类型、正常/漫游均 `IPV4V6`、auth0、carrier enabled。
- `radio.log:2808`：该 profile 进入 `SET_DATA_PROFILE`，而不是只停留在 framework 数据库中。
- `radio.log:2812` 起：RIL 取得 `EAPNLOCK` 并同步 APN 表；AT 日志的实际参数被原厂隐去，
  不把隐藏的命令参数当作已经抓取到的完整线缆证据。
- 同一原机 RIL 的 `requestSyncApnTable`（`0x3373b0`）有普通 profile 的序列化路径，
  与受 property 控制的默认 IMS fallback 是两条路径。
  它序列化 APN 用户名/密码及 `type/protocol/roaming_protocol/authtype/carrier_enabled/...`；
  所以 fallback 关闭不能排除通过普通 `SET_DATA_PROFILE` 下发 IMS APN。

当前原生 IMS 启用链尚未同步这一运营商 profile；普通数据准备也只配置 `cmnet/default`，
不能拿它替代 `ims`。这比继续猜 EIMSCFG 第六字段或 NV 某个字节有更具体的依据。
但是本轮没有查询当前 MD 的实际 APN 表，也没有用补 profile 后注册成功来验证因果。

原厂完整同步会先执行无参数 `AT+EAPNSET` 清表。**不能直接复制这个步骤**，否则会抹掉
共享 APN 状态。MD 表项 `0x91bbc920` 和 parser `0x900b4ae8` 已关联到具名设置及无参数
执行分支；仍需完成下游增量更新、共享表所有权、失败/锁不确定状态的收尾，才能接入原生控制器。
不能在当前缺少 off 证明的故障会话里热补 profile，以免触发意外重新注册。

`EIMSPDN: "init"` 也不是漏回一个通用 ACK：同一 RIL 的 `handleImsBearerNotify`
（`0x350a04`）只通知上层并清旧 bearer 状态；没有在该分支额外发送 AT。
`handleRegisterUrcDone`（`0x350848`）才独立设置 `EIMSPDN="onoff",1`。
因此没有给原生 init 路径盲加确认或重放旧请求。

## 启动时 NV 只读保护补齐（本地，未部署）

原 `BLKROSET` 只对当前启动有效。现在在现有 `pecm30-md-stage-start.py` 中补入启动门禁，
不用新增服务，且位于 BROM/MD/SCP 初始化之前：

- 先检查唯一目标/boot、无现有 owner，再以只读、CLOEXEC、NOFOLLOW fd 打开五个原分区。
- 全部核对块类型、root 所有权、不可全局写、唯一设备号、sysfs PARTNAME 和精确尺寸。
- 拒绝可见的 RW、允许日志重放、未知文件系统或挂载原始 nvram；不擅自卸载/重挂载。
- 全部身份通过后才执行仅设只读的 ioctl，并逐块读回；不写任何 NV 内容、不设置可写、
  不读取/修改活动 COW。中途失败保留已经建立的只读保护，阻止 BROM 和运行初始化。
- 结果写入原有一次性启动证据。打包测试确认新包带当前维护入口，旧 frozen pack/pin 不变。

10项 NV 门禁测试、39项启动测试、4项打包测试及30项既有 v24 冷包回归通过。
手机仅验证了只读 ioctl、sysfs/尺寸/现有挂载布局；**没有在手机执行新保护入口或新包**。
当前五个 NV 原分区仍块只读，全量 SHA256 与当前状态备份逐项一致，`fs_write_inplace=0`。
现有安装尚未更新，不能宣称下一次启动已经自动获得这项门禁；下次维护仍须重新验证保护。

## 证据及下一步

本轮材料在 `artifacts/pecm30-imcb-register-20261211/`，分析脚本及专用数据库副本在对应 `out/`。
原分析库重新打开失败，旧参考库实际为 ARM，均未作为新的 nanoMIPS 证据；保留失败记录，
另从同 SHA256 原始 payload 建 `mipsl/nanoMIPS/mips16=1` 专用副本，验证切片字节。
4716条去重静态指令、15,262字节及12个关键连接已与原始 payload 逐字节核对；
这只验证静态材料，不证明实机运行了所列分支。

下一步应完成原生、限定 IMS 类型的 APN 增量准备及生命周期，不复制全表清空、不启用普通数据，
不手改 NV。完成本地门禁和候选后再安排新的受控维护窗口；本轮没有消耗额外重启。
完整 IMS、VoLTE、VoNR 及完整 speech 停机/释放目标继续，未标记成功。
