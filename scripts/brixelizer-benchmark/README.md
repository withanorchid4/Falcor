# Brixelizer 光线步进历史归档

参考 [AMD FidelityFX SDK v1.1.4 的 FfxBrixelizerTraverseRaw](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/v1.1.4/sdk/include/FidelityFX/gpu/brixelizer/ffx_brixelizer_trace_ops.h)，移植为 WGSL：16 / 4 / 1 砖块层级、紧致 AABB 跳空、砖块内 SDF marching。底层节点用 30 bit 保存 AABB，每个砖块用 18 bit 保存 AABB，R8 atlas 使用硬件三线性采样。

这是**追踪方案的适配移植**，不是 AMD Brixelizer GI 的完整集成。原版级联、64³ 环绕索引、wave 选择、距离场生成、动态更新和 GI 着色不在实验范围内，不能将本结果称为 AMD 原版运行性能。

## 隔离方式

- 新代码全部位于本目录，不注册进现有 `traversal_schemes.py`，不修改既有 shader、驱动或场景。
- 仅通过薄适配层复用 `scripts/sdf-benchmark/` 的场景加载、GPU 体素化/JFA 和相机参数替换。
- 输出放在忽略的 `build/brixelizer-comparison/<scene>/cell-<size>/`。

## 为公平比较做的适配

- 用同一份 Godot 风格 R8 距离场。每砖块 8³ 样本覆盖 7³ 个细网格间隔，相邻砖块共享边界样本；atlas 中距离字节与原场完全相同。没有重新量化或降低分辨率。
- AABB 包含所有非正样本完整的三线性支撑域，避免仅按占用中心生成包围盒导致漏交。中层 AABB 按 AMD 方式量化为每轴 5 bit，并向外取整。
- 单层、完整覆盖场景包围盒，格子大小按世界单位设置，不裁剪到相机附近。
- 保留原 SDF 基线的三线性插值、`d < 0.05` 命中条件和 `t += d * cell` 步长。AMD 原版距离编码、epsilon 并未照搬到这个不同的输入场上。
- 正式适配版上限为每条光线 512 次 SDF 采样、4096 次层级访问；单独测试原版块内 8 步限制的影响。原版跨级联使用的 32 次外层预算未用于单层全场景实验。
- atlas 采用编译期已知的 2 的幂尺寸，砖块地址在进入块时计算，避免每次采样做整数除法。

## 已退役，仅历史归档（2026-12-01）

本目录为旧单体积 adapter 的历史源码和许可归档，不是当前实现。`benchmark.py` 在导入前即报错退出，不可运行。WGSL 仅作来源/旧结果审计，不被当前插件引用。历史报告、数据和离线 `summarize.py` 保留；如需历史复现，请检出相应历史版本，不应在当前工作树启用旧实现。当前使用 Falcor 的 `amd-brixelizer-native` 或 `aabb-roma-brick-snap16`。

## 验证与计时边界

- 空场、平面、正负方向、轴平行、体外/体内起点检查。
- 每场景随机抽查 8192 个 atlas 字节，验证共享边界/尾部钳制映射。
- 正式计时使用硬件三线性采样。不同纹理坐标归一化可使极少数掠射线走向不同的命中，因此记录命中率、深度差及预算耗尽，不能声称与 SDF 逐射线完全相同。
- 额外不计时运行两次**相同全局权重的手工三线性采样**，要求密集场与 atlas 的命中/深度一致，排除打包和寻址错误。该检查不取代硬件采样差异记录。
- 构建时间分别记录原距离场生成、额外的稀疏结构/atlas 构建。后者包含 atlas buffer→texture 拷贝与 GPU 同步；不包含 CPU 分配、首次砖块计数回读和编译，因此不是端到端初始化耗时，也不是 AMD 原生构建耗时。
- 生成和追踪时间分开，追踪不含生成、编译、回读和图片保存。完整原始样本、验证和限制在 `results.json`。

上游许可见 [LICENSE-AMD.txt](LICENSE-AMD.txt)。
