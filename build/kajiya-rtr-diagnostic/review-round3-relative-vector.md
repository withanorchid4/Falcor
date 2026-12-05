# 第三轮：Resolve 相对向量的数值稳定修复方案

审查仅限诊断实现。原版算法与 Falcor 均需要从中心反射点 A 指向被重用命中 B 的方向；这里不改变采样分布、ReSTIR 权重、PDF 或滤波参数。

令相机 world→view 仿射变换为 V(P)=R·P+t，中心有偏射线原点为 A，被重用射线原点为 S，命中为 B，原版中心偏置为 c=0.5。原版计算：

`d_vs = V(B) - lerp(V(A), V(S), c)`

精确实数下等价于：

`d_ws = B - lerp(A, S, c)`

`d_vs = R · d_ws = direction_world_to_view(d_ws)`

因为 lerp 权重和为1，t 完全抵消。修复先算局部相对世界向量，再只应用旋转，属于同一几何量的稳定求值次序，不是新的方向估计器。它也让 Resolve 已使用的 center_to_hit_ws 与 center_to_hit_vs 在坐标意义上保持一致。

本次有直接证据：`noise-r1-geometry/raw-error-1.npz` 的异常像素 (507,22) 记录 `center_to_hit_vs=(0,0,0)`，但 `center_to_hit_ws=(3.5762786865234375e-7,0,0)`；相机和 BRDF wo 有限。两个大 view 坐标的分别变换及相减把有限微小方向抵消为零，normalize(0) 生成 NaN，随后比较 `wi.z < 1e-5` 对 NaN 为 false，进入 BRDF 并污染 RGB accumulator。LUT、reservoir W 都有限，已排除它们作为这批异常的根因。

修复应限于 USE_RESTIR 分支，在构造 center_to_hit_ws 后检查向量及其 length² 均有限、length²严格大于0，再由 world 相对向量生成整个 center_to_hit_vs。后续距离、measure conversion、wi 等统一使用这个稳定向量。非 ReSTIR 分支的 world 向量目前没有初始化，不能无条件套用该变量。

不应引入1e-4、1e-8等任意几何距离阈值。本次证据本身就是约3.6e-7的有限方向，阈值会人为丢掉原本可定义的近处贡献，带来接触区域变暗。严格零/非有限检查只拒绝无方向或不可表示的数据；需记录拒绝频度，避免把大量路径丢弃误报为噪声优化。

该重排在实数算法下无新增能量偏差，在 fp32 实现下会改变极近命中的舍入结果，因而亮度、噪声和 sample rejection 都可能有小幅变化，不能宣称与原版逐 bit 相同。RGBA16F 命中偏移仍限制近处方向精度；此修复恢复被 view 相减丢掉的有效方向，并不能保证所有微小方向已经准确。特别是锐利反射/几何接触处，应以修复后 raw finite、guard频度、静态亮度与运动表现共同验收。

原版同样采用两个 view 位置相减，因此这是继承自原版的数值脆弱性在本地场景/精度条件下被触发。不能把它写成已经证明的 Falcor 特有算法移植错误，也不能声称原版所有场景都会出现同样黑点。
