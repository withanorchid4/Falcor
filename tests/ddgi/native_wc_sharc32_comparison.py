"""Independent production backends, native path defaults; no new PT rendering."""
from falcor import *
from pathlib import Path
import os,runpy,json,time,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['NATIVE_CACHE_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
info={'scene':'SponzaLambert','resolution':[1920,1080],'sunIntensity':50,'pointActive':False,'warmup':8192,'accumulation':16384,'pt_reference':str(R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures/pt-base-a-65536.Accumulate.output.0.exr'),'runs':{},'notes':['Production backend path generation and query policies retained','Native defaults including spatial scales retained; not equal-grid/equal-budget/equal-memory','SHaRC native compact enabled; no shared three-vertex record bank'],'started':time.time()}
common_gather=os.environ.get('NATIVE_CACHE_COMMON_GATHER','1')=='1'
info['commonCacheGather']=common_gather
if common_gather:info['notes'][0]='Native independent cache training; shared raw screen cache lookup/local fallback, no eligibility gates or continuation'
local_only=os.environ.get('NATIVE_CACHE_LOCAL_ONLY','0')=='1'
info['unified_fg_local_only']=local_only
if local_only and not common_gather:info['notes'][0]='Production training retained; FG unavailable-cache fallback unified to local direct plus emission, no continuation; SHaRC eligibility retained'
def progress(s):info['stage']=s;(O/'progress.json').write_text(json.dumps(info,indent=2))
try:
 factory=runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
 for name in ['worldcache','sharc']:
  progress(name+' setup');g=factory('half',world_cache=True)
  g.updatePass('Visibility',{'adjustShadingNormals':True})
  g.updatePass('Accumulate',{'enabled':False,'autoReset':False,'precisionMode':'SingleCompensated'})
  for c in ['Accumulate.output','Visibility.normW','Visibility.posW']:g.markOutput(c)
  m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.animated=False
  m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True;m.scene.getLight('Atrium Sun').intensity=float3(50.)
  p=g.getPass('WorldCache');p.set_properties({'sharc':name=='sharc','sharcCompact':name=='sharc','commonCacheGather':common_gather,'primaryShadingNormalCorrection':True,'jitterHalfGather':False,'restirGather':False,'gatherSpecular':False,'useRTXDI':False})
  if local_only:p.set_properties({'sharcLocalOnlyGather':True})
  m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
  renderFrame();renderFrame();p.reset()
  for i in range(8192):
   renderFrame()
   if (i+1)%2048==0:progress(name+' warmup '+str(i+1))
  acc=g.getPass('Accumulate');acc.enabled=True;acc.reset()
  for i in range(1,16385):
   renderFrame()
   if i in [512,1024,2048,4096,8192,16384]:
    m.frameCapture.baseFilename=name+'-'+str(i);m.frameCapture.capture();progress(name+' accumulated '+str(i))
  info['runs'][name]={'properties':dict(p.properties),'stats':dict(p.stats),'camera':{'position':[m.scene.camera.position.x,m.scene.camera.position.y,m.scene.camera.position.z],'target':[m.scene.camera.target.x,m.scene.camera.target.y,m.scene.camera.target.z],'focalLength':m.scene.camera.focalLength,'frameHeight':m.scene.camera.frameHeight}}
  # Large diagnostics are no longer captured during timing.
  g.unmarkOutput('Visibility.normW');g.unmarkOutput('Visibility.posW');renderFrame()
  progress(name+' timing');m.profiler.enabled=True
  for _ in range(32):renderFrame()
  batches=[]
  for _ in range(3):
   m.profiler.start_capture()
   for _ in range(256):renderFrame()
   batches.append(m.profiler.end_capture())
  m.profiler.enabled=False;(O/(name+'-timing.json')).write_text(json.dumps(batches));m.removeGraph(g)
 info['elapsed']=time.time()-info['started'];progress('complete');(O/'complete.json').write_text(json.dumps(info,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
