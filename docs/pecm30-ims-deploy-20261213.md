# PECM30 IMS：实机预存与隔离部署验证（2026-12-13）

接 [单次注册](pecm30-ims-admission-20261213.md)。候选版本仍是 `out/pecm30-ims-admission-20261213/stage-v1`，未重打包。**已预存，不是已启用。** 未对真实基带调用 `Start` 或配置命令，未发短信、未拨号、未进行业务或蜂窝联网测试。没有做热切换、卸载、复位、重启、刷分区、改变 USB 角色或合并 COW。

## 真机上的变化

`scripts/pecm30-ims-prestage-phone.sh` 核对固定 USB 序列号、SSH 主机密钥、内核序列号、旧 boot 和故障状态。只有 `--prestage` 允许写入。`scripts/pecm30-ims-prestage.py` 只接收事先确定的 35 项和独立客户端，完整校验后才写入私有临时目录，文件刷盘、回读并逐目录无覆盖发布。目录 0700、文件 0600、root:root。两份预存各自原子发布，不是单个跨目录事务；相同输入只核验，不同内容或权限拒绝覆盖。没有服务引用预存目录，也没有写入系统插件目录。

| 位置 | 内容及 SHA-256 |
| --- | --- |
| `/var/lib/pecm30-ims-speech-f1220418` | 35 项清单 `555b5fab3a9c9a147a014c41c775142f2605ff8355ef049bdfbc10a9367c3956`，含私有证据和回退副本，不得分发 |
| `/var/lib/pecm30-ims-client-00dfbb3297cb/pecm30-ims-admission.py` | 独立入口 `00dfbb3297cb165f51dbd9ef81c6603f5a9ac18ecbab3d5b01d2e9509f693b22`，不在 35 项内 |

真机重新读取安装器、归档、服务依赖及 74 项前代内容，确认七对回退哈希全部吻合且无活动交换。独立入口以测试占位 boot 作为 `--installed-from`，只验证在当前 #304 的内核检查处拒绝；占位符不代表已安装，不得当作后续正式 boot。MM 与 MUX 重启计数均为 0，移动连接无自动连接，默认路由仍走 WLAN。三份原意图及代次 2 均匹配现场归档，五块原始 NV 只读且现状哈希相符。12 月 11 日八项备份校验通过，不是实验前原始备份。

## 验证覆盖

- `scripts/test-pecm30-ims-deploy-phone.sh` 在目标机以非特权用户命名空间、私有 PID、网络、挂载、`/run`、设备树和临时根执行。仅复制原 74 个目标和依赖，不继承系统总线，`/usr` 只读。以副本和模拟关停条件跑正式文件事务；第 3 项插件交换后中断子进程，验证尚未发布，再恢复、校验发布记录，用原机 ARM64 ModemManager 和私有 D-Bus 加载交换后的插件。进程映射的 inode 与副本一致，无调制解调器对象，退出后回滚，74 项原文件身份恢复。另验证截断传输、非法名称、已占用客户端权限变化和相同内容重复投递。未在活动路径执行安装器。
- `scripts/pecm30-ims-admission.py` 在不连接唯一监听端点的情况下，用原始网络命名空间的 UNIX 监听表和助手文件描述符核对 `SOCK_SEQPACKET` 及日志写端。启动须读到完整首行；阶段记录写入前后校验旧记录。实机沙箱和本机各 11 项覆盖真实子进程监听、写端丢失、路径被另一进程监听、残行、提前接入、旧记录变化、接口换代和模拟驱动状态。进程启动由测试夹具完成，不代表真机 systemd 已启动候选助手。
- `Start` 返回和后读分别核对 MM、助手逐条确认记录、实际命名空间、接口编号、队列 3 和驱动 `ims_binding`。只有本冷包的助手已要求启动时 LHIF 请求与映射基线均为 0，且每次新上线恰有一次新映射，才可按确认序列逐代核对。不能把旧会话的请求数、驱动代次或 MM 代次直接等同。前缀只有 `prefix-derived` 后得到对应 `confirmed` 才算已确认。失败不自动重试。
- `guest-2.log` 和 `guest/`：#305 ARM64 虚拟机无网卡、模拟磁盘快照，LTE 首查和 NR 迟通知均通过。启动记录由夹具生成，实际 NetAgent 的接口事件和前缀确认通过候选 `Journal` 写入，`Start` 和后读均核对同一事务、命名空间、TUN 接口编号、transport 100、第一代和全局前缀。随后正常释放，模拟磁盘内容不变。串口、队列映射与运营商响应仍是模拟。

## 再验证与限制

```sh
python3 -IB scripts/test-pecm30-ims-admission.py -v
python3 -IB scripts/tests/pecm30-ims-admission-proof.py -v
python3 -IB scripts/test-pecm30-ims-park-isolated.py --admission -v
python3 -IB scripts/test-pecm30-ims-private.py -v
bash scripts/test-pecm30-ims-stack.sh --admission
bash scripts/test-pecm30-ims-deploy-phone.sh
bash scripts/pecm30-ims-prestage-phone.sh
```

末两条仅适用于当前固定 #304 现场；最后一条默认只读。`artifacts/pecm30-ims-deploy-20261213/` 内 `phone-4.log` 是完整隔离部署验证；`phone-3.log` 是早期测试误将截断 JSON 只按 `ValueError` 文本匹配，现断言精确 `JSONDecodeError` 且检查无残留。`prestage.log`、`device-readback.log` 和 `post.log` 是真实预存与复核。原 19 项准入、20 项冷交换、80 项私有接口通过。

**下一步仍需独立冷关停。** [旧 DMA 故障现场](pecm30-ims-lhif-live-20261213.md)没有已验证的有序停机接口，不能调用 `run=0`、删除租约或把普通重启当作交接。待满足 [隔离启动条件](pecm30-ims-early-20261213.md) 后再验证 #305 的实际电源、原始 NV 与冷交换，使用真实的两个 boot 检验正常启动。运营商 IMS 注册、NR 短信、VoLTE、VoNR 无新增实网结论。
