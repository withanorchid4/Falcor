"""Summarize fresh native and Falcor raygen+trace+store timing and hit outputs."""
import argparse,json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
def dist(x):
    x=np.asarray(x);return dict(n=x.size,mean_ms=float(x.mean()),median_ms=float(np.median(x)),p05_ms=float(np.quantile(x,.05)),p95_ms=float(np.quantile(x,.95)))
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();result={'native':{},'falcor':{}}
    for mode in ('shaded','trace-only'):
        pooled=[];rounds=[]
        for r in range(1,4):
            folder=ROOT/f'build/amd-native/results/{mode}-final-1126-r{r}'
            raw=json.loads(max(folder.glob('*-perf-*.json'),key=lambda x:x.stat().st_mtime).read_text());labels=raw['NativeRawGpuLabelsMs'];values=labels['Brixelizer Example'];pooled+=values
            assert 'Brixelizer GI Update' not in labels
            rounds.append(dict(path=str(folder),stats=dist(values),labels=list(labels)))
        result['native'][mode]=dict(pooled=dist(pooled),rounds=rounds)
    for name in ('sdf','brixelizer','brixelizer-full-aligned'):
        pooled=[];rounds=[]
        for r in range(1,4):
            folder=ROOT/f'build/falcor-traversal/native-compare-1126/r{r}/sponza/cell-0.2'
            raw=json.loads((folder/'timings.json').read_text());values=[s['traceMs'] for s in raw['samples'][name]];pooled+=values;rounds.append(dist(values))
        result['falcor'][name]=dict(pooled=dist(pooled),rounds=rounds)
    hits=[]
    for r in range(1,4):
        raw=np.fromfile(ROOT/f'build/amd-native/results/trace-only-final-1126-r{r}/native-trace-result.bin',np.float32).reshape(1080,1920,4)
        assert np.isfinite(raw).all();mask=raw[:,:,2]>.5
        hits.append(dict(round=r,hits=int(mask.sum()),hit_rate=float(mask.mean()),mean_iter=float(raw[:,:,1].mean()),mean_hit_depth=float(raw[:,:,0][mask].mean())))
    result['native_hits']=hits
    a_raw=np.fromfile(ROOT/'build/amd-native/results/shaded-raw-1126/native-trace-result.bin',np.float32).reshape(-1,4)
    b_raw=np.fromfile(ROOT/'build/amd-native/results/trace-only-raw-1126/native-trace-result.bin',np.float32).reshape(-1,4)
    delta=np.abs(a_raw[:,0]-b_raw[:,0])
    result['independent_process_raw_check']=dict(hit_disagreements=int(np.count_nonzero(a_raw[:,2]!=b_raw[:,2])),depth_abs_p50_p95_p99_max=np.quantile(delta,[.5,.95,.99,1]).tolist(),bitwise_equal=bool(np.array_equal(a_raw,b_raw)),limitation='Independent native builds/updates are not deterministic; not same snapshot validation')
    result['shading_delta_ms']=result['native']['shaded']['pooled']['median_ms']-result['native']['trace-only']['pooled']['median_ms']
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
