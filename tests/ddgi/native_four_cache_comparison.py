"""Four native cache updaters with common FG; reuse saved PT, no new PT."""
from falcor import *
from pathlib import Path
import os,runpy,json,time,traceback,sys
R=Path(__file__).resolve().parents[2];O=Path(os.environ['FOUR_CACHE_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
info={'scene':'SponzaLambert','resolution':[1920,1080],'sunIntensity':50,'pointActive':False,'warmup':8192,'accumulation':16384,'pt_spp':65536,'runs':{},'started':time.time(),'notes':['Native independent cache update budgets, unequal grid/memory','Shared diffuse half FG; SHaRC compact; Kajiya linear SH, diagnostics off','AMD GI12 native capacity14/4 multibounce on; all diagnostic counters off','No new PT rendering']}
def progress(s):info['stage']=s;(O/'progress.json').write_text(json.dumps(info,indent=2))
def frames(n):
 for _ in range(n):renderFrame()
try:
 sys.path.insert(0,str(R/'scripts'))
 factory=runpy.run_path(str(R/'scripts/CacheNativeComparison.py'))['render_graph_CacheNativeComparison']
 for name,backend in [('worldcache','wc'),('sharc','sharc'),('kajiya','kajiya'),('amdgi12','amdgi12')]:
  progress(name+' setup');g=factory('wc' if backend=='amdgi12' else backend,compact=True)
  if backend=='amdgi12':g.getPass('WorldCache').set_properties({'amdGI12':True,'amdGI12NativeGather':False,'amdGI12Diagnostics':False,'amdGI12BucketBits':14,'amdGI12TilesPerBucketBits':4})
  g.updatePass('Visibility',{'adjustShadingNormals':True})
  g.updatePass('Accumulate',{'enabled':False,'autoReset':False,'precisionMode':'SingleCompensated'})
  for c in ['Accumulate.output','Visibility.normW','Visibility.posW']:g.markOutput(c)
  m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.animated=False
  m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True;m.scene.getLight('Atrium Sun').intensity=float3(50.)
  p=g.getPass('WorldCache');p.set_properties({'primaryShadingNormalCorrection':True,'jitterHalfGather':False,'kajiyaLinearSH':True,'kajiyaDiagnostics':False})
  m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
  frames(2);p.reset()
  for i in range(8192):
   renderFrame()
   if (i+1)%2048==0:progress(name+' warmup '+str(i+1))
  acc=g.getPass('Accumulate');acc.enabled=True;acc.reset()
  for i in range(1,16385):
   renderFrame()
   if i in [512,1024,2048,4096,8192,16384]:
    m.frameCapture.baseFilename=name+'-'+str(i);m.frameCapture.capture();progress(name+' accumulated '+str(i))
  camera=m.scene.camera
  info['runs'][name]={'properties':dict(p.properties),'stats':dict(p.stats),'camera':{'position':[camera.position.x,camera.position.y,camera.position.z],'target':[camera.target.x,camera.target.y,camera.target.z],'focalLength':camera.focalLength,'frameHeight':camera.frameHeight}}
  g.unmarkOutput('Visibility.normW');g.unmarkOutput('Visibility.posW');frames(1)
  progress(name+' timing');m.profiler.enabled=True;frames(32);batches=[]
  for _ in range(3):
   m.profiler.start_capture();frames(256);batches.append(m.profiler.end_capture())
  m.profiler.enabled=False;(O/(name+'-timing.json')).write_text(json.dumps(batches));m.removeGraph(g)
 info['elapsed']=time.time()-info['started'];progress('complete');(O/'complete.json').write_text(json.dumps(info,indent=2))
except BaseException:
 (O/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
