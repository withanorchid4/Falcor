"""Actual app smoke for the official-layout diffuse WorldCache; not quality acceptance."""
from falcor import *
from pathlib import Path
import os,runpy,json,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['UE_WC_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
def frames(n):
    for _ in range(n):renderFrame()
try:
    cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
    (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
    factory=runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    g=factory('half',world_cache=True);m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/CornellLambert.pyscene'));m.clock.pause()
    p=g.getPass('WorldCache');p.set_properties({'gatherSpecular':False})
    records=[]
    for props in [{},{'worldCacheBounces':1},{'worldCacheBounces':2},{'worldCacheBounces':8,'worldCacheContinueProbability':1.},{'worldCacheBounces':3,'worldCacheContinueProbability':.5}]:
        p.set_properties(props);frames(32);s=dict(p.stats);assert s['finite'];records.append({'properties':dict(p.properties),'stats':s})
    p.set_properties({'updateEnabled':False});frames(1);before=p.stats['worldCacheUpdates'];frames(4);assert p.stats['worldCacheUpdates']==before
    p.reset();frames(1);after=p.stats['worldCacheUpdates'];assert after==1;frames(4);assert p.stats['worldCacheUpdates']==after
    # Unrelated DDGI parameters must not clear frozen WorldCache or keep refresh pending.
    before=p.stats['worldCacheUpdates'];p.set_properties({'tetrahedralInterpolation':True});frames(3);assert p.stats['worldCacheUpdates']==before
    p.set_properties({'tetrahedralInterpolation':False,'updateEnabled':True});frames(4)
    # Shared host regression: SHaRC pause must never fall into WorldCache refill.
    p.set_properties({'sharc':True,'updateEnabled':True});frames(8)
    p.set_properties({'updateEnabled':False});frames(4)
    p.set_properties({'sharc':False,'worldCache':True,'updateEnabled':True});frames(8)
    g.markOutput('Accumulate.output');frames(1);m.frameCapture.outputDir=str(O);m.frameCapture.baseFilename='cornell';m.frameCapture.capture()
    # Exercise the isolated low-frequency sky build without changing shared environment code.
    m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));frames(16);assert p.stats['finite']
    (O/'complete.json').write_text(json.dumps(records,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
