# PECM30 IMS：相同 IPv6 通告续期（2026-12-13）

接 [接入制式诊断](pecm30-ims-access-20261213.md) 和 [首次前缀放行](pecm30-ims-prefix-20261213.md)。原候选第二次收到相同 RA 就使凭据永久失效，下一次助手巡检会撤销整个注册会话。`artifacts/pecm30-ims-renew-20261213/before.log` 已复现。现场 #304 从未启用这个候选，历史 96 字节包的内容未知；这不是对原注册失败的根因认定。

## 变更

- 新驱动源 `out/pecm30-ims-renew-20261213/src/dpmaif/` 从 park 版派生。仍只接受通过原筛选的 88/96 字节 RA，保持 Q3、映射、隔离命名空间、载波、无 TX、有效时间和完整报文检查。仅保留单个有界副本，首包未放行前同代逐字节相同的副本合并，不延长首次 3 秒窗口。放行后的前三秒合并重复包，之后相同的下一条通告产生一次待续期时间戳，后续重复不会延长它。内容变化或代次不符不能用于续期。
- 待续期时原始 `released` 凭据增加 `renew` 时间戳。旧代次数字不能再次放行。`ims_ra` 只接受当前私有空间发出的同代、同时间戳续期，旧首选期及新通告 3 秒有效窗口均需满足，成功后消耗该时间戳。无自动入队、主动 RS 或 AP 发送。新前缀、改变寿命或路由器参数的非相同通告、撤销及多前缀仍不支持；异常时保留故障，不自动重试。
- `scripts/pecm30-ims-private.py` 和 `scripts/pecm30-ims-netagent.py` 仅在接口已上线且没有待确认请求时尝试。先再次检查身份、租约、映射、内核地址及凭据，再放行。读回同一动态地址和新时间戳，要求首选与有效剩余寿命都实际增加，不能凭写入成功判为续期。若收到回执但内核未更新，助手退出，控制器撤销服务。未新增地址、45 口确认、短信或语音动作。

## 实验和范围

`artifacts/pecm30-ims-renew-20261213/` 保存以下只读检查与回放结果：

- `counts.json`：13 套本地最外层 172 项。`lhif.log` 包括原驱动与新版、ASan/UBSan 及 QEMU ARM64；`arm64-driver.log` 为手机沙箱执行实际驱动函数的用户态夹具，覆盖同包、旧时间戳、错代、错误命名空间、过时、变更来源、无 TX 和停机故障。不代表实际加载了内核模块。
- `tun.log`：手机独立命名空间中 50 项通过，使用 ARM64 GLib 控制器回调、包内助手、真 TUN 和模拟 DMA/终端。成功场景分别在 transport 100、900 续期，确认无额外基带命令；失败场景仅推进驱动时间戳、不向 TUN 递交通告，确认未记录续期成功。
- `host-time.log` 与 `phone-time.log`：单独使用首选 10 秒、有效 20 秒的合成通告，在 4、8 秒各续期一次。12、16 秒首选寿命仍为 7、3 秒；19 秒助手拒绝过期首选凭据。这不代表内核已删除仍有有效寿命的地址。两端均禁止默认路由；没有使用真实无线网络进行验证。
- `live.log`：经 WLAN SSH 按主机密钥、序列号和启动代次核验，原快照一致。五个原始 NV 分区只读且哈希匹配，`backup.log` 为 2026-12-11 现状备份八项通过，不是实验前快照。未合并 COW。USB 无目标匹配，旧 DMA 仍运行，无有序停机接口。未重启、切角色、刷分区、热换或删除租约，未实测注册、短信、通话、音频和蜂窝联网。

## 交接

`out/pecm30-ims-renew-20261213/stage-v1` 为 29 项私有文件，delta `612efb48a66dc994f7769f7d4ab164b062f6fdc4e9e646a5367baf0a6945d34e`。与 access 版相比只替换隔离助手和 DPMAIF，安装到系统的 bundle 不变。模块 `bf258ddd9b2472a6572965ef62e611121cc1705c92285484a64ae605f8acbe11`，build-id note 的 SHA256 `f1813624bfdcc6b0ed60ab6651f4485fe477facd4e4ccb17b5546aa5e8e410dc`；使用包内助手，不能混用未固定模块标识的开发源。独立冷关停后，按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换，不安装中间候选。真实 IMS、NR 短信、VoLTE、VoNR 仍未验收。

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --renew --verify-only
python3 -IB scripts/test-pecm30-ims-lhif.py -v
python3 -IB scripts/test-pecm30-ims-park-isolated.py --renew
bash out/pecm30-ims-renew-20261213/lifetime.sh host
```
