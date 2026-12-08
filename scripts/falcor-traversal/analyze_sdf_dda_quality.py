"""Compare primary-ray binary masks and hit distances, keeping process timing repeats."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]

def compare(a,b,cell):
    ah=a[:,2]>0; bh=b[:,2]>0; both=ah&bh
    fn=int(np.count_nonzero(~ah&bh)); fp=int(np.count_nonzero(ah&~bh))
    delta=np.abs(a[both,0].astype(np.float64)-b[both,0])
    safe=lambda n,d:float(n/d) if d else None
    return dict(rays=len(a),referenceHits=int(bh.sum()),referenceMisses=int((~bh).sum()),hits=int(ah.sum()),
        falseNegative=fn,falsePositive=fp,maskAgreement=float(np.mean(ah==bh)),
        recall=safe(np.count_nonzero(both),bh.sum()),precision=safe(np.count_nonzero(both),ah.sum()),
        missRateAmongReferenceHits=safe(fn,bh.sum()),falsePositiveRateAmongReferenceMisses=safe(fp,(~bh).sum()),
        bothHits=int(both.sum()),depthMAE=float(delta.mean()) if len(delta) else None,
        depthMedian=float(np.median(delta)) if len(delta) else None,depthP95=float(np.quantile(delta,.95)) if len(delta) else None,
        depthMax=float(delta.max()) if len(delta) else None,depthOverCell=int(np.count_nonzero(delta>cell)),
        depthWithinCellFraction=safe(np.count_nonzero(delta<=cell),len(delta)),
        earlierThanReferenceByCell=int(np.count_nonzero((a[both,0].astype(np.float64)-b[both,0]) < -cell)),
        laterThanReferenceByCell=int(np.count_nonzero((a[both,0].astype(np.float64)-b[both,0]) > cell)))

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--input',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args(); manifest=json.loads((args.input/'manifest.json').read_text(encoding='utf-8'));assert not manifest['smoke']
    assert len(manifest['cases'])==24
    results=[]
    for scene in ['sponza','emerald-square']:
        for cell in [.2,.4,.8,1.6]:
            modes={}; first={}; cameras=[]
            for repeat in range(3):
                folder=args.input/scene/f'cell-{cell:g}'/f'run-{repeat}'
                data=json.loads((folder/'timings.json').read_text(encoding='utf-8'))
                assert data['resolution']==[1920,1080] and data['warmup']==20 and data['frames']==100
                cameras.append(data['camera']); arrays={}
                for name in ['sdf','dda','dda-absolute','hwrt']:
                    a=np.fromfile(folder/(name+'.bin'),np.float32).reshape(-1,4)
                    assert a.shape==(2073600,4) and np.isfinite(a).all(),(scene,cell,repeat,name)
                    arrays[name]=a
                for name,a in arrays.items():
                    mode=modes.setdefault(name,dict(processes=[]))
                    timings=[s['traceMs'] for s in data['samples'][name]];assert len(timings)==100
                    mode['processes'].append(dict(repeat=repeat,traceMedianMs=float(np.median(timings)),traceP95Ms=float(np.quantile(timings,.95)),traceSamplesMs=timings,
                        exhausted=int(np.count_nonzero(a[:,3].astype(np.uint32)&2)),versusHwrt=compare(a,arrays['hwrt'],cell),
                        versusAbsoluteDda=compare(a,arrays['dda-absolute'],cell),
                        rawSha256=hashlib.sha256((folder/(name+'.bin')).read_bytes()).hexdigest(),
                        exactOutputEqualsRun0=True if repeat==0 else bool(np.array_equal(a,first[name]))))
                if repeat==0:first={n:a.copy() for n,a in arrays.items()}
            assert cameras[0]==cameras[1]==cameras[2]
            for name,m in modes.items():
                values=[p['traceMedianMs'] for p in m['processes']]
                m['medianOfProcessMediansMs']=float(np.median(values));m['minProcessMedianMs']=min(values);m['maxProcessMedianMs']=max(values)
            results.append(dict(scene=scene,cell=cell,camera=cameras[0],modes=modes,degenerate=scene=='sponza' and cell==1.6))
            print(scene,cell,[(n,round(m['medianOfProcessMediansMs'],5),round(m['processes'][0]['versusHwrt']['recall']*100,4),m['processes'][0]['versusHwrt']['falseNegative'],m['processes'][0]['versusHwrt']['falsePositive']) for n,m in modes.items()],flush=True)
    changed=[p for p,h in manifest['sourceSha256'].items() if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h];assert not changed,changed
    result=dict(date='2026-12-01',device='RTX 5070 12GB',driver='621.01',backend='Falcor Release / D3D12',
        resolution=[1920,1080],processRepeats=3,warmup=20,frames=100,
        timing='GPU camera generation + trace + result write; excludes build, visualization, HWRT AS build. Report median of 3 process medians; preserve range, not confidence interval.',
        provenance=json.loads((args.input.parent/'provenance.json').read_text(encoding='utf-8')),
        accuracy='HWRT opaque triangle hit mask is geometry reference; DDA/SDF use voxel proxies. Recall and precision measure masks only, depth separately on both-hit pixels. dda-absolute is numerical control, not exact geometry oracle. Exhausted rays are not certified misses.',
        manifest=manifest,cases=results)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(args.output)
if __name__=='__main__':main()
