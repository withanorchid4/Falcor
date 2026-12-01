from falcor import *
from pathlib import Path
import os,json,runpy,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['CACHE_SCREEN_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
try:
 cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
 (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
 factory=runpy.run_path(str(R/'scripts/CacheExperimentScreen.py'))['render_graph_CacheExperimentScreen'];results={}
 for backend in [1,2]:
  g=factory(backend);g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/CornellLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False
  for _ in range(128):renderFrame()
  m.frameCapture.outputDir=str(O);m.frameCapture.baseFilename='backend-'+str(backend);m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
  results[str(backend)]=dict(g.getPass('Experiment').stats);m.removeGraph(g)
 (O/'complete.json').write_text(json.dumps(results,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
