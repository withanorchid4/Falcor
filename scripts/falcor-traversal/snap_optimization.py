"""Opt-in Snap16 exact QA and same-process randomized GPU timing (Sponza primary only)."""
import os,json,hashlib,random,statistics,struct
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
out=Path(os.environ['SNAP_OPT_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
phase=os.environ.get('SNAP_OPT_PHASE','qa');seed=int(os.environ.get('SNAP_OPT_SEED','1201'))
variants=[0,1,2,4,8,15]
w,h=(160,90) if phase=='qa' else (1920,1080)
meta={'phase':phase,'seed':seed,'variants':variants,'macros':{str(v):{'SNAP_OPTIMIZATION':v} for v in variants},'resolution':[w,h],'cell':.2,'scene':'sponza','load':'primary','samples':[],'qa':[],'complete':False}
def record(): (out/'results.json').write_text(json.dumps(meta,indent=2))
record();m.resizeFrameBuffer(w,h);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
camera=json.loads((ROOT/'build/roma-comparison/sponza/cell-0.2/comparison.json').read_text())['camera']
cam=m.scene.camera
cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up']);cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight'];meta['camera']=camera
p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'aabb-roma-brick-snap16','cellSize':.2,'synchronousTiming':True,'snapOptimization':0,'skipVisualization':True})
g=RenderGraph('SnapOpt');g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def frame():
    m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready',s
    assert int(s['snapOptimization'])==int(p.snapOptimization),s
    return s
def dump(name):
    path=out/(name+'.bin');p.saveResults(str(path));return path.read_bytes()
def hash_bytes(b):return hashlib.sha256(b).hexdigest()
def exact_suite(label):
    reference=None;counters=None
    for v in variants:
        p.snapOptimization=v;p.workloadDiagnostic=False;frame()
        b=dump(f'{label}-opt{v}-official')
        if reference is None:reference=b
        assert b==reference,('output mismatch',label,v)
        p.workloadDiagnostic=True;frame();d=dump(f'{label}-opt{v}-diagnostic')
        assert d==reference,('diagnostic changed output',label,v)
        path=out/f'{label}-opt{v}-counters.u32';p.saveWorkload(str(path));c=path.read_bytes()
        if counters is None:counters=c
        assert c==counters,('counter mismatch',label,v)
        frame();assert dump(f'{label}-opt{v}-repeat')==reference
        p.workloadDiagnostic=False;frame();assert dump(f'{label}-opt{v}-after')==reference
        meta['qa'].append({'suite':label,'opt':v,'outputSha256':hash_bytes(b),'counterSha256':hash_bytes(c),'exact':True});record()
try:
    frame();build_count=p.getStats()['buildCount'];meta['initialStats']=p.getStats();record()
    if phase=='qa':
        exact_suite('primary')
        # External rays use the existing uploaded entry, not a new traversal path.
        # Probe volume/brick faces, signed axes, zero parallel components and t clips.
        s=p.getStats();lo=list(s['fieldLo']);dims=list(s['dimensions']);cell=.2
        cases=[]
        for axis in range(3):
            for direction in (-1.,1.):
                d=[0.,0.,0.];d[axis]=direction
                for edge in (0.,7.,14.,float(dims[axis]-1)):
                    for epsilon in (-1e-5,0.,1e-5):
                        origin=[lo[j]+cell*7 for j in range(3)];origin[axis]=lo[axis]+cell*(edge+epsilon)
                        for tmin,tmax in ((0.,1e30),(.01,1.),(0.,0.),(1.,1.)):
                            cases.append((origin,d,tmin,tmax))
        rays=bytearray()
        for i in range(w*h):
            o,d,tmin,tmax=cases[i%len(cases)]
            rays+=struct.pack('<12f',*o,1.,*d,tmin,tmax,0.,0.,0.)
        path=out/'synthetic-rays.f32';path.write_bytes(rays);p.loadSecondaryRays(str(path))
        meta['syntheticCases']=len(cases);meta['syntheticRaySha256']=hash_bytes(rays);record()
        exact_suite('external-axis-boundary-tclip')
    else:
        # Compile and warm every shader on this same field before random blocks.
        for v in variants:
            p.snapOptimization=v
            for _ in range(40):frame()
        rng=random.Random(seed);meta['blockOrders']=[];record()
        for block in range(6):
            order=variants.copy();rng.shuffle(order);meta['blockOrders'].append(order)
            for v in order:
                p.snapOptimization=v
                for _ in range(12):frame()
                samples=[]
                for j in range(30):
                    s=frame();assert s['buildCount']==build_count and s['visualizeMs']==0,s
                    samples.append(float(s['traceMs']))
                    meta['samples'].append({'block':block,'opt':v,'frame':j,'traceMs':float(s['traceMs']),'buildCount':s['buildCount'],'workloadCounterElements':s['workloadCounterElements']})
                    assert s['workloadCounterElements']==0,s
                record();print('SNAP_OPT_BLOCK',seed,block,v,statistics.median(samples),flush=True)
        meta['medians']={str(v):statistics.median(x['traceMs'] for x in meta['samples'] if x['opt']==v) for v in variants}
    meta['finalStats']=p.getStats();assert meta['finalStats']['buildCount']==build_count
    meta['complete']=True;record();print('SNAP_OPT_COMPLETE',out,flush=True)
except Exception as e:
    meta['error']=repr(e);record();raise
p.enabled=False;m.renderFrame();exit()
