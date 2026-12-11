# Lumen Screen Probe 源码交叉审查（2026-12-10）

审查起点为 Falcor `99bdfe9361feb7c467422d5b49bbe497c38bf65b` 的工作树，原有 surface preview、GIRoom 和开销实验文件不在修复范围。
UE 基准为本地 `C:/workspace/UnrealSource/UE5.9` 的 `e284b862836b541ab5957e2f1bc82c957e964d49`；文件摘要见 [源码清单](LumenScreenProbeSourceManifest.json)。

四个 reviewer 分别检查采样/自适应布点、滤波/重建/历史、共同照明/AO、主机调度/资源。初审固定文件摘要；问题由其他 reviewer 交叉确认，主 agent 修改后再让对应 reviewer 复核。初始 shader SHA-256 为 `C0B74DE2AFDCE85706E7F1B63EDF05A18478607F4576D04530392D7E423A8574`。这是源码与有限 GPU 场景验证，不是原生 UE 图像等价证明。

## 确认并修复的问题

| 问题 | 源码依据 | 影响与修复 |
|---|---|---|
| BRDF 邻域平面权重分母错误 | `LumenScreenProbeGatherScreenData.usf:120–128` | 接收像素平面到 probe 的距离应除以 probe 深度。局部改为 `p.depth`，其他插值仍用接收像素深度；避免改变深度边界的 BRDF PDF 接纳范围。 |
| 历史 fast-update 对零权重邻居也取最大值 | `LumenScreenProbeGatherTemporal.usf:483–501` | 与 radiance 一样使用有效双线性权重平均，再与当前 fast 取最大值。原来一个零权重运动邻居即可将静态像素历史上限从 10 压到约 1 帧。 |
| 非完整末 tile 身份丢失 | `LumenScreenProbeCommon.ush:121–144` | GBuffer 像素裁至屏边后反推 uniform tile 可能退到前一格。uniform 改为 atlas 索引，adaptive 保持像素推导；trace/scatter/spatial 同时修正。 |
| AO 方向抵消造成额外变暗 | `LumenScreenProbeGatherTemporal.usf:20–54,456–462,514–535,577` | 单位 bent direction 与 `length(bent)` 分开保存、上采样、clamp 和 temporal，最终 AO 读取独立长度。没有把可见射线比例误当 bent 长度。AO 关闭的实验不受此问题影响。 |
| B 点镜面误用主表面法线修正 | 本项目 `primaryMaterialHints` 约定及 `comparisonHitRadiance` | 参数化共同 delta helper；A 传 primary hints，B 传 0，保持 B 点连续与 delta 材质策略一致。这是共同照明接缝修复，不是 UE 照明模块的逐行移植。 |
| 强全局光照突变保留旧屏幕 GI | `LumenSceneRendering.cpp:2604–2654`、`LumenScreenProbeGather.cpp:2446–2451` | 第一个有效方向光与环境分别比较相邻帧最大 RGB；严格超过 4 倍或低于 1/4 时，使屏幕 GI/AO 历史失效。保留 importance history 与抖动帧序列；恰好 4 倍不触发。 |

最后一项按用户讨论结果补齐。Falcor 环境代理值为 intensity × tint，方向光有效性使用 analytic-light 开关、active 和类型；无法逐项复制 UE 的 view-dependent ShouldRenderLight/IndirectLightingScale 判定。环境贴图替换仍由既有 hard reset 处理。RTDGI 保留自身历史验证策略。

## 保留并讨论过的差异

| 差异 | 当前决定与风险 |
|---|---|
| 硬光追自相交与单面背面 | 保持两边现有共同规则。UE 默认有有限近距离重追，不能概括为永远剔除背面。移植需另做薄墙/夹层/双面材质实验；全程 any-hit 跳过背面会改变语义并可能增加开销，本次未添加。 |
| 掠射角历史拒绝 | 保留固定 1% 相对深度门限。UE `StochasticLightingTileClassification.usf:861–901` 按蓝噪声及 NoV 调整；本地可能过度丢历史，放宽又可能串历史。本轮单独记录斜视平面表现，不把观测当成两种门限的胜负。 |
| 压缩与调度 | radiance/trace 临时缓冲仍为 FP32/线性距离；Falcor 无 indirect ray dispatch，raygen 按最大容量启动并提前退出。影响内存和时间，实际 TraceRay 数只计有效 probe。 |
| AO 半分辨率重建 | 保留 Falcor 单 closure 的四相位选点和几何约束双线性上采样，与 UE StochasticLighting/Substrate 不同；此次仅修复方向与遮蔽度一起平均的数学错误。 |

硬三角形 RT、共同 B 点直接照明、无外部 radiance cache、只比较不透明漫反射 FG 属于既定范围。屏幕/SDF tracing、Surface Cache、Substrate、头发、植被、Lumen Reflections 的缺失不作为本轮应直接修复的错误。

## 验证方法

`lumen_screen_probe_math_gpu.py` 抽取生产 shader 的 temporal 内核（材质合成前）和相关算术，验证零权重/部分权重/无效 tap、AO 方向抵消、全遮挡、屏幕历史无效、边缘 tile 及深度分母。场景输入以 stub 提供，不能替代完整流程。

`lumen_screen_probe_audit_gpu.py` 覆盖 1×1、1×17、17×1、7×9、17×17、31×33，每种尺寸测试 AO on/off 和八个 placement phase；另查太阳/天空严格阈值、下一帧恢复、帧序列不归零及掠射平面。既有 smoke/validation/AO toggle 覆盖完整流程。GPU 产物保存在 `build/lsp-audit-*`，不提交生成产物。本轮无 PT 计算。

本轮新增用例与边界测试验证了具体公式、资源连线及输出有限值，不保证任意场景无噪声。
特别是 B 点 hints 修复经过源码复核和镜面路径回归，但尚无强法线贴图下的 A/B 开关隔离图像用例。
功能回归包含 AO 开启情况，不替代此前双方 AO 关闭的开销实验，本轮不据此重新排名性能。

## 已完成的运行

- 主运行目录和隔离目录的 Release 插件编译成功；36 项已有 CPU 检查通过。
- `build/lsp-audit-math-06/checked.json`：5 组生产 temporal 算术输入和 4 个辅助算术输出通过。零权重运动邻居保留 10 帧历史，25% 权重的 .9 fast-history 得到 7.75 帧；AO 长度 1 保持 1，全遮挡保持 0。
- `build/lsp-audit-fixtures-01/checked.json`：60 组抓帧通过；极小视口输出有限、外部 Accumulate 与完成色一致；太阳/天空阈值、下一帧恢复及帧序列通过。
- `build/lsp-audit-smoke-01/checked.json`：46 组模式/生命周期抓帧通过；移动遮挡物后直接光相对当帧值最大误差 `1.49e-8`。
- `build/lsp-audit-ao-01/checked.json`：12 组独立 AO 开关抓帧通过；关闭时 Lumen AO 射线为 0。当前接触场景 on/off 平均颜色差约为 Lumen `.002244`、RTDGI `.001453`。
- `build/lsp-audit-validation-01/checked.json`：240 组完整图像回归通过，覆盖静止/平移/停下、金属直接高光、B 点镜面、四后端隔离及 Sponza；四后端在共同照明下输出一致。合计 358 组完整流程抓帧，另有上述合成 GPU 算术测试。

相同有限天花板用例、AO 开启，Lumen 本轮与旧 `lumen-screen-probe-validation-04` 记录：

| 指标（线性 HDR） | 修复前记录 | 本轮 |
|---|---:|---:|
| 静止帧间 RMS | .002371 | .000515 |
| 平移帧间 RMS | .002315 | .000429 |
| 停下后帧间 RMS | .002390 | .000439 |
| 静止均值相对解析参考 RMS | .070926 | .041983 |

这是六项修复后的整体观测，不能归因于单一改动或推广为质量排名。仍有随机波动和近似偏差，不能称为零噪声或原生 UE 图像等价。
该轮审查修复后的生产文件及测试摘要保存在 `build/lsp-audit-fixed-source-hashes.json`；审查结束时主运行目录、隔离目录的三个修改后 shader 与源文件逐字节一致。后续对照控件变更见主文档。

掠射平面的有限天花板解析残差：静止 RMS `.011212`、平移 RMS `.011336`，残差帧间 RMS 分别 `.001544`、`.001817`（线性 HDR）。残差含采样误差与偏差，未与 UE 门限做 A/B，也未隔离历史拒绝率，不能据此确定噪声原因或声称放宽门限更好。
