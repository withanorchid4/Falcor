"""GPU integration exercise for opt-in RTDGI; no PT or timing claim."""
from pathlib import Path
import os,runpy,json,traceback
R=Path(__file__).resolve().parents[2]
out=Path(os.environ['RTDGI_SMOKE_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='rtdgi_smoke_helpers')
class NoRegister:
 def addGraph(self,g):pass
records={}
try:
 factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'),init_globals={'m':NoRegister()})['render_graph_KajiyaRTDGI']
 m.resizeFrameBuffer(640,360);m.profiler.enabled=False
 for backend in ('wc','sharc','kajiya','ddgi'):
  g=factory(backend=backend);g.markOutput('WorldCache.indirect');m.addGraph(g);m.setActiveGraph(g)
  m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));lighting=h['configure_scene'](m,{'sun_override':'Atrium Sun'})
  p=g.getPass('WorldCache');stages=[]
  # Exercise creation from an already-running legacy gather, not just initial-on.
  p.set_properties({'kajiyaRTDGI':False})
  renderFrame();renderFrame()
  p.set_properties({'kajiyaRTDGI':True})
  def save(tag,n):
   for _ in range(n):renderFrame()
   m.frameCapture.outputDir=str(out);m.frameCapture.baseFilename=backend+'-'+tag;m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
   stats=dict(p.stats)
   if stats.get('kajiyaRTDGIStageMask')!=131071:raise RuntimeError('RTDGI stages incomplete: '+str(stats))
   if not stats.get('kajiyaRTDGIHistoryValid'):raise RuntimeError('RTDGI history not valid')
   stages.append({'stage':tag,'frames':n,'stats':stats,'properties':dict(p.properties)})
   (out/'progress.json').write_text(json.dumps({'backend':backend,'stages':stages},indent=2),encoding='utf-8')
  save('initial',2);save('static',128)
  p.set_properties({'enableGI':False})
  for _ in range(2):renderFrame()
  m.frameCapture.baseFilename=backend+'-gi-off';m.frameCapture.capture()
  stages.append({'stage':'gi-off','frames':2,'stats':dict(p.stats),'properties':dict(p.properties)})
  p.set_properties({'enableGI':True});save('gi-on',4)
  sun=m.scene.getLight(lighting['sun']);sun.intensity=h['float3'](25.)
  save('light-step',16)
  camera=m.scene.camera;camera.position=camera.position+h['float3'](.1,0,0);camera.target=camera.target+h['float3'](.1,0,0)
  save('camera-move',16)
  sun.active=False
  point=m.scene.getLight('Atrium Point');point.active=True;point.intensity=h['float3'](600.)
  save('point-light',8)
  point.active=False;sun.active=True
  m.resizeFrameBuffer(512,288);save('resize',8)
  p.reset();save('reset',8)
  records[backend]={'lighting':lighting,'stages':stages}
  m.removeGraph(g);m.resizeFrameBuffer(640,360)
 (out/'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
 (out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
