# PECM30：ModemManager 导出时序与语音通道接管（2026-12-13）

## 修复

在 #305 无网卡 ARM64 虚拟机中，旧 `speech-stage/stage-v3` 即使具备正确权限仍会报告 `Cold speech needs an explicit physical identity loader and live system bus`。`setup_ports` 早于 `reference/ModemManager-1.24.2/src/mm-device.c:390` 导出时对 `MM_BASE_MODEM_CONNECTION` 的赋值。旧插件把还没有连接的第一次尝试永久记作完成。该故障影响启用冷语音的候选，不能解释 #304 的运营商注册失败。

`scripts/mm-speech-platform-pecm30.c` 先连接属性通知，再读取当前值；没有连接时保持 `waiting-connection`，第一次有连接时断开通知、执行原有全部校验和绑定。销毁时同样撤销通知，不重复接管，不在失败后重试，也不向其他总线回退。98 项源文件清单仅该文件有变化。

当前候选为 `out/pecm30-ims-speech-stack-20261213/stage-v1`。插件 `38d158e9276337c802be858976f71ead4f16c67ae3dbc1bf6e216e6133d2d8db`，delta `a7657624e9895c6087a9fd318ec645b1f83aafe7b5332b203cf84efdebdcc06f`。以 `artifacts/pecm30-ims-speech-stack-20261213/build.json` 的完整 inventory、installer 和 reader 为准，不只核对 delta。首次封装漏检旧语音事务目录，20 项隔离测试发现并已修正；先前的 `rejected-old-transaction` 不得使用。包中没有虚拟机模块。保留原冷启动限制、七项交换和回退、独立断电证明及 NV 保护。

## 验证范围

- `qemu-system-aarch64 -nic none`，独立网络命名空间、私有 D-Bus、空白 GPT 快照。MM 使用实际 ARM64 二进制、候选 `.so` 和同一 `setpriv`；检查 MM 的 E/P/B=`0x2210c0`，模拟 MUX 持有进程 `0x201000`，均为 I/A=0、NNP=1。虚拟机的初始根目录是 1777，须对齐手机 0555；过高权限的模拟 MUX 会导致 MM 无权核对其 fd，因此按实际两项权限启动独立锚点进程，不增加 MM 权限。
- `scripts/tests/pecm30-ims-speech-guest.c` 只接受 `linux,dummy-virt` 和特定虚拟启动参数，拒绝 MT6853。使用候选的 port、shm、call 及退役判据。真实内核 miscdevice、系统调用、FIFO、互斥、重放 58 字节 ALIVE、SHM/USIP 初始化、ACK 单包及受管接管。q0、共享内存、寄存器均是虚拟内存，模拟端只消费一个符合格式的 ALIVE ACK；不映射物理硬件。外部模块构建使用只读工作区和独立可写 `M=MO=` 目录；试编时误落到 #305 缓存的生成文件已从原基线恢复，镜像哈希未变。
- 模拟 LTE 早通知和 NR 晚通知：`claimed-idle`、四项被动检查、MM 程序及插件映射、双租约、同一 `owner.lock` 排他锁、唯一语音 fd、同一会话 GVariant 记录、`Stop` 后相同归属、`PrepareShutdown` 后 `retired` 且内核退役检查返回 0，未遗留语音意图。接收和发送计数各 1，无语音启动或参数复制。第三组杀死持有者，留下意图、未释放，内核退役检查返回 `-EBUSY`。原被动三组含 NW DETACH + CME 5636 也通过。六组原始虚拟盘均未变化。
- AT、TTY 启动日志、资源代次、DMA、蜂窝前缀及注册通知为夹具。私有助手运行实际 `serve`、`check_manager` 和 `SessionIdentity.check_owner`；替换原网络命名空间参照和 DMA 对象，不是实际数据面、运营商注册或呼叫。未发送或接收业务短信、拨打电话、启动 PCM 或访问互联网。
- 20 项隔离安装与回退、12 项归属、13 项启动 TTY、6 项 MM 语音、3 项退役测试通过。目标仍为 #304，74 项安装锚点、3 份故障意图、旧 DMA 第 2 代，未获得交接证明。未对手机发 AT、切角色、执行停机或重启；五个原始 NV 分区保持只读，12 月 11 日现状备份的 8 项校验通过，未合并 COW。

## 复现

```sh
python3 -IB scripts/build-pecm30-ims-speech-stack.py --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --speech-stack -v
bash scripts/test-pecm30-ims-stack.sh --speech-idle
bash scripts/test-pecm30-ims-stack.sh
```

首次从已验证的前序包重建需在空的 `out/pecm30-ims-speech-stack-20261213` 下先执行 `python3 -IB scripts/build-pecm30-mm-speech.py --compile --require-ims-prefix --output out/pecm30-ims-speech-stack-20261213/mm-v1`，再执行不带 `--verify-only` 的构建脚本。构建拒绝覆盖已有版本。

## 剩余边界

本包只验证初始空闲到正常退役的路径。真实通话过程会更新日志文件和内核状态，不能把 `call-active`、`call-idle` 或任意 `unconfirmed` 当作首次空闲。仍需独立、可验证、贯穿会话的归属证据，且保持初次接管及终止判据不变。
