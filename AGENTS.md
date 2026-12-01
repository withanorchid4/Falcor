# 项目导航：光线遍历方案与实验边界

本文供在本仓库工作的 agent 定位已有实现。先核对现有入口再新增实现；算法名以 `Source/RenderPasses/RayTraversalExperiment/RayTraversalExperiment.cpp` 的 `kAlgorithms` 为准，着色器分派见同目录 `Trace.cs.slang`。不要把方案名称相似理解为数据、精度或控制流完全相同。

## 1. 主要入口

- Falcor 实验插件：`Source/RenderPasses/RayTraversalExperiment/`，Pass 名 `RayTraversalExperiment`，默认关闭。
- 使用与构建：`scripts/falcor-traversal/README.md`、`scripts/falcor-traversal/build_plugin.py`。
- 独立 Python/WGPU 实验：`scripts/sdf-benchmark/`（旧 `scripts/brixelizer-benchmark/` 仅为已禁用历史归档）。不能把其绝对耗时与 Falcor/DX12 不同批次数据直接混用。
- AMD 独立原生 sample：`scripts/amd-brixelizer-native/README.md`；本机 SDK/产物通常位于 `build/amd-native/FidelityFX-SDK/`，该路径属于本地依赖而非保证存在的仓库源码。
- 实验报告：`实验报告/`。`build/` 下原始数据、临时源码和 runtime 是本地实验归档，不保证被 Git 跟踪或在其他机器存在。

## 2. Falcor 当前注册的方案

以下文件均相对于 `Source/RenderPasses/RayTraversalExperiment/`。

| algorithm | 实现入口 | 含义与边界 |
|---|---|---|
| `sdf` | `SDF.slang` | GPU SAT 占用体素化、JFA 距离场，R8 纹理与硬件三线性采样，sphere tracing。 |
| `sdf-enhanced` | `SDF.slang` | 同一距离场，带 omega 超松弛和回退。 |
| `dda` | `DDA.slang` | 占用 bitset 上的增量 DDA。 |
| `dda-absolute` | `DDA.slang` | 不累加边界时间的正确性控制变体。 |
| `hdda` | `HDDA.slang` | 二倍 OR 占用层级上的 HDDA。 |
| `hdda-packed` | `PackedHDDA.slang`；可切旧路径 | 默认 Godot 参考固定点 8/4/1 步进与打包布局；`packedFullLevels=true` 切到旧浮点完整层级，不是 Godot 模式。 |
| `hdda-packed-legacy` | `PackedHDDA_Legacy.slang` | 原浮点 64/8/4/1 基线；完整层级开关另见 README。 |
| `fast-hdda` | `FastHDDA.slang` | 旧 FastHDDA，1/4/8/64 分层与整数节点跨越。 |
| `fast-hdda-vvgi` | `FastHDDA_VVGI.slang` | 参考所提供 VVGI 源码适配的 1/4/16/64 路径；不是完整 VVGI 布局、clipmap 和渲染系统。 |
| `gvdb-source` | `GVDBSource.slang` | GVDB HDDAState/rayCast 等源码适配；不是原生 GVDB 分配器和完整系统，存在有限边界 QA 未通过记录。 |
| `roma-snap` | `ROMA.slang`、`BuildROMA.cs.slang` | 全场景多方向 occupancy 位列，整条射线方向吸附后查询；近似方案。 |
| `roma-nosnap` | 同上 | 保留原方向，在所选旋转坐标系跨 XY 列遍历并查询位列。 |
| `hwrt` | `Trace.cs.slang` | Falcor 场景 AS 上 inline RayQuery，不透明三角形参考，不含材质透明裁剪。 |
| `amd-brixelizer-native` | `NativeBrixelizer.cpp/.h`、`NativeBrixelizer.cs.slang` | **官方 SDK 建场、更新与原样 `FfxBrixelizerTraverseRaw` 查询**。已接好，不要再次从头移植原生外层。Falcor 内仍是追踪实验，不是完整 Brixelizer GI。 |
| `aabb-roma-brick-snap16` | `BrickRoma.slang`、`BuildBrickRoma.cs.slang` | 独立直接三角建场，单体积 16/4/1 层级；brick 内 16 向局部 7³ occupancy，R8Uint tile。不是原生外层仅替换 SDF 的严格 A/B。 |

## 3. 必须区分的两版 Brixelizer 与独立 GI sample

### A. 已删除的旧单体积 adapter

旧五个 `brixelizer*` 模式已移除，shader ID 10..14 永久保留为空洞，不可复用。旧独立 WGPU 目录为禁用归档，不列为当前入口。历史报告/数据不改写。ROMA 使用 `BuildBrickRomaHierarchy.cs.slang` 专用建层，不依赖旧 SDF/atlas 构建。

### B. `amd-brixelizer-native`：Falcor 中已经接好的官方路径

- `NativeBrixelizer.cpp` 调用 `ffxBrixelizerContextCreate`、`ffxBrixelizerBakeUpdate`、`ffxBrixelizerUpdate`。
- `NativeBrixelizer.cs.slang` 通过 `NATIVE_SDK_TRACE_HEADER` include 官方头，直接调用 `FfxBrixelizerTraverseRaw`。
- 默认正式 `trace()` 与 `NativeBrixelizerDiagnostic*` 插桩/消融路径分开；不能把修改后的 diagnostic 当成未改官方 baseline。
- 原生核心：SDK `sdk/include/FidelityFX/gpu/brixelizer/ffx_brixelizer_trace_ops.h`。外层为 16/4 stamp 状态机、逐 brick 推进及层级回退，含 cascade/预算衔接；brick 内 SDF 最多 8 次采样且可早退。
- 原生 `iter_count` 混合外层迭代和局部采样，不能解释为纯 SDF 采样数。
- 如需研究“官方外层不变，只换局部 SDF 为 ROMA”，应复用此入口；ROMA 与原生 brick ID/cascade/尺度及更新的映射仍需实现，现有 BrickRoma 不是这个接入。
- 接入报告：`实验报告/1126.Falcor_AMD原生Brixelizer接入.md`。

### C. AMD 独立 sample：完整 Brixelizer GI

- `scripts/amd-brixelizer-native/launch.ps1` / README：完整原生 GI 示例运行入口，独立于 Falcor Pass。
- `run_native.ps1 -Mode trace` 与 `-Mode trace-only` 是不同模式；trace-only 是添加的纯追踪测量路径，可用 `-SkipGIUpdate`，不要将它当完整 GI 耗时。
- SDK GI 的 `brixelizergi/ffx_brixelizergi_main.h` 实际调用同一 `FfxBrixelizerTraverseRaw`，GI 另有射线起点 pushoff、采样、缓存和重建。
- 实测背景：`实验报告/1125.AMD原生Brixelizer_Sponza实测.md`。

## 4. ROMA 的版本边界

- 论文：Zeng 等，EGSR 2023，*Ray-aligned Occupancy Map Array for Fast Approximate Ray Tracing*；项目页 https://zheng95z.github.io/publications/roma23 。本仓库为自行复现，不称官方源码移植；见 `scripts/sdf-benchmark/ROMA.md`。
- 全局 `roma-snap` 与 brick-local Snap16 不能混称。前者整条 ray 吸附；后者原方向走层级，每个 brick 从入口重新锚定局部 Snap ray，裁切到合法区间，返回近似距离。
- Snap16 直接读取三角、按 brick 裁剪后建方向占用，不走全局 occupancy/SDF/JFA 或原生 SDK。每活动 brick 16×8×8 R8Uint=1024B 逻辑 tile payload；不是单个常驻寄存器 bitset。
- 当前 Snap16 活动 brick bounds 恒为整砖 `[0,7]³`；middle/top 构建使用抽取的 ROMA 专用建层 kernel，但其活动集合和 bounds 不保证与 SDF 相同。
- `build/aabb-roma/`、`build/brick-first/prechange/` 中可能存在旧 `LocalROMA` / `AABBTreeTraversal` 快照：它们不是当前注册算法，构建和存储不同，不能套用其性能数字或当成可复现 Git 版本。
- 当前 `snapOptimization` 默认 0（reference），15 为四项组合优化；bit1 per-ray context、bit2 exit-only、bit4 整砖常量代替 bounds 解包（仍做完整求交）、bit8 有效总体积段后选向。bit4 依赖整砖 bounds 不变量，未来收紧 bounds 时必须同步处理。

## 5. 构建、验证与结果解释

- Falcor 完整环境可构建 CMake 目标 `RayTraversalExperiment`；也可用 `build_plugin.py` 复用兼容 Falcor 运行库生成隔离 runtime，原生路径需 `--native-sdk`。本机参考根目录应以脚本参数/已有 README 为准，不能假定跨机器可用。
- 运行先用独立 cwd、独立结果目录与小 QA；不要覆盖旧归档或让 Mogwai 改写根目录 `imgui.ini`。
- GPU 实验前检查并协调同机其他会话，避免并发。设备移除应停止并保存失败证据，不自动重复冷建场；报错栈位置不能证明 GPU 根因。
- `traceMs`、建场、native update、可视化与整帧时间分开；同步单 dispatch 计时不是生产端到端帧率。`skipVisualization` 默认 false，显式 true 时不能消费未写入的 color。
- `result.y` 各算法含义不同；插桩操作次数不等于独占 GPU 时间。比较采样数、访问数前核对计数点和分母。
- 原生场应检查可观测稳定后冻结并验证同输入输出；固定预热帧数不保证收敛。独立进程的场也不能仅凭分配计数相同就视为完全一致。
- 优化先验证结果等价，再关闭插桩做同场随机交替、多独立进程测量；保留全部样本、配置、源码/runtime 指纹和失败日志。近似算法同时报告质量，不能把漏检或降低有效精度当提速。
- 本轮用户要求各实验依次执行，每项完成后多 agent 独立审查、修复后才形成结论；不要擅自同时开展不同实验。

## 6. 已有报告与近期结果导航（不是通用性能保证）

- 全方案复测：`实验报告/1130.全方案光线追踪复测简报.md`。
- Brick Snap16 首版：`实验报告/1126.Brick局部ROMA_Snap16实验报告.md`。
- 原生消融：`实验报告/1127.原生Brixelizer消融实验.md`。oracle 删除局部 marching 的净差不是 SDF 独占时间或可实现收益的数学上限。
- GVDB：`实验报告/1201.GVDB源码忠实移植.md`；Godot/VVGI 边界和来源说明见 Falcor README 与各对应报告。
- 顺序实验协议：`实验报告/1201.层级遍历优化实验执行协议.md`。
- 第1项本地归档：`build/traversal-investigation-1201/01-workload/`。primary 计数经审查；旧 secondary 严重近起点自命中，预注册五个偏移候选仍未通过，有效 GI 工作量 blocked；广场 Snap 冷启动设备移除，缺项未补造。不能以这些数据给 GI 性能结论。
- 第2项本地归档：`build/traversal-investigation-1201/02-snap-optimization/`，`stage-report.txt`、`summary-analysis-r3.json`、`qa-full-r3/`、`qa-cache-r4/`。三位独立审查批准限定结果：RTX5070/D3D12、Sponza cell=.2、固定相机1080p primary，组合15在所测输入上输出/计数逐位一致，三个独立进程中位 trace 延迟约降低4.8–4.9%。默认仍0；不外推GI、广场、其他cell或单项必提速。
- middle 64-bit mask、更大局部 ROMA、粗 ROMA 候选等是后续研究提议，不能写成已实现或已验证方案。

修改算法、注册名、构建入口或结果状态后，应同步更新本导航。文档与当前代码冲突时先核实并修正文档，不照抄历史假设。
