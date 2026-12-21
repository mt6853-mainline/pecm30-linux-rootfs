# PECM30 NVRAM 备份与只读审计

## 结论与后续约束

2026-12-11 用户要求 NVRAM 保持只读。本轮暂停 IMS 配置实验，仅核实备份、
加强 Linux 原分区只读保护，并读取当前完整分区备份；没有发送 AT、重启、
恢复基带、刷分区、回写 NV、切换 USB 角色或进行短信/通话/蜂窝数据测试。

后续 Linux 基带工作必须遵守：

- `nvram`、`nvdata`、`nvcfg`、`protect1`、`protect2` 原分区禁止回写，
  不恢复备份、不运行修复工具、不改校准、IMEI 或 NV 记录。
- 每次启动、加载或部署前重新核实固定序列号、分区身份、块设备只读状态；
  五分区 `blockdev --getro` 必须为 `1`。本次 `BLKROSET` 只对当前 Linux
  启动有效，不能宣称已经持久化到后续启动或约束了 Android。
- 原 NV 文件系统必须为 `ro`，ext4 必须禁用日志重放（`noload` / `norecovery`）；
  仅 `mount -o ro` 不能替代这一要求。loader 必须保持 `fs_write_inplace=0`。
- 基带自动写入的 `/var/lib/pecm30-md-overlay/` 是独立运行副本，不是原分区。
  不得合回原分区，也不得把它描述成未变化的原始 NVRAM；本轮不清空、
  替换或禁写活动 COW，避免破坏现有基带会话。不手工修改 NV 字节试探 IMS。
- NV 备份包含设备私密数据，仅留在本地受限目录，不提交或公开原始内容。

## 后续启动保护的本地补齐

后续 IMS 续作已在现有 `scripts/pecm30-md-stage-start.py` 中补入五原分区只读门禁，
置于 BROM/MD/SCP 初始化之前：只读 pin 块设备 fd，先验 sysfs 标签、尺寸、唯一设备、
所有权及现有 `ro,noload` 挂载，再仅设置块只读并读回；失败阻止启动，不回退为可写。
10项专门门禁、39项启动、4项打包和30项旧冷包测试通过。
这是**本地候选，尚未部署**；现有安装的后续启动仍须单独核验及加固，不能依赖当前 `BLKROSET`。
14:50:06 UTC 手机只读复核中，五块尺寸/标签/只读 ioctl 及完整 SHA256 与当前备份均一致。
没有执行新的手机保护入口、重启或 NV 内容写入。详见[IMSM/APN续作](pecm30-imcb-register-apn-20261211.md)。

## 以前是否备份

本轮检查了工作区 `backups/` 清单、`artifacts/`、`work/`、`device-info/`、
相关文件/文档及目标机常用备份位置，**没有找到可验证的、实验前的五个完整
NV 分区镜像**。这不是对所有外部存储位置的断言，但不能据此声称以前有完整备份。

- `backups/pecm30-before-rootfs-20261120/manifest.json` 和 `SHA256SUMS`
  仅列 boot/recovery/dtbo/vbmeta/lk/metadata，不含 NV 分区。
- `backups/pecm30-before-native-default-20261103T174257/SHA256SUMS`
  仅列 mainline boot 和内核配置。
- `fastnvram-mode3-20261206.sha256` 是实现/模块校验，不能当作 NV 备份。
- 手机存在旧 COW 副本目录，但不是物理 NV 分区的完整备份。
- `artifacts/pecm30-sms-receive-20261209/android-nv-readonly-audit.txt`
  保存了部分原分区历史 SHA256，哈希也不是可恢复的镜像。

## 本轮补做的当前状态备份

目录：`backups/pecm30-nv-current-20261211T123730Z/`。
这是 **2026-12-11 当前状态备份，不冒充实验前备份或出厂原始备份**。
目录权限 `0700`、文件权限 `0600`，未使用 `/tmp`。

身份：固定 serial `PECM30TEST000001`，boot
`f28fd3ef-a2e8-4bce-9f8d-015d362c09a0`。
每次远端操作均检查唯一序列号及此 boot；读取时核对 block 类型、目标路径、
分区尺寸、块只读状态和 `fs_write_inplace=0`。

| 分区 | 当前设备 | 完整尺寸 |
| --- | --- | ---: |
| nvram | /dev/sdc24 | 67,108,864 字节 |
| nvdata | /dev/sdc14 | 67,108,864 字节 |
| nvcfg | /dev/sdc13 | 33,554,432 字节 |
| protect1 | /dev/sdc18 | 8,388,608 字节 |
| protect2 | /dev/sdc19 | 8,388,608 字节 |

共 176 MiB。原设备只以 `O_RDONLY` 打开，经 SSH 直接读取到主机；
每个镜像核对精确长度、主机 SHA256、目标读取前和读取后 SHA256，全部一致。
详细清单、前后身份/服务状态和校验见该目录的 `manifest.json`、
`device-before.json`、`device-after.json` 和 `SHA256SUMS`。

当前物理 `nvram` 的 SHA256 为
`d04952e0deb82214f01095c04ec78a33fbe9e7ba576c2155a45714e657fa1fc4`，
与工作区 12 月 9 日 Android 审计记录完全一致。
`nvcfg`、`protect1`、`protect2` 与该历史记录不同，`nvdata` 无该次历史哈希；
不能因此宣称全部 NV 内容自实验前始终未变，也不能无证据归因于某次 Linux 操作。
历史审计明确显示 Android 将这些文件系统挂载为 `rw`，不是静态原厂镜像。
本轮备份前后五个分区均未变化，不对历史差异进行回写或自动恢复。

## 当前只读保护与会话

加固前，四个已挂载文件系统均为 `ro,relatime,norecovery`，
loader `fs_write_inplace=0`，但五个块设备 `--getro` 均为 `0`。
确认分区标签、设备、尺寸和只读/禁日志重放挂载后，仅执行 `blockdev --setro`，
五个块设备读回均为 `1`。该 ioctl 修改内核只读标志，不写分区内容。
初次保护记录：`artifacts/pecm30-nv-readonly-audit-20261211/block-readonly.json`。

正式 MM/MUX 身份以备份目录前后快照为准：
`ModemManager.service` PID2799、`pecm30-gsm-mux.service` PID2773，
均 active/NRestarts0；owner/loader inode43663/44372、generation1 未变。
初次保护记录还查询了非正式 `pecm30-radio-mux.service`，不能将那个 inactive
结果误读成正式 MUX 已停止。没有重启服务或重放已消费的维护交接。

IMS 仍未注册；此备份/保护工作不代表 IMS、VoLTE 或 VoNR 目标完成。
