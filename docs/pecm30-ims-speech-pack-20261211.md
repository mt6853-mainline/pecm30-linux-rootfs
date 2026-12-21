# PECM30 原厂默认 Gen95 参数打包（2026-12-11）

## 当前进展

**已从原机 vendor XML 生成真实48 KiB参数，并与本机原厂ARM64打包函数逐字对照；仅本地构建，未投递MD。**
承接[USIP接入及原厂证据](pecm30-ims-speech-params-20261211.md)。
新增纯标准库离线编译器，不增加AT daemon、常驻服务或通话时的Python进程。

这完成的是 **vendor默认XML的选择和打包**，不是Android运行时覆盖配置、MD接受、IMS注册或通话验收。
没有读取 `/data/vendor/audiohal/audio_param` 的当前覆盖，也没有绕过MD ACK或用零参数假装完成。
完整IMS目标保持，注册/承载、speech info及call生命周期仍未完成。

## 原厂依据及格式

只使用上一阶段从原机vendor镜像提取并封存的XML和两个解析库：

- `libspeechparser_vendor.so`，SHA256 `6484e99e3c68e4b7f65273b50b767a9537760ce4c5c246118c260c2ff08660c6`。
- `libaudio_param_parser-vnd.so`，SHA256 `3f2888e22d1418db6fe32c6ba6cfc9eed5065464bb22aa0f5d476e522313f634`。

IDA原文确认：

| 位置 | 依据 |
| --- | --- |
| speech parser `0x5154` | 全局初始化确立类别和参数字段顺序 |
| `0x75c8` | 完整48 KiB打包、固定network区偏移及尾部标记 |
| `0x5cac` | ushort计数/数据编码，DMNR预留空间，不对DSP系数重复做浮点计算 |
| `0x65ec` / `0x3008` | Android输出设备/feature至语音profile的选择及名称表 |
| `0x5c00` | NbQuality仅对mode_para[5]置bit15 |
| app parser `0x20084` | 按类别顺序、组合长度递减的子集匹配及同长度优先级 |
| app parser `0x31cb0` | 请求中的类别值先按descriptor顺序规范化 |

编译器读取 Speech、SpeechDMNR、SpeechGeneral、SpeechMagiClarity、SpeechNetwork的XML和descriptor，
共11个输入文件，逐一保留SHA256。匹配是具体路径优先、再按原厂顺序尝试子集，最后默认空路径；
不是“任意包含相同词即可”或按XML最后出现的路径覆盖。
仅处理当前已确认的Gen95/MDVERSION `0x3000`、XML3.0及固定ushort字段长度。
不支持的版本、场景、路径、类型、长度、数值或缺失字段直接拒绝。

48 KiB容器的四个section头为 `[1, tag, 0x1010, 0, ...]`：

| 偏移 | 内容 |
| --- | --- |
| `0..3071` | 原厂规定的容器前导零，不是USIP private区 |
| `3072` | common头；parser counter、输出设备和音量索引 |
| `3216` | DMNR头；NB/WB/SWB各含Handset/MagiConference，合计六组原厂系数 |
| `6152` | MagiClarity头及shape_rx_fir_para |
| `6302` | Speech头；后续按原厂八个network位置排布 |
| `19456` / `35840` | 第三个/第六个network位置的固定起点 |
| `48800` | `0x0A0A`末尾标记，容器总长49152字节 |

当前vendor的SpeechNetwork只有GSM别名且support=`0xFFF`，原厂会把八个位置都映射到它。
编译器和原厂实跑结果一致，没有擅自把其中的tag改成VoLTE/NR；这不意味着只能使用2G。
实际网络能力及IMS注册不能从这张参数别名表推断。

## 纠正的feature解释

首次完整对照发现：**feature bit0x20在普通扬声器路径选择的是profile16 `Handsfree_SV`（超音量），不是profile6 `MagiConference`。**
本机XML声明 `SPH_PARAM_SV=no`，因此撤销了初版错误的“双麦克风路径”映射，没有通过开启loopback或改原厂feature来凑对照。
新增真实原厂函数回归确认普通speaker为profile2、0x20为profile16。
DMNR中的Handset/MagiConference六组系数仍全部打包，没有删除双麦克风参数。

当前可直接对应正常物理路径的参数库为：

- `Normal`：机身麦克风、听筒。
- `Handsfree`：机身麦克风、扬声器。
- `4_pole_Headset`：耳机麦克风及耳机输出。
- `3_pole_Headset`：机身麦克风及无麦耳机输出。

每条路径含原厂音量索引0..6，共28份blob。它们不是已验证的Linux音量/静音行为；
后续控制器仍需把实际路由、增益、静音及codec状态正确接上。

## 本地实现与产物

`scripts/pecm30-speech-params.py` 提供 `ParameterCompiler`、单份编译和完整参数库构建：

```sh
python3 scripts/pecm30-speech-params.py --all-profiles --output out/pecm30-speech-params-new
```

只允许输出到工作区 `out/` 下的新目录，不覆盖已有目录。先成功编译全部请求再建立参数库，
拒绝不完整输入；目录700、库内文件600。每份metadata记录输入SHA、实际匹配的param_id/path、
MDVERSION、profile/scene/volume/feature/counter及输出SHA，明确标记vendor-default、未收集运行时覆盖和未部署。

已生成：`out/pecm30-ims-speech-pack-20261211/profiles-v1/`，含28个二进制、28份metadata及整库manifest。
`package.json` SHA256：`4ef8beabc0a30527a7b82c61c99d6162ab42d3bff604048656da64fee6055ad3`。
听筒volume3 blob SHA256：`7b22dd7f279c33ad1f5940a0ff3ea755ea59e1b36eb17338c568cff1337b620d`。

没有改变上一阶段caca模块、v22冷包或任何运行文件。参数库不是已安装的音频/IMS整包，
不能直接塞进旧包重标pin，也没有在当前faulted会话写入共享内存。

## 验证范围

`python3 scripts/test-pecm30-speech-params.py` 的10项测试包括：

- 4条物理路径×7个音量索引，逐字比较完整49152字节，而不只检查头或哈希格式。
- App1/App2场景、NbQuality、parser counter边界与原厂实跑对照；counter不是MD ACK或呼叫事务号。
- 改动真实XML系数后，原厂及本地输出同步改变，源哈希同步变化；不是冻结一份黄金blob复用。
- 拒绝未知profile/场景/版本、坏长度/数值、外部实体声明及不完整参数库，已有输出不可覆盖。
- 原厂函数证明0x20不是MagiConference；整库精确28条inventory、56文件哈希和私有权限。
- 四条路径的真实生成blob经过实际USIP C core复制及回到区首，private区不变；没有伪造published/MD接受。

`scripts/tests/pecm30-speech-parser-reference.py` 在Unicorn中执行原机打包器、字段复制和原厂app parser的真实子集遍历。
两个二进制均按SHA固定。模型用typed XML fixture提供appOps对象、字段值及精确键查询，
替代libxml/Android对象服务、分配、日志和属性I/O；**没有完整执行Android XML加载、feature过滤/alias服务或运行时覆盖栈**。
因此这些对照支持当前原厂默认输入及容器格式，不能宣称与Android实时生效的所有校准完全一致。

仿真最初暴露Android APS2重定位遗漏，已按AOSP官方linker算法补全；GOT地址与IDA核对，
未把全零GOT或缺失指针手动冒充正确运行。首次section头字节及0x20映射错误也均由完整对照抓出，失败日志保留。
不忽略未知外部调用来制造成功。AOSP仅用作本地测试装载器参考，不是新增手机运行依赖。

USIP7项、端口8项/20组实际C、旧CCCI6项、协议11项及AFE3项/4组C回归通过。
没有实机SMP/MD参数接受或音频业务验收，也没有因跳过业务测试而标记完整IMS成功。

## 现场及下一阶段

固定serial `PECM30TEST000001`的手机仍为原boot/v19、MM106065/MUX2877及原双租约；
IMS未注册、配置/承载faulted、通知busy=1。仅只读核对，不启停服务、重启、加载模块或切USB角色。
本轮没有AT/音频握手、短信、通话、播放声音、普通数据或IMS连接测试。

下一阶段：把实际参数回执接进128字节speech info，继续MD ACK/call/on/off正常收尾、
增益/静音及VoiceCall UCM；确认运行时覆盖/校准来源后再决定是否替换vendor默认参数。
运营商IMS注册及58口传输验收仍需新的受控启动窗口；本轮不复用旧单次冷恢复许可。

证据：`artifacts/pecm30-ims-speech-pack-20261211/`，目录700/文件600。
包含新的IDA数据库/原文、AOSP装载器原文、失败及通过日志、首次差量blob、参数库身份/源快照和只读现场记录；长期资料不使用 `/tmp`。
