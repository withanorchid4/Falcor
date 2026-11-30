# Falcor追踪实验Pass

`RayTraversalExperiment`是独立、默认关闭的RenderPass。没有修改任何原有渲染图；加载插件不会自动创建或启用实验。Pass只读取场景和相机，不设置相机抖动、景深、位置、镜头参数或原始颜色缓冲。

## 构建和使用

完整Falcor环境中，构建CMake目标`RayTraversalExperiment`。本机已有兼容Release运行库时，也可只构建插件并创建隔离运行目录：

```powershell
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor
.\build\falcor-traversal\runtime\Mogwai.exe --script C:/workspace/1124RayTracing/scripts/RayTraversalExperiment.py
```

辅助构建器检查关键ABI头文件，复用已构建的Falcor运行库、依赖和标准插件，不构建或修改参考工程。新插件输出在当前工作区`build/falcor-traversal/`。运行时需要保留当前源码目录中的Slang文件。完整CMake构建不依赖上述参考路径。

在Mogwai中加载场景，进入实验Pass的UI，开启`Enable experiment`并选择算法。默认每像素一条主相机射线，8×8工作组，按当前图的输出分辨率dispatch，越界线程返回。使用Falcor相机的pinhole计算，禁用本Pass的抖动和景深，但不改变共享相机。与独立实验一致，查询范围为0到1e30，不应用相机裁剪面。

输出均是独立资源：

- `result`：RGBA32Float，分别为世界距离、访问次数、命中标记、诊断位。bit0表示SDF回退，或Brixelizer诊断版达到块内步数限制；bit1表示遍历预算耗尽。ROMA访问次数单位是读取的32-bit word；Brixelizer记录SDF采样次数；HWRT不提供内部步数，返回0。
- `color`：深度或访问次数可视化，RGBA8Unorm；预算耗尽显示红色。

关闭时`execute()`直接返回，没有构建、追踪、可视化或GPU计时调用，并释放内部缓存。默认脚本不连接原图；若手动把实验加入已有图，只有标记/消费实验输出时才会执行。图自身可能分配输出纹理；关闭/构建期间的实验输出不代表有效结果，查看UI状态是否`Ready`。启用后会增加GPU耗时与显存占用，无法保证帧率不变。

## GVDB源码移植对照（2026-12-01）

新增独立`gvdb-source`，按上游HDDAState/rayCast/raySurfaceVoxelBrick与8³拓扑移植，不替换旧`hdda`。保留原epsilon、tie规则和256次迭代上限；只做接口适配与两处内存安全保护。flags数值2表示原迭代上限、4表示总watchdog；visits计主/叶/上升循环，不能与其他算法按同成本解释。构建采用本地矩形候选节点池，不是上游稀疏分配器。实际细网格性能明显恢复，但合成边界有未通过项，不能当作生产就绪替换。见[移植报告](../../实验报告/1201.GVDB源码忠实移植.md)。

## 算法和开关

| algorithm | 数据 |
|---|---|
| `sdf` | GPU SAT体素化、JFA+1、R8三维纹理、硬件三线性插值 |
| `sdf-enhanced` | 同一距离场，`omega`控制超松弛和回退 |
| `dda` | 占用bitset，保留原增量DDA |
| `hdda` | 二倍OR层级，最高64格 |
| `hdda-packed` | 默认Godot debug固定提交10位定点8/4/1步进，RG32Uint叶块＋R8Uint区域纹理；`packedFullLevels=true`显式切回旧浮点完整层级，并非Godot模式 |
| `hdda-packed-legacy` | 保留原浮点64/8/4/1基线；`packedFullLevels=true`为原完整二进制层级 |
| `fast-hdda` | 保留旧版：同一块打包数据，1/4/8/64统一分层步进；整数节点跨越代替浮点退出时间判断 |
| `fast-hdda-vvgi` | 参考用户提供的VVGI源码适配：1/4/16/64、占用地址缓存、下降不重建位置；复用packed布局，保留无epsilon的整数边界规则，不是源tMax/epsilon流程的逐字复刻 |
| `roma-snap` / `roma-nosnap` | 全场景多方向位图，开启/关闭方向吸附 |
| `hwrt` | Falcor场景AS上的硬件inline RayQuery，三角形强制不透明 |
| `brixelizer` | 16/4/1砖块AABB树跳空，稀疏R8 atlas内SDF marching |
| `brixelizer-dense` | 同一AABB树，读取密集场，诊断层级成本 |
| `brixelizer-atlas-8` | 块内最多8步的有损诊断，不作正式结果 |
| `brixelizer-dense-manual` / `brixelizer-atlas-manual` | 相同全局权重的手工三线性控制组，不参与正式计时 |
| `dda-absolute` | 不累加边界时间的DDA正确性控制组 |
| `aabb-roma-brick-snap16` | 独立直接几何建场、单体积16/4/1 AABB、brick-local 16向7³占用，R8Uint 8×8 tile；混合Snap近似 |

属性包括`enabled`、`algorithm`、`cellSize`、`paddingCells`、`omega`、`packedFullLevels`、`romaAngular`（4/8，即16/64方向）、`romaResolution`（0保持格子大小）、`anyHit`（ROMA）、`synchronousTiming`和`memoryLimitMiB`。

Python中可通过`graph.getPass("Experiment")`取得实例，设置`enabled`、`algorithm`、`cellSize`，调用`setOmega()`、`rebuild()`、`getStats()`、`saveResults(path)`。静态场景缓存构建结果；相机变化只更新射线，几何移动、网格变化或场景重编译会使数据失效。几何重建会等待旧资源退役，构建期间原渲染继续运行。当前以静态三角场景为主要测试目标，未提供高效动态场景更新。

开启`synchronousTiming`才使用同步GPU时间戳并读回阶段耗时，供离线实验使用；正常交互默认关闭，可用Falcor自身Profiler查看Pass耗时。同步计时包含CPU等待，会影响整帧测量，所以整帧验证另行关闭同步计时。`steadyPassMs`是追踪与可视化GPU时间之和，不是整帧时间，也不包含重建。

## 生成和资源限制

首次启用、改变格子或场景几何后，才在GPU上读取实例顶点/变换、执行保守triangle-box SAT体素化。SDF、层级和ROMA均按所选算法延迟构建。未经过CPU重新加载glTF/FBX，不读回几何来建场。ROMA仍是全场景版本，未实现空间分块。

Brixelizer复用独立实验的单层追踪适配：每8³样本砖块覆盖7³格子间隔，砖块AABB为18 bit、中层AABB为30 bit，顶层为float边界；正式版限制每射线512次SDF采样、4096次层级访问。GPU分类压缩后回读一个活动砖块计数，用来分配2的幂尺寸atlas，再通过R8 UAV直接拷贝样本。此适配仍先生成完整密集SDF，不是AMD原生稀疏生成；当前配对测试也保留密集场缓存。每次构建额外抽查8192个atlas字节，检查不计入构建/追踪GPU时间戳。计数回读另见`brixelizerCounterReadbackMs`，CPU分配、编译和验证也不在GPU建场时间内。`brixelizerBytes`只计atlas＋AABB树，不能当作进程总显存。

这不是完整Brixelizer GI：未接入原版级联、距离编码、动态更新、GI着色或次级射线调度。上游许可见插件目录`LICENSE-AMD.txt`。

源网格完整覆盖Falcor场景包围盒，每侧默认3格。占用为1 bit/体素；SDF临时种子采用双分块ping-pong。ROMA最多三个2GiB缓冲，方向表与独立实验PCG64(seed=2023)默认方向一致。大分配同时检查实验上限和D3D12实时显存预算；预算不足时记录错误并关闭实验，避免继续分配。

高密度广场连续重建会叠加底层延迟释放与缓存的峰值，可能触发预算保护。离线套件使用每场景/档位一个新进程，生成样本另开新进程，区分稳态追踪和重建峰值。没有通过减小场景或缩减网格来绕过最细档。

软件方法命中体素盒或近似距离场，HWRT命中原三角形，精度不同。当前全部按不透明几何处理，没有材质透明裁剪，也没有接入GI着色、法线或材质恢复。ROMA snap会改变方向，不能将其速度视为同一条原始光线的等精度加速。

## 官方原生建场独立路径（新增）

`amd-brixelizer-native` 与旧 `brixelizer` 完全不同：独立 `NativeBrixelizer` 组件直接调用 SDK DX12 backend、`ffxBrixelizerContextCreate/BakeUpdate/Update`，查询直接 include 官方 `ffx_brixelizer_trace_ops.h` / `FfxBrixelizerTraverseRaw`。不使用旧 buildBase/JFA/custom atlas。SDK 核心无需 patch，许可保留于 SDK 和本目录引用的 `LICENSE-AMD.txt`。默认仍关闭，旧算法保留。

```powershell
# 可选：全新 SDK 目录 bootstrap（不修改独立 sample）
./scripts/falcor-traversal/bootstrap_native.ps1 -SdkRoot C:/workspace/1124RayTracing/build/amd-native/FidelityFX-SDK -CMake 'C:/Program Files/Microsoft Visual Studio/2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe'
python -I scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output C:/workspace/1124RayTracing/build/falcor-traversal/native-integration-dev --native-sdk C:/workspace/1124RayTracing/build/amd-native/FidelityFX-SDK
# 小分辨率 + DX12 debug layer
./build/falcor-traversal/native-integration-dev/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/native_integration.py
# 120 帧 native 预热、100 帧正式；旧算法各20/100独立查询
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

```powershell
python -I scripts/falcor-traversal/run_brick_roma.py --scenes sponza emerald-square --cells .2 .4
./.venv-sdf/Scripts/python.exe -I scripts/falcor-traversal/analyze_brick_roma.py
./build/falcor-traversal/brick-roma-snap16-1126/runtime/Mogwai.exe --headless --enable-debug-layer --script C:/workspace/1124RayTracing/scripts/falcor-traversal/brick_roma_qa.py
```

runner使用独立进程隔离驻留资源、seed20261126随机**模式顺序**，并非逐帧随机交替；普通20/native120预热后100样本。输出仅在`build/falcor-traversal/brick-roma-snap16-1126`，未覆盖旧结果。详见本轮中文实验报告。

## VVGI参考FastHDDA对照（1127）

保留旧`fast-hdda`；新增`fast-hdda-vvgi`，不覆盖旧实现和归档。参考源为用户提供的`VVGITrace.fxh::VVGI_TraceHDDANewMethod`，来源身份未独立验证；这是精确边界适配，不是原VVGI完整布局/clipmap/tMax/epsilon实现。仅旧模式与新版稳态查询同轮比较，不能据此代表原VVGI性能。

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
# 需要旧ROMA对照数据和原始.npy；生成汇总及像素差异统计。
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/analyze.py
```

`benchmark.py`由Mogwai执行，配置文件通过环境变量`TRAVERSAL_EXPERIMENT_CONFIG`传入。没有配置时只跑Sponza 0.4档。源生成没有构建预热，3个独立进程样本与旧wgpu的3次预热/3次构建不完全同条件；追踪保持20/100轮。生成阶段现在还包含GPU实例顶点读取与坐标变换，旧实现这些步骤在CPU计时之外完成，应分阶段解释差异。

`saveResults()`只在有效启用后允许调用，保存紧密排列的float32 H×W×4原始数组。当前15种配置的计时、构建样本和控制组输出默认保存在`build/falcor-traversal/brixelizer-integrated/`。之前12种配置的原始数据保留在`build/falcor-traversal/final-trace/`，供逐像素回归对照。汇总默认写入`实验报告/数据/Falcor_Brixelizer追踪对比.json`，保留原有报告和归档JSON。

测量结果与差异解释见[接入实验报告](../../实验报告/1125.Falcor追踪实验Pass接入报告.md)。像素对照仅在双方均命中时比较深度；未命中返回的退出时间不参与命中距离比较。

包含Brixelizer的全方案重测与数据汇总：

```powershell
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/run_benchmarks.py --output build/falcor-traversal/brixelizer-integrated
.\.venv-sdf\Scripts\python.exe scripts/falcor-traversal/analyze.py --input build/falcor-traversal/brixelizer-integrated --output 实验报告/数据/Falcor_Brixelizer追踪对比.json
```

结果见[Brixelizer接入对比报告](../../实验报告/1125.Falcor_Brixelizer接入对比报告.md)。旧独立版的实现和数据保持原样，见[独立Brixelizer实验](../brixelizer-benchmark/README.md)。
