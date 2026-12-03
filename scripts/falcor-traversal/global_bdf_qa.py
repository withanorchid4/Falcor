"""SPDX-License-Identifier: MIT. Correctness-only global BDF/SDF/HWRT QA; no GPU timers."""
import array, hashlib, json, math, os
from pathlib import Path
from falcor import RenderGraph, createPass, float3
ROOT=Path(__file__).resolve().parents[2]
out=Path(os.environ.get('GLOBAL_BDF_QA_OUTPUT',str(ROOT/'build/global-bdf-1201/qa-box')))
out.mkdir(parents=True,exist_ok=False)
m.resizeFrameBuffer(65,65);m.clock.pause();m.loadScene(os.environ.get('GLOBAL_BDF_QA_SCENE',str(ROOT/'scripts/scenes/BrickRomaSnapQA.pyscene')))
g=RenderGraph('GlobalBDFQA');p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='bdf-global',globalResolution=int(os.environ.get('GLOBAL_BDF_QA_RESOLUTION','128')),cellSize=.2,synchronousTiming=False));g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def settle():
    for _ in range(30):
        m.renderFrame();s=p.getStats()
        if not p.enabled:raise RuntimeError(s)
        if s['status']=='Ready':return s
    raise RuntimeError(s)
def read(name):
    path=out/(name+'.bin');p.saveResults(str(path));raw=path.read_bytes();assert len(raw)==65*65*16,(name,len(raw));a=array.array('f');a.frombytes(raw);assert all(map(math.isfinite,a));assert all(v in (0.,1.) for v in a[2::4]);assert all(v>=0 and v==int(v) for v in a[1::4]);assert all(v>=0 and v==int(v) and (int(v)&~31)==0 for v in a[3::4]);assert all(a[i]>=0 for i in range(0,len(a),4) if a[i+2]);return a
records=[]
for axis in range(3):
    for sign in (-1,1):
        pos=[0.,0.,0.];pos[axis]=sign*8.;cam=m.scene.camera;cam.position=float3(*pos);cam.target=float3(0,0,0);cam.up=float3(0,0,1) if axis==1 else float3(0,1,0)
        captures={};stats={}
        for alg in ['bdf-global','sdf-global-reference','hwrt']:
            p.algorithm=alg;stats[alg]=settle();assert abs(p.cellSize-.2)<1e-6,stats[alg];captures[alg]=read(f'{axis}-{sign}-{alg}')
        truth=captures['hwrt'];center=(32*65+32)*4
        for alg in ['bdf-global','sdf-global-reference']:
            a=captures[alg];fn=fp=unresolved=0;errors=[]
            for i in range(0,len(a),4):
                ah=a[i+2]>0;bh=truth[i+2]>0
                fn+=int(not ah and bh);fp+=int(ah and not bh);unresolved+=int(not ah and a[i+3]!=0)
                if ah and bh:errors.append(abs(a[i]-truth[i]))
            records.append(dict(axis=axis,sign=sign,algorithm=alg,FN=fn,FP=fp,unresolved=unresolved,total=65*65,maxError=max(errors,default=None),center=list(a[center:center+4]),stats=stats[alg]))
(out/'checks.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
(out/'source-hashes.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'Source/RenderPasses/RayTraversalExperiment').iterdir() if p.is_file()},indent=2),encoding='utf-8')
# Box regression gate frozen independently of broader discrete mesh quality; data always saved first.
assert all(r['FN']==0 and r['FP']==0 and r['unresolved']==0 for r in records),records
assert all(r['maxError'] is not None and r['maxError']<=.1*r['stats'].get('globalActualCell',.09032258) for r in records),records
print('GLOBAL_BDF_BOX_IMPLEMENTATION_QA_PASS',records,flush=True);exit()
