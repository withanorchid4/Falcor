# ROMA 复现

依据 Zeng 等人的 [ROMA（EGSR 2023）论文与作者项目页](https://zheng95z.github.io/publications/roma23)，自行实现 Algorithm 1/2。截至2026年11月25日，检查作者项目页、作者公开仓库和公开检索，未找到可用源码/许可证；这里不是官方代码移植，也未复制第三方实现。

## 已实现

- 复用当前GPU SAT体素化作为基础占用图，支持uint32和bitset输入。
- 半球等面积concentric分层采样，默认4×4候选方向；正反方向共享占用图。使用逆映射直接找到方向所在分层，不逐个点积搜索。
- GPU重采样基础占用，生成每个方向的完整占用图，沿深度轴打包为32-bit列；一列可含多个word。最多三个缓冲分块，适配大场景绑定容量限制。
- `snap`：吸附到候选方向，位移/掩码后用`firstTrailingBit`或`firstLeadingBit`查找首个占用体素。
- `nosnap`：保持原始方向，执行完整XY列DDA；每段计算射线在当前列内穿过的Z区间，屏蔽区间外的bit，再位扫描。没有默认8列截断。
- closest-hit / any-hit两种查询。Python `compile_roma(..., tmin=..., tmax=..., any_hit=True)`支持有限射线区间；any-hit只返回可见性，深度分量不代表最近命中。
- 与其他方案共享相机主光线；另有从主光线体素命中面生成的余弦加权漫反射光线。所有算法接收完全相同的显式输入，产生光线的过程不计入追踪时间。
- 独立CPU重采样与体素盒求交验证、源网格上的方向吸附控制组、旋转网格误差检查；GPU生成与追踪分开计时。

## 运行

```powershell
# 现有世界格子档位：每个旋转网格完整覆盖源网格，维持相同格子大小
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme all --scene sponza --cell-size 0.2 --with-sdf --sdf-omegas 1 1.1 1.2 1.4 1.6 --roma both --roma-query both --validate
# 论文尺度：128³基础网格，16个128³旋转网格，漫反射次级光线
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme all --scene sponza --cube-resolution 128 --roma-resolution 128 --roma-angular 4 --ray-workload diffuse --with-sdf --roma both --roma-query both --validate
# 原始方向模式 / 64个候选方向
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme dda --scene sponza --cell-size 0.2 --roma nosnap --roma-angular 8 --validate
# 独立验证
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_roma.py
```

`--roma snap|nosnap|both`显式开启独立ROMA分支；不改变四种DDA/HDDA的选择关系。`--roma-query closest|any|both`默认closest；`--roma-angular N`指定N²候选方向，`--roma-seed`固定方向随机种子。默认预热20轮、追踪100轮；旋转占用图预热3次、生成3次。

`--roma-only`可只计时选中的ROMA模式，不构建DDA/HDDA层级；如果显式指定`--validate`，仍会运行未计时的DDA误差控制组。`diffuse`负载还需要未计时的主光线DDA来确定采样面。

默认旋转网格沿各轴保留世界格子大小，因此大场景可能占用大量显存。可用`--roma-resolution 128`固定每个旋转图为128³，但这会调整各视图、各轴的实际格子大小，JSON完整记录，不能声称与细格子场等精度。`--cube-resolution`用于额外的论文尺度实验；日常仍使用`--cell-size`。

## 复现边界

论文的O(1)建立在方向对齐与固定列深上；本实现允许任意列深，扫描word的次数随列深增加。关闭snap后还需跨列，不能宣称任意射线O(1)。两种模式都包含方向选择和坐标变换的实际GPU开销。

本次只测试生成与相交查询，尚未包含论文的跨帧候选方向/位置抖动、NRD/TAA和RSM光照注入。基础占用使用SAT计算体素化，代替论文三方向光栅化/ROV。论文DF基线是float16、三级mipmap、最多64步；我们的现有SDF是Godot式R8、单层、最多512步，不能直接把不同GPU/场景的论文加速比当成达标阈值。wgpu入口未提供HWRT管线，本文实验不将CPU求交或完整Falcor渲染帧冒充HWRT基准。

漫反射负载使用体素面法线、1.5格法线偏移、固定随机种子；它不是论文最终GI画面的完整复刻。所有速度收益应同时参照方向吸附与占用旋转误差，不能当作原三角网格等精度加速。
