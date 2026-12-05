# Final host / 执行 / 资源只读复审

对象：`C:/workspace/1116GitFalcor/Falcor/build/kajiya-rtr-diagnostic/revisions/final`。本轮未修改实现，未编译或运行 GPU；Suite 数据由主 agent 独立记录。

## 结论与版本

未发现当前诊断启动器默认配置的新增 host/资源执行阻塞项。最终 manifest 共 35 项，逐项重算 SHA256 全部匹配；冻结的 14 个 source 文件、10 个 shader 与诊断编译/运行目录逐字节一致；final DLL 与 runtime DLL、R2 DLL 均一致，确认此次只改 shader/启动配置，没有未部署 host 二进制差异。final rtr_host.inc、Open-KajiyaRTR.ps1、preview.py 与实际工作文件也一致。

这一核对证明磁盘产物同源，不等同于对每个测试进程内已映射 DLL 的独立取证；测试进程的启动与采集记录应由主报告对应。

## 新增 NEE 输出的绑定与调度

`final/rtr_stages.slang:46-86` 的 emissive NEE 在 `USE_EMISSIVE_LIGHTS` 下运行，host `rtr_host.inc:127` 仅在 Scene 启用 emissive lights 时调度该阶段。此阶段通过既有 bindRayProgram 绑定主 color UAV（冻结 `source/RTXGIDDGI.cpp:1159`）及可选 unfilteredColor UAV（`:1168`）；后者由 OUTPUT_UNFILTEREDCOLOR 同时保护 shader 声明与写入。未发现 shader 有写入而 host 未绑定的缺口。

新增 diffuseNEE 写入 color/unfilteredColor，不写 gathered-indirect 通道；同阶段对 resolved 的镜面 NEE 累加继续使用 resolved UAV，随后 filter 使用 SRV。color 的 UAV 在 RTDGI composite、NEE、RTR composite 等相邻阶段绑定，框架 ParameterBlock 资源准备会为持续 UAV 使用插入 barrier；没有新增 SRV/UAV 同阶段别名。

新增 diffuse NEE 的执行条件为 `!gIndirectOnly && !HAS_DIRECT_LIGHTING`，避免外接 directLighting 时再次拥有主表面直接光。primary analytically evaluated direct、间接光和最终镜面合成的物理量归属由算法审查确认；本报告仅确认其数据资源和执行路径，不能仅凭绑定正确断言估计器完全无偏。

Validate clamp 是 shader 输入域防护，未改变 host 尺寸、历史 ping 或资源格式需求；既有私有状态所有权、Program generation 更新、raw diagnostic tap、backend guard 和 R11G11B10 cleanup 均与 R2 相同。

## 最终默认值和剩余边界

启动器显式 `FALCOR_KAJIYA_RTR_REUSE_DIFFUSE=0`，preview 在环境变量未设置时也默认 0，并设置 kajiyaLinearSH=False。它们是最终交互演示配置；host 在环境变量缺失时仍默认 native-supported reuse=true。因此应分别表述“启动器默认关闭粗糙候选复用”和“host/native 复用默认开启”，避免把两者混写成全局默认改动。

在当前启动器路径，原版粗糙候选未写 RNG 与旧 RTDGI 候选模型不一致风险被关闭复用所规避；手动恢复 reuse=true 后仍需保留 R2 报告中的 RNG/候选求值差异说明。关闭 SH 是另一个独立配置选择，不应把其结果解释成 host 生命周期修复带来的画质提升。

剩余非阻塞限制包括：奇数/非4倍数尺寸的 ceil-vs-floor 差异；bridge 候选复制和独立 cleanup 的诊断开销；GPU 析构释放及复杂动态 shader-layout 没有本 agent 的独立实测。主 agent 当前 Suite 的 default128、motion224/backend/GI toggles、fixtures 和 GPUprofile 结果应另列实际采集证据。本轮没有扩大宣称这些测试已全部通过。
