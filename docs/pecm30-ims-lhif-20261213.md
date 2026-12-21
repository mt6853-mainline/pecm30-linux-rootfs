# PECM30 IMS：LHIF 队列与专用接口（2026-12-13）

## 现场证据

沿用[被动 release-v11](pecm30-ims-netagent-20261213.md) 的 #304 启动。`artifacts/pecm30-ims-lhif-20261213/lhif-device.txt` 与前一轮 `artifacts/pecm30-ims-live-20261212/registration-journal.log` 对齐（同 boot 单调时钟，秒）：

| loader RPC 0x400D | netif / queue | result / reply | DLCI44 IPv6 ifup | transport | 间隔 |
| --- | --- | --- | --- | --- | --- |
| 342.076186 | 0 / 3 | -95 / -3 | 342.077345 | 100 | 1.159 ms |
| 422.348037 | 0 / 3 | -95 / -3 | 422.349804 | 900 | 1.767 ms |

原机 `reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/port/port_rpc.h:97` 与 `port_rpc.c:568` 表明两个 u32 是接口与 LHIF 队列；2 对应普通 TX0，3 对应 IMS TX3。当前 loader 仅放行队列 2，且没有 DPMAIF。可确定这两次都在配置接口前拒绝了 IMS 映射，不能据此断言它是注册失败的唯一原因。不能向当前已失败会话补发 ifst 或热换驱动。`live-recheck.log` 复核计数仍为 2、五个 NV 原分区 RO=1、无 ccmni。未重启、未发新 AT、未触碰 COW。

## 本地候选，不是实机注册结果

独立源在 `out/pecm30-ims-lhif-20261213/src/`，不改原 #304 发布物。loader 将接口 0 的队列 3 请求交由驱动裁决，缺驱动仍拒绝。DPMAIF 的 `ims_only=1` 必须在独立 netns 加载，注册前固定接口归属，禁止普通发送和探测；仅健康运行时接受对应映射。`ims_binding` 只读回显命名空间、接口、运行状态、映射状态、实际队列和代次。普通模式仍是 2→0。

`scripts/pecm30-ims-netagent.py` 关联物理身份、进程、两份事务租约、接口代次和新 RPC 计数。仅允许与现场匹配的专用 IPv6 配置，检查上下线和回读，结果不明不重放。租约 busy=0 并不等于会话已退出。仅有接口配置、模拟回执或链路本地地址不能算作 IMS 注册成功。

初轮 5 套 37 项本地测试通过，含真实 C 函数的 ASAN/UBSAN 和 QEMU AArch64、独立 user/net namespace 的 dummy 配置与撤销；未在设备加载候选。构建时必须带 loader 的 `.inc`，首次遗漏后已补齐重新编译。测试未做短信、通话、音频或联网。

## MM 接入与隔离验证

`scripts/pecm30-ims-private.py` 仅供显式启动，必须由受保护的单次启动入口提供可信 PID、启动时刻、插件和范围；没有常驻服务，不给 MM 增加权限。只接受目标 MM 的 UNIX SEQPACKET 连接；核对进程映射、两份租约、物理代次、loader 的内核 build-id、普通接口空闲、五个原分区只读及零 LHIF 基线。新建独立网络命名空间后才加载 `ims_only=1`。启动时检查 BAT 写指针预填 8191、PIT 初始化、DMA 空闲及禁发；关停必须先证明接口已下线、计数一致、DMA 及 IRQ 已停止，随后卸载驱动及释放命名空间。异常不自动清理或重用会话。

MM 在默认 APN 准备前及解锁后检查冲突，`EIMSRCS` 成功后等待私有接口就绪，再允许发激活配置。握手绑定 2/44/45 口原对象；只有匹配的计数、完整 transport、方向及真实配置读回才可在 45 口提交固定格式的确认。注册结果等待在途事务，停用期间等待下线及 RELEASED，再处理 58 口退订。未启动私有管理程序时原有被动路径不变。`scripts/test-pecm30-ims-private.py` 用真实 GLib 异步回调、跨进程套接字、独立 dummy 和模拟基带验证两轮上下线、晚下线、拒绝、换口、错代次、撤回、超时。不能以这些结果认定实际 AT 获接受。

`live-session.log` 证明手机上正式 MM、两租约、物理身份与健康读取通过；`phone-tun-2.log` 证明原 #304 loader 被新校验拒绝。仅在手机临时 `unshare -n` 内用 TUN 验证两次 IPv6 配置/回收，单步约 55–62 ms，未绑定物理网络。生产路径明确拒绝 TUN，只有测试夹具替代设备类型判定。尚未在手机运行新 DMA、映射 Q3 或提交 45 口确认；零 AP TX 不代表基带自身 IMS 注册可按字节限额。

## 可回退候选

`scripts/build-pecm30-ims-lhif.py` 固定原机的 20 个包内文件、50 个已安装文件、bundle 和两份前驱事务头共 73 项。`out/pecm30-ims-lhif-20261213/delta-v1` 含四项正向/反向内容，独立管理程序与 DPMAIF 不自动装载。校验命令 `python3 -B scripts/build-pecm30-ims-lhif.py out/pecm30-ims-lhif-20261213/delta-v1 --verify-only`。loader、DPMAIF 源码差异已保存为 `loader.patch`、`dpmaif.patch`。

- `mm-v3` ARM64 插件 `87b9d5a523ac0a7ff411a76aa0c388758019b737c98f0267fa5aa3fea860a117`，96 项源校验通过。
- 候选 bundle `da9bcf2f841fce0d74ecac6c9bb4beb8d4c21eca03910bfc1c2a2ae359de57d7`，差分清单 `b460fa21aedd7a7b8d557164f415890f089d2f7aa435ee3c09a2181d25155f4d`。
- `scripts/pecm30-ims-lhif-files.py` 仅是冷交换库。启动时校验前驱及保护证明，再持全局锁交换 loader、插件、pins、bundle，最后发布独立新头；回退倒序，保留原语音头、NV 保护头、所有运行记录及 COW。已在隔离文件系统逐个杀进程，覆盖正反两个方向各五处中断并核对原 inode 和哈希。合计 18 套 144 项离线测试通过（17 套 130 项与冷交换/锁/窗口 14 项，未重复计入初轮）。

## 01:23 新窗口预检（未执行交接）

目标端 `/var/lib/pecm30-ims-lhif-b460fa21` 是独立暂存目录。`scripts/pecm30-ims-lhif-source.py` 实机复核 73 项、MM/MUX 与 provider 代次、三份原租约、五个原分区的只读属性和完整 SHA256；备份目录的 8 项清单也全部通过。`/run/pecm30-apn` 与 v24 不同，现有目录只包含原始零长锁，不能直接以目录存在判忙。新检查要求同 inode、模式与所有者，非阻塞独占锁，扫描前后无其他文件，任何 lease、替换或竞争即拒绝，不删目录或锁。

`scripts/pecm30-ims-lhif-window.py` 绑定本次源 `7ce477f5-b82d-49aa-812d-a1240796183d`、交接记录 `92aaf2245b3c06dd8b2a1898a9bb5f9343764fe21971219920b40197b19707a8`、原 #304 双镜像及本轮候选。`window-source-check.log` 记录 `preflight=passed, reset_sent=false`，不代表已经通过隔离启动、安装或注册。前一轮授权、错误阶段、缺少物理关停证明与重复尝试均已在隔离环境验证拒绝。新包不是重启凭据；不得沿用 v24 或上一轮的授权文件。

当前实机仍为 #304/v11 故障会话。下一阶段为新窗口隔离交接、验证块只读及安装、正常启动后的身份复核，然后才可单次运行私有管理程序并观察真实 Q3/EIF/CIREG。任何注册诊断都不包括短信、通话、音频或普通联网测试。
