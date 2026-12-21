# PECM30 IMS：区分注册报告的接入制式和实际业务（2026-12-13）

接 [链路地址与 IID](pecm30-ims-iid-20261213.md)。**目前没有真实 IMS 注册成功的证据。** 最新候选在 `GetStatus` 的 `registration-reports.EIREG` 内新增可选 `reported-access-hint`。只描述最后一条有效报告，不是当前通话承载、业务可用性或驻网制式。没有把提示接到短信、语音、注册成功、清理或恢复逻辑。

## 原机证据

用 IDA 分析同机 RIL `7349eb16b05ae99d62316a5b61b3e3475e07ab0d6892de700bcde574eafd4c3a` 和 MD `b1f6cccc053c7da149c65bfe151696d24b805f892de28c8f5a8678d643234e33`。证据在 `artifacts/pecm30-ims-access-20261213/`，`check.py` 回核 1306 个不同起始地址的指令字节、跳表和三份原始日志；转换语义为静态分析推断，不是实网抓包或对整段程序的仿真。

- RIL `0x3c7e9c` 把第六个整数标为 RAT；`0x251ee8` 使用的 Android 无线制式值不能直接套用。原机 MD 的 `0x900c7782` 按偏移 4、6、10、7、11、8、16、5 排列八个字段。`0x90acb238` 的分支表位于 `0x91d73b96`，只有分类 1 将偏移 4 写 1、偏移 5 写 2。第八字段不是 SIM 卡槽。
- `md-account.json`、`md-rat.json`、`md-rat-end.json`：`0x90ad0b96` 比较账户的注册状态机值与 2。`0x90ad0ba2` 不满足时返回 `0x80`，再经过 `0x90acf262` 和 `0x90acf238` 生成 10。10 不能反推出唯一内部状态，更不能认定为某个接入网。`verification.json` 中 12 月 11、12、13 日三个不同日志分别有 3、3、1 条，均为状态 0、RAT 10；未发现正向样本。
- `md-access.json`、`md-pani-tables.json`：`0x90b9cd7e` 与 `0x90b9ce3e` 长短标识表分别把 12/13 映射到 E-UTRAN、14/15 映射到 NR。`md-bridge.json` 的 `0x90b3eeae` 是 IMS 注册状态请求实际调用的 `imcb_rat_conv_to_imc`，返回值写入消息偏移 `4+0xc`。`md-account-update.json` 的 `0x90ac7120` 和 `0x90ac7a48` 取偏移 `0x10`，经 `0x90ad0dea` 进入账户更新。`md-imcb-switch.json` 给出 IMCB 到 IMC 的转换，不直接使用 SIP 标识索引。

| 标识族 | IMCB | IMC | `0x90acf262` | `0x90acf238` 及 EIREG 第六项 |
| --- | --- | --- | --- | --- |
| E-UTRAN | 12 / 13 | 3 / 4 | 1 | 0 |
| NR | 14 / 15 | 14 / 15 | 6 | 5 |

`scripts/mm-ims-pecm30.c` 只在八项、状态 1、类型 0、扩展 2 时将第六项 0/5 提示为 `lte`/`nr`。保留所有原始整数。其他合法报告不带提示，不继承上一条。七字段和未识别值不推断；无新增方法、定时器或 AT 命令。真实网络的正向映射仍待验证，即使出现提示也不能把它当作 VoLTE、VoNR 或 NR 短信成功。

## 验证和现场

- `before.log` 在旧版复现缺少诊断，`counts.json` 为本地 8 套 112 项最外层测试，包含 48 项接口回放和两版各 15 项安装/回滚。D-Bus 和核心用例验证仅凭 EIREG 不会变为已注册。`phone.log` 在手机独立命名空间运行 3 项 ARM64 核心用例。
- `load-{locked,ready,lte,nr,withdrawn}.log` 使用目标机 MM、实际 ARM64 插件、私有总线和模拟 Unix 端口。合成 LTE、NR 和 NR 后撤销的报告均通过真实串口解析及 GetStatus；撤销后提示消失，注册、短信、语音均仍为假。没有向真实基带发送命令。没有测试短信、通话、音频或蜂窝联网。
- `live.log` 确认固定主机、序列号、启动代次及只读快照未变，五块原始 NV 保持只读、哈希匹配；`backup.log` 仅核实 2026-12-11 现状备份八项。未合并 COW、改 USB 角色、重启或刷写。实际 #304 旧 DMA 仍运行，无有序停机接口，USB 无目标匹配。必须独立冷关停后按 [#305 隔离流程](pecm30-ims-early-20261213.md) 从 LHIF-v1 一次交换，不安装中间版本，不热换。

`out/pecm30-ims-access-20261213/stage-v1` 为 29 项私有文件，未安装。较 IID 版 98 个候选源仅修改 `mm-ims-pecm30.c`。插件 SHA256 `75ac09772cd02734e68b2c31b9261d46d81ba5aa0a8a97233922a5d0f4a5ee7c`，delta `16aa5cd699a4f02facc007246dd0f45b57a701ea38339bd26c2e82b2c29dc7e0`，bundle `56f8dbf37a14b5f4ecb6c4a3b6570a632abba2e61f4d6d5fa5e52c4e1db7f87e`。

```sh
python3 -IB out/pecm30-ims-access-20261213/check.py
python3 -IB scripts/build-pecm30-ims-incoming.py --access --verify-only
python3 -IB scripts/test-pecm30-ims-park-isolated.py --access
```
