"""Summarize paired HDDA timings and correctness; never call mismatching results exact."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]

def distribution(values):
    a = np.asarray(values, dtype=np.float64)
    return dict(median=float(np.median(a)), p95=float(np.quantile(a, .95)), min=float(a.min()), max=float(a.max()))

def compare(a, b, cell):
    both = (a[:, 2] > 0) & (b[:, 2] > 0)
    delta = np.abs(a[both, 0] - b[both, 0])
    return dict(hit_mismatch=int(np.count_nonzero(a[:, 2] != b[:, 2])), both_hit=int(both.sum()),
        depth_delta_median=float(np.median(delta)) if len(delta) else 0,
        depth_delta_p95=float(np.quantile(delta, .95)) if len(delta) else 0,
        depth_delta_max=float(delta.max(initial=0)), depth_delta_over_cell=int(np.count_nonzero(delta > cell)),
        exact_float4_equal=bool(np.array_equal(a, b)))

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    suite = json.loads((args.input/'suite.json').read_text(encoding='utf-8'))
    rows = []
    for case in suite['cases']:
        folder = args.input/case['scene']/f"cell-{case['cell']:g}"
        pixels = {name: np.fromfile(folder/(name+'.bin'), dtype=np.float32).reshape(-1, 4) for name in case['algorithms']}
        expected = case['resolution'][0]*case['resolution'][1]
        assert all(len(a) == expected and np.isfinite(a).all() for a in pixels.values()), folder
        control = pixels['dda-absolute']
        modes = {}
        for name, a in pixels.items():
            modes[name] = dict(traceMs=distribution([s['traceMs'] for s in case['samples'][name]]),
                visualizeMs=distribution([s['visualizeMs'] for s in case['samples'][name]]),
                steadyPassMs=distribution([s['steadyPassMs'] for s in case['samples'][name]]),
                visits_mean=float(a[:, 1].mean(dtype=np.float64)), visits_p95=float(np.quantile(a[:, 1], .95)),
                hit_fraction=float(np.mean(a[:, 2] > 0)), exhausted_rays=int(np.count_nonzero(a[:, 3].astype(np.uint32)&2)),
                flagged_rays=int(np.count_nonzero(a[:, 3])), absolute_dda_control=compare(a, control, case['cell']),
                trace_ms_samples=[s['traceMs'] for s in case['samples'][name]])
            previous = ROOT/'build/falcor-traversal/brixelizer-integrated/run-0'/case['scene']/f"cell-{case['cell']:g}"/(name+'.bin')
            if previous.exists():
                old = np.fromfile(previous, dtype=np.float32).reshape(-1, 4)
                if old.shape == a.shape:
                    modes[name]['historical_output_comparison'] = compare(a, old, case['cell'])
            check = modes[name]['absolute_dda_control']
            print(case['scene'], case['cell'], name,
                f"{modes[name]['traceMs']['median']:.6f} ms",
                'hitMismatch', check['hit_mismatch'], 'depthOverCell', check['depth_delta_over_cell'],
                'exhausted', modes[name]['exhausted_rays'], flush=True)
        new = pixels.get('fast-hdda-vvgi')
        cross = {name: compare(new, a, case['cell']) for name, a in pixels.items()} if new is not None else {}
        relative = {}
        if 'fast-hdda-vvgi' in modes:
            new_ms = modes['fast-hdda-vvgi']['traceMs']['median']
            relative = {name: dict(new_over_baseline=new_ms/r['traceMs']['median'],
                time_reduction_fraction=1-new_ms/r['traceMs']['median']) for name, r in modes.items()}
        rows.append(dict(scene=case['scene'], cell=case['cell'], resolution=case['resolution'], camera=case['camera'],
            modes=modes, new_against_modes=cross, new_relative_timings=relative, build=case['build']))
    sources = {}
    for directory in ('Source/RenderPasses/RayTraversalExperiment', 'scripts/falcor-traversal'):
        for p in (ROOT/directory).iterdir():
            if p.is_file():
                sources[p.relative_to(ROOT).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    supplied_source = Path(r'C:\Users\luozilong01\Desktop\VVGI\VVGITrace.fxh')
    reference_hash = hashlib.sha256(supplied_source.read_bytes()).hexdigest() if supplied_source.exists() else None
    qa_path = args.input.parent/'qa/checks.json'
    qa = json.loads(qa_path.read_text(encoding='utf-8')) if qa_path.exists() else None
    result = dict(backend='Falcor/D3D12', device='NVIDIA GeForce RTX 5070 12GB', qa=qa,
        reference_file='user-supplied VVGITrace.fxh', reference_sha256=reference_hash,
        warmup=suite['cases'][0]['warmup'], frames=suite['cases'][0]['frames'],
        timing_scope='GPU trace includes camera generation; excludes builds and visualization. Randomized algorithm order every round.',
        comparison_scope='Depth deltas only where both hit. dda-absolute is a numerical control, not an independent geometric oracle.',
        cases=rows, source_sha256=sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print('SUMMARY', args.output)

if __name__ == '__main__':
    main()
