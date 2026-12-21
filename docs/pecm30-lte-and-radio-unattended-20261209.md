# PECM30 无人值守：LTE 驻网与 MM 射频控制

最新进展：2026-12-10 新 opt-in 镜像已实测真正 systemd 开机自动驻网，并再次
完成 LTE→自动 NR；见[后续验收](pecm30-radio-autostart-20261210.md)。本页以下
保留 12-09 轮的事实和边界；CCISM、掉网恢复及在线基带整机 PM 仍未完成。

## 本轮范围与已取得的结果

2026-12-09，固定 serial `PECM30TEST000001`，boot
`94a5724d-d8ee-4d35-9205-006e998676f0`，保持 #303 和同一 MD/SCP 实例。
没有重启整机、复位基带、切 USB 角色、刷分区或修改 NV。

本轮完成了两层独立验证：

1. 按本机 Android vendor 的选网方式进行一次有回退的 Linux 对照，实际 LTE
   home/attached 通过，随后完整恢复原来的手动 NR 选择与 MM。
2. 新 MM 插件通过标准 D-Bus 模式接口切到 LTE，并恢复全 RAT 自动选择后的
   NR；模式、实际注册技术、信号质量和数据保护均有设备端证据。

没有发送短信、拨号、启用 APN/IMS/PDP 或蜂窝 IP 测试；默认路由始终仅 WLAN。
控制面注册/附着仍可能有运营商信令，不将这些保护写成绝对零计费保证。

完整目标仍包括共享环修复、开机自动启动、掉网恢复、在线基带整机睡眠/功耗和
更多 SA/NSA/切换场景。本轮没有将这些未完成项缩减为已经完成。

## LTE 对照：先解除手动 NR 锁定，保持原厂 NR 选项

初查：`ERAT=11,0,22,0,0`、`E5GOPT=7`、`EREG=0,1`，实际选择为
`COPS: 1,0,"China Mobile",11`，即手动 NR，不是原厂 LTE 对照所用的自动选择。

新控制器先检查同一 boot/serial、原生七个 DLCI 的持有者 PID/starttime、MD
异常 0、bearer/call 空、DPMAIF/ccmni0 不存在、蜂窝 profile 禁止自动连接及
WLAN 唯一默认路由。停止 MM 但不停止原生 MUX，独立被动读取通知口，不抢
`/dev/ccci_at` 或已进入 CMUX 的物理口。

实际写入顺序：

```text
network DLCI3:  AT+EOPS=0
               读回自动 NR/home/attached
radio DLCI59:  AT+ERAT=3,0
               核验配置字段为 3、偏好 0，再等待真实 LTE
```

没有写 E5GOPT=1、ERAT 的其他组合、EFUN/CFUN 关开或手动强制 LTE 运营商。
首次确认批次实际返回：

```text
+COPS: 0,2,"46000",7
+CEREG: 3,1,"99FC","0DF1F73B",7,0,0
+CGATT: 1
+E5GOPT: 7
```

从 ERAT 批次的记录时间到首次完整 LTE 确认约 12.6 秒；不是精确射频时延。
最后恢复 ERAT22/0 和原手动运营商/格式，实际 NR/home/attached 及 MM 恢复。
该 unit 与其 ExecStopPost 回退均正常退出，未重试 BROM/SHM_INIT 或冷恢复。

这证明该完整序列在当前 Linux 基线可用。此前测试还存在不同的 NR 选项和
初始化状态，不能仅凭本次成功就把“手动模式”认定为全部历史 LTE 故障的唯一根因。

控制器为 `scripts/pecm30-lte-reference-once.py`，默认只输出离线计划，实机必须
显式 execute、boot ID 和受保护证据目录。固定命令白名单禁止数据、短信、拨号
和复位；超时/不完整/歧义 AT 回复会保留 uncertain 标记，禁止盲目重放。
新 MM 已持有射频端口后，旧式对照预检必须拒绝，不能再直接打开 3/59 抢响应。

## MM 模式与信号接入

新增 `out/pecm30-modemmanager/mm-radio-pecm30.c/.h` 和独立协议解析头。
MM 自己持有 network DLCI3 和 radio DLCI59，关闭通用端口初始化序列；源中核验
固定 serial 和原生 MUX 标记，退出时关闭自己的端口引用，不拆原生 MUX。

当前只公布已验证的两个组合，不广告未经实测的 NR-only/其他偏好：

- `allowed: 4g; preferred: none` → 原厂 ERAT3/0。
- `allowed: 2g, 3g, 4g, 5g; preferred: none` → 原厂 ERAT22/0。

setter 先查询 E5GOPT=7，再走 EOPS=0 → ERAT → 配置读回。拒绝并发变更、
已有 bearer/DPMAIF 的场景和其他模式，不自动改 NR 选项或复位射频。
模式设置成功仅代表配置读回；实际 LTE/NR 另由 CEREG、MM 注册状态核验。

### 第一版 UI 状态滞后与第二版修正

第一版 setter 已实际写到 ERAT3，但 MM 在整个观察窗口继续显示旧 5gnr，
所以 `mm-radio-modes-94a5724d-*` 明确记录失败并回退，没有将偏好当作实际驻网。
调试日志在回退前读回 `ERAT: 7,0,22,0,0`，说明当时实际技术已为 LTE，MM
却缺少新的注册刷新；通知口也没有可用 CEREG 推送证据。

第二版把注册查询放到原厂 network 口，并增加 30 秒有 pending 门禁的只读
注册刷新；退出回收 timer，异步期间持有对象，不增加 EFUN、PDP 或自动复位。
实际 D-Bus 回归已依次观察到 LTE/home/attached 与恢复全 RAT 后的
5gnr/home/attached，第二版 unit 退出 0。刷新是周期性的，不宣称 UI 无延迟。

普通 CSQ 在 NR 返回 99,99，不能当成零信号。CESQ 实测有 9 字段，后三项
提供 NR 扩展测量；新增有界解析，以 NR `-157+level` / LTE `-141+level` 换算，
并使用官方 MM `MM_RSRP_TO_QUALITY` 归一化显示。拒绝未知/畸形值，不把
255 解释成满格；LTE 时优先 LTE 字段，避免沿用仍残留在响应中的 NR 测量。
MM 的 NR signal-quality 已从 0 恢复到约 84–88、recent=yes；未做声学或 RF
绝对标定，也未验收全部 NSA 双连接测量。

当前插件 SHA256：
`905abd3b984ade177697317f16bd18be9ba6c38877c356aca183ee452fd3f2ed`。
原插件和失败第一版均独立备份，15 文件 SCP 启动包没有覆盖。

## CCISM：与 LTE 基本驻网并非同一验收

LTE 实测之后仅只读采样 AP `0x8e0bd000/0x8000`：32768 字节仍全部为零。
同一 boot 此前正确 awake TCM 已记录 `0xb7068=0x9e0bd000`、
`0xb706c=0x9e0bd008`，固件日志有 write(7 0 18) / length(0)。因此共享环异常
没有因为 LTE 驻网成功就被修好；但它也不是当前基线基本 LTE 驻网的必然阻断。
其他 SCP/MD IPC 或业务影响仍未知，不能由此宣布环无用。

另以已 pin 的只读 ATF reader 取两份相同保留区快照，没有 SMC、read-offset
写入或追随 crash 指针。现存日志未提供可确认的新 CCISM EMI 违规证据，且日志
freshness 未验证，不能据“没看到违规”排除保护/地址/后续清零问题。
没有猜尺寸、预填 ring metadata、直接读安全 EMI 或重发初始化。

## 启动、恢复和睡眠：仍需继续

- 开机自动基带尚未安装/验收；当前仍由显式冻结包入口启动，MM 更新不等于
  自动 boot 服务。须处理启动入口 mask/stop MM 与 systemd 排序，避免自依赖。
- 周期刷新能纠正注册显示，但不等于掉网后的完整自动恢复；尚未注入掉网、
  MD 异常或验证免冷复位恢复，不增加盲目重置循环。
- 当前 `md_service_thread` 仍为轮询 kthread，无 freezer 配对、CCIF 唤醒 IRQ
  或系统 PM 回调。不能把旧的无在线 MD 整机深睡，或本轮 SCP 子系统睡眠，
  当作在线基带休眠证明。下一步先补服务线程冻结/恢复与真正的唤醒/供电归属，
  再做有 RTC 回退、可审计的短时整机睡眠。
- SA/NSA、跨覆盖区切换和待机功耗仍需独立验证；本轮仅验证当前覆盖下的
  LTE 与自动 NR 往返，不发送联网测试流量。

## 文件与证据

证据根：`artifacts/pecm30-radio-unattended-20261209/`；设备为同名 `/var/lib/`。

- `device-live/lte-reference-94a5724d/`：原厂顺序的 LTE 成功和原选择模式恢复。
- `device-live/mm-radio-modes-94a5724d-*/`：第一版 UI 刷新失败及回退，必须保留。
- `device-live/mm-radio-modes-v2-94a5724d-*/`：第二版 MM LTE→自动 NR 往返成功。
- `mm-radio-sources/`、`mm-radio-v2-sources/`：两版独立源码和二进制。
- `final-radio-state-94a5724d.json`：NR、自动全 RAT、signal84、bearer 空、异常0、
  WLAN 唯一默认路由与 ACM configured。
- `ccism-after-lte.bin/.json`、`atf-after-lte.json/.txt`：只读共享区与 ATF 证据。
- `regression-lte-mm-checkpoint.log`：130 项 Python 回归全部通过，内含协议实际 C、
  MM/短信离线生命周期、3094 项 guarded bearer 检查及 SCP 相关实际 C 回归；
  这些测试不发送真实短信/呼叫/蜂窝 IP。
- `out/pecm30-radio-controls-20261209/staging/`：新完整安装包，manifest 校验与
  离线 dry-run 通过。其插件与实机完全同 hash；未执行需要停止原生 MUX 的
  全包安装，不覆盖原安装包。

完整目标仍 active；本轮没有进行在线 MD 的真实整机 suspend。
