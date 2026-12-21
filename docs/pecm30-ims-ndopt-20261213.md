# PECM30 IMS：私有 IPv6 通告的源链路层选项（2026-12-13）

接 [按服务管理能力](pecm30-ims-services-20261213.md)、[相同通告续期](pecm30-ims-renew-20261213.md)。本次修复候选驱动可复现的拒收问题。**真机仍是 #304 LHIF-v1，未注册 IMS。** [旧现场](pecm30-ims-lhif-live-20261213.md) 两次各收到 96 字节，但没有正文，不能认定其为 RA、推断选项或将本次修复认定为注册失败的根因。

## 对照和修改

1. 实际 `dpmaif_netdev_setup()` 设置 `ARPHRD_NONE`、零地址长度、`POINTOPOINT|NOARP`，没有 `MULTICAST`。TUN 默认多了后者。`scripts/test-pecm30-ims-slaac.py` 在独立网络空间关闭这个标志并读回核对；`scripts/test-pecm30-ims-private.py` 的 TUN 回放同样核对。目标内核 `linux/include/net/ndisc.h` 的 `NDISC_OPT_SPACE(0)` 为 8；这不说明收到的是以太网帧。主机和手机隔离网卡都可处理发往 `ff02::1` 或 `fe80::1` 的测试通告，实际生成唯一的动态全局 /64，继承 IID 1。没有新增默认或直连前缀路由，通告 MTU 未生效，DOWN 后清除地址。开启 on-link 的反例仍会产生不需要的前缀路由，因此不放行。
2. `before.log` 记录已有候选将带源链路层地址选项（SLLAO）的 96 字节通告归为 7 后拒收。新驱动位于 `out/pecm30-ims-ndopt-20261213/src/dpmaif/`。保留一项自主、非 on-link 的全局 /64 PIO，仍检查源、目的、跳数、校验和、寿命和保留位。可选各一项 MTU（1280–1500）、SLLAO（长度单位 1，六字节非零单播）。允许不同排列，包长仅 88、96 或 104。未知、重复、越界、缺前缀及无效选项仍拒绝。仅将原包暂存上限由 96 增到 104；不改写报文，不单独提取或公布链路层地址，不新增 AP 发送。
3. 原有代次、所有权、Q3、独立命名空间、零 TX、首包及续期时间门槛不变。相同包可申请一次续期；SLLAO 改变即使重算校验和仍使本代凭据失效。测试中的 `prefix-ndopt` 让 transport 100 接收 96 字节组播、900 接收 104 字节单播，分别完成地址回报、续期和回收。模拟凭据的 MTU 与报文一致，没有 MTU 时为 0。

## 下次受控验证时如何读日志

只在原有前 16 个 IMS RX 摘要中增加固定 `ra=` 标签。没有报文、地址或 MAC 输出。原 `class=7` 仅表示发现候选自主前缀，不等于符合专用接口策略。

| `ra=` | 含义 |
| --- | --- |
| `ready-pio` / `ready-mtu` / `ready-sllao` / `ready-both` | 已暂存；后缀分别为仅 PIO、附加 MTU、附加 SLLAO、两者都有。仍需助手放行、内核地址、45 口确认及独立注册证据。 |
| `duplicate` / `renew` | 合并同包或出现待续期时间戳，均不证明内核寿命已更新。 |
| `size` / `class` / `source` | 长度不支持、分类未通过或源地址不符合约束；结合 `class=` 区分头、校验和、选项边界等。 |
| `onlink` / `pio` / `mtu` / `sllao` / `option` / `lifetime` | 命中对应限制；`option` 含未知、重复或长度不支持的选项。 |
| `mapping` / `guard` / `closed` / `changed` | 映射缺失或变更（含分片清零）、接收保护不满足、槽位已关闭或同代包不一致。 |
| `other` / `disabled` | 非直接 RA 或未启用专用前缀路径。 |

## 验证与交接

证据在 `artifacts/pecm30-ims-ndopt-20261213/`。`counts.json` 为本地 14 套 189 项最外层结果，含新旧候选文件事务与回退各 15 项。`host-slaac.log`、`phone-slaac.log` 各 10 项，主机一份已包括在 189 中。`ims-lhif.log` 包括 ASan/UBSan 和 QEMU ARM64；`arm64-driver.log` 为手机无设备沙箱运行同一驱动函数夹具，与 `driver-fixture.log` 相同。覆盖八种带 SLLAO 的排列、逐字节原包、PIT/BAT 缓冲覆盖后延迟交付、固定日志、畸形拒收和零 TX。`tun.log` 记录手机隔离 GLib 回调、包内助手、TUN 和模拟 DMA/终端回放，共 57 项全部通过。`trial/` 是加入诊断前的对照，不作部署使用。

`out/pecm30-ims-ndopt-20261213/stage-v1` 为 29 项私有文件，delta `c9a7681c13d2d41db7cbb0e705f32d76463726f2a9793e0e787c77b47d87b1fe`，bundle `589e6828b2111ca8f124405bf458a7c07a92f388512e928424b2d2e08312f3fe`。`delta-check.log` 对照 services，仅差分清单、隔离 DPMAIF 及助手两个校验值变化。模块 SHA256 `a5da6c71ec80571661db47ff82fd8e094c468c25c405d3eb36dd80c7e4ad3584`，build-id note SHA256 `0aa60d8b32ff8c2f0522fc06dbe4b1a4ad448f618358de4e4c25a84dcba2a090`。不能混用旧助手。

`live.log` 经 WLAN SSH 按主机密钥、固定序列号和启动代次复核，74 项文件、租约、五个原始 NV 块只读与哈希一致。`backup.log` 是 12 月 11 日现状备份八项通过，不是实验前备份。USB 未匹配，旧 DMA 仍运行且无有序停止接口。未合并 COW、热换、重启、改 USB 角色或刷写，未发真实 AT、短信、通话、音频、蜂窝联网或 IMS 注册请求。需独立物理冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换。NR 短信、VoLTE、VoNR 仍未验收。

```sh
python3 -IB scripts/test-pecm30-ims-slaac.py
python3 -IB scripts/test-pecm30-ims-lhif.py -v
python3 -IB scripts/test-pecm30-ims-private.py -v -k test_prefix_ndopt
python3 -IB scripts/build-pecm30-ims-incoming.py --ndopt --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --ndopt
```
