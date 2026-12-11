# Lumen Screen Probe 与 Kajiya RTDGI 开销对比（AO 均关闭）

2026-12-10；当前 Falcor 移植，基于提交 `99bdfe93`。本次仅新增测量脚本与报告，未修改渲染算法。

## 条件

- NVIDIA GeForce RTX 5070，驱动 621.47，D3D12 Release；SponzaLambert，固定相机。
- 相机位置 (-9, 1.6, 0)，目标 (8, 2.5, 0)，焦距 18、frameHeight 24。仅 Atrium Sun=50；关闭环境与发光光源。
- 两边 `comparisonLighting=True`，硬件三角形光追、共同 B 点照明，停用外部照明缓存。
- 用户要求两边 AO 均关闭；已验证 AO 执行阶段消失、实际 AO 射线数为 0。没有进行预算强制对齐。
- 每条件 3 批，按 A/B、B/A、A/B 顺序交替；每批预热 512 帧及 profiler 8 帧，实际记录 768 帧，共 2304 个 GPU 时间样本/条件。
- 射线预算另取 12 帧；计时期间关闭诊断计数和 GPU 回读。场景加载/shader 编译/预热均不在 capture 内。未计算 PT。
- 开始前 GPU 利用率 0%；全程每 0.5 秒采样进程和 GPU 状态，203 次采样未发现其他 Falcor/Mogwai。Steam 注册的背景上下文仍存在，不能声称完全硬件独占。未修改 GPU 锁频或电源设置。

## GPU 耗时

FG 时间 = 完整 GI pass − 共同 PrimaryShading，包含 FG 内部的拷贝、dispatch 和同步开销；不是整帧耗时。

| 分辨率 | Lumen FG 均值 / P95 | RTDGI FG 均值 / P95 | Lumen FG 耗时减少 | 完整 GI pass：Lumen / RTDGI |
|---|---:|---:|---:|---:|
| 1280x720 | 0.7528 / 0.7583 ms | 1.1781 / 1.1922 ms | 36.1% | 1.1082 / 1.5340 ms |
| 1920x1080 | 1.5102 / 1.5173 ms | 2.5968 / 2.6156 ms | 41.8% | 2.2508 / 3.3405 ms |

3 批均值的相对极差均小于 0.4%。GPU 未锁频：1080p 计时窗口采样的图形频率均值约为 Lumen 2931 MHz、RTDGI 2885 MHz（差约 1.6%），包含自动功耗/频率行为的影响。以下结论只适用于本场景、视角及当前实现；不是等画质实验，也不能推广为所有场景的算法排名。

## 1080p 光追预算与分配容量

| 项目 | Lumen | RTDGI |
|---|---:|---:|
| 新候选射线/帧 | 526448 | 512032 |
| 历史验证射线/帧 | 0 | 170667 |
| B 点直接光阴影射线/帧 | 298514 | 339467 |
| AO 射线/帧 | 0 | 0 |
| FG 射线合计/帧 | 824962 | 1022166 |
| FG 工作资源逻辑容量 | 271.3 MiB | 308.0 MiB |

两边共同主表面的阴影射线均约 1130594 条/帧，未混入上表的 FG 合计；本场景两种 delta 直接反射射线均为 0。
工作资源逻辑容量不等于进程总显存：不含渲染图输入输出、场景/BVH、不可变采样纹理、driver heap、program/descriptor；共同直接光历史另为 158.2 MiB/方法。AO 关闭后当前实现仍保留 AO 缓冲分配，因此该容量也包含停用 AO 资源。RTDGI 的 AO 同时辅助空间重用/滤波；关闭时相关权重使用无遮挡值，并非仅在最后少乘一个系数。

## 差距在哪里

1080p 各阶段均值（ms）：

| 路径 | 主要阶段 |
|---|---|
| Lumen | 布点+重要性采样 0.280；光追 0.366；方向处理+irradiance 0.124；全分辨率积分 0.244；时间重建 0.470 |
| RTDGI | native 数据桥接 0.322；重投影与 invalidity 0.288；候选+验证光追 0.447；reservoir 时空重用 0.541；resolve 0.427；最终滤波+合成 0.567 |

两者光追阶段约只差 0.081 ms，而 FG 总计差约 1.087 ms。较大差距来自当前 RTDGI 移植的数据桥接、reservoir 重用和 resolve 等计算，并不只是射线条数。该 bridge 成本是当前 Falcor 适配的一部分，不能等同于原生 Kajiya 引擎的固有开销。

## 并发程序会不会影响

会。其他渲染进程共享 GPU 算力、带宽和调度；显存紧张还可能导致驻留/搬运开销。即使窗口没有在前台，程序也可能继续渲染。Falcor 的 `Clock::pause()` 仅暂停时间；`SampleApp::renderFrame()` 仍调用渲染器，因此不能把“暂停动画”当作“停止 GI”。真正的 renderer pause 会跳过渲染器，但 UI/blit/present 仍可产生少量负载；可靠对比优先退出其他渲染实例并监测 GPU。
本轮未检测到其他 Falcor/Mogwai；先前带 AO 的旧计时存在并发不确定性，不用于本次性能结论。

## 可复现入口和原始数据

- 测量：`tests/ddgi/mature_fg_cost.py`，设置 `FG_COST_OUTPUT` 为新的绝对目录，用 Release Mogwai `--headless --deferred --device-type d3d12 --script ...` 运行。
- 检查：`python tests/ddgi/check_mature_fg_cost.py build/mature-fg-cost-20261210-02`。
- 原始 profiler records、预算、源码/DLL 哈希、环境、进程采样、GPU 状态和运行脚本保存在 `build/mature-fg-cost-20261210-02/`；`checked.json` 为汇总。
- 被用户中途要求停止的 AO-on 运行 `...-01` 不纳入本报告。
