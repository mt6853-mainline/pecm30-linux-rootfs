# PECM30：有序开机基带与新启动 LTE 验收

后续当前boot已为738f9bcd…、插件a55fe87f…；限次恢复代码已部署，且新增共享环
通知前/后实测与安全ready复验，见[后续记录](pecm30-radio-recovery-and-ccism-boundary-20261210.md)。
本页保留697boot首次自动启动的原始验收，不作为当前插件/包版本说明。

## 本轮结论

2026-12-10 00:24 +08:00，固定 serial `PECM30TEST000001`，新 boot
`69721769-246d-4ecb-8d2c-bf32c952054c`，#303 内核未变。

- 从真实 fastboot 临时启动 opt-in 镜像后，systemd 自行完成一次 LK/BROM 预检、
  SCP/logger/sensor-event、HS2/AT、n_gsm、原生 MUX、MM 与实际注册。
- `pecm30-radio-start.service` 和 `pecm30-radio-ready.service` 均成功退出 0；
  未通过 SSH 人工补发 BROM/SHM_INIT、手工 insmod 或手工启动 MM/MUX。
- 启动单元在 boot 11.626 s 开始、34.702 s 完成；实际注册验收在 54.460 s
  完成。SHM_INIT→真实 RBREADY 为 **12 ms**，不是拿整个服务耗时冒充握手时延。
- 随后经 MM 标准接口再做一次 LTE-only → 全 RAT 自动 NR，均实际
  registered/home/attached、信号有效，测试 unit 成功。首次 LTE 样本在
  boot 312.246 s，自动 NR 恢复样本在 341.804 s；不把配置读回当作驻网。
- boot 397.64 s 的独立采样仍 NR/home/attached、signal86/recent、MD异常0，
  WLAN SSH/ACM configured、IIO 设备与 iio-sensor-proxy active 均正常。

这证明**带 `pecm30.radio=1` 的新临时镜像**已完成一次真正开机自动驻网。
没有刷 boot 分区；旧镜像不带 opt-in，因此不会自动启动这条链。
尚未验收长时间运行、重复冷开机、通用关机交接或故障恢复，不扩大结论。

没有短信、拨号、APN/IMS/PDP 激活或蜂窝 IP 测试。bearer 空、DPMAIF/ccmni0
不存在、蜂窝 profile autoconnect=no、默认路由仅 WLAN；NV 四分区保持
ro/norecovery。没有切 USB 角色、交接 AP IMU 引脚或改 NV/固件指令。

## 启动链与安全门禁

新增持久 bundle `/var/lib/pecm30-radio-startup/`，独立冻结旧 15 文件包，
仅更新 stage 入口并重算本包 pins；旧包逐文件未改变。bundle 还固定 n_gsm、
现有 MM 插件、原生 MUX 脚本及精确单元/drop-in 清单，验证 SHA、vermagic、
目标身份和每级路径的 root 所有权/不可组写/不可符号链接。

顺序为：NetworkManager 已启动 → radio-start → 原生 MUX → MM → radio-ready。
radio-start 在 boot-service 模式核验自己就是对应单元 MainPID，并核验 MM/MUX
MainPID=0；在 BROM 前后均检查。不再在 Before=MM 的启动入口里同步
mask/stop/start MM，避免取消依赖 job 或等待自己。

每 boot 使用独占证据目录防重放，失败不自动重试 BROM/SHM_INIT。
超时/TERM/HUP 会进入 stage 的子进程组清理与 pending receiver 排空。
radio-ready 是独立的只读注册观察，不能靠 HS2、AT 成功提前宣告驻网。
该观察单元不是常驻掉网恢复器。

安装器先验证整个包与当前 transport/plugin，保存旧单元和 enable 状态；
不停止当前基带、不替换当前插件。旧 `pecm30-autotest.service` 虽 inactive，
原 enable 链仍存在，其脚本可在 pending 时写 SCP TCM 的 deadbeef、清 dmesg；
本轮已 disable 旧 enable 链，并以无 Install、ExecStart=false 的退役单元代替。
原单元保存在 `incoming/backup-94a5724d-.../`，没有运行旧自测。

安装后实机 `systemd-analyze verify` 返回 0，MM/MUX 保持原 PID/active。
旧 boot 上直接执行新入口因缺少 opt-in 立即拒绝，未发送 BROM。
sleep/suspend/hibernate/hybrid-sleep targets 仍 masked，没有尝试在线 MD 深睡。

## 临时镜像与有序交接

构建器新增显式 `--enable-radio`，仅允许 `--safe-rootfs` 且确实释放 MD。
header 与真实 DTB 的 bootargs 必须原先一致，只追加一次 `pecm30.radio=1`。
原内核、ramdisk 字节完全保持；LK export 与完整 11 MiB NC SMEM 保留区不变。

- 镜像：`out/pecm30-radio-startup-20261210/boot-rootfs-radio-auto.img`
- SHA256：`fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`
- 安装包：`out/pecm30-radio-startup-20261210/staging-v2/`
- 设备实际插件仍为已验证 `905abd3b984ade177697317f16bd18be9ba6c38877c356aca183ee452fd3f2ed`。

交接复用已 pin 的原有受控实现，追加当前 boot、15 文件包、自动启动 bundle
和睡眠保护检查，先卸载两个 SCP IRQ 接收者，再有序关停/隔离 MD、复位 SCP、
核验 RTC/WDT fastboot 标记，单次复位。已取回寄存器前后值与结果，不裸复位在线 MD。

主机只对精确 serial 的真实 fastboot 临时 boot 一次。两份主机等待进程曾并发
观察同一次枚举，一份 getvar 因另一份已 boot 而超时；保留原日志，不当作设备
第二次复位。独占 attempt ledger、fastboot 结果与新 boot ID 证明实际只有一次
镜像发送/boot；后续不再并发启动等待器。

## CCISM 与恢复：仍未完成

新启动日志真实取得 8110 字节，仍有 writesize(18)>length(0)、ret(-258)。
AP `0x8e0bd000/0x8000` 的只读快照仍全部为零；本轮没有强制 awake、重发 IPC
或预填 ring。LTE 再次成功并不等于共享环已好，也不能把它认定为 LTE 的必然阻断。

正确固定 SCP ELF 的 IDA 只读分析另外保存了 create 长度表和调用原始字节：
`0x70ac8` / `0x70a98` 首项分别为 16384 / 1024，create 调用点为 `0x170b6`。
静态表非零不证明运行时取参或共享写入成功；下一次需要在 SHM ACK 与
CCISM_DONE 之间取只读快照，区分初始化未生效与后续清零，不能猜尺寸写现场。
日志中的 7 仍不解释为 queue7。

恢复侧已确认当前 MM 未覆盖 register_in_network：通用实现可能选 primary
口发 COPS=0，而本机 Android 自动选网入口用 network DLCI3 的 EOPS=0。
本轮编译了专用 3GPP 注册入口候选：仅自动选网、专用口、取消传递、并发门禁、
无 data owner、无 reset/CFUN/ERAT 写入。候选 SHA256 为
`7a7d12e87b8620d48d46c69bedb15ac0a734be3b811cdee3ad4c5e1a197fa363`。
**只在本地构建/离线检查，未部署，尚没有掉网注入或恢复实测**；当前在线插件、
已验收启动 bundle 均未替换。不将入口候选当作完整、限次自动恢复策略。

在线 MD 整机 PM 仍缺线程 freezer、CCIF 唤醒 IRQ 和供电/时钟握手；SA/NSA、
弱覆盖与跨覆盖切换、待机耗电仍待独立验收。完整目标保持 active。

## 可核验文件

证据根为 `artifacts/pecm30-radio-startup-20261210/`，设备为同名 `/var/lib/`。

- `tests-before-deploy.log`：启动入口38、boot wrapper12、包3、safe image13，合计66项通过。
- `lk-emulation.log`：真实 stage 的4项 Unicorn 验证通过。
- `recovery-candidate-build-and-test.log`：交叉编译 Wall/Wextra/Werror 通过，MM离线5项通过；非实机恢复证明。
- `device-evidence.tar` / `device-live/var/lib/`：新 boot 两层启动结果、真实 LTE/NR 样本、服务日志、只读 NV 与 CCISM、原 boot 有序交接结果及安装备份。
- `package-v2.tar` / 安装包 SHA256SUMS：实机实际部署内容；`sources/` 为对应启动源码。
- `recovery-candidate/`：未部署候选源码/二进制，不能与 live 905abd3b 混用。
- `temporary-boot-attempt.json` / `temporary-boot-result.json`：独占 boot 记录，未刷分区。

复验自动启动需先确认新 bundle/plugin 一致，再使用受控交接和精确 serial；
不得直接重放带旧 boot ID 的 handoff 或 LTE 验证脚本。
