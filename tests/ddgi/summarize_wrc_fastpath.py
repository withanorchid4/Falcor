"""Write a local Markdown record of completed final-variant experiments."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[2]
def main():
    base=ROOT/'build'
    cases=[('Sponza full','wrc-fast-isolated-sponza-20261127'),
           ('Sponza 256 probes/update','wrc-fast-isolated-batch-20261127'),
           ('Emerald full','wrc-fast-isolated-emerald-20261127')]
    lines=['# WRC 快速路径优化实测（2026-11-27）','',
           '目标：Falcor 的 useWRC 路径。已有未提交的 persistent-cache 实现完整保留，测试中关闭。',
           '环境：以各目录 run.json 为准，RTX 5070 / D3D12 Release / 1920×1080。',
           '每组独立 A/B/B/A 进程，512 帧 GPU 计时；每窗口丢弃前 4 个记录取中位数，再平均同模式两窗口。计时期间无截图和统计回读。',
           '测试保持采样预算、键、光照公式与每射线距离；仅切换 wrcFastPath。半分辨率 FG + progressive accumulation，无 NRD。','',
           '## 改动','',
           '- build/gather 仅发射当前探针批次，保留批次回绕与完整命中缓冲索引。',
           '- 移除 WRC 生产侧纯诊断原子操作及诊断跨几何读取；保留调度计数、有限值检查、失败着色回退。',
           '- producer hash 使用经过 CPU 约束验证的 power-of-two mask。',
           '- 相机侧 shader 保持原版。最初尝试同步优化 camera lookup/移除统计，在分批测试中造成 HalfGather 回退，已排除。','',
           '## GPU 结果','',
           '|场景|区间|基线 ms|快速路径 ms|耗时变化|','|---|---|---:|---:|---:|']
    prefix='/onFrameRender/RenderGraphExe::execute()'
    stages={'Graph':prefix,'ProbeUpdate':prefix+'/DDGI/ProbeUpdate',
            **{s:prefix+'/DDGI/ProbeUpdate/'+s for s in ['WRCTrace','WRCBuild','WRCShade','WRCGather','SDKUpdate']},
            'HalfGather':prefix+'/DDGI/HalfGather'}
    quality=[]
    for label,name in cases:
        d=json.loads((base/name/'comparison.json').read_text())
        for stage,path in stages.items():
            k=path+'/gpu_time'; a=d['modes']['baseline'][k]['ms']; b=d['modes']['fast'][k]['ms']
            lines.append(f'|{label}|{stage}|{a:.6f}|{b:.6f}|{100*(b/a-1):+.2f}%|')
        q=d['quality']; quality.append(f"|{label}|{q['relative_rgb_rmse_percent']:.4f}%|{q['mean_change_percent']:+.4f}%|{q['finite']}|")
    lines+=['','注意：Emerald 的基线整图两窗口为 9.531648 / 10.147584 ms，ProbeUpdate 为 3.278848 / 3.811584 ms；波动显著大于整图均值收益，因此不能把其 -0.96% / -8.33% 当作稳定加速结论。WRCBuild 的改善应与整体收益分开解读。','','## 画面差异','','|场景|A/B RGB 相对 RMSE|平均值变化|有限值|','|---|---:|---:|---|',*quality,'',
            '这些指标是固定预算累积后的 A/B 差异，不是对真值的准确性误差，也不是动态拖影验证。CAS 代表点选择和历史反馈可能随调度变化。Emerald 两模式都存在明显高亮采样噪声，不能宣称已收敛或无损。','',
            '## 使用与边界','',
            '`DDGI.set_properties({"wrcFastPath": True})`，或 UI 的 Fast WRC scheduling (A/B)。默认保持关闭以兼容原诊断测试；快速路径 wrcDiagnosticCountersValid=false，不应把其零诊断值当作没有工作。',
            '本次没有减少每探针射线数，没有去掉法线键，没有压缩 radiance，没有实现 trace/hash 融合或复制 DOOM 全部管线。',
            '持久缓存旧结果仅供参考，不作为本轮重新实测：build/wrc-persistent-final。',
            '测试脚本：tests/ddgi/run_wrc_fastpath_benchmark.py、compare_wrc_fastpath.py；说明：tests/ddgi/WRC_FASTPATH.md。','',
            '## 原始数据','',*[f'- [{label}]({name}/comparison.json)；同目录 run.json、timing.json、EXR 与 PNG。' for label,name in cases]]
    out=base/'wrc-fastpath-results-20261127.md'; out.write_text('\n'.join(lines),encoding='utf-8'); print(out)
if __name__=='__main__': main()
