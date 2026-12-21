# PECM30 IMS：早注册与接口换代后的迟到前缀（2026-12-13）

接 [来电列表与释放刷新](pecm30-ims-offer-20261213.md)、[迟到前缀与撤销](pecm30-ims-watch-20261213.md)。**现场仍是 #304 LHIF-v1，未注册。** 本次纠正候选实现的时序缺陷，不能证明上次注册失败由此引起；旧驱动丢弃的两份 96 字节载荷也没有内容证据。

## 原因与修复

`artifacts/pecm30-ims-rebind-20261213/before.log` 中两个场景都在检查 `prefix_timer` 时失败。原控制器用 `ims_control_can_recheck` 同时决定是否补查注册和轮询本地前缀。早到的成功注册会完成 Start、清除时限并取消地址等待；当第二个 transport 上线时，原 Start 已不在，根本无法安排地址等待。辅助进程初等约 1.5 秒后返回 WAIT，稍迟的通告就无法触发内核地址回报。

`scripts/mm-ims-control-pecm30.c` 分开管理两种定时器。首次 WAIT 记录现有 Start 的绝对期限，注册完成只取消注册查询及其截止定时器，不重置或延长地址期限。后续独立的接口代次在收到 WAIT 后有至多 90 秒的本地窗口。仍约 900 ms 检查一次私有 SEQPACKET，保留轮询和终结余量；不到 9 秒不再开始轮询，收到前缀后还需超过 8 秒余量。无额外 CIREG 查询、激活、主动 RS 或 AP TX。没有通告不会伪造全局地址，也不以全局地址代替注册证明。

- 仅在原注册/等待模式、有效租约、RSRA 与 EIF 已接受、同代活动接口及原端口有效时处理。控制、承载、APN、接口或短信提交忙时延后，不延长期限。停止、故障、上下线和释放仍撤销等待。收到歧义回复不重放。
- 仅在原助手验证驱动凭据和真实内核地址后，才可进入已有 45 口地址确认。收到新代全局地址不继承前代能力：模拟 transport 900 的地址回报已完成时仍须新的注册正通知，才恢复服务。

## 验证和候选

- `narrow.log`：`prefix-early` 和 `prefix-rebind` 以约 1.8 秒才可见的合成通告覆盖早注册和第二代上线。核对模拟提交繁忙时不轮询，恢复后仅有一次地址确认，且没有重新启动注册查询。`prefix-poll-mtu` 在本地检查中交错 MTU 与正向注册，手动缩短期限验证超时退出；不是完整 90 秒实测。
- `counts.json`：14 套本地最外层 187 项，通过 ASan/UBSan 回调、驱动夹具及三版各 15 项隔离文件安装和回滚。`tun.log`：手机在独立 user/net/pid 及挂载空间内运行 ARM64 控制器源回调和包内助手，真实 TUN、模拟 DMA 与 AT 终结，52 项通过。`phone-{ready,locked,lte,nr,withdrawn}.log` 为完整插件在独立 MM、私有 D-Bus、虚拟串口中的 5 种配置，均未注册。未连接真实基带或音频设备。
- `build-check.log`：98 个候选源中仅控制器变化。插件 SHA256 `934e4094c63fb6fc2624bb3b3a79f471c44c78950a2664de7760c0ef65f944a8`。`out/pecm30-ims-rebind-20261213/stage-v1` 为 29 项私有文件，delta `48cdbc7f140fbcf56aff9f0c942d50dbddf220c881f273c2e381a54b601eabbe`，bundle `9e0e0eb398c63fd28d699b469492817cab2225a7db597aac3239823c4d68cf49`。旧 offer 包复核不变，不需要先安装中间候选。
- `live.log` 经 WLAN SSH 核对主机密钥、固定序列号、启动代次、74 项文件及原租约。五个原始 NV 分区只读和哈希匹配，`backup.log` 为 12 月 11 日现状备份八项通过，非实验前备份。USB 无目标匹配，旧 DMA 运行且无有序停止能力。没有操作租约或模块、合并 COW、刷分区、切换 USB 角色、重启或测试真实注册、短信、通话和蜂窝网络。新候选仍须独立物理冷关停后，按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从当前 LHIF-v1 一次交换。

```sh
python3 -IB scripts/test-pecm30-ims-private.py -v
python3 -IB scripts/build-pecm30-ims-incoming.py --rebind --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --rebind
```
