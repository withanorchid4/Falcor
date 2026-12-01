"""Supplemental full-resolution exact QA; never changes shaders or timing archives."""
import os,json,hashlib,struct
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
base=ROOT/'build/traversal-investigation-1201/02-snap-optimization'
out=Path(os.environ['SNAP_OPT_OUTPUT']);out.mkdir(exist_ok=False)
variants=[0,1,2,4,8,15]
meta={'complete':False,'purpose':'supplemental exact QA, NOT timing','variants':variants,'captures':[],'skipVisualization':True,'cell':.2,'scene':'sponza','resolution':[1920,1080]}
def record(): (out/'results.json').write_text(json.dumps(meta,indent=2))
def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def exact(a,b):
    assert a.stat().st_size==b.stat().st_size,(a,b,'size')
    with a.open('rb') as x,b.open('rb') as y:
        while True:
            c=x.read(1024*1024);d=y.read(1024*1024)
            assert c==d,(a,b,'bitwise mismatch')
            if not c:return
record();m.resizeFrameBuffer(1920,1080);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
camera=json.loads((ROOT/'build/roma-comparison/sponza/cell-0.2/comparison.json').read_text())['camera']
meta['camera']=camera
for seed in (1201,2201,3201):
    timing=json.loads((base/f'timing-{seed}-r2/results.json').read_text())
    assert timing['complete'] and timing['camera']==camera and timing['resolution']==[1920,1080] and timing['cell']==.2
meta['timingCameraMatchSeeds']=[1201,2201,3201]
cam=m.scene.camera;cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up']);cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight']
p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'aabb-roma-brick-snap16','cellSize':.2,'synchronousTiming':True,'snapOptimization':0,'skipVisualization':True})
g=RenderGraph('SnapFullQA');g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def frame():
    m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready' and s['visualizeMs']==0,s
    assert s['snapOptimization']==p.snapOptimization and s['buildCount']==1,s
    return s
def capture(label,v,kind,reference=None,counter=False):
    path=out/f'{label}-opt{v}-{kind}.{ "u32" if counter else "bin"}'
    if counter:p.saveWorkload(str(path))
    else:p.saveResults(str(path))
    if reference is not None:exact(path,reference)
    meta['captures'].append({'suite':label,'opt':v,'kind':kind,'file':path.name,'bytes':path.stat().st_size,'sha256':digest(path),'bitwiseEqualReference':reference.name if reference else None})
    record();return path
def suite(label):
    reference=None;counter_reference=None
    for v in variants:
        p.snapOptimization=v;p.workloadDiagnostic=False;frame()
        path=capture(label,v,'official',reference)
        if reference is None:reference=path
        frame();capture(label,v,'official-repeat',reference)
        p.workloadDiagnostic=True;frame();capture(label,v,'diagnostic',reference)
        path=capture(label,v,'counters',counter_reference,True)
        if counter_reference is None:counter_reference=path
        frame();capture(label,v,'diagnostic-repeat',reference);capture(label,v,'counters-repeat',counter_reference,True)
        p.workloadDiagnostic=False;frame();capture(label,v,'official-after',reference)
        print('FULL_QA_VARIANT_COMPLETE',label,v,flush=True)
try:
    frame();meta['initialStats']=p.getStats();record();suite('primary-1920x1080')
    # Supplemental original-ray parallel-outside-volume probes, not GI.
    m.resizeFrameBuffer(160,90);frame();s=p.getStats();lo=list(s['fieldLo']);dims=list(s['dimensions']);cases=[]
    for axis in range(3):
        for sign in (-1.,1.):
            d=[0.,0.,0.];d[axis]=sign
            for parallel in range(3):
                if parallel==axis:continue
                for outside in (-.001,float(dims[parallel]-1)+.001):
                    o=[lo[j]+.2*7 for j in range(3)];o[parallel]=lo[parallel]+.2*outside
                    cases.append((o,d,0.,1e30))
    rays=bytearray()
    for i in range(160*90):
        o,d,tmin,tmax=cases[i%len(cases)];rays+=struct.pack('<12f',*o,1.,*d,tmin,tmax,0.,0.,0.)
    path=out/'parallel-outside-rays.f32';path.write_bytes(rays);p.loadSecondaryRays(str(path));meta['supplementalCases']=cases;meta['supplementalResolution']=[160,90];record()
    suite('parallel-outside-160x90');meta['finalStats']=p.getStats();meta['complete']=True;record();print('SNAP_FULL_QA_COMPLETE',out,flush=True)
except Exception as e:
    meta['error']=repr(e);record();raise
p.enabled=False;m.renderFrame();exit()
