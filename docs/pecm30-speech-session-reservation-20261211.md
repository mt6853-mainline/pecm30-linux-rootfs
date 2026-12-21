# PECM30 可信会话到标准声卡预约的异步接入（2026-12-11）

## 当前进展

承接[用户身份认证及FD交付](pecm30-speech-connector-20261211.md)，原生预约器已经有真正的可信会话入口：
`pecm30_speech_reservation_new_for_session()`。
不再把root加用户总线地址当作可用连接；显式 acquire 会完成会话重验、worker认证、主context的GDBus初始化及标准预约。
**本地组合已验证，尚未在手机请求让卡，也没有实例化完整MM音频backend或注册IMS。**

完整短信/VoLTE/VoNR目标仍未完成；这里完成的是其中一段必要的会话与媒体所有权协调，不是运营商验收。
没有短信、拨号、播放、IMS承载或普通数据测试，没有重启、热改MM权限或复用旧单次冷恢复许可。

## 组合顺序与归属

构造保持被动，只保存弱物理owner、binding/epoch/generation、已存在的session对象、helper路径和实际card编号。
要求session与预约器在同一线程/context；不会自动resolve、替换桌面用户、读取环境地址或连接总线。
调用者先显式resolve可信会话，再显式acquire；未解析的会话按预期拒绝，不降级到旧地址路径。

一次acquire的顺序是：

1. 验证物理scope和已pin运行目录；向固定login1 authority重新check会话、seat及Leader/启动时间。
2. 在原线程复制O_PATH runtime fd和真实UID，创建只读不可变worker数据；worker不读写预约对象的状态。
3. worker只执行 `pecm30_speech_bus_open_sync()`：一次性降权helper、EXTERNAL、真实peer和回执检查，返回已认证socket。
   **worker不构造GDBusConnection，不向GDBus worker线程强行push MM主context。**
4. 回到原context先重新check会话，再以MESSAGE_BUS_CONNECTION构造GDBus，发送唯一一次Hello，不重复认证。
5. bus daemon实际读回本连接的认证UID及有效GetId；随后再次check会话，才导出ReserveDevice1并RequestName正常排队。
6. 沿用旧预约器的单次自愿RequestRelease、不REPLACE、不把true当实际获得；GetNameOwner必须返回本连接唯一名。
7. 交付预约前再次check会话、运行目录与物理scope，并检查连接尚未关闭；此时才标记held/delivered。

没有硬编码UID1000或card0；本地card5是明确fixture，未来backend仍须先用真实PCM probe取得card编号。
旧地址入口保留给原有同UID测试/调用者，新入口不会从失败的可信会话退回该路径。

`pecm30_speech_bus_connect_sync()` 保留为只读诊断工具的同步组合；新增open原语把认证与GDBus对象出生context拆开。
这避免在worker构造对象后，把closed事件永久留给无人迭代的worker/private context。
`pecm30_speech_session_matches_owner()` 只检查不可变的线程/context归属，不产生身份成功证明。

## 取消、失代与收尾

- 整个acquire共享单调时钟deadline，不为每次RPC重新延长期限；回调和每次RPC提交前都重验serial、取消和剩余时间。
- 原线程的timer/cancellable立即完成外层失败；worker使用独立持有的取消对象和runtime fd，迟到结果只关闭/释放，不请求让卡。
- Hello阶段保留stream引用；取消、超时或交付前失代时shutdown底层socket，避免GIO初始化Hello忽略cancellable而等待25秒。
- 会话fault与物理provider变化在交付前关闭排队/连接；交付后保持fault及尚存预约，等待未来backend先完成硬件收尾再显式release。
- check不仅查缓存：重新查询logind及bus daemon。测试中无信号地修改Leader启动时间，也能检查失败而保留预约。
- 用户总线真正断开会清除held并报告fault；原context实际接收closed，不靠稍后轮询碰巧发现。
- ReleaseName仅证明标准预约释放，不证明MD、PCM、路由或quiet；原fault-history不会洗掉。
- provider校验回调若重入dispose，管线立即停止；不从已清空的session继续启动worker或请求名字。
- 短路失败时也回收RPC参数variant；对象销毁后等待worker/迟到回调排空，不泄漏name或引用环。

快照新增trusted-session-bound、authenticated-user-bus和实际UID；原route-enabled、modem-channel-released仍为false。
总线认证记录的PID属于一次性认证子进程，**不应被当成MM PID或MD lease owner证据**；标准名字与物理provider仍各自核对。
现有jack helper只允许其确认的WirePlumber持卡时进行媒体写入，不因这个新连接而获得放行。

## 本地验证

`scripts/test-pecm30-speech-bus.py` 在真实0/1000映射的私有user/mount/net namespace运行14个测试方法。
没有主机声卡、手机、真实桌面总线或外部网络可供使用。
既有11组连接/权限检查外，新增三组组合驱动：正常组合内12组C，认证与Hello停滞各1组，共14组组合C。

正常组合覆盖：

- 被动构造、未resolve拒绝，以及真实UID1000认证后的acquire/check/release。
- 私有user dbus-daemon实际仲裁名字，WirePlumber fixture自愿让卡，以及true但不释放的超时/无迟到占名。
- 200毫秒受控helper延迟期间，40毫秒取消且原main context持续处理5毫秒heartbeat。
- worker在途会话失代/provider变化不请求释放；交付后会话失代不提前让卡。
- fresh logind属性检查、不同context构造拒绝，以及原context回调和真实socket断线事件。
- provider校验重入dispose不继续管线，销毁排空后weak reference真正消失。

logind对象及WirePlumber行为是明确fixture；authority的UID0、user-bus的UID1000认证、Unix凭据和名字仲裁来自真实daemon/内核。
这不是手机上WirePlumber已经销毁ALSA设备、媒体FE已空闲、UCM或MD已经停好的证据。

native父端/组合ASan+UBSan及helper UBSan通过；同一14方法与14组组合C的父端、helper都以ARM64/QEMU通过。
最初heartbeat timer在fixture准备前创建，接入时已过期，导致一次错误失败；已移到准备完成后创建，没有降低断言。
原预约器3项/13组C、session3项/8组C、MM5项以及media-guard/prepare/transport回归通过。
reservation/bus/session最终Clang静态分析无诊断；ARM64库和完整MM插件Werror通过，stderr为空，无未解析pecm30内部符号。

## 实机只读复核

仅更新SHA命名的独立只读诊断文件，目录root0700：
`/var/lib/pecm30-diagnostics/speech-session-reservation-20261211/`。
未部署MM插件、内核、生产helper、jack脚本或tmpfiles，未改服务权限。

三组对照仍是：原MM等效权限能解析真实session1/UID1000，但认证因缺SETUID/GID而EPERM；
独立仅SETUID/GID+NNP诊断器成功认证到用户总线 `:1.62`，没有RequestName/RequestRelease或任何ALSA访问。
只读检查器没有调用新预约入口；不把上述认证复核写成手机端让卡验收。

最终device/permissions JSON逐字等于上阶段：原boot `cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7`、#303、v19、MM106065、MUX2877，
故障lease/provider/运行权限不变，IMS未注册/busy=1，WLAN唯一路由、无ccmni0、MD exception0。
媒体JSON也逐字不变：WirePlumber525/:1.5、旧jack helper527及其SHA相同，guard文件仍未安装。
前两阶段封存manifest的每个文件已重验SHA，未修改旧证据。

## 候选与剩余工作

最终库与诊断器：`out/pecm30-speech-session-reservation-20261211/candidate-v3/`。
完整插件：`out/pecm30-speech-session-reservation-20261211/mm-candidate-v3/libmm-plugin-pecm30.so`。

```text
57ff013863de64ac349c5714208248572a8e8de29fc391d2e3161ff184ed886b  libpecm30-speech-session.a
9962ca8eb2686d58fbe1dd8472df131946e1f796740fe95f66af03f59fc4ad5d  session-inspect
9c0ca854bc2170d0f3982b94fe56e376569476282cca026face3343926acc525  session-bus-helper
8f440b8d85f9f996d93d3931f555e76bf7e271a49a7923b76655ef9a26d6132c  libmm-plugin-pecm30.so
```

metadata的cross_uid_connector/native_speech_session_connector现为true，仅表示该显式组件已实现并链接；
插件没有调用新构造或注册硬件backend，自动resolve/acquire、权限更改、部署、hardware-valid均保持false。
证据：`artifacts/pecm30-speech-session-reservation-20261211/`。

仍需组合guard/媒体空闲与VoiceCall UCM、实际PCM及MD ON/OFF/ACK，补正常MD owner释放和完整MM backend。
新受控冷包还需生产helper安装及明确的新权限/启动窗口；旧故障租约、旧冷包和pin不改，旧单次冷恢复许可不复用。
**IMS未注册，完整短信/VoLTE/VoNR目标继续，不能用组合测试通过代替完成。**
