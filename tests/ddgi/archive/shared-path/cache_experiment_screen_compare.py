"""Pilot screen comparison; controlled training, common half FG, independent PT."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback,time
R=Path(__file__).resolve().parents[2];O=Path(os.environ['CACHE_SCREEN_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
WARM=1024;COUNT=2048;PT_FRAMES=512
record={'warmup':WARM,'accumulation':COUNT,'pt_frames_per_sequence':PT_FRAMES,'pt_total_spp':PT_FRAMES*16,'resolution':[960,540],'pilot':True,'runs':{},'started':time.time()}
def frames(n):
 for _ in range(n):renderFrame()
def capture(tag):m.frameCapture.baseFilename=tag;m.frameCapture.capture()
def activate(g):
 g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'});g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
 m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False;m.scene.getLight('Atrium Point').active=True;m.scene.getLight('Atrium Sun').active=False
 m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False;frames(1)
def progress(stage):record['stage']=stage;(O/'progress.json').write_text(json.dumps(record,indent=2))
try:
 factory=runpy.run_path(str(R/'scripts/CacheExperimentScreen.py'))['render_graph_CacheExperimentScreen']
 for name,b in [('worldcache',1),('sharc',2)]:
  progress(name+' setup');g=factory(b,compact=True);activate(g);acc=g.getPass('Accumulate');acc.enabled=False;frames(WARM);acc.enabled=True;acc.reset()
  for i in range(1,COUNT+1):
   renderFrame()
   if i in [COUNT//2,COUNT]:capture(name+'-'+str(i))
  p=g.getPass('Experiment');record['runs'][name]={'properties':dict(p.properties),'stats':dict(p.stats)}
  m.profiler.enabled=True;frames(16);captures=[]
  for _ in range(3):m.profiler.start_capture();frames(128);captures.append(m.profiler.end_capture())
  m.profiler.enabled=False;(O/(name+'-timing.json')).write_text(json.dumps(captures));m.removeGraph(g)
 g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference'];activate(g);g.markOutput('Visibility.normW');frames(1);capture('mask');g.unmarkOutput('Visibility.normW');frames(1)
 pt=g.getPass('PT');pt.useFixedSeed=True;acc=g.getPass('Accumulate')
 for name,offset in [('a',1),('b',100001)]:
  acc.reset()
  for i in range(PT_FRAMES):
   pt.fixedSeed=offset+i;renderFrame()
   if i+1 in [PT_FRAMES//2,PT_FRAMES]:capture('pt-'+name+'-'+str((i+1)*8))
  progress('PT '+name+' complete')
 record['elapsed']=time.time()-record['started'];(O/'complete.json').write_text(json.dumps(record,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
