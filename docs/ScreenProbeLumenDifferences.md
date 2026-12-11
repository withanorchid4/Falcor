# 当前 Screen Probe 与 UE Lumen 的差异清单

本轮按用户要求只读检查，不修改渲染代码，不运行新的 GPU 实验。4 个 reviewer 分别
检查采样、方向滤波/重建、时间/AO、照明/主机调度，并交叉确认重要结论。
“确认差异”指源码行为不同，不等于已经证明其导致画质或性能退化。

基准：Falcor HEAD `99bdfe9361feb7c467422d5b49bbe497c38bf65b` 加当前未提交工作树；
UE `C:/workspace/UnrealSource/UE5.9` HEAD `e284b862836b541ab5957e2f1bc82c957e964d49`。
29 个 UE 源文件摘要与清单全部一致。审查前后关键本地文件摘要不变：

| 文件 | SHA-256 |
|---|---|
| LumenScreenProbeGather.slang | `2cb6cf4fc755e849f825cb204bf3d7ee5730d93c8e37b8d750d3f0b1d76b8ccb` |
| LumenScreenProbeGather.cpp | `b9ca3c50272201e9e624fd83a0106ec85a42dcdb83ba22abdc7cea3c066f620e` |
| UnifiedFinalGather.slang | `b7a9456cfcea0fc5ce7436125d6fd2c4511023494b9e9704951d8fa5e3233e44` |
| RTXGIDDGI.cpp | `38b769530521c7135cc3adf6719327865dee677269cb933eca376ad2440e40a2` |
| RTXGIDDGI.h | `e003bf25da42423e7a0ff76c533eb2b624bc8b4605d194f5d45594ed98191e9d` |

## 优先供用户判断的行为差异

### D01　单面背面的缓存照明规则不一致

- 当前 CommonCache 的 DDGI 分支没有在 B 点拒绝单面背面，仍能合成
  `albedo * queryIrradiance / pi`。即使直接 BSDF 为零，只要该位置的缓存非零，结果也可为正。
- WC/SHaRC 的共同入口有朝向检查；Kajiya Cache 共同入口会强制双面。FixedDepth 明确拒绝单面背面。
- UE 默认自相交处理完成后，剩余单面背面返回黑色。
- **影响**：薄墙、反向面或封闭空间中可能出现额外亮度/漏光，且后端间表现不同。
  这是共同 Traditional 入口继承来的规则，不是只属于 Lumen 的一段代码。
- **状态**：两位 reviewer 交叉确认了代码与非零代数反例，尚无此条件的 GPU 夹层复现。
  若选择修，应先确定所有 FG/后端的共同单面、双面策略，避免只改单侧。
- 证据：[本地共同入口](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang:101)、
  [DDGI 合成](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang:203)、
  [UE 剩余背面处理](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenHardwareRayTracingCommon.ush:1053)。

### D02　缺少 UE 的有限近距离自相交处理

- 本地使用 `computeRayOrigin` 的数值自适应法线偏移、`TMin=0` 和 `RAY_FLAG_NONE`。
- UE 根据硬件选择 any-hit 或 retrace；Hit Lighting 会把对应 any-hit 模式改为重追。
  默认跳过距离为单面背面 5 cm、双面 1 cm，处理首个近距命中，并不是永久忽略所有背面。
- **影响**：近薄墙、法线偏移与实际三角形不一致等条件下可能自遮挡或漏光；重追也增加成本。
- **状态**：确认缺少该分支，当前场景影响需 GPU 用例；此项此前经讨论暂保留。
- 证据：[本地 trace](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/LumenScreenProbeGather.slang:393)、
  [UE 模式选择](C:/workspace/UnrealSource/UE5.9/Engine/Source/Runtime/Renderer/Private/Lumen/LumenHardwareRayTracingCommon.cpp:136)、
  [UE 距离默认值](C:/workspace/UnrealSource/UE5.9/Engine/Source/Runtime/Renderer/Private/Lumen/LumenHardwareRayTracingMaterials.cpp:24)、
  [UE 重追](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenHardwareRayTracingCommon.ush:1026)。

### D03　射线强度上限 10 所处的曝光空间不同

- UE 在写 TraceRadiance 前乘 `View.PreExposure`；之后的强度上限 10 作用于预曝光空间。
- 本地没有 UE 预曝光体系，直接在线性 HDR 上按 10 截断；工厂关闭显示自动曝光。
- **影响**：相同数值 10 不一定对应相同物理亮度阈值，高 HDR 场景可能有不同的减能/亮斑取舍。
  这不等于任何场景都漏乘曝光；曝光和单位相匹配时也可能一致。
- **状态**：确认适配差异。本地旧强光实验已确认提高上限能恢复能量，但没有与原版 UE 做曝光 A/B。
  若选择处理，应定义场景亮度/曝光单位，并将阈值配置化或按曝光转换。
- 证据：[本地 scatter](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/LumenScreenProbeGather.slang:510)、
  [UE 预曝光](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenScreenProbeHardwareRayTracing.usf:215)、
  [UE 截断](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenScreenProbeFiltering.usf:77)。

### D04　历史拒绝缺少视角和蓝噪声修正

- 本地固定使用 1% 相对深度阈值。UE 的基值同为 1%，再乘蓝噪声范围 [.5,1.5]，
  并除 `lerp(.1,1,saturate(NoV))`；极掠射角约可到 5–15%。
- **影响**：本地斜视移动时可能更频繁丢历史而闪烁；照搬放宽也可能增加遮挡边缘拖影，
  UE 源码注释同样说明了这一风险。
- **状态**：确认公式差异，影响尚需同视角 A/B。此前用户选择暂保留固定门限，不自动更改。
- 证据：[本地验证](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/LumenScreenProbeGather.slang:273)、
  [UE 验证](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/StochasticLighting/StochasticLightingTileClassification.usf:861)。

### D05　没有同等的显式 camera-cut / previous-transform-reset 信号

- UE 在 `bCameraCut` 或 `bPrevTransformsReset` 时丢弃屏幕 GI/AO 与 probe importance 历史。
- 本地处理 CameraSwitched、场景替换等事件，并提供 `pass.reset()`；但同一个 camera
  的瞬移没有独立 cut 标志，主要依赖重投影出屏和深度测试自然拒绝。
- **影响**：切镜后新旧内容恰好通过深度测试时可能混入旧历史；并非所有大移动都会出错。
- **状态**：确认事件接口差异，尚无针对性动态 GPU 复现。更稳妥的候选是接入显式 cut/reset，
  而不是按任意大位移无条件清空历史。
- 证据：[本地事件](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.cpp:696)、
  [UE 屏幕历史](C:/workspace/UnrealSource/UE5.9/Engine/Source/Runtime/Renderer/Private/Lumen/LumenScreenProbeGather.cpp:2446)、
  [UE probe 历史](C:/workspace/UnrealSource/UE5.9/Engine/Source/Runtime/Renderer/Private/Lumen/LumenScreenProbeImportanceSampling.cpp:367)。

### D06　所接后端的 miss fallback 与 UE pass 体系不同

- 当前 WC/SHaRC cache miss 只计算 B 点自发光和解析灯，不采样发光三角形或环境直接光。
  DDGI fallback 使用 `evaluateDirect`，Kajiya Cache 又有自己的局部 fallback。
- UE 根据 Surface Cache、Hit Lighting、近/远场等 pass 决定后续动作，不能简单断言
  “UE 所有 miss 都会补全部 NEE”。
- **影响**：以面光/环境为主且缓存冷启动、缺失或失效时，本地后端间可能出现额外亮度差。
- **状态**：本地分支已确认，尚未构造固定 miss 的灯源 A/B。它属于缓存集成策略；若选择修，
  应同步所有 FG 的共同入口并验证不会与缓存已有直接光重复合成。
- 证据：[本地 fallback](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang:42)、
  [共同消费](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang:117)、
  [UE 分支](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenScreenProbeHardwareRayTracing.usf:183)。

### D07　历史上限恰为 3 时的 disocclusion 边界不一致

- 本地 `lspHistoryFrameCount` 返回加权历史帧数+1，直接判断 `<4`；UE 先按当前历史上限截断。
- 上限=3 且有效历史满 3 帧时，本地得到 4，不再判新显露；UE 得到 3，继续放宽空间滤波角度。
- **影响**：这个设置下滤波强度和噪声/漏光可能不同。上限 1/2 虽帧数不同但布尔判断相同；
  上限≥4 也不因此翻转判断，当前默认 32 不受影响。
- **状态**：明确的小范围源码偏差，三位 reviewer 交叉确认，修复风险相对小；本轮未改。
- 证据：[本地帧数](C:/workspace/1116GitFalcor/Falcor/Source/RenderPasses/RTXGIDDGI/LumenScreenProbeGather.slang:279)、
  [UE 截断](C:/workspace/UnrealSource/UE5.9/Engine/Shaders/Private/Lumen/LumenScreenProbeGatherScreenData.usf:166)。

## 采样、AO、精度和性能差异

| 编号 | 本地与 UE 的差别 | 实际含义与证据 |
|---|---|---|
| D08 蓝噪声 | 本地随机选 probe 用 Vec2.x 的 frame+32；UE 用独立 scalar LUT，与 Vec2 使用相同 jitter index。 | 确认序列/相关性不同，未证明更闪或更暗。见本地 shader:617,633；UE Gather.usf:1177,1236，BlueNoise.ush:13–25。可做独立 LUT 的噪声 A/B。 |
| D09 AO 管线 | 本地选硬件 AO：2×2 四相位选点、4 rays、几何约束双线性上采样，在全分辨率结果上做3×3 temporal clamp。UE 默认硬件 AO CVar为0；硬件分支也用其 StochasticLighting 下采样/分类和随机重建，clamp基于半分辨率源。 | 已约定的硬 RT 分支与几何/重建适配；跨边缘和时间表现可能不同，未量化优劣。UE质量档还可选4/8/16 rays，本地固定4。见本地 shader:428–477,690–698；UE HW AO.usf:47–60、Temporal.usf:224–280,360–386；BentNormal.cpp:479–488。 |
| D10 资源精度 | 本地 radiance/trace/方向历史多为 FP32、线性距离；BRDF SH 每 probe 是9个float4=144B，UE是9个R16F=18B。UE方向滤波目标默认R11G11B10并逐pass量化，历史帧/fast也压缩；本地历史FP32。 | 内存、带宽、量化噪声不同，不应直接认为本地质量更差。可先单独评估浮点布局冗余，再讨论半精度。见本地 cpp:61–78；UE ImportanceSampling.cpp:283–314、Filtering.cpp:453–455、Lumen.cpp:45–50,112–125。 |
| D11 SH 归约 | 本地9个lane各循环64项；UE设备支持时默认wave归约，另有非wave fallback。 | 确认实现不同，可能影响占用率/带宽；必须profile后才能说本地更慢。见本地 shader:560–573；UE Filtering.usf:657–695、Filtering.cpp:678–694。 |
| D12 RT 调度 | 本地按最大capacity×64启动raygen，再对非active probe提前退出；UE压实待追踪任务并间接调度。 | 不增加实际TraceRay数量，但可能增加空lane和调度开销；Falcor当前Scene::raytrace没有对应indirect接口。见本地 cpp:174、shader:379–382；UE Tracing.cpp:266–330、HW tracing.usf:32–34。 |
| D13 重建坐标 | 本地使用浮点抖动坐标并在屏边saturate双线性因子；UE先转整数屏幕坐标，未做同样的saturate。 | 普通区域有不足一像素的权重差；屏边限制是已知防负权重外推的适配，不宜直接删掉。见本地 shader:128–130；UE Gather.usf:160–164。 |
| D14 irradiance格式选项 | 本地仅6×6 OCT；UE默认也是该格式，但还支持直接SH3格式。 | 不是默认不忠实；属于缺少原生质量选项。此前GPU消融已表明该格式选择对特定照明峰值有影响，可独立开放，需评估开销。UE Gather.cpp:330–337,527–536。 |

## 已接受的参数与范围差异

- **D15，历史默认 32**：UE基准默认10，还会按 LightingUpdateSpeed 缩放；本地1–64可调，
  默认32由用户实测后明确选择。更稳与响应速度的取舍，建议作为已接受差异保留。
  本地 RTXGIDDGI.h:139；UE Gather.cpp:227,570–574。
- **D16，质量/预算固定**：本地锁定16像素间距、8×8 tracing、64 rays、0.5倍adaptive容量。
  这组基础值对应原版常用配置，但UE还按FinalGatherQuality调整方向分辨率4–16、间距等，
  本地没有完整质量档映射。固定预算是先前比较约定，不自动列为错误。
- **D17，场景追踪/缓存体系不同**：UE有Screen Traces、世界Radiance Cache、Surface Cache/
  Hit Lighting及近/远场组合，基础CVar默认请求开启Screen Traces与Radiance Cache，
  实际执行仍受平台、视图和路径条件影响。本地纯三角形硬RT、TMax固定1e4 world units，
  默认CommonCache使用本项目所选后端；FixedDepth才不读外部间接光。不是完整UE缓存体系。
  省略屏幕追踪和世界Radiance Cache属于既定约定；不要恢复为“Lumen永远只读直接光”的旧结论。
- **D18，渲染器配套/材质范围**：没有完整移植Substrate多closure、头发、植被背面、透射、
  Lumen Reflections、所有短程GI排列及整个TAA/TSR后处理。当前图为Center GBuffer加本地后处理，
  不能把最终图像稳定性逐项等同原生UE整条渲染链。这些是范围边界，不是建议本次全部补齐。
- **D19，单位与投影支持范围**：米制透视条件下，本地AO的.001/.0001偏移及5/10m抖动深度
  对应UE厘米换算，没有发现常规透视偏移公式错误。USD importer明确按米转换；手写场景等
  仍需核验实际单位。UE还有正交专用AO距离/偏移，本地用透视式公式；Falcor Camera有正交
  矩阵分支，但当前GBufferRT/FG整条正交支持未验证，先作为支持范围问题，不称默认透视回归。

## 本轮没有重新报告为错误的项目

之前修过的 BRDF 邻域深度分母、uniform末tile身份、零权重fast邻居、AO方向/遮蔽度
混合等已按当前版本核对，本轮没有将其当成仍未修复的问题。
6×6 OCT、3次方向空间滤波、原版默认关闭的probe temporal、默认后合成标量AO均不能
仅因存在近似就称为移植错误。移动判定的“速度模之差”也与 UE 默认
`VELOCITY_IS_ACCURATE=0` 分支一致，不应误改成另一个未启用排列。

建议用户先决定 D01/D02 的共同命中语义、D03 的亮度/曝光约定，再决定是否对 D04/D05
做动态复现。D07是低影响的确定边界差异；D08–D14更适合独立A/B或profile后选择。
本轮未进行任何修复、提交或新增GPU实验；已有亮度实验仅作为背景证据，不代替新差异的验证。
