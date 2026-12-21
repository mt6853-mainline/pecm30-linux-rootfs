# PECM30 IMS：注册和服务状态边界（2026-12-13）

接 [来电和 MM 属性验证](pecm30-ims-incoming-20261213.md)。当前实机仍是 #304 LHIF-v1，IMS 未注册。以下是候选控制器的状态修正，**不是对实际注册失败原因的确认**。未对真实基带发送请求。

## 复现与修复

`artifacts/pecm30-ims-boundary-20261213/before.log` 中四项均在修改前失败。

- `boundary-up`：接口确认之前，读回的注册和能力位已使观察器报告语音可用。现在 `registered` 和 `capabilities-known` 保留基带读数，私有接入的 `voice-available`、`sms-available`、`video-available` 另须控制器已注册、启动完成、接口可用、未关闭或故障、六个原始端口对象仍在。`GetStatus` 仅读本地状态，不追加 AT、设备或租约文件查询。被动观察路径不变。可用标记本身不是提交许可，实际操作仍要验证租约及硬件身份。
- `boundary-down`：接到当前 transport 的有效 `ifdown` 后，旧版在 45 口终结前仍返回旧语音代次。现在收到通知即撤销该代的注册和公开能力，不等 helper 往返。下线完成前、代次空窗中的迟到正通知不能恢复服务。只有终结成功后才清 `active`，拒绝仍保留物理所有权。此处并未把下线请求当作已释放凭据。
- `boundary-busy`、`boundary-capability`：在 MTU 更新中先丢失注册或语音能力，后迅速收到正通知。旧版因接口忙而跳过撤销，直接沿用了先前代次。新版先处理撤销，仅延后激活；完成后重新分配代次，旧来电不能跨代复用。未增加注册查询或配置命令。

## 验证和部署边界

- `counts.json` 记录 16 套 198 项，含私有接口 37 项及 7 版各 15 项模拟安装、回滚和旧事务互斥。`candidate.patch` 比较上一候选的 98 个源文件，仅变更控制器、对应头文件和观察器。
- 目标机 `tun.log`：在独立命名空间中运行交叉编译的控制器回调、包内助手、隔离 TUN 和模拟终端、DMA，37 项通过。`load-ready.log`、`load-locked.log`：目标机 MM 在独立 D-Bus 和虚拟 Unix 端口加载完整候选，均可读 `GetStatus`，模拟就绪时导出 Voice。未接入基带、外网或声卡，未验证真实短信、VoLTE 或 VoNR。
- `live.log`：WLAN SSH 的主机密钥、固定序列号和启动 ID 匹配。复核归档快照一致，原始五块 NV 保持只读、全量哈希匹配。`backup.log` 的八项对应 2026-12-11 现状备份，不是实验前备份。USB 未匹配，旧 DMA 仍活动、无有序停机接口。未热换、复位、删除租约、合并 COW、刷分区、重试 IMS 或切换 USB 角色。

`out/pecm30-ims-boundary-20261213/mm-v1` ARM64 插件 SHA256 `c6acde0beb9fe0f4866467e7138206997971708ba852c910f9ac699a9b4444b9`，delta `528f5acb000a1d4615754a40a441bf49fb39f45c6cb6814c9965925fe7caff9a`，bundle `2bb534c335e79448251d49d68499cc838bb9c224e37e0c9b755c9f4886b02dbf`。`stage-v1` 为 29 项私有安装包，仍需在独立冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从现有 LHIF-v1 一次交换。不安装中间版本。实际 RSRA、前缀交付和运营商注册仍待验证。

```sh
python3 -IB scripts/build-pecm30-ims-incoming.py --boundary --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --boundary
python3 -IB scripts/test-pecm30-ims-private.py -v
```
