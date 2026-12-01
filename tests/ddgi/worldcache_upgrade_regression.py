"""Real Mogwai smoke: reset/freeze, filter/clamp, bounce bounds and backend switches."""
from falcor import *
from pathlib import Path
import runpy,json,os,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['WC_REGRESSION_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
def frames(n):
    for _ in range(n):renderFrame()
try:
    cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
    (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
    factory=runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    g=factory('half',world_cache=True);m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/CornellLambert.pyscene'));m.clock.pause()
    p=g.getPass('WorldCache');records=[]
    for props in [{}, {'worldCacheFilter':True}, {'worldCacheFilter':False,'worldCacheMaxIntensity':.1}, {'worldCacheMaxIntensity':0.,'worldCacheBounces':1}, {'worldCacheBounces':8}]:
        p.set_properties(props);frames(32);s=dict(p.stats);assert s['finite'];records.append({'properties':props,'stats':s})
    p.set_properties({'updateEnabled':False});frames(1);before=p.stats['worldCacheUpdates'];frames(4);assert p.stats['worldCacheUpdates']==before
    p.reset();frames(4);assert p.stats['worldCacheUpdates']==0
    p.set_properties({'updateEnabled':True,'worldCacheBounces':3});frames(4);assert p.stats['worldCacheUpdates']>0
    for props in [{'worldCache':False,'sharc':False},{'worldCache':True},{'sharc':True},{'sharc':False,'worldCache':True}]:
        p.set_properties(props);frames(8);s=dict(p.stats);assert s['finite'];records.append({'switch':props,'stats':s})
    (O/'complete.json').write_text(json.dumps(records,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
