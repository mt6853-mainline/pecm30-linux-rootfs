# PECM30 IMS：在途音频撤销联合部署（2026-12-14）

接 [撤销修复](pecm30-ims-cutoff-20261214.md) 和 [前一版实机状态](pecm30-ims-iflive-20261214.md)。`98fa744a` 已取代 `4003dd56`。新版解决最后一路结束时未能及时请求撤销建立的调度问题；实机没有触发通话，不能据此声称已验证无瞬态音频。

## 部署证据

- `scripts/build-pecm30-ims-cutoff.py` 复用上版构建流程。上版重建输出与原记录逐项相同。新版同步更新服务只读映射、守护进程、插件、助手和构建记录。两代守护进程作为固定依赖保留。真实系统 `/usr/bin/ModemManager` 仍是系统文件，运行中的 daemon 来自 `/var/lib/pecm30-mm-cutoff-c137ecd5/ModemManager`；`/var/lib/pecm30-mm-incall-bab35d4c/ModemManager` 仍是回退依赖。
- 手机沙箱的服务启动检查只接受新版二件组合，另三种均失败。tmpfs 副本模拟三次中断后正确恢复，回退时 74 项文件均恢复。真实系统只读核对旧发布链、74 项文件和三份回退，拒绝运行代次原地交换。
- 源 boot `2ae4c680-e83e-4e4f-96a4-ea0743b766d1` 正常 ExecStop，`native-quiesced`、0 重试，意图自然释放。一次关闭射频、两次确认无附着和无上下文。MD、SCP 和客户端有序释放后，经固定串号临时启动隔离 #305 `119cd078-f1c6-4a80-9915-0092de34ab17`。确认 LK 遗留 MD 关闭，交换从 `[0,false]` 到 `[3,true]`。两次交接均核对前一启动的 RTC 0→8192 和 SCP、WDT 回执，没有刷分区、切换 USB 角色、写原始 NV 或合并 COW。

## 正常启动

正常 #305 boot `2c58321a-1095-4451-9448-17a2ba576f1c`。MM PID 4486、开始时刻 4337；MUX PID 4215、开始时刻 4183。实际 MM exe `c137ecd5` 为只读私有挂载，插件 `ffd9100d`、bundle `8b861576`。四项服务 active 且无重启，NR 32768、WLAN 默认，无普通承载或通话。语音 `claimed-idle`，未复制参数或启用，LHIF 请求和错误为零。五块原始 NV 保持只读，哈希复核一致。

本次仅核对被动状态、助手入口和进程摘要，未消耗四项一次性查询、未启动专用助手、未申请 IMS 注册，未验证运营商 IMS、NR 短信、VoLTE/VoNR 或实际媒体。下次不要重放 `out/pecm30-ims-cutlive-20261214/` 中绑定旧代次的操作。证据见 `artifacts/pecm30-ims-cutlive-20261214/`。

```sh
python3 -IB scripts/build-pecm30-ims-cutoff.py --verify-only
python3 -IB scripts/test-pecm30-ims-incall.py
bash scripts/test-pecm30-ims-listener.sh --cutoff
```
