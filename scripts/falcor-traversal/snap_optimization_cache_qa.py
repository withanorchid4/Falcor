"""Finite six-face parallel ray and trace-program cache-revisit supplemental QA."""
import os,json,struct,hashlib
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'build/traversal-investigation-1201/02-snap-optimization'
out=Path(os.environ['SNAP_OPT_OUTPUT']);out.mkdir(exist_ok=False)
meta={'complete':False,'resolution':[160,90],'checks':[],'scope':'finite primary/external original-ray equivalence, not GI'}
def record():(out/'results.json').write_text(json.dumps(meta,indent=2))
m.resizeFrameBuffer(160,90);m.clock.pause();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
c=json.loads((base/'timing-1201-r2/results.json').read_text())['camera'];cam=m.scene.camera
cam.position=float3(*c['position']);cam.target=float3(*c['target']);cam.up=float3(*c['up']);cam.focalLength=c['focalLength'];cam.frameHeight=c['frameHeight'];meta['camera']=c
p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'aabb-roma-brick-snap16','cellSize':.2,'synchronousTiming':True,'snapOptimization':0,'skipVisualization':True})
g=RenderGraph('CacheQA');g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def frame():
    m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready' and s['buildCount']==1,s
    return s
def sequence(label,diagnostic):
    p.workloadDiagnostic=not diagnostic;frame();p.workloadDiagnostic=diagnostic
    reference=None;counters=None;visited=set()
    for i,v in enumerate((0,1,2,4,8,15,0,15)):
        p.snapOptimization=v;s=frame();visited.add(v);assert s['workloadTraceCachedPasses']==len(visited),s
        path=out/f'{label}-{i}-opt{v}.bin';p.saveResults(str(path));b=path.read_bytes()
        if reference is None:reference=b
        assert b==reference,(label,v)
        row={'label':label,'index':i,'requestedOpt':v,'cachedPasses':s['workloadTraceCachedPasses'],'outputSha256':hashlib.sha256(b).hexdigest()}
        if diagnostic:
            path=out/f'{label}-{i}-opt{v}.u32';p.saveWorkload(str(path));b=path.read_bytes()
            if counters is None:counters=b
            assert b==counters,(label,v,'counters');row['counterSha256']=hashlib.sha256(b).hexdigest()
        meta['checks'].append(row);record()
try:
    s=frame();sequence('primary-off',False);sequence('primary-on',True);sequence('primary-off-reset',False)
    lo=s['fieldLo'];dims=s['dimensions'];cases=[]
    # Every face, rays tangent to face with a zero normal direction component.
    for normal in range(3):
        for side in (0,1):
            face=0. if side==0 else float(dims[normal]-1)
            for offset in (-.001,0.,.001):
                for tangent in range(3):
                    if tangent==normal:continue
                    for sign in (-1.,1.):
                        o=[lo[j]+.2*7 for j in range(3)];o[normal]=lo[normal]+.2*(face+offset)
                        d=[0.,0.,0.];d[tangent]=sign;cases.append((o,d,0.,1e30))
    rays=bytearray()
    for i in range(160*90):
        o,d,tmin,tmax=cases[i%len(cases)];rays+=struct.pack('<12f',*o,1.,*d,tmin,tmax,0.,0.,0.)
    path=out/'six-face-rays.f32';path.write_bytes(rays);p.loadSecondaryRays(str(path));meta['cases']=cases;meta['raySha256']=hashlib.sha256(rays).hexdigest();record()
    sequence('sixfaces-off',False);sequence('sixfaces-on',True);sequence('sixfaces-off-reset',False)
    meta['complete']=True;record();print('SNAP_CACHE_QA_COMPLETE',out,flush=True)
except Exception as e:meta['error']=repr(e);record();raise
p.enabled=False;m.renderFrame();exit()
