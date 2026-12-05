# 最终算法审查：固定 revisions/final

审查时间：2026-12-05；只读审查，未修改最终stage或运行PT。已逐项校验 hashes.json 的35个固定文件，全部SHA256匹配。范围包括最终NEE、Validate、默认preview/launcher以及之前Resolve数值修复。

## 结论

对推荐默认入口（Sponza、无外部direct、Standard diffuse+GGX材质、reuseDiffuse=0、native nonlinear SH），没有发现阻止交付诊断预览的新算法缺陷。已确认的修复可作限定通过。它仍不是完整原生执行组织复刻，也不是所有材质/所有灯光配置的物理正确性证明。

截至本次阅读，noise-final/complete.json 已完成512帧warmup+128帧测量，reuseDiffuse=false、linearSH=false、PTSeconds=0，rawNonfinitePixelFrames=0，rejectedDegenerateDirections=5、影响3个pixel-frame。严格>0 guard仍能捕获少数真正数值退化；没有以clamp输出掩盖该类异常。其他motion/fixture/profile结果由主agent统一记录；本agent不把进程启动或尚未完成的子项写成通过。

## 已确认修复

- rtr_stages.slang:30 Validate 在 do_the_thing 前 clamp A alpha>=6e-4，与原版reflection_validate一致，也与fresh trace一致。先前perfect mirror验证时使用alpha0的缺口已关闭。
- NEE使用Falcor EmissiveUniformSampler的solid-angle PDF、发光值和双端几何offset shadow，仅BRDF改成native clamped GGX的evaluate.value*cos，不再受Falcor delta material.eval恒0影响。未保留无用材质实例或activeLobes设置。
- rtr_stages.slang:85 镜面NEE乘LUT.preintegrated_reflection_mult，按原版lighting/spatial_reuse_lights:74/149做多重散射能量补偿，然后除reflection进入联合滤波；Composite同一reflection remod。没有重复乘F0、albedo或cos，也没有漏掉area→solid-angle PDF中的cos。
- rtr_stages.slang:75–83 同一可见light sample补A处direct diffuse emitter NEE：rho/pi*cos*Le/pdf*interface transmission。只在无external direct且非indirectOnly时写color与unfiltered，不写gatherDiffuse。现有primary路径FG时只有analytic NEE，而B sampled-emitter emission受抑制，因此新项补的是此前缺失的owner，没有与A处既有emissive NEE重复。
- Resolve保持WS小位移后旋转到VS的仿射等价重排，归一化前只拒绝非有限或length²<=0，未加入任意世界尺度下限；原native wi.z<1e-5判据保留。
- 固定preview.py:5默认reuseDiffuse=0，Open-KajiyaRTR.ps1也明确设0；preview将kajiyaLinearSH=False。host本身仍保留环境变量对照开关，直接绕过推荐入口或显式环境设置1不属于相同默认配置。

## 限定支持与未完成原生对齐

1. Native dedicated emissive NEE是half-resolution候选加spatial reuse，本地是full-resolution独立Falcor light sample加native BRDF与联合时间滤波。低alpha GGX在仅area-light sampling下可能极高方差；短跑非零/finite不等于perfect mirror已收敛。不得宣称执行数据组织完全原生。
2. rough diffuse reuse默认已关，所以之前“旧FG候选与新RTR验证估计器不一致”的额外本地风险不再阻塞推荐入口。打开reuse仍部分通过：native本身RTDGI与RTR的B bias、sun采样、screen feedback就不同且早退不更新RNG；本地旧Falcor B BSDF/LOD0/独立SG又增加差异。不能把这个开关重新打开后沿用默认通过声明。
3. 材质桥接保留Falcor diffuseReflectionAlbedo与F0，避免重复metalness衰减，但未复刻native中间metalness albedo boost；透射、多层、复杂材质不受完整支持声明覆盖。
4. Primary diffuse emitter NEE的无external-direct所有权已明确；RTXDI/外部direct组合、任意direct/indirect debug通道语义仍需单独回归。镜面emitter NEE按native组织进入RTR共同滤波，本就与严格“仅间接反射”输出语义不同。
5. 原版有偏BRDF sampling、PDF clamp、resampling/resolve renormalization仍保留；本轮没有PT参考，不能证明绝对亮度与PT无偏一致，也不能把未发生NaN当成能量无偏证明。

## 临时工具说明

instrument_resolve.py不属于永久估计器；最终Resolve新增的diffuseReflectance counter写入会覆盖旧tap同名通道，继续插桩必须临时去掉/替换counter写入再读tap。该工具状态不影响未插桩的final快照或推荐preview。
