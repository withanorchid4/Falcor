"""Single backend two-frame runtime shader compilation check; no parity claim."""
from pathlib import Path
import os,runpy,json,traceback
R=Path(__file__).resolve().parents[2]
out=Path(os.environ['RTDGI_JIT_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
class NoRegister:
 def addGraph(self,g):pass
try:
 h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='jit_helpers')
 factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'),init_globals={'m':NoRegister()})['render_graph_KajiyaRTDGI']
 m.resizeFrameBuffer(320,180);m.profiler.enabled=False
 g=factory(backend=os.environ.get('RTDGI_JIT_BACKEND','wc'));m.addGraph(g);m.setActiveGraph(g)
 m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));h['configure_scene'](m,{'sun_override':'Atrium Sun'})
 for _ in range(2):renderFrame()
 m.frameCapture.outputDir=str(out);m.frameCapture.baseFilename='wc-jit';m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
 (out/'complete.json').write_text(json.dumps({'stats':dict(g.getPass('WorldCache').stats),'properties':dict(g.getPass('WorldCache').properties)},indent=2),encoding='utf-8')
except BaseException:
 (out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
