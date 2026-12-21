# PECM30 IMS：注册状态、NV 只读与隔离安装（2026-12-13）

接 [接口换代与有序停机](pecm30-ims-park-20261213.md)。**当前真机仍运行 #304 / LHIF-v1，未注册 IMS。** 新版在手机的无基带沙箱回放，未在活动 ModemManager 中装载。没有短信、通话、音频、普通联网或新的专用 IMS 注册尝试。

## 两个已复现的问题

- 原控制器在接口下线时撤销了注册，但公开 `GetStatus` 使用另一份缓存。回放中 100 已确认下线，`registered` 仍为真；间隙又来一条 `+CIREGU: 1,5`，旧观察器仍对外宣称语音与短信可用。`before-observer.log` 记录失败。现在只允许当前命令 owner 在下线和下一代上线开始时清除观察器缓存并更新 revision；间隙的正通知不恢复公开能力。控制器仍先接收通知以识别停机矛盾。首代启动交错通知和被动观察路径不变，公开控制器状态新增 `private-interface-generation`。
- 第二代 900 收到新的注册后，替换非 5 口，旧版提交检查仍允许提交，见 `before-ports.log`。新版活动控制使用同一套 `ims_control_validate()` 验证物理绑定、租约、传输条件和原始端口。模拟逐个替换 1、2、5、45、44、58 口均拒绝，恢复原对象后才允许。没有实际提交。以上两处是误报和所有权检查问题，不能据此断言已解决运营商注册失败。
- `out/pecm30-ims-early-20261213/mm-v1` 为 ARM64 插件（`4d063219e1aff444fef139fadb5e19ba8353a476ddc6817cbe4c0bd68db87e97`）。相对 park/mm-v2 的 96 个源码文件只有 `mm-ims-pecm30.c`、`mm-ims-pecm30.h` 和 `mm-ims-control-pecm30.c` 改变，差异见 `status.patch`。没有新增 AT 指令。注册能力不等同于具体 VoLTE 或 VoNR 通话已可用。

## #305：首次公布分区前即只读

#304 的 ramdisk 内没有 `/init`，内核直接挂真实根执行 `/sbin/init`。块只读位不跨启动继承，不能靠上次手动设置证明下一次隔离启动时的状态。`out/pecm30-ims-early-20261213/build.sh` 通过私有挂载映射 `block/` 与 `kbuild/` 副本构建，不覆盖 Linux 工作树和 #304 Image。`early-floor.patch` 在匹配 `oppo,pecm30` 及精确分区名时，在 `device_add` 前设置 `BD_READ_ONLY`，拒绝用 `BLKROSET` 清除。范围是 `nvram`、`nvdata`、`nvcfg`、`protect1`、`protect2` 的分区设备，不防止父块裸写或外部固件写入。用户态仍检查标签、设备号、大小、块只读、挂载方式与全量哈希，禁止合并 COW。

- #305 保留原 release，`.config`、`vmlinux.symvers` 和 `Module.symvers` 对照一致；另核对内核版本和 `/sys/kernel/notes`，不靠 release 区分版本。`boot-diff.json` 记录与原 `boot-v4` 逐字节比较，除内核和 boot ID 字段外一致，含 LK、ramdisk 和 DT。`boot/masked.img` 和 `boot/normal.img` 仅作临时启动候选，未刷入。
- `scripts/test-pecm30-ims-nv-boot.sh` 和 `scripts/tests/pecm30-ims-nv-guest.c` 使用 QEMU ARM64 临时 GPT 快照，#305 目标板、#305 普通板对照、#304 旧版对照均完成初扫和重扫，每轮 8 个标签。目标板五块只读且拒绝清除，其他标签不受影响；模拟盘哈希不变。以 `qemu-2.log` 和 `guest.GdRgOc4b-*.log` 为最终记录，不是手机启动结果。

## 独立冷关停之后的隔离流程

历史隔离启动虽已屏蔽服务，但 LK 已将 MD 置 ON。`isolated-lk-before.json` 来自上次隔离 `maintenance.tar`，当时 MD 电源状态、控制位和 buck 隔离均非关停态。仅检查模块不存在不足以开始文件交换。

1. `scripts/pecm30-ims-park-isolated.py` 要求不同 boot、固定序列号、#305 版本与内核 notes、目标 DT、全部系统和用户服务屏蔽，无活动媒体、租约、串口、私有接口、SCP 或 DMA，五个 NV 原块只读且与现状备份匹配。核验旧租约存档和源安装 74 项；装载原机 LK 检查工具时不读取已有 Python 字节码缓存。
2. 仅在新隔离环境且 LK 原始释放、预留内存、TEE、模块依赖、双 SCP 复位、源请求空闲和 MD 确实 ON 时，显式 `prepare-lk` 可调用既有四步：旧 owner 仅检查、旧 loader 仅 `power_off_only`、卸载该 client、卸载未使用 owner。分阶段复核模块 build-id、引用、持有者、generation 0 和寄存器；确认 `flight_ret=0`，未加载固件、未启动 AT 服务。阶段前留档，异常不继续、不自动卸载或重试。已关停态不重复执行此动作。
3. `check`、`install`、`rollback` 另核对无模块和物理关停证明；关停尝试未完整留档时阻止安装。冷交换仍为 loader、runtime、插件、pins、bundle，最后发布标记。新旧事务目录互斥。安装器不负责重启、启动 IMS 或发送 AT。`scripts/test-pecm30-ims-park-isolated.py` 使用实际文件副本、真实模块 notes、原启动器清单/依赖检查和模拟命令/寄存器，含缓存污染、超时、并发、错代和读回故障，不能代替真实关电验证。

## 产物、检验与限制

工作目录 `out/pecm30-ims-early-20261213/`。`delta-v1` 仍从实际 LHIF-v1 一次升级，不先装中间候选；delta `3e5afe54b8eaae6c6febe9f1bcdca1e4792f1f1bfea9945339569c8bd4a680ad`，bundle `f37bc918568be9b3c03aa073c526452af7789b548b82f331cefecca58ede36dc`。`stage-v1` 29 项含私有租约归档与现状备份清单，不公开、不上传至旧会话。只读核验：

```sh
python3 -IB scripts/build-pecm30-ims-early.py delta --verify-only
python3 -IB scripts/build-pecm30-ims-early.py stage --verify-only
```

证据位于 `artifacts/pecm30-ims-early-20261213/`。`counts.json` 按每套最外层结果统计，26 套 286 项，不重复计算子进程。`tun.log` 为同机 ARM64 控制器和包内 helper 在独立网络命名空间的 23 项回放，仅开放 TUN，模拟终端和 DMA；`arm64-reject.log` 为手机沙箱仅加载安装器源码，确认原 boot 与错误内核均拒绝。`backup.log` 为 2026-12-11 现状备份 8 项通过，不能追认为实验前备份。`device-after.log` 确认旧安装、3 项意图、旧驱动及五个原始 NV 哈希仍与存档相符。

**不可将 `prepare-lk` 用于停掉当前 #304。** 旧会话仍有活动的专用 DMA，缺少新版有序停机接口，不能强卸、直接停 DMA 或绕过保护复位。本轮没有重启、刷分区、切 USB 角色、删除租约或写原始 NV。下一次实际验证要先独立冷关停，再临时隔离启动、复核和冷交换；正常启动后才检验专用 IMS 的 RSRA、接口和全局 IPv6 地址确认、注册状态。NR 短信、VoLTE 和 VoNR 均未验收。
