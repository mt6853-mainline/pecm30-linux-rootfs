# PECM30 基带参考核查：XAGA 与 qqcandy

核查日期：**2026-11-23**。

## 结论

**XAGA 主线分支没有完成基带适配，也没有可直接复用的基带驱动。**

`7.2-mt6895-xiaomi-xaga` 和 `6.18-mt6895-xiaomi-xaga` 只保留了 Modem
保留内存、共享内存和 SIM 引脚等资源描述，没有 CCCI/ECCCI、CCIF、DPMAIF、
`mddriver` 或 Modem 电源/时钟控制代码。

同一组织下的 `6.18-mt6895-oplus-qqcandy` 才包含完整的实验性 CCCI 移植，
且 DTS 已有 `ccifdriver`、`dpmaif`、`ccci_scp`、`ccci_md0/mddriver`、
SIM 检测和 Modem 供电路径。但该分支没有证明基带已完成启动、注册网络、
收发短信或通话；它的公开配置也没有启用 `CONFIG_MTK_ECCCI_DRIVER`。

因此 qqcandy 只能作为 **MT6895 CCCI/Modem bring-up 参考**，不能据此认为
XAGA 基带可用，也不能直接复制到 PECM30/MT6853。

## 分支核查

参考仓库：
`https://github.com/MT6895-Mainline/linux`

| 分支 | 提交 | 基带状态 |
|---|---|---|
| `7.2-mt6895-xiaomi-xaga` | `ab65f95c94c621166d87a9c72349d0a0d0e5a101` | 无基带驱动/控制节点 |
| `6.18-mt6895-xiaomi-xaga` | `b7908775ceb4f1d110a9933fa33aad3107eb404b` | 无基带驱动/控制节点 |
| `6.18-mt6895-oplus-qqcandy` | `3e9df2e462107fcd597f00fdbdc8d9b8f40f36b1` | 有实验性 CCCI/Modem bring-up，未完成验收 |

### XAGA

两个 XAGA 分支的 `arch/arm64/configs/xaga.config` 均没有：

- `CONFIG_MTK_ECCCI_DRIVER`
- `CONFIG_MTK_CCCI_CORE`
- `CONFIG_MTK_CCCI_UTIL`
- CCIF/DPMAIF/MIPC 相关配置

两个分支的 `mt6895-xiaomi-xaga.dts` 仅在 reserved-memory 中描述：

- `mblock-30-ccci_tag_mem`
- `mblock-36-ap_md_c_smem`
- `mblock-35-ap_md_nc_smem`
- 多个 `mblock-31..34-md_mem_usage`

它们没有：

- `ccifdriver@...`
- `dpmaif@...`
- `ccci_scp`
- `mddriver`
- Modem 电源域、CCIF 时钟和中断连接

这些保留内存节点只是防止 Linux 占用基带内存，并不代表基带驱动已存在。

### qqcandy

qqcandy 分支在 `drivers/misc/mediatek/` 下包含：

- `ccci_core/`
- `ccci_util/`
- `ccci_diag/`
- `ccci_probe/`
- `ccci_smem_dump/`
- `eccci/`

其 DTS 已包含 `ccifdriver@10209000`、`dpmaif@10014000`、`ccci_scp`、
`ccci_md0/mddriver`、SIM1/SIM2 热插拔 EINT、`vmodem`/`vsram` 等节点。

但公共 `qqcandy.config` 实际只启用：

```text
CONFIG_MTK_CCCI_UTIL=y
CONFIG_MTK_CCCI_CORE=m
CONFIG_MTK_CCCI_PROBE_MODULE=m
CONFIG_SIM_DETECT=m
CONFIG_MTK_CCCI_SMEM_DUMP=m
CONFIG_MTK_CCI_DIAG=m
```

没有启用：

```text
CONFIG_MTK_ECCCI_DRIVER
CONFIG_MTK_ECCCI_CCIF
CONFIG_MTK_ECCCI_CLDMA
CONFIG_MTK_ECCCI_C2K
```

因此，即使源码树里有 ECCCI，公开配置也不会自动生成完整 Modem 驱动。
相关模块需要单独构建和加载，不能把“源码存在”理解为“开机即启用”。

## qqcandy 已证明与未证明的边界

### 有实机证据

- CCCI tag 区可读，27 个 tag 和 SMEM/CCB 布局解析完成。
- `ccci_core`、`ccci_util`、SMEM/CCB 只读取证模块可加载。
- `eccci` 的 port/FSM/HIF 模块曾成功 probe，并注册 `/dev/ccci_*`。
- CCIF 初始化曾跑通一段，但早期受 MD 电源域和错误的 CCIF 访问门影响。
- `/dev/ttyCCCI0` 已注册，ModemManager 1.24.2 能枚举、allowlist 并做
  AT probe。

这些证据证明的是 **CCCI 传输层和用户态入口开始工作**，不是蜂窝业务闭环。

### 没有完成或没有公开证据

- Modem 稳定通过 HS1/HS2 启动阶段。
- SIM 初始化、网络注册。
- 短信收发。
- 语音通话、VoLTE/IMS。
- 移动数据与 MIPC 数据面长期稳定性。
- 多板级通用性；当前实现明确是 qqcandy 专用。

qqcandy 自己在 `ccci_util` 和 Modem 电源域相关提交流程中保留了多项警告：
MD 域默认断电，首次 CCIF 访问曾卡死总线，必须由 `mddriver` 先打开
MD 电源域。这些都属于 bring-up 阻断点，不应被 DTS 节点的完整性掩盖。

## 用户态参考

同组织的两个用户态项目同样是实验性质：

- `MT6895-Mainline/mtk-ccci-userspace`
  - 负责 Modem owner、CCCI FS/RPC 和监控文件描述符。
  - README 明确写明是 qqcandy 专用的早期实现，不是通用多板 daemon。
  - 未证明 IMS/VoLTE 和长期数据可靠性。
- `MT6895-Mainline/modemmanager-mtk-soc` 的 `mtk-soc-1.24.2` 分支
  - 负责 AT、SIM、注册、SMS、MIPC 数据面控制。
  - 不加载 CCCI 模块、不启动 Modem、不处理 FS/RPC。
  - 文档明确写明完整数据、SIM、SMS、IMS、语音和长期可靠性仍是独立的
    验收项；构建或 codec 测试通过不等于实机注册成功。

## 对 PECM30/MT6853 的意义

可借鉴的部分：

- CCCI tag、SMEM、CCB、FSM、port 和 RPC 的分层方式。
- DLKM/模块化加载顺序和 vermagic 校验方法。
- AT tty 前端、ModemManager 插件和 FS/RPC owner 的职责划分。
- DTS 中 Modem 电源、CCIF、DPMAIF、SIM 和保留内存的组织方式。

不能直接复用的部分：

- MT6895 的寄存器地址、电源域 ID、时钟 ID、IRQ 和 PMIC 供电路径。
- qqcandy 的 MD 镜像、NV、分区布局和设备专用用户态配置。
- qqcandy 的“已验证”结论；它对 MT6853 没有硬件证据。

MT6853 仍需单独完成：

1. 从 PECM30 原厂 DTS/DTBO 核对 MD 内存、CCIF/DPMAIF、时钟、电源域、
   SIM 和 EINT。
2. 移植与 MT6853 匹配的 ECCCI 平台层，而不是只复制 MT6895 地址。
3. 解决 MD 上电、CCIF 访问门、源时钟和 ATF 限制。
4. 准备只读挂载的 Modem 分区、隔离 overlay 和可回滚的用户态 owner。
5. 按 SIM -> 注册 -> SMS -> 数据 -> 语音/IMS 的顺序做实机验收。

## 复现方法

元数据克隆位于：

```text
reference/mt6895-mainline-linux-72
```

GitHub 访问必须走代理：

```sh
export HTTPS_PROXY=http://127.0.0.1:7890
export HTTP_PROXY=http://127.0.0.1:7890
export ALL_PROXY=http://127.0.0.1:7890
```

核对 XAGA 配置与 DTS：

```sh
git -C reference/mt6895-mainline-linux-72 show \
  origin/6.18-mt6895-xiaomi-xaga:arch/arm64/configs/xaga.config |
  rg 'CCCI|ECCCI|CCIF|DPMAIF|MIPC|MODEM'

git -C reference/mt6895-mainline-linux-72 show \
  origin/6.18-mt6895-xiaomi-xaga:arch/arm64/boot/dts/mediatek/mt6895-xiaomi-xaga.dts |
  rg 'ccci|md_mem|ap_md|ccif|dpmaif|mddriver|sim' -i
```

核对 qqcandy 配置：

```sh
git -C reference/mt6895-mainline-linux-72 show \
  origin/6.18-mt6895-oplus-qqcandy:arch/arm64/configs/qqcandy.config |
  rg 'CCCI|ECCCI|CCIF|DPMAIF|MIPC|SIM_DETECT'
```
