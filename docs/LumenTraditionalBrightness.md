# Lumen Screen Probe 与 Traditional FG 亮度差复现（2026-12-10）

本文记录修复前默认固定深度的复现。当前默认已改为共同缓存照明，变更与新结果见
[FinalGatherHitLighting.md](FinalGatherHitLighting.md)；下方历史数据未重写。

四个 reviewer 分别审查复现配置、能量计算、滤波/历史/AO、共同照明范围；在主 agent
完成 GPU 抓帧后，独立重算并交叉验证结论。审查基准是 `99bdfe93` 加当前未提交工作树，
包含历史上限默认 32 和三个对照控件。生产 Lumen shader SHA-256：
`75cd8a249d644220972762f6108369c0b2084e0f4dfc4b964f5998c2d506bb42`。

**已复现偏暗，且有多个来源。** Sponza 这个视角的主要差异是 Traditional 读取了
B 点缓存间接照明；有限天花板里约 4% 的暗差主要来自 irradiance atlas 阶段；
强光场景还有亮样本截断。AO 开启时会进一步降低间接光。没有找到多除一次 π 或
重复乘 albedo 的证据，也没有因此修改工作区算法。

## 复现配置与边界

- 后端 DDGI。SponzaLambert，320×180，相机 `(-9,1.6,0) → (8,2.5,0)`，
  focalLength 18、frameHeight 24。只开 Atrium Sun，强度 50；无环境光、无发光采样。
- 受控场景 160×120：albedo=.5 的 Lambert 地板、有限发光天花板，发光强度 1 / 20。
- 同一图结构和几何，固定相机、关闭动画。每个 case 独立预热 256 帧，再取 32 帧。
  分析线性 HDR，不使用显示后曝光估计能量。
- Traditional 强制全分辨率、仅 diffuse，避免将稀疏的原始 `GI.indirect` 同 Lumen
  的完整分辨率输出比较。这是诊断配置，不承诺等同用户默认半分辨率/镜面配置。
- Lumen 使用随机单探针、重建抖动开启、历史 32；AO on/off 分开测试。
- Traditional 的 `comparisonLighting=True` 不会启用 fixed-depth：
  `RTXGIDDGI.h::fixedDepthGather()` 仅涵盖 Lumen 和相应 RTDGI 路径。
- 另将 Traditional 的 DDGI volume 移至 `[10000,10010]^3`，令场景 B 点的
  `DDGIGetVolumeBlendWeight` 为 0，保留 A→B 射线和 B 点直接照明。
  这是 B 点缓存查询贡献的消融，不是另一种完整 DDGI，也不是严格相同的 B 点实现。
- 全程未计算 PT。另有工程在同机运行，未据此比较 GPU 性能或推断哪种算法更准确。

复现脚本：`tests/ddgi/lumen_traditional_brightness.py`。
测量脚本：`tests/ddgi/check_lumen_traditional_brightness.py`。
完整基线结果：`build/lsp-brightness-02/checked.json`。
第一次运行 01 在 float3 序列化处失败，修正后重跑 02；01 不计为完成实验。

## Sponza：缓存照明范围是该视角均值差的主要来源

32 帧平均，全图 56,888 个可见几何像素：

| 配置 | 间接光均值 | 相对原 Traditional |
|---|---:|---:|
| Traditional，正常 DDGI volume | 0.025955 | 100% |
| Traditional，B 点缓存查询为零 | 0.019186 | 73.92% |
| Lumen，AO off | 0.018830 | 72.55% |
| Lumen，AO on | 0.015936 | 61.40% |

移除 Traditional 的 B 点缓存贡献后，与 Lumen AO off 的均值差缩小约 95%，
两者余差约为无缓存 Traditional 的 1.86%。低直接光子集里，无缓存 Traditional
和 Lumen AO off 分别为 .016383 / .016450，差异还反向，说明没有全图固定的亮度比例。

源码路径：`UnifiedFinalGather.slang::finalGatherHitRadiance()` 的 DDGI 分支为
命中点 emission + direct + albedo×queryIrradiance/π；而
`comparisonHitRadiance()` 只计算 B 点 emission/direct，Lumen 不查询该缓存。
缓存贡献可能含额外反弹，也可能含 DDGI 近似误差、漏光，不能全称为真实多反弹。

五个 case 的位置图、法线图逐像素相同，直接光均值均为 .1175279755；其差小于
2e-11。原 Traditional / Lumen AO off 的原始完成色均值为 .143482 / .136358，
所以间接光低 27.45% 不意味着整张最终画面也低 27.45%。

AO on 相对 AO off 的间接光均值降低 15.37%，空间分布不均：像素比值中位数约 .971，
不是每个像素均降低 15%。末帧无兼容探针计数 179，占可见像素约 .315%；仅凭计数
无法确定其位置、亮度或 32 帧并集，不能将其视为整体暗差的主要解释。

对照图：`build/lsp-brightness-02/sponza-comparison.png`。
图中上排是最终累积输出（各路径历史策略不同），下排是 32 帧原始间接光均值，
每排内采用相同曝光；它用于复现，不用于图像质量排名。

## 低强度受控场景：irradiance atlas 阶段造成约 4% 暗差

中心 ROI，32 帧平均：

| 配置 | 间接光均值 |
|---|---:|
| Traditional | .276667 |
| Traditional，B 点缓存查询为零 | .276667 |
| Lumen，AO off | .265508 |
| Lumen，AO on | .265440 |
| Lumen，同一实际 SH 直接按像素法线求值 | .275843 |

前两者逐帧逐像素完全相同；AO 开关只改变约 .026%。无效探针为 0。
因此缓存、AO、缺失 probe 都不能解释这个 ROI 的约 4.03% 暗差。

隔离运行目录中，只替换 `lspSampleIrradiance()`，从同一 `gLspSH` 直接求值，
其余 tracing/scatter/spatial/temporal 保持，结果接近 Traditional。消融同时跳过
6×6 方向插值、R11G11B10 存储量化/dither、atlas 写入的非负截断；故 GPU 差值应称
整个 atlas 阶段的净影响，不能全部严格算给插值。

独立 CPU 面积积分则能单独说明方向插值机制。用 128×128 Gauss-Legendre 积分、
理想中心 probe、单位 radiance 天花板和 +Y 法线，得到 irradiance/π：

| 数学计算 | 值 |
|---|---:|
| 解析照明面积积分 | .554126424 |
| 同一辐射投影 SH3，直接在 +Y 求值 | .558590876 |
| 同一 SH3，经 6×6 atlas 双线性 | .537608906 |

方向插值相对同一 SH 低 3.756%；+Y 的 uv=(.5,1) 混合了偏离真实法线的邻近方向，
压低这个场景的照明峰值。两位 reviewer 独立复算一致，主 agent 的独立脚本也一致。
这个模型不含实际 tracing/scatter/spatial/temporal，不是实际 GPU 误差的逐项分解。
对应脚本 `tests/ddgi/lumen_irradiance_atlas_analysis.py`，结果
`build/lsp-brightness-atlas-math.json`。

UE `LumenScreenProbeGather.cpp:330–337` 默认 IrradianceFormat=1；
`LumenScreenProbeCommon.ush` 定义方向分辨率 6。
`LumenScreenProbeFiltering.usf::ScreenProbeConvertToIrradianceCS` 同样构造该方向图。
因此这是当前 UE 默认近似的质量/开销取舍，不是已确认的移植错误。

原受控黑墙使用 Standard 黑金属，Schlick 在掠射角并非严格零反射。另用黑色
PBRTDiffuse 墙重跑 Traditional / 无缓存 Traditional / Lumen，均值分别为
.276667 / .276667 / .265343，暗差仍约 4.09%。该材料混杂不能解释主要差异。

## 高强度场景：射线强度截断进一步减能

同一场景发光强度改为 20：

| 配置 | 间接光均值 |
|---|---:|
| Traditional | 5.533333 |
| Lumen，生产上限 10 | 4.928643 |
| Lumen，隔离诊断上限 1000 | 5.310354 |

提高上限后，结果与低强度 Lumen 值×20（5.310164）相差约 .0036%，基本恢复线性。
原截断在这个强度下相对未截断结果降低约 7.19%。剩余约 4% 的 atlas 相关暗差仍在。

`lspScatter()` 先乘方向面积权重，再按最大 RGB 截到 10；8×8 / 16×16 的样本权重
分别为 1 / .25，所以不是所有原始 radiance>10 的样本都同样触发。
UE `LumenScreenProbeFiltering.usf` 和 `GLumenScreenProbeGatherMaxRayIntensity=10`
具有同样策略。提高阈值也改变 fixed-point 量化尺度；本场景远低于诊断上限 1000，
上述近线性恢复说明新增暗差主要由截断造成，但不将它推广为其他场景的固定百分比。

## 审查结论与后续范围

- 两条 FG 的默认照明范围不同，是 Sponza 本视角主要差异；不应将缓存贡献统一当作误差或真值。
- 6×6 atlas 与亮样本截断确实造成场景相关能量损失，但均对应 UE 默认做法。
  UE 还提供直接 SH3 irradiance 格式，可作为后续质量对照项。
- AO 是独立差异；历史 32 在稳定输入下没有固定压暗因子。本次没有发现全局 π/albedo 归一化错误。
- 现象与幅度依赖场景、方向、亮度、后端；尚未收到用户具体场景配置，不能断言用户当前图中各项占比。
- 本轮只增加复现/分析脚本和报告。所有诊断 shader 替换仅发生在隔离运行目录，运行后已恢复；工作区和主运行目录的算法没有更改。

完整实验为 20 个 case，每个取 32 帧，共 640 组抓帧；没有 PT 预算消耗。
数据目录：`lsp-brightness-02`、`lsp-brightness-direct-sh-01`、
`lsp-brightness-no-clamp-01`、`lsp-brightness-pure-01`（均在 build）。
诊断 runner 保存在 `build/run_lsp_brightness_variants.py`，变体元数据在各目录的 variant.json。
