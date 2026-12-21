# PECM30 IMS：助手版本匹配与提前下线（2026-12-14）

接 [两阶段部署](pecm30-ims-mmlive-20261214.md)。运行版仍为 `5c310f33`，新候选 `4003dd56` **只预存**。两项缺陷均有隔离复现，均不能解释为旧 #304 未注册的已证根因。

## 1. 注册准备阶段的确定性拒绝

`ColdSession` 从发布清单取得插件摘要 `2484226d…`，作为助手最后一个参数。旧 `isolated/pecm30-ims-private.py` 的 `main` 却固定 `0e48890d…`。`check_manager` 仅校验传入值和实际映射，单独通过该检查绕过了 main 的版本比较；真实入口会在建立监听之前拒绝本版参数。历史 `evidence/mm.json`、`evidence/speech.json` 仍对应较早快照。此处不改历史包。不要在运行版尝试直接启动助手或把参数伪装成旧版本。

`scripts/build-pecm30-ims-ifdown.py` 从实机发布记录生成三文件子事务，更新正式插件、服务预检查与启动 bundle，同时重建隔离助手的单版本限制和两份构建记录。恢复件为运行版三文件。对照实际安装插件对应的 `out/pecm30-ims-vops-order-20261214/mm-v1`，逐文件验证两版 98 个构建输入，只有控制器不同。`out/pecm30-ims-ifdown-20261214/mm-v2` 是完整 ARM64 构建，`mm-v1` 为不含语音组件的过程目录，不部署。MM 仍须使用私有只读映射 `bab35d4c…`，不能只换插件。

`scripts/tests/pecm30-ims-ifdown-entry.py` 在主机与手机的无设备、无网络沙箱中，从真实客户端构造参数，执行对应助手的入口，止于模拟的 manager 检查，未建监听或 DMA。旧版拒绝自身插件；新版认可自身插件，拒绝回退件和任意摘要。六种分别混入旧文件的构建也均拒绝。未验证真实会话。

## 2. ifdown 早于 NW DETACH

旧控制器只在已明确脱网时允许暂存提前下线。模拟 45 口上线 OK、助手终结回调未执行、44 口先通知同一 transport 下线；旧版此时立即 faulted。修正后，接口中断和脱网分别记录，不虚构 NW DETACH。立即撤销注册和服务，拒绝间隙中的过期成功通知；仅暂存一条未混入更新的同接口纯下线。收到匹配 WAIT 后复用正常下线流程。新一代重新选择和上线后仍需新注册证据。

冲突 PREFIX、重复下线、跨接口、附加更新或上线 OK 前的撤销仍停止；45 口下线拒绝仍保留意图，不视为已释放。八个新增场景覆盖脱网前后两种顺序、无脱网、拒绝和冲突。主机私有接口 90 项、核心 6 项、D-Bus 1 项、准入 26 项通过。手机的 15 项隔离 TUN 回放使用 ARM64 新控制器、模拟终端和 DMA；使用运行包中既有的 `serve` 接口，不经过其有缺陷的旧 main。新版 main 另由上述入口测试覆盖。

## 3. 实机状态与复查

正常 boot `e13012e3-3264-4b4c-8e0b-1ef24c5cccee`，启动约 793 秒后四项服务仍 active、0 次重启，MM/MUX PID 4593/4350，`claimed-idle`，仅查询 `GetStatus` 和公开属性，IMS 未注册。五块原始 NV 保持只读并通过全量哈希，普通承载与呼叫为空。未重放冷检查，未进行实机注册、短信、通话、音频或联网。未再重启、刷分区、切 USB 角色或合并 COW。

候选 `out/pecm30-ims-ifdown-20261214/stage-v1` 的 29 个文件已预存到 `/var/lib/pecm30-ims-speech-4003dd56`。手机 tmpfs 副本在三个交换点模拟中断，再发布并回退 74 项；模型只模拟祖先 inode。真实文件只读复核发布链、74 项安装、三份回退、依赖和当前启动拒绝条件通过。证据 `artifacts/pecm30-ims-ifdown-20261214/`。后续若要生效需独立有序冷部署，不能重放先前启动的关停脚本或本 boot 的一次性检查。

```sh
python3 -IB scripts/build-pecm30-ims-ifdown.py --verify-only
python3 -IB scripts/test-pecm30-ims-private.py -vk early_down
```
