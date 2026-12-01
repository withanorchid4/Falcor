"""Shared-record smoke, not an algorithm quality/performance verdict."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['CACHE_EXPERIMENT_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
try:
    cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
    (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
    g=runpy.run_path(str(R/'scripts/CacheExperiment.py'))['CacheExperiment'];m.addGraph(g);m.setActiveGraph(g)
    m.loadScene(str(R/'scripts/scenes/CornellLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False
    m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
    p=g.getPass('Experiment')
    for n in range(1,65):
        renderFrame()
        if n in [1,16,64]:m.frameCapture.baseFilename='frame-'+str(n);m.frameCapture.capture()
    stats=dict(p.stats);assert stats['frames']>=64 and stats['queryFrozen']
    p.reset();renderFrame();assert p.stats['frames']==1
    (O/'complete.json').write_text(json.dumps(stats,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
