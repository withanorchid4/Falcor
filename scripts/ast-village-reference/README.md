# 作者程序化村庄与 Sphere Tracing 对照

独立 WGPU/D3D12 compute 实验，不修改 Falcor 插件，不使用体素化、JFA、距离纹理或空间剔除。
依赖复用仓库 `.venv-sdf` 中的 `wgpu`、`numpy`、`Pillow`。

## 来源与还原边界

- 作者仓库：https://github.com/Csabix/SDF-Rendering-Engine
- 固定 revision：`26f0621734d318b10ebb8414c6806f8d5cffcf4b`，MIT；原始场景、基本函数与许可证保存在 `upstream/`。
- 移植 `aprajafalva2.frag`：6 圈、42 栋房屋；保留原文 `3.14`、位置、尺寸、CSG、半球屋顶、地面及每次查询遍历全部房屋。`USE_CONVEX_OPT` 未启用，与原始 primitives 默认一致。
- 位置是场景常量，在 CPU 计算后以 float32 上传，避免每次查询重算 cos/sin；距离仍在 GPU 即时计算。CPU/GPU 和解析参考共享这些常量，未用网格或缓存距离。不能宣称逐指令复现作者 GLSL。
- 作者有其他场景变体。没有证据确认该 revision 和相机就是论文图中配置；两个相机是本实验固定配置，见代码及原始 report。
- AST 使用论文 Algorithm 3 公式，与当前 1203 目录算法一致；作者 GitHub 的旧 draft 带额外 `max(...,0.6)` 和不同退出写法，未将其当正式论文算法。

## 统一条件

相同像素中心射线、float32 SDF、绝对距离阈值、2048 次真实查询预算、2000 世界单位射线范围。场景单位不擅自换算成米。

- `st`：普通 Sphere Tracing。
- `w1.2`：沿用已有工程的 1.2 倍步长，失败后退回并永久改为普通 ST；不是论文 Algorithm 2 每轮继续尝试松弛的变体。
- `ast0.8`：2018 AST，额外预测距离权重 0.8；`ast0.95` 补充权重检查。
- `ast0`：退化控制，应与 ST 完整输出逐位一致。

AST 首步用普通 ST 初始化；分母不大于 `1e-7` 或预测负半径时禁用额外步长；到有限尾距时用普通步长。失败查询计入采样数；先验证试探点，再判断命中。
不是论文固定迭代/像素锥/多分辨率的完整复现，也不与旧 Falcor 耗时直接横比。

## 误差参考与计时

CPU float64 独立解析求交：box slab 区间作墙体减孔、球区间与半空间取交作屋顶、最后与地面及全部房屋取并。参考不调用 SDF，不依赖高迭代 ST。它使用与 GPU 相同的 float32 射线和房屋常量。

深度误差以双方命中射线的绝对 ray-t 差统计，另报 FP/FN、预算、非有限值、超过 0.1/1 单位的尾部数量。全地面视角最终都命中，FP/FN 为零并不代表命中了同一个物体。有限阈值可能在轮廓附近提前命中，出现大深度尾部，不能仅凭 P95 宣称全部射线准确。

GPU timestamp query 只包围追踪 pass，排除解析参考、上传、编译、读回、图片生成。每进程 10 轮预热、30 轮随机交替测量；主条件 3 独立进程。必须显式选择 RTX 5070 的 D3D12 adapter，不能仅选择第一个同名 adapter。Vulkan 小 QA 的 timestamp 异常，仅留作排错，正式数据不使用。

```powershell
.\.venv-sdf\Scripts\python.exe -B scripts\ast-village-reference\test_reference.py
.\.venv-sdf\Scripts\python.exe -B scripts\ast-village-reference\benchmark.py --out build\ast-village-1204\qa-d3d12 --width 160 --height 90 --qa-only --frames 3 --warmup 2
.\.venv-sdf\Scripts\python.exe -B scripts\ast-village-reference\run_suite.py
```

GPU 实验应独占运行；脚本不会自动结束其他应用。`run_suite.py` 复用已有报告和输入 hash 匹配的解析参考；要重测请指定新的 `--out`。原始数据在各进程目录下，包括射线、全部像素输出、参考深度、全部时序样本及配置。
