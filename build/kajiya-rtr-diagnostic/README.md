# Falcor Kajiya FG / RTR 诊断版

完整修复、验证与风险见 [修复报告.md](C:/workspace/1116GitFalcor/Falcor/build/kajiya-rtr-diagnostic/修复报告.md)。正式实现没有修改。

双击本目录 run-kajiya-rtr.cmd 打开私有 Mogwai、shader 和 RTXGIDDGI 插件。场景为常规 Sponza 原始 PBR 材质，已有 Atrium Sun 强度 50，点光和环境关闭。

查看入口默认采用原版 Geomerics SH，关闭原版可选的 RTDGI 粗糙候选复用，让 RTR 独立生成候选。TAA、运动模糊和额外 Accumulation 关闭，保留原版内部滤波。Display.dst 显示完整画面，ReflectionDisplay.dst 显示反射。

固定参考源码为 C:\workspace\1116GitFalcor\kajiya 的 9fdec0f074f9f822d395f9cfd041b58749e32303。当前沿用原版 RTR 候选、重采样、重建和内部滤波主体；场景、材质、光源与求交通过 Falcor 桥接。

已修复采样序列、LUT 方向、历史验证、纹理足迹、B 粗糙度、随机流、缓存插值、微小向量消减、资源生命周期与发光贡献缺口。最终 Sponza 静态原始数值检查通过，但有限反射亮点仍存在。完全镜面与发光光源 NEE 的短时颜色测试未通过；原版光源半分辨率空间复用尚未移植，不能把当前版本视为所有材质与光照条件下的完整等价实现。

构建顺序：setup.py → patch_host.py → generate_shaders.py → patch_texture_inputs.py → build.py。全部 12 个 pass CPU 翻译单元使用私有头重新编译。source、runtime/shaders、runtime/plugins/RTXGIDDGI.dll 都在本目录，共享数据目录不写入。

最终快照位于 revisions/final，核验入口为 verify_final.py，结果为 verification-final.json。本轮 PT 使用 0 秒。

Git 显式跟踪本目录的手写源码、脚本和报告。运行目录、生成的 C++/shader 副本、二进制、截图、日志及实验数组保留在本机，不随提交保存；报告中的实验附件链接指向这些本地文件。

当前构建脚本沿用本机路径，要求已有 Falcor Release 构建及 MSVC 编译记录、本地固定版本 Kajiya 源码和 blue-noise-sampler 0.1.0 的 Cargo 源码。setup.py 会创建隔离运行目录，patch_host.py 和生成器会重建源码副本；verify_final.py 的实验快照核验另外依赖本地 revisions/final 和清单。
