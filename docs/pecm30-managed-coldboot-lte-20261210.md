# 正式动态源管理新冷启动、LTE/NR 与 stock CCISM 验收

后续在同86fd新boot上通过标准logind四级debug及两段RTC真实deep，当前PM6/noirq5、
modem6；本页PM0入口现按设计拒绝当前状态。最新入口和证据见
[新冷启动后的标准睡眠验收](pecm30-cold-logind-pm-20261210.md)。以下保留冷启动时的验收事实。

## 冷启动验收时的结论

目标仍为 serial `PECM30TEST000001`、原 #303 内核、原 MD/owner/SCP/MM 二进制。
现已通过**新 Linux boot 的正式自动 BROM→HS2→AT→MUX→MM→驻网**，并在该新 boot
重新通过标准 MM LTE-only→自动 NR。新 boot：

`86fddef6-2174-497c-8e7f-bdc8b8f74797`

当前安装 manifest：

`eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8`

这里“冷启动”指先完整 MD 关电/保护/隔离、SCP 双核 reset、资源引用归零，再经一次受控
WDT 到 fastboot、临时启动新 Linux；**不是拔电池或整机断电重上电验证**。两轮分别使用
有明确软件差异的独立 campaign；没有重放不确定的复位、反复启动同一失败硬件流程或刷分区。

## 首轮失败与实际修正

首轮从原 `5521dcea…` / generation5 / PM5/kernel22 开始，原生 MM 真正归还 EREG0，
停 MM/MUX、drain 接收者/传输、detach MD、MD off/完整保护/隔离、SCP 双核 reset、
同 owner release5 的顺序全部通过。实际 ref/CCF/rails 归零、源请求归还后，RTC/WDT 标记
确认，再只提交一次复位。主机重新 getvar 确认 serial，临时 boot 原验证镜像成功。

新 `98ca5fc6-a2ef-49a0-aa3f-12762c77bfba` 的真实 BROM、HS2、generation1/source1 都通过，
源5272/5272、fault0。但是我在生成的 shell 续行中错误带入了一个字面量 **`+`**：

```text
pecm30-source-policy.py: error: unrecognized arguments: +
```

它在普通启动 AT/MUX/MM 之前退出，所以这轮明确为**冷启动验收失败**，不能用 HS2 或源
计数冒充驻网成功。原失败、日志、kernel.json 与主机 rejected 记录均保留，未改绿。
此前 `sh -n` 只验证语法，没有检查真正传入的 argv；这是本轮补齐的测试缺口。

修正将命令改为单行，不改变任何模块、固件、MM 或电源算法。新测试实际执行生成的这条
shell 命令，以无硬件 stub 捕获 argv，要求恰好四项且无 `+`；目标机上也执行同一只读
命令确认新解析已通过。新包相对72a421f7仅改变 runtime 脚本及 assets/pins.json。

修正期间未重放原 kernel startup、未在已有 owner 上再初始化 MD。先压住失败服务的
外部依赖激活请求；由于这些服务在 `/etc/systemd/system`，普通 `/run/systemd/system`
mask 优先级不足，实测仍 loaded，故另在 `/run/systemd/system.control` 放置有归属记录的
临时 mask，实际四服务 masked/MainPID0 后才继续。没有改永久服务内容，也没 reset-failed。

只在严格证明“本轮从未启动普通 AT、n_gsm、MM、EREG lease 或数据 owner”的前提下，
用独立 generation1 关停契约完成 MD off/双SCP reset/release1。源5272/5272历史保留，
ref/CCF/rails实际归零，之后才进行第二轮独立一次复位/临时启动，不伪装成原第五世代。

第二轮开始前 USB 一度在 descriptor 阶段反复 -71/-110，host serial 预检拒绝，**尚未发起
该轮复位**。仅执行一次现有 device/sink gadget 的解绑/重绑；前后 role/data_role/power_role
相同，没有写角色或控制OTG升压。USB恢复并重新确认serial后，第二轮才真正执行。该动作
仅证明此次恢复，不将其写为 USB 物理/EP0根因已定位。

## 修正后新 boot 实测

第二轮采用原 SHA `fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37`
的 `out/pecm30-radio-startup-20261210/boot-rootfs-radio-auto.img`，只临时 boot，未 flash。
每轮只有一个活跃主机等待器；按序列号而非VID/PID选择目标，无其他ADB设备自动复位逻辑。

| 项目 | 新 boot 实际结果 |
| --- | --- |
| 正式自动启动 | BROM snapshot_valid/brom_ready、真实HS2、普通AT/ATI/CGMR、SCP ownership/logger/sensor事件均通过 |
| 正式自动就绪 | start/ready均active/exited、MainPID0/exit0；不是同boot补写就绪记录 |
| owner | 新实例generation1/released0、stage6/ref2、12CCF/3rails、ready/pinned、fault0 |
| 动态源 | `md_src_lock_en=1`；自动驻网见证7035/7035，源请求来自实际CCIF，不是探针 |
| 原生进程 | MM2896/start4297，MUX2867/start4212，真实NRestarts均0，modem0 |
| LTE/NR | 本新boot标准MM LTE-only/home/attached/recent正信号通过，恢复全RAT自动选择后NR同样通过 |
| LTE期间源进展 | 7629/7629→8193/8193，原module inode/进程/启动记录/PM不变；TX+2415/RX+3447字节为控制面，不是蜂窝IP |
| stock CCISM | 实读AP runtime848字节，feature14 NOT_SUPPORT(mask1)/data_len0，无不支持项携带payload |
| 新SCP日志 | 有效ring payload6468字节，length(0)/ret(-258)匹配为空，未推进消费游标 |
| 未协商事务 | SHM_INIT_sent=false、MD_STATE_sent=false、ring_initialized=false，没有新增SCP probe |
| 当前PM | **driver0/noirq0、kernel0/0**，来自新boot实际初始化，不是清零旧22，也不是本boot睡眠通过 |

LTE测试后的最终检查点为源8415/8415、users0/pendingN/error0/awakeN、SPM source0x40。
NR/home/attached/有效信号、无bearer、WLAN唯一路由；八核、USB configured、role=device，
RTC空、PM_test none、trace/debug0、四自动sleep目标仍masked。LTE主unit及独立模式恢复
timer均已终止；没有待执行复位、模式或睡眠窗口。

stock成功是按本机原厂不误启未协商路径，不是可选 SCP↔MD 共享环后端已经实现，旧强制
共享环写入不可见的物理根因也未因此完全证明。原错误不能被自动归因为 LTE 失败原因。

## 冷启动验收时的只读入口（仅限PM0）

```sh
sudo -n python /var/lib/pecm30-source-coldboot-20261210/observe-v1/pecm30-source-cold-state.py \
  --execute --expect-boot-id 86fddef6-2174-497c-8e7f-bdc8b8f74797
```

SHA256 `58880a975d1980c66ebfb5b9e69b6cff9084bea9ed4ae3ec66d04f04afe1b185`。
它严格绑定实际 cold receipt、当前 manifest、三份新启动记录 hash、六模块 inode、MM/MUX
PID与starttime、源请求与物理REQ归还、全新PM0及数据保护。源计数允许自然递增，但任何
资源/原生实例/故障或新PM活动都不被静默接受。

`hardware()` 返回 `(metadata_io, device, pm, reader)`：第一个只提供 `save/digest`，不是
历史 recovery core；不得调用不存在的旧 `validate_owner` 或借旧online2门禁判断新实例。
`device` 提供实际read/command和本boot共享PM锁，`pm`是绑定本新boot/新manifest的原通用PM库。

旧5521dcea、98ca5fc6的once、source observers、PM5/kernel22 reader与72a421文件事务
均不是当前入口。旧文件和失败证据不覆盖，不能通过改hash、PID、计数或清失败来重放。
新LTE控制器 `LTE-tools-v1/pecm30-fallback-lte-once.py` 也已消费，禁止再execute同一窗口。

## 私有证据与测试

全部归档模式600，包含设备/SIM/网络标识，不公开原始日志；长期资料在工作区和/var/lib，
未放到/tmp。

| `artifacts/pecm30-md-recovery-20261210/` | SHA256 |
| --- | --- |
| `device-source-coldboot-failed-v1.tar.gz` | `f38d85f66b6efabdea03a6f56536342e0f81b1fce8876fc599570632beb5b24d` |
| `device-source-coldboot-verified-v2.tar.gz` | `6e48250c8e88103edcc9ccf3ce1db8c2f53f7c1c1f9bdc654f00b209cf2d93df` |
| `device-source-coldboot-checkpoint-v2.tar.gz` | `e99aec5ca87d0652ec6caba0a0564c10c6c51e2a055764ee51b09f4aacebeb8c` |

两个 `source-coldboot-host-v1/v2` 目录保留各自launch、真实fastboot身份、临时boot结果及
失败/成功新boot观察；设备档案保留两次真实cold release、RTC/WDT前记录、首轮失败、新argv
修正、实际同角色USB恢复、正式新启动、LTE/NR、原始runtime/logger和最终checkpoint。

新增测试包括每个关停步骤失败停止、host nonce/boot/image/monotonic绑定、实际commit寄存器
保护、序列号唯一性、启动观察超时不重发、全新boot/PM判别、shell真实argv、原失败回放、
generation1归还，以及真实修正后cold/LTE/CCISM档案回放；全量日志
`full-regression-source-coldboot-v3.log`，实际111套件/670项通过、失败0，SHA256
`7adccff400e269a494f7d799ad8b1d46fd1ba6545cd5ecdcbe94821992d0de69`。
py_compile和git -C linux diff --check通过。

## 冷启动验收时的剩余目标

已新增证明：正式 source1 新冷启动、最新boot LTE/NR、未协商stock路径及新日志无零长度
错误。原5521dcea的RTC实睡13.31秒属于旧实例；**本冷启动验收时86fd新实例尚未做睡眠**。
后续同实例的标准logind与两段RTC睡眠已完成，当前PM6入口以页首接续文档为准。

下一步优先在此新软件/实例身份下做标准logind与长睡/功耗；12CCF/3rails保留、最低SoC态和
实际待机电流仍待证明。完整MD异常/WDT/自然失网、带data-owner恢复、弱覆盖/跨小区、SA/NSA
仍未验收；不要把本次受控启动失败后的关停重启恢复等同于所有故障自动恢复。

本轮没有通话、短信、蜂窝IP测试，没有刷分区/NV、写USB角色/OTG升压、修改固件指令或
AP IMU归属。完整goal保持active，不能仅凭cold/LTE通过宣布全目标完成。
