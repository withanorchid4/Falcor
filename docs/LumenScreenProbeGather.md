# 第四种 Final Gather：Lumen Screen Probe Gather

2026-12-10 的四 agent 源码交叉审查、修复和保留风险见
[LumenScreenProbeAudit.md](LumenScreenProbeAudit.md)。下方早期 GPU 数字对应当时版本。
后续共同缓存照明的实现、兼容规则及验证见 [FinalGatherHitLighting.md](FinalGatherHitLighting.md)。

第四种 FG 的界面有三项独立对照控制，切换会清除其 GI 历史。按静止闪烁实测反馈，历史上限默认改为 32；另两项保留原默认值：

| 控件 | 默认 | 对照用途 |
|---|---|---|
| Four-probe interpolation | 关闭 | 开启后按权重混合四个探针，替代随机单探针；不增加射线，但增加纹理读取。 |
| Reconstruction jitter | 开启 | 仅控制全分辨率重建位置抖动；不冻结探针布点或射线序列。 |
| Temporal history frames | 32 | 可设 1–64；更大值减少波动，也可能延缓光照响应和增加拖影。 |

对应脚本属性为 `lumenScreenProbeStochasticInterpolation`（与四探针控件取反）、
`lumenScreenProbeReconstructionJitter`、`lumenScreenProbeTemporalMaxFrames`。
需要对照原版历史长度时，可将历史上限手动改回 10。
控件回归：`build/lsp-controls-01/checked.json` 的 13 组抓帧通过，覆盖独立切换、
历史重置、FG 切回和属性保留；候选射线预算不变。合成 GPU 用例验证了历史上限 32。
这些检查确认控件生效，不作为任意场景闪烁改善的结论。主程序已更新，已有窗口需重启。

入口是 `scripts/LumenScreenProbeGather.py`，模式名为 `LumenScreenProbeGather`。
启动器的 Renderer 下拉框新增 `LumenScreenProbe`；也可运行
`./Run-Falcor.ps1 -Scene SponzaLambert -Renderer LumenScreenProbe`。
同一图中可切换 `KajiyaRTDGI`、`Traditional` 和原来的 `ScreenProbeGather`。
Final Gather 算法与命中点照明来源分开选择，界面的 `Hit lighting` 有三种：

| 属性值 | 界面 | 行为 |
|---|---|---|
| `CommonCache`（默认） | Shared cache lighting | Traditional、Lumen、RTDGI 调用同一个 B 点缓存照明入口，使用所选后端的原生表示/单位；RTDGI 不额外叠加屏幕 GI 反馈。 |
| `FixedDepth` | Fixed-depth direct lighting | B 点只计算自发光/直接光；停用外部缓存更新与查询，保留原固定深度实验。 |
| `KajiyaNative` | Kajiya original screen feedback | 仅 RTDGI；保留有效屏幕 GI 重投影反馈、否则走所选缓存后端的原始路径。 |

```python
g.getPass('GI').set_properties({
    'finalGatherMode': 'KajiyaRTDGI',  # 或 LumenScreenProbeGather
    'gatherLightingMode': 'CommonCache',
})
```

工厂 `render_graph_LumenScreenProbeGather(..., lighting_mode='CommonCache')` 默认共同缓存。
老实验需显式传 `lighting_mode='FixedDepth'`。旧 `comparisonLighting=True` 仍映射
FixedDepth；单独传 False 对 RTDGI 映射 KajiyaNative，对其他 FG 映射 CommonCache。
同时提供新旧属性时，新 `gatherLightingMode` 优先，保证属性序列化往返不会误切 Native。
照明模式切换重建相关程序并清理 GI/直接光历史；退出 FixedDepth 重新初始化后端。
从 KajiyaNative 切到其他 FG 自动回 CommonCache。

## 源码基准与移植范围

Lumen 基准为本地 `C:/workspace/UnrealSource/UE5.9`，Git commit
`e284b862836b541ab5957e2f1bc82c957e964d49`。`Build.version` 为 5.9.0，
Changelist 为 0。相关文件 SHA-256 记录在
`LumenScreenProbeSourceManifest.json`。Epic 派生代码保留版权声明，受 Unreal
Engine 许可约束。Kajiya 基准继续为文档中固定的
`9fdec0f074f9f822d395f9cfd041b58749e32303`。

这是 Falcor 中的**不透明漫反射 Screen Probe 核心路径**，默认连接本项目所选缓存后端，
也支持不依赖外部缓存的 FixedDepth 实验；
不是整个 Unreal Lumen 引擎或所有材质排列的逐位复刻。比较的 GI 是漫反射；
共同主表面着色保留 Standard 材质的直接高光和理想镜面直接反射。
主要验证范围是静态/运动相机、不透明三角形、Lambert 和 Standard 材质。
没有移植 Substrate 多 closure、头发、植被背面漫反射、透射、独立 Lumen
Reflections、屏幕 GI tracing、SDF、Surface Cache、世界 Radiance Cache。
MERL/coated 等不能通过 active-lobe 接口分离高光的材质，不启用新增主表面高光分支。

## 阶段与源码对应

| Falcor 阶段 | UE 5.9 源码依据 / 策略 |
|---|---|
| Uniform placement | `LumenScreenProbeCommon.ush::GetScreenTileJitter`；16 像素间距，8 相位 Hammersley 抖动 |
| Adaptive mark/spawn | `LumenScreenProbeGather.usf::ScreenProbeAdaptivePlacementMarkCS/SpawnCS`；每 tile 8 候选、先前样本覆盖剔除、默认额外容量为 uniform 的 0.5 倍 |
| Screen data | `LumenScreenProbeGatherScreenData.usf`；64 个附近接收面法线的兼容性筛选、diffuse-transfer SH PDF、disocclusion 标记 |
| Lighting PDF / rays | `LumenScreenProbeImportanceSampling.usf`；重投影后的滤波方向历史，无缓存时覆盖不全退回白色；BRDF×lighting，阈值 .1，稳定排序和一次 1→4 细分 |
| Trace | `LumenScreenProbeTracingCommon.ush` 等面积全球方向；每有效 probe 64 条硬件三角形射线；Falcor 场景/材质/alpha-test 桥接 |
| Scatter | `LumenScreenProbeFiltering.usf::ScreenProbeCompositeTracesWithScatterCS`；方向面积权重、蓝噪声 scatter、最大样本强度 10、最小 hit distance |
| Directional spatial | 同文件 `ScreenProbeFilterGatherTracesCS`；3 次四邻域滤波，depth scale 1000、10° hit-angle；disocclusion 放宽角度，moving 扩大邻域 |
| Importance history | 保存上述空间滤波完成后的 radiance；没有用未滤波 scatter 结果指导下一帧 |
| Irradiance | `ScreenProbeConvertToIrradianceCS`；SH3、6×6 方向 irradiance 加一圈边界，R11G11B10 纹理及量化抖动，硬件双线性采样 |
| Full-resolution integrate | `LumenScreenProbeGather.usf`；几何约束位置抖动、plane-weight 四角、自适应替换、fallback 权重、随机单探针插值 |
| Short-range AO | `LumenScreenSpaceBentNormal.usf` 默认 horizon 分支；半分辨率、2 个切片、每侧 3 步深度搜索，解析积分可见度与 bent normal，无额外硬光追射线 |
| Temporal / composite | `LumenScreenProbeGatherTemporal.usf`；可见性屏蔽的双线性 history、约 10 帧、moving 快更新；AO 邻域 clamp/temporal 与 GI 分开，默认在 GI temporal 后合成 AO multibounce |

探针 temporal filtering 的原版默认是关闭的，当前也不叠加这一层。
短程 AO 使用 UE 默认的屏幕 horizon 算法，保留投影法线归一化、前景样本衰减与 bent normal 积分。
Falcor 从可见表面生成半分辨率最远线性深度，代替 UE HZB 的首层；背景深度不贡献遮挡。
当前固定使用 2 倍降采样、2 个切片、3 步、前景衰减指数 1 和 bent normal，未接入 UE 的质量档位配置或头发体素。
AO 深度准备和重建耗时均计入 FG。半分辨率 GBuffer/AO 重建使用 Falcor 的单 closure 几何数据，
没有依赖 UE 的 StochasticLighting/Substrate 渲染基础设施。

方向 radiance / trace 临时缓冲使用 FP32，保留线性 hit distance；UE 部分对应目标
采用压缩/半精度和距离编码。最终 irradiance 使用原版 R11G11B10。该精度选择、
Falcor 的资源绑定和调度开销会影响性能，不能将本实现的 GPU 时间称为原生 UE 性能。
屏边插值额外限制双线性因子为 [0,1]，避免 viewport 边缘外推产生负概率。

## 两条成熟路径共同的照明契约

CommonCache 通过 `commonGatherHitRadiance()` 进入 Traditional 同一个
`finalGatherHitRadiance()`，使用相同缓存消费与局部 fallback；WC/SHaRC 的完整
出射辐射不会再次乘 B 的 albedo，Kajiya/DDGI 的间接表示依照既有单位规则合成。
缓存 prepare/update/bind/query 正常启用；不增加 RTDGI 的屏幕 GI 反馈。

仅 FixedDepth 使用 `comparisonHitRadiance()`：可见性、材质正反面、
自发光、解析灯、采样发光三角形、环境直接光一致。连续 BSDF 使用相同 NEE，
Standard delta 反射使用单独可见性射线，只读取直接发光面或环境。
不会读取缓存、前一帧 GI 或在另一个非发光面继续反弹。
RTDGI 的 reservoir、validation、temporal/spatial reuse 和滤波数学保留。

缓存的 prepare、scroll、update、shader lookup、debug probe/surface 查询全部
在 FixedDepth 下停用。`cacheResourceStats` 报告 active cache 为 None；原来已经分配但
停用的后端资源仍属于 inactive allocations，不算作活动 cache。退出 FixedDepth 时
重新初始化相应后端；普通 FG 与简化 Screen Probe 互切不清空暖缓存。

两成熟模式的 CommonCache 和 FixedDepth 保留共同主表面着色：解析灯、环境/面光源
直接高光、镜面直接反射和自发光。
`FixedDepthComparison` 对主表面直接光单独做轻量重投影；静止 FP32 累积，移动
最多 16 帧，检查上帧深度、实例与法线。光源变化、几何遮挡物运动会使这层历史
失效，避免长静止后阴影冻结。它不参与 B 点 GI 反馈。

两成熟模式的 GI 各自过滤；`.internallyFiltered` 控制外部 Accumulation 旁路，
旧图的 `.rtdgiFiltered` 兼容键仍保留。`.completedColor` 跳过旧半分辨率重建。

## AO 开关

在 `Final gather > Mode` 选择对应模式后，下方显示该模式自己的 AO 开关：

- Lumen Screen Probe：`Ambient occlusion (screen space)`，属性 `lumenScreenProbeAO`。
- Kajiya RTDGI：`Ambient occlusion (screen space)`，属性 `kajiyaRTDGIAO`。开启后可在 `AO method` 选择原生 Kajiya 或 Lumen 短程 AO。

RTDGI 默认使用 Kajiya AO 引导重建。改选 Lumen 时，RTDGI 复用 `LumenShortRangeAO.slang` 的可见度计算和多次反弹近似，在合成阶段调节间接光。它沿用 RTDGI 重投影，单独累积 AO。本地 PT 画面对照见 `docs/RTDGI-AO-Methods.md`。

两项默认开启、独立保存，切换 FG 模式后保留各自设置。关闭会跳过该模式的
AO 计算/滤波阶段并使用无遮挡结果；两种 AO 均不发射硬光追射线，RTDGI 也会
忽略可选的外部 `rtdgiOcclusion` 输入。AO 切换会使相关 GI/AO 历史失效，防止
重新打开时混入旧结果。停用的 AO 纹理保留分配，便于再次开启。

```python
p.set_properties({'kajiyaRTDGIAO': True, 'kajiyaRTDGIAOMethod': 'Lumen'})  # 默认方法为 'Kajiya'
p.set_properties({'lumenScreenProbeAO': False, 'kajiyaRTDGIAO': False})
```

## 实际射线与调度统计

`gatherRayStats=True` 开启 GPU atomics，读取 `.stats` 时才同步回读。
计时必须关闭该属性并重新预热。

| stats 字段 | 实际发射的射线 |
|---|---|
| gatherCandidateRays | RTDGI 新候选 / Screen Probe 方向射线 |
| gatherValidationRays | RTDGI 历史验证 |
| gatherShadowRays | B 点连续直接光的阴影可见性 |
| gatherPrimaryShadowRays | 共同主表面连续直接光阴影 |
| gatherPrimarySpecularRays | 主表面 delta 直接反射 |
| gatherHitSpecularRays | B 点 delta 直接反射 |
| gatherOcclusionRays | AO 硬光追射线；当前两种屏幕 horizon AO 均为 0 |

没有为对齐预算修改任何候选/验证策略。Compute probe 阶段使用 GPU actual-count
二维 indirect dispatch，避免按最大容量启动空工作组及 5K 一维 group 限制。
Falcor `Scene::raytrace` 当前没有 indirect 接口，所以 probe raygen 仍按容量派发并
在 shader 中剔除未分配探针；统计只计真实 TraceRay，不把提前退出的 invocation 当射线。

## 验证

### 屏幕空间 AO 切换（2026-12-11）

Release 编译及 `build/lumen-screen-ao-20261211/checked.json` 的 46 组 GPU 回归通过，
覆盖静止、移动、停止、模式切换、reset、奇数分辨率及动态遮挡物。
Lumen AO 开启时硬光追 AO 射线为 0；共同直接光历史检查通过。本轮没有计算 PT，也未重测性能。

`build/lumen-screen-ao-toggle-20261211-02/checked.json` 的 6 组开关对照通过：
161×119、每次重置后累积 128 帧；无遮挡平面中心区域间接光平均绝对差约 0.033%，
矮遮挡物场景中心区域约 1.14%，遮挡场景全屏间接光均值降低 0.278%。
两次关闭 AO 的重复结果平均绝对差约 0.02%，所有 AO 硬光追射线计数为 0。

`tests/ddgi/lumen_screen_probe_smoke.py` 覆盖模式切换、GI 关闭/恢复、reset、resize、
RTDGI 原照明与共同照明切换。`lumen_screen_probe_validation.py` 与对应 checker
覆盖静止/移动/停下的序列、Standard 金属直接高光、B 点理想镜面、四后端隔离、
Sponza 实际射线预算及关闭计数后的 GPU profiling。

参考为有限发光天花板的确定性面积积分；本轮没有计算 PT。
时间 RMS 是帧间波动，不等于对真值的误差，也不能证明零噪声或完整 UE 图像等价。
结果如下。


### 2026-12-10 GPU 验证结果

本节为历史数据，Lumen 当时使用硬光追短程 AO；不代表切换为屏幕空间 AO 后的射线预算与耗时。

设备 NVIDIA GeForce RTX 5070，D3D12 Release。质量/隔离/预算共 240 组抓帧；
四后端选择器在固定深度照明下的受控图像一致（绝对差 <= 1e-6）；
228 组带 Accumulate 输出的抓帧与 GI 完整颜色逐像素相同，确认没有二次累积。
CPU 旧模式合同测试 36 项通过。输出位于
`build/lumen-screen-probe-validation-04`，完整数据在 `checked.json`。

SponzaLambert、640×360，连续 6 帧统计均值。候选和验证策略没有强行对齐。

| 实际硬件射线/帧 | Lumen Screen Probe | Kajiya RTDGI |
|---|---:|---:|
| 候选 | 66773.3 | 56894.3 |
| 历史验证 | 0.0 | 18959.5 |
| B 点直接光阴影 | 35109.8 | 37795.5 |
| 共同主表面直接光阴影 | 125608.0 | 125608.0 |
| 主表面 delta | 0.0 | 0.0 |
| B 点 delta | 0.0 | 0.0 |
| 近场 AO | 227562.7 | 0.0 |
| 含共同主表面的总计 | 455053.8 | 239257.3 |

去掉共同主表面射线后，两条 FG 自身约为 329446 / 113649 条，差距明显；
主要来自 Lumen 硬件近场 AO。仅候选+历史验证为 66773 / 75854 条，不能把
AO 的差异误称为 probe 候选预算差异。RTDGI 仍保留原版屏幕 horizon AO。

关闭 ray atomics/readback 并重新预热后，31 帧 profiler 的 FG 阶段 GPU 均值：
Lumen 0.3900 ms，RTDGI 0.4148 ms；共同主表面 temporal 另为 0.0321 / 0.0310 ms。
完整 GI pass（含共同主表面、历史拷贝及 pass 开销）为 0.5164 / 0.5388 ms，
扣除共同 PrimaryShading 后约为 0.3970 / 0.4192 ms。
数字是该场景、分辨率和此 Falcor 移植的结果。验证末期观察到同机其他工程
正在运行 GPU 实验，无法保证测试全程 GPU 独占；这些时间仅作观测，不构成预算
等同或性能排名，应在独占 GPU 时复测。
报告中的 preparationSeconds 是场景加载与初始计数版本预热耗时（约 25–29 秒），
不包含随后关闭计数导致的 shader 变体编译；所有这些准备均在计时 capture 之外。

160×120 受控有限天花板，线性 HDR 单位：

| 指标 | Lumen Screen Probe | Kajiya RTDGI |
|---|---:|---:|
| 静止帧间 RMS | 0.002371 | 0.000960 |
| 相机缓慢移动帧间 RMS | 0.002315 | 0.000986 |
| 停下后帧间 RMS | 0.002390 | 0.000694 |
| 静止均值对解析参考相对 RMS | 0.070926 | 0.025518 |

静止仍有残余波动，且该解析场景下 Lumen 约 7.1%、RTDGI 约 2.6% 的误差包含
空间/角度近似、滤波及采样偏差；不得宣称“零噪声”或与原生 UE 图像等价。
没有用 PT，也没有将有限参考精度或该单一场景当作全面质量胜负依据。

金属直接高光的原始帧间 RMS 为 2.38675，共同直接光累积后为 0.13573，
两条成熟路径得到相同数值。B 点镜面测试实际触发了独立 delta 可见性射线。
4 个独立子 agent 分别审查了采样、重建/时间历史、共同照明、主机资源/性能；
已核对并修复其确认的缺陷，审查记录不代替 GPU 验证或完整 UE 原生图像对照。


补充模式/生命周期回归 `build/lumen-screen-probe-smoke-07`：46 组抓帧通过，
包括 RTDGI 原照明 ↔ 共同照明、旧 FG ↔ 两成熟 FG、GI 开关、reset、resize。
静止接收面累积 512 帧后移动遮挡物，直接光与当帧值最大差
`1.4901161e-8`，实际原始直接光平均变化 `0.013736`，确认没有冻结旧阴影。
动态场景使用封闭空间内的点光源，避免天花板遮挡外部定向光而使测试失效。

一次补充运行 smoke-05 提前退出且没有 Python 异常文件；最小双向切换复现以及
完整重跑 smoke-06 的模式步骤均成功，修正动态测试照明后 smoke-07 全部通过。
原始日志保留于 build，未把中断运行算作通过，也未确定其原因。


### AO 开关回归（2026-12-10）

`build/fg-ao-toggle-01/checked.json`：12 组 GPU 抓帧通过，覆盖两边默认开启、
关闭、重新开启、切换 FG 后保留独立设置及属性序列化。AO 关闭时对应阶段未调度，
Lumen 的 `gatherOcclusionRays=0`；重新开启的第一帧 GI history frame 为 1。
受控接触遮蔽场景中 on/off 平均绝对颜色差约为 Lumen 0.01005、RTDGI 0.00145，
确认开关实际影响光照。外部 Accumulate 输出与内部完成色完全一致。
独立目录编译为 0 警告、0 错误；21 项已有模式/RTDGI CPU 合同检查通过。
