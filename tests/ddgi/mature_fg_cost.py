"""Interleaved mature FG timing and separately measured ray budgets. No PT."""
from pathlib import Path
from datetime import datetime,timezone
import json,os,runpy,time,traceback
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_COST_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
MODES=('LumenScreenProbeGather','KajiyaRTDGI')
class NoRegister:
    def addGraph(self,g):pass
def stamp():return datetime.now(timezone.utc).isoformat()
def write(name,obj):(OUT/name).write_text(json.dumps(obj,indent=2),encoding='utf-8')
records=[];budgets=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    helpers=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='fg_cost_helpers')
    graphs={mode:factory(comparison_mode=mode,lighting_mode='FixedDepth') for mode in MODES}
    for g in graphs.values():m.addGraph(g)
    m.setActiveGraph(graphs[MODES[0]])
    loading=time.monotonic()
    m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
    lighting=helpers['configure_scene'](m,{'sun_override':'Atrium Sun'})
    m.clock.pause();m.scene.animated=False;m.profiler.enabled=False
    camera=m.scene.camera
    vec=lambda v:[v.x,v.y,v.z]
    write('configuration.json',{'noPT':True,'scene':'scripts/scenes/SponzaLambert.pyscene',
        'camera':{'position':vec(camera.position),'target':vec(camera.target),'up':vec(camera.up),
                  'focalLength':camera.focalLength,'frameHeight':camera.frameHeight},
        'lighting':lighting,'resolutions':[[1280,720],[1920,1080]],'repeats':3,
        'warmupFrames':512,'captureRenderFrames':769,'expectedProfilerFrames':768,
        'rayBudgetFrames':12,'sceneLoadingSeconds':time.monotonic()-loading,
        'contract':'shared hardware triangles and fixed-depth B lighting, no external illumination caches',
        'measurement':'GI pass, primary stage, FG remainder, stage timings; counters OFF during capture',
        'AO':'both AO disabled as requested; no ray-budget equalization',
        'timestampUTC':stamp()})
    for width,height in ((1280,720),(1920,1080)):
        m.resizeFrameBuffer(width,height)
        for ao in (False,):
            for repeat in range(3):
                order=MODES if repeat%2==0 else tuple(reversed(MODES))
                for mode in order:
                    g=graphs[mode];m.setActiveGraph(g);p=g.getPass('GI')
                    p.set_properties({'comparisonLighting':True,'gatherRayStats':False,
                        'lumenScreenProbeAO':ao,'kajiyaRTDGIAO':ao,'showProbes':False,'showWrcCells':False})
                    prep=time.monotonic()
                    write('progress.json',{'phase':'warming','mode':mode,'resolution':[width,height],
                        'ao':ao,'repeat':repeat,'timestampUTC':stamp(),'completedCaptures':len(records)})
                    for _ in range(512):renderFrame()
                    m.profiler.enabled=True
                    for _ in range(8):renderFrame()
                    preparation=time.monotonic()-prep
                    start=stamp();elapsed=time.monotonic();m.profiler.start_capture()
                    for _ in range(769):renderFrame()
                    capture=m.profiler.end_capture();seconds=time.monotonic()-elapsed;end=stamp()
                    m.profiler.enabled=False
                    assert capture['frame_count']==768,capture['frame_count']
                    name='%dx%d-%s-ao%d-r%d.json'%(width,height,mode,ao,repeat)
                    write(name,capture)
                    row={'mode':mode,'resolution':[width,height],'ao':ao,'repeat':repeat,'captureFile':name,
                        'startUTC':start,'endUTC':end,'preparationSeconds':preparation,
                        'captureLoopSeconds':seconds,'properties':dict(p.properties)}
                    records.append(row);write('timings.json',records)
            # Atomics/readbacks happen only after all timed repetitions for this condition.
            for mode in MODES:
                g=graphs[mode];m.setActiveGraph(g);p=g.getPass('GI')
                p.set_properties({'gatherRayStats':True,'lumenScreenProbeAO':ao,'kajiyaRTDGIAO':ao})
                write('progress.json',{'phase':'counting','mode':mode,'resolution':[width,height],
                    'ao':ao,'timestampUTC':stamp(),'completedCaptures':len(records)})
                for _ in range(48):renderFrame()
                samples=[]
                for _ in range(12):
                    renderFrame();s=dict(p.stats)
                    assert s['comparisonLighting'] and s['cacheResourceStats']['totalBytes']==0
                    samples.append(s)
                budgets.append({'mode':mode,'resolution':[width,height],'ao':ao,'samples':samples})
                write('budgets.json',budgets)
                p.set_properties({'gatherRayStats':False})
    write('complete.json',{'timings':records,'budgets':budgets,'noPT':True,'endUTC':stamp()})
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
