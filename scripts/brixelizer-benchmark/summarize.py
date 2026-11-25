"""Archive the completed eight-run comparison and a short Chinese report."""
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SOURCE = 'https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/v1.1.4/sdk/include/FidelityFX/gpu/brixelizer/ffx_brixelizer_trace_ops.h'


def main():
    runs = []
    for scene in ('sponza', 'emerald-square'):
        for cell in (.2, .4, .8, 1.6):
            folder = ROOT/'build/brixelizer-comparison'/scene/f'cell-{cell:g}'
            report = json.loads(folder.joinpath('results.json').read_text(encoding='utf-8'))
            assert report['frames'] == 100 and report['image_size'] == [1920, 1080]
            assert report['covers_scene_aabb']
            assert all(r['exhausted_rays']==0 for r in report['rows'])
            assert report['validation']['manual_identical_weights']['atlas_dense_hit_mismatch'] == 0
            assert report['validation']['manual_identical_weights']['atlas_dense_depth_max'] < cell*.001
            full = np.load(folder/'brixelizer-atlas.npy', mmap_mode='r')
            cap = np.load(folder/'brixelizer-atlas-8.npy', mmap_mode='r')
            hit = full[..., 2]>0; ch = cap[..., 2]>0; shared = hit & ch
            report['eight_step_vs_full'] = dict(hit_mismatch_count=int(np.count_nonzero(hit != ch)),
                lost_hits=int(np.count_nonzero(hit & ~ch)),
                depth_over_cell_count=int(np.count_nonzero(np.abs(full[..., 0][shared]-cap[..., 0][shared])>cell)))
            runs.append(report)
    code_hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in Path(__file__).parent.iterdir()
        if f.suffix in ('.py', '.wgsl')}
    out = ROOT/'实验报告'; data = out/'数据'; data.mkdir(parents=True, exist_ok=True)
    checks = json.loads((ROOT/'build/brixelizer-comparison/self-check.json').read_text(encoding='utf-8'))
    assert sum(c['analytic_rays'] for c in checks)==24
    data.joinpath('Brixelizer步进对比.json').write_text(json.dumps(dict(date='2026-11-25', source=SOURCE,
        code_sha256=code_hashes, additional_analytic_self_check=checks, runs=runs), ensure_ascii=False, indent=2), encoding='utf-8')
    text = ['# Brixelizer 光线步进对比', '', '2026-11-25。已完成独立 WGSL 适配移植；本轮两个场景、四档格子大小均未超过现有 SDF。', '',
        '## 方法', '',
        f'参考 [AMD FidelityFX SDK v1.1.4 的 FfxBrixelizerTraverseRaw]({SOURCE})：外层 16 / 4 / 1 砖块 AABB 分层跳空，块内 SDF marching。新代码位于 `scripts/brixelizer-benchmark/`；未改动现有追踪流程。', '',
        '复用同一份 GPU 体素化/JFA 距离场，R8 字节原样打包进 8³ 样本砖块（覆盖 7³ 细网格间隔），保留硬件三线性插值、0.05 格命中阈值和原 SDF 步长。单层覆盖场景包围盒。正式适配版预算为每射线 512 次 SDF 采样、4096 次层级访问；另测块内 8 步诊断版。', '',
        'RTX 5070，1920×1080，每像素一条相机主射线；原场景相机不变，预热 20 轮、测量 100 轮，每轮随机排列方法顺序。下表是 GPU timestamp 中位数，只计追踪。', '',
        '## 追踪结果', '', '| 场景 | 格子大小（米） | SDF（ms） | 分层＋密集场（ms） | 分层＋稀疏 atlas（ms） | atlas / SDF 耗时 |',
        '|---|---:|---:|---:|---:|---:|']
    for d in runs:
        rows = {r['name']: r for r in d['rows']}
        s, dense, b = [rows[n]['median_ms'] for n in ('sdf', 'brixelizer-dense', 'brixelizer-atlas')]
        name = 'Sponza' if d['scene']=='sponza' else 'Emerald Square'
        suffix = '（相机起点即命中，退化档）' if d['scene']=='sponza' and d['cell_size']==1.6 else ''
        text.append(f'| {name}{suffix} | {d["cell_size"]:g} | {s:.4f} | {dense:.4f} | {b:.4f} | {b/s:.2f}× |')
    text += ['', '在 0.2 米档，Sponza 平均 SDF 采样由 9.92 次降到 6.76 次，广场由 24.49 次降到 6.54 次，但额外的层级查询、AABB 相交和分支抵消了收益。密集场诊断版与 atlas 版时间接近，说明本轮主要成本来自分层控制流程，压缩存储本身没有带来足够的追踪收益。此处为配对实验推断，未做硬件计数器性能剖析。', '',
        '曾发现 atlas 尺寸参与逐采样整数除法的问题，已改为编译期的 2 的幂尺寸，并在进入砖块时计算地址；Sponza 0.2 米档由约 0.36 ms 降至约 0.21 ms。表中均为修正后的结果。', '',
        '## 构建与存储', '', '| 场景 | 格子大小（米） | 公用距离场生成（ms） | 额外稀疏结构构建（ms） | 密集场（MiB） | atlas＋层级（MiB） |',
        '|---|---:|---:|---:|---:|---:|']
    for d in runs:
        b = d['sparse_build']; name = 'Sponza' if d['scene']=='sponza' else 'Emerald Square'
        generation = d['generation']['generation_timings']['total_gpu_ms']['median']
        text.append(f'| {name} | {d["cell_size"]:g} | {generation:.3f} | {b["gpu_ms_median"]["total_gpu_ms"]:.3f} | {int(np.prod(d["dimensions"]))/2**20:.2f} | {b["atlas_mib"]+b["hierarchy_mib"]:.2f} |')
    text += ['', '额外构建是在已有密集距离场上进行的 GPU 分类、分配砖块、AABB 树构建和 atlas 拷贝；总构建需把两列相加，不代表 AMD 原生构建速度。时间不含 CPU 分配、首次计数回读和编译。存储列为最终结构，不含构建临时缓冲；实验为配对比较同时保留密集场，因此不是进程峰值显存。', '',
        '## 正确性与限制', '',
        '- 空场和平面解析检查共 24 条射线通过，覆盖正负方向、斜向、平行轴、起点位于场内/外、跨顶层节点及尾部不完整砖块。',
        '- 八个场景/档位均抽查 8192 个 atlas 字节，全部与密集场一致；正式适配版无预算耗尽。',
        '- 全分辨率、相同全局权重的手工三线性对照均无命中差异，最大深度误差小于 0.001 格，确认打包、寻址和步进控制的两个表示一致。正式性能测量仍使用硬件插值。', '',
        '| 场景（0.2 米档） | atlas 对 SDF 命中差异 | atlas 对 SDF 深度差 P95（米） | 8 步版（ms） | 8 步版较完整 atlas 丢失命中数 | 8 步版深度偏差超过一格数 |',
        '|---|---:|---:|---:|---:|---:|']
    for d in (r for r in runs if r['cell_size']==.2):
        rows = {r['name']: r for r in d['rows']}; r=rows['brixelizer-atlas']; cap=rows['brixelizer-atlas-8']; v=d['eight_step_vs_full']
        name='Sponza' if d['scene']=='sponza' else 'Emerald Square'
        text.append(f'| {name} | {r["hit_disagreement_fraction"]*100:.5f}% | {r["depth_delta_p95"]:.4f} | {cap["median_ms"]:.4f} | {v["lost_hits"]} | {v["depth_over_cell_count"]} |')
    v = next(r for r in runs if r['scene']=='emerald-square' and r['cell_size']==.2)['validation']
    text += ['', f'硬件归一化坐标及插值精度会放大极少数掠射线差异；AABB 改变采样起点，也使结果与原 SDF 非逐射线等价。比如广场 0.2 米档，atlas 与密集场版分层追踪有 {v["atlas_dense_hit_mismatch"]} 条命中差异，{v["atlas_dense_depth_over_cell_count"]} 条共同命中射线的深度差超过一格，最大差约 {v["atlas_dense_depth_max"]:.0f} 米；相同权重控制无命中差异。不能只看低平均差异而宣称完全相同。', '',
        '块内 8 步版会跳过尚未收敛的块：除了丢失命中，还有命中后方物体的深度错误，本轮也未测得更快，因此不作为正式结果。', '',
        '这是对 AMD 遍历结构的单层适配；没有使用 AMD 的原生距离编码/生成、级联、wave 选择及完整 GI 调度，也未测试次级射线，不能据此判断 AMD 原版 GI 的性能。当前场景下，直接 SDF 可一次跨过多个砖块的空域，增加分层管理并不必然提速。', '',
        '复现命令和适配差异见 `scripts/brixelizer-benchmark/README.md`。归档数据：`实验报告/数据/Brixelizer步进对比.json`；逐射线输出及原始 GPU 样本位于 `build/brixelizer-comparison/`。']
    path = out/'Brixelizer步进对比实验报告.md'
    path.write_text('\n'.join(text)+'\n', encoding='utf-8')
    print(path)
    for d in runs:
        print(d['scene'], d['cell_size'], [(r['name'], round(r['median_ms'], 6)) for r in d['rows']])


if __name__ == '__main__': main()
