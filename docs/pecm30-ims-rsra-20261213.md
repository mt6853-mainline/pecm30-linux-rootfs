# PECM30 IMS：原厂 RSRA 与隔离验证（2026-12-13）

接 [LHIF 实机窗口](pecm30-ims-lhif-live-20261213.md)。**当前手机不是下面的新候选**。同一 #304、LHIF-v1、相同 MM/MUX 和两份租约，IMS 未注册。未用旧授权重启、未重放注册、未做通话、短信、音频或普通联网测试。五个原 NV 分区块只读和完整 SHA256 通过；`backups/pecm30-nv-current-20261211T123730Z` 的 8 项本地校验通过，是当时状态备份，不是实验前备份。

## 新证据

- `artifacts/pecm30-ims-ra-20261213/later.log`：helper 在约 298 秒失败，1016.176 秒手机再次请求 netif 0 / Q3，原驱动回复成功；1017.268 秒又有 96 字节 RX。至复查共 3 次 RPC（0 成功、1 拒绝、0 成功）、2 个映射代次、2 个 RX、192 字节、AP TX 0。`postcheck.log` 证实原命名空间仍只有 lo 和空地址 DOWN 的 ccmni0，DMA 仍 pinned、IRQ 仍开启，MD 异常计数零。这不是第二次人工 Start，也不能由时间间隔推断网络原因。
- 原机 `artifacts/pecm30-modem-bootstrap-20261204/android-ccci-dump-20261205.txt:6202`，同一 CCCI 写通道的 CMUX 头 07、B7 对应 DLCI 1、45；原机先开启 `EMDRSRA=1`，再 `EIFCONFIG=3`。同文件 6282 的另一口不复刻。Linux 本轮注册日志没有这两条。5、58 口 EMDVER 重组后各 22 行、内容一致，`MD_RSRA=1`、`MD_MultiHoming=1`、`IMS over 3gpp=3`。不能用其他版本同名库替代实机库。
- 目标 Android 的 `vendor-ril/live/libmtk-ril.so` SHA256 `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a`。IDA `0x352ec0`、`0x3535b8` 的 RmcDcReqHandler 在 MD_RSRA 至少 1 时启用基带处理；`0x427adc`、`0x427b10` 分别设置偏移 376、377。`0x41ac70` 观察内核全局 IPv6 地址变化；多归属走 `0x421a8c`，无此能力才走 `0x4209a4`。`0x43fc64` 对应不同的地址回报分支。尚无新会话真实全局地址、前缀和可用性证据，**没有**发送地址更新、假造 RA、打开 AP TX 或修改普通数据 worker。

## 变更和限制

1. `scripts/mm-ims-control-pecm30.c`、`scripts/pecm30-ims-protocol.h`：仅专用会话对 5/58 口都要求上述能力。私有 helper 就绪并核对独占、双租约与原端口后，串行执行 DLCI1 RSRA → DLCI45 EIFCONFIG → DLCI5 激活。遇到非空回包、断联、换口或超时不得继续激活。没有新建常驻服务；未启动专用 helper 的原路径不触发新配置。
2. 45 口上下线确认纳入控制租约 busy 边界。ModemManager 把实机 CME 5636 映射为通用设备错误 100，不能依赖错误文本还原原因。明确拒绝和无终结分开；前者传递带代次、方向和完整编号的拒绝，helper 复核后报告 HELD，绝不冒充 OK、RELEASED 或基带已关停。若 helper 无法完成复核则仍然不确定。上行被拒绝不会假设本地设备已 DOWN。
3. `scripts/pecm30-ims-private.py`：只有对应的下线明确被拒、原映射与租约均未变、设备确实 DOWN 且已清址时，才尝试一次 `ims_hold`。驱动核对命名空间、Q3、代次、零 TX、队列和接口。只取消映射资格、禁止再映射和重新开口，保留接收环、IRQ、模块引用；不卸载、不共享复位。这是故障隔离，**不是 DMA 停机**。来源变更、回执丢失、上行失败等情况不抢占所有权。
4. `out/pecm30-ims-ra-20261213/src/dpmaif/`：对专用 RX 前 16 包仅记录无地址分类并全部丢弃。0 其他，1 普通 IPv6 或非直接 ICMPv6，2 长度错误，3 RA 头或范围不符，4 校验和错误，5 选项错误，6 窄格式 RA，7 含有效期非零的自主全局 /64 前缀。分类不授予地址或路由。旧日志两次 96 字节只能证明疑似 IPv6，不能反证或证实 RA。

## 验证和包

- `artifacts/pecm30-ims-ra-20261213/regression/`：20 套 157 项，含两个实机端口的能力回放、缺失/重复/版本异常拒绝、GLib 异步握手、ASAN/UBSAN 和 QEMU AArch64 的真实驱动函数。`scripts/test-pecm30-ims-rsra-files.py` 在无设备的私有文件系统检查正反方向各 3 处进程中断、前驱变化、保护撤回与全局锁。
- `native-4.log`：目标机原生 ARM64、bubblewrap 独立 user/net/pid 命名空间及临时 `/run`，仅暴露 TUN；交叉编译真实 MM 回调，模拟 AT 终结和 DMA，执行真实 IPv6 本地配置与回收。成功、上下线拒绝、RSRA 超时、EIFCONFIG 多余内容、数据端口更换共六项通过。未装载候选驱动，也不是运营商 IMS 验证。初次 TUN 测试的隔离回环路由须在临时命名空间内先清空，不改变生产路由检查。
- `scripts/build-pecm30-ims-rsra.py` 核对本机 74 项、已装 LHIF-v1 差分和新 ARM64 构建。`python3 -B scripts/build-pecm30-ims-rsra.py out/pecm30-ims-ra-20261213/delta-v1 --verify-only`。新 bundle `5f11d49e31ceadec91548f613425b7dcb8f134cefd90ac3b41e74f35b51f2dd4`；delta `72017faf8ef8d20f76aa5fa40b9df4064b43c41f4881a0e8755d48a0085e27f4`。仅交换插件和 bundle，原 loader、pins、原事务头不变。新私有驱动与 helper 只随包存放，不会自动加载。

## 下一个物理边界

原厂 `reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/hif/ccci_hif.c:285` 区分 WAITING_TO_STOP 中停止硬件和 GATED 后完整 stop/reset。当前旧模块的 `run=0` 将两者合并，且没有 `ims_hold`；刚看到基带自行申请新映射。`scripts/pecm30-radio-boot.py:78` 和 `scripts/pecm30-ims-maintenance-reboot.py:230` 均要求 DMA 不存在。不能为复用该路径放宽检查或趁两次 RPC 之间强停、热换、删租约。需另做有物理关停证明的冷交接，确认前驱 DMA 和私有命名空间消失、NV 保护恢复后才可隔离安装。回退包和离线测试不等于已取得该证明。下一轮只验证初始化、Q3、IPv6 分类、CIREG 与能力，仍非短信/通话/联网测试。
