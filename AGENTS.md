# 项目导航：光线遍历方案与实验边界

本文供在本仓库工作的 agent 定位已有实现。先核对现有入口再新增实现；算法名以 `Source/RenderPasses/RayTraversalExperiment/RayTraversalExperiment.cpp` 的 `kAlgorithms` 为准，着色器分派见同目录 `Trace.cs.slang`。不要把方案名称相似理解为数据、精度或控制流完全相同。

## 1. 主要入口

- Falcor 实验插件：`Source/RenderPasses/RayTraversalExperiment/`，Pass 名 `RayTraversalExperiment`，默认关闭。
- 使用与构建：`scripts/falcor-traversal/README.md`、`scripts/falcor-traversal/build_plugin.py`。
- 独立开放 synthetic 密度场景：`scripts/simple-density-scenes/README.txt`、`scripts/scenes/SimpleDensitySponzaScale.pyscene` / `SimpleDensitySquareScale.pyscene`；真实 Scene rebuild GUI，1..1024 个分离闭合 box，无墙/地面，非 Cornell/源模型子集。CPU 构建/拓扑/全周期间距验证已过，GPU 预览待验；固定 reference bounds 只是 metadata，未覆盖生产场 grid，未宣称 BDF 动态更新支持。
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
| `gvdb-hdda` | `HDDA.slang` | GVDB Prepare/Next/Step 与父栈参考适配；二倍 OR 占用层级，非完整 GVDB 系统。 |
| `godot-hdda` | `PackedHDDA.slang`；可切旧路径 | 默认 Godot 参考固定点 8/4/1 步进与打包布局；`packedFullLevels=true` 切到旧浮点完整层级，不是 Godot 模式。 |
| `hdda-packed-legacy` | `PackedHDDA_Legacy.slang` | 原浮点 64/8/4/1 基线；完整层级开关另见 README。 |
| `fast-hdda` | `FastHDDA.slang` | 旧 FastHDDA，1/4/8/64 分层与整数节点跨越。 |
| `fast-hdda-vvgi` | `FastHDDA_VVGI.slang`、`BuildVVGI.cs.slang` | ID17参考绝对出口t/float父栈/epsilon/h÷8偏移与minabs方向，独立四层4³ mask池、1/4/16/64。单volume地址适配，不含未知clipmap helper/layer距离预算；h÷8可漏格。有限尾距以真实叶AABB闭段slab确认；极短/零长段仅查起点叶，无法确认返回未决16，不clamp伪造hit。CPU-r3与1609条合成GPU语义QA通过；三场景14档、42进程主射线速度/HWRT误差见`实验报告/1204.FastHDDA_VVGI_GPU验证与速度误差对比.md`。非精确DDA、非原生VVGI性能结论。 |
| `gvdb-source` | `GVDBSource.slang` | GVDB HDDAState/rayCast 等源码适配；不是原生 GVDB 分配器和完整系统，存在有限边界 QA 未通过记录。 |
| `roma-snap` | `ROMA.slang`、`BuildROMA.cs.slang` | 全场景多方向 occupancy 位列，整条射线方向吸附后查询；近似方案。 |
| `roma-nosnap` | 同上 | 保留原方向，在所选旋转坐标系跨 XY 列遍历并查询位列。 |
| `hwrt` | `Trace.cs.slang` | Falcor 场景 AS 上 inline RayQuery，不透明三角形参考，不含材质透明裁剪。 |
| `amd-brixelizer-native` | `NativeBrixelizer.cpp/.h`、`NativeBrixelizer.cs.slang` | **官方 SDK 建场、更新与原样 `FfxBrixelizerTraverseRaw` 查询**。已接好，不要再次从头移植原生外层。Falcor 内仍是追踪实验，不是完整 Brixelizer GI。 |
| `aabb-roma-brick-snap16` | `BrickRoma.slang`、`BuildBrickRoma.cs.slang` | 独立直接三角建场，单体积 16/4/1 层级；brick 内 16 向局部 7³ occupancy，R8Uint tile。不是原生外层仅替换 SDF 的严格 A/B。 |

界面名称为 **GVDB HDDA** / **Godot HDDA**，脚本规范名为 `gvdb-hdda` / `godot-hdda`；旧 `hdda` / `hdda-packed` 输入仍兼容，读取属性返回规范名。`gvdb-source` 是另一条独立源码适配路径，未改名。历史报告与原始数据保留当时名称。

ID17消费端由`ResultStatus.slang`共享分类：flags16未决/4非法/2预算优先显示黄/青/红，不作为普通hit/miss诊断；24word诊断ABI与WC22预算含义不变，host仍仅允许ID15/16诊断。`test_result_status_contract.py`只做CPU/源码契约检查，Slang构建/GPU待验；其他算法消费语义保持不变。

### 全场 BDF 实验（新增，待独立审查）

- `bdf-global`（ID20）与 `sdf-global-reference`（ID21）：`GlobalBDF.h` CPU BVH 精确三角最近点/合格背面查询，`ExportGlobalGeometry.cs.slang` 导出真实 Falcor 世界空间三角，R16Float 双场、相同网格/符号/共享 `GlobalBDF.slang` signed marcher；不使用 Brixelizer/brick/ROMA。
- `globalResolution` 默认128，允许16..256，首版限制20000三角。闭合、一致朝外、无自交/无嵌套分量为输入前提；边拓扑、逐连通分量正体积、分量AABB分离与逐分量inside节点有拒绝检查，但尚未完整检测单分量自交、局部薄翼解析能力，不能宣称任意mesh严格安全。
- 外部按论文 Algorithm3 signed 步进，内部起点为独立forward-exit扩展。`globalStrict=true` 保留越域未决；默认实验模式越全场域记经验miss（不是保守证明），用户有限tmax仍保留未决。result.w flags 1预算/2非finite/4反向越区间/8回退括区命中/16有限段或strict越界未决。
- 近表回填采用节点±2格（5³）SDF邻域；R16F/插值非天然保守，开发40³凹体/球mesh存在与SDF共有的FN/FP/深度误差，详见 `build/global-bdf-1201/`；默认128³ CPU复核已完成，仍保留SDF/BDF合计18个绝对FNFP；r2静态镜像box与有限区间GPU检查、凹体/球少量同输入回放已有证据，但不替代正式同模型质量门。独立复审全部无阻塞前不作性能结论。
- 正确性入口：`scripts/falcor-traversal/global_bdf_cpu_qa.cpp`、`global_bdf_qa.py`；只输出质量，不做BDF/SDF耗时排名。
- 完整场景逐步球参考（独立本地实验，不是原R16F算法修复/性能结果）：`build/global-bdf-fullscene-viewer-1203/`。独立export直接取实际Falcor世界float三角262267个，全部opaque双面；同一完整BVH查询SDF/UDF nearest以及experimental closed背面+sheet unconditional BDF。SDF轨迹步进值与显示半径一致；sign仅由保留closed定义，开放面两侧始终是距离候选，BDF球允许跨表面；组件边拓扑/正体积检查后AABB仅宽相，triangle SAT接触/包含窄相仍保守转sheet，单组件自交未全检。`bdf-fix-r1/`修正AABB假阳性导致closed全清零：实际float32候选32comp/28420tri，30对仅AABB重叠、2对表面接触，保留29comp/13908closed及248359sheet，全262267tri未删改；128点BVH与全tri穷举距离一致、2点BDF严格增大，合成inside/open双侧/contact/nested回归通过，CPU插件已构建，独立审查与修复版GPU待验；不是任意mesh安全证明。CPU初检6射线两轨迹62球独立穷举全三角，最大半径误差1.223e-8世界单位；GPU查看器仍待主线程验收。旧`global-bdf-step-viewer-1203`仅776三角场，不能称完整Sponza SDF球；旧ray33半径2.474609375在实际完整场最近距0.303970443893处穿22969三角，历史归档保留。
- 完整 Sponza 开放几何 CPU 原型：`global_bdf_open_sponza_cpu_qa.cpp`、`global_bdf_open_sponza_route.cpp`、`global_bdf_open_sponza_resolve.cpp`、实验专用 `global_bdf_open_sponza_fixed_field.h`；入口 `run_global_bdf_open_sponza_cpu.py`。保留262267三角，全部opaque/双面、无alpha裁剪，CPU glTF双精度变换不冒充Falcor float导出。确定性组件检查后14404 closed tri的128³建场因无内部节点失败；冻结该网格后几何解析度路由将13628 tri转sheet，776 closed BDF+261491 SAT sheets两独立query。`build/global-bdf-open-sponza-1202/mixed-r4/` 的4096射线有3865严格未决，仅231已决hit，不能以已决0FN/FP宣称质量通过；closed查询已决最大深差17.6858，hybrid对opaque三角最大深差1.46936。`control-r4/` 全UDF仅输入/查询控制，对cell GT零FN/FP，但opaque三角FP445、最大深差7.00131，不是BDF测试；两者sheet网格锚点不同，非严格同grid A/B。未接GPU/生产默认、不做性能结论，待独立审查。
- SDF基准的成对复测与诊断归档：`build/global-bdf-paired-sponza-1202/`。固定mixed-r4输入，仅切换closed SDF/BDF，sheet相同；共有SDF错误不作为新增回归。CPU发现3条命中转未决及交点偏差；GPU原`gpu/`复用单GpuTimer的计时已证读数滞后一dispatch，旧速度结论无效，原质量结果保留。`diagnosis-timing-r1/mechanism-run-0/`确认每样本新建并保留timer可正确对应当前dispatch。`valid-subset-r1/`使用776三角独立DXR BLAS/TLAS参考，对4096射线筛出m0硬件36条、m1显式插值34条双方误差均≤0.01h的正常命中；完整field调用均值SDF→BDF为5.3611→5.7500、5.1176→5.6176，采样增加7.25%/9.77%。GPU计时65536为这些射线的热缓存重复批次，不是全Sponza或完整hybrid；采样计数版与计时版逐bit一致。原全量与过滤原因均保留。
- 256闭合box的GPU SDF/BDF成对测试：报告 `实验报告/1203.简单闭合几何场景SDF与BDF成对测试.md`，数据 `build/simple-density-sdf-bdf-compare-1203/`，输入 `data/experiments/simple-density-ray2075-v1/`。3072三角/4096射线、生产128³ R16F、硬件m0/i1/strict1，仅切换field；全量不筛共有错误。真实场调用18649→18148（-2.69%），3进程全量65536热缓存重复批次中位GPU延迟降8.36%/8.67%/2.67%；新建且保活的独立timer避免已证旧滞后。两侧hit/state相同，无新增漏交/误报/未决；0.01h深度门新增33条、改善27条，净增6。双方共有2112未决及大深度误差仍在报告；该结果不是无损替换或完整GI收益。
- 插值精度契约实验开关 `globalManualInterpolation` 默认false（hardware reference），仅global20/21生效；true保留相同R16F节点，按原float UV反推节点坐标并8Load/precise FP32三线性，与区间开关正交。两开关均映射compile-time define并进入trace cache key，避免未选precise分支参与旧baseline编译；i0m0仅保留原globalStrict CB布局。动机是理想插值算法假设与近似硬件过滤不一致，不是已证驱动bug；不改epsilon或质量门，CPU `global_bdf_interpolation_qa.py`仅验证固定UV算术，不代表生产GPU已过。
- 区间根因修复实验开关 `globalIntervalFix` 默认false，保留旧reference；true使用不内缩的闭区间端点、显式user/domain出口分类及trace专用地址clamp。CPU `trace` 尾部同名bool默认false。`global_bdf_marcher_regression.cpp` 显式true跑注入场回归；singleton仅查询一次场谓词，非近零记nohit0，不是mesh无交证明。CPU通过不代表GPU或完整Bunny质量通过；halfgrid丢失的mesh根不能由出口修复恢复。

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

- FastHDDA广场0.2m瓶颈：`实验报告/1204.FastHDDA广场0.2m瓶颈分析.md`。有界父层回退候选7.177→1.075ms，3进程与1609条语义QA保持完整输出；PM活动线程约4.56→26.95/warp，local流量0，具体机器级机制未确认。候选仅在`build/fast-vvgi-plaza-analysis-1204/`，生产内核未修改。
- GVDB Source两场景复测：`实验报告/1204.GVDBSource正确性与两场景对比.md`。ID19重新跑23组合成GPU输入，独立盒参考仍有21正常FN、66预算未决；广场/静态256盒四档24进程，与DDA/Godot/SDF/VVGI同轮计时及HWRT误差已复核，严格QA未通过，非同质量排名。
- 广场0.2米 GVDB HDDA 耗时调查：`实验报告/1204.GVDB_HDDA广场耗时调查.md`。三进程复现约30.17ms；状态重建循环展开虽降至约15.32ms但有命中/深度变化，未改生产内核。规范名改为`gvdb-hdda`/`godot-hdda`，旧输入保留别名。
- 全方案复测：`实验报告/1130.全方案光线追踪复测简报.md`。
- Godot HDDA两场景复测：`实验报告/1204.GodotHDDA广场与256立方体对比.md`。固定10位、单volume默认`hdda-packed`，新8320条GPU语义QA通过；两场四档24进程五方法配对与HWRT误差已归档，非原生Godot GI或同质量无损提速结论。
- Brick Snap16 首版：`实验报告/1126.Brick局部ROMA_Snap16实验报告.md`。
- 原生消融：`实验报告/1127.原生Brixelizer消融实验.md`。oracle 删除局部 marching 的净差不是 SDF 独占时间或可实现收益的数学上限。
- GVDB：`实验报告/1201.GVDB源码忠实移植.md`；Godot/VVGI 边界和来源说明见 Falcor README 与各对应报告。
- 顺序实验协议：`实验报告/1201.层级遍历优化实验执行协议.md`。
- 第1项本地归档：`build/traversal-investigation-1201/01-workload/`。primary 计数经审查；旧 secondary 严重近起点自命中，预注册五个偏移候选仍未通过，有效 GI 工作量 blocked；广场 Snap 冷启动设备移除，缺项未补造。不能以这些数据给 GI 性能结论。
- 第2项本地归档：`build/traversal-investigation-1201/02-snap-optimization/`，`stage-report.txt`、`summary-analysis-r3.json`、`qa-full-r3/`、`qa-cache-r4/`。三位独立审查批准限定结果：RTX5070/D3D12、Sponza cell=.2、固定相机1080p primary，组合15在所测输入上输出/计数逐位一致，三个独立进程中位 trace 延迟约降低4.8–4.9%。默认仍0；不外推GI、广场、其他cell或单项必提速。
- middle 64-bit mask、更大局部 ROMA、粗 ROMA 候选等是后续研究提议，不能写成已实现或已验证方案。

修改算法、注册名、构建入口或结果状态后，应同步更新本导航。文档与当前代码冲突时先核实并修正文档，不照抄历史假设。
