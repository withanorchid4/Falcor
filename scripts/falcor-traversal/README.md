# Falcor追踪实验Pass

`RayTraversalExperiment`是独立、默认关闭的RenderPass。没有修改任何原有渲染图；加载插件不会自动创建或启用实验。Pass只读取场景和相机，不设置相机抖动、景深、位置、镜头参数或原始颜色缓冲。

## 全场 Backface Distance Fields（实验，待审查）

新增稳定ID20 `bdf-global` / ID21 `sdf-global-reference`。来源为 Bán/Bálint/Valasek, GRAPP2025, DOI `10.5220/0013251700003912`，https://www.scitepress.org/publishedPapers/2025/132517/pdf/index.html 。这是独立按论文实现；未复制第三方BDF代码，未找到可核验完整开源实现不代表不存在。新源码标记MIT；论文版权不因此改变。

真实Falcor场景三角经世界变换导出，CPU BVH做最近三角点/合格backface查询，内部用SDF。节点候选覆盖±一格三线性影响域，近表SDF回填为自选5³邻域（插值与中心差分带），不是论文规定唯一stencil。两场同网格/符号/R16Float量化与硬件三线性，共享signed marcher；完全独立全场，不经brick/Brixelizer/ROMA。默认`globalResolution=128`，范围16..256，最多20000三角；上传两场占`4*N³`字节，构建CPU scratch另计，`globalCpuBuildMs`是CPU拓扑验证/BVH与双场联合构建，排除GPU导出/读回/上传，不是trace性能排名。GPU峰值计入双场+导出+实例，CPU scratch使用显式上界规划估计（非精确heap测量），受memoryLimitMiB限制。`cellSize`仍为用户旧算法配置，实际global节点间距独立为`globalActualCell`，不会污染切回旧算法。

只面向静态、闭合、一致朝外、无自交、无嵌套分量mesh。当前检查精确世界坐标焊接边拓扑、逐分量正体积、分量AABB分离、逐分量inside节点、退化/非finite；组件AABB重叠（含嵌套）一律拒绝，未完成单分量自交、局部薄翼可解析性检查，因此这些仍是输入前提而非已完整自动保证。无inside节点薄体拒绝，不通过增厚绕过。

外部按论文Algorithm3实际`b`（不是理论`b-epsilon`）signed迭代，`abs(r)<.01*cell`命中，负步向后。内部起点使用独立forward-exit SDF扩展。默认越全场域为经验miss，非形式保守保证；`globalStrict=true`将跨域保留未决。finite用户tmax跨步先端点括区回退，否则未决。result.y仅主循环迭代数，不是总field采样数（初始、端点、二分不计）；CPU observer保存所有实际采样点。result.w独立定义：1预算、2非finite/无进展、4反向越区间、8回退括区命中、16未决；未决必须计入质量分母。128³固定CPU案例仍有18个绝对FNFP（SDF/BDF合计）；BDF未新增FNFP，预登记成对深度误差增量P99最大.05393h、max .06089h，非mesh绝对正确保证。r2静态预翻面镜像cube六轴GPU回归、global→hwrt/dda的cellSize=.2往返已实测；动态镜像instance flag与混合mirrored资产未覆盖，不用于正式比较。finite inside出口已有轴向实测，但inside endpoint括区分支仅静态核验；原“窄段”float打包后为零宽，不能声称正宽窄段覆盖。现有小回放不替代正式输入计时前质量门。

```powershell
python scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output build/global-bdf-1201 --native-sdk build/amd-native/FidelityFX-SDK
# 独立cwd执行，禁止同时运行其他Mogwai；本脚本只正确性不计时
build/global-bdf-1201/runtime/Mogwai.exe --headless --script C:/workspace/1124RayTracing/scripts/falcor-traversal/global_bdf_qa.py
```

CPU QA入口`global_bdf_cpu_qa.cpp`（C++17）参数：`output.json resolution failed-rays.jsonl`。GPU/CPU raw均在`build/global-bdf-1201/`。40³开发档凹体/球mesh存在与同场SDF共有FN/FP/深度误差，R16F/三线性未证明保守；不能以box FNFP0外推通用正确，独立8agent审查前不作性能对比。

## 完整场景逐步球精确参考（本地独立查看器）

`build/global-bdf-fullscene-viewer-1203/` 是独立 **CPU几何距离参考**，不是上文R16F生产场/性能结果。`ExportScene.cpp` + `export.py` 用实际Falcor世界float导出完整262267三角（48字节/三角），无20000门；背景与查询均为opaque双面、无alpha裁剪。`FullSceneDistance.h` 同一完整BVH计算nearest全场SDF/UDF与experimental closed-backface/sheet-unconditional BDF，`FullSceneViewer.cpp` 重新生成完整轨迹，显示值与采用的步进值一致；SDF球半径固定物理1倍并标记最近触点，BDF球不要求无穿透。开放几何无全局signed定义；当前实际float保守拓扑/AABB路由closed=0，全部为sheet，因此本次BDF退化为UDF，不能宣称BDF增益。

CPU准备：`python -I build/global-bdf-fullscene-viewer-1203/prepare.py --viewer`，`freeze.py` 固定DLL、shader、场景、ray和导出指纹。需先协调GPU，才运行 `launch.py --smoke`；独立run/cwd不覆盖历史。`verify.py --capture <capture-info.json> --out <全新目录>` 对所有记录的SDF球用独立平面/三边距离穷举全262267三角，检验最近切触/更近三角与固定数值tol，不缩球、不删三角。初始6射线两轨迹62球CPU测试最大半径误差1.223e-8；GPU查看器验收状态见本地实际run，不以CPU通过替代。旧`global-bdf-step-viewer-1203`只有776三角场，不是full-scene；原ray33起点半径2.474609375 vs完整实际最近距0.303970443893，历史失败证据保留。

## 构建和使用

完整Falcor环境中，构建CMake目标`RayTraversalExperiment`。本机已有兼容Release运行库时，也可只构建插件并创建隔离运行目录：

```powershell
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor
.\build\falcor-traversal\runtime\Mogwai.exe --script C:/workspace/1124RayTracing/scripts/RayTraversalExperiment.py
```

辅助构建器检查关键ABI头文件，复用已构建的Falcor运行库、依赖和标准插件，不构建或修改参考工程。新插件输出在当前工作区`build/falcor-traversal/`。运行时需要保留当前源码目录中的Slang文件。完整CMake构建不依赖上述参考路径。

在Mogwai中加载场景，进入实验Pass的UI，开启`Enable experiment`并选择算法。默认每像素一条主相机射线，8×8工作组，按当前图的输出分辨率dispatch，越界线程返回。使用Falcor相机的pinhole计算，禁用本Pass的抖动和景深，但不改变共享相机。与独立实验一致，查询范围为0到1e30，不应用相机裁剪面。

输出均是独立资源：

- `result`：RGBA32Float，分别为世界距离、访问次数、命中标记、诊断位。bit0表示SDF回退；bit1表示遍历预算耗尽。ROMA访问次数单位是读取的32-bit word；原生AMD记录混合iter_count（不是纯SDF采样次数）；HWRT不提供内部步数，返回0。
- `color`：深度或访问次数可视化，RGBA8Unorm；预算耗尽显示红色。

关闭时`execute()`直接返回，没有构建、追踪、可视化或GPU计时调用，并释放内部缓存。默认脚本不连接原图；若手动把实验加入已有图，只有标记/消费实验输出时才会执行。图自身可能分配输出纹理；关闭/构建期间的实验输出不代表有效结果，查看UI状态是否`Ready`。启用后会增加GPU耗时与显存占用，无法保证帧率不变。

## GVDB源码移植对照（2026-12-01）

新增独立`gvdb-source`，按上游HDDAState/rayCast/raySurfaceVoxelBrick与8³拓扑移植，不替换旧`hdda`。保留原epsilon、tie规则和256次迭代上限；只做接口适配与两处内存安全保护。flags数值2表示原迭代上限、4表示总watchdog；visits计主/叶/上升循环，不能与其他算法按同成本解释。构建采用本地矩形候选节点池，不是上游稀疏分配器。实际细网格性能明显恢复，但合成边界有未通过项，不能当作生产就绪替换。见[移植报告](../../实验报告/1201.GVDB源码忠实移植.md)。

1204重新执行23组合成GPU输入，并完成广场/静态256盒四档24进程五方法同轮对比及HWRT误差统计；严格几何QA仍未通过。见[GVDB Source复测报告](../../实验报告/1204.GVDBSource正确性与两场景对比.md)；本地原始数据在`build/gvdb-source-two-scenes-1204/`。

## 算法和开关

| algorithm | 数据 |
|---|---|
| `sdf` | GPU SAT体素化、JFA+1、R8三维纹理、硬件三线性插值 |
| `sdf-enhanced` | 同一距离场，`omega`控制超松弛和回退 |
| `dda` | 占用bitset，保留原增量DDA |
| `gvdb-hdda` | GVDB Prepare/Next/Step 与父栈参考适配；二倍OR层级，最高64格 |
| `godot-hdda` | 默认Godot debug固定提交10位定点8/4/1步进，RG32Uint叶块＋R8Uint区域纹理；`packedFullLevels=true`显式切回旧浮点完整层级，并非Godot模式 |
| `hdda-packed-legacy` | 保留原浮点64/8/4/1基线；`packedFullLevels=true`为原完整二进制层级 |
| `fast-hdda` | 保留旧版：同一块打包数据，1/4/8/64统一分层步进；整数节点跨越代替浮点退出时间判断 |
| `fast-hdda-vvgi` | ID17：参考VVGI绝对出口t、float父栈、epsilon、h/8位置/输出偏移、方向minabs1e-5；独立每级4³ uint2 mask池，1/4/16/64。单volume适配，非完整clipmap/距离预算系统；参考偏移可漏格 |
| `roma-snap` / `roma-nosnap` | 全场景多方向位图，开启/关闭方向吸附 |
| `hwrt` | Falcor场景AS上的硬件inline RayQuery，三角形强制不透明 |
| `amd-brixelizer-native` | 官方SDK建场、更新及原样FfxBrixelizerTraverseRaw；诊断/oracle另行选择，不改变正式baseline |
| `gvdb-source` | 独立GVDB源码适配，见上方正确性边界 |
| `dda-absolute` | 不累加边界时间的DDA正确性控制组 |
| `aabb-roma-brick-snap16` | 独立直接几何建场、单体积16/4/1 AABB、brick-local 16向7³占用，R8Uint 8×8 tile；混合Snap近似 |

界面名称为 **GVDB HDDA** / **Godot HDDA**，脚本规范名为 `gvdb-hdda` / `godot-hdda`；旧 `hdda` / `hdda-packed` 输入仍兼容，读取属性返回规范名。`gvdb-source` 是另一条独立源码适配路径，未改名。历史报告与原始数据保留当时名称。

广场0.2米耗时与编译循环诊断见[调查报告](../../实验报告/1204.GVDB_HDDA广场耗时调查.md)；诊断变体未替换生产内核。

属性包括`enabled`、`algorithm`、`cellSize`、`paddingCells`、`omega`、`packedFullLevels`、`romaAngular`（4/8，即16/64方向）、`romaResolution`（0保持格子大小）、`anyHit`（ROMA）、`synchronousTiming`和`memoryLimitMiB`。

Python中可通过`graph.getPass("Experiment")`取得实例，设置`enabled`、`algorithm`、`cellSize`，调用`setOmega()`、`rebuild()`、`getStats()`、`saveResults(path)`。静态场景缓存构建结果；相机变化只更新射线，几何移动、网格变化或场景重编译会使数据失效。几何重建会等待旧资源退役，构建期间原渲染继续运行。当前以静态三角场景为主要测试目标，未提供高效动态场景更新。

开启`synchronousTiming`才使用同步GPU时间戳并读回阶段耗时，供离线实验使用；正常交互默认关闭，可用Falcor自身Profiler查看Pass耗时。同步计时包含CPU等待，会影响整帧测量，所以整帧验证另行关闭同步计时。`steadyPassMs`是追踪与可视化GPU时间之和，不是整帧时间，也不包含重建。

## 生成和资源限制

原GPU路径首次启用、改变格子或场景几何后，才在GPU上读取实例顶点/变换、执行保守triangle-box SAT体素化；原SDF、层级和ROMA均按所选算法延迟构建，不经CPU重新加载glTF/FBX或读回几何。新增global BDF/SDF-reference不属于该路径：GPU导出世界三角后CPU读回，BVH联合构建两场再上传。ROMA仍是全场景版本，未实现空间分块。

旧五个 Brixelizer adapter 模式已于2026-12-01移除；shader ID 10..14 保持空洞，避免其余算法错分派。Snap16 使用独立 `BuildBrickRomaHierarchy.cs.slang` 建层。`brixelizerBuildMs/Bytes/ActiveBricks` 仅作为 Snap16 既有统计键兼容保留（不代表旧 adapter 存在）；旧 atlas 验证和计数回读键已删除。

源网格完整覆盖Falcor场景包围盒，每侧默认3格。占用为1 bit/体素；SDF临时种子采用双分块ping-pong。ROMA最多三个2GiB缓冲，方向表与独立实验PCG64(seed=2023)默认方向一致。大分配同时检查实验上限和D3D12实时显存预算；预算不足时记录错误并关闭实验，避免继续分配。

高密度广场连续重建会叠加底层延迟释放与缓存的峰值，可能触发预算保护。离线套件使用每场景/档位一个新进程，生成样本另开新进程，区分稳态追踪和重建峰值。没有通过减小场景或缩减网格来绕过最细档。

软件方法命中体素盒或近似距离场，HWRT命中原三角形，精度不同。当前全部按不透明几何处理，没有材质透明裁剪，也没有接入GI着色、法线或材质恢复。ROMA snap会改变方向，不能将其速度视为同一条原始光线的等精度加速。

## 官方原生建场独立路径（新增）

`amd-brixelizer-native` 与旧 `brixelizer` 完全不同：独立 `NativeBrixelizer` 组件直接调用 SDK DX12 backend、`ffxBrixelizerContextCreate/BakeUpdate/Update`，查询直接 include 官方 `ffx_brixelizer_trace_ops.h` / `FfxBrixelizerTraverseRaw`。不使用旧 buildBase/JFA/custom atlas。SDK 核心无需 patch，许可保留于 SDK 和本目录引用的 `LICENSE-AMD.txt`。默认仍关闭；旧五个 adapter 已删除，其他非 Brixelizer 算法全部保留。

```powershell
# 可选：全新 SDK 目录 bootstrap（不修改独立 sample）
./scripts/falcor-traversal/bootstrap_native.ps1 -SdkRoot C:/workspace/1124RayTracing/build/amd-native/FidelityFX-SDK -CMake 'C:/Program Files/Microsoft Visual Studio/2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe'
python -I scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output C:/workspace/1124RayTracing/build/falcor-traversal/native-integration-dev --native-sdk C:/workspace/1124RayTracing/build/amd-native/FidelityFX-SDK
# 小分辨率 + DX12 debug layer
./build/falcor-traversal/native-integration-dev/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/native_integration.py
# 120 帧 native 预热、100 帧正式；非Brixelizer对照各20/100独立查询
$env:NATIVE_RESOLUTION='1920,1080'; $env:NATIVE_COMPARE='1'
./build/falcor-traversal/native-integration-dev/runtime/Mogwai.exe --headless --script C:/workspace/1124RayTracing/scripts/falcor-traversal/native_integration.py
# 动态刚体 / 旧位置清理 / 重建 / HWRT切换 / 禁用重启
./build/falcor-traversal/native-integration-dev/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/native_rigid.py
$env:NATIVE_ISOLATION='1'
./build/falcor-traversal/native-integration-dev/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/isolation.py
```

完整 CMake 构建可设 `-DFALCOR_NATIVE_BRIXELIZER_SDK=<SDK绝对路径>`，本次实际验证的是隔离 MSBuild helper 路径。运行时仍需 SDK 官方头文件（Slang直接include）和当前插件源码。

native 参数：`cellSize=.2` 对应最细 brick 世界尺寸1.4（8样本覆盖7间隔）；`nativeCascades=8` 创建8组static/dynamic/merged，共24个raw级联；查询仅merged的raw16..23。`nativeStartCascade=0/nativeEndCascade=7`为逻辑查询级联，两者不等于创建级联数。brick逐级×2，64³brick范围。`nativeSolveEpsilon=.5`（官方EPS=epsilon/8），`nativeMaxReferences=33554432`、`nativeTriangleSwapBytes=314572800`、`nativeMaxBricksPerBake=16384`。查询 t=0..10000；输出第二通道是官方层级iter_count，不是旧SDF采样数。`nativeUpdateMs`与`traceMs`分开；native `steadyPassMs`还包含update，旧算法不变。

首版支持DX12、索引静态三角网格+刚体动画；有动画的场景保守地将全部刚体每帧提交到官方dynamic级联，静态场景保持static。未支持蒙皮/顶点形变、非索引几何、Vulkan、GI/材质透明度。几何buffer替换会fail closed，需rebuild；刚体变换不重建context。native外部分配统计不含SDK内部资源/descriptor和驱动开销，`memoryLimitMiB`当前不约束官方SDK内部分配。没有宣称和Cauldron sample逐位一致。详细实测见[原生接入报告](../../实验报告/1126.Falcor_AMD原生Brixelizer接入.md)。

## 独立 brick-local ROMA Snap16

新增模式不调用 `buildBase`、全局占用体素化、SDF/JFA或原生SDK。GPU读取场景三角，SAT保守分配brick引用，六面裁剪到各brick后构建16向局部occupancy；引用池最大33554432（初始为min(max(1024,16×三角数),上限)），溢出关闭实验而非返回部分场。单体积世界brick尺寸7×cellSize，不是官方cascade，也不是只替换官方砖内查询的严格A/B。

视图沿用PCG表和4×4半球choose_view/反向语义。每向覆盖旋转brick完整投影包围盒，轴间距为cellSize×basis的L1范数，**不是统一世界采样间距**。16×7×7个7bit有效列=784B/brick；每列一个R8Uint texel，每向8×8 tile共1024B/brick，atlas行宽8192，行数向8上取整。实际D3D12分配对齐、descriptor和驱动开销不在逻辑字节中。

原射线遍历AABB树，每ray只选一次方向；进入brick时固定投影xy，局部沿±forward，从firstbit求近似深度。局部行程同时裁切原射线当前合法段以及实际snap射线出brick时间，返回t=原入口t+snap行程，再乘cellSize。它不是原射线精确交点。每个可查询brick最多一次mask Load，额外有basis查表和AABB读取；无反汇编不宣称硬件仅一条指令。result.y是候选mask查询数（裁切为空时可能未真正Load，故为读取次数上界）。`snapValidation=True`额外逐7cell验证firstbit与合法深度，flags bit2/3表示验证异常，仅QA使用。

当前运行入口见下文“当前全方案入口与历史分析”，必须使用新的独立输出目录；不是与1126分析器配套运行。第二项优化的已有证据与适用范围见根目录 `AGENTS.md` 第2项导航，本次清理没有重新执行GPU验证。

### 1126历史归档（不是当前运行命令）

`run_brick_roma.py` 与其 Mogwai 子入口 `brick_roma_snap16.py` 固定写入 `build/falcor-traversal/brick-roma-snap16-1126`，再次运行会覆盖旧结果，并可能留下历史 `brixelizer.json` 混入分析；两者现已在导入/文件写入/GPU初始化前禁用，勿执行。历史命令记录保留在对应实验报告中，不再作为当前推荐。

`analyze_brick_roma.py` 仅供1126原始归档的离线分析，会读取其中历史旧模式JSON，不是当前结果分析器；不要向该固定目录加入新结果，也不要用它归纳当前模式集合。旧报告、原始数据均保留。1126历史测量采用独立进程、seed20261126随机模式顺序（非逐帧交替）、普通20/native120预热后100样本；这不是本次清理后的重新验证。

## Godot HDDA两场景复测（1204）

默认`hdda-packed`显式设置`packedFullLevels=false`，保持原固定提交的10位定点8/4/1内核，无算法修改。新物理runtime复用已核验的冻结二进制/源码，重新通过4组8320条合成GPU语义QA；随后仅在广场和静态Sponza尺度256盒（3072三角）上测0.2/0.4/0.8/1.6米，24独立进程、五方法同场随机交替20预热/100样本，同时输出HWRT与绝对DDA控制。结果/原始样本见[两场景报告](../../实验报告/1204.GodotHDDA广场与256立方体对比.md)与`build/godot-two-scenes-1204/`。没有复用旧耗时拼表；进程监控只排查Mogwai，并非全部GPU负载。

Godot默认路径保留方向量化，输出深度为所选体素近面在原射线上的投影，不能视为原函数的精确交点。该实验不覆盖HQ16位、多级联/环绕更新、原生Godot GI或独立体素盒oracle；不能把与DDA/HWRT差异全部归因于同一类误差。

## VVGI参考FastHDDA同步（1204，合成GPU语义通过，三场景性能/误差已归档）

广场0.2m专项定位见[瓶颈分析](../../实验报告/1204.FastHDDA广场0.2m瓶颈分析.md)：独立候选显式限制父层最多4次回退，7.177→1.075ms，三进程完整输出及1609条语义QA与原版一致；生产内核未替换。它保留既有几何近似，非严格几何正确性通过。

保留旧ID5 `fast-hdda`和全部历史数据。ID17改为更忠实的`VVGITrace.fxh::VVGI_TraceHDDANewMethod`及`TraceLayer`单volume适配。参考文件SHA256为`a893e4182631c88c3ff470b3d04c4189fb7a304fe269f2b12bda9e64d217b115`；不复制发布完整外部源。旧ID17源码本地快照`build/fast-hdda-vvgi-sync-1204/FastHDDA_VVGI.before.slang`，SHA256 `9c33cd741d5b7cfcf156a5fa740fbd4c313b1a1ecb4869ccb838bd63af16f69c`。

- 独立`BuildVVGI.cs.slang`从同一SAT occupancy建四层4³ mask，节点edge 1/4/16/64；各层group尺寸ceil(dims/4^(level+1))，每组两个uint，逐层OR，padding为0。地址池各层不重叠，缓存按绝对word地址；不是未知的`VVGI_GetVisVoxelPhysicalIdxSpec`环绕/分配器。
- full volume/clipmapMin映射`BOX_MIN=LO-h/2`，参考安全边界h/2映射`[LO,BOX_MAX-h/2]`，不是扩大到padding组。保留绝对出口t、float tMax[4]父栈、起止±1e-5、推进+1e-5、下降亦重算h/8位置、输出h/8、顶层(1-epsilon)*end及inclusive `iter<=1024`。result.y为实际循环访问次数（含hit迭代），不等于源iter，更不等于GPU读次数；w=2预算退出，4非法/非finite安全拒绝，16有限段修复无法确认（未决，不能当已证miss）。
- TraceLayer方向零分量变为负1e-5，非零按符号minabs1e-5，**不重新归一化**。外部tmin定义为沿此修改后的方向平移起点，再恢复返回t；tmax扣掉tmin。P2修复：已发现occupied叶但最终h/8超过tmax时，仅对该叶真实体素AABB与修改后方向做闭区间slab求交，确交返回真实entry（不小于tmin），不相交返回未决16，不能clamp伪造命中。长度≤2e-5（含singleton），或有限段被安全边框/起止epsilon排除而不进循环时，仅常数次查询起点所在叶；occupied且slab确交则hit，否则未决16。不全量换精确DDA，不对普通有限段增加遍历；正常参考控制流/深度与固有bias漏格保留。该外部区间与非finite/地址越界防护是适配契约，不冒充原helper。
- 消费端共享`ResultStatus.slang`：仅ID17按flags16未决→4非法→2预算优先，显示分别为黄/青/原红，先于热图与深度；其他算法保持既有w&2红色及hit/miss语义。Trace诊断对ID17非正常状态不计WC20/21，WC22仍只计原预算bit，不占用新slot或改变24word ABI；host仍仅允许ID15/16诊断。`python -I scripts/falcor-traversal/test_result_status_contract.py`仅CPU/源码契约回归，不是Slang编译或GPU验证。
- 未提供物理helper、clipmap更新、world-to-volume变换和`VVGIHDDAMaxIter[layer]`数值，因此没有伪造layer<2距离预算或完整多层系统；只采用参考明确的1024迭代上限。h/8本身可跳格，父栈非单调风险按参考保留；不能称精确DDA、无损替换或已提速。

CPU入口`vvgi_sync_cpu_qa.py`为FP32字面控制流+数学OR helper与独立mask适配差分，另用独立double voxel slab oracle量化近似偏差。CPU-r2共有1590差分例/19787 mask检查零差异；oracle FN82/FP0、双方hit147、最大深差3.093108h；FN分类finiteSegment14（含singleton适配）、仅安全边框52、预算0、无法分离h/8/epsilon/浮点栈16，未将未知项宣称确定h/8根因。不是质量通过。输入与逐ray预期/mask输出保存在report所列fixture目录。

```powershell
# 只CPU；指定全新输出，拒绝覆盖。外部参考可选，仅用于核对SHA。
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/vvgi_sync_cpu_qa.py --output build/fast-hdda-vvgi-sync-1204/cpu-new.json
# 完成独立插件构建与GPU协调后才运行；runner独立cwd、180秒超时、completion gate、逐ray/mask比对。
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/run_vvgi_sync_qa.py --executable <独立runtime>/Mogwai.exe --cpu-report build/fast-hdda-vvgi-sync-1204/cpu-new.json --output build/fast-hdda-vvgi-sync-1204/gpu-new
```

P2修复CPU-r3（`build/fast-hdda-vvgi-sync-1204/cpu-r3.json`）新增尾距`.1`、最短epsilon段`1e-7`和零长段；1605差分例/19787 mask检查零差异，oracle FN71/FP0、双方hit173、最大深差3.093108h。有限段仍有FN3（普通流程未发现occupied叶，保持参考近似miss0，非本次尾距修复覆盖）；另有安全边框52与无法分离bias/epsilon16，不能据此宣称质量通过。r2和旧raw不覆盖。`test_vvgi_sync_gate.py`现9项测试（4项输入门+5项有限段分组），通过独立double slab验证修复命中；覆盖occupied内部[0,.1]、[0,1e-7]、singleton、tmin平移、单体素退化安全域、bias选中段外occupied叶不能clamp、起点叶未确认返回16和正常参考深度不变。

CPU-r3的1605例包含5条可调budget=0的控制流退出测试，仅验证CPU inclusive谓词，不等于生产shader固定1024次耗尽已验证；r3 GPU fixtures共1600条，不包含这5条可调预算例。当前尚无shader真实1024耗尽覆盖。QA门拒绝空集、重复目录、非法header/count与任一bin尺寸不符；`test_vvgi_sync_gate.py --cpu-report <report>`提供无GPU负例回归及正常fixture尺寸检查。运行时/插件指纹及debug日志干净状态尚未自动验收，`--enable-debug-layer`本身不代表无错误。

后续在用户授权的GPU阶段，使用冻结源码及独立物理runtime完成9组1609条GPU语义QA，含额外4条未决16与1条真实1024预算耗尽（1025访问）；mask/state/visits全匹配CPU，最大深差1.91e-6。具体构建/运行指纹与4561项模板runtime输入核验在`build/vvgi-gpu-compare-1204/`，不依赖通用runner自动验收这些指纹。该QA仍以CPU模型为预期，不是原VVGI系统或精确体素求交验证。

随后完成Sponza六档（.05/.1/.2/.4/.8/1.6米）、广场和静态Sponza尺度256盒各四档（.2/.4/.8/1.6米）的42进程配对实验。每次20轮预热、100轮随机交替四方法，1080p主射线、trace-only；同时保留不透明双面HWRT和绝对时间DDA控制。正式结果仅用`runs-exclusive/`，排除已知Eight Boxes查看器并发旧批次；其他GPU应用未全面监测。完整耗时及逐算法FN/FP/深度分布见[1204实验报告](../../实验报告/1204.FastHDDA_VVGI_GPU验证与速度误差对比.md)，不得外推GI或把近似差异当提速。状态可视化非零颜色分支仍未由本轮关闭可视化的性能实验覆盖。旧`fast_hdda_vvgi_qa.py`要求与精确DDA深度相同，不适用当前参考偏移。

### 1127旧ID17历史命令（非当前验证入口）

以下命令仅记录旧精确边界适配，不代表当前ID17；会写旧目录，不应重新执行。

```powershell
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output C:/workspace/1124RayTracing/build/falcor-traversal/fast-hdda-vvgi-1127
./build/falcor-traversal/fast-hdda-vvgi-1127/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/fast_hdda_vvgi_qa.py
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/run_hdda_compare.py
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/analyze_hdda_compare.py --input build/falcor-traversal/fast-hdda-vvgi-1127/comparison --output 实验报告/数据/FastHDDA_VVGI参考对比.json
```

每场景/格子单独进程，1080p，20轮预热/100轮采样，逐轮随机算法顺序。包含DDA、绝对时间DDA、普通HDDA、打包HDDA、新旧FastHDDA；仅生成占用和层级，不构建JFA/ROMA。GPU追踪时间包含射线生成，不含建结构和可视化。`dda-absolute`是数值控制组，不是独立几何oracle；命中不一致和双方均命中时的深度差分别记录，不用miss退出时间计算命中误差。runner拒绝覆盖已完成档位，重测时指定新的`--output`。

## 验证与测量

```powershell
# 每档预热20轮、随机顺序测量100轮，构建3个独立进程样本。
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/run_benchmarks.py
# 上游GBuffer、路径追踪颜色与相机不变验证，关闭同步计时捕获整帧Profiler。
.\build\falcor-traversal\runtime\Mogwai.exe --headless --script C:/workspace/1124RayTracing/scripts/falcor-traversal/isolation.py
# 非整除分辨率、64方向ROMA、完整层级、any-hit、相机移动、预算保护。
.\build\falcor-traversal\runtime\Mogwai.exe --headless --script C:/workspace/1124RayTracing/scripts/falcor-traversal/qa.py
```

`benchmark.py`由Mogwai执行，配置文件通过环境变量`TRAVERSAL_EXPERIMENT_CONFIG`传入。没有配置时只跑Sponza 0.4档。源生成没有构建预热，3个独立进程样本与旧wgpu的3次预热/3次构建不完全同条件；追踪保持20/100轮。生成阶段现在还包含GPU实例顶点读取与坐标变换，旧实现这些步骤在CPU计时之外完成，应分阶段解释差异。

`saveResults()`只在有效启用后允许调用，保存紧密排列的float32 H×W×4原始数组。历史15种配置的计时、构建样本和控制组输出曾保存在`build/falcor-traversal/brixelizer-integrated/`。之前12种配置的原始数据保留在`build/falcor-traversal/final-trace/`，供逐像素回归对照。汇总默认写入`实验报告/数据/Falcor_Brixelizer追踪对比.json`，保留原有报告和归档JSON。

测量结果与差异解释见[接入实验报告](../../实验报告/1125.Falcor追踪实验Pass接入报告.md)。像素对照仅在双方均命中时比较深度；未命中返回的退出时间不参与命中距离比较。

## 当前全方案入口与历史分析

`run_full_compare.py --output <新目录>` 使用当前算法（包括 gvdb-source），不运行旧五个 adapter；native/Snap16 独立进程，需先协调 GPU 使用。当前尚未运行清理后的 GPU QA。

`analyze.py` 和 `analyze_full_compare.py` 是旧报告的离线分析器，引用旧名称不代表当前注册；后者包含固定1130历史模板与旧模式比较，只能分析对应历史归档，不能分析当前模式集合。不要用它覆盖历史报告。原始报告/数据/补丁保持原样。旧 WGPU [目录](../brixelizer-benchmark/README.md) 已禁用，仅来源归档。
