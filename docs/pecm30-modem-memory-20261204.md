# PECM30 基带：remap/MPU 门禁与 ATF 阶段限制

日期：2026-12-04。承接 [首次 ROM 与资源层](pecm30-modem-owner-20261204.md)。

## 结论

**尚未取得可信的实际 MPU/remap 配置，不能启动 MD。** 本轮消除了两种
错误取证路径，并取得能解释实机拒绝的 ATF 日志：

1. 厂商源码的 `0xc200050b / command 2` 在本机 ATF 不实现读取，而是返回
   command 值 `2`；不能把它当作 MPU 读值。
2. 旧 `0x82000261` 虽有真正只读实现，但只存在于 LK dispatcher。Linux
   阶段的一次实测被拒绝，日志明确记录 `unknown 64B kernel SMC(0x82000261)`。
3. AP 非安全窗口 `0x10043000..0x10043020` 两份读回相同且全部为零；
   **不能区分真实零配置、非安全读零或其他不可见状态**，不得据此重写 remap。

设备维持 #303、同一 boot ID、WLAN SSH 正常。没有 MD release、供电/时钟
写入、MPU/remap 写入、NV 访问、重启、USB role 写入或分区刷写。
证据位于 `artifacts/pecm30-modem-memory-gates-20261204/`。

## 1. 必须检查完整 SMC 分发链

用户 OPPO 源码 commit `0322de2fcec98f0938b9475e1014eb8cb9ac64a3` 中
`drivers/memory/mediatek/emimpu.c` 的读取参数是 command 2、类型、region、
group；当前安装 TEE 的反汇编却不同：

| 路径 | 当前二进制证据 | 本轮处理 |
| --- | --- | --- |
| 新 EMIMPU handler | `0x4ce0df54` 只处理 command 0、4、5；默认返回原 command | 未调用 command 2 |
| 旧 EMI READ | `0x4ce0e05c` 检查 offset≤`0x93c`，从 `0x10226000+offset` 执行 LDR/DSB，无硬件写 | 首次实测后停用 |
| 旧 dispatcher | `0x4ce0e72c` 中 `0x82000261` 才调用上述 READ | 不等于 Linux 可达 |
| 总 dispatcher | `0x4ce0f740` 根据 stage/global 选择 LK 或 kernel handler | 必须以反汇编为准 |
| 内核交接 | `0x4ce0d2f8` 向 stage 全局 `0x4ce35088` 写零；kernel handler `0x4ce0ed68` 不处理旧 READ | 解释 Linux 拒绝 |

IDA 将该全局误视为只读常量，导致总 dispatcher 的伪代码漏掉动态分支。
本轮用指令流及实际日志交叉核对，没有将有误的简化伪代码当成 ABI 保证。

原候选 helper 固定读取 32 区×4 字段、两份样本，理论最多 256 次 SMC；
实机第一项即返回超出合法 u32 的结果，模块 init 返回 `-EPROTO`。ATF 日志
仅有一条该 READ 拒绝记录，与第一项即停止一致；**没有取得任何 MPU 样本，
也没有执行 256 次实机读取**。当时模块没有保存原始 a0，不能伪造其具体值。

一次性 `memory-<boot-id>.attempt.json` 保留，未删除或重试。被拒绝候选的
源文件、模块和编译/测试记录归档于 `legacy-attempt/`，生产内核目录中的
候选 header 已撤下；最终诊断模块完全不含 SMC，旧 CLI 选项也已移除。

command 4 的 debug dump 不可当只读替代品：它修改内部状态、持久标记，
并进入其他硬件 dump 路径。command 5 消费内部队列指针，也不是 MPU
配置读取。二者均未执行；未尝试伪造 stage 或直接读安全 EMI 窗口。

## 2. AP remap 采样与解码边界

最终 `scripts/tests/pecm30-modem-memory-live.c` 只做如下动作：

- 显式 `inspect=1`，检查 PECM30/MT6853 compatible 和完整固定序列号 token。
- 拒绝与 System RAM 相交或已被占用的固定 36 字节 AP 窗口；临时 request、
  ioremap，两次各读 9 个字，检查相等后在 init 内释放映射及资源。
- 仅导出 `snapshot_valid` 和 9 个 remap 字；没有 MPU 数组、SMC、MD MMIO、
  任意地址入口、供电/时钟/角色操作，exit 不操作硬件。

`scripts/pecm30-modem-memory-probe.py --inspect-ap-remap` 在执行前验证：
固定 serial/boot ID、板型、TEE1 完整散列与 TEE2 ATF 前缀、已安装 LK、
完整 no-map 隔离和 11 MiB NC SMEM、chosen/private header 一致性、有效 tag、
root 保护路径、模块名称/SHA/vermagic。独立 `remap-<boot-id>.attempt.json`
禁止重放；这是新的一次**零 SMC** AP 读取，不是重试被拒绝的 EMI 调用。
读取后确认相同 header/tag/boot ID，并卸载模块。

ATF 二进制明确每个 entry 为 10 bit、32 MiB。bank0/1 占 packed ordinal
0..15；**ordinal 16 不能误当成 bank4 slot0**。bank4 实际从 word5 bits20
开始，依次位于 `(5,20),(6,0),(6,10),(6,20),(7,0),(7,10),(7,20),(8,0)`。
原厂 LK 为 NC 和 cache 各固定编程四个 slot，不按 cache 长度缩成三个。

本机 LK tag 给出的预期是 bank0/1 从 `0xe0000000` 连续映射 16 个 slot；
bank4 前四项从 `0x8e000000` 起，后四项从 `0x88000000` 起。实际 AP
九个字均为零，24 项比较均不匹配；这只是**非安全读回观察值**，不是安全
世界真实配置已为零的证明。report 中 `modem_start_authorized` 始终 false。
也不能凭这些 32 MiB 窗口就允许 MD 访问已回收的 Linux RAM 洞。

MPU 将来的可信对比仍应包括全部 32 区、11 条 LK tag 区间、重叠/优先级、
回收洞和有效权限。当前 ATF SET 将 APC 写为 low24，bit31 锁状态保存在
私有缓存 `0x4ce3f5c0+region`；比较 tag 时不能要求硬件保留 bit31，不能
把 low24 匹配说成软件锁已验收。该部分目前只有离线解析测试，无实测值。

## 3. 新增不消费日志的 ATF 取证通道

`scripts/pecm30-modem-atf-log.py` 只读固定 no-map
`0xbfe00000 / 0x40000`，先核验身份、TEE/LK 与 DT/iomem 保留区。
不调用 SMC，不使用会更新 read offset 的原厂 logger read 路径，不追随
crash 指针，不修改任何 ring 元数据。两份完整快照及 SHA 保存在私有 JSON。

实机两份快照完全相同：

```text
ring: 0xbfe00200 / 79360 bytes
write offset: 25119; read offset: 0
snapshot SHA256: 8f98487d493ac8983ef0ee3c9ff788b79af560a45d4325788d5e7a0c7b203bff
[17584.506362] mediatek_plat_sip_handler_kernel: unknown 64B kernel SMC(0x82000261)
```

同一 ring 另有 793 条既有 `0xc2000550` 拒绝记录；不是本轮新调用，也
不在本轮顺便修改其调用者。ring 已覆盖早期启动片段，不能据此证明首次
BROM 从未运行或早期 remap 未设置；日志格式、可能计数回绕和历史残留
均保留新鲜度未验证标志。其 kernel READ 拒绝与本轮唯一尝试相吻合。

## 4. 订正既有 helper 放置假设

`0x4c4abc10` 并非“无引用零填充”：LK `0x4c425440`、`0x4c425764` 用它
作 MPU permission table base，按 `region*128` 取 16 个 8 字节条目并打包。
现有 256 字节 helper 覆盖 rows0/1。当前 modem tag 的 11 个 IDs 最低为8，
这些 row 未被 patch 覆盖；**尚不能断言该重叠导致当前基带失败**，也不能
继续保证 Android/Recovery 不受共享数据修改影响。

已只修正历史 patch 脚本的说明（实际 helper 为256字节、交接 wrapper 为
`0x4c43e0fc`、共享表风险），没有改变 patch 字节、生成新 LK 或刷写设备。
后续交接方案必须处理安全的执行区和原厂线程握手，不能继续扩大此 code cave。

## 5. 验证与后续

- 最终 AP-only 模块在 #303 独立 kbuild 副本中 ARM64 `W=1` 编译通过；
  SHA256 `7da5d68f2cdafe896fd71dd4ced64f109e3bc98519c0a57c91d039d66e0ba91d`。
- 内存脚本15项、日志解析7项主机测试通过；前者含旧候选385项实际 C
  helper 场景和9项现用 serial 检查。旧候选通过模型测试不代表 Linux ABI 可用。
- BROM9项、资源层3项/127项 C 场景回归通过；既有平台与 bootinfo/LK
  检查结果见同目录各 regression log。
- 最终仍为 `7.3.0-pm123-20261204-00055-g3eb8974ab7f6-dirty`，boot ID
  `4d4eea5d-b026-405d-ba83-7df0da5a8083`；systemd running、零失败服务、
  八核在线、taint4096、诊断模块已卸载；末次 UDC 为 configured，未操作角色。
  BROM 的既有一次性 marker 不变；两个既有 boot 镜像的 SHA256 也不变。

下一项转为**本地设计 LK 阶段的可信只读快照与首次 ROM owner 交接**，
而非从 Linux 试发另一种 MPU/释放命令。当前限制下不刷 LK；在可安全临时
验证的方案、可信 MPU/remap 和完整资源所有权到位前，不释放 MD reset，
不关闭继承电源，不进入 CCIF/HS1/HS2，更不操作 SIM/NV 或蜂窝业务。
