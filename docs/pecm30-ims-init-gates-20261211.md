# PECM30 IMS 初始化门禁与启动帧只读取证（2026-12-11）

## 当前状态

承接[v24两阶段实测](pecm30-ims-v24-cold-20261211.md)。手机仍是固定serial
`PECM30TEST000001`、boot `f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`、#303/v24，
MM2799/MUX2773及其故障意图不变，IMS未注册。本轮没有重启、Start/Stop/Recover、
发送AT、改运行服务/权限、加载模块、写共享内存或进行短信/通话/联网测试。

## 排除错误固件副本

在当前serial/boot/plugin和前后provider身份门禁下，只读当前 `md1img` 分区。
首个512字节容器头确认为 `md1rom`，payload为34,791,680字节，SHA256为
`b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`，
与正在使用的nanoMIPS分析镜像完全一致。loader同样报告该大小、三镜像已加载及健康故障0。
因此不能用“分析的是另一版固件”解释EPVS第一张表与实际成功查询的差异；
还需检查完整分派，而不是把第一张表当成全部命名空间。

这是当前分区与loader所报大小的证明，不是整个运行RAM逐字散列，也不证明内部IMC状态。

## 固件已有内部启用消息链

对同一MD镜像定点解码，并扫描后经IDA验证立即数指令：

- `imc_mngr_init_ims_config_req_handler` 的既有配置处理路径，在条件成立后于
  `0x90ac0f4e` 设置IMS-init-received，并于 `0x90ac0f52` 发送内部消息 `0x6fe5`。
- `0x90ac2d74` 的manager dispatcher在 `0x90ac3466` 匹配该消息，跳到 `0x90ac3826`。
- 该分支最终在 `0x90ac38b2/0x90ac38b4` 调用 `imc_mngr_set_ims_enabled(1)`；
  setter是 `0x90ac4e30`，写context的 `+0x5cf7`。
- 发送之前仍有旧/新配置、IMS support等比较和分支，不能因为静态链存在就认为本次必然执行。
  它也不是power-on `+0x5cd8`、support `+0x5cd9` 或NVRAM-ready `+0x5cf6`。

这使下一步集中于**配置处理是否满足内部触发条件**，而非仅凭旧RIL有独立EIMS请求便追加
`EIMS=1`。没有读/写猜测的MD虚拟地址，也没有把上面的地址直接映射为AP `/dev/mem`。
本轮取得的是静态调用/消息关联，尚不是实机enabled或注册完成的证据。

## Q6启动残留的实际内容

此前仅知道计数2帧/16字节。新增 `scripts/pecm30-ims-boot-residue.py`，默认不访问硬件；
只有显式 `--inspect --expect-boot-id`、精确当前boot/provider inode/generation/plugin、
相同计数与健康、DT no-map/no-reusable及完整reserved iomem门禁通过后，才只读固定AP共享RAM。

布局直接沿用当前loader：`0x8e0ad000 + 164 KiB` 为CCISM，q6 offset590064，
control地址为 `0x8e1660f0`。不是从MD虚拟地址猜测AP映射，不读设备MMIO或调用SMC。
固定读取128字节两次并检查内容和provider身份不变；不更新read指针、不订阅、不响应。

本次实际RX read/write均88、RX/TX容量均64KiB、TX read/write均0，两个已消费帧为：

| CCCI channel | 原厂端口 | CCCI长度 / stride | payload |
| --- | --- | --- | --- |
| 57 | `ccci_imsa` | 20 / 40 | `07000000` |
| 59 | `ccci_imsdc` | 28 / 48 | `030000000000000000000000` |

两帧payload分别4和12字节，不是两份8字节。最初按后者假设的只读解析被门禁拒绝，
错误和控制字保留；没有据此修改硬件游标。修正后只接受精确两帧、累计16字节、
完整头尾/长度/白名单/游标以及最后channel59。
原始128字节SHA256为 `c848a725e2b8b0125d1d44a473f41eed04841da8451ebd862fb499689224c083`。

**尚未确定payload中7/3的应用层语义，也未证明它们需要AP确认。** 它们不是本次配置后新来的帧，
不把残留当作当前待处理请求、不重放、不猜回复或把缺consumer直接定为注册失败根因。
原厂kernel的未打开端口DROP语义仍保留；若要加入真实owner，必须另做完整分派，不能继续丢包。

只从当前原机vendor EROFS另外提取 `rcs_volte_stack` 和 `librcs_volte_core.so` 做静态字符串检查，
没有运行Android二进制、下载他人库或将其部署到Linux。这两份未提供所需物理端口处理证据；
提取清单与原文件hash保留，不能把名字带VoLTE当作已经找到对应consumer。

## 通话释放审计与验证

本轮审计确认：现有speech close在发生写入后仍故障保留；OFF/RESET仅证明MD侧阶段，
还缺真实PCM/UCM停机组合和正常owner交接。**没有用放松close、伪造quiet或新增release布尔来替代它。**
尚未实施正常释放/完整音频backend，不能将这次诊断称作通话功能完成。

8项离线测试覆盖真实128字节、80/88两种对齐、错长度/控制字/游标/活动TX、未知channel、
两个tail、错误计数、前后provider/样本变化，以及默认和错误boot的零硬件访问。
这些验证只读诊断器，不是IMS业务或完整语音验收。

证据位于 `artifacts/pecm30-ims-init-gates-20261211/`，分析脚本位于对应 `out/`；
敏感目录700/文件600，无长期资料放入 `/tmp`。完整IMS/VoLTE/VoNR目标保持未完成。
