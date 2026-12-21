# 真实传输动态源时钟、LTE/NR 与在线基带短睡验收

后续已将动态源策略接入正式启动文件并原子部署，安装bundle现72a421f7…；同第五世代、
PM5/noirq4/kernel22不变，未新冷启动。旧6dc1edc8身份绑定的只读入口不能再作为当前入口。
见[正式启动部署与当前入口](pecm30-managed-source-startup-20261210.md)。以下为已封存的实机验收事实。

## 本轮结论

同一目标 serial `PECM30TEST000001`、boot `5521dcea-a22d-451d-85cf-b0f0ea8f848a`、
#303、原 V12 bundle、原 owner/MD/SCP 二进制。没有重启整机、重载 owner、刷分区、写 NV、
切 USB 角色、改固件指令或 AP IMU 归属；没有短信、呼叫、PDP 或蜂窝 IP 测试。

1. 先在第四世代 source-disabled 回退基线上，通过标准 MM 接口重新验证 LTE-only，
   实际 registered/home/attached、recent 正信号；再恢复全 RAT 自动选择，实际回到 NR。
   同一 owner、MM172382/MUX172323、PM0/kernel17 均未改变。不是沿用旧世代的 LTE 结果。
2. 修复启动期“必须在5秒内取得完全相同且源空闲快照”的软件误判。启动健康门禁允许
   合法 in-flight 传输；最终在线与冷态释放仍严格检查资源、故障、源请求归还及硬件状态。
   post-runtime 门禁也按启动健康处理，避免在普通 AT 收发后再次错误要求瞬时空闲。
3. 独立封存新 campaign，明确第四世代前驱、第五世代 managed 和必要的第六世代 fallback。
   新目录、callback、timer、marker 与 pins，不重放或覆盖第三世代失败的实际控制器。
4. 实机按原生 EREG0 归还、停止 MM/MUX、drain 接收者、detach MD、MD off/完整保护/隔离、
   双 SCP reset、unmap、同 owner release4 的顺序执行。实际 ref/CCF/rails 全部归零后，
   才启动第五世代 `md_src_lock_en=1`。真实 HS2、普通启动 AT、原生 MUX/MM 和驻网通过。
   managed 在线验收时完成 **7043 对实际 CCIF 源请求/归还**、故障0；未进入 fallback6。
5. 第五世代动态源管理下，再次通过标准 MM LTE-only→自动 NR 往返，约50.5秒。
   LTE/home/attached/recent 正信号与恢复 NR 均有独立快照；源请求7845/7845→8370/8370，
   原 owner、原生进程、启动记录及 kernel17/driver PM0 不变。没有开启 IP 发送门。
6. 在同一第五世代下，devices/platform/processors/core 四级 `pm_test` 分别通过；
   随后只进行一次 RTC+15秒真实 deep，实际暂停 **13.312105539秒**、RTC子IRQ **7→8**、
   alarm 消费。恢复后有新的自然 MM TX+56/RX+116字节，并再次确认驻网和资源健康。

不是“探针 get/put 成功所以推定传输正常”：本次已经走实际 CCIF 启动、MM 控制、LTE/NR
及 PM 恢复链。原第三世代5300对请求成功但用户态门禁失败的证据原样保留，未改写为成功。

## 当前权威检查点

| 项目 | 当前实测 |
| --- | --- |
| 内核/软件 | 同5521dcea/#303、bundle6dc1edc8、plugin99a15693、原owner/MD/SCP |
| 资源 | generation5/released4、stage6/ref2、12路CCF/3路供电引用、ready/pinned、fault0 |
| 动态源 | `md_src_lock_en=1`；检查点on/off **8872/8872**、users0/pendingN/error0/awakeN；后续正常收发会继续增长 |
| 原生服务 | MM **185272**、MUX **185225**、真实NRestarts均0，modem0 |
| 网络 | 自动全RAT、NR/home/attached/有效信号，bearer空、默认路由仅WLAN |
| 本世代PM | attempts/suspend/resume **5**、refused0、noirq **4**；包含4次debug与1次真实短睡 |
| 累计kernel | success **22**、fail0；旧17原样保留，新增5不能说成5次真实睡眠，更不能说22次完整睡眠 |
| 收尾 | 全部本轮unit/timer已终止，PM_test none、RTC空、trace/debug0、四sleep target masked、八核/USB configured/WLAN正常 |

当前只读入口：

```sh
sudo -n python /var/lib/pecm30-creg-state-20261210/managed-PM-observe-v1/pecm30-managed-generation5-pm-state.py \
  --execute --expect-boot-id 5521dcea-a22d-451d-85cf-b0f0ea8f848a
```

SHA256 `23bd56ad7f87843cf79ba9bf11d699c68fc70c47e2b2172b1ddf4ffc88a8d54c`。
绑定21份实际 PM 链记录、原冷释放/managed启动/LTE记录，并用原 PM verifier 逐级重验。
`hardware()` 返回 core/device/pm/reader；当前 reader 严格绑定第五世代、PM5/noirq4/kernel22，
源请求计数允许真实正常增长，不将它们固定在某次快照，也不放宽故障或资源门禁。

旧第四世代 fallback accessor、旧第二世代 source-success/helper，以及本轮 PM0 的
`managed-generation5-state.py` 都不是当前 PM5 检查点入口；不能改宽旧门禁或清零计数
强行复用。返回的历史 core 仍有旧世代 `validate_owner`，后续控制器不能裸用它判断第五世代。

## 已证明与尚未完成

本轮证明：受控同 owner 释放/再启动、实际传输源请求、managed MM/LTE/NR、四级 debug、
一次真实 RTC 短睡，以及恢复后的自然控制面通信。单变量只改变源策略与用户态门禁，未换
内核或 provider 二进制。原单次 get/put 的 BL31 原始返回与 REQ/ACK 语义不被重新解释。

**仍保持完整目标 active：**

- 当前 managed profile 是独立受控启动，不是已经固化进正式开机包并经过新整套冷启动。
  既有自动开机成功属于此前软件配置，不能替代新动态源策略的开机验收。
- 本世代只有短睡；标准 logind/桌面完整路径、长窗口、最低 SoC 态和实际待机耗电需继续。
  owner 仍保留12路CCF/3路供电引用，不由 source 请求归还推断所有供电已最低。
- MM 崩溃恢复与受控门禁失败回退已有各自证据；完整 MD WDT/异常、自然失网、弱覆盖、
  跨小区、SA/NSA 和 data-owner 协调仍未验收，不注入短信/呼叫/蜂窝 IP 业务。
- stock 未协商的 SCP-CCISM 路径此前已按本机原厂关闭，本世代继续保持 feature14
  NOT_SUPPORT、无强制 SHM_INIT/MD_STATE。可选 SCP↔MD 后端仍未实现；旧强制共享环的
  物理不可见原因不因 LTE/PM 成功而被宣称完全定位。
- 当前世代数据面、MM/NM 无冷恢复重连和正式桌面数据放行不在本次无人值守验收内。

下一步优先把已验证的动态源策略纳入正式 opt-in 启动包，保留现有故障退路，再验收新冷启动、
标准 logind 与较长睡眠；随后补异常/自然失网及更多网络场景。不重放旧失败窗口或擅改 USB。

## 持久证据与复现

所有原始包包含设备/SIM/网络标识，保存在私有工作区，模式600；不公开原始日志。

| 归档（`artifacts/pecm30-md-recovery-20261210/`） | SHA256 |
| --- | --- |
| `device-fallback-LTE-v1.tar.gz` | `ef87a71a24b0cbf0a845fa32cbe1db2208c34040a46bd9e8974da53015259096` |
| `device-managed-generation5-v1.tar.gz` | `8ecd78de37a917dabbd55639862cea853a8811262c0b098e7a12081019dd6b4f` |
| `device-managed-LTE-v1.tar.gz` | `0a01ac9e1fdb95f8b3090b2dde4ec2a7e72f20d81700013133e041003af48080` |
| `device-managed-PM-v1.tar.gz` | `1fbb599ed47958824561b285a8aff6d29c1dbe58a909bd3e1cf9e88db3acd3b8` |

最终归档 `device-managed-generation5-checkpoint-v1.tar.gz` 包含上述新campaign、当前只读入口、
`checkpoint-managed-generation5-v1/{health,units,policy}.json`，SHA256
`09a94c05dde203b84cd26c97e3c9f26257b5df437d171b4959569f68548b6458`。检查点source8872/8872来自
后续自然控制面流量，不是补发探针或清零计数。

实际执行 managed 控制器 SHA `4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd`，
实际 LTE 控制器 SHA `edb4f0b4692e0c2d39aabb30837d20a6dcee2a09ff676d53e5d3f291f8c25329`，
实际 PM 控制器 SHA `e7929a1a0b60eb70a8265326211025a6aa8e193f339b2791e008af5996b9a1ab`；
均已消费，只读复核，不覆盖、重放或再执行。

新增专项覆盖真实记录回放、忙碌启动与最终空闲区别、新世代/回退隔离、原生所有权、
LTE源计数增长、PM任一步失败停止、早醒不重试，以及篡改证据拒绝。**107套件/628项Python
回归全部通过、失败0**，其中包含实际C/ASan/UBSan检查；全量结果保存在
`full-regression-generation5-v4.log`；`py_compile` 与 `git -C linux diff --check` 通过。
首轮v1测试继承私有归档用umask077，导致旧权限拒绝fixture的mkdir0755实际变成0700；
失败日志保留，测试子进程恢复其预期umask022后通过，没有修改产品门禁或相关旧测试。
