"""CPU structural QA, not a Falcor/GPU quality claim. No GPU is launched."""
from pathlib import Path
import argparse
import collections
import hashlib
import json
import math
import runpy
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
M=runpy.run_path(str(ROOT/'scripts/scenes/simple_density_scene.py'))
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'build/simple-density-scenes-1203/cpu-qa.json');a=p.parse_args()
# Exact positions/indices used by Falcor TriangleMesh::createCube, before size scaling.
v=np.array([[[-.5,-.5,-.5],[-.5,-.5,.5],[.5,-.5,.5],[.5,-.5,-.5]],
[[-.5,.5,.5],[-.5,.5,-.5],[.5,.5,-.5],[.5,.5,.5]],
[[-.5,.5,-.5],[-.5,-.5,-.5],[.5,-.5,-.5],[.5,.5,-.5]],
[[.5,.5,.5],[.5,-.5,.5],[-.5,-.5,.5],[-.5,.5,.5]],
[[-.5,.5,.5],[-.5,-.5,.5],[-.5,-.5,-.5],[-.5,.5,-.5]],
[[.5,.5,-.5],[.5,-.5,-.5],[.5,-.5,.5],[.5,.5,.5]]])
tri=v[:,[[0,2,1],[0,3,2]],:].reshape(-1,3,3)
edges=collections.defaultdict(list)
for t in tri:
    for x,y in zip(t,np.roll(t,-1,axis=0)):
        x,y=tuple(x),tuple(y);edges[tuple(sorted((x,y)))].append((x,y))
assert all(len(e)==2 and e[0]==e[1][::-1] for e in edges.values())
volume=float(np.einsum('ij,ij->i',tri[:,0],np.cross(tri[:,1],tri[:,2])).sum()/6)
assert abs(volume-1)<1e-12
rows=[];normalized=[]
for scale in ('sponza','square'):
    full=M['layout'](scale,1024)
    lo,hi=np.array(M['REFERENCE_BOUNDS'][scale]);ext=hi-lo
    centers=np.array([o['center'] for o in full]);sizes=np.array([o['size'] for o in full]);amp=np.array([o['motionAmplitude'] for o in full])
    # Swept AABB proof covers all continuous times, not just sampled frames.
    lower=centers-sizes/2-amp;upper=centers+sizes/2+amp
    assert np.all(lower>lo) and np.all(upper<hi)
    min_gap=math.inf
    for i in range(1024):
        if i:
            separation=np.maximum(lower[i]-upper[:i],lower[:i]-upper[i]).max(axis=1)
            assert np.all(separation>0)
            min_gap=min(min_gap,float(separation.min()))
    normalized.append((centers-lo)/ext)
    for count in (1,64,256,1024):
        subset=M['layout'](scale,count);assert subset==full[:count]
        assert 12*count<=20000
        # CPU opaque ray/AABB reference from matching overview pinhole camera.
        center=(lo+hi)/2;eye=center+ext*np.array([.72,1.05,1.25]);f=center-eye;f/=np.linalg.norm(f)
        right=np.cross(f,[0,1,0]);right/=np.linalg.norm(right);up=np.cross(right,f)
        yy,xx=np.mgrid[0:90,0:160];x=((xx.ravel()+.5)/160*2-1)*(12/18)*(16/9);y=(1-(yy.ravel()+.5)/90*2)*(12/18)
        directions=f+x[:,None]*right+y[:,None]*up
        hit=np.zeros(len(x),dtype=bool)
        for o in subset:
            low=np.array(o['center'])-np.array(o['size'])/2;high=np.array(o['center'])+np.array(o['size'])/2
            t0=(low-eye)/directions;t1=(high-eye)/directions
            near=np.maximum(np.minimum(t0,t1).max(axis=1),0);far=np.maximum(t0,t1).min(axis=1)
            hit|=far>=near
        assert (~hit).any() and hit.any()
        rows.append(dict(scale=scale,objects=count,triangles=count*12,referenceBounds=[lo.tolist(),hi.tolist()],actualStaticBounds=[(centers[:count]-sizes[:count]/2).min(axis=0).tolist(),(centers[:count]+sizes[:count]/2).max(axis=0).tolist()],minimumSweptPairAabbGap=min_gap,cpuOverviewRays=len(hit),cpuMissRate=float((~hit).mean()),note='CPU analytic opaque box reference, NOT HWRT measurement'))
assert np.allclose(normalized[0],normalized[1],rtol=0,atol=1e-14)
actual=ROOT/'build/global-bdf-fullscene-viewer-1203/actual-export-r2/world-triangles-f32x4.bin'
square=ROOT/'media/ORCA_EmeraldSquare/EmeraldSquare_v4_1/EmeraldSquare_Day.fbx'
source_bounds=np.fromfile(actual,dtype='<f4').reshape(-1,3,4)[:,:,:3]
assert np.allclose([source_bounds.min(axis=(0,1)),source_bounds.max(axis=(0,1))],M['REFERENCE_BOUNDS']['sponza'],rtol=0,atol=0)
assert hashlib.sha256(square.read_bytes()).hexdigest()=='19e44211a976276b10fa68e5c89930f999ae6a729f0a378cee130a594fb3fda8'
report=dict(status='PASS_CPU_ONLY_GPU_PENDING',unitBoxSignedVolume=volume,unitBoxExactWeldEdges=len(edges),continuousMotionProof='all per-object swept AABBs strictly separated and inside fixed metadata domain',normalizedLayoutsEqual=True,seed=M['SEED'],rows=rows,extentSources={'sponza':str(actual),'square':'source-topology-audit-1203 square FBX sha256 + brixelizer-comparison/emerald-square/cell-0.2/results.json parent@local Assimp world bounds; not Falcor export'})
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2));print(a.output);print(json.dumps(rows,indent=2))
