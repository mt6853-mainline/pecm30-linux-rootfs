# PECM30 ModemManager / KDE 控制面接入（2026-12-07）

## 已完成与边界

目标 `PECM30TEST000001`，#303 内核，WLAN SSH 保持连接；不切 USB 角色，
不刷 boot/分区，不拨号、不发短信、不建立移动数据连接。

- 原生 `ttyCCCI0` 已注册到 Linux TTY 子系统，不是 PTY 桥或伪造的 D-Bus 状态。
- 使用系统原有 ModemManager `1.24.2-2`，只增加专用 PECM30 插件。
- `mmcli -m 0` 显示真实 SIM 对象、中国移动、`registered/home/attached`。
- NetworkManager 识别 `ttyCCCI0` 为 `gsm`，状态 `disconnected`；这表示没有
  数据连接，不表示 SIM 未注册。KDE 使用的上层设备接口已具备。
- SCP/MD 冷复位后，插件自行从 CFUN=0 开射频、等 SIM 就绪、重新注册成功；
  不依赖手动先发 CFUN=1。仍是同一 Linux boot 内的基带冷复位，不是整机重启验收。
- 服务重启后再次恢复 `registered/home/attached`，`md_exceptions=0`，
  `at_tty_active=Y`、`at_char_active=N`；实际 D-Bus bearer 创建和活跃期间
  直接复位都被保护逻辑拒绝，见 `final-state.log`。
- ModemManager 已启用，插件和规则已持久安装；基带 loader/SCP 的整机自动
  启动仍为另一条工作链，历史 initramfs/boot 镜像未更新，不能宣称整机开机闭环。
- 初次控制面接入时尚无 DPMAIF/ccmni 网卡。创建 bearer 明确返回 Unsupported，避免
  generic PPP/CGACT 走到已知挂起路径；没有加载跨平台 MIPC。

信号条仍未验收：CSQ=99,99，ECSQ 没有有效服务小区测量，CESQ 有扩展字段，
目前未把未核实的值转换为信号强度。0% 不应解释为未注册。固件上报 AcT=11
会映射为 ModemManager 的 5gnr，但不等于已经完成 5G SA/NSA 业务验收。
Voice/Messaging 接口的支持检查返回 false；未宣称通话/SMS 可用。

2026-12-08 后续：DPMAIF/raw-IP `ccmni0` 首版已实现并热加载，实际 DMA 队列
启停及流量保护验证通过。EAPNACT 在 DMA 正常时仍报 5841，因此 MM bearer
继续阻挡；错误文字已改为 `PDP activation/address binding are not validated`，
不再误报驱动未实现。当前插件 SHA256 为
`39efd802743bd9a67b68ca0c4e35300a40d32c291faa908846c0c0da9a5480ef`；
下述模块和旧插件 SHA 为初次接入基线。见 [数据驱动记录](pecm30-dpmaif-20261208.md)。

后续按用户 **30 MB** 流量约束，已增加 `PECM30 cmnet (manual, 30MB)` 手动
计费配置，禁止自动连接、默认路由、自动 DNS 与漫游，暂禁 IPv6；只加载配置，
未激活数据，`create_bearer` 的 Unsupported 保护保持不变。
`metered` 不是硬限额，当前内核也不支持 nftables；真实 IP 测试前仍须完成隔离
与限额。MT6297 描述符离线实现及下一步条件见
[低流量上网准备](pecm30-cellular-data-prep-20261207.md)。

## TTY 传输与所有权

源码：`out/pecm30-md-loader/module/pecm30-md-loader.c`。

继续使用已经验证的 CCIF q5 / AT TX=12、RX=10，保留原 `/dev/ccci_at`
诊断节点；新 TTY 使用 `tty_port`、原生 flip buffer 和 `tty_operations`。
父设备为已绑定驱动的 `platform:pecm30-modem`。只创建 platform 节点而不绑定
驱动，会被 ModemManager 以 `couldn't retrieve drivers` 拒绝，不能靠改名代替。

TX 有独立互斥锁；RX 核对 CCCI 长度、ring footer 与 logical channel，
只把 AT 数据送进 TTY。TTY 激活时原始字符设备拒绝打开，字符设备持有时 TTY
拒绝激活；不同诊断进程也不能同时打开原始节点。TTY 内进一步由 ModemManager
使用 TIOCEXCL。模块参数 `at_tty_active` / `at_char_active` 可只读检查所有权。
`at_tty_enable=0` 可仅保留原始诊断入口，默认启用 TTY。

本地 ASan/UBSan 测试直接提取实际 encoder 和所有权函数，验证包布局、FS
事务标识、启动电压恢复和 raw/TTY 互斥；设备上也实测 MM 持有期间 raw 打开
返回 EBUSY。`pecm30-md-runtime-test` 在 ModemManager 活跃时拒绝复位。

## 插件修正

源码与最小构建配置：`out/pecm30-modemmanager/`。
构建入口：`sh scripts/build-pecm30-modemmanager-plugin.sh`。

内部头文件使用官方 ModemManager 1.24.2 源码，来自：
`https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/archive/1.24.2/ModemManager-1.24.2.tar.gz`。
归档 SHA256：`fbc75adcc0d7b0565f256e7ff4e8872b0a37c4413ff576665f7470932d9c1b68`。
目标机 GLib / libmm-glib 已安装头文件只读复制到持久 `sysroot/`；在主机交叉
编译，不向仅剩约 1 GB 的目标 rootfs 安装编译工具链。插件使用 MM 自身和
libmm-glib/GLib 提供的符号，并检查父类的 instance/class ABI 大小。
MT6895 参考仅用于理解接口，没有部署其 MIPC bearer、EFUN/SIM 映射或 SMS 设置。

关键差异：

1. 本机响应 `CEREG: 3,1,"580032","221019002",11,0,0`。上游 1.24.2 的
   CREG 正则只支持一位 AcT 且不识别这些附加字段，原先 MM 错报 idle/detached。
   专用解析保留双位 AcT、24 位 TAC 和 36 位小区 ID，也支持长 URC；用真实
   CEREG/CGATT 更新 MM，不能把注册状态硬编码为 home。
2. 固件在 MM 选择 UCS2 后仍返回 ASCII 运营商字符串；本插件限用已确认支持
   的 IRA，避免把 `China Mobile` / `46000` 错当十六进制 UCS2 解码。
3. 初始化先设 CMEE=1，再查询 CFUN，必要时 CFUN=1。冷启动短暂 SIM busy
   最多重试 30 次，PIN/PUK 交给 MM，不自动提交 PIN。未先设 CMEE 时，SIM
   busy 只返回普通 ERROR，会造成冷态初始化失败；修复后冷态接入通过。
4. MM 1.24.2 核心要求至少一个 data port。保留 AT port 的核心兼容属性，
   但覆盖 `create_bearer`，在发出任何数据命令前明确返回 Unsupported。
   这不是 PPP 已实现，也没有伪造 netdev。实际 D-Bus 创建 bearer 已验证被拒绝。
5. 丢弃已观察到的厂商通知，保留注册通知，不把无关 URC 当作当前 AT 的结果。

## 已部署版本

- 设备模块：`/usr/local/lib/pecm30-modemmanager-20261207/pecm30-md-loader.ko`
  SHA256 `a878e17794d4590f8f1c7cbef9a9f567b25f9e36e873e929a6e6b13408438f29`。
- 插件：`/usr/lib/ModemManager/libmm-plugin-pecm30.so`，备份在上述版本目录；
  SHA256 `eea41b0bb8b0021751df289655c6960a7a57476ee3fa38a535e4fef6ff43e384`。
- 规则：`/etc/udev/rules.d/78-mm-pecm30.rules`；只匹配本模块父设备下的 ttyCCCI0。
- ModemManager 已 `enable`，不替换发行版守护进程或 NetworkManager。
- 插卡前稳定 raw-only 模块仍在 `/usr/local/lib/pecm30-modem-20261207/`，没有覆盖。

需要重载基带时，使用以下顺序，避免 MM 与诊断工具竞争：

```sh
sudo systemctl stop ModemManager
sudo /usr/local/sbin/pecm30-md-runtime-test \
  /usr/local/lib/pecm30-modemmanager-20261207/pecm30-md-loader.ko \
  /home/alarm/md-mm-check-UNIQUE --cold-scp
sudo systemctl start ModemManager
mmcli -L
mmcli -m 0
nmcli device
```

MM 启动前不再需要手动开启射频。信号/注册状态从实际 MD 读取，不要再同时
运行原始 AT 脚本。证据目录 `artifacts/pecm30-modemmanager-20261207/`，原始 MM
debug 输出可能包含 IMEI、IMSI、号码与 ICCID，应保持私密，不整份公开。
