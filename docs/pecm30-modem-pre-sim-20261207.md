# PECM30 基带：AT 双向通信与 SIM 测试前状态

日期：2026-12-07。目标设备序列号 `PECM30TEST000001`，Linux
`7.3.0-00055-g3eb8974ab7f6-dirty #303`，WLAN SSH `192.0.2.159`。

## 已验证的突破

`/dev/ccci_at` 上的 `AT`、`ATI`、`AT+CGMR` 均收到真实 MD 回复与 `OK`。
首次成功会话运行约 21 分钟后，重新发送上述命令与只读 `AT+CFUN?` 仍通过，
异常计数保持 0。`CFUN: 0`，本轮没有启用射频或执行 SIM 查询、拔插测试。

```text
[71649.955112] HS2 control packet (reserved=00000000)
[71650.057302] SCP reply slot=18 md=0 op=0 value=00000002
[71650.065165] ccism done sent (ack=1 force=0)
[71650.372652] SCP MD_STATE sent payload=0000/0001/00000002
[71650.469128] at tx consumed rd=40 wr=40
[71652.509339] at tx consumed rd=80 wr=80
[71654.517599] at tx consumed rd=128 wr=128
ATI: MTK2 / MOLY.NR15.R3.TC16.S.PR2.SP.V1 / OK
AT+CGMR: MOLY.NR15.R3.TC16.S.PR2.SP.V1.P57, 2024/08/14 00:17 / OK
```

首次脚本退出时 `fs_requests=2392`、`rpc_requests=34`、`at_rx_pkts=28`、
`md_exceptions=0`。证据集中保存在
`artifacts/pecm30-modem-q5-20261207/`：`run-fsctx.stdout`、`at-fsctx.log`、
`dmesg-fsctx.log`、`idle-at.log`。

## 根因和修正

1. **FS 回复丢失事务标识。** 原实现始终把 CCCI 头的 `reserved` 写成 0；
   改为从请求头读取、逐层传到 `fs_reply`、分片编码器，每个回复分片均原样
   返回。参考 `reference/mtk-ccci-userspace/src/mtk_ccci_userspace/mdinit.py`
   的 `build_reply` / `send_reply` 同样保留该字段。保留运行期事务标识后，
   MD 越过原来的 `ccci_fs.c:1302` 断言，继续处理后续 NVRAM 请求并消费 q5 AT。
2. **统一恢复 vendor 的 8 字节 ring 布局。** footer 在
   `8 + ALIGN(ccci_len, 8)`，stride 是 `16 + ALIGN(ccci_len, 8)`。
   删除 HS2 时把 FS 队列改为 4 字节布局的转换；该转换还错误地指向 RX 区。
3. FS 默认 `fs_seq_mode=3`，在 HS2 后清除 FS 回复的 assert 位。vendor
   `ccci_md_inc_tx_seq_num()` 在多任务阶段对 FS/RPC 采取同样策略。
4. HS2 等待循环在收到真实 q0 READY 控制包后退出，不再等
   `CCISM_SHM_INIT_DONE` 才返回。新增只读 `ccism_hs2_seen` / `md_exceptions`，
   脚本不再把非零 `hs2_rch`（可能只是 exception IRQ）当作启动成功。
5. 服务线程每轮执行 `ccism_poll()`，用户态确认 SCP RBREADY 后设置
   `ccism_done=1` 即可继续握手，无需用 AT 顺带重复发送 `0x11b`。
   SCP 的 `MD_STATE` 必须发送 READY=2，旧脚本使用的 0 是 INVALID。
6. `q_send_raw` 的 CCCI 长度由 `16 + payload` 计算，完整保留 42 字节 PCM
   payload，门铃使用实际队列号；修正 q4 TX dump 的缓冲区基址和方向标签。
   默认不回显 q0/ch4 PCM 数据，`ctl4_reply=0` 已通过 AT 验证。
7. **补回 VMODEM 启动电压。** SCP 冷复位后实测 MT6315 S3 vbuck1
   （Linux 名 `vproc_vpu`）为 575 mV，旧 loader 只恢复了 VRFDIG，MD 因而
   停在 HS1 前。按本机 Android 的 PMIC 记录先持有 S3 vbuck4
   （`vproc_gpu` / MD SRAM）825 mV，再恢复 VMODEM 825 mV，最后恢复
   VRFDIG（MT6359P `vpu`）700 mV。实测 `vmodem=575000->825000` 后立即
   恢复约 2.9 秒 HS2 与三条 AT 回复。这里的 `vsram_md` LDO 和名为
   `vproc_md` 的 vbuck3 都不是上述两条外部 MD 电源。

此前文档里“必须靠 muxd/port-open/DHL 初始化才能发送 AT”“HS2 后 ring
改用 4 字节对齐”“看到 BUSY 就能证明 MD 的 AT 任务未启动”等结论撤回。
原厂 `port_dev_open()` 不发送这样的启动握手；修复 FS 协议后，当前最小
字符设备已经能完成 AT 双向通信。

## 复现入口和限制

源码：`out/pecm30-md-loader/module/pecm30-md-loader.c`。

```sh
make -C linux O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
  M="$PWD/out/pecm30-md-loader/module" modules
python3 scripts/test-pecm30-md-ring.py
```

设备上使用 `scripts/pecm30-md-runtime-test`：先核对序列号与四个现有只读
挂载点，重载指定模块，确认真实 HS2，再执行
`SHM_INIT -> RBREADY -> 0x11b -> MD_STATE=2`，逐条验证 AT 的 `OK`。
脚本保存状态、AT 原始输出与 dmesg；不操作 USB 角色。

```sh
sudo sh /home/alarm/pecm30-md-runtime-test \
  /home/alarm/pecm30-md-loader-bootrails.ko \
  /home/alarm/md-runtime-check
```

默认入口需要 SCP 已运行。加第三个参数 `--cold-scp` 会先明确关闭 MD，
再从本机原厂 TCM/DRAM 工件重新启动 SCP，随后完成相同的 HS2/AT 检查：

```sh
sudo sh /home/alarm/pecm30-md-runtime-test \
  /home/alarm/pecm30-md-loader-bootrails.ko \
  /home/alarm/md-runtime-cold-check --cold-scp
```

已将通过验证的模块和脚本固化到设备的 root 所有目录，可直接使用：

```sh
sudo /usr/local/sbin/pecm30-md-runtime-test \
  /usr/local/lib/pecm30-modem-20261207/pecm30-md-loader.ko \
  /home/alarm/md-runtime-check --cold-scp
```

模块 SHA256：`4607a3bb4dbc6cd6d1bd2fd0b3aef33f2c18f85c8ff262f4bbe746ae5601b2fc`。
该脚本仍使用 `/home/alarm/` 下已验证的 SCP 探针与原厂固件工件，尚未改写
系统自动启动服务或历史 initramfs。

`run-cold5.stdout`、`run-cold6.stdout` 证明连续两轮流程通过，MD SRAM 保持
825 mV，VMODEM 从 575 mV 恢复至 825 mV，`md_exceptions=0`。这是 Linux 内的 SCP/MD 停机后
重新启动验证，尚未重新启动整机或验证下一次 fastboot 的早期脚本。
`power_off_only=1` 提供单独关闭 MD 的入口，用于在复位 SCP 前明确停掉 MD；
单纯 `rmmod pecm30_md_loader` 只停止 AP 服务，MD 本身仍运行。

旧 `md-boot.sh` 会把 exception 中断当 HS2 成功，已停止使用。
旧 `pecm30-autotest.sh` 和历史 initramfs 仍保留旧协议/握手顺序，当前没有
`.autotest-pending`，不要把旧镜像的自动测试日志当作本版验收。

本节为插卡前快照；后续已验证 SIM READY、中国移动注册与分组附着，见
[插卡记录](pecm30-modem-sim-20261207.md)。通话、移动数据仍未验收，尚未把实验字符设备接入完整
CCCI tty/ModemManager/DPMAIF 数据面。

`rpc_errors=1` 对应 q1 上已经消费的非 RPC `ch=200` 通知，不是 AT/FS 断言。
该端口尚未实现专用处理，保留原计数，不宣称 RPC 所有通道均完成。
当前模块仍为 bootstrap/bring-up owner：会持有电源引用，没有完成可卸载的
正式 regulator/genpd 所有权和基带休眠集成。

825/825/700 mV 是 release 前的启动值。最终空闲态再次实测为
VMODEM 575 mV、MD SRAM 825 mV、VRFDIG 650 mV；这些电压变化来自固件侧
运行期管理，不能把空闲电压当作下一次 ROM 启动的安全初值，也不能把本次
启动恢复描述成已经接管基带 DVFS。
