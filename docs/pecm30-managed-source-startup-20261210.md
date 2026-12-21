# 动态源管理正式启动包：已部署、当前就绪入口通过，尚未新冷启动

后续已真实新冷启动：首轮98ca在生成shell字面`+`参数处失败，修复后新86fd/eb7d42正式
自动启动、LTE/NR及新stock日志验证通过。当前PM0，不沿用旧实例PM22。见
[最新新冷启动与LTE](pecm30-managed-coldboot-lte-20261210.md)。本页以下保留部署阶段历史。

## 实际结果

目标仍为 serial `PECM30TEST000001`，boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a` / #303。
原第五世代动态源时钟、LTE/NR 与 RTC 短睡已经有[独立验收](pecm30-managed-source-and-pm-20261210.md)。
本轮解决的是**正式开机入口仍与动态源管理冲突**，没有再次复位基带或睡眠：

1. 原正式 runtime 加载 MD 时不传 `md_src_lock_en=1`；原 stage 校验还强制要求 source
   请求/归还计数均0、`md_src_lock_en=0`。因此不能直接把上一轮受控 managed profile
   当作正式开机支持，也不能只添加加载参数而不修验收。
2. 新包保持原 V12 的所有内核模块、SCP 固件、MM 插件、n_gsm、已安装服务/配置逐字节不变；
   只改 runtime、stage、radio verifier、pins，新增只读 `pecm30-source-policy.py`。
3. 新 runtime 显式传 source1。启动健康校验允许合法 in-flight 和非原子计数变化，但仍检查
   实际 MD/owner 世代、ref2/12CCF/3rails、正的已完成源流量与全部故障字段。没有清零历史。
4. 正式注册就绪校验另要求稳定源空闲，独立读物理 SPM source REQ 位；在前后快照变化时
   只重新观察，不重发 SMC 或清请求。稳定空闲但 REQ 仍置位会拒绝，实际硬件故障也拒绝。
5. 完整新包先在设备上只读验证；实际source9349/9349、SPM0x40。之后由一次原子目录交换
   发布到 `/var/lib/pecm30-radio-startup`，保留完整旧包和原启动记录，未停 MM/MUX、未装卸模块。
6. 实际安装 unit 退出0，独立回退 timer 已停止。新正式 `--check-assets` 通过；新正式
   `--verify-registration` 再检查当前 boot 的实际 NR/home/attached/正信号、bearer空，
   源9779/9779、source1与物理REQ归还均通过。原 `registered.json` 没有覆盖，新观察单独落盘。

**没有重启整机，也没有证明新包的 BROM→HS1/HS2→自动驻网冷启动。** 正式就绪函数沿用
`automatic-boot-registered-no-data` 结果字符串，但本轮调用是同一旧 boot 的重新观察，
不能因为这个字符串把它记为新冷启动成功。旧 `modem.json` 是就绪缓存，完整旧包中保留了
交换前版本；原 kernel/BROM/registered 三项历史 hash 均未变。

## 当前权威状态

| 项目 | 当前证据 |
| --- | --- |
| 安装bundle | **72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331** |
| 原软件 | 6dc1edc8…完整保存在事务 `previous-bundle`，并非当前安装包 |
| 硬件实例 | 原owner/MD/SCP/n_gsm等六个模块inode、原MM/MUX PID及starttime不变 |
| owner/source | generation5/released4、stage6/ref2/12CCF/3rails/fault0，source1；检查点9842/9842、pendingN/users0/error0/awakeN、SPM0x40 |
| 原生服务 | MM185272/start3940298，MUX185225/start3940207，NRestarts均0，modem0 |
| PM历史 | driver5/noirq4、kernel22/0，完全不变；本轮没有新debug或真实睡眠 |
| 网络/保护 | 自动全RAT、NR/home/attached/有效信号、无bearer、WLAN唯一路由、八核/USB configured、RTC空/PM_test none、trace0及自动sleep masked |
| 事务收尾 | 安装/正式ready检查unit inactive/MainPID0/exit0，回退timer inactive；没有触发实机回退 |

安装前后比较不仅看 PID：还固定实际 process starttime、六个 live module inode、资源/源状态、
PM计数、kernel统计及原启动记录。只有源计数可自然递增，信号/实际LTE或NR显示可自然变化；
不放宽故障、资源归属、模式或原生实例变化。

当前严格只读入口：

```sh
sudo -n python /var/lib/pecm30-source-startup-20261210/staging-v3/pecm30-source-startup-transaction.py \
  --observe --expect-boot-id 5521dcea-a22d-451d-85cf-b0f0ea8f848a
```

实际执行脚本 SHA256 `a151249a128e2c955c7240419dd66551cc86b68a0461ad650839cff8ed047117`。
这个入口验证新包的完整SHA清单、当前已接受事务、当前source/PM/进程/模块实例连续性；
返回 `new_software_cold_boot_verified=false`，不修改硬件或再安装。`--execute` 已消费，禁止重放。

旧 `managed-PM-observe-v1/pecm30-managed-generation5-pm-state.py` 的 PM5/kernel22 证据仍有效，
但它绑定旧6dc1edc8安装包，**不能再直接作为当前安装包入口**。不要替换它的 hash、伪造原
bundle 或清零 PM 计数来复用。新入口从真实安装事务绑定到旧硬件世代，未把资源重建当连续。

## 构建与保护

```sh
python3 scripts/build-pecm30-source-startup.py --output out/NEW-DIRECTORY
python3 scripts/test-pecm30-source-startup.py
python3 scripts/test-pecm30-source-startup-transaction.py
```

构建必须使用新目录。基线严格固定旧完整 V12 包，显式新增源策略元数据
`md_source_clock_policy=ccif-publication-managed-v1`；不采用默认打包器中的旧插件，也不修改
过去已经封存的候选。维护代码在 scripts 下，输出包在 out 下，设备资料在 /var/lib 下。

部署需要正确目标/boot、原managed PM5/kernel22前驱、完整root保护/manifest/vermagic、
原生进程和模块归属、独占PM锁、WLAN路由/数据保护及磁盘余量。原始包复制和新包验证完成后
才进行原子 `renameat2(RENAME_EXCHANGE)`；不会先拆正在工作的 modem。

独立timer只处理**可证明连续性的文件部署回退**：识别确切旧/新包、原模块/进程/PM均未变
时才换回旧目录，遇到未知实例或未知包则拒绝。它不复位手机/基带，也不是任意MD故障恢复。
软件回退已在离线实际rename-exchange及失败注入中验证；本轮实机发布成功，没有声称触发过实机回退。

## 证据和剩余目标

私有包 `artifacts/pecm30-md-recovery-20261210/device-source-startup-installed-v1.tar.gz`，模式600，SHA256：

`eeaf817cd08fad2663a01daa9d4ea4e34afb683f61604652bb12ad8aa66abd67`

含实际安装包、完整旧包、部署前后数据、终态结果/回退观察、正式就绪新观察及
`checkpoint-v1/{health,units,policy}.json`；含私有设备/SIM/网络信息，不公开原始日志。

新增测试覆盖实际完整资产清单、启动/在线门禁、忙碌和物理REQ边界、各类真实错误拒绝、
新旧世代、实际目录交换/失败回退、真实归档回放和“就绪重查不等于新冷启动”。**109套件/
649项Python回归全部通过、失败0**，含实际C/ASan/UBSan检查。全量日志
`full-regression-source-startup-v2.log`，SHA256
`e0940a99956854a7a2b69463e2d8510f18a940a42f2709aaa5af64604832b036`；
py_compile和git -C linux diff --check通过。

完整goal仍active。接下来：

1. 以新安装包安排一次有序关停后的新冷启动，再验收真实BROM/HS1/HS2/MM/LTE；不能仅凭
   已部署和同boot ready重查宣布开机链闭环。需要先停止并归还原生EREG、drain、MD off/
   完整保护/隔离、双SCP reset等既有顺序，不使用运行中基带的裸复位或重放旧once。
2. 用新安装包身份绑定本世代标准logind/桌面及长窗口睡眠；最低SoC态、12CCF/3rails
   保留策略与实际耗电仍未证明。本轮没有挪用旧PM统计作为新睡眠。
3. 完整异常/自然失网与data-owner恢复、弱覆盖/跨小区、SA/NSA仍缺验收。stock未协商
   CCISM路径保持原厂关闭，可选SCP↔MD后端未实现，旧强制共享环物理根因仍未完全证明。

本轮没有短信、呼叫、蜂窝IP、NV/分区写入、USB角色切换、固件指令或AP IMU归属改变。
