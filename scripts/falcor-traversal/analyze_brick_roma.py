"""Historical 1126 archive analysis only, not a current runner's paired analyzer.

Reads the fixed 1126 results tree, including historical retired adapter JSON.
Do not mix fresh runs into that tree or use this to summarize current modes.
Raw hit/depth/flags, timing spread, and separated storage accounting.
"""
import json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/brick-roma-snap16-1126'
def dist(x):
    a=np.asarray(x);return dict(mean=float(a.mean()),median=float(np.median(a)),std=float(a.std()),min=float(a.min()),p95=float(np.quantile(a,.95)),max=float(a.max()))
def compare(a,b):
    ha=a[:,2]>0;hb=b[:,2]>0;both=ha&hb;delta=abs(a[both,0]-b[both,0]);return dict(FN=int(sum(hb&~ha)),FP=int(sum(ha&~hb)),bothHit=int(sum(both)),absoluteDepth=dict(zip(['p50','p90','p95','p99','max'],map(float,np.quantile(delta,[.5,.9,.95,.99,1])))) if len(delta) else None)
result={}
for folder in sorted((out/'results').iterdir()):
    # Low-resolution pre-clipping smoke is development-only, not final results.
    if '1920x1080' not in folder.name:continue
    modes={};arrays={}
    for f in folder.glob('*.json'):
        data=json.loads(f.read_text());samples=data['samples'];s=samples[-1];name=f.stem
        a=np.fromfile(f.with_suffix('.bin'),np.float32).reshape(-1,4);arrays[name]=a
        modes[name]=dict(traceMs=dist([x['traceMs'] for x in samples]),nativeUpdateMs=dist([x['nativeUpdateMs'] for x in samples]),hits=int(sum(a[:,2]>0)),visitsMean=float(a[:,1].mean()),flags={str(int(k)):int(v) for k,v in zip(*np.unique(a[:,3],return_counts=True))},illegalHitDepths=int(sum((a[:,2]>0)&(~np.isfinite(a[:,0])|(a[:,0]<0)))),lastStats=s)
    for name,mode in modes.items():
        s=mode['lastStats'];dims=s['dimensions'];dense=int(np.prod(dims));occ=((dense+31)//32)*4
        if name=='aabb-roma-brick-snap16':
            mode['storage']=dict(payloadAllocated=s['snapPayloadAllocatedBytes'],payloadEffective=s['brixelizerActiveBricks']*16*49,metadata=s['snapMetadataBytes'],buildScratch=s['snapBuildScratchBytes'],peakKnown=s['snapPayloadAllocatedBytes']+s['snapMetadataBytes']+s['snapBuildScratchBytes'])
        elif name=='amd-brixelizer-native':
            n=s['native'];mode['storage']=dict(externalIncludingScratch=n['nativeExternalBytes'],scratch=n['nativeScratchBytes'],externalExcludingScratch=n['nativeExternalBytes']-n['nativeScratchBytes'],sdkInternal='unknown; not a process total')
        elif name in ('sdf','brixelizer'):
            mode['storage']=dict(denseField=dense,occupancy=occ,adapter=s['brixelizerBytes'],jfaScratch=dense*8,knownPersistent=dense+occ+s['brixelizerBytes'],knownConstructionPeakLowerBound=max(dense*9+occ,dense+occ+s['brixelizerBytes']))
    comparisons={}
    for name,a in arrays.items():
        for ref in ('hwrt','amd-brixelizer-native','sdf'):
            if name!=ref and ref in arrays:comparisons[name+' vs '+ref]=compare(a,arrays[ref])
    result[folder.name]=dict(modes=modes,comparisons=comparisons)
(out/'analysis.json').write_text(json.dumps(result,indent=2))
for key,value in result.items():
    print(key)
    for name,mode in value['modes'].items():print(name,mode['traceMs'], 'visits',mode['visitsMean'])
    if 'aabb-roma-brick-snap16 vs hwrt' in value['comparisons']:print(value['comparisons']['aabb-roma-brick-snap16 vs hwrt'])
