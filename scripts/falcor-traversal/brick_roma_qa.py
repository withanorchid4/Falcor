"""Actual GPU checks: six axis-aligned cameras, misses, lifecycle, finite depths."""
import array,json,math,os
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/brick-roma-snap16-1126/qa';out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(65,65);m.clock.pause();m.loadScene(str(ROOT/'scripts/scenes/BrickRomaSnapQA.pyscene'))
g=RenderGraph('SnapQA');p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='aabb-roma-brick-snap16',cellSize=.2,synchronousTiming=True,snapValidation=True));g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def settle():
    for _ in range(30):
        m.renderFrame();s=p.getStats();assert p.enabled,s
        if s['status']=='Ready':return s
    raise RuntimeError(s)
def read(name):
    p.saveResults(str(out/(name+'.bin')));a=array.array('f');a.frombytes((out/(name+'.bin')).read_bytes());assert all(map(math.isfinite,a));assert all(x==0 for x in a[3::4]);assert all(a[i]>=0 for i in range(0,len(a),4) if a[i+2]);return a
records=[]
for axis in range(3):
    for sign in (-1,1):
        pos=[0.,0.,0.];pos[axis]=sign*8.;cam=m.scene.camera;cam.position=float3(*pos);cam.target=float3(0,0,0);cam.up=float3(0,0,1) if axis==1 else float3(0,1,0)
        p.algorithm='aabb-roma-brick-snap16';s=settle();a=read(f'axis-{axis}-{sign}-snap')
        assert s['baseBuildCount']==0 and not s['hasDenseSdf'],s
        center=(32*65+32)*4;assert a[center+2]==1,(axis,sign,a[center:center+4]);assert abs(a[center]-6.6)<1.0,(axis,sign,a[center:center+4])
        p.algorithm='hwrt';settle();b=read(f'axis-{axis}-{sign}-hwrt');assert abs(b[center]-6.6)<.001
        records.append(dict(axis=axis,sign=sign,centerSnap=a[center],centerHW=b[center],snapHits=sum(x>0 for x in a[2::4]),hwHits=sum(x>0 for x in b[2::4])))
p.algorithm='aabb-roma-brick-snap16';m.scene.camera.position=float3(0,0,8);m.scene.camera.target=float3(0,0,16);settle();a=read('away');assert not any(a[2::4])
p.enabled=False;m.renderFrame();p.enabled=True;settle();assert read('reenabled')[2::4]==a[2::4]
m.loadScene(str(ROOT/'scripts/scenes/BrickRomaLongTriangleQA.pyscene'))
for sign in (-1,1):
    m.scene.camera.position=float3(0,0,sign*8);m.scene.camera.target=float3(0,0,0);p.algorithm='aabb-roma-brick-snap16';settle();a=read(f'long-plane-{sign}-snap')
    center=(32*65+32)*4;assert a[center+2]==1;assert abs(a[center]-8)<.6,a[center:center+4]
    p.algorithm='hwrt';settle();b=read(f'long-plane-{sign}-hw');assert abs(b[center]-8)<.001
    errors=[abs(a[i]-b[i]) for i in range(0,len(a),4) if a[i+2] and b[i+2]]
    assert max(errors)<.8,max(errors)
    records.append(dict(longPlaneSign=sign,centerSnap=a[center],centerHW=b[center],maxCommonDepthError=max(errors)))
(out/'checks.json').write_text(json.dumps(records,indent=2));print('BRICK_ROMA_QA_PASS',records,flush=True);exit()
