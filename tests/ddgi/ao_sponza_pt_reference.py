"""Three matching Sponza PT references inside ONE <=300-second budget.

AO_SPO_PT_ROOT contains jobs.json and receives PT NPZ/reference metadata.
Includes first shader/render frame, fences and saves in the conservative budget.
Scene loading and the first frame are also recorded separately. No warmup PT
frames are rendered outside the budget, and no automatic budget extension occurs.
"""
from pathlib import Path
import os,sys,json,runpy,time,traceback,hashlib
if os.environ.get('FG_PT_PYTHON_PATH'):
    sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['AO_SPO_PT_ROOT'])
JOBS=json.loads((OUT/'jobs.json').read_text(encoding='utf-8'))
info={'scene':'SponzaLambert','resolution':[1280,720],'budgetSeconds':300,
      'conservativeStopSeconds':280,'targetSecondsPerView':75,'sppPerFrame':8,
      'records':[],'noPTOutsideBudget':True,'sourceHashes':{}}
for name in ('scripts/PTReference.py','scripts/scenes/SponzaLambert.pyscene','scripts/scenes/Sponza.pyscene'):
    info['sourceHashes'][name]=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
class NoRegister:
    def addGraph(self,g):pass
def write(name='pt-progress.json'):
    (OUT/name).write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')

start=None;g=None
try:
    m.resizeFrameBuffer(1280,720);m.profiler.enabled=False
    start=time.perf_counter();stop=start+280
    factory=runpy.run_path(str(ROOT/'scripts/PTReference.py'),
        init_globals={'m':NoRegister()})['render_graph_PTReference']
    g=factory();g.updatePass('Visibility',{'adjustShadingNormals':True})
    g.unmarkOutput('Display.dst')
    for output in ('Accumulate.output','Visibility.posW','Visibility.normW'):g.markOutput(output)
    acc=g.getPass('Accumulate');acc.set_properties({'autoReset':False,'precisionMode':'SingleCompensated'})
    m.addGraph(g);m.setActiveGraph(g)
    load=time.perf_counter();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
    info['sceneLoadSeconds']=time.perf_counter()-load
    m.clock.pause();m.scene.animated=False
    pt=g.getPass('PT');pt.useFixedSeed=True
    info['ptProperties']=dict(pt.properties)
    for index,job in enumerate(JOBS):
        pose=job['camera'];c=m.scene.camera
        c.position=float3(*pose['position']);c.target=float3(*pose['target']);c.up=float3(0,1,0)
        c.focalLength=pose['focal'];c.frameHeight=24.;c.animated=False
        acc.reset();seed=140001+index*100000;frames=0;render_seconds=0.;last=.1
        remaining=len(JOBS)-index
        allowance=min(75.,max(0.,(stop-time.perf_counter()-12)/remaining))
        view_start=time.perf_counter();view_stop=min(stop-12,view_start+allowance)
        while time.perf_counter()+max(.1,last*2)<view_stop:
            pt.fixedSeed=seed+frames;t=time.perf_counter();renderFrame()
            g.get_output('Accumulate.output').device.wait()
            last=time.perf_counter()-t;render_seconds+=last;frames+=1
            if index==0 and frames==1:info['firstShaderAndRenderFrameSeconds']=last
        if frames==0:raise RuntimeError('PT shared budget exhausted; no automatic extension')
        save=time.perf_counter()
        color=np.asarray(g.get_output('Accumulate.output').to_numpy())[...,:3].copy()
        position=np.asarray(g.get_output('Visibility.posW').to_numpy()).copy()
        normal=np.asarray(g.get_output('Visibility.normW').to_numpy()).copy()
        assert np.isfinite(color).all()
        np.savez_compressed(OUT/(job['id']+'-pt.npz'),color=color,position=position,normal=normal)
        record={'view':job['id'],'camera':pose,'frames':frames,'spp':frames*8,
                'seedStart':seed,'seedEnd':seed+frames-1,'renderSeconds':render_seconds,
                'viewWallSeconds':time.perf_counter()-view_start,'saveSeconds':time.perf_counter()-save,
                'allocatedSeconds':allowance}
        info['records'].append(record);info['totalWallSeconds']=time.perf_counter()-start;write()
    info['totalWallSeconds']=time.perf_counter()-start
    assert info['totalWallSeconds']<=300
    info['withinBudget']=True;write('pt-complete.json')
except BaseException:
    if start is not None:info['totalWallSeconds']=time.perf_counter()-start
    write();(OUT/'pt-failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
