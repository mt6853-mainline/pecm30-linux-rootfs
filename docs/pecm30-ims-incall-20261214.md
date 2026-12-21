# PECM30 IMS：通话音频切换完成后核对最新列表（2026-12-14）

接 [VoPS 时序](pecm30-ims-vops-order-20261214.md)。这项问题在 MM 守护进程的通用语音调度层，不是 IMS 注册失败的原因。只更换插件不能交付本修复。

## 两个丢失事件

`reference/ModemManager-1.24.2/src/mm-iface-modem-voice.c` 的 `call_list_check_in_call_events` 根据上一次已完成的 `in_call_state` 决定是否需要建立或清理。异步操作还没完成时，新的状态变化可能已被 idle 回调消费，完成后却不再复查。使用原始源文件中的实际 setup、cleanup、状态判断和完成回调，接入本机实际 MM 语音桥及生命周期代码，模拟两槽状态与延时后端回执：

- 在建立完成前最后一路结束，只剩未接来电，原版清理次数 0，预期 1。
- 在清理完成前新一路进入活动，原版累计建立次数 1，预期 2。

`scripts/pecm30-mm-incall.patch` 让操作期间的状态变化只记一个待复核标记；完成后清除原操作引用，再走已有 idle 合并和完整列表计数。不会按过期事件逐个重播，也不提前把在途操作当作已经停止。原来电、等待、保持规则不变。修复保证变化不被遗忘，不保证正在建立的后端瞬时中断或没有瞬态声音。仍不能用 MM 通用完成回调代替底层音频成功证明。

## 验证

`python3 -IB scripts/test-pecm30-ims-incall.py --original` 复现两项失败。去掉 `--original` 后 ASan/UBSan 三项通过，第三项包含短时间状态反转和保持。`--arm64` 生成相同夹具，目标手机 bwrap 中三项通过；沙箱无系统总线、音频、基带设备和外部网络。MM 语音、生命周期、后端既有回归分别 6、1、1 项通过。模拟回执不经过真实音频设备。

`bash scripts/build-pecm30-mm-incall.sh` 在 `out/pecm30-ims-incall-20261214/` 下从单独源码副本和 rootfs 交叉编译；原参考树未修改。默认产物 `ModemManager` SHA256 `bab35d4c173cbb5502e74ad2130eae14ce43fa010b08527abc41aa0d5c53f583`，手机沙箱仅以 `LD_BIND_NOW=1` 验证 `--version`。该构建关闭测试接口，不能用于传入 `--test-enable` 的来宾测试。

显式 `--guest` 构建 `ModemManager.guest` SHA256 `50e01709e6d43695bb0ba3da5c922fa2ea8821da5835e880a5ebb7637cfe3638`。`bash scripts/test-pecm30-ims-stack.sh --incall` 使用此回放版与 `10198453` 插件，三组无网卡 ARM64 模拟注册、撤回和退出检查通过，虚拟盘不变。该组验证装载与兼容性，不测试实际通话音频。两版本均未替换系统文件。

实机复查：仍为 #305 `dda778bd`、系统 MM PID 4594、IMS 未注册、语音空闲，五块原始 NV 只读且完整哈希一致。没有重启、切换 USB 角色、开蜂窝数据、启动 IMS 注册、发送短信、拨号或播放音频。私有证据 `artifacts/pecm30-ims-incall-20261214/`。后续需为非测试版守护进程确认系统服务策略、依赖、软件包与回退边界，不能将它混入原插件双文件事务。
