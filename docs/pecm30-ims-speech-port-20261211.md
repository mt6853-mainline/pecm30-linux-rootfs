# PECM30 IMS speech 独立音频端口候选（2026-12-11）

## 状态与边界

> 续作：52 KiB共享内存、显式初始化及启动期参数复制接口已完成原厂对照和完整模块构建，
> 仍默认关闭、未部署；正常call/ACK收尾及完整IMS仍未完成。
> 详见[共享内存与启动期接口](pecm30-ims-speech-init-20261211.md)。以下保留端口阶段记录。

**已本地实现可选的q0/RX4/TX5音频端口、异步发送与生命周期保护，完成实际代码测试及#303完整模块构建，未部署。**
承接[speech报文及MD Alive握手](pecm30-ims-speech-protocol-20261211.md)。
这补的是通话音频传输层，不是完成IMS注册、MD参数同步、通话或音频验收。
完整IMS/NR短信/VoLTE/VoNR目标保持，尚未取得新的受控重启窗口，未复用旧单次冷恢复授权。

手机最近只读检查仍是固定serial `PECM30TEST000001`、boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`，
MM106065/MUX2877、原faulted/busy双租约；IMS未注册，WLAN唯一路由。
本轮没有发送AT或speech握手，没有启动/停止服务、复位、加载模块、切USB角色，
也没有短信、拨号、播放声音或蜂窝数据测试。没有新增常驻服务或AT daemon。

## 与实际运行前驱一致

没有从较旧的原始loader直接继续，也没有改写其源文件。确认当前运行包所用MD模块为：

- 原模块：`out/pecm30-md-owner-atf-20261210/module/pecm30-md-loader.ko`，
  SHA256 `fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a`。
- 对应当前前驱源码 SHA256：`315cfa33c831c6238e72628e64975109a35585ddf2e12f2218e9d2f59c851e03`。
- resource API SHA256：`d42c385132446f0a71a036fe5193d47fd15b80a39ebea57e2787aab20ce1d916`。

`scripts/build-pecm30-speech-port.py` 固定核验上述三项，仅在新输出目录生成候选。
默认只生成源；`--compile`才调用本地内核构建，不安装、上传或启动任何内容。
前驱中只有九个原static函数改变：q0接收分派、legacy char open、IRQ quiesce/rearm、
PM idle/complete、IRQ service loop、停止与初始化；其余原函数体逐字一致。
原MD上电/关停算法、持久资源owner、source-clock策略、FS/NV、AT数据面和固件文件未改。

## 端口实现

实现位于 `scripts/pecm30-speech-port.inc`，由生成的MD模块直接包含，不是独立抢占环的模块。

### 默认关闭、单一所有者

- 新增只读加载参数 `speech_port`，默认false，不在旧运行包或v22冷包里偷偷启用。
- 显式启用时只允许既有严格event-service模式；拒绝legacy polling、`ctl4_reply`原包回显和`at_it_probe`。
- q0初始握手前先准备内存FIFO，能保存真实启动MD Alive；节点注册在原AT设备初始化后，
  但只有持久owner ready且service就绪后才允许打开。
- `/dev/ccci_aud` 为misc节点，0600且要求 `CAP_SYS_RAWIO`；只允许一个打开者，
  fd绑定speech epoch和实际resource_generation。
- 启用speech时拒绝旧 `/dev/ccci_at` char open，保留MM使用的TTY；
  不让旧同步char发送者与新增q0发送路径并发。未启用speech时该门禁保持原样。

### RX为完整记录，不回显

- q0/ch4先验证两个CCIF footer，再分派到speech FIFO，不再落入system message分支。
  音频payload整包长恰为`0x110`时也不会被误当TX power request。
- 验证RX4、AF消息族、mailbox16字节或MD inline10字节元数据、长度及sync，保留合法非0data0。
- 检查带assert标志的15位RX序列连续性；坏包、缺帧或FIFO溢出锁止音频端口，不自动清空故障重试。
  有效音频记录被排队，不自动回复MD Alive、不发送speech on/off；不会为音频业务生成虚假成功。
- 读操作每次取完整记录；小buffer返回EMSGSIZE，copy_to_user失败不弹出记录。
  copy期间epoch失效则返回错误，不把旧记录交接成新会话成功。
- 输入FIFO故障不伪造AT或全局MD恢复。CCIF envelope损坏时不前移坏包的ring read指针。

### TX只入队，原service线程发布

- write只校验、入record FIFO并唤醒原CCIF service；不读写MMIO、不直接敲doorbell、不拿电源引用。
  PM准备时拒绝新写，满FIFO返回EAGAIN，不截断一个消息。
- 原service线程每轮最多发送8条，与TTY/PM共用`at_tx_lock`；先处理HS1/exception失效，再尝试speech TX。
- 在真实q0 ring上核验80KiB RX/128KiB TX布局、指针范围/8字节对齐和可写空间，正确处理环尾wrap。
- 使用原厂 `PORT_F_USER_HEADER` 规则：payload用户头的`data[1]=payload+6`在内核改成实际整包长；
  mailbox的param16/msgID/param32不改。TX5使用独立15位序列和assert_bit=1。
  已实际编译原厂 `ccci_md_inc_tx_seq_num()` 验证该规则；不能把FS/RPC在HS2后的assert_bit=0规则套给音频。
- 发布仍走原 `ccif_publish_doorbell(...,0,4)` source-clock管理，不绕过持久owner。
  每条记录区分“ring尚未发布”和“write pointer已更新”，不是只看返回errno。
- ring满且尚未发布才允许有界重试（沿用5秒预算、2ms重检）；
  **发布后即使返回EAGAIN也锁止并取消剩余记录，绝不把它当可重发的ring-full。**
  发布期间epoch改变也不会对已经取消的FIFO再skip，避免记录计数下溢或旧包重复发送。

## PM与退出

- 待发speech记录进入原PM idle/IRQ rearm门禁，未排空时不放掉worker wakeup；
  fd打开本身和仅驻留在内存的RX队列不强制永久保电。
- PM complete唤醒speech poll等待者，避免恢复可写后漏通知。
- IRQ quiesce、HS1重启、MD exception和service失败使epoch失效并唤醒读者；
  停止先隔离端口、再detach owner/停线程，最后注销节点后才释放原AT映射。
- **当前关闭策略有意保守，不是完整语音收尾。** 未发布的排队记录可取消，允许未写硬件的读者关闭。
  一旦本会话实际发布过TX，close即保留EOWNERDEAD/fault，不允许新进程冒充干净接管；
  即使调用者声称发过Off，也没有“由用户手动标quiet”的绕过接口。
  后续仍需由真实call/ACK/参数状态机提供可靠正常收尾证明，而不是删除故障记录。
- 端口不解释活动通话的系统睡眠策略，不宣称call中 suspend/resume已可用。

## 验证

`python3 scripts/test-pecm30-speech-port.py` 6项Python通过，包含提取实际include/fops、
生成后的完整q0 handler和原retry函数的12组C测试，使用ASan/UBSan：

- 真实58字节MD Alive经实际q0 handler进入FIFO，无自动发送；整记录读、小buffer、copy失败保留、copy换代。
- 真正write路径只入队；worker后才发布，payload长度正常化、mailbox参数、q0及15位序列wrap均正确。
- ring满不改写索引/序列、预算到期锁止；发布后EIO/EAGAIN/ETIMEDOUT都不重复发送。
- 发布中换代不错误skip已取消队列；单owner、capability、PM拒绝、取消未发布记录、fd关闭未知边界。
- RX序列gap/溢出、坏footer保留ring指针、音频长度0x110不误触system handler、阻塞读被停止唤醒。
- 遍历全部3434/3430字节AP/MD inline长度；最大3456字节包、FIFO容量/8条budget、坏ring布局、分配失败。
- 编译并执行用户原厂仓库的实际sequence helper，验证TX5 assert位为1及15位wrap。

测试中的MMIO、kfifo、锁、wait、用户copy和doorbell是主机侧模型，可注入交错/故障；
这不是实机VFS/IRQ/SMP、MD实际收发或睡眠验收。旧baseline IRQ4项、AFE3项及前轮protocol11项回归通过。
初次测试少提取了一个旧handler常量，编译失败日志保留；补齐测试提取后通过，没有为了测试删掉实际控制分支。

最新候选 `out/pecm30-ims-speech-port-20261211/candidate-v2/` 已在正确的
`linux/out/second`/#303、ARM64 `W=1`下完成编译、modpost和模块链接，无warning、无放宽缺符号检查。
modinfo确认release为 `7.3.0-00055-g3eb8974ab7f6-dirty`，依赖仍为 `pecm30-md-resource-owner`。

模块 SHA256：`2accf6271147b3f03e51f6269e0d59258e7c14177194ab35906153827f40e7d8`。
v1为中间构建，保留但不替代v2。原fcba模块未改写，候选未安装、未加载。

## 下一阶段

1. 使用原厂依据继续实现MD Alive初始化、共享内存与语音参数同步及真实ACK/call状态机；
   该节点只有报文I/O，没有伪造HAL所需的MD-state/共享内存ioctl或自动参数配置。
2. 补齐正常on/off收尾、增益/静音、活动call睡眠策略和Hostless Speech/PCM2、VoiceCall UCM。
3. 在新的受控启动窗口按单变量顺序验收。当前v22六文件冷包仍固定原MD模块fcba；
   **本候选不是v22包的一部分，不能把新ko塞入旧包并重标pin或在当前faulted会话热换。**
4. IMS注册、运营商承载/PCO/P-CSCF与NR短信仍需完整推进；本轮传输层测试不代替这些目标，
   也不代替未来获准后的业务验收。

证据：`artifacts/pecm30-ims-speech-port-20261211/`，目录700/文件600，
包含原厂序列源码、所有测试/构建日志、精确候选manifest、前后源码差量和检查点。
