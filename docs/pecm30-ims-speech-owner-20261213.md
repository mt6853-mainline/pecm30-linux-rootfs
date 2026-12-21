# PECM30：通道持有连续性（离线候选，2026-12-13）

`speech-stack/stage-v1` 验证了首次空闲占用。此处新增的部分独立于该包；不在手机运行，也不能据此替换现有助手或跳过首次空闲证明。

## 只读提供者

`scripts/pecm30-ims-speech-owner.inc` 在独立构建的原 loader 末尾附加权限 0400 的 `ims_speech_owner`。锁内复核基带、PM、停止阶段、唯一客户端、代次、托管、队列异常、ALIVE 与内存就绪状态，再用原 `speech_call_snapshot` 一次复制状态。锁外只格式化文本。无 MMIO、发包或状态推进。原 `ims_speech_state` 和 `ims_speech_retired` 保持不变。

输出为 `unconfirmed` 或 `held-v1 epoch generation call transaction phase flags pending ack`。`held-v1` 仅表示该次读取时驱动仍有受管客户端，不证明谁持有、不证明 PCM 就绪、IMS 注册、通话成功或可安全停机。已发布过的客户端异常关闭时，原驱动 `speech_dev_release` 会将通道置错；正常 RELEASE 后不再返回持有快照。

## 用户态与测试

`scripts/pecm30-ims-speech-continuity.py` 只接受从初始零代次开始的采样，核对严格文本格式、同一资源代次、单调计数、同事务的阶段顺序和同步/异步控制确认。任一失败后当前跟踪器不可再次使用。取消、未知状态及不明确的过渡均拒绝。相同快照不证明期间未发生事件；这不是防重放的会话凭证。

`python3 -IB scripts/test-pecm30-ims-speech-owner.py` 构建独立 ARM64 loader，并用原语音代码在主机 ASan/UBSan 和 ARM64 用户态模拟器重放内存队列。两轮合成状态变化，含一次异步发布和一次同步确认，22 份快照逐字相同，19 项负例和原退役断言通过。用户态五项测试覆盖每对跨步采样、逆序与失效后重用、错误代次、非初始接管和伪确认。没有连接真实语音或无线设备。私有记录在 `artifacts/pecm30-ims-speech-owner-20261213/owner.log`。

## 下一步

尚须把校验器与 MM 当前发布的日志内容、锁、fd、会话 nonce 结合。`journal_publish` 原子替换 `intent`，会同时改变目录 ctime 与日志 inode；不得直接忽略这些变动，也不得允许新的 helper 从 `call-active` 接管。保持旧初始、失败保留及安全关停检查，待完整交接回放通过后再封装。当前 #304 旧 DMA 会话仍不具备冷交接证明。
