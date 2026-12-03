"""Mogwai fixed-sequence captures for behavior-preserving unified-FG refactors."""
from pathlib import Path
import runpy,os,json,traceback
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='fg_smoke_helpers')
out=Path(os.environ['UNIFIED_FG_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
try:
 m.resizeFrameBuffer(640,360);m.profiler.enabled=False
 result={}
 for method in ('worldcache','sharc','kajiya','ddgi','amdgi12'):
  g=h['make_graph']('worldcache' if method=='ddgi' else method,auxiliary=False,accumulating=False)
  p=g.getPass('WorldCache')
  if method=='ddgi':p.set_properties({'worldCache':False,'sharc':False,'kajiya':False,'amdGI12':False,'finalGather':True,'halfResolutionGather':True})
  m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'))
  lights=h['configure_scene'](m,{'sun_override':'Atrium Sun'})
  renderFrame();p.reset()
  for _ in range(64):renderFrame()
  m.frameCapture.outputDir=str(out);m.frameCapture.baseFilename=method;m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
  g.get_output('Accumulate.output').device.wait()
  result[method]={'properties':dict(p.properties),'stats':dict(p.stats),'lighting':lights}
  m.removeGraph(g)
 (out/'complete.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
except BaseException:
 (out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
