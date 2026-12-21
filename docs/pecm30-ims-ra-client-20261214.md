# PECM30：将重复通告修复接回 IMS 注册入口（2026-12-14）

接 [驱动修复](pecm30-ims-freshra-20261214.md) 和 [正式发布](pecm30-ims-setlive-20261214.md)。新入口已放在手机上并通过默认只读检查。**没有加载候选驱动，未发起运营商注册。** 现有 NR 驻网与 VoPS 支持不能证明 IMS 已可用；未启动引擎也不代表注册被拒绝。

## 绑定与回退

- 正式发布仍为 `a7585fc8`，29 项文件未变，插件 `9bc93bb4`。新客户端 `4186e509` 在 `/var/lib/pecm30-ims-ra-a7585fc8-a04797e3/pecm30-ims-admission.py`，与助手 `0dacbd5b`、模块 `a04797e3`、原 NetAgent 和 codec 一起独立存放，不自启。发布内原入口仍绑定旧驱动，不能用于验证修复。
- `scripts/build-pecm30-ims-ra-client.py` 由已校验的正式客户端生成。保留原发布、进程、网络、语音、NV、单次尝试和四项检查；在它们之外，导入助手前验证同目录的全部依赖。目录和文件要求 root 所有，分别为 0500 和 0400，拒绝额外文件、链接、错版以及会话中换 inode。固定 loader 与插件，模块文件及加载后的 build-id 分别验证。时间线从 `out/pecm30-ims-ra-client-20261214/timeline.py` 选 `--release freshra`，在空闲时开始；原 `--release settle` 仅适用于原入口。
- 校验以 `artifacts/pecm30-ims-ra-client-20261214/files.sha256` 为准，执行客户端前须从外部核对包括客户端在内的五项。未尝试时可不选用新入口，无须改正式发布或重启。新旧入口共用按 boot 独占的尝试目录，尝试后不切换入口重试，不手工拆除接口、租约或模块。

## 验证

1. 设备隔离测试 6 组、原准入 39 项、原时间线 6 项通过。拒绝旧驱动、旧助手、任意依赖篡改、错误权限或链接以及相同内容替换，旧入口占用的 boot 也不能重新尝试。
2. 无网卡 ARM64 QEMU 使用实际插件与新客户端的 `Admission`，AT、DMA 和注册回应是模拟。第 55 秒后首次读取，模拟两包间隔 2.4 秒，最新包年龄 1.4 秒而不是首包 3.8 秒。前缀确认后 5.228 秒读回模拟注册；一次启用，关闭后模拟盘未变。该回放注入的是驱动夹具验证过的时间关系，没有在模拟机加载真实硬件模块，也不是现网包捕获。
3. 固定串号、USB、SSH 主机密钥、正常 boot `ec17b3da-190d-4d70-b298-7e429d4def15` 和隔离 boot `b1ce66a2-02b1-4991-84ef-d06df5a58ee9`。部署前后 MM 4396/4362、MUX 4154/4221，NR 32768、WLAN 默认、5 块原始 NV 只读且全量哈希一致。默认客户端选中 `volte-vonr-sms`；时间线 `revision=2`、`engine=0`、`registered=false`、`rpc_lhif_requests=0`。未消耗一次性检查，未启动网络助手、短信、通话或普通数据。

下一步仅为专用 IMS 注册：按前缀、接口确认、注册报告和能力返回分开判定，不能将模拟结果算作运营商确认。证据保存在 `artifacts/pecm30-ims-ra-client-20261214/`。

```sh
python3 -IB scripts/build-pecm30-ims-ra-client.py --verify-only
python3 -IB scripts/test-pecm30-ims-ra-client.py -v
python3 -IB scripts/test-pecm30-ims-ra-stack.py
```
