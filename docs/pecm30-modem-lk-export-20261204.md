# PECM30 基带续作：隔离部署与本轮 LK 启动记录恢复

日期：2026-12-04。承接[第一阶段](pecm30-modem-bringup-20261204.md)。

后续：[MD 电源/时钟平台层与 LK 状态交接](pecm30-modem-platform-20261204.md)。
已本地构建 #304，但未部署；只读确认 LK 留下的 MD 电源仍为 ON，不能按冷态接管。

## 结论

**11 MiB 非缓存 SMEM 隔离已部署并实测；已从本轮 LK 状态取得有效启动记录，
不再依赖历史 Android header 确定 tag 长度和计数。**

当前仍没有在 Linux 上电/启动 MD、建立 CCIF 或通过 HS1/HS2；蜂窝网络仍不可用。
本轮只有只读取证、主机解析开发和两个 DT 变体的临时启动，没有刷分区、
改写 LK、加载 MD 驱动或访问 NV。恢复启动使用了两次已有验证依据的
TOPRGU SWRST，各只执行一次；没有把普通 reboot/poweroff 当作已验收。

证据目录：`artifacts/pecm30-modem-bootstrap-next-20261204/`。
阶段汇总：该目录 `verification.json`。

## 临时启动与运行状态

两个镜像复用完全相同的 #303 Image、配置、early-firmware ramdisk、模块与
cmdline，只改变 DTB。保留旧 #303 镜像与模块包，散列核验未变。

| 镜像 | DT 变化 | 结果 |
| --- | --- | --- |
| `artifacts/boot-rootfs-modem-reserve-20261204.img` | 八项 compatible、NC 3→11 MiB | 临时启动通过，全部九项 MD/DRDI reservation 匹配 |
| `artifacts/boot-rootfs-modem-lk-export-20261204.img` | 上述基础再加只读 LK 导出页隔离 | 临时启动通过，当前正在运行 |

隔离镜像 SHA256：

```text
a66f601d8ff014ee8e2e411797a492a5cb3dc13db4c1d5a6eed92d4452512ffa
```

当前 LK 导出诊断镜像 SHA256：

```text
c42084033b38994c3ecb11958296d5a44d43a8238becf1657a5f4cc8022014b3
```

当前内核仍为 `7.3.0-pm123-20261204-00055-g3eb8974ab7f6-dirty / #303`，
不是新编译的 #304。当前 boot ID：

```text
4d4eea5d-b026-405d-ba83-7df0da5a8083
```

root `/proc/iomem` 已确认：

```text
4c5d3000-4c5d3fff : reserved
8e000000-8eafffff : reserved
```

这两段均无 System RAM 重叠。第一段只在实验 DT overlay 中加入，没有把
LK 私有地址固化进正式板级 DTS；正式 DTS 的变更仍为第一阶段的隔离与标识。

收尾 systemd running、零失败服务、CPU0..7 在线、tainted=0，WLAN SSH
正常、USB UDC configured。未执行新的睡眠、USB role 或音频测试；重启后
发现一路 sink 默认解除静音，已将三路重新静音，没有改变音量或播放声音。

## Android 对照

第一次恢复路径中，读取了同 serial 的 Android 元数据：

- 系统型号 PECM30，内核 `4.14.186-by-sanba`，具有 KSU root；不能把这个
  正在运行的自定义内核当作所参考官方提交的逐字节对应产物。
- 本轮 chosen header 为 version 3 / size 2728 / count 20 / load_flags 1，
  global 和 per-MD errno 均为 0。
- `/sys/kernel/ccci/lk_md` 报告 LK Load MD Enabled、load success。
- 原厂兼容 DT 中的 NC reservation 仍为 3 MiB；内核日志同时显示
  `MD_POS no support,no CMA init`，不能声称已在该系统跑通 AMMS POS。
- 仅读取 header、保留内存、内核内存布局与 CCCI 状态，没有导出 NV、
  订户身份、短信、通话记录或环境录音。

Android header 是对照资料。下述 Linux 最终结果不使用它作为解析输入。

## IDA 确认的启动链

使用用户已有原厂 `docs/firmware/PECM30/lk/lk.img`，先验证 SHA256，再提取
512 字节镜像头后的 1,262,008 字节 payload。IDA MCP 将其按 ARM32、
image base `0x4c400000` 分析；原始导入默认为 64 位，需要把 segment 改为
32 位，并从已核对入口设置 ARM/Thumb 模式后分析。没有修改二进制字节。

数据库持久保存在证据目录 `lk-payload.bin.i64`，对应反汇编分别保存为
`lk-modem-disassembly.json`、`lk-exporter-addresses.json` 和
`lk-bss-and-mpu-helper.json`。

### 记录地址不是猜测值

- 正常 chosen/mddriver 属性写入函数位于 `0x4c442b2c`，由正常
  `boot_linux` 准备路径调用；当前直跳 helper 绕过了这段调用。
- 它调用 `0x4c4599d8`，后者复制 12 个 32 位字，即 48 字节 header。
- `0x4c4599e2` 的 `ADD R3, PC` 配合相对常量 `0x179dea`，得出源地址
  **`0x4c5d37d0`**。
- ARM 启动代码清零 BSS 范围 `0x4c5341b8..0x4c66ec9c`，覆盖该记录。
  因此保留并读取的是本次 LK 初始化后的状态，而不是直接相信旧 RAM 残留。

为避免 Linux 启动后分配这段 BSS，实验 overlay 只隔离
`0x4c5d3000 / 4 KiB`，并保留 `no-map`。没有在已运行的 System RAM 中
搜索 header，也没有通过 `/dev/mem` 扫描整个 LK/BSS。

### 实机结果

`live-lk-export-final.json` 在当前 boot ID 下报告：

```text
origin = binary-pinned-LK-private-BSS
header address = 0x4c5d37d0
tag base = 0xbff70000
used size = 2728
version = 3
count = 20
load_flags = 1
global / per-MD errno = 0
```

使用该 header，当场只读映射固定 tag 区，20 项完整解析成功。
**LK 本轮报告 MD1 预加载成功；当前 chosen 缺失不能再被解释为“确定没有
预加载固件”。** 但这仍不是独立验证 MD 镜像的认证、重定位、运行状态或
CPU release。工具继续报告 `modem_start_authorized=false`，不会发 SMC 或
尝试 CCIF 访问；`freshness_verified=false` 保留为对固件/内容证明的限制，
不再表示解析边界只能从历史 header 获取。

LK 私有地址与二进制版本强绑定，这只是 bring-up 只读兜底。长期应恢复
标准启动信息交接或实现匹配 MT6297 的安全固件加载，不能把该地址冒充通用 ABI。

## MPU ABI：24 字节，不是参考头里的 20 字节

参考官方头文件及 qqcandy 头文件均声明旧的五字段 `_mpu_cfg`；不能直接
用于本机 LK 输出的 `11 × 24 = 264` 字节 payload。

IDA 对生产者 `0x4c42613c` 的审计确认：

- 使用 `3 × index << 3` 索引，记录 stride 为 24。
- start / inclusive end / region ID 位于 offset 0 / 4 / 8。
- 调用权限编码 helper `0x4c425440` 时传入 record + 12；helper 的
  `STM R0, {R2,R5}` 写入两个权限字，位于 offset 12 / 16。
- 最后 4 字节本轮仍作为 opaque tail，不猜成旧头里的 relate_region。

只读解析器已加入该前缀的严格长度、范围、region ID 与重复检查，当前解析
出 11 个区域。NC 区 ID25 为 `0x8e000000..0x8eafffff`，security 子区 ID8
为 `0x8e900000..0x8e9fffff`，cache 区 ID24 为
`0x88000000..0x8d45ffff`。这些结果与已隔离范围一致。

**只解析和记录权限字，未应用 EMI MPU 配置，未映射这些区域的内容。**

## 只读工具门禁

新增 `scripts/pecm30-modem-lk-read.py`，必须显式提供
`--inspect-lk-header --expect-boot-id`。

读取前验证固定 serial、板型、boot ID、DT cell/ranges、精确 export reg、
no-map、非 reusable、root iomem 完整 reserved 覆盖，以及安装 LK 分区的
精确 5 MiB 大小和已审计 SHA256。

只有全部满足，才用只读 fd / `mmap.ACCESS_READ` 映射这一页，只复制
offset `0x7d0` 的 48 字节，两次拷贝必须一致；不会保存整页 BSS。
可选 `--inspect-tags` 还必须通过原有 tag 区门禁，并拒绝 chosen 与 LK
记录不一致。原始 header 仅以独占新建 0600 文件保存。

未加入 export 页的第一候选上，工具已实测拒绝访问，日志为
`export-refuses-unreserved.log`。这不是通过读普通 RAM 冒险找到的地址。

## 回归与下一步

44 项 bootinfo/MPU 测试、10 项 LK reader 测试以及 10 项 rootfs 测试通过。
包含实测 tag 夹具、20/24 字节误配拒绝、区域重复/越界、错误 LK 散列、
无 no-map/无 reservation、映射失败关闭 fd、读取不一致拒绝与编译后 DTB。

下一阻断已收敛到 **MD 电源/源时钟/访问门与 CCIF 平台层**，而不是继续
猜测 tag 地址。应先按原厂时序实现有失败回滚的 MD1 domain/时钟消费者，
核对 ATF 和 MPU 所有权，再进行可控的首次 MD release；不能直接运行
MT6895 的初始化/寄存器 dump。HS1/HS2、FS/RPC、AT/SIM 与蜂窝业务仍分别待验。
