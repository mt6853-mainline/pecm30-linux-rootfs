# PECM30 IMS：双无限寿命前缀（2026-12-13）

接 [脱网处理](pecm30-ims-detach-20261213.md)、[通告选项](pecm30-ims-ndopt-20261213.md) 和 [有限寿命续期](pecm30-ims-renew-20261213.md)。**尚未实网验证，也没有把该问题认定为原机注册失败的根因。** [旧现场](pecm30-ims-lhif-live-20261213.md) 只记录到两包各 96 字节，没有报文或前缀寿命证据。

## 为什么要改

RFC 7066 §2.3 描述了 3GPP 蜂窝网络中的前缀信息选项：首选寿命和有效寿命均为无限，地址使用范围仍受 PDP 上下文或 PDN 连接的生命周期限制，前缀不用于判断邻居是否在链路上。旧候选恰好拒绝 `valid=4294967295`。`before-lhif.log` 的原生和 ARM64 两项均在解析失败，`before-netagent.log` 表明即使仅改驱动，助手也会拒绝。主机及手机 `probe-*.log` 确认内核能正常生成 `dynamic=true`、`protocol=kernel_ra`、两项寿命均为 `4294967295` 的地址。

## 实现和边界

- `out/pecm30-ims-infinite-20261213/src/dpmaif/` 仅改动前缀和缓冲槽两个头文件。除原有有限寿命，只新增两项均为 `0xffffffff`。仍要求单一自主、非 on-link /64，保留原来源、校验和、长度、选项、Q3 映射和私有空间限制。不同寿命混用仍拒绝。首次交付的 3 秒窗口不变。
- 双无限寿命原包已经投递后，同代逐字节相同的包只记重复，不设置续期时间戳，不再次投递；因为地址寿命不能再增长。变更、撤回、跨代、hold、下线仍触发既有失效或回收逻辑。有限寿命续期逻辑不变。
- `scripts/pecm30-ims-netagent.py` 核验双无限寿命地址由内核 RA 产生，两个寿命读数必须精确匹配，拒绝静态地址、伪造续期和错代。不会手工写入全局地址，不新增 AP 发送、路由、AT 或重复回报。所有权、实际地址和原始凭据仍须持续核对，不能跨 PDN 复用。

## 验证与产物

私有证据 `artifacts/pecm30-ims-infinite-20261213/`。本地 14 套 220 项按最外层结果统计，含 ASan/UBSan、QEMU ARM64、新旧隔离事务和回退。手机 `arm64-driver.log` 与 QEMU 的驱动夹具输出一致，覆盖 PIT/BAT 到延迟交付、首包超时、重复、换代、撤销和 AP 零 TX。仅在无设备沙箱运行抽取的驱动函数，不是加载内核模块。

`phone-slaac.log` 12 项：隔离 TUN 上实测含 MTU 的组播、含 SLLAO 的单播，不安装默认及 on-link 前缀路由，DOWN 清除地址。`tun.log` 共 70 项：手机运行候选助手与 ARM64 GLib 控制器，模拟 DMA 和基带终端。`prefix-infinite` 依次在 transport 100 和 900 走上线、全局地址回报及下线，分别模拟 96 和 104 字节，保持期间无额外命令或续期。没有进行短信、拨号、音频、真实注册或联网测试。

`out/pecm30-ims-infinite-20261213/stage-v1` 共 29 项。`delta-check.log` 证明相比第 16 版，仅差分清单、隔离模块、助手模块校验值及 NetAgent 改动，已安装目标插件与 bundle 内容不变。旧 NetAgent 固定在 `frozen/`，先前版本仍可独立校验。

| 产物 | SHA256 |
| --- | --- |
| DPMAIF | `488dd26613971ff1836e383993dc07467bb271bcfe4f4613f43271e35b158015` |
| build-id note | `ab4e7cfb91591b8fffe73be0eb45a4e2ec3ef41a375be94523c3d02a4815989b` |
| delta | `d839d21d57719c9c88cfa08e8b4e01d7f84298db249914b1f62afb32ef0e4759` |
| bundle | `99faf8ad38e2d592925a7fba2b1d786a3b76b7a8f2d8dbff914949e3daa24865` |

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --infinite --verify-only
python3 -IB scripts/test-pecm30-ims-lhif.py -vk infinite
python3 -IB scripts/test-pecm30-ims-netagent.py -vk infinite
python3 -IB scripts/test-pecm30-ims-private.py -vk infinite
```

`live.log` 复核 SSH 主机密钥、固定序列号、boot ID、安装快照、两份租约及五个原始 NV 块只读和哈希。`backup.log` 为 12 月 11 日现状备份核验。旧 DMA 仍开，AP TX 0、RX 192，未发现目标 USB 或有序停止接口。未改 USB 角色、NV、COW 或租约，未热换、复位或刷写。需独立冷关停并恢复 USB 后，按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换。之后核实真实 RA 分类、内核地址、45 口终结及运营商注册。
