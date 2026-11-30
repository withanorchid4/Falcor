"""Summarize the source-faithful GVDB experiment without hiding edge failures."""
import hashlib
import json
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
base = ROOT / 'build/falcor-traversal/gvdb-source-1201'
rows = []
for path in sorted((base/'comparison').glob('*/cell-*/timings.json')):
    data = json.loads(path.read_text(encoding='utf-8'))
    control = np.fromfile(path.parent/'dda-absolute.bin', np.float32).reshape(-1,4)
    modes = {}
    for name, samples in data['samples'].items():
        a = np.fromfile(path.parent/(name+'.bin'), np.float32).reshape(-1,4)
        both = (a[:,2]>0)&(control[:,2]>0)
        delta = np.abs(a[both,0]-control[both,0])
        modes[name] = dict(traceMedianMs=float(np.median([s['traceMs'] for s in samples])),
            traceP95Ms=float(np.quantile([s['traceMs'] for s in samples],.95)), samples=samples,
            finite=bool(np.isfinite(a).all()), hitMismatch=int(np.count_nonzero(a[:,2]!=control[:,2])),
            depthP95=float(np.quantile(delta,.95)) if len(delta) else None,
            depthMax=float(delta.max()) if len(delta) else None,
            originalIterationLimit=int(np.count_nonzero(a[:,3].astype(np.uint32)&2)),
            watchdog=int(np.count_nonzero(a[:,3].astype(np.uint32)&4)), visitsMean=float(a[:,1].mean()), build=data['build'][name])
    row=dict(scene=data['scene'],cell=data['cell'],resolution=data['resolution'],warmup=data['warmup'],frames=data['frames'],modes=modes)
    rows.append(row)
    print(data['scene'], data['cell'], ' '.join(n+'='+format(v['traceMedianMs'],'.6f') for n,v in modes.items()), 'source QA', {k:modes['gvdb-source'][k] for k in ['finite','hitMismatch','originalIterationLimit','watchdog']})
qa=[]
for path in sorted((base/'qa').glob('*.source-output')):
    a=np.fromfile(path,np.float32).reshape(-1,4)
    qa.append(dict(fixture=path.stem,rays=len(a),nonfiniteRows=int(np.count_nonzero(~np.isfinite(a).all(axis=1))),
        hits=int(np.count_nonzero(a[:,2]>0)), originalIterationLimit=int(np.count_nonzero(a[:,3].astype(np.uint32)&2)),
        watchdog=int(np.count_nonzero(a[:,3].astype(np.uint32)&4))))
result=dict(date='2026-12-01',backend='Falcor Release / D3D12',device='RTX 5070',resolution=[1920,1080],
    scope='Source-faithful rayCast + raySurfaceVoxelBrick + HDDAState port; not full GVDB engine or upstream topology allocator',
    topology='8^3 leaf and 8^3 children, level-local node IDs, bitmask rank child lookup; dense rectangular candidate node allocation',
    differences=['CUDA to Slang/resource binding', 'binary center sample from common occupancy instead of float atlas',
        'world/index wrapper and output-only hit distance conversion', 'two memory-safety guards for undefined upstream accesses',
        'diagnostic flags and total watchdog only; original MAX_ITER=256 retained'],
    qaPassed=False,qaStatus='GPU execution completed; synthetic edge cases have original iteration exhaustion/nonfinite distances; no claim of all-ray source or geometry equivalence',
    cases=rows,synthetic=qa,sourceSha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT/'Source/RenderPasses/RayTraversalExperiment').iterdir() if p.is_file()})
out=ROOT/'实验报告/数据/GVDB源码忠实移植1201.json'
out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print('SYNTHETIC',sum(x['rays'] for x in qa),'rays; nonfinite',sum(x['nonfiniteRows'] for x in qa),'original limit',sum(x['originalIterationLimit'] for x in qa),'watchdog',sum(x['watchdog'] for x in qa))
print(out)
