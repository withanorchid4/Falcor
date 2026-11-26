# AMD原生Brixelizer GI本地实验

使用[官方FidelityFX SDK v1.1.4](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/tree/v1.1.4)，固定提交`c6efa6bf7f2027b3ec94f28578bb5965eabb9e55`。源码、编译产物及运行结果都在忽略目录`build/amd-native/`。本目录只保存复现脚本和宿主补丁，不修改Falcor实验Pass。

## 本机交互运行

在仓库根目录执行：

```powershell
& scripts/amd-brixelizer-native/launch.ps1
```

打开已编译的原生示例，加载当前`media/Sponza/Sponza.gltf`和实验相机。WASD/鼠标移动；F1显示设置，F2显示Profiler。`Output Mode`可切换Example Shader、Diffuse GI、Specular GI等。`Enable GI`控制最终照明混合。

当前入口使用正午太阳、曝光1.5、IBLFactor=0，便于观察直接光与GI差异。原模型、材质贴图和几何不变；单独生成一个添加了相机的glTF描述，资源URI改成相对路径以兼容Cauldron加载器。

## 重新构建

```powershell
& scripts/amd-brixelizer-native/build_native.ps1
```

使用本机VS2022及其自带CMake；先编译SDK的DX12 Release，再编译`FFX_BRIXELIZER_GI`的ReleaseDX12。需要已有`.venv-sdf`及NumPy。脚本在已有SDK上检查提交和补丁状态，遇到冲突会退出，不覆盖其他编辑。

官方支持纹理来自`ffx-sdk-media-bundle-26062024.zip`。`fetch_support_media.py`通过HTTP Range只提取16张噪声图、BRDF LUT和两张IBL，而不下载3GB无关场景；逐文件验证ZIP CRC，并记录SHA256到`build/amd-native/support-media.json`。

## 性能与截图

```powershell
# 官方默认砖块0.2，最细SDF样本间距约0.0286。
& scripts/amd-brixelizer-native/run_native.ps1 -Mode gi -BrickSize .2
& scripts/amd-brixelizer-native/run_native.ps1 -Mode trace -BrickSize .2
# 砖块1.4对应最细样本间距0.2；仅查询最细级联。
& scripts/amd-brixelizer-native/run_native.ps1 -Mode trace -BrickSize 1.4 -EndCascade 0 -RunName trace-single-brick-1.4
# 容差收紧诊断：会出现大量未命中，不作为有效性能结果。
& scripts/amd-brixelizer-native/run_native.ps1 -Mode trace -BrickSize 1.4 -EndCascade 0 -SolveEpsilon .02857143 -RunName trace-single-strict-brick-1.4
.venv-sdf/Scripts/python.exe scripts/amd-brixelizer-native/summarize.py
```

后台运行隐藏窗口，不弹出交互控制；每次内容加载后预热120帧，测240帧，自动保存截图、配置、Cauldron日志和原生GPU计时。`-Mode`还支持`direct`、`normal`、`diffuse`、`specular`。同一RunName重复运行会保留旧时间戳文件，汇总采用最新一次。

## 1126 trace-only公平对照

新增`trace-only`，保持同一主射线生成及`FfxBrixelizerTraverseRaw`，仅写`float4(depth, iter_count, hit, 0)`；`shaded`保留原Example距离着色（不是额外光照/法线模式）。默认仍正常渲染。`-FloatOutput`使两者写独立RGBA32Float RT，匹配Falcor result，避免原HDR颜色格式差异；它不连接显示，故此模式截图不是结果验证。`-SkipGIUpdate`独立跳过GI更新、历史拷贝和延迟照明，但不跳过原生Brixelizer建场/更新；两者A/B必须一致设置。`-ExportRaw`用于单独质量检查，增加第二个UAV写入，**不要用于正式性能**。原始结果退出时无计时读回，保存在运行目录`native-trace-result.bin`。

```powershell
# 从项目根目录运行。三个独立进程/模式；原始输出保留在新的final目录。
foreach($r in 1..3) {
    foreach($mode in @('shaded','trace-only')) {
        & scripts/amd-brixelizer-native/run_native.ps1 -Mode $mode -BrickSize 1.4 -EndCascade 0 -SkipGIUpdate -FloatOutput -RunName "$mode-final-1126-r$r"
    }
}
# 独立验证运行，不混入性能样本
& scripts/amd-brixelizer-native/run_native.ps1 -Mode shaded -BrickSize 1.4 -EndCascade 0 -SkipGIUpdate -FloatOutput -ExportRaw -RunName shaded-raw-1126
& scripts/amd-brixelizer-native/run_native.ps1 -Mode trace-only -BrickSize 1.4 -EndCascade 0 -SkipGIUpdate -FloatOutput -ExportRaw -RunName trace-only-raw-1126
.venv-sdf/Scripts/python.exe -I scripts/amd-brixelizer-native/compare_trace.py --output build/amd-native/trace-compare-1126/summary.json
```

`trace-only-sample.patch`保存完整sample差异，`trace_only_patch.py`检查并幂等应用（也兼容旧sample-harness版本）。旧补丁仅应用framework部分，新sample补丁替代旧sample部分。构建工具从项目目录传绝对SDK路径运行，Python用`-I`。SDK core不改。注意SDK `iter_count`混合顶/中层、砖访问及SDF采样，**不是Falcor的SDF samples**；SDK 32预算不包含砖内8采样。

详见[1126新报告](../../实验报告/1126.AMD原生去着色与Falcor公平对比.md)。

## 补丁与计时范围

旧`sample-harness.patch`的原始版本只修改3个宿主文件（1126构建现在将其framework部分与新的完整sample补丁组合）：让已有UI参数可通过JSON配置；增加预热、关闭原生benchmark默认GPU限帧；导出原始GPU marker、整帧时间和级联边界；通过环境变量隐藏截图UI。SDK建场、GI核心和`ffx_brixelizer_trace_ops.h`保持原样。

SDK原有JSON的`GPUTime`实际采用第一个marker，本场景是ComputeSkinning，不能当整帧。这里额外导出`NativeWholeFrameGpuMs`和`NativeRawGpuLabelsMs`，报告使用原始样本中位数。

- `Brixelizer Example`：主相机每像素一条原生追踪及输出着色，不包含GI更新。
- `Brixelizer Update`：每帧预算和级联调度下的增量建场更新，不是完整场景一次性重建。
- `Brixelizer GI Update`：GI内核、缓存和重建，原示例使用50%内部渲染分辨率设置。
- `Brixelizer GI`：上述更新、历史拷贝、延迟照明等的父范围。Example模式还含Example着色，不能与子范围相加。
- `Enable GI=false`只关闭最终混合，原生示例仍会调用GI更新，direct截图不能用于估算关闭GI后的性能收益。

`Mesh Unit Size`是砖块世界边长，不是细格子边长；块内7个间隔。即便间距对齐，原生距离编码、容差、步长、8步限制和级联调度也与Falcor适配不同，不能宣称等质量比较。

[本轮报告](../../实验报告/1125.AMD原生Brixelizer_Sponza实测.md) · [原始数据](../../实验报告/数据/AMD原生Brixelizer_Sponza.json)
