# 正式动态源基带：300秒标准睡眠窗口与剩余目标审计

> 本页是旧bundleeb7/插件99a/MM2896/PM7的历史检查点。随后恢复预算插件已正式部署，
> 新bundle33c8/插件8a28/MM30291通过独立LTE/NR及一次标准logind睡眠，当前PM8/noirq7、modem1。
> 当前只读入口、证据及剩余目标见[恢复预算部署与新插件睡眠](pecm30-recovery-budget-live-20261210.md)。
> 下文“候选未部署”仅描述当时状态，不再适用于当前设备；原证据及哈希保留。

## 新增实测结论

同目标 serial `PECM30TEST000001`、boot `86fddef6-2174-497c-8e7f-bdc8b8f74797`、
#303、bundle `eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8`。
在已验收的PM6上只接续一次新的RTC+300窗口，没有重复四debug或30/120秒窗口。

- 标准logind Suspend及MM inhibitor、systemd user.slice freeze/suspend/return/thaw通过。
- 提交前RTC剩余297秒，**实际暂停295.066498478秒**，RTC子IRQ **2→3**、alarm消费、wake IRQ133。
- 这次是RTC完整窗口，不是旧5521实例的MD提前唤醒，也不是core debug的约5秒时钟差。
- 从被动trace开始，到实际睡眠返回并恢复trace，独立物理 **RX包/字节、TX字节、CCIF IRQ、MD异常增量均0**。
  因而没有CMUX帧可解码；空trace与真实计数一致，不猜测报文、不将空日志当异常，也不声称抓到SA/NSA证据。
- 后续原生MM正常重探测，modem6→7、网络DLCI3 EREG5实际读回、NR/home/attached及recent正信号恢复。
- 没有重启MM/MUX、重置MD/SCP、重启手机、切USB角色或刷写；原生PID/starttime、模块inode、原始启动记录未变。

当前累计 **driver PM7/noirq6、kernel success7/fail0 = 四次debug＋三次真实睡眠**。
三次实际暂停分别20.979449693、115.288918544、295.066498478秒，不称为七次完整深睡。

最终检查点：generation1/released0、stage6/ref2/12CCF/3rails/ready/fault0，source1，
源 **15142/15142**、users0/pendingN/error0/awakeN；MM2896/start4297、MUX2867/start4212、
NRestarts0/0，modem7，自动NR/home/attached/recent正信号、bearer空/WLAN唯一路由。
主unit及cleanup timer inactive，PM_test none、RTC空、trace/debug0、四sleep target仍masked，
八核、USB configured/device、WLAN正常。没有仍待执行的睡眠或复位动作。

## 当前唯一只读入口

```sh
sudo -n python /var/lib/pecm30-source-coldboot-20261210/logind-long-observe-v1/pecm30-cold-long-state.py \
  --execute --expect-boot-id 86fddef6-2174-497c-8e7f-bdc8b8f74797
```

SHA256 `5c637d5c17b733111e55de1728a047202ce66855efc383a59deae0ace02ffde9`。
`hardware()`返回core/device/pm/reader。先保留并重验原PM6的94份文件，再验证新增23份文件、
实际PM6前驱、单次标准logind/RTC/原生恢复和静默传输，最后严格比对当前PM7/noirq6/modem7。
源计数允许自然增长，不接受减少、未知硬件/进程/PM变化。

新增seal SHA256：`897d3739d753ec1132b1476da1491effbcb7f13321be5aacebf720eb930c6c6e`。
旧PM0和PM6当前状态reader不放宽；只可作为各自历史证明，不能用于新的PM7快照。
新300秒controller已经消费，禁止再次execute。它由冻结的实际c91a3d控制器严格派生，
只改变本次窗口、证据/cleanup命名、PM6前驱和有所有权的被动trace；没有换电源算法。

## 按原始目标审计

| 原始项目 | 已证明 | 仍未证明或未完成 |
| --- | --- | --- |
| LTE驻网 | 本机Linux真实LTE/home/attached/正信号、LTE-only→自动NR及新正式冷启动回归 | 不扩写为LTE数据/移动性业务通过；本轮不启蜂窝数据 |
| CCISM零长度 | 本机原厂未协商路径正确关闭，runtime feature14 NOT_SUPPORT/data_len0；有效新SCP日志无length(0)/ret(-258) | 可选后端未实现，旧强制共享环物理可见性根因未全证；不认定它阻塞LTE，不为测试强开非本机原厂路径 |
| 启动与异常恢复 | 正式自动BROM/HS2/AT/MUX/MM/驻网、MM进程恢复有各自实机证明 | 自然失网、完整MD异常/WDT、data-owner协调及恢复预算生命周期仍未闭环 |
| 在线基带睡眠/功耗 | 当前正式source1身份下标准logind四debug、三段RTC真实睡眠/驻网恢复，300秒窗口没有MD控制面提前唤醒 | 最低SoC态、实际待机耗电、多小时稳定性未证明；12CCF/3rails和clk_ignore_unused仍在 |
| 网络体验 | recent正信号、自动选网、LTE/NR受控往返 | 弱覆盖、跨小区、SA/NSA完整场景未验收；当前“5gnr”本身不能区分完整场景 |

**完整goal继续active，不能仅凭LTE和睡眠通过宣布全部完成。** 无人值守限制仍排除短信、
通话、蜂窝联网/PDP/APN测试；不通过耗流量、盲复位、清空故障或重做已通过窗口换取进度。
USB连接且电池Full时的支路电流不能充当实际整机待机功耗，仍需要可解释的测量条件。

### 新核对的恢复预算缺口

当前99a15693插件对应封存源码
`artifacts/pecm30-md-recovery-20261210/ereg-lease-v12-source/mm-radio-pecm30.c` 中，
`Pecm30RadioRecovery recovery` 是每个Pecm30Radio成员（第20行），setup用g_new0重建（第74行），
due/step操作此成员（第554/576行）。因此“三次预算”实际上是**每个radio对象**，不是此前文档
所写的每MM进程。标准logind已实证会重建modem对象；预算非零后的跨对象保持仍存在源码缺口。

本轮没有触发真实失网恢复，不能从对象0→7推断发生过超预算操作，也没有部署未经验证的新插件。

### 恢复预算已本地修正，尚未部署

`scripts/build-pecm30-recovery-budget.py` 基于实际99a插件封存源码生成独立候选，原源码不改写。
仅mm-radio-pecm30.c改变：以MM进程内共享状态保持三次预算和下一次允许时间；对象重建不会
重新获得三次额度，也不能把360/720秒退避缩成新对象的180秒。每个对象自身的失网观察、
异步owner检查、COPS自动选网意图、RF状态、bearer/DPMAIF/ccmni0/异常门禁及原AT命令均保留。
没有新增AT命令、服务、后台轮询、数据放行或硬件复位；不宣称跨MM进程重启的全boot持久预算。

三个实际C/GLib异步场景已通过ASan/UBSan：五个连续新对象合计只能恢复三次；对象重建后仍需
等待原退避到期；主动注销意图、已有数据owner、RF关闭和缺少异常状态时不消耗共享预算。
AArch64交叉编译Wall/Wextra/Werror通过，动态导出符号集合与原插件一致。

候选位于 `out/pecm30-recovery-budget-20261210/candidate-v1/`：

- 新radio源码SHA256 `bfe5cb146e58530ad23e81d0aadbc777775f2b3aaa0435ee31ed0f7bed0b1c6c`。
- 新插件SHA256 `8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100`。
- 私有候选归档 `recovery-budget-candidate-v1.tar.gz` SHA256
  `9f20a0996078a133a9d0257e8c4522216d0eca257aee213caf5801aebd680912`。

实机独立读回仍为原99a插件、MM2896/MUX2867/NRestarts0，**候选未部署，PM7身份未变**。
下一步是有回退的插件部署与真实跨对象验证，再推进有依据的失网/异常恢复；不再次主动注销来
冒充自然覆盖丢失，不以本地C测试代替真实掉网恢复成功。

## 持久证据

原始包含设备/SIM/网络标识，均私有600；长期存放工作区及/var/lib，不放/tmp、不发布原始日志。

| `artifacts/pecm30-md-recovery-20261210/` | SHA256 |
| --- | --- |
| `device-cold-logind-long-v1.tar.gz` | `ee3f81a249dd840497951752c8aa49423e678c7fc5cb19104816183245fe3765` |
| `device-cold-long-PM7-checkpoint-v1.tar.gz` | `a7ee3d8d4a81a198eed01fbca0ba4789a2e62578f99b6dfbaa138dd6c8a456de` |
| `full-regression-cold-long-v2.log` | `4f9e48b54a67ef5aee7c1ba581f7a91284af7e2be8441d1fec4c0f8aaf03c5ea` |

实际控制器 `logind-long-tools-v1/pecm30-cold-logind-long.py` SHA256
`892bd31a1e6363ff357b9881838795a9f0fa078747b5a50d8cc599ec8695533b`。
checkpoint为 `/var/lib/pecm30-source-coldboot-20261210/checkpoint-logind-PM7-v1/{health,units,policy}.json`。

**113套件/698项回归通过，失败0**，含本次9项派生控制器、trace所有权和实际300秒档案回放，
以及原有实际C/ASan/UBSan检查。py_compile、linux diff --check通过。

随后加入恢复预算候选两项Python专项（含上述三个实际C场景），**最终114套件/700项通过、失败0**，
记录为 `full-regression-recovery-budget-v1.log`，SHA256
`d9d7c7d044446b1bc7c444fe891121e32592cf980ca1cc7e9a50a55bf0078fe7`。
这是本地候选回归，不是新插件实机验收。
