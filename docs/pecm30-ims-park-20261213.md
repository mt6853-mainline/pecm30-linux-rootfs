# PECM30 IMS：接口换代与有序停机（2026-12-13）

接 [IPv6 前缀候选](pecm30-ims-prefix-20261213.md) 和 [实机 LHIF-v1](pecm30-ims-lhif-live-20261213.md)。当前候选仅离线构建；手机运行了只读核验及隔离回放，没有装载候选模块或插件。**实机 IMS 仍未注册，NR 短信、VoLTE、VoNR 仍无成功证明。**

## 修正接口换代后的误判

GLib 控制器回放中，接口 100 注销后、接口 900 尚未上线时收到注册成功通知，原代码在 900 上线确认后直接变回 REGISTERED。`before-generation.log` 记录原断言失败。`scripts/mm-ims-control-pecm30.c` 在下线确认和后续每代上线开始时撤销原注册缓存、增加 revision，防止间隙通知或旧查询覆盖当前代次。保留首代启动时交错到达的注册结果，不改变停止过程中的关停证明。专用模式提交门禁还要求接口活动。测试确认：第二代须等待新的有效通知，通知到达后才重新放行。未增加 AT 命令或轮询次数。这是状态误判，不是上次真实注册失败的已证根因。

## 新模块的故障交接

同机原厂参考在 `reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/`。`fsm/ccci_fsm.c`、`hif/ccci_hif.c` 和 `modem_sys1.c` 的 WAITING_TO_STOP 与 GATED 分开。`hif/ccci_hif_dpmaif.c:3930` 在启动时置保护相关位，`:4330` 和 `:4406` 在停机中关钟、清位再复位；`mt6853/md_sys1_platform.c:59` 及 `:454` 对应两组时钟。该平台 shutdown 不能代替整套流程。

- `out/pecm30-ims-park-20261213/src/loader/pecm30-ims-terminal.inc` 仅提供一次性内核接口。模块默认关闭，候选启动脚本显式传入 `ims_stop_enabled=1`，不自动触发。要求被动 HS2、未开启语音及原地写、无串口占用、无异常、无 PM 交接、源时钟未占用、CCIF 环与服务空闲。先只读预检 DPMAIF 父模块、命名空间、代次、hold、接口 DOWN、无 TX 或半包。无效请求不冻结串口。真正暂停时再次检查，提交后拒绝重复进入。
- `src/dpmaif/pecm30-dpmaif.c` 禁止 held 或 park 状态走普通 `run=0`。阶段 1 禁 IRQ 和运行，2 排空后仍保留缓冲、时钟及模块 pin。loader 在 IRQ 锁内检查与屏蔽，锁外同步 IRQ 并停止有任务引用的 worker，再查空环，先核对 source 再 detach，随后 flight 和 MD 掉电。核实电源状态、控制位、buck 隔离、两组总线保护和源请求清零后，子驱动阶段 3 独立复核，释放两组时钟引用、清保护相关位并读回，再发 AO/PD 复位。复查保护和 MD off 后才到阶段 4 并解除 pin。loader 最终需阶段 6；父设备仍须保留到子驱动退出。任一中间阶段失败不算完成，不允许重试或强制卸载。
- 复位写寄存器本身没有独立完成回执，时钟引用释放不证明共享时钟已物理关闭。模拟通过不等于真实掉电成功。该路径只适用于新驱动已经 hold 的明确下线拒绝；无确认或旧版故障会话不可套用。尚未接入自动停机或重启。普通、完整确认的退出仍为独立路径。

## 候选与验证

- 当前包 `out/pecm30-ims-park-20261213/delta-v2`，delta `a63fa2aec855d824cb7bc62a9da889496d1cbc2df51c96e5111d9ec664612db6`，bundle `b022fa96d6fcd40c34eb8aa8e3e396ebce00b73681d9f502a318064918b9b203`。`python3 -B scripts/build-pecm30-ims-park.py out/pecm30-ims-park-20261213/delta-v2 --verify-only`。保留原 LHIF-v1 回退文件。park 的 `delta-v1` 仅供复核，安装库拒绝该版。原 prefix 与本版的生产插件源码清单仅控制器有差异。
- `RsraFiles(..., park=True)` 只做冷态文件事务，先 loader、启动脚本、插件、pins，最后 bundle 和发布标记。要求原始 NV、隔离环境、独立 MD 关停、旧 DMA 与 loader 消失及旧租约留档等外部证明。未提供跳过证明的在线安装入口。新 DMA 和 helper 在 `isolated/`，不自动加载。helper 固定两个模块的 build-id 和 DMA 文件哈希，要求 loader 可用且未进入停机。
- 私有证据 `artifacts/pecm30-ims-park-20261213/`。`regression-v2/` 23 套 228 项，包括 ASan/UBSan、QEMU ARM64 和实际临时文件树的事务中断、篡改、回滚。`arm64-on-device.log` 为相同手机在无设备权限的隔离空间执行抽取驱动函数，模拟寄存器和工作线程，覆盖有序完成、只读拒绝和 17 个故障点。`tun-v2.log` 为手机 23 项 GLib 源控制器与包内 helper、真实隔离 TUN、模拟 AT 和 DMA。正式插件独立交叉编译；没有在活动 MM 中替换。`registration.patch`、`dpmaif.patch`、`loader.patch` 为相对前版的差异。

## 现场与下一次验证

`capture.sh` 基于已固定哈希的只读诊断前段，两次核对设备身份、启动代次、MM/MUX、模块、原机 MDOTA、五个只读 NV 块及哈希、普通数据关闭，无短信提交、通话或音频活动。74 项安装文件、两份 IMS 租约、EREG 和原始 helper 事件匹配。`source-private.json` 含内部租约，不分发，不作关停授权。`backup.log` 是 2026-12-11 现状备份的 8 项校验，不能追认为实验前备份。

手机仍为 #304 LHIF-v1，Q3 generation 2、RPC 3、累计 RX 192、AP TX 0。未读取包内容；不能认定两包是 RA。旧模块没有 `ims_hold` 或 `ims_stop`，不能靠后装新包解决正在运行的旧会话。未改 USB 角色，未热换或复位，未删除租约、合并 COW 或刷分区。下一步需要独立、可验证的冷关停和隔离启动，核实旧 DMA 与 loader 不存在，重新建立五个原始 NV 块只读保护后才能交换。之后才可验证原厂 RSRA/EIF、受限前缀、全局地址确认及 IMS 注册；不执行短信、通话或普通联网测试。
