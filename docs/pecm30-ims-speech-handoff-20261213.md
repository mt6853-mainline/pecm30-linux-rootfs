# PECM30：语音通道持有凭据与 IMS 助手交接（2026-12-13）

## 修复目标

旧助手对整个 IMS 会话反复要求 `channel-idle` 第 2 条记录及固定 inode。真实后端更新 `intent` 使用原子文件交换，从准备语音开始目录时间与日志 inode 都会变化。只用旧条件会拒绝同一持有者的合法操作；单纯忽略文件替换则无法识别失去控制。新候选保留严格冷接管，只有从该接管开始的同一助手才能跟随后续发布。

## 实现

- `scripts/pecm30-speech-backend.c` 在日志交换、刷盘及读回后，保留一份只读密封 memfd。凭据含当前随机所有者、序号、阶段、目录和文件的设备号、inode、ctime 及完整记录 SHA-256。后端故障、退役开始和对象销毁时关闭凭据，保留原有未决日志处理。密封并不证明持有者身份，必须与被验证的 MM 进程和设备凭据一起使用。
- `scripts/pecm30-ims-speech-handoff.py` 初次必须通过原 `ColdSpeech.inspect`。运行中核对先前绑定、TTY 交还、原设备与独占 fd、原日志锁与 FLOCK、受保护目录和文件、进程持有的唯一密封 fd、提交内容、内核持有状态及事务连续性。采样期间遇到切换时最多读取四次，每次间隔 5 ms；不发命令。最终失败锁定当前校验器，不在通话中重新接管。`held-v1` 不替代 `claimed-idle` 或 `retired`，不授权放行普通移动数据。
- `scripts/build-pecm30-ims-speech-handoff.py` 以 `speech-stack/stage-v1` 完整清单为起点，更新 loader、符号注记、运行包哈希、插件、两份助手、前代事务拒绝、安装器与只读检查。98 项 MM 源中只更新 `pecm30-speech-backend.c`。新助手入口与旧版区分，未配置自启动。旧 `speech-stack`、`speech-stage` 只作对照。

## 已验证

`out/pecm30-ims-speech-handoff-20261213/stage-v1` 共 35 项，delta `832a57bd09db03af98cf54587387d6e1a0d9389c62a8a507f405d64adbbecd68`，完整清单 `3c661835efb7e180b2aaf54a4152b2604b655b315272a5054550ac6e8a4d44dd`。证据目录 `artifacts/pecm30-ims-speech-handoff-20261213/`，`second.log` 及 `guest/` 为成功回放，初次 `stack.log` 暴露测试程序早于 MM 对象导出的竞态，现等待 `State` 属性实际可读后才继续。

- 12 项跨进程测试：真实 C 后端在 ASan/UBSan 下使用隔离的私有总线、PTY 和模拟组件，另一进程核对真实文件交换、FLOCK、memfd 与内核格式的模拟快照。两轮状态循环，从记录 2 到 28，每次发布及稀疏读均通过，退役后无凭据。验证代次错误、目录更改、同内容替换、原地篡改、后端故障、丢锁、重复凭据、未密封凭据、内核提前、缺少内核证明、更新并发。未使用真实通话或声音；测试对每次发布插入同步点，不能证明所有硬件时序。
- 15 项原生语音后端用例及 20 项新包隔离事务用例通过。ARM64 `-nic none` 回放验证冷启动、模拟 LTE/NR 注册前后签收、正常退役和杀死 MM 后拒绝退役；三份空白虚拟磁盘均未变化。此处运行实际 ARM64 MM、插件、真实 miscdevice 和助手校验代码；AT、DMA、共享内存、资源代次与网络回应均为模拟，不是真实运营商测试。

```sh
python3 -IB scripts/build-pecm30-ims-speech-handoff.py --verify-only
python3 -IB scripts/test-pecm30-ims-speech-handoff.py
python3 -IB scripts/test-pecm30-speech-backend.py
python3 -IB scripts/test-pecm30-ims-park-isolated.py --speech-handoff -v
bash scripts/test-pecm30-ims-stack.sh --speech-handoff
```

## 未完成

当前 #304 不是这套候选，不得用它的故障会话热替换设备驱动。真实 IMS 注册仍未证实，短信、VoLTE、VoNR 均未做业务测试。下一步应复查原厂 IMS 注册前的配置与本地注册失败记录，尤其核对首个 IPv6 前缀、注册报告与网络撤回的因果顺序。保留原始 NV 只读及独立冷关停要求，不用通话、短信或真实联网来代替离线验证。
