"""Small actual-Falcor boundary regression; not a performance benchmark.
Compares identical occupancy with absolute-time DDA, not an independent oracle.
"""
import array,json,math
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/fast-hdda-vvgi-1127/qa';out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(65,65);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes/BrickRomaSnapQA.pyscene'))
g=RenderGraph('FastHddaVVGIQA');p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='fast-hdda-vvgi',cellSize=.17,synchronousTiming=True));g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def ready():
    for _ in range(30):
        m.renderFrame();s=p.getStats();assert p.enabled,s
        if s['status']=='Ready':return s
    raise AssertionError(s)
def read(name):
    path=out/(name+'.bin');p.saveResults(str(path));a=array.array('f');a.frombytes(path.read_bytes())
    assert all(map(math.isfinite,a));assert not any(a[3::4]);return a
records=[]
for axis in range(3):
    for sign in (-1,1):
        for cell in (.17,.04):
            p.cellSize=cell
            pos=[0.,0.,0.];pos[axis]=sign*8
            c=m.scene.camera;c.position=float3(*pos);c.target=float3(0,0,0);c.up=float3(0,0,1) if axis==1 else float3(0,1,0)
            p.algorithm='dda-absolute';s=ready();a=read(f'{axis}-{sign}-{cell}-dda')
            p.algorithm='fast-hdda-vvgi';ready();b=read(f'{axis}-{sign}-{cell}-new')
            mismatches=sum(x!=y for x,y in zip(a[2::4],b[2::4]));assert not mismatches,(axis,sign,cell,mismatches)
            errors=[abs(a[i]-b[i]) for i in range(0,len(a),4) if a[i+2] and b[i+2]]
            error=max(errors,default=0);assert error<.0001,(axis,sign,cell,error)
            records.append(dict(axis=axis,sign=sign,cell=cell,dimensions=list(s['dimensions']),hitMismatches=mismatches,maxDepthError=error))
for label,origin,target in [('inside',(0,0,0),(1,.3,.7)),('diagonal',(8,8,8),(0,0,0)),('negative-diagonal',(-8,-8,-8),(0,0,0))]:
    c=m.scene.camera;c.position=float3(*origin);c.target=float3(*target);c.up=float3(0,1,0)
    p.algorithm='dda-absolute';ready();a=read(label+'-dda')
    p.algorithm='fast-hdda-vvgi';ready();b=read(label+'-new')
    assert a[2::4]==b[2::4],label
    error=max((abs(a[i]-b[i]) for i in range(0,len(a),4) if a[i+2]),default=0);assert error<.0001,(label,error)
    records.append(dict(label=label,hitMismatches=0,maxDepthError=error))
c=m.scene.camera;c.position=float3(0,0,8);c.target=float3(0,0,16);ready();assert not any(read('away')[2::4])
(out/'checks.json').write_text(json.dumps(dict(passed=True,oracle='absolute-time DDA on same occupancy; not independent box oracle',cases=records),indent=2))
print('FAST_HDDA_VVGI_QA_PASS',flush=True);exit()
