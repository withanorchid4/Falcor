# 最终独立审查：滤波、数值稳定性、NEE 合成与噪声

审查范围为 `revisions/final` 固定快照，未修改实现，未启动GPU或PT。已有运行数据由主agent产生，本agent离线复算并实际查看完整图像。

## 代码结论

相对向量稳定重排、严格零/非有限方向guard、native默认宏、half/full dispatch、Filter→history→Cleanup拓扑、LUT解调/回乘与输出格式未发现新增阻塞问题。这个结论不等于所有镜面/运动场景已经无噪声，也不是完整原版渲染管线逐bit复刻。

新增emissive NEE：native GGX `value` 乘incoming cosine，再除宿主triangle solid-angle PDF，度量正确；native `preintegrated_reflection_mult` 已补齐，反射入共同时间/空间滤波前除reflection LUT、Composite乘回同LUT。主表面emissive diffuse以同量同时加到color/unfilteredColor，保留direct的所有权，不进入gatherDiffuse；修正后的external-owner判据与primary实际使用外部direct的条件一致，避免只因输入存在就漏加diffuse。

`gatherSpecular`及合成`indirect`包含共同滤波的emissive direct specular，这是native组织的反射通道，不能把它解释成严格按路径长度分出的纯间接光。`gIndirectOnly=true`时该direct specular仍会留在joint RTR里，是接口语义边界；本次默认false。宿主uniform emissive sampler/可见性仍是本地适配，不能从无emissive的Sponza直接推出所有mirror-emitter情况都已验证。

新增fixture实际发现这项适配风险：`fixture-final-nee/failure.txt`的完美镜面蓝色光源case在192帧后反射mean蓝约.00205、残留红约.00317，颜色断言未通过；`fixture-final-traced`关闭NEE、保留BSDF直接命中时mean蓝约.22653。极窄GGX与uniform light NEE的方差、light-selection执行差异是候选解释，尚不能仅凭该数据判定BRDF公式错误或精确能量损失，但这个失败case不能被静态Sponza或raw finite0替代验收。原版有light reservoir/spatial reuse，不能把宿主uniform sampler称为完整执行复刻。

## 默认配置128帧静态测量

`noise-final`：nonlinear SH、reuseDiffuse=False、512预热+128测量、1280×720、TAA/运动模糊/投影jitter关闭。未计算PT。和R0/R3受控表的linearSH=True、reuse=True、32帧不同，本组独立陈述。

| 通道 | 平均亮度 | temporal RMS | mean std | p99 std | max std |
|---|---:|---:|---:|---:|---:|
| 完整光照 | .1284902 | .0050527 | .0014018 | .0140249 | 2.22131 |
| 反射 | .0064905 | .0044954 | .0008376 | .0095800 | 2.22148 |
| 漫反射间接 | .0145284 | .0023081 | .0008311 | .0089064 | .105379 |

raw三段非有限标记为0，严格guard拒绝5个候选、涉及3pixel-frame。仍有frame69像素(509,28)反射亮度20.39035的有限firefly；有限性通过不能解释成尖峰已经解决。平均亮度也没有PT真值作准确性判据。

同曝光完整大图和固定100% crops：`noise-analysis/final`。完整光照EV0、反射/漫反射EV+3；`baseline-peak_specular-EV+3.png`为已捕获峰值帧。本组是单组数据，文件名baseline仅表示分析工具的第一个输入，不表示与历史R0同配置。

## 运动测试：修正路径重跑通过，存在短暂历史恢复

首次脚本的相机初值使用live向量引用导致位移累加、最终离场全黑，该组数据作废，不能用于无拖影验收。

修正为独立数值tuple后，`validation-final-motion-corrected`对实际相机坐标、nonblack及raw finite全程检查通过。路径为沿走廊X方向前后1.25m往返128帧，再停留96帧。已实际查看13张完整color/spec帧的contact sheet、转折和停下时的1280×720完整帧以及固定B/C区域100%crop：没有看到全黑、大面积黑带或明显持续双重轮廓；叶片/高光附近仍有噪点和局部柔化。这不是逐帧排除了所有拖影。

同机位停下后的差值（参考frame223，非PT真值）：

| 相对停下时刻 | 完整光照luminance MAE | 反射mean signed luminance差 |
|---|---:|---:|
| 0帧，frame127 | .0031042 | -.0005011 |
| +16帧 | .0023482 | -.0002998 |
| +32帧 | .0018807 | -.0001089 |
| +64帧 | .0014909 | -.0000023 |

frame0和frame223本就存在.0019582的完整光照MAE，可作为不同静态样本的噪声尺度参考；停下32帧后的差值已回到类似尺度。反射平均差在停下后逐步减小，说明有短暂偏暗和历史恢复，不能写“瞬时完全响应”。没有posW/depth/flow可供运动补偿，约16帧snapshot间隔不能排除更短的残影或黑缝。

图像与指标：`noise-analysis/final-motion-corrected/{color,specular}-selected-frames-contact.png`、`{color,specular}-endpoint-differences.png`、`endpoint-differences.json`。endpoint差值图保持同相机同曝光，参考自身仍有采样噪声，不能拿它作PT准确性判断。
