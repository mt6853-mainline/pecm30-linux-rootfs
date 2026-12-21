# PECM30 AFBC alpha 异常的本地修复（2026-11-03）

已定位并修复 Mesa 24.3.0 的 shader key 初始化错误。本地编译与描述符重放
通过；后续已完成真机回归，19 轮共 933888 个像素全部匹配，见
[AFBC 真机复测记录](pecm30-afbc-hardware-test-20261103.md)。
下文保留本地修复阶段的实验和当时待测镜像说明。

## 根因与数值对应

此前 AFBC 路径偶尔把所有像素的 alpha 从 255 变为 16，而 RGB 正确。
关闭 AFBC 时不经过该 GPU 解压读回流程，因此避开了触发点。

`pan_context.h` 中 `struct panfrost_shader_key` 包含一个 union：第一个成员
`vs_is_xfb` 为 1 字节 bool，另一个成员 `fs` 为 44 字节片元着色器参数。
旧代码在两个位置使用 `struct panfrost_shader_key key = {0};`。

[GCC 15 变更说明](https://gcc.gnu.org/gcc-15/changes.html) 明确指出，自动存储期
union 的 `{0}` 不再保证清零整个 union，只初始化第一个成员。本项目使用
AArch64 GCC 16.2.0。旧目标文件的反汇编确认，这里只生成一条单字节清零
指令，其余 43 字节可保留栈内容；其中包括 `fs.line_smooth`。

AFBC 读回使用内部 blit shader。残留的 `line_smooth` 会让它随机加入线条
平滑逻辑，虽然实际绘制的是三角形，硬件仍按单采样运行。该逻辑为：

```text
alpha_out = alpha_src × popcount(sample_coverage) / 16
单采样：255 × 1 / 16 = 15.9375，量化为 16
```

这与之前保存的完整 RGBA 数据逐项对应。本地旧库重放产生两种读回 shader，
异常版本确实多出了 `POPCOUNT.i32`、常量 `0x3d800000`（1/16）以及对 alpha
的乘法。原始绘制 shader 相同，差异位于读回 shader。

因此，之前按 AFBC 开关归类的异常，已找到 Mesa 软件初始化错误作为触发
原因；目前没有依据认定这台机器的 AFBC 压缩硬件损坏。

## 补丁

`scripts/patches/mesa-24.3.0-panfrost-shader-key-init.patch` 在变体选择和默认
预编译两个位置改为显式 `memset(&key, 0, sizeof(key))`，初始化整个对象。
没有修改像素预期值、压缩格式、GPU ID、时钟、电压或内核 AFBC 能力。
上游许可证与版权保持原样。

补丁接入 `scripts/build-pecm30-mesa.py`，可重复应用，并将补丁及 SHA-256
放入运行时源码材料和 manifest。已在固定哈希的原始 Mesa 压缩包上验证
`patch --fuzz=0` 可直接应用，结果与当前源码一致。

补丁 SHA-256：
`62d9472aeef2ff716782fa0874e0e1759e8d4caee6f181586bdf05d525e7f407`。

## 本地回归结果

`scripts/test-pecm30-afbc-key.py` 提取真实 Mesa 的 enum、两个 key 类型和两个
初始化语句，用 AArch64 编译器构建后通过 QEMU 执行，并提前填充栈空间。

| 代码/编译设置 | 两个位置的结果 |
| --- | --- |
| 原始代码，GCC 默认 union 初始化行为 | 各残留 43 字节；line_smooth 原始字节为 165 |
| 原始代码，`-fzero-init-padding-bits=all` 对照 | 44 字节全部为 0 |
| 修复代码，GCC 默认行为 | 44 字节全部为 0 |

仅对照测试使用全局编译选项，实际修复采用局部源码补丁。

```sh
python3 scripts/test-pecm30-afbc-key.py
python3 scripts/replay-pecm30-afbc.py \
    --output out/mesa-panfrost/afbc-replay-next
```

第二条命令需要已构建的 `build-shim/.../libpanfrost_noop_drm_shim.so`。
该独立构建目录使用与主 Mesa 相同的 cross file、prefix、禁用平台/软件驱动
选项，额外设置 `-Dtools=drm-shim`；构建命令可见下节。

`replay-pecm30-afbc.py` 在 QEMU 中通过 Mesa 的 no-op DRM shim 生成实际
Panfrost 命令流，直接执行 verifier，不经过默认 noafbc wrapper。每轮检查
渲染目标为 AFBC、读回源也为 AFBC、两端均为 R8G8B8A8。

- 正式对照 16 次旧库重放：4 次错误加入线条平滑，共两种 shader。
- 同样 16 次修复库重放：0 次错误平滑，全部生成同一种正确 shader。
- 修复前已独立重放 12 次，修复后也已独立重放 16 次，结论一致。
- 完整 runtime builder、QEMU loader、shell 语法和 runtime 文件哈希检查通过。

**no-op shim 不执行 GPU 作业。** verifier 因读到未渲染的全零像素而返回 1，
重放脚本会确认该失败，不能将它记为像素校验 PASS。这里通过的是 CPU
初始化、编译和命令描述符回归，真机 AFBC 渲染仍待验证。

日志在 `out/mesa-panfrost/afbc-local-fix/`，包括 `key-regression.log`、
`replay-baseline/summary.json`、`replay-fixed/summary.json` 和原始反汇编。
新库及补丁的逐文件哈希在 `out/mesa-panfrost/runtime-manifest.json`。

## 独立 shim 构建

这是本地测试工具，不合入手机运行时，也不会执行手机操作：

```sh
meson setup out/mesa-panfrost/build-shim \
    out/mesa-panfrost/sources/mesa-24.3.0 \
    --cross-file out/mesa-panfrost/aarch64.ini \
    --prefix /opt/pecm30-gpu --libdir lib --buildtype release \
    -Dauto_features=disabled -Dplatforms=[] -Dvulkan-drivers=[] \
    -Dgallium-drivers=panfrost -Dgles1=disabled -Dgles2=enabled \
    -Dgbm=enabled -Degl=enabled -Dglx=disabled -Dglvnd=disabled \
    -Dshared-glapi=enabled -Dopengl=false -Dllvm=disabled \
    -Dvideo-codecs=[] -Dbuild-tests=false -Dtools=drm-shim
ninja -C out/mesa-panfrost/build-shim \
    src/panfrost/drm-shim/libpanfrost_noop_drm_shim.so
```

## 待测镜像与验证边界

已打包 `out/device-tests/20261103-gpu/ram-03-afbc-key-fix/boot.img`，SHA-256：
`0059a3ef017bf3156c3193b171ed19ebaf9f0208d26284644a47d63323f1b9b5`。
包含修复后的 Mesa，实际 cpio 中全部运行时文件哈希已核验；内核与四个 GPU
模块逐字节等同上一轮实测版本。硬件看门狗仍在用户态启动 360 秒后停止喂狗。

此镜像仅用于 RAM 临时启动。常规 `artifacts/boot-mainline.img` 保持原哈希，
GPU 未默认启用；原生面板只保留标称 60/90 Hz。

新的 wrapper 暂保留 `noafbc` 默认值，等待真机验证后再决定移除。真机复测
应先确认看门狗运行并加载 GPU 模块，再显式启用压缩：

```sh
cd /tmp
PAN_MESA_DEBUG= /opt/pecm30-gpu/bin/pecm30-gpu-render-run
PAN_MESA_DEBUG=trace /opt/pecm30-gpu/bin/pecm30-gpu-render-run
```

需要重复开启 AFBC 的完整 RGBA 校验，并保留全部 trace 文件（包括读回
shader 所在的 `.0001`）、运行时挂起/恢复和原生 90 Hz 并行结果。
机器可读候选状态为 `ram-03-afbc-key-fix/validation-state.json`。
