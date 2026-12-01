"""Correct camera track: copy vector components, never retain a mutable binding view."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['CACHE_CAMERA_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
try:
 factory=runpy.run_path(str(R/'scripts/CacheExperimentScreen.py'))['render_graph_CacheExperimentScreen'];result={}
 for mode,b in [('worldcache',1),('sharc',2)]:
  g=factory(b);g.updatePass('Accumulate',{'enabled':False,'autoReset':False});g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False;m.scene.getLight('Atrium Point').active=True;m.scene.getLight('Atrium Sun').active=False
  m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
  for _ in range(4096):renderFrame()
  pos=m.scene.camera.position;xyz=(float(pos.x),float(pos.y),float(pos.z));track=[]
  for i in range(1,129):
   m.scene.camera.position=float3(xyz[0]+.75*i/128.,xyz[1],xyz[2]);renderFrame()
   if i in [1,16,32,64,128]:
    q=m.scene.camera.position;track.append({'frame':i,'position':[q.x,q.y,q.z]});m.frameCapture.baseFilename=mode+'-camera-'+str(i);m.frameCapture.capture()
  result[mode]=track;m.removeGraph(g)
 (O/'complete.json').write_text(json.dumps(result,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
