"""Interactive-property smoke for both shader variants, wrap and persistent mode."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['WRC_FAST_OUTPUT'])
def frames(n):
    for _ in range(n): renderFrame()
try:
    factory=runpy.run_path(str(ROOT/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    factory.__globals__.pop('DDGIAccumulated',None)
    g=factory('half'); p=g.getPass('DDGI')
    runpy.run_path(str(ROOT/'scripts/scenes/sponza_rtxgi.py'))['configure_graph'](g)
    p.set_properties({'useWRC':True,'gridCounts':uint3(8,6,8),'gatherSpecular':False,
       'batchProbeUpdates':True,'probesPerFrame':255,'wrapProbeBatches':True})
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
    m.clock.pause();m.scene.animated=False; records=[]
    for persistent in [False,True]:
        p.set_properties({'wrcPersistentCache':persistent})
        for fast in [False,True,False,True]:
            p.set_properties({'wrcFastPath':fast});frames(40);s=dict(p.stats)
            assert s['finite'] and s['wrcNonFiniteResults']==0,s
            assert s['wrcDiagnosticCountersValid']==(not fast),s
            assert s['fgCacheCountersValid'],s
            if not fast:
                assert s['wrcValidRays']==s['wrcServedRays']+s['wrcFallbackRays'],s
                assert s['wrcOccupiedEntries']==s['wrcShadedEntries']+s['wrcTemporalReusedEntries'],s
            records.append({'persistent':persistent,'fast':fast,'stats':s})
    (OUT/'toggle-complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except Exception:
    (OUT/'toggle-failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1)
exit()
