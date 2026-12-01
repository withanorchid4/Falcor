# Historical offline analysis of the 1130 archives only; not for current benchmark runs.
"""Summarize full-suite timings and per-pixel correctness boundaries."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]

def distribution(values):
    a = np.asarray(values, dtype=np.float64)
    return dict(median=float(np.median(a)), p95=float(np.quantile(a, .95)), min=float(a.min()), max=float(a.max()))

def compare(a, b):
    both = (a[:, 2] > 0) & (b[:, 2] > 0)
    delta = np.abs(a[both, 0] - b[both, 0])
    return dict(hitMismatch=int(np.count_nonzero((a[:, 2] > 0) != (b[:, 2] > 0))), bothHit=int(both.sum()),
        depthP95=float(np.quantile(delta, .95)) if len(delta) else None,
        depthMax=float(delta.max()) if len(delta) else None, exactFloat4Equal=bool(np.array_equal(a, b)))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.input / 'manifest.json').read_text(encoding='utf-8'))
    assert not manifest['smoke'], 'Do not report smoke as final benchmark'
    cases = []
    timing_overrides = []
    for scene in ('sponza', 'emerald-square'):
        for cell in (.2, .4, .8, 1.6):
            folder = args.input / scene / f'cell-{cell:g}'
            modes = {}; cold = {}; pixels = {}
            for group in ('base', 'aabb-roma-brick-snap16', 'amd-brixelizer-native'):
                run = folder / group / 'run-0'
                override = args.input.parent / 'clean-retest' / scene / f'cell-{cell:g}' / group / 'run-0'
                if (override / 'timings.json').is_file():
                    run = override
                    timing_overrides.append(dict(scene=scene, cell=cell, group=group, path=str(run), reason='Other local GPU app startup overlapped original Sponza cell0.8 base timing at 2026-11-30 18:16:12-17; original retained, clean process replaces trace samples only'))
                if not (run / 'timings.json').is_file():
                    assert group == 'aabb-roma-brick-snap16' and scene == 'emerald-square', ('Unexpected missing trace', run)
                    cold[group] = [dict(missing=True, reason='Not completed after repeated GPU device removal in this mode; no historical substitution')]
                    continue
                c = json.loads((run / 'timings.json').read_text(encoding='utf-8'))
                assert c['resolution'] == [1920, 1080] and c['warmup'] == 20 and c['frames'] == 100
                cold[group] = []
                for repeat in range(3):
                    build_path = folder / group / f'run-{repeat}/timings.json'
                    if not build_path.is_file():
                        cold[group].append(dict(missing=True, repeat=repeat, reason='Skipped after repeated DXGI_ERROR_DEVICE_REMOVED in extra cold-build process'))
                        continue
                    data = json.loads(build_path.read_text(encoding='utf-8'))
                    cold[group].append(data['build'])
                for name, samples in c['samples'].items():
                    assert len(samples) == 100, (scene, cell, name)
                    a = np.fromfile(run / (name + '.bin'), dtype=np.float32).reshape(-1, 4)
                    assert a.shape == (1920*1080, 4) and np.isfinite(a).all(), (scene, cell, name)
                    pixels[name] = a
                    modes[name] = dict(finalGrid=c['grid'] if group != 'base' else None, timing={k: distribution([s[k] for s in samples]) for k in samples[0]},
                        samples=samples, hitFraction=float(np.mean(a[:, 2] > 0)),
                        exhaustedRays=int(np.count_nonzero(a[:, 3].astype(np.uint32) & 2)),
                        flag0Rays=int(np.count_nonzero(a[:, 3].astype(np.uint32) & 1)),
                        nativeBudgetObservable=name != 'amd-brixelizer-native', timingSource=str(run / 'timings.json'))
                    # Native shader does not export exhaustion; zero flags is not proof of no exhaustion.
                    reference = ROOT / 'build/falcor-traversal/brixelizer-integrated/run-0' / scene / f'cell-{cell:g}' / (('hdda-packed' if name == 'hdda-packed-legacy' else name) + '.bin')
                    if reference.is_file() and name != 'hdda-packed':
                        modes[name]['historicalOutput'] = compare(a, np.fromfile(reference, dtype=np.float32).reshape(-1, 4))
            for name, a in pixels.items():
                modes[name]['versusAbsoluteDda'] = compare(a, pixels['dda-absolute'])
                modes[name]['versusHwrt'] = compare(a, pixels['hwrt'])
            cases.append(dict(scene=scene, cell=cell, resolution=[1920, 1080], camera=c['camera'], modes=modes, coldBuildRuns=cold,
                godotVsLegacy=compare(pixels['hdda-packed'], pixels['hdda-packed-legacy']),
                atlas8VsFull=compare(pixels['brixelizer-atlas-8'], pixels['brixelizer']),
                manualAtlasVsDense=compare(pixels['brixelizer-atlas-manual'], pixels['brixelizer-dense-manual'])))
    sources = {str(p.relative_to(ROOT)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
        for directory in ('Source/RenderPasses/RayTraversalExperiment', 'scripts/falcor-traversal')
        for p in (ROOT / directory).iterdir() if p.is_file()}
    snapshot_path = args.input.parent / 'source-start.json'
    snapshot = json.loads(snapshot_path.read_text(encoding='utf-8')) if snapshot_path.is_file() else {}
    changed = [p for p, digest in snapshot.items() if p.startswith('Source/') and sources.get(p) != digest]
    assert not changed, ('Shader or host source changed during benchmark', changed)
    result = dict(completedTraceConfigurations=sum(len(c['modes']) for c in cases), expectedTraceConfigurations=176,
        missingTraceConfigurations=[dict(scene=c['scene'], cell=c['cell'], mode='aabb-roma-brick-snap16') for c in cases if 'aabb-roma-brick-snap16' not in c['modes']],
        sourceStartSha256=snapshot, sourceChangesDuringBenchmark=changed, date='2026-11-30', device='NVIDIA GeForce RTX 5070 12GB', driver='621.01', backend='Falcor 9.0 Release / D3D12',
        referenceReport='实验报告/1125.Falcor_Brixelizer接入对比报告.md', resolution=[1920,1080], warmup=20, frames=100, buildRuns=3,
        buildRunsMeaning='Target 3 per group; inspect coldBuildRuns missing markers, Emerald Square cell0.2 brick-local has only 1 successful build',
        scope='GPU trace includes camera ray generation; excludes visualization, data build, HWRT AS build and native update',
        scheduling='20 cached-base modes randomized each round with seed 2014; native and brick-local ROMA in isolated processes because switching releases resources',
        native='120 convergence frames followed by 20 warmup and 100 measured frames; updates enabled and separately timed; cell sets base brick size to cell*7, not equivalent spatial coverage to dense grids',
        uncertainty='100 frame samples per timing process, not 100 independent process repetitions; no cross-process confidence interval',
        cases=cases, manifest=manifest, timingOverrides=timing_overrides,
        failedLogs=[str(p) for p in args.input.glob('**/stdout.log*') if 'DXGI_ERROR_DEVICE_REMOVED' in p.read_text(encoding='utf-8', errors='replace')], sourceSha256=sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('scene cell ' + ' '.join(cases[0]['modes']))
    for c in cases:
        print(c['scene'], c['cell'], ' '.join(f"{n}={v['timing']['traceMs']['median']:.4f}" for n,v in c['modes'].items()))
    print('OUTPUT', args.output)
    if args.report:
        labels = [('sdf','SDF'), ('sdf-1.1','SDF ω1.1'), ('sdf-1.2','SDF ω1.2'), ('sdf-1.4','SDF ω1.4'), ('sdf-1.6','SDF ω1.6'),
            ('dda','DDA'), ('dda-absolute','DDA absolute'), ('hdda','HDDA（当前GVDB移植）'), ('hdda-packed-legacy','Packed旧版'),
            ('hdda-packed','Godot HDDA'), ('fast-hdda','Fast HDDA'), ('fast-hdda-vvgi','Fast HDDA VVGI'),
            ('roma-snap','ROMA Snap'), ('roma-nosnap','ROMA No-snap'), ('aabb-roma-brick-snap16','Brick ROMA Snap16'),
            ('hwrt','HWRT'), ('brixelizer','Brixelizer适配'), ('amd-brixelizer-native','AMD原生'),
            ('brixelizer-dense','Brix密集诊断'), ('brixelizer-atlas-8','Brix 8步有损'),
            ('brixelizer-dense-manual','Brix密集手工插值'), ('brixelizer-atlas-manual','Brix atlas手工插值')]
        lines = ['# 全方案光线追踪速度复测（简版）', '', '日期：2026-11-30。GPU：RTX 5070 12GB，驱动621.01；Falcor Release / D3D12。', '',
            '## 测试口径', '',
            '复用最近一次全量报告[1125.Falcor_Brixelizer接入对比报告](1125.Falcor_Brixelizer接入对比报告.md)：**1920×1080、每像素1条主相机射线、原固定相机、Sponza/广场、cell 0.2/0.4/0.8/1.6；预热20轮、测量100轮，取GPU trace中位数（ms，越小越快）**。包含射线生成，不含建场、可视化、HWRT加速结构构建及原生更新。', '',
            '目标22配置×8组合＝176组；实际完成173组，每组100样本。Brick ROMA广场0.4档设备重置，0.8/1.6档为避免连续重置未继续尝试，缺失项明确标注，不以旧数据补齐；冷构建目标为每场景/档位/资源组3次独立进程；广场cell0.2的Brick ROMA仅保留1次成功构建，其余因重复设备重置未补齐。20种共享场模式按seed=2014逐轮随机；原生AMD与Brick ROMA切换会释放资源，故分别独立进程测量，不能称22方案全部同轮随机。原生先额外运行120帧收敛，测量时更新保持开启、耗时另记。', '',
            '## 全方案追踪耗时', '']
        for scene, title in [('sponza','Sponza'), ('emerald-square','广场（Emerald Square）')]:
            subset = [c for c in cases if c['scene'] == scene]
            lines += ['### '+title, '', '| 方案 | cell 0.2 | 0.4 | 0.8 | 1.6 |', '|---|---:|---:|---:|---:|']
            for name, label in labels:
                values = [c['modes'][name]['timing']['traceMs']['median'] if name in c['modes'] else None for c in subset]
                lines.append('| '+label+' | '+' | '.join(f'{v:.4f}' if v is not None else '未完成*' for v in values)+' |')
            lines.append('')
        lines += ['## 简要结论', '']
        for scene, title in [('sponza','Sponza'), ('emerald-square','广场')]:
            subset = [c for c in cases if c['scene'] == scene and not (scene == 'sponza' and c['cell'] == 1.6)]
            summary = []
            for c in subset:
                ranked = sorted(c['modes'], key=lambda n:c['modes'][n]['timing']['traceMs']['median'])
                summary.append(f"cell {c['cell']:g}：{dict(labels)[ranked[0]]}（{c['modes'][ranked[0]]['timing']['traceMs']['median']:.4f} ms）")
            lines.append('- **'+title+'纯速度最低项**：'+'；'.join(summary)+'。不是等精度优胜结论。')
        hdda_ratios = [c['modes']['hdda']['timing']['traceMs']['median']/c['modes']['hdda-packed-legacy']['timing']['traceMs']['median'] for c in cases if not (c['scene']=='sponza' and c['cell']==1.6)]
        lines.append(f'- **当前GVDB HDDA需优先关注性能**：非退化档为legacy packed的{min(hdda_ratios):.2f}–{max(hdda_ratios):.2f}倍耗时；它已替换旧普通HDDA，实现与历史不同。')
        lines += ['', '### 原生更新开销（不计入上表trace）', '', '| 场景 | cell 0.2 | 0.4 | 0.8 | 1.6 |', '|---|---:|---:|---:|---:|']
        for scene, title in [('sponza','Sponza'), ('emerald-square','广场')]:
            values = [c['modes']['amd-brixelizer-native']['timing']['nativeUpdateMs']['median'] for c in cases if c['scene'] == scene]
            lines.append('| '+title+' | '+' | '.join(f'{v:.4f}' for v in values)+' |')
        exhausted = [(c['scene'],c['cell'],n,v['exhaustedRays']) for c in cases for n,v in c['modes'].items() if v['exhaustedRays']]
        historic = [v['historicalOutput']['exactFloat4Equal'] for c in cases for v in c['modes'].values() if 'historicalOutput' in v]
        godot = [c['godotVsLegacy']['hitMismatch'] for c in cases]
        changed_historic = sorted({n for c in cases for n,v in c['modes'].items() if 'historicalOutput' in v and not v['historicalOutput']['exactFloat4Equal']})
        lines += ['', '## 正确性与结论边界', '',
            '- HWRT命中三角形，其余多数命中体素/距离场；ROMA Snap、Brick ROMA与Godot定点路径有方向或离散化近似。原生AMD使用8级联稀疏表示，cell设置基础brick尺寸为cell×7，覆盖和精度不等价于完整密集网格。',
            '- Brixelizer 8步为有损诊断；手工插值与密集诊断仅用于定位成本，不应作为正式替代方案。',
            '- Sponza cell 1.6为已知起点即命中的退化档，不用于评价加速效果。',
            f'- 与历史原始float4输出对照：{sum(historic)}/{len(historic)}组逐元素完全相同（Godot新版不与旧packed混名比较）。Godot与legacy在8组合中的命中差异范围：{min(godot)}–{max(godot)}条。',
            '- 与历史不完全相同的模式：'+('、'.join(changed_historic) if changed_historic else '无')+'。这是当前工作树复测，不宣称历史方案全部输出无回归；当前`hdda`已是GVDB移植而非1125旧二叉HDDA，不能将其时间变化归因于本轮测量；Brix atlas压缩/分配次序也可能改变浮点插值舍入。逐项命中差异与深度差在汇总中。',
            '- 可观测预算耗尽：'+('无；但原生AMD不导出预算耗尽标志，不能据零标志断言其无耗尽。' if not exhausted else str(exhausted)) ,
            '- 100帧来自每组合一次追踪进程，不是100次独立进程，不提供跨进程置信区间。构建原始值、P95、全部样本、逐像素误差与源码哈希保留在数据中。', '',
            '## 数据与复现', '',
            '- *Brick ROMA：广场cell0.2额外冷构建连续两次出现DXGI_ERROR_DEVICE_REMOVED，cell0.4首次进程也设备重置。保留0.2已成功的100帧追踪及1次构建；0.4无有效计时，0.8/1.6未再尝试。不伪造缺失数据，稳定性问题尚未定位，失败日志保留。',
            '- Sponza cell0.8共享场计时曾与其他本地应用初始化重叠（18:16:12–17），已在全批后隔离重测；最终追踪表使用clean-retest结果，原记录保留，3次冷构建仍使用未重叠的原样本。',
            '- 汇总：[全方案追踪复测1130.json](数据/全方案追踪复测1130.json)。',
            '- 原始：`build/falcor-traversal/full-compare-1130/results/`（timings、日志、float4输出、截图及manifest）。',
            '- 构建：`python scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output build/falcor-traversal/full-compare-1130 --native-sdk build/amd-native/FidelityFX-SDK`（参考运行库只读复用）。',
            '- 运行：`python scripts/falcor-traversal/run_full_compare.py --output <新的输出目录>`；只跑稳定资源组可加`--groups base amd-brixelizer-native`。',
            '- 隔离重测：`python scripts/falcor-traversal/run_full_compare.py --output build/falcor-traversal/full-compare-1130/clean-retest --scenes sponza --cells .8 --groups base --build-runs 1`。',
            '- 分析：`python scripts/falcor-traversal/analyze_full_compare.py --input build/falcor-traversal/full-compare-1130/results --output 实验报告/数据/全方案追踪复测1130.json --report 实验报告/1130.全方案光线追踪复测简报.md`。', '']
        args.report.write_text('\n'.join(lines), encoding='utf-8')
        print('REPORT', args.report)

if __name__ == '__main__': main()
