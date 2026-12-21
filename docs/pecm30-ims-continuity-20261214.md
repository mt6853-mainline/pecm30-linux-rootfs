# PECM30：手机端按需激活和 IMS 关停顺序（2026-12-14）

接 [NR 首次注册](pecm30-ims-nr-live-20261214.md)。#305 `a7585fc8` 加 `6b0aa09b` 未换版。没有重启、切换制式、短信、通话或普通联网测试。

## 手机端按需入口

`/var/lib/pecm30-ims-activate-a7585fc8/` 是独立的四文件目录，不替换原准入程序或 29 项正式安装，不设开机自启动。仅适用于本次隔离安装凭据。可在手机终端执行，不依赖电脑传入 boot ID。仍要求本地 WLAN 默认路由和原准入全部约束。

```sh
sudo env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB /var/lib/pecm30-ims-activate-a7585fc8/pecm30-ims-activate.py
```

无参数只检查。**只有显式追加 `--ensure-once` 才可能新建 IMS 专用注册**。干净的正常启动按单一 LTE / NR 选择 `volte-sms` 或 `volte-vonr-sms`，不改制式。入口核验两个固定清单、29 + 5 个文件及只读检查器。在现有原子尝试目录外不另建重试路径；若已确认，核验本次回执、当前 MM 服务位、助手与设备映射、制式和五块 NV，返回 `started=false`。不完整、服务撤回、接入制式不一致或其他复核失败时退出，不移除原记录、不重新走检查或再次 `Start`。退出非零并不等同于基带未注册。

`scripts/test-pecm30-ims-activate.py` 9 项通过，包括用实际配对客户端的 `Admission` 及合成数据检查 LTE/NR 方法序列、失败和并发。手机在既有注册上分别执行无参数及 `--ensure-once`，`existing.json` 和 `ensure.json` 除时长外一致。新入口首次激活仍待独立干净窗口验证。手机上实际完成首注的是它调用的原客户端。

## 关停顺序

原始临时助手仅有系统默认依赖，与 MM 之间没有停止先后约束。MM 的 `ExecStop` 需要助手完成接口撤销和 DMA 释放，不能让系统同时向助手发出终止信号。安装 `scripts/pecm30-ims-admission-order.conf` 到 `/etc/systemd/system/pecm30-ims-admission-.service.d/40-order.conf`，只影响该前缀单元，未调整 MM 的两个原 drop-in。只设置顺序，不拉起任何服务。

在同机用 `scripts/test-pecm30-ims-stop-order.py` 创建三项替身，按同一停止事务实测 **MM → 助手 → MUX**，临时文件与替身已退出。实机加载配置后逐项检查正反四条依赖和三者调用实例未变。仅 `daemon-reload`，未重启任何真实服务。此验证不证明真实运营商停用、MM 故障退出或 DMA 退役成功。不要强制拆卸模块或清除租约。

证据在 `artifacts/pecm30-ims-continuity-20261214/`。`ordering.log`、`probe.log`、`stop-test.log`、`installed-order.json` 和 `ordered.log` 为顺序证据。`after-order.json` 在首注确认后 1066 秒仍为 NR、语音短信服务位 5、普通承载 0、语音空闲、五块原始 NV 只读且全量哈希一致。`observed.jsonl` 独立追加注册报告，不能把旧 `ESIPREGINFO` 重复采样当作续注册。`EREGRT` 的 resub 和 rereg 是不同字段，未验证计时单位。

在用 `mm-radio-pecm30.c` 的 `set_current_modes` 在 `pecm30_dpmaif` 存在时拒绝改制式。LTE 单独注册要等独立正常启动，在尚无 IMS 尝试和 DMA 时准备；不绕过拒绝、不在当前 NR 会话强切。LTE 之后恢复自动模式同样需要先按序释放。切换前必须处理恢复方案，不能沿用前一代 boot 绑定的维护脚本。
