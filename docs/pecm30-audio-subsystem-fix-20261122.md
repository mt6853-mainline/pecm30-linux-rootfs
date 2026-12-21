# OPPO A53 5G (MT6853 / PECM30) 音频子系统修复与实机验收记录

> [!NOTE]
> 本文档记录 OPPO A53 5G（PECM30 / 天玑 720 / MT6853）在主线 Linux、ALSA UCM2、PipeWire 1.6.11 与 KDE Plasma Mobile 环境下的音频子系统排查过程。
>
> **2026-11-23 更新：Kernel #269 上已完成声学闭环验证，扬声器、听筒、主麦克风均通过；同时修复了 MT6359 输出 PGA 的反向增益映射。** 验证不是仅看 DAPM/寄存器，而是用极低电平 1 kHz 文件播放，同时用主麦录音并做 FFT 峰值检测。
>
> **同日补充：** 听筒改到独立 `hw:0,2`/DL2 后，用户反馈“手动切到听筒好像没声音”。复核确认 DL2 模拟与单声道路径均正常；桌面环境的通道测试音是 176–270 Hz 的低频“咚”声，小听筒无法还原，因此测试音听不到属预期。详见 §0.9。

> [!WARNING]
> 本文 §1–§3 保留 2026-11-22 的历史排查过程，其中“未通过/未证实”的结论已被 §0 的 2026-11-23 实测取代。耳机插入检测、三独立输出 sink、主麦常驻 source 与耳机麦动态 source、左右声道输出、耳机麦拾音、输出 mux 路由与插拔默认路由已验证；绝对声压级校准与长时间稳定性仍未验收。

---

## 0. 2026-11-23 实机闭环验收（最新结论）

### 0.1 最终状态

| 功能 | 状态 | 关键证据 |
| :--- | :--- | :--- |
| 扬声器 | **通过** | 直接 ALSA 与 PipeWire 两条路径均录到 1 kHz；修复反向 PGA 映射后最大档可达 +8 dB，实测增益提升约 +7.8 dB |
| 听筒 | **通过** | DACR 路径激活（`0x2588=0x3006`、`0x2594=0x0097`、`DACR On`）；修复反向 PGA 映射后 1 kHz 基波三轮交替实测提升约 +12.0 dB |
| 主麦克风 | **通过** | DCC 自动使能（录音时 `0x2508=0x5443`）；能清晰录到扬声器/听筒播放的 1 kHz 测试音，峰值最高 2177；作为常驻 `HiFi__Mic__source` 暴露，使用 `hw:0,10` 的右通道 |
| 耳机输出 / 插入检测 | **通过** | ACCdet 报告 `Headphone Jack=on`、`Headset Mic Jack=on`；单一 `HiFi` profile 同时生成 48 kHz 的 Headphone（`hw:0,0`/DL1）、Earpiece（`hw:0,2`/DL2）与 Speaker（`hw:0,3`/DL3）三个独立 sink，不需要切 profile 替换输出；DAPM 为 `HP Mux=Audio Playback`、`Headphone L/R On`、`DACL/DACR On`；用户确认直接 ALSA 与 PipeWire 50% 音量下均能听到 440/660/880 Hz 左右声道序列，响度适中 |
| 耳机麦克风 | **拾音通过** | DAPM 为 `AIN1 -> PGA_L -> ADC_L`，`MIC_BIAS_1` 与 `DCC_CLK` 均 On；采集时 `0x2508=0x5483`，输入已选择 AIN1 且 DCCEN 开启；插入耳机麦后由路由服务通过 `pw-loopback` 动态创建 `HiFi__Headset__source`，拔出后销毁；8 秒录音中用户发声后出现清晰人声谐波与共振峰，峰值 -26.7 dBFS |
| AW87339 功放 | **通过** | 主线驱动已绑定 `6-0058`（`/sys/bus/i2c/devices/6-0058/driver -> aw87339`），`i2cdetect` 显示 `UU` |

### 0.2 根因与修复

1. **扬声器：UCM 只打开了 DL1/DL2，没有打开 CH3/CH4。**
   - 原厂 `audio_device.xml` 的 `speaker_output` 使用 `LOL Mux = Playback`（DAC_3RD），并且 `PLAYBACK1_TO_ADDA_DL` 同时打开 `ADDA_DL_CH1..CH4`。
   - 旧 UCM 只打开 CH1/CH2，DPCM 只连到 AIF1，`ADDA CH34`、`AIF2`、`DAC_3RD` 从未激活。
   - 修复：`rootfs/archlinuxarm/usr/share/alsa/ucm2/MediaTek/mt6853-mt6359/HiFi.conf` 的 Speaker 使能/关闭序列补上 CH3/CH4，并把 `LOL Mux` 设为 `Playback`。
   - 播放时寄存器/DAPM：`0x2596=0x311b`、`DAC_3RD On`、`LOL Mux On`、`LINEOUT L On`。

2. **听筒：PECM30 物理走线接 DACR，主线一直用 DACL。**
   - 原厂内核 `OPLUS_BUG_COMPATIBILITY` 分支：`RCV Mux -> DACR`，`ANA_CON0=0x0006`，`ANA_CON6=0x0097`。
   - 修复：`linux/sound/soc/codecs/mt6359.c` 的 `mt_rcv_event()` 改为上电 DACR、HS MUX 选 DACR，DAPM route 改为 `{"RCV Mux", "Voice Playback", "DACR"}`。
   - 播放时：`DACR On`、`DACL Off`、`Receiver On`、`AIF1 Playback active`、`LOL/LINEOUT Off`。

3. **麦克风：主线默认 `mic-type = IDLE`，没有打开 DCC。**
   - 原厂 `mt6359_parse_dt()` 在没有 DTS 属性时默认 DCC；主线默认 `MIC_TYPE_MUX_IDLE`。
   - 未开 DCC 时 `0x2508` 的 DCCEN（bit1）为 0，录音为**精确全零**；手工/驱动打开 DCC 后才有信号。
   - 修复：`linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts` 的 `&mt6359codec` 增加：
     ```dts
     mediatek,mic-type-0 = <3>;
     mediatek,mic-type-1 = <3>;
     mediatek,mic-type-2 = <3>;
     ```
   - 录音时：`0x2508=0x5443`（PGA/DCCEN 均开）、`0x2526=0x0021`。

### 0.3 验证方法与实测数据

- 测试音：1 kHz、48 kHz、双声道，电平 `-35 dBFS` 或 `-50 dBFS`，音量均压低，未做大声测试。
- 闭环：`aplay`/`paplay` 播放测试音的同时，`arecord -D hw:0,10` 从主麦录音；对录音做 0.5 s 窗 FFT，检查 1 kHz 峰值相对邻带底噪的比值。
- 扬声器：
  - 直接 ALSA：录音 RMS ≈ 392，1 kHz 比值 ≈ 1500:1。
  - PipeWire Speaker profile、sink 50%：RMS ≈ 51，比值 ≈ 180–240:1。
- 听筒：
  - 直接 ALSA：RMS ≈ 15–16，1 kHz 比值 ≈ 20–36:1。
  - PipeWire Earpiece profile、sink 100%：比值同样约 25–36:1。
- 麦克风：DCC 修复前录音全零；修复后同一测试音峰值 2177，且能稳定跟随播放开始/结束。
- 排除纯数字串扰：播放中把 `Main Mic Switch` 关掉后，录音 RMS 从约 71 降到约 1.9（约 37 倍），说明测试音主要是经麦克风输入路径拾取，而不是数字总线串扰。

### 0.4 证据文件

- `artifacts/audio-tests/loopback-20261123.wav`：扬声器直接 ALSA 闭环录音
- `artifacts/audio-tests/loopback-earpiece-20261123.wav`：听筒直接 ALSA 闭环录音
- `artifacts/audio-tests/pipewire-loopback2-20261123.wav`：PipeWire 扬声器闭环录音
- `artifacts/audio-tests/pipewire-earpiece-20261123.wav`：PipeWire 听筒闭环录音
- `artifacts/audio-tests/mic-auto-dcc-20261123.wav`：DCC 自动使能后的主麦录音
- `artifacts/audio-tests/pecm30-loopback-20261123.sh`、`pecm30-loopback-earpiece-20261123.sh`、`pecm30-pipewire-loopback2-20261123.sh`、`pecm30-pipewire-earpiece-20261123.sh`：复现脚本
- `artifacts/audio-tests/acoustic-loopback-results-20261123.txt`：FFT 汇总数据
- `artifacts/audio-tests/loopback-evidence-20261123/`：播放时寄存器、DAPM 与麦克风采集统计
- `artifacts/audio-tests/loudness-verify-20261123/`、`earpiece-repeat-20261123/`：最大档增益复测 WAV 与寄存器快照
- `artifacts/audio-tests/loudness-verify-results-20261123.txt`、`earpiece-repeat-results-20261123.txt`：增益复测汇总
- 临时启动镜像：`out/audio-fix-20261123/boot-loudness.img`
  （SHA256 `b01ed2dfe6cef31a9b039501cff89608b5b333f4ff560627458ee9f0d0a8a42f`）

### 0.5 最大音量仍偏低：MT6359 输出 PGA 映射反相（Kernel #269）

- **用户现象**：扬声器和听筒都能发声后，KDE 音量拉到最大仍明显偏小。
- **根因**：MT6359 的 Lineout/Handset/Headset PGA 寄存器采用反向编码：硬件 raw `0 = +8 dB`、raw `8 = 0 dB`、raw `18 = -10 dB`。主线 `playback_tlv` 却按升序声明 `-10..+8 dB`，自定义 setter 又把滑块值原样写入寄存器，导致旧 UCM 的 `Lineout Volume 10` 实际只有 **-2 dB**，`Handset Volume 6` 实际只有 **+2 dB**；软件音量拉满也无法获得硬件 +8 dB。
- **修复**：
  - `linux/sound/soc/codecs/mt6359.c` 在 `mt6359_put_volsw()` 写入前执行 `max - value`，在 `mt6359_get_playback_volsw()` 读取后同样反相；`ana_gain[]` 仍保存硬件 raw 值，供 DAPM 上电/关断流程使用。
  - UCM 的 Speaker/Earpiece 与默认值全部改为 `Lineout Volume 18,18`、`Handset Volume 18`。
- **寄存器闭环**：
  - `Lineout Volume=10 -> 0x260a=0x0008`；`Lineout Volume=18 -> 0x260a=0x0000`。
  - `Handset Volume=6 -> 0x260e=0x000c`；`Handset Volume=18 -> 0x260e=0x0000`。
  - 从 Earpiece 切回 Speaker 后 `0x260a=0x0000`；设备恢复 Speaker profile、PipeWire sink 2%，测试后无残留 `aplay/arecord/paplay/pw-cat`。
  - 设备持久状态 `/var/lib/alsa/asound.state` 也已更新为 `Lineout Volume 18,18`、`Handset Volume 18`，避免旧状态在下次启动时覆盖 UCM 默认值。
- **低电平声学复测**：1 kHz `-40 dBFS`，直接 ALSA 播放，主麦 AIN0 录音。
  - 扬声器：ALSA 10 -> 18 时，RMS `122.3 -> 300.3`（**+7.80 dB**），1 kHz 基波/邻带底噪 `2379 -> 5715`。
  - 听筒：HS 6 -> 18 交替三轮，1 kHz 基波均值 `6749.5 -> 27017.3`（**+12.05 dB**），基波/邻带底噪 `6.91 -> 26.90`。整段 RMS 被环境底噪主导，约 `9.11 -> 8.95`，不能用于判断响度。
- **AW87339 边界**：PECM30 原厂 `aw87339_kspk_spk.bin` 的寄存器 `0x05=0x0c`，Android dmesg 也确认加载该文件；主线继续使用该厂家配置。通用 fallback 的 `0x10` 不是更高增益证据，未盲改。
- **结论**：硬件最大 +8 dB 档现已可达，最大音量偏低的主要软件根因已修复；随后补入原厂近似 DRC，见 §0.6。最终用户已实测确认扬声器可用，音频三项收尾。

### 0.6 原厂 Music DRC 缺失与 +3 dB 响度补偿

- **原厂模拟增益核对**：`VolumeGainMap_AudioParam.xml` 的 `SPK_INT` 最大档 `dl_analog_gain=17`。按 0.5 dB/LSB 解释即 **+8.5 dB**，与主线 Lineout raw `0` 的硬件 **+8 dB** 基本一致；因此不应继续提高 MT6359 PGA，也不能把 `PlaybackVolAna` 的 `speaker_pga=10` 当作额外 10 dB 模拟增益。
- **原厂 DRC 核对**：`PlaybackDRC_AudioParam.xml` 的 Music 参数为 8-band DRC；`DRC_Gn=3072` 按 Q10 解释为 **+3 dB**，阈值从 `-12.5` 到 `-5 dBFS`，到 0 dBFS 时增益回到 0 dB。这说明原厂在低中电平上有约 3 dB 的响度补偿，而主线此前没有等效处理。
- **主线实现**：
  - 安装 Arch Linux ARM 官方仓库的 `swh-plugins`（LADSPA）。
  - WirePlumber 规则文件：`/etc/wireplumber/wireplumber.conf.d/50-pecm30-speaker-drc.conf`，仓库副本见 `artifacts/audio-tests/configs/50-pecm30-speaker-drc.conf`。
  - 仅匹配扬声器节点 `alsa_output.platform-sound.HiFi__Speaker__sink`，不改设备选择或 KDE 音量语义。
  - `sc4m` 参数：threshold `-5 dBFS`、ratio `2.5:1`、makeup `+3 dB`、attack `10 ms`、release `250 ms`、knee `0.5 dB`；后接 `hardLimiter`，上限 `-0.5 dBFS`，防止瞬态削波。
- **同条件闭环复测**：Kernel #269、音量 50%、1 kHz `-35 dBFS` 测试音、主麦录音。
  - 关闭滤镜：RMS `160.63`，峰值 `2050`。
  - 开启滤镜：RMS `200.26`，峰值 `2747`。
  - RMS 提升 `+1.92 dB`，峰值提升 `+2.54 dB`；峰值仍远低于 16-bit 满幅 `32767`，未见削波。
  - 证据：`artifacts/audio-tests/pipewire-loopback2-nofilter-current-20261123.wav`、`artifacts/audio-tests/pipewire-loopback2-drc-20261123.wav`、`artifacts/audio-tests/speaker-drc-verify-20261123.txt`。
- **边界**：这是单声道全带压缩，不是原厂完整 8-band DRC + ACF；目标是先恢复约 3 dB 主观响度并保证限幅。若人工复核仍明显偏小，应继续分析原厂 ACF/多带 DRC 与扬声器保护，而不是继续拉 AW87339 或模拟 PGA。

### 0.7 KDE 播放测试显示 “Invalid state”（libcanberra Pulse 重连修复）

- **现象**：KDE 声音设置中的播放测试（`Test` / `Front Left`）在 `pipewire-pulse` 重启或完整停服后，会持续显示 `Invalid state`；重启 KDE 设置应用后又暂时恢复。
- **根因**：`libcanberra` 0.30 的 Pulse 后端在服务端消失时保留了已打开的 context。`pa_context` 进入 `FAILED/TERMINATED` 后，`driver_play()` 仍然直接使用旧 context，返回 `CA_ERROR_STATE`（`-3`）；应用不重建 context 就会永久失败。
- **修复**：新增 `scripts/patches/libcanberra-0.30-pulse-reconnect.patch`。`driver_play()` 前调用 `ensure_context()`；若 context 为 `FAILED/TERMINATED`，断连、释放并重新 `context_connect()`，等待 `READY`，同时重置订阅状态。其他等待状态继续走原有 mainloop 等待。
- **完整停服复现**（同时停止 `pipewire-pulse.socket` 与 `pipewire-pulse.service`）：
  - 原版插件：停服期间 `-3 Invalid state`，恢复服务后仍为 `-3 Invalid state`。
  - 修复版插件：停服期间返回 `-12 Not available`，恢复服务后返回 `0 Success`。
- **UI 验证**：修复版安装到 `/usr/lib/libcanberra-0.30/libcanberra-pulse.so` 后，重新启动设置进程并以 1% 音量打开 `Sound -> Playback Devices -> Test -> Front Left`；通道测试对话框正常保留，4 秒后未出现 `Invalid state` 或错误弹窗。
- **产物**：
  - `artifacts/audio-tests/canberra-invalid-state-20261123/`：源码、补丁、探针、原始/修复二进制与 AT-SPI 验证记录。
  - `rootfs/archlinuxarm/usr/lib/libcanberra-0.30/libcanberra-pulse.so`：修复版 overlay，SHA256 `2ba076e256f977f7a883ad8d0b6380b73a548009c2bc1219599a4853c29d5b84`。
- **升级注意**：`pacman -Syu` 升级 `libcanberra` 会覆盖该文件；rootfs 重建时 overlay 会重新覆盖，在线升级后需要重新安装修复版 `.so` 或增加 pacman hook。

### 0.8 仍未完成

- 耳机左右声道已由用户确认可听；Headphone、Earpiece、Speaker 已在单一 `HiFi` profile 中作为三个独立 sink 同时枚举。主麦是唯一常驻 source；耳机麦只在 `Headset Mic Jack=on` 时由路由服务动态创建 `HiFi__Headset__source`，拔出后销毁。`pecm30-audio-jack.service` 根据默认或活动 sink 切换物理 mux，jack 变化时只改 default sink/source，不再切 profile 隐藏设备。机械拔插长时回归仍可继续。
- 耳机麦已捕获用户语音，但清晰度、底噪与 CTIA/OMTP 接线方向仍待主观确认。与主麦同条件 100% 采集增益对照时，耳机麦静音段峰值约 `-30.7 dBFS`、RMS 约 `-52.4 dBFS`；用户发声录音峰值 `-26.7 dBFS`，频谱中可见人声谐波与共振峰，电平和灵敏度明显低于主麦。
- 绝对声压级、完整音量曲线、失真与长时间稳定性未测量。
- **验收结果**：用户已在实机/KDE 中确认扬声器、听筒和主麦克风均可用；音频三项按当前范围结束，不再继续引入 DRC/ACF 或模拟增益调整。
- 按既定约束只做了 `fastboot boot`，**boot 分区未刷写**；当前 Kernel #269 是临时启动，重启后会回到旧内核，需要重新 `fastboot boot` 或在获准后刷入。

### 0.9 听筒“手动切换后无声”复核（2026-11-23 晚）

- **现象**：KDE 播放设备选中 `Earpiece` 后点 `Test`，主观听不到；此时默认 sink 已是 `HiFi__Earpiece__sink`，音量 72%/100%，未静音，`RCV Mux=Voice Playback`、`Earpiece Switch=on`、`Handset Volume=18`。
- **端到端复现**：默认 Earpiece、sink 40%、`-20 dBFS` 1 kHz 经 PipeWire `paplay` 播放时，主麦 `hw:0,10` 右通道的 1 kHz FFT 峰值从约 `800` 升到 `7000–7900`，说明 PCM、UCM 与模拟路由都实际工作。
- **模拟开关对照**：同样 `-40 dBFS` 1 kHz 立体声直放 `hw:0,2`：
  - `RCV Mux=Open` + `Earpiece Switch=off`：主麦 1 kHz 中位数 `782`；
  - `RCV Mux=Voice Playback` + `Earpiece Switch=on`：`12458`；
  - 差值 **+24.0 dB**，排除“只是 codec 串扰”的解释。
- **单声道不是旧缓冲残留**：先用 `hw:0,2` 立体声放 1 kHz 填缓冲，再经 PipeWire 单声道 sink 放 700 Hz；录音中 700 Hz 实时出现（`12700–16000`），1 kHz 消失。说明单声道 PCM 确实到达 DACR，不是重放旧数据。若额外把 `ADDA_DL_CH2 DL2_CH1` 设为 1 做 L→R 镜像，700 Hz 可升至约 `25000–30000`（**+6.0 dB**）；该镜像会占用 6 dB 数字余量，因此在满幅内容下可能削波，**默认不启用**。
- **听筒频响**：同一 `-30 dBFS` 电平、sink 100% 下，主麦回收中 300/1k/3k Hz 的 FFT 中位数分别为 `2852 / 21813 / 24937`；300 Hz 比 1 kHz 低 **17.7 dB**，3 kHz 与 1 kHz 相当。听筒是语音段 receiver，不是全频扬声器。
- **主观“无声”的根因**：KDE/freedesktop 的通道测试音是低频“咚”声——`audio-channel-front-left.oga` 峰值 `182 Hz`、`front-center` `252 Hz`、`audio-test-signal.oga` `176 Hz`，1 kHz 以上能量比峰值低 `51–74 dB`。小听筒无法还原 180–250 Hz，因此用这些测试音听不到是预期行为，不代表 DL2 无声。
- **正确复测方法**：用 1 kHz 或 700 Hz 语音段测试音，例如
  `paplay --device=alsa_output.platform-sound.HiFi__Earpiece__sink pecm30-1khz-minus40db-4s.wav`，
  同时 `arecord -D hw:0,10 -f S16_LE -r 48000 -c 2` 录右通道做 FFT。
- **附带修复**：KDE 测试音走 libcanberra。`libcanberra-pulse.so` 修复版于 07:48 安装，而旧 `plasmashell` 02:10 启动并仍映射旧插件；已重启 `plasma-plasmashell`（08:31）使重连补丁生效。重启 plasmashell 不会结束用户应用。
- **现场状态**：`RCV Mux=Voice Playback`、`Earpiece Switch=on`、`Handset Volume=18`、`HP Mux=Open`、`Speaker Switch=off`、`Headphone Jack Switch=off`；默认 sink 为 Earpiece，音量 100%（听筒本身声压上限不高，便于复测）；Speaker/Headphone 路由音量恢复为 50%，避免切换后近似无声；`pecm30-audio-jack.service` active；无残留 `aplay/paplay/parec/arecord`。
- **证据**：`artifacts/audio-tests/earpiece-debug-20261123/RESULT.txt` 与本目录下的 `*.wav`/`*.raw`。

### 0.10 蓝牙 HFP/CVSD 模块热加载验证（2026-11-23 晚）

- **背景**：运行内核缺少 `CONFIG_BT_RFCOMM`，BlueZ 报 `socket(STREAM, RFCOMM): Protocol not supported (93)`；同时缺少 `/dev/uinput`，AVRCP 报 `failed to create uinput`。
- **运行时修复**：构建并 `insmod` `rfcomm.ko`（`CONFIG_BT_RFCOMM=m`、`CONFIG_BT_RFCOMM_TTY=y`）与 `uinput.ko`（`CONFIG_INPUT_UINPUT=m`）。重连后 AVRCP 生成 `Test Headset (AVRCP)`，`/dev/input/event5` 可用；`headset-head-unit-cvsd` profile 可建立 eSCO 链路。
- **方向验证**：btmon 的 `< BR-ESCO` 为主机到控制器。三轮 CVSD 测试分别记录 `2964 / 2637 / 2613` 个主机发出的 48-byte SCO 包，控制器到主机为 `0`；WirePlumber 持有的 SCO socket 也实际执行了 48-byte `sendto()`。播放侧 HFP sink monitor 有非零音频。
- **仍未闭环**：HFP 采集方向无 SCO RX，`parec` 为精确全零。用户佩戴双耳后仅复测 Linux 端，mSBC 记录 `1436` 个主机 TX、`0` 个控制器 RX（CVSD 静音回放未建立 SCO）；因此不是简单的佩戴检测问题，暂列低优先级，后续需从 HFP 通话状态或 MTK SCO/PCM 路由继续定位。证据见 `artifacts/audio-tests/bt-hfp-20261123/`（`RESULT.txt`、btsnoop、raw、strace）。

---

## 1. 核心问题定位与根因分析

### 1.1 扬声器播放无声 / KDE 声音测试无效（历史候选分析）
- **现象**：硬件功放与喇叭正常（内部音调测试可发声），但通过 KDE Plasma Mobile 测试按钮或系统播放音频时扬声器无声。
- **根本原因**：
  1. 在 ALSA UCM `HiFi.conf` 中，`SectionDevice."Speaker"` 声明了 `PlaybackMixerElem "Lineout"`。
  2. **2026-11-23 更正**：本节早期曾把 `Lineout Volume` 的寄存器方向理解为 `0 = -10 dB`、`18 = +8 dB`，该理解是反的。硬件实际为 raw `0 = +8 dB`、raw `8 = 0 dB`、raw `18 = -10 dB`；主线自定义 ALSA getter/setter 当时又未做反相，才导致最大档仍偏小。详见 §0.5。
  3. 早期 UCM 还声明了 `PlaybackMixerElem "Lineout"`，使 PipeWire 同时执行软件音量与硬件 mixer 音量，存在双重衰减风险；该项后来已移除。
  4. 更关键的是，驱动自定义 getter/setter 没有处理硬件 raw 反向编码；即使把 UCM 固定为 `Lineout Volume 10`，实际也只有 `-2 dB`。因此 KDE 软件音量拉满后，硬件增益仍停在低档。
  5. 两项问题叠加时，常见安全音量会显得极其微弱；最终在 Kernel #269 中以 ALSA/硬件双向反相和 UCM `18` 一起修复。
- **候选修复**：
  - 早期曾把 `Lineout Volume` 锁定在 `10,10`；该值在修正后的映射下是 `-2 dB`，现已改为 `18,18`（硬件 raw 0，+8 dB）。
  - 移除 `PlaybackMixerElem "Lineout"`，使 PipeWire 采用 32 位浮点纯软件数字平滑音量控制。

---

### 1.2 听筒“沙沙声 / 静态底噪”与播放无声（候选分析，未闭环）
- **现象**：切换到听筒后，听筒发出连续的模拟白噪声（“沙沙声”），且播放语音内容无声。
- **根本原因**：
  1. **硬件走线差异（OPPO 专用布线）**：
     深入逆向与研读 OPPO 厂商内核源码（`OPLUS_BUG_COMPATIBILITY` 宏分支），发现 PECM30 的物理听筒（Receiver）在电路走线上连接至 **DAC R（右通道 DAC）**，而非标准联发科公版设计的 DAC L！
     ```c
     /* reference/oppo-kernel-mt6853/sound/soc/codecs/mt6359.c */
     #if OPLUS_BUG_COMPATIBILITY
     	{"RCV Mux", "Voice Playback", "DACR"},
     #else
     	{"RCV Mux", "Voice Playback", "DACL"},
     #endif
     ```
  2. **主线驱动错误配置**：
     主线内核 `sound/soc/codecs/mt6359.c` 中：
     - 在 `mt_rcv_event` 中上电了 DAC L（`MT6359_AUDDEC_ANA_CON0 = 0x0009`）。
     - 将听筒多路选择器（HS MUX）切换至输入通道 2（`MT6359_AUDDEC_ANA_CON6 = 0x009b`，对应 DAC L）。
     - 在 PECM30 上，输入通道 2 悬空浮空，且 DAC R 未上电，导致听筒功放接收的是浮空模拟节点的拾噪，产生持续的“沙沙”白噪声。
  3. **空闲未静音**：此前 UCM 缺少空闲初始化，导致 `RCV Mux` 在开机后未处于 `Open` 隔离态。
- **候选修复**：
  - 更新主线 `mt6359.c`：
    - `mt6359_dapm_routes` 更新为 `{"RCV Mux", "Voice Playback", "DACR"}`。
    - `mt_rcv_event` 上电 DAC R（`0x0006`）并将 HS MUX 切换至通道 1（`0x0097`）。
    - 关断时精确关闭 DAC R（`0x0000`），避免与扬声器通道互斥干扰。
  - 在 UCM `SectionDefaults` 中增加开机静音：`RCV Mux = 'Open'`，`Earpiece Switch = 0`。

---

## 2. 核心补丁与配置文件

### 2.1 内核驱动补丁 (`linux/sound/soc/codecs/mt6359.c`)

```diff
--- a/sound/soc/codecs/mt6359.c
+++ b/sound/soc/codecs/mt6359.c
@@ -1113,12 +1113,14 @@ static int mt_rcv_event(struct snd_soc_dapm_widget *w,
 		/* Enable AUD_CLK */
 		mt6359_set_decoder_clk(priv, true);
 
-		/* Enable Audio DAC  */
-		regmap_write(priv->regmap, MT6359_AUDDEC_ANA_CON0, 0x0009);
+		/* Enable Audio DAC R (OPPO PECM30 receiver wired to DAC R) */
+		regmap_update_bits(priv->regmap, MT6359_AUDDEC_ANA_CON0,
+				   RG_AUDDACRPWRUP_VAUDP32_MASK_SFT |
+				   RG_AUD_DAC_PWR_UP_VA32_MASK_SFT, 0x0006);
 		/* Enable low-noise mode of DAC */
 		regmap_write(priv->regmap, MT6359_AUDDEC_ANA_CON9, 0x0001);
-		/* Switch HS MUX to audio DAC */
-		regmap_write(priv->regmap, MT6359_AUDDEC_ANA_CON6, 0x009b);
+		/* Switch HS MUX to audio DAC R */
+		regmap_write(priv->regmap, MT6359_AUDDEC_ANA_CON6, 0x0097);
 		break;
 	case SND_SOC_DAPM_PRE_PMD:
 		/* HS mux to open */
@@ -1126,9 +1128,10 @@ static int mt_rcv_event(struct snd_soc_dapm_widget *w,
 				   RG_AUDHSMUXINPUTSEL_VAUDP32_MASK_SFT,
 				   RCV_MUX_OPEN);
 
-		/* Disable Audio DAC */
+		/* Disable Audio DAC R */
 		regmap_update_bits(priv->regmap, MT6359_AUDDEC_ANA_CON0,
-				   0x000f, 0x0000);
+				   RG_AUDDACRPWRUP_VAUDP32_MASK_SFT |
+				   RG_AUD_DAC_PWR_UP_VA32_MASK_SFT, 0x0000);
 
 		/* Disable AUD_CLK */
 		mt6359_set_decoder_clk(priv, false);
@@ -2635,7 +2641,7 @@ static const struct snd_soc_dapm_route mt6359_dapm_routes[] = {
 	{"Headphone R Ext Spk Amp", NULL, "HP Mux"},
 
 	/* Receiver Path */
-	{"RCV Mux", "Voice Playback", "DACL"},
+	{"RCV Mux", "Voice Playback", "DACR"},
 	{"Receiver", NULL, "RCV Mux"},
 };
```

---

### 2.2 设备树引脚加固 (`linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts`)
- 将 pins 152/153（`aud_clk_mosi`）与 pins 154/155（`aud_dat_mosi`）在空闲状态下维持在 Mode 1，避免驱动频繁在 Mode 0（GPIO 下拉）与 Mode 1 之间切换引起 PMIC 数字输入端电平跳变：
  ```dts
  aud_clk_mosi_off_pins: aud-clk-mosi-off-pins {
  	pins {
  		pinmux = <(MTK_PIN_NO(152) | 1)>,
  			 <(MTK_PIN_NO(153) | 1)>;
  		input-schmitt-enable;
  		bias-disable;
  	};
  };

  aud_dat_mosi_off_pins: aud-dat-mosi-off-pins {
  	pins {
  		pinmux = <(MTK_PIN_NO(154) | 1)>,
  			 <(MTK_PIN_NO(155) | 1)>;
  		input-schmitt-enable;
  		bias-disable;
  	};
  };
  ```

---

### 2.3 ALSA UCM 配置
- **实机复核**：`Speaker Switch`、`Earpiece Switch` 确实存在于当前 ALSA card 0（`amixer -c0 cget name='Speaker Switch'` 为 numid 223，`Earpiece Switch` 为 numid 222）。`amixer scontrols` 显示的是短名 `Speaker` / `Earpiece`，不能据此判定控件不存在。
- **仍需验证**：UCM 的 `cset` 在 PipeWire 切换 profile 时是否全部生效，尤其是 `LOL Mux`、`RCV Mux` 和 pin switch 的最终值。
- **`mt6853-mt6359.conf`**：
  ```text
  Comment "OPPO A53 5G (MT6853 + MT6359) Audio"
  Syntax 4

  SectionDefaults [
  	cdev "hw:mt6853mt6359"
  	cset "name='Speaker Switch' 0"
  	cset "name='Earpiece Switch' 0"
  	cset "name='LOL Mux' 'Open'"
  	cset "name='RCV Mux' 'Open'"
  	cset "name='Lineout Volume' 10,10"
  	cset "name='Handset Volume' 6"
  ]

  BootSequence [
  	cdev "hw:mt6853mt6359"
  	cset "name='PGA_L_Mux' 'AIN1'"
  	cset "name='ADC_L_Mux' 'Left Preamplifier'"
  	cset "name='UL_SRC_MUX' 'AMIC'"
  	cset "name='MISO0_MUX' 'UL1_CH1'"
  	cset "name='MISO1_MUX' 'UL1_CH2'"
  	cset "name='AIF Out Mux' 'Normal Path'"
  	cset "name='ADDA_UL_Mux' 'MTKAIF'"
  	cset "name='UL1_CH1 ADDA_UL_CH1' 1"
  	cset "name='UL1_CH2 ADDA_UL_CH2' 1"
  	cset "name='Main Mic Switch' 1"
  	cset "name='ADDA_DL_CH1 DL1_CH1' 1"
  	cset "name='ADDA_DL_CH2 DL1_CH2' 1"
  	cset "name='DAC In Mux' 'Normal Path'"
  	cset "name='Lineout Volume' 10,10"
  	cset "name='Handset Volume' 6"
  ]

  SectionUseCase."HiFi" {
  	File "/MediaTek/mt6853-mt6359/HiFi.conf"
  	Comment "Default HiFi Profile"
  }
  ```

---

## 3. 实机测试记录与反证（Kernel #265）

### 3.1 扬声器当前结果：未通过（2026-11-22 历史记录，已被 §0 取代）
- **用户实测**：在 KDE 声音设置中执行扬声器测试，扬声器**没有任何声音**。
- **链路活动证据**：播放瞬间 DAPM 中 `DACL`、`LOL Mux`、`LINEOUT L`、`Speaker Amp DRV/OUTL/VCC`、`Speaker` 会显示上电，GPIO139 也会被拉高；这说明 Linux 侧的 codec DAPM 状态机已经走到输出端，但不能等同于功放实际放大或喇叭实际发声。
- **硬件反证与最新定位**：原厂 Android 日志确认扬声器功放为 **AW87339**，位于 I2C6 `0x58`，reset 为 GPIO139，芯片 ID 读取为 `0x39`；原厂配置为 `01=0e 02=a3 03=06 04=05 05=0c 06=0f 07=52 08=09 09=08 0a=97`。主线当前只通过 `simple-audio-amplifier` 拉高 GPIO139，未执行任何 AW87339 寄存器初始化。
- **I2C6 现场异常**：手动把 GPIO139 拉高后，`i2cdetect -y -r 6` 仍显示整条总线所有地址均不应答，`i2cget -f -y 6 0x58 0x00` 返回 `Read failed`。因此当前不能只继续调整 DAPM；必须先修通 I2C6/功放供电或 reset 电气条件。
- **麦克风回采**：曾记录 `Peak = 821`、`RMS = 31.12`，但扬声器实际无声，且用户尚未确认麦克风可辨认拾音；该数据只能说明某个 ALSA 录流曾活动，不能作为扬声器、听筒或麦克风验收证据。麦克风当前状态为**未证实**。

### 3.2 听筒当前结果：未通过（2026-11-22 历史记录，已被 §0 取代）
- **历史切换配置**：早期曾使用 `wpctl set-profile 43 2`（切换至 `HiFi (Earpiece, Mic)`）；该两 profile 方案已被 §4.2 的单一 `HiFi` 三 sink 方案取代。
- **用户实测**：听筒只有**持续沙沙声**，无法听到可辨认的测试音频。
- **候选寄存器记录（尚需重新采样确认）**：
  - `0x2588`（`MT6359_AUDDEC_ANA_CON0`）：`0x3006`（DAC R 成功上电工作）。
  - `0x2594`（`MT6359_AUDDEC_ANA_CON6`）：`0x0097`（HS MUX 成功选通至 DAC R）。
  - 寄存器值正确并不代表 DACR 收到了有效 PCM；沙沙声更像是听筒端拾取了未驱动或悬空模拟节点的噪声。

### 3.3 KDE Plasma Mobile 集成状态
- 当前 PipeWire 中存在 `alsa_output.platform-sound.HiFi__Speaker__sink`，KDE 日志仍出现 `No object for name "alsa_output.platform-sound.HiFi__Speaker__sink" returning nullptr`。该日志不能证明声音链路正常，反而说明测试路径与节点绑定仍需核查。
- 曾看到的 libcanberra 流记录：
  ```text
  Streams:
      63. libcanberra
           64. output_MONO > Loudspeaker:playback_MONO [active]
  ```
- 内核 `dmesg` 中没有直接报错，但“无报错”不代表有声音。

---

## 4. 音频子系统就绪矩阵

| 功能模块 | 对应硬件端点 | 驱动与控制方式 | 验证状态 |
| :--- | :--- | :--- | :--- |
| **扬声器 (Loudspeaker)** | MT6359 LINEOUT L -> **AW87339** (I2C6 `0x58`, GPIO139 reset) | `aw87339` codec driver + UCM DL CH1–CH4 + `LOL Mux = Playback` | **已实测通过**（直接 ALSA 与 PipeWire 均录到 1 kHz，PipeWire 50% 信噪比约 180–240:1） |
| **听筒 (Earpiece)** | MT6359 Receiver -> DAC R | `mt6359.c` `mt_rcv_event()` DACR / `0x0097` | **已实测通过**（`DACR On`、`0x2588=0x3006`；闭环信噪比约 20–36:1） |
| **主麦克风 (Main Mic)** | AIN0 -> PGA_R -> ADC_R -> MTKAIF -> UL1 | DTS `mic-type-0/1/2 = 3`（DCC）+ MT6359 PGA2 | **已实测通过**（录音时 `0x2508=0x5443`，可拾取扬声器/听筒 1 kHz 测试音，峰值 2177；作为常驻 `HiFi__Mic__source`） |
| **耳机输出 / 插入检测** | DACL/DACR -> HP Mux -> Headphone L/R | ACCdet jack + UCM `Headphone` + MT6359 HP DAPM | **已实测通过**（双 jack 均为 On；用户确认 ALSA 与 PipeWire 50% 的左右声道均可听；Headphone/Earpiece/Speaker 三独立 sink 与默认/活动 sink 路由已验证） |
| **耳机麦克风 (Headset Mic)** | AIN1 -> PGA_L -> ADC_L -> MTKAIF -> UL1 | ACCdet jack + `pw-loopback` 动态 source + DTS `mic-type-1 = 3`（DCC） | **拾音通过**（AIN1、MICBIAS1、DCC 与 `0x2508=0x5483` 已确认；用户发声录音峰值 -26.7 dBFS，清晰度待主观确认） |
| **音频混音服务** | PipeWire 1.6.11 + WirePlumber | UCM2 ACP Profiles | **已实测通过**（3 个输出 sink 常驻，主麦 source 常驻；耳机麦插入时动态创建，拔出自动移除） |

### 4.1 2026-11-23 耳机孔补充测试

- UCM 新增 `SectionDevice."Headphone"`：启用 `ADDA_DL_CH1/CH2`、`HP Mux=Audio Playback`、`Headphone Jack Switch=1`，暴露 2 声道 `hw:0,0` sink 与 `JackControl "Headphone Jack"`。最初把 `Speaker` 和 `Earpiece` 都列为冲突设备，导致 ALSA UCM 生成传递冲突，Speaker 与 Headphone 无法共存；后续已按 §4.2 修正。
- 首次方案曾在 UCM 新增 `SectionDevice."Headset"`，把耳机麦作为第二个常驻 source。这样虽然能同时枚举，但耳机拔出后仍会留下无端口的 Headset source，与普通设备只在插入时显示的行为不一致。最终已移除该 UCM 设备，改由路由服务在 `Headset Mic Jack=on` 时动态创建 source。
- 实机枚举结果（§4.2 最终方案）：单一 `HiFi` profile 为 3 个 sink、1 个常驻 source，生成 `HiFi__Headphone__sink`（`hw:0,0`、2 声道）、`HiFi__Earpiece__sink`（`hw:0,2`、1 声道）、`HiFi__Speaker__sink`（`hw:0,3`、1 声道）与常驻 `HiFi__Mic__source`；耳机麦插入后再动态出现 `HiFi__Headset__source`，不再需要耳机/听筒 profile 二选一。
- 播放验证：直接 ALSA 路径与 PipeWire 50% 音量均播放了 440 Hz 左声道、660 Hz 右声道、880 Hz 双声道低电平序列；用户确认两者均可听，PipeWire 50% 下响度适中。播放期间 DAPM 显示 `DACL/DACR On`、`HP Mux On`、`Headphone L/R On`，`Speaker`/`Earpiece` Off。
- 耳机麦验证：DAPM 显示 `AIN1 -> PGA_L -> ADC_L` On，`MIC_BIAS_1` 与 `DCC_CLK` On；寄存器 `0x2508=0x5483`，其中 AIN1 输入选择和 DCCEN 均已生效。随后录制 8 秒用户语音；前 2.6 秒为底噪，之后出现清晰人声谐波与共振峰，整段峰值 `-26.7 dBFS`、RMS `-51.0 dBFS`。拾音通路成立，清晰度和底噪仍需主观复核。
- 自动路由：`/usr/local/bin/pecm30-audio-jack` 与用户单元 `pecm30-audio-jack.service` 通过 `pactl subscribe` 事件驱动，30 秒兜底重同步；收到 card/sink/source 变化后读取 jack、默认 sink 与当前 `RUNNING` sink，设置 `HP Mux`、`RCV Mux`、`LOL Mux` 和对应 switch。jack 变化只改变 default sink/source，服务不再切换 card profile。
- 证据：
  - `artifacts/audio-tests/headset-probe-20261123/`
  - `artifacts/audio-tests/headset-pipewire-20261123/`
  - `artifacts/audio-tests/headset-mic-compare-20261123/`
  - `artifacts/audio-tests/headset-voice-20261123/`（含 `headset-voice.wav` 与频谱图）
  - `artifacts/audio-tests/pecm30-headset-pipewire-test-20261123.sh`
  - `artifacts/audio-tests/pecm30-headset-mic-compare-20261123.sh`
  - `rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack`
  - `rootfs/archlinuxarm/etc/systemd/user/pecm30-audio-jack.service`

### 4.2 2026-11-23 三输出独立设备与路由服务修正

- **目标**：设备列表按物理输出独立显示，不通过 Headphone/Earpiece 两个组合 profile 二选一。三个输出是否同时发声并不重要，KDE 的单选行为本身已经足够。
- **根因 1：DL3 后端在 profile probe 时未连通**。`Playback_3` 对应 `hw:0,3`，PipeWire 探测 profile 时只执行 UCM verb 的 EnableSequence，尚未执行 Speaker 的 device EnableSequence。仅设置 `ADDA_DL_CH3/CH4` 到 DAC 后，`aplay -D hw:0,3` 才能打开；此前会报 `no backend DAIs enabled for Playback_3`，因此 Speaker 会被 ACP 判为 unsupported。
  - 修复：在 `SectionVerb` 的 EnableSequence 中预先打开 DL1、DL2、DL3 到 ADDA 的连接，但不打开任何物理输出 switch 或 mux。
- **根因 2：Earpiece 原先复用 Headphone 的 `hw:0,0`**。ALSA UCM 的 PCM 兼容性检查要求同一 profile 内不同输出使用不同 `PlaybackPCM`，否则只能生成“Headphone 或 Earpiece”组合 profile。AFE 实际还有可用的 DL2 前端，因此并不需要把两者在 UI 层做成互斥 profile。
  - 修复：Earpiece 改走 `Playback_2`/`hw:0,2`，启用 `ADDA_DL_CH1 DL2_CH1` 与 `ADDA_DL_CH2 DL2_CH2`；Headphone 保持 `Playback_1`/`hw:0,0`/DL1，Speaker 保持 `Playback_3`/`hw:0,3`/DL3。三条 PCM 唯一后，UCM 生成单一 `HiFi` profile，同时暴露三个 sink。
- **物理路由服务**：`pecm30-audio-jack.service` 由 `pactl subscribe` 事件驱动，并以 30 秒超时重同步读取 `Headphone Jack`、`Headset Mic Jack`、默认 sink 和 `RUNNING` sink。它不在设备列表中隐藏任何输出，只负责：
  - Headphone：`Headphone Jack Switch=1`、`Earpiece Switch=0`、`HP Mux=Audio Playback`、`RCV Mux=Open`。
  - Earpiece：`Headphone Jack Switch=0`、`Earpiece Switch=1`、`HP Mux=Open`、`RCV Mux=Voice Playback`。
  - Speaker：`Speaker Switch=1`、`LOL Mux=Playback`；不选择 Speaker 时关闭。
  - 默认 sink 优先；若有应用显式播放到非默认 sink，则以 `RUNNING` 的 sink 覆盖默认选择。插拔只修改 default sink/source。
- **当前结果**：
  - `pactl` 只有一个可用 HiFi profile：`HiFi`，`sinks: 3, sources: 1`。
  - 三个 sink 为 `HiFi__Headphone__sink`（`hw:0,0`、2 声道）、`HiFi__Earpiece__sink`（`hw:0,2`、1 声道）、`HiFi__Speaker__sink`（`hw:0,3`、1 声道）；常驻 source 只有主麦 `HiFi__Mic__source`。
  - 插入耳麦时默认 sink 为 Headphone，路由服务把 `Headset Mic Switch`/`PGA_L_Mux` 打开并用 `pw-loopback` 创建 `HiFi__Headset__source`，随后将其设为默认 source；拔出后停止 loopback、销毁 Headset source，默认 source 回到主麦。
- **验证**：
  - 切换默认 sink 到 Earpiece、Speaker、Headphone，服务均在约 1 秒内设置正确 mux；DAPM 分别只点亮 `Earpiece: On`、`Speaker: On`、`Headphone Jack: On`。
  - 默认 Speaker 时显式向 Earpiece sink 播放，`Earpiece Switch=on`、`RCV Mux=Voice Playback`，DAPM 为 `Earpiece: On`；证明活动 sink 覆盖逻辑有效。
  - 听筒新 DL2 通路使用主麦声学回收确认：10% 音量、`-40 dBFS` 1 kHz 测试音，录音 RMS `-46.61 dBFS`，1 kHz 相对 900/1100 Hz 邻带 **+11.17 dB**；不是只有 DAPM/状态而无声音。
  - Speaker sink 走 `hw:0,3`/DL3；Headphone sink 走 `hw:0,0`/DL1；三者均可独立打开并进入 `RUNNING`。
  - 证据：`artifacts/audio-tests/ucm-all-sinks-experiment-20261123/`（枚举、默认切换、活动 sink 覆盖、听筒 DL2 声学回收）。
- **边界**：Headphone 与 Earpiece 的模拟端仍共用 ADDA CH1/2 之后的 HP/RCV mux，同一时刻只能选一个实际发声；这不影响它们在 KDE 中作为两个独立下拉项出现。Speaker 使用独立的 DL3，可与 Headphone 或 Earpiece 任一路同时发声。

### 4.3 2026-11-23 主麦常驻与耳机麦动态设备

- **硬件可行性**：MT6359 的 `PGA_L_Mux` 只有 `AIN0/AIN1`，`PGA_R_Mux` 可选 `AIN0/AIN2/AIN3`。因此耳机麦 `AIN1` 固定走左路，主麦 `AIN0` 改走右路，形成：
  - Headset Mic：`AIN1 -> PGA_L -> ADC_L -> ADDA_UL_CH1 -> UL1_CH1`
  - Main Mic：`AIN0 -> PGA_R -> ADC_R -> ADDA_UL_CH2 -> UL1_CH2`
- **双通道验证**：手工打开两路 MICBIAS/DCC、`MISO0_MUX=UL1_CH1`、`MISO1_MUX=UL1_CH2` 后，直接以 `hw:0,10` 录 2 声道；播放低电平 1 kHz 时两通道均有效，`ADC_L` RMS `-48.48 dBFS`、`ADC_R` RMS `-49.44 dBFS`。说明不是同路复制。
- **UCM 与动态 source**：UCM 的 `Mic` 设备声明 `CapturePCM "hw:0,10"`、`CaptureChannels 2`、`CaptureChannel0 1`、`CaptureChannelPos0 "FR"`，因此 `HiFi__Mic__source` 常驻且只取右通道。耳机麦不再作为 UCM 常驻设备；`Headset Mic Jack=on` 时，路由服务打开左通道路径并启动：
  `pw-loopback` 从 `alsa_input.hw_0_10` 的 `AUX0/FL` 取单声道，输出名为 `HiFi__Headset__source` 的虚拟 source。`Headset Mic Jack=off` 时停止该进程并销毁节点。
- **双通道证据**：早期手工打开两路 MICBIAS/DCC、`MISO0_MUX=UL1_CH1`、`MISO1_MUX=UL1_CH2` 后，以 `hw:0,10` 录 2 声道，`ADC_L` RMS `-48.48 dBFS`、`ADC_R` RMS `-49.44 dBFS`，证明左右通道不是同路复制。后续两个 `parec` 并行读取源时，耳机麦 RMS `-43.13 dBFS`、主麦 RMS `-40.21 dBFS`。证据见 `artifacts/audio-tests/dual-mic-split-20261123/` 与 `artifacts/audio-tests/all-independent-devices-20261123/`。
- **边界**：主麦常驻会占用右 ADC；耳机麦未插入时不存在 `HiFi__Headset__source`，因此不存在“无端口但仍显示”的残留设备。耳机麦仅在插入且 jack 检测为 `on` 时出现，拔出后默认 source 自动回到 Main Mic。动态 source 的清晰度仍以 §4.1 的 8 秒录音为准。
- **输出三设备边界**：Speaker、Headphone、Earpiece 现在分别使用 DL3、DL1、DL2 三条独立 PCM，并在单一 `HiFi` profile 中同时作为三个 sink 枚举。Headphone 与 Earpiece 的模拟端仍由 HP/RCV mux 二选一，因此同一时刻不会三路都实际发声；设备选择与 profile 不再互斥。Speaker 可与 Headphone 或 Earpiece 任一路同时发声。
