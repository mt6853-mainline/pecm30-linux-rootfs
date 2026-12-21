# PECM30 IMS：配置转发与漏收的 EIREG 诊断

## 当前结论

**已修复本地候选漏收 `+EIREG` 的问题，但 IMS 注册故障尚未修复，候选未部署。**
本轮沿用原机 MD/RIL 进行 IDA 分析、回放既有日志和离线编译/测试；没有新 AT、
Start/Stop/Recover、短信、拨号、音频、联网、重启、权限变更或 USB 角色操作。

最后只读快照仍为 serial `PECM30TEST000001`、boot
`f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`、#303/v24，MM2799/MUX2773，均 active/NRestarts0。
六个 provider inode、generation1、原始带换行的三份租约 SHA256 均未变。
原配置控制器仍 faulted、registered=false，不以 busy0 或新诊断结果替代 quiet。
WLAN 为默认路由，无 `ccmni0`，原健康故障均0。

## 真实存在但旧观察器没有接收的报告

现有 v24 注册 journal 已包含三条 EIREG，之前的原生 regex 只接收另外四类注册报告：

| uptime | EIREG 八个原始整数 |
| --- | --- |
| 435.677431 | `0,0,0,0,0,10,0,4` |
| 526.033560 | `0,0,0,0,0,10,0,3` |
| 526.035629 | `0,0,0,0,0,10,0,1` |

第一条出现在启用配置得到 OK 后，后两条在原控制器唯一一次全零清理附近。
来源为 `artifacts/pecm30-ims-v24-live-20261211/registration-journal.log`，
提取结果和来源 SHA256 保存在本轮 `historical-eireg.json`。
这是旧现场的证据，不是本轮再次注册或停用。

因此应修正“没有 IMS 状态报告”的泛化说法：四个既有报告未出现，不等于 EIREG
也未出现；但这些报告仍是 registration-state=0，不能据此声称注册已成功，
也不能以注销原因字段为0证明没有 SIP 尝试。

### 原厂字段边界

同一原机 RIL，SHA256
`7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`：

- `RmcImsControlUrcHandler::handleImsEiregInfo`（`0x3c7e9c`）读取七个整数：
  reg_state、reg_type、ext_info、dereg_cause、ims_retry、rat、sip_uri_type。
- `RfxEiregData`（`0x203edc`）复制28字节，佐证七个32位整数的布局。
- 原厂日志最后还打印 slot，**该值来自 handler 自身的 SIM 身份，不是第八个线缆字段**。

同一已核验 MD 镜像，SHA256
`b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`：

- `0x900c7782` 使用真实的八字段 `+EIREG` 格式；第八字段来自内部 payload+5。
  不能为了匹配旧 RIL 七字段布局而丢掉实际新增字段或把整行拒绝。
- `0x90acb238` 的 `imc_reg_send_atp_ims_reg_status_ind` 发送 `0x7994`，
  对应 ATP 表项 `0x91bbb9f4` 的 serializer `0x900c6e10`。
- 此 sender 将输入分类0/1/2/3映射为 payload+5 的1/2/3/4；其中输入1另设 registered=1，
  其余分类的 registered=0。报告分类码不等于 engine-off 完成证明。
- `imc_reg_send_imcb_reg_ind`（`0x90acb4de`）使用输入分类3，
  `imc_reg_send_imcb_dereg_ind`（`0x90acb3d6`）使用输入分类2。
  这给历史的4→3→1提供了下游 IMCB 注册/注销指示的静态关联，但不能据此证明
  IMCB 已处理完成、SIP 请求已经发出或注销已经具备完整 quiet 证明。
- 第八字段完整业务语义尚未命名，候选仅保存为 `extension-1`；rat同样保留原始整数，
  不猜10代表什么网络，不将第八字段当作 SIM slot。

## 本地原生修补

没有新增 D-Bus 方法、AT 查询、后台服务或任意控制入口。

- 原六个 GSM 端口的被动 regex 加入 EIREG；严格解析七个整数及最多一个真实八字段扩展。
- 拒绝缺字段、九字段、溢出、引号/私密字符串、行注入、尾随杂项；失败不更新观察值。
- 沿用现有 `registration-reports`、revision、source-port 和 owner 生命周期，
  导出七个具名整数；只有实际八字段时导出 `extension-1`，不会保留上次的陈旧扩展。
- 不把这些诊断写入 registered/capabilities/reject-known/engine，不完成 Start，
  不清除故障租约、不伪造 off、不触发注册或恢复；原 CIREG 和控制器边界保持不变。

候选：`out/pecm30-ims-iwlan-trigger-20261211/mm-candidate-v1/`。
plugin SHA256：`3f0303f32bb1021b8ed053e7746539e605d25270be49fed2dff08b918fcf63e7`。
与实际 v24 的原生源清单相比，仅 `mm-ims-pecm30.c` 和 `pecm30-ims-protocol.h`
变化；MUX、worker、控制/通知租约、启停、承载、普通 SMS/data 源码均未变化。
没有替换手机插件或旧冷包/pin；新部署仍需新冷事务及获准的维护窗口，不能热换当前故障会话。

## 配置链续查：不能简单归因为第六字段丢失

- ATP 的六字段请求 `0x80d1` 经 IWLAN 转为 `0x8118`。
- `0x90bc16da` 只缓存前五字段，但并非唯一消费者：`0x90bc6c22` 保存全部六字段，
  第六字段到独立 IREG context+0x0d；`0x90bc3d9e` 同样比较/保存第六字段。
- `0x90bc6b72` 构造有效配置时保留该值；`0x90bc5ed6` 复制另外六个有效能力字节。
  有效能力由 `0x90bc146a` 的策略/能力条件计算，不是原始六字段的简单原样复制。
- IREG context+0x10 的原厂状态名为 UNSYNC/WAIT/READY/SYNC；事件为
  NONE/CHANGE/PROCESS/COMPLETE/NOTIFY。不能把某个静态分支当作本次实际状态读回。
- `0x90bc6b16` 在 READY 时发有效配置 `0x818e`；路由器将其映射为 `0x818d`，
  IMC dispatcher `0x90ac3496` 转入 `0x90ac4164`，调用 `0x90ac0c96`。
  后者原名为 `imc_mngr_iwlan_ims_cap_info_ind_handler`；
  之后才是有效能力比较及之前已找到的 `0x6fe5` 启用消息条件。
- 原六字段另经 `0x8151 → 0x7a6a` 到 ATP serializer `0x900c9cba`，会再次构造
  内部六字段 AT 表示；不能把这一步直接等同主机 OK、SIP 成功或 engine 已启用。
- 对象+0x44 的 callback 已由 constructor 解析为 `0x90bce17c`，实际是定时器配置，
  不是另一个可以擅自调用的 IMS 启用入口。

本轮将“配置进入 IMC 的哪条路径”具体化，但没有读取/修改猜测的 MD 虚拟地址，
也没有追加 EIMS、EPVSSET、APN 或 NV setter。`0x601` 搜索中的两个近邻是 assert
行号，不把它们当作 EC76 读写入口。EC76 的 COW 差异仍不能等同已知 IMS-enabled 字段。

## 验证与 NV 保护

- core：6项Python、85组实际C场景，ASan/UBSan通过；含实际八字段、七字段、
  空输出指针、长度/溢出、六口、owner失代、陈旧扩展清除和严格不产生硬件请求。
- 原有注册超时、缺 off 及故障保留场景补入 EIREG=1/0，确认不能据此提前完成或清理租约。
- private D-Bus：32组通过，新增真实 skeleton/GetStatus 的字段透传及零 AT/授权锁/注册副作用验证。
- transport7项、原 v24 冷包30项回归通过，ARM64 `-Wall -Wextra -Werror` 编译通过。
  这些不是手机端新候选部署或 IMS 业务验收。
- 手机五个 NV 原块设备仍全部只读，完整 SHA256 与本轮当前状态备份逐项一致，
  loader `fs_write_inplace=0`；没有回写或合并活动 COW。
  重启后仍须重新核验块只读，详见[NV审计](pecm30-nv-readonly-audit-20261211.md)。

原始分析、失败候选、日志、源差异和只读现场在
`artifacts/pecm30-ims-iwlan-trigger-20261211/`，目录700/文件600，无长期资料放入 `/tmp`。
后续重点追踪有效配置进入 IMC 后的 IMCB 注册处理及完整 speech 后端，
不再把所有工作停留在 ATP 解析/第六字段假设上；本轮未证明 IMS、VoLTE、VoNR 完成。
