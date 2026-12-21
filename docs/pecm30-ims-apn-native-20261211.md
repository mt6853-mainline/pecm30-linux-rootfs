# PECM30 IMS：原生 APN 准备与启用链接入

本文保留 12 月 11 日阶段结论；普通数据共享 owner 的后续实现见
[2026-12-12 共享 APN 收敛](pecm30-ims-apn-shared-20261212.md)。旧候选不是当前部署选择。

## 状态与边界

**本地 IMS Start 已接入原生 IMS APN 准备；未部署、未验证注册成功。**
共享后端也有 `cmnet/default` 固定 profile，但普通数据 worker 尚未迁移到该 owner，
仍会调用旧清表流程。因此本候选不能发布，不能将它称为完整 APN 共存或 IMS 修复验收。
完整 IMS、VoLTE、VoNR、短信及完整语音后端目标继续，未标记成功。

本轮没有手机 AT、Start/Stop/Recover、短信、拨号、声音、联网、重启、刷分区、
USB 角色操作、NV 原分区写入或活动 COW 修改。没有替换运行插件或改旧冷包/pin。

2026-12-11 15:43:13 UTC 只读复核仍为固定 serial `PECM30TEST000001`、boot
`f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`、原 #303/v24，MM2799/MUX2773。
服务/provider/generation/插件及三份原始租约 hash 均与之前一致；IMS 仍 faulted、未注册。
五个 NV 原块设备仍只读，全量 SHA256 与当前备份逐项一致，loader `fs_write_inplace=0`。
默认路由仅 WLAN，无 `ccmni0`，MD 健康故障均0，Q6无 owner计数仍2帧/16字节。

## 原机语义核对

沿用上轮同 SHA256 的原机 MD/RIL 及 Android framework profile 证据，没有第三方固件。

- `0x900b4ae8` 的 ATP EAPNSET 将具名写入与无参数执行区分。
- `0x90284d30` 的 D2AT 分派将低两位1/2的具名更新与无参数全表操作分开；
  无参数分支 `0x90284ee4` 使用单独的类型5，不能照搬原厂完整同步的清表步骤。
- `0x9028ca90` 保留已有设置副本，再按所选 APN/记录更新用户名、密码或参数；
  它不是“必须先清全表才允许设置”的协议。
- ATP 确认路径 `0x900b4eac` 使用 `+EAPNSET:` 报告参数错误。后端只接受空成功结果，
  不因最终 OK 而忽略这类中间错误报告。
- APN 使用已经验证过的 SIM0 数据请求口：`/dev/radio/pttycmd4` → DLCI1 → `gsmtty1`。
  依据原机完整 mux 表及数据请求代理映射，不能把 `RIL_CMD_READER_4` 的编号当 DLCI4，
  也不能误用 `pttycmd1` 对应的 DLCI3。本地早期 v1/v2 候选已作废，未部署。

具体路由证据还见 `docs/pecm30-cellular-pit-mux-20261208.md` 和
`artifacts/pecm30-sms-receive-20261209/original-complete-radio-mux-table.json`。
这些静态关联不等于读到了当前 MD 的 APN 表，也不能证明注册失败的唯一原因。

## 原生事务与 IMS 接入

新增 `mm-apn-pecm30.c/.h` 与 `pecm30-apn-protocol.h`，仍在现有 MM 进程内，
没有新增服务、D-Bus控制方法、任意 AT/APN入口或权限。

固定 IMS profile 的事务只有四步：

1. `EAPNLOCK=1`。
2. 仅设置 `ims` 的空用户名/密码。
3. 仅设置 `ims` 类型、正常/漫游 `IPV4V6`、auth0及原机参数格式。
4. `EAPNLOCK=0`；必须完成并验证当前身份，才删除本事务意图、报告准备接受。

不发送无参数 EAPNSET、不改默认数据允许、不激活 EAPNACT/CGACT、不设路由、不拨号。
`prepared-mask` 仅记录本 owner 下成功接受过的固定 profile，**不是当前 MD 表读回或 IMS 注册证明**，
也不以它跳过新的显式准备请求。

每次命令前/完成后核对物理 binding、home/attached 的 `46000` 缓存身份和 NV 块只读。
NV 只使用只读 fd 的类型/尺寸/唯一设备号和只读 ioctl，不自动修复保护、不设置可写、
不读取或修改 NV 内容。未知运营商、漫游、缺原口或原块未保护均拒绝，不猜 APN fallback。

独立 `/run/pecm30-apn/lease` 复用既有经测试的文件所有权/事务元数据，
每条 AT 前持久化 busy，只有本事务完整解锁才移除。
错误报告、超时、失代、进程退出、忙标志/移除失败均保留意图，不盲解锁、不自动重试、
不认领旧事务。共享后端的并发请求明确返回 busy，没有伪造排队或继承前一个请求的完成。

IMS 控制器在5/58 readiness和配置意图通过后，先等待该 APN 准备，再订阅 bearer和下发 EIMSCFG。
APN失败不会继续启用 IMS；Stop 在 APN准备中等待，成功解锁后可在未订阅/未启用时退出。
外层超时会冻结 APN事务；迟到结果不能继续下一条或消除故障。
APN quiet 检查加入正常释放和孤儿恢复，不能借 IMS Stop/Recover 绕过另一个未证明的表锁。
`GetStatus` 复用原接口增加 `apn-preparation`，不将这些字段写为 registered/engine-off。

原有 speech builder 已保持 APN pending/quiet 保护；只验证了编译及离线协调，
没有借此声称完整 PCM/UCM 停机和 VoiceCall 组合已经完成。

## 验证与未完成项

- APN：11组真实后端C回调场景通过 ASan/UBSan，AT和NV边界均为主机替身；
  包括两固定 profile、并发、五块只读拒绝、失败/丢响应、失代、迟到及中止。
- APN租约：10组真实文件系统/进程死亡/链接攻击/代际及 namespace 测试通过；
  不把低层 metadata 可读当成上层可认领，后端仍拒绝任何旧记录。
- IMS：89组既有/新增原生控制场景与32组private-D-Bus通过；
  新增4组APN协调契约场景，此层使用APN替身，不冒充完整真实APN+IMS硬件组合。
- speech离线协调回归、transport7项和旧v24冷包30项通过。
- ARM64 `-Wall -Wextra -Werror` 原生插件和 speech 候选编译通过；没有安装到手机。

当前有效本地候选是 `out/pecm30-ims-apn-20261211/candidate-v3/`；早期候选保留作失败证据，
不能启动或发布。证据与日志在 `artifacts/pecm30-ims-apn-20261211/`，目录700/文件600。

下一步必须把普通数据 APN 操作迁移到同一 owner，移除 native worker 的旧全表清空和独立锁操作，
并验证 IMS/default 并发、取消及回执，之后才准备新冷发布/受控维护窗口。
当前会话没有 off 证明，不在该会话热补 profile，也没有新增重启许可。
